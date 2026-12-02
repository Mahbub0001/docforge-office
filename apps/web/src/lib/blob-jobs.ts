import {
  del,
  get,
  issueSignedToken,
  list,
  presignUrl,
  put,
} from "@vercel/blob";
import type {
  BatchRecord,
  ConversionOptions,
  ConversionStats,
  EncryptionKind,
  JobRecord,
  PreviewResponse,
  ToolId,
} from "./types";

export interface StoredWebBatchMeta extends BatchRecord {
  session_hash: string;
  input_blob_urls: string[];
  output_blob_pathnames: Record<string, string>;
  preview_cache: Record<string, PreviewResponse>;
  job_inputs: Record<
    string,
    {
      files: { url: string; filename: string }[];
      tool_id: ToolId;
      options: ConversionOptions;
    }
  >;
}

export function getBackendBaseUrl(): string {
  return (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000").replace(
    /\/+$/,
    ""
  );
}

export function getJobTtlSeconds(): number {
  const parsed = Number(process.env.DOCFORGE_JOB_TTL_SECONDS || "1200");
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 1200;
}

export function getBatchMetaPathname(sessionHash: string, batchId: string): string {
  return `docforge/${sessionHash}/batches/${batchId}/meta.json`;
}

export function isBlobUrlOwnedBySession(blobUrl: string, sessionHash: string): boolean {
  try {
    const parsed = new URL(blobUrl);
    if (parsed.protocol !== "https:") return false;
    const hostOk =
      parsed.hostname.endsWith(".blob.vercel-storage.com") ||
      parsed.hostname === "localhost" ||
      parsed.hostname === "127.0.0.1";
    if (!hostOk) return false;
    const normalizedPath = decodeURIComponent(parsed.pathname).replace(/^\/+/, "");
    return normalizedPath.startsWith(`docforge/${sessionHash}/`);
  } catch {
    return false;
  }
}

export function extractBlobPathname(urlOrPathname: string): string {
  if (urlOrPathname.startsWith("http://") || urlOrPathname.startsWith("https://")) {
    const parsed = new URL(urlOrPathname);
    return decodeURIComponent(parsed.pathname).replace(/^\/+/, "");
  }
  return urlOrPathname.replace(/^\/+/, "");
}

export async function createReadablePrivateBlobUrl(
  blobUrlOrPathname: string
): Promise<string> {
  try {
    const pathname = extractBlobPathname(blobUrlOrPathname);
    const signed = await issueSignedToken({
      pathname,
      operations: ["get"],
      validUntil: Date.now() + 10 * 60 * 1000,
    });
    const { presignedUrl } = await presignUrl(signed, {
      operation: "get",
      pathname,
      access: "private",
      useCache: false,
    });
    return presignedUrl;
  } catch {
    return blobUrlOrPathname;
  }
}

export async function saveBatchMeta(meta: StoredWebBatchMeta): Promise<void> {
  const pathname = getBatchMetaPathname(meta.session_hash, meta.batch_id);
  await put(pathname, JSON.stringify(meta), {
    access: "private",
    addRandomSuffix: false,
    allowOverwrite: true,
    contentType: "application/json",
  });
}

export async function loadBatchMeta(
  sessionHash: string,
  batchId: string
): Promise<StoredWebBatchMeta | null> {
  const pathname = getBatchMetaPathname(sessionHash, batchId);
  const res = await get(pathname, { access: "private", useCache: false });
  if (!res || res.statusCode !== 200 || !res.stream) {
    return null;
  }
  const text = await new Response(res.stream).text();
  return JSON.parse(text) as StoredWebBatchMeta;
}

export async function findBatchMetaAcrossSessions(
  batchId: string
): Promise<StoredWebBatchMeta | null> {
  let cursor: string | undefined;
  do {
    const page = await list({ prefix: "docforge/", cursor, limit: 1000 });
    const match = page.blobs.find((b) =>
      b.pathname.endsWith(`/batches/${batchId}/meta.json`)
    );
    if (match) {
      const res = await get(match.pathname, { access: "private", useCache: false });
      if (res && res.statusCode === 200 && res.stream) {
        return JSON.parse(await new Response(res.stream).text()) as StoredWebBatchMeta;
      }
      return null;
    }
    cursor = page.hasMore ? page.cursor : undefined;
  } while (cursor);
  return null;
}

export function sanitizeOutputBasename(filename: string): string {
  const base = filename.split(/[\\/]/).pop() || "converted.bin";
  return base.replace(/[\x00-\x1f<>:"|?*]/g, "_");
}

export interface StatelessConvertOutcome {
  ok: boolean;
  needsPassword?: boolean;
  encryptionKind?: EncryptionKind;
  needsPasswordFileIndex?: number | null;
  error?: string;
  bytes?: Buffer;
  outputFilename?: string;
  contentType?: string;
  stats?: ConversionStats;
  warnings?: string[];
}

export async function runStatelessConversion(params: {
  files: { url: string; filename: string }[];
  tool_id: ToolId;
  options: ConversionOptions;
  password?: string | null;
  passwords?: (string | null)[] | null;
  cookieHeader?: string;
}): Promise<StatelessConvertOutcome> {
  const readableFiles = await Promise.all(
    params.files.map(async (f) => ({
      url: await createReadablePrivateBlobUrl(f.url),
      filename: f.filename,
    }))
  );

  const upstream = await fetch(`${getBackendBaseUrl()}/api/engine/stateless/convert`, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      ...(params.cookieHeader ? { cookie: params.cookieHeader } : {}),
    },
    body: JSON.stringify({
      files: readableFiles,
      tool_id: params.tool_id,
      options: params.options,
      password: params.password ?? null,
      passwords: params.passwords ?? null,
    }),
  });

  if (upstream.status === 422) {
    const errPayload = (await upstream.json().catch(() => ({}))) as {
      code?: string;
      encryption_kind?: EncryptionKind;
      detail?: string;
      file_index?: number | null;
    };
    if (errPayload.code === "needs_password") {
      return {
        ok: false,
        needsPassword: true,
        encryptionKind: errPayload.encryption_kind ?? "pdf",
        needsPasswordFileIndex: errPayload.file_index ?? 0,
        error: errPayload.detail || "Password required to unlock file.",
      };
    }
    return {
      ok: false,
      error: errPayload.detail || "Validation error during conversion.",
    };
  }

  if (!upstream.ok) {
    const errText = await upstream.text().catch(() => "Conversion failed");
    return { ok: false, error: errText || `Engine returned ${upstream.status}` };
  }

  const metaHeader = upstream.headers.get("x-docforge-meta");
  let metaJson: {
    output_filename?: string;
    content_type?: string;
    stats?: ConversionStats;
    warnings?: string[];
  } = {};
  if (metaHeader) {
    try {
      metaJson = JSON.parse(metaHeader) as typeof metaJson;
    } catch {
      metaJson = {};
    }
  }

  const arrayBuffer = await upstream.arrayBuffer();
  const bytes = Buffer.from(arrayBuffer);
  return {
    ok: true,
    bytes,
    outputFilename: sanitizeOutputBasename(
      metaJson.output_filename || `converted_${params.tool_id}`
    ),
    contentType:
      metaJson.content_type ||
      upstream.headers.get("content-type") ||
      "application/octet-stream",
    stats: metaJson.stats || {},
    warnings: metaJson.warnings || [],
  };
}

export async function runStatelessPreview(params: {
  blobPathnameOrUrl: string;
  filename: string;
  cookieHeader?: string;
}): Promise<PreviewResponse | null> {
  const url = await createReadablePrivateBlobUrl(params.blobPathnameOrUrl);
  const res = await fetch(`${getBackendBaseUrl()}/api/engine/stateless/preview`, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      ...(params.cookieHeader ? { cookie: params.cookieHeader } : {}),
    },
    body: JSON.stringify({ url, filename: params.filename, max_pages: 12 }),
  });
  if (!res.ok) return null;
  return (await res.json()) as PreviewResponse;
}

export async function persistConvertedOutput(params: {
  sessionHash: string;
  batchId: string;
  job: JobRecord;
  outcome: StatelessConvertOutcome;
  meta: StoredWebBatchMeta;
}): Promise<void> {
  const { sessionHash, batchId, job, outcome, meta } = params;
  const now = Date.now() / 1000;
  job.updated_at = now;

  if (outcome.ok && outcome.bytes && outcome.outputFilename) {
    const outPathname = `docforge/${sessionHash}/batches/${batchId}/outputs/${job.job_id}/${outcome.outputFilename}`;
    await put(outPathname, outcome.bytes, {
      access: "private",
      addRandomSuffix: false,
      allowOverwrite: true,
      contentType: outcome.contentType || "application/octet-stream",
    });
    meta.output_blob_pathnames[job.job_id] = outPathname;
    job.status = "completed";
    job.progress = 100;
    job.stage = "completed";
    job.error = null;
    job.encryption_kind = null;
    job.needs_password_file_index = null;
    job.output_filename = outcome.outputFilename;
    job.output_content_type = outcome.contentType || "application/octet-stream";
    job.output_size_bytes = outcome.bytes.byteLength;
    job.stats = outcome.stats || {};
    job.warnings = outcome.warnings || [];
    job.has_preview = true;
  } else if (outcome.needsPassword) {
    job.status = "needs_password";
    job.progress = 0;
    job.stage = "needs_password";
    job.encryption_kind = outcome.encryptionKind || "pdf";
    job.needs_password_file_index = outcome.needsPasswordFileIndex ?? 0;
    job.error = outcome.error || "Password required";
  } else {
    job.status = "failed";
    job.progress = 100;
    job.stage = "failed";
    job.error = outcome.error || "Conversion failed";
  }
}

export function recomputeBatchStatus(meta: StoredWebBatchMeta): void {
  const statuses = meta.jobs.map((j) => j.status);
  if (statuses.every((s) => s === "completed")) {
    meta.status = "completed";
  } else if (statuses.every((s) => s === "failed")) {
    meta.status = "failed";
  } else if (statuses.some((s) => s === "running" || s === "queued")) {
    meta.status = "running";
  } else {
    meta.status = "partial";
  }
}

export async function cleanupExpiredBlobs(): Promise<{
  scannedCount: number;
  deletedCount: number;
}> {
  if (!process.env.BLOB_READ_WRITE_TOKEN) {
    return { scannedCount: 0, deletedCount: 0 };
  }

  const ttlMs = getJobTtlSeconds() * 1000;
  const cutoff = Date.now() - ttlMs;
  let scannedCount = 0;
  let deletedCount = 0;
  let cursor: string | undefined;

  do {
    const page = await list({ prefix: "docforge/", cursor, limit: 1000 });
    scannedCount += page.blobs.length;
    const expiredUrls = page.blobs
      .filter((blob) => blob.uploadedAt.getTime() < cutoff)
      .map((blob) => blob.url);

    if (expiredUrls.length > 0) {
      await del(expiredUrls);
      deletedCount += expiredUrls.length;
    }
    cursor = page.hasMore ? page.cursor : undefined;
  } while (cursor);

  return { scannedCount, deletedCount };
}
