import { describe, it, expect, vi, afterEach } from "vitest";
import { NextRequest } from "next/server";
import { GET as proxyGet } from "../app/api/engine/[...path]/route";

describe("Next.js API engine proxy route", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("streams response and forwards cookies and Set-Cookie headers", async () => {
    const upstreamResponse = new Response(JSON.stringify({ status: "ok" }), {
      status: 200,
      headers: {
        "content-type": "application/json",
        "set-cookie": "df_session=abc.123; Path=/; HttpOnly; SameSite=Lax",
      },
    });

    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(upstreamResponse);

    const req = new NextRequest("http://localhost:3000/api/engine/health?probe=1", {
      method: "GET",
      headers: {
        cookie: "df_session=existing.999",
      },
    });

    const res = await proxyGet(req, {
      params: Promise.resolve({ path: ["health"] }),
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8000/api/engine/health?probe=1",
      expect.objectContaining({
        method: "GET",
      })
    );
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ status: "ok" });
    expect(res.headers.get("set-cookie")).toContain("df_session=abc.123");
  });
});
