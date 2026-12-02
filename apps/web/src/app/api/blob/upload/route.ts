import { handleUpload, type HandleUploadBody } from "@vercel/blob/client";
import { NextRequest, NextResponse } from "next/server";
import {
  attachSessionCookieIfNeeded,
  resolveOrCreateRequestSession,
} from "@/lib/session";

export const dynamic = "force-dynamic";

const ALLOWED_UPLOAD_CONTENT_TYPES = [
  "application/pdf",
  "application/msword",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/vnd.ms-powerpoint",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  "application/vnd.ms-excel",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/bmp",
  "image/tiff",
  "application/octet-stream",
];

export async function GET(req: NextRequest): Promise<NextResponse> {
  if (!process.env.BLOB_READ_WRITE_TOKEN) {
    return NextResponse.json(
      { error: "Private Vercel Blob is not configured on this deployment." },
      { status: 503 }
    );
  }
  const session = resolveOrCreateRequestSession(req);
  const res = NextResponse.json({
    uploadPrefix: `docforge/${session.sessionHash}/uploads`,
  });
  return attachSessionCookieIfNeeded(res, session.cookieToSet);
}

export async function POST(req: NextRequest): Promise<NextResponse> {
  if (!process.env.BLOB_READ_WRITE_TOKEN) {
    return NextResponse.json(
      { error: "Private Vercel Blob is not configured on this deployment." },
      { status: 503 }
    );
  }

  const body = (await req.json()) as HandleUploadBody;
  const session = resolveOrCreateRequestSession(req);
  const maxFileMb = Number(process.env.DOCFORGE_MAX_FILE_MB || "100");
  const maxBytes =
    (Number.isFinite(maxFileMb) && maxFileMb > 0 ? maxFileMb : 100) * 1024 * 1024;

  try {
    const jsonResponse = await handleUpload({
      body,
      request: req,
      onBeforeGenerateToken: async (pathname) => {
        const expectedPrefix = `docforge/${session.sessionHash}/uploads/`;
        if (!pathname.startsWith(expectedPrefix) || pathname.includes("..")) {
          throw new Error("Upload pathname outside active browser session scope.");
        }

        return {
          allowedContentTypes: ALLOWED_UPLOAD_CONTENT_TYPES,
          maximumSizeInBytes: maxBytes,
          addRandomSuffix: true,
          allowOverwrite: false,
          validUntil: Date.now() + 15 * 60 * 1000,
          tokenPayload: JSON.stringify({
            sessionHash: session.sessionHash,
          }),
        };
      },
      onUploadCompleted: async () => {
        // Upload completion tracked via batch orchestration in /api/web/jobs
      },
    });

    const res = NextResponse.json(jsonResponse);
    return attachSessionCookieIfNeeded(res, session.cookieToSet);
  } catch (err) {
    const message = err instanceof Error ? err.message : "Upload token failed";
    return NextResponse.json({ error: message }, { status: 400 });
  }
}
