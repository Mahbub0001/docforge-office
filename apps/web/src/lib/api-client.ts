import { upload } from "@vercel/blob/client";
import JSZip from "jszip";
import type {
  BatchRecord,
  CapabilitiesResponse,
  ConversionOptions,
  ConversionStats,
  EncryptionKind,
  InspectFileResult,
  JobRecord,
  PreviewResponse,
  QueueItem,
  StorageMode,
  ToolId,
} from "./types";
import { makeUniqueOutputFilename, STATELESS_DIRECT_MAX_BYTES } from "./validators";

export interface StatelessConvertResult {
  ok: boolean;
  needsPassword?: boolean;
  encryptionKind?: EncryptionKind;
  needsPasswordFileIndex?: number | null;
  error?: string;
  blob?: Blob;
  objectUrl?: string;
  outputFilename?: string;
  contentType?: string;
  sizeBytes?: number;
  stats?: ConversionStats;
  warnings?: string[];
}

function sanitizeClientFilename(name: string): string {
  const base = name.split(/[\\/]/).pop() || "document";
  return base.replace(/[\x00-\x1f<>:"|?*]/g, "_");
}

function parseContentDispositionFilename(header: string | null): string | null {
  if (!header) return null;
  const utf8Match = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  if (utf8Match) {
    try {
      return decodeURIComponent(utf8Match[1].trim().replace(/^"|"$/g, ""));
    } catch {
      // fall through
    }
  }
  const basicMatch = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
  return basicMatch ? basicMatch[1].trim() : null;
}

export class DocForgeClient {
  private cachedUploadPrefix: string | null = null;

  async fetchCapabilities(): Promise<CapabilitiesResponse> {
    const res = await fetch("/api/engine/capabilities", {
      method: "GET",
      cache: "no-store",
      credentials: "same-origin",
    });
    if (!res.ok) {
      throw new Error(`Engine capabilities failed (${res.status})`);
    }
    return (await res.json()) as CapabilitiesResponse;
  }

  private async getBlobUploadPrefix(): Promise<string> {
    if (this.cachedUploadPrefix) return this.cachedUploadPrefix;
    const res = await fetch("/api/blob/upload", {
      method: "GET",
      cache: "no-store",
      credentials: "same-origin",
    });
    if (!res.ok) {
      throw new Error("Could not initialize private Vercel Blob upload session.");
    }
    const data = (await res.json()) as { uploadPrefix: string };
    this.cachedUploadPrefix = data.uploadPrefix;
    return data.uploadPrefix;
  }

  async uploadToPrivateBlob(file: File): Promise<string> {
    const prefix = await this.getBlobUploadPrefix();
    const safeName = sanitizeClientFilename(file.name);
    const result = await upload(`${prefix}/${safeName}`, file, {
      access: "private",
      handleUploadUrl: "/api/blob/upload",
      contentType: file.type || "application/octet-stream",
      multipart: file.size > 4 * 1024 * 1024,
    });
    return result.url;
  }

  async inspectFiles(
    files: File[],
    storageMode: StorageMode
  ): Promise<{ results: InspectFileResult[]; blobUrls: (string | undefined)[] }> {
    if (files.length === 0) return { results: [], blobUrls: [] };

    if (storageMode === "vercel_blob") {
      const blobUrls = await Promise.all(
        files.map((file) => this.uploadToPrivateBlob(file))
      );
      const res = await fetch("/api/web/jobs", {
        method: "POST",
        headers: { "content-type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          action: "inspect",
          files: files.map((file, idx) => ({
            url: blobUrls[idx],
            filename: file.name,
          })),
        }),
      });
      if (!res.ok) {
        const msg = await res.text().catch(() => "Inspection failed");
        throw new Error(msg);
      }
      const data = (await res.json()) as { files: InspectFileResult[] };
      return { results: data.files, blobUrls };
    }

    const form = new FormData();
    for (const file of files) {
      form.append("files", file, file.name);
    }
    const res = await fetch("/api/engine/inspect", {
      method: "POST",
      credentials: "same-origin",
      body: form,
    });
    if (!res.ok) {
      const msg = await res.text().catch(() => "Inspection failed");
      throw new Error(msg);
    }
    const data = (await res.json()) as { files: InspectFileResult[] };
    return { results: data.files, blobUrls: files.map(() => undefined) };
  }

  async submitLocalBatch(params: {
    mode: "per_file" | "combined";
    toolId?: ToolId;
    options?: ConversionOptions;
    items: QueueItem[];
  }): Promise<BatchRecord> {
    const form = new FormData();
    for (const item of params.items) {
      form.append("files", item.file, item.filename);
    }

    const manifest =
      params.mode === "combined"
        ? {
            mode: "combined",
            tool_id: params.toolId,
            options: {
              ...(params.options || {}),
              per_file_ranges: params.items.map((it) => it.options.page_range || null),
              passwords: params.items.map((it) => it.password || null),
            },
            items: [],
          }
        : {
            mode: "per_file",
            items: params.items.map((it) => ({
              tool_id: it.targetTool,
              options: it.options,
              password: it.password || null,
            })),
          };

    form.append("manifest", JSON.stringify(manifest));

    const res = await fetch("/api/engine/batches", {
      method: "POST",
      credentials: "same-origin",
      body: form,
    });
    if (!res.ok) {
      const text = await res.text().catch(() => "Batch creation failed");
      throw new Error(text);
    }
    return (await res.json()) as BatchRecord;
  }

  subscribeBatchEvents(
    batchId: string,
    onBatch: (batch: BatchRecord) => void,
    onDone?: () => void
  ): () => void {
    let closed = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;
    let eventSource: EventSource | null = null;

    const cleanup = () => {
      closed = true;
      if (eventSource) {
        eventSource.close();
        eventSource = null;
      }
      if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    };

    const handleBatchPayload = (batch: BatchRecord) => {
      onBatch(batch);
      if (
        batch.status === "completed" ||
        batch.status === "partial" ||
        batch.status === "failed"
      ) {
        const stillWorking = batch.jobs.some(
          (j) => j.status === "queued" || j.status === "inspecting" || j.status === "running"
        );
        if (!stillWorking) {
          cleanup();
          onDone?.();
        }
      }
    };

    const startPolling = () => {
      if (closed || pollTimer) return;
      pollTimer = setInterval(async () => {
        if (closed) return;
        try {
          const res = await fetch(`/api/engine/batches/${batchId}`, {
            cache: "no-store",
            credentials: "same-origin",
          });
          if (res.ok) {
            const batch = (await res.json()) as BatchRecord;
            handleBatchPayload(batch);
          }
        } catch {
          // retry next tick
        }
      }, 1000);
    };

    if (typeof EventSource !== "undefined") {
      eventSource = new EventSource(`/api/engine/batches/${batchId}/events`);
      eventSource.onmessage = (event) => {
        if (closed) return;
        try {
          const parsed = JSON.parse(event.data) as {
            type?: string;
            batch?: BatchRecord;
          };
          if (parsed.batch) {
            handleBatchPayload(parsed.batch);
          }
        } catch {
          // ignore malformed heartbeat
        }
      };
      eventSource.onerror = () => {
        if (eventSource) {
          eventSource.close();
          eventSource = null;
        }
        startPolling();
      };
    } else {
      startPolling();
    }

    return cleanup;
  }

  async submitVercelBlobBatch(params: {
    mode: "per_file" | "combined";
    toolId?: ToolId;
    options?: ConversionOptions;
    items: QueueItem[];
  }): Promise<BatchRecord> {
    const uploadedItems = await Promise.all(
      params.items.map(async (item) => ({
        filename: item.filename,
        blobUrl: item.blobUrl || (await this.uploadToPrivateBlob(item.file)),
        source_format: item.detectedFormat,
        tool_id: item.targetTool || params.toolId,
        options:
          params.mode === "combined" ? params.options || item.options : item.options,
        password: item.password || null,
      }))
    );

    const combinedOptions =
      params.mode === "combined"
        ? {
            ...(params.options || {}),
            per_file_ranges: params.items.map((it) => it.options.page_range || null),
            passwords: params.items.map((it) => it.password || null),
          }
        : params.options;

    const res = await fetch("/api/web/jobs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({
        action: "create_batch",
        mode: params.mode,
        tool_id: params.toolId,
        options: combinedOptions,
        items: uploadedItems,
      }),
    });

    if (!res.ok) {
      const msg = await res.text().catch(() => "Vercel Blob batch failed");
      throw new Error(msg);
    }

    return (await res.json()) as BatchRecord;
  }

  async convertStatelessDirect(params: {
    files: File[];
    toolId: ToolId;
    options: ConversionOptions;
    password?: string | null;
    passwords?: (string | null)[] | null;
  }): Promise<StatelessConvertResult> {
    const form = new FormData();
    for (const file of params.files) {
      form.append("files", file, file.name);
    }
    form.append("tool_id", params.toolId);
    form.append(
      "options",
      JSON.stringify({
        ...params.options,
        password: params.password ?? params.options.password ?? null,
        passwords: params.passwords ?? params.options.passwords ?? null,
      })
    );
    if (params.password) {
      form.append("password", params.password);
    }

    const res = await fetch("/api/engine/stateless/convert", {
      method: "POST",
      credentials: "same-origin",
      body: form,
    });

    if (res.status === 422) {
      const payload = (await res.json().catch(() => ({}))) as {
        code?: string;
        encryption_kind?: EncryptionKind;
        detail?: string;
        file_index?: number | null;
      };
      if (payload.code === "needs_password" || payload.code === "invalid_password") {
        return {
          ok: false,
          needsPassword: true,
          encryptionKind: payload.encryption_kind || "pdf",
          needsPasswordFileIndex: payload.file_index ?? 0,
          error: payload.detail || "Password required to unlock file.",
        };
      }
      return {
        ok: false,
        error: payload.detail || "Validation error during conversion.",
      };
    }

    if (!res.ok) {
      const text = await res.text().catch(() => "Conversion failed");
      return { ok: false, error: text || `Engine returned ${res.status}` };
    }

    const metaHeader = res.headers.get("x-docforge-meta");
    let meta: {
      output_filename?: string;
      content_type?: string;
      size_bytes?: number;
      stats?: ConversionStats;
      warnings?: string[];
    } = {};
    if (metaHeader) {
      try {
        meta = JSON.parse(metaHeader) as typeof meta;
      } catch {
        meta = {};
      }
    }

    const blob = await res.blob();
    const outputFilename =
      meta.output_filename ||
      parseContentDispositionFilename(res.headers.get("content-disposition")) ||
      `converted_${params.toolId}`;
    const contentType =
      meta.content_type ||
      res.headers.get("content-type") ||
      blob.type ||
      "application/octet-stream";

    const typedBlob = new Blob([blob], { type: contentType });
    const objectUrl =
      typeof URL !== "undefined" && typeof URL.createObjectURL === "function"
        ? URL.createObjectURL(typedBlob)
        : undefined;

    return {
      ok: true,
      blob: typedBlob,
      objectUrl,
      outputFilename,
      contentType,
      sizeBytes: meta.size_bytes ?? typedBlob.size,
      stats: meta.stats || {},
      warnings: meta.warnings || [],
    };
  }

  async unlockJob(params: {
    storageMode: StorageMode;
    batchId: string;
    jobId: string;
    password: string;
    fileIndex?: number;
  }): Promise<JobRecord> {
    if (params.storageMode === "vercel_blob") {
      const res = await fetch(`/api/web/jobs/${params.batchId}`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({
          jobId: params.jobId,
          password: params.password,
          fileIndex: params.fileIndex ?? 0,
        }),
      });
      if (res.status === 422) {
        const err = (await res.json().catch(() => ({}))) as { detail?: string };
        throw new Error(err.detail || "Incorrect password.");
      }
      if (!res.ok) {
        throw new Error(`Unlock failed (${res.status})`);
      }
      return (await res.json()) as JobRecord;
    }

    const res = await fetch(`/api/engine/jobs/${params.jobId}/unlock`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({
        password: params.password,
        file_index: params.fileIndex ?? 0,
      }),
    });

    if (res.status === 422) {
      const err = (await res.json().catch(() => ({}))) as { detail?: string };
      throw new Error(err.detail || "Incorrect password.");
    }
    if (!res.ok) {
      throw new Error(`Unlock failed (${res.status})`);
    }
    return (await res.json()) as JobRecord;
  }

  async fetchPreview(params: {
    item: QueueItem;
    storageMode: StorageMode;
  }): Promise<PreviewResponse> {
    const { item, storageMode } = params;

    if (storageMode === "local" && item.backendJobId) {
      const res = await fetch(`/api/engine/jobs/${item.backendJobId}/preview`, {
        cache: "no-store",
        credentials: "same-origin",
      });
      if (!res.ok) {
        throw new Error(`Preview unavailable (${res.status})`);
      }
      const data = (await res.json()) as PreviewResponse;
      return {
        ...data,
        output_filename: item.outputFilename,
        content_type: item.outputContentType,
      };
    }

    if (storageMode === "vercel_blob" && item.backendBatchId && item.backendJobId) {
      const res = await fetch(
        `/api/web/jobs/${item.backendBatchId}?action=preview&jobId=${encodeURIComponent(item.backendJobId)}`,
        { cache: "no-store", credentials: "same-origin" }
      );
      if (!res.ok) {
        throw new Error(`Preview unavailable (${res.status})`);
      }
      const data = (await res.json()) as PreviewResponse;
      return {
        ...data,
        output_filename: item.outputFilename,
        content_type: item.outputContentType,
        warnings: data.warnings?.length ? data.warnings : item.warnings,
        stats: Object.keys(data.stats || {}).length ? data.stats : item.stats || {},
      };
    }

    // stateless_direct in-memory preview
    if (item.memoryBlob && item.memoryBlob.size <= STATELESS_DIRECT_MAX_BYTES) {
      const form = new FormData();
      form.append("file", item.memoryBlob, item.outputFilename || "preview.bin");
      const res = await fetch("/api/engine/stateless/preview", {
        method: "POST",
        credentials: "same-origin",
        body: form,
      });
      if (res.ok) {
        const data = (await res.json()) as PreviewResponse;
        return {
          ...data,
          output_filename: item.outputFilename,
          content_type: item.outputContentType,
          pdf_object_url:
            item.outputContentType === "application/pdf"
              ? item.memoryDownloadUrl
              : undefined,
          warnings: data.warnings?.length ? data.warnings : item.warnings,
          stats: Object.keys(data.stats || {}).length ? data.stats : item.stats || {},
        };
      }
    }

    return {
      kind: "doc_summary",
      total_pages: 1,
      rendered_pages: 0,
      pages: [],
      slides: [],
      paragraphs: [
        `Output file ready: ${item.outputFilename || "converted file"}`,
      ],
      warnings: item.warnings,
      stats: item.stats || {},
      output_filename: item.outputFilename,
      content_type: item.outputContentType,
      pdf_object_url:
        item.outputContentType === "application/pdf"
          ? item.memoryDownloadUrl
          : undefined,
    };
  }

  getDownloadUrl(item: QueueItem, storageMode: StorageMode): string | null {
    if (storageMode === "local" && item.backendJobId) {
      return `/api/engine/jobs/${item.backendJobId}/download`;
    }
    if (storageMode === "vercel_blob" && item.backendBatchId && item.backendJobId) {
      return `/api/web/jobs/${item.backendBatchId}?action=download&jobId=${encodeURIComponent(item.backendJobId)}`;
    }
    return item.memoryDownloadUrl || null;
  }

  getBatchZipUrl(batchId: string, storageMode: StorageMode): string | null {
    if (storageMode === "local") {
      return `/api/engine/batches/${batchId}/download-zip`;
    }
    if (storageMode === "vercel_blob") {
      return `/api/web/jobs/${batchId}?action=download-zip`;
    }
    return null;
  }

  async buildClientSideZip(items: QueueItem[]): Promise<Blob> {
    const zip = new JSZip();
    const used = new Set<string>();

    for (const item of items) {
      if (item.status !== "completed" || !item.memoryBlob) continue;
      const uniqueName = makeUniqueOutputFilename(
        item.outputFilename || `${item.filename}.out`,
        used
      );
      zip.file(uniqueName, item.memoryBlob);
    }

    return zip.generateAsync({ type: "blob" });
  }

  async wipeBatch(batchId: string, storageMode: StorageMode): Promise<void> {
    if (storageMode === "local") {
      await fetch(`/api/engine/batches/${batchId}`, {
        method: "DELETE",
        credentials: "same-origin",
      });
    } else if (storageMode === "vercel_blob") {
      await fetch(`/api/web/jobs/${batchId}`, {
        method: "DELETE",
        credentials: "same-origin",
      });
    }
  }
}

export const docforgeClient = new DocForgeClient();
