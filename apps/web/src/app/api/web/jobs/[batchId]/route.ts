import { del, get, list } from "@vercel/blob";
import JSZip from "jszip";
import { after, NextRequest, NextResponse } from "next/server";
import {
  cleanupExpiredBlobs,
  findBatchMetaAcrossSessions,
  getBatchMetaPathname,
  loadBatchMeta,
  persistConvertedOutput,
  recomputeBatchStatus,
  runStatelessConversion,
  runStatelessPreview,
  saveBatchMeta,
} from "@/lib/blob-jobs";
import { resolveOrCreateRequestSession } from "@/lib/session";
import { makeUniqueOutputFilename } from "@/lib/validators";

export const dynamic = "force-dynamic";

function buildContentDisposition(filename: string): string {
  const asciiFallback = filename.replace(/[^\x20-\x7e]/g, "_").replace(/"/g, "'");
  const encoded = encodeURIComponent(filename).replace(
    /['()*!]/g,
    (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`
  );
  return `attachment; filename="${asciiFallback}"; filename*=UTF-8''${encoded}`;
}

async function loadAuthorizedBatch(req: NextRequest, batchId: string) {
  const session = resolveOrCreateRequestSession(req);
  const owned = await loadBatchMeta(session.sessionHash, batchId);
  if (owned) {
    return { status: 200 as const, session, meta: owned };
  }

  const otherSessionMeta = await findBatchMetaAcrossSessions(batchId);
  if (otherSessionMeta) {
    return { status: 403 as const, session, meta: null };
  }

  return { status: 404 as const, session, meta: null };
}

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ batchId: string }> }
): Promise<NextResponse> {
  if (!process.env.BLOB_READ_WRITE_TOKEN) {
    return NextResponse.json(
      { detail: "BLOB_READ_WRITE_TOKEN is not configured." },
      { status: 503 }
    );
  }

  const { batchId } = await context.params;
  const auth = await loadAuthorizedBatch(req, batchId);
  if (auth.status === 403) {
    return NextResponse.json(
      { detail: "Forbidden: batch belongs to another browser session." },
      { status: 403 }
    );
  }
  if (auth.status === 404 || !auth.meta) {
    return NextResponse.json({ detail: "Batch not found." }, { status: 404 });
  }

  const meta = auth.meta;
  const action = req.nextUrl.searchParams.get("action");
  const jobId = req.nextUrl.searchParams.get("jobId");

  if (action === "download" && jobId) {
    const job = meta.jobs.find((j) => j.job_id === jobId);
    const outPath = meta.output_blob_pathnames[jobId];
    if (!job || !outPath) {
      return NextResponse.json({ detail: "Job output not found." }, { status: 404 });
    }
    const blobRes = await get(outPath, { access: "private", useCache: false });
    if (!blobRes || blobRes.statusCode !== 200 || !blobRes.stream) {
      return NextResponse.json({ detail: "Blob object missing." }, { status: 404 });
    }
    return new NextResponse(blobRes.stream, {
      status: 200,
      headers: {
        "content-type": job.output_content_type || "application/octet-stream",
        "content-disposition": buildContentDisposition(
          job.output_filename || "converted"
        ),
        "cache-control": "no-store",
      },
    });
  }

  if (action === "download-zip") {
    const zip = new JSZip();
    const usedNames = new Set<string>();

    for (const job of meta.jobs) {
      if (job.status !== "completed") continue;
      const outPath = meta.output_blob_pathnames[job.job_id];
      if (!outPath) continue;
      const blobRes = await get(outPath, { access: "private", useCache: false });
      if (!blobRes || blobRes.statusCode !== 200 || !blobRes.stream) continue;
      const arrayBuf = await new Response(blobRes.stream).arrayBuffer();
      const uniqueName = makeUniqueOutputFilename(
        job.output_filename || `${job.job_id}.bin`,
        usedNames
      );
      zip.file(uniqueName, arrayBuf);
    }

    const zipBytes = await zip.generateAsync({ type: "uint8array" });
    return new NextResponse(Buffer.from(zipBytes), {
      status: 200,
      headers: {
        "content-type": "application/zip",
        "content-disposition": buildContentDisposition(`docforge-${batchId}.zip`),
        "cache-control": "no-store",
      },
    });
  }

  if (action === "preview" && jobId) {
    const job = meta.jobs.find((j) => j.job_id === jobId);
    const outPath = meta.output_blob_pathnames[jobId];
    if (!job || !outPath) {
      return NextResponse.json({ detail: "Preview target not found." }, { status: 404 });
    }
    if (meta.preview_cache[jobId]) {
      return NextResponse.json(meta.preview_cache[jobId]);
    }
    const preview = await runStatelessPreview({
      blobPathnameOrUrl: outPath,
      filename: job.output_filename || job.filename,
      cookieHeader: req.headers.get("cookie") || undefined,
    });
    if (!preview) {
      return NextResponse.json(
        { detail: "Preview generation failed." },
        { status: 502 }
      );
    }
    meta.preview_cache[jobId] = preview;
    await saveBatchMeta(meta);
    return NextResponse.json(preview);
  }

  return NextResponse.json({
    batch_id: meta.batch_id,
    created_at: meta.created_at,
    expires_at: meta.expires_at,
    ttl_seconds: meta.ttl_seconds,
    status: meta.status,
    jobs: meta.jobs,
  });
}

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ batchId: string }> }
): Promise<NextResponse> {
  if (!process.env.BLOB_READ_WRITE_TOKEN) {
    return NextResponse.json(
      { detail: "BLOB_READ_WRITE_TOKEN is not configured." },
      { status: 503 }
    );
  }

  const { batchId } = await context.params;
  const auth = await loadAuthorizedBatch(req, batchId);
  if (auth.status === 403) {
    return NextResponse.json(
      { detail: "Forbidden: batch belongs to another browser session." },
      { status: 403 }
    );
  }
  if (auth.status === 404 || !auth.meta) {
    return NextResponse.json({ detail: "Batch not found." }, { status: 404 });
  }

  const meta = auth.meta;
  const body = (await req.json()) as {
    jobId: string;
    password: string;
    fileIndex?: number;
  };
  const job = meta.jobs.find((j) => j.job_id === body.jobId);
  const inputSpec = meta.job_inputs[body.jobId];
  if (!job || !inputSpec) {
    return NextResponse.json({ detail: "Job not found." }, { status: 404 });
  }

  const passwords = inputSpec.files.map((_, idx) =>
    idx === (body.fileIndex ?? 0) ? body.password : null
  );

  const outcome = await runStatelessConversion({
    files: inputSpec.files,
    tool_id: inputSpec.tool_id,
    options: inputSpec.options,
    password: body.password,
    passwords,
    cookieHeader: req.headers.get("cookie") || undefined,
  });

  if (outcome.needsPassword) {
    return NextResponse.json(
      {
        code: "invalid_password",
        detail: outcome.error || "Incorrect password.",
      },
      { status: 422 }
    );
  }

  await persistConvertedOutput({
    sessionHash: auth.session.sessionHash,
    batchId,
    job,
    outcome,
    meta,
  });
  recomputeBatchStatus(meta);
  await saveBatchMeta(meta);

  return NextResponse.json(job);
}

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ batchId: string }> }
): Promise<NextResponse> {
  if (!process.env.BLOB_READ_WRITE_TOKEN) {
    return NextResponse.json(
      { detail: "BLOB_READ_WRITE_TOKEN is not configured." },
      { status: 503 }
    );
  }

  const { batchId } = await context.params;
  const auth = await loadAuthorizedBatch(req, batchId);
  if (auth.status === 403) {
    return NextResponse.json(
      { detail: "Forbidden: batch belongs to another browser session." },
      { status: 403 }
    );
  }
  if (auth.status === 404 || !auth.meta) {
    return NextResponse.json({ detail: "Batch not found." }, { status: 404 });
  }

  const meta = auth.meta;
  const toDelete = new Set<string>([
    getBatchMetaPathname(meta.session_hash, batchId),
    ...meta.input_blob_urls,
    ...Object.values(meta.output_blob_pathnames),
  ]);

  const prefixPage = await list({
    prefix: `docforge/${meta.session_hash}/batches/${batchId}/`,
    limit: 1000,
  });
  for (const b of prefixPage.blobs) {
    toDelete.add(b.url);
  }

  if (toDelete.size > 0) {
    await del([...toDelete]);
  }

  after(async () => {
    try {
      await cleanupExpiredBlobs();
    } catch {
      // Best-effort cleanup
    }
  });

  return NextResponse.json({ deleted: true, batch_id: batchId });
}
