import crypto from "node:crypto";
import { after, NextRequest, NextResponse } from "next/server";
import {
  cleanupExpiredBlobs,
  createReadablePrivateBlobUrl,
  getBackendBaseUrl,
  getJobTtlSeconds,
  isBlobUrlOwnedBySession,
  persistConvertedOutput,
  recomputeBatchStatus,
  runStatelessConversion,
  saveBatchMeta,
  type StoredWebBatchMeta,
} from "@/lib/blob-jobs";
import {
  attachSessionCookieIfNeeded,
  resolveOrCreateRequestSession,
} from "@/lib/session";
import type {
  ConversionOptions,
  InspectFileResult,
  JobRecord,
  ToolId,
} from "@/lib/types";

export const dynamic = "force-dynamic";

interface WebJobInputItem {
  filename: string;
  blobUrl: string;
  source_format?: string;
  tool_id?: ToolId;
  options?: ConversionOptions;
  password?: string | null;
}

interface WebJobsPostBody {
  action?: "create_batch" | "inspect";
  mode?: "per_file" | "combined";
  tool_id?: ToolId;
  options?: ConversionOptions;
  files?: { url: string; filename: string }[];
  items?: WebJobInputItem[];
}

export async function POST(req: NextRequest): Promise<NextResponse> {
  if (!process.env.BLOB_READ_WRITE_TOKEN) {
    return NextResponse.json(
      { detail: "BLOB_READ_WRITE_TOKEN is not configured." },
      { status: 503 }
    );
  }

  const session = resolveOrCreateRequestSession(req);
  const body = (await req.json()) as WebJobsPostBody;
  const cookieHeader = req.headers.get("cookie") || undefined;

  // Presigned inspection helper for Private Vercel Blob URLs
  if (body.action === "inspect") {
    const files = body.files || [];
    for (const f of files) {
      if (!isBlobUrlOwnedBySession(f.url, session.sessionHash)) {
        return NextResponse.json(
          { detail: "Forbidden: blob does not belong to current session." },
          { status: 403 }
        );
      }
    }

    const readable = await Promise.all(
      files.map(async (f) => ({
        url: await createReadablePrivateBlobUrl(f.url),
        filename: f.filename,
      }))
    );

    const upstream = await fetch(`${getBackendBaseUrl()}/api/engine/inspect`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        ...(cookieHeader ? { cookie: cookieHeader } : {}),
      },
      body: JSON.stringify({ files: readable }),
    });

    if (!upstream.ok) {
      const msg = await upstream.text().catch(() => "Inspect failed");
      return NextResponse.json({ detail: msg }, { status: upstream.status });
    }
    const payload = (await upstream.json()) as { files: InspectFileResult[] };
    const res = NextResponse.json(payload);
    return attachSessionCookieIfNeeded(res, session.cookieToSet);
  }

  const items = body.items || [];
  if (items.length === 0) {
    return NextResponse.json({ detail: "No items provided." }, { status: 400 });
  }

  for (const item of items) {
    if (!isBlobUrlOwnedBySession(item.blobUrl, session.sessionHash)) {
      return NextResponse.json(
        { detail: "Forbidden: input blob does not belong to current session." },
        { status: 403 }
      );
    }
  }

  const batchId = crypto.randomUUID().replace(/-/g, "").slice(0, 16);
  const nowSec = Date.now() / 1000;
  const ttlSeconds = getJobTtlSeconds();

  const meta: StoredWebBatchMeta = {
    batch_id: batchId,
    session_hash: session.sessionHash,
    created_at: nowSec,
    expires_at: nowSec + ttlSeconds,
    ttl_seconds: ttlSeconds,
    status: "running",
    jobs: [],
    input_blob_urls: items.map((i) => i.blobUrl),
    output_blob_pathnames: {},
    preview_cache: {},
    job_inputs: {},
  };

  if (body.mode === "combined") {
    const toolId = body.tool_id;
    if (!toolId) {
      return NextResponse.json(
        { detail: "tool_id required for combined batch." },
        { status: 400 }
      );
    }
    const jobId = crypto.randomUUID().replace(/-/g, "").slice(0, 16);
    const options = body.options || {};
    const job: JobRecord = {
      job_id: jobId,
      batch_id: batchId,
      filename:
        items.length === 1
          ? items[0].filename
          : `${items[0].filename} (+${items.length - 1})`,
      input_filenames: items.map((i) => i.filename),
      source_format: items[0].source_format || "pdf",
      tool_id: toolId,
      status: "running",
      progress: 10,
      stage: "converting",
      warnings: [],
      stats: {},
      has_preview: false,
      created_at: nowSec,
      updated_at: nowSec,
    };

    const files = items.map((i) => ({ url: i.blobUrl, filename: i.filename }));
    meta.job_inputs[jobId] = { files, tool_id: toolId, options };
    meta.jobs.push(job);

    const outcome = await runStatelessConversion({
      files,
      tool_id: toolId,
      options,
      password: options.password,
      passwords: items.map((i) => i.password ?? null),
      cookieHeader,
    });

    await persistConvertedOutput({
      sessionHash: session.sessionHash,
      batchId,
      job,
      outcome,
      meta,
    });
  } else {
    for (const item of items) {
      const toolId = item.tool_id || body.tool_id;
      if (!toolId) {
        return NextResponse.json(
          { detail: `Missing tool_id for ${item.filename}` },
          { status: 400 }
        );
      }
      const jobId = crypto.randomUUID().replace(/-/g, "").slice(0, 16);
      const options = item.options || body.options || {};
      const job: JobRecord = {
        job_id: jobId,
        batch_id: batchId,
        filename: item.filename,
        input_filenames: [item.filename],
        source_format: item.source_format || "",
        tool_id: toolId,
        status: "running",
        progress: 10,
        stage: "converting",
        warnings: [],
        stats: {},
        has_preview: false,
        created_at: nowSec,
        updated_at: nowSec,
      };

      const files = [{ url: item.blobUrl, filename: item.filename }];
      meta.job_inputs[jobId] = { files, tool_id: toolId, options };
      meta.jobs.push(job);

      const outcome = await runStatelessConversion({
        files,
        tool_id: toolId,
        options,
        password: item.password ?? options.password,
        cookieHeader,
      });

      await persistConvertedOutput({
        sessionHash: session.sessionHash,
        batchId,
        job,
        outcome,
        meta,
      });
    }
  }

  recomputeBatchStatus(meta);
  await saveBatchMeta(meta);

  after(async () => {
    try {
      await cleanupExpiredBlobs();
    } catch {
      // Best-effort opportunistic cleanup
    }
  });

  const responsePayload = {
    batch_id: meta.batch_id,
    created_at: meta.created_at,
    expires_at: meta.expires_at,
    ttl_seconds: meta.ttl_seconds,
    status: meta.status,
    jobs: meta.jobs,
  };

  const res = NextResponse.json(responsePayload);
  return attachSessionCookieIfNeeded(res, session.cookieToSet);
}
