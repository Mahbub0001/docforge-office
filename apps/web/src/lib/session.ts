import crypto from "node:crypto";
import { cookies } from "next/headers";
import type { NextRequest, NextResponse } from "next/server";

export const SESSION_COOKIE_NAME = "df_session";

const SESSION_TOKEN_RE = /^([A-Za-z0-9_-]{8,128})\.([a-f0-9]{64})$/;
const EPHEMERAL_SECRET = crypto.randomBytes(32).toString("hex");

function getSigningSecret(): string {
  return process.env.DOCFORGE_SESSION_SECRET || EPHEMERAL_SECRET;
}

export function signSessionId(sessionId: string, secret = getSigningSecret()): string {
  const mac = crypto
    .createHmac("sha256", secret)
    .update(sessionId, "utf8")
    .digest("hex");
  return `${sessionId}.${mac}`;
}

export function extractVerifiedSessionId(rawCookie: string | undefined): string | null {
  if (!rawCookie) return null;
  const match = SESSION_TOKEN_RE.exec(rawCookie.trim());
  if (!match) return null;
  const [, sessionId, providedMac] = match;

  // When an explicit shared secret is configured across Next.js and FastAPI, enforce HMAC verification.
  const explicitSecret = process.env.DOCFORGE_SESSION_SECRET;
  if (explicitSecret) {
    const expectedMac = crypto
      .createHmac("sha256", explicitSecret)
      .update(sessionId, "utf8")
      .digest("hex");
    const a = Buffer.from(providedMac, "hex");
    const b = Buffer.from(expectedMac, "hex");
    if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) {
      return null;
    }
  }

  return sessionId;
}

export function hashSessionForBlobPrefix(sessionId: string): string {
  return crypto
    .createHash("sha256")
    .update(`docforge-blob:${sessionId}`, "utf8")
    .digest("hex")
    .slice(0, 32);
}

export async function getSessionFromCookies(): Promise<{
  sessionId: string | null;
  sessionHash: string | null;
}> {
  const store = await cookies();
  const raw = store.get(SESSION_COOKIE_NAME)?.value;
  const sessionId = extractVerifiedSessionId(raw);
  if (!sessionId) {
    return { sessionId: null, sessionHash: null };
  }
  return {
    sessionId,
    sessionHash: hashSessionForBlobPrefix(sessionId),
  };
}

export function resolveOrCreateRequestSession(req: NextRequest): {
  sessionId: string;
  sessionHash: string;
  cookieToSet: string | null;
} {
  const raw = req.cookies.get(SESSION_COOKIE_NAME)?.value;
  const existing = extractVerifiedSessionId(raw);
  if (existing) {
    return {
      sessionId: existing,
      sessionHash: hashSessionForBlobPrefix(existing),
      cookieToSet: null,
    };
  }
  const sessionId = crypto.randomBytes(24).toString("base64url");
  return {
    sessionId,
    sessionHash: hashSessionForBlobPrefix(sessionId),
    cookieToSet: signSessionId(sessionId),
  };
}

export function attachSessionCookieIfNeeded(
  res: NextResponse,
  cookieToSet: string | null
): NextResponse {
  if (cookieToSet) {
    const ttl = Number(process.env.DOCFORGE_JOB_TTL_SECONDS || "1200");
    res.cookies.set(SESSION_COOKIE_NAME, cookieToSet, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.VERCEL === "1" || process.env.NODE_ENV === "production",
      path: "/",
      maxAge: Math.max(3600, ttl * 6),
    });
  }
  return res;
}
