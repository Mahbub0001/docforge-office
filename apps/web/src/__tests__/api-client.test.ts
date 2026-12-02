import { describe, it, expect, vi, afterEach } from "vitest";
import JSZip from "jszip";
import { DocForgeClient } from "../lib/api-client";
import type { QueueItem } from "../lib/types";

describe("DocForgeClient transport modes", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("handles stateless_direct conversion and X-Docforge-Meta parsing", async () => {
    const payload = new Uint8Array([0x25, 0x50, 0x44, 0x46]); // %PDF
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(payload, {
        status: 200,
        headers: {
          "content-type": "application/pdf",
          "x-docforge-meta": JSON.stringify({
            output_filename: "quarterly.pdf",
            content_type: "application/pdf",
            size_bytes: 4,
            stats: { page_count: 2 },
            warnings: [],
          }),
        },
      })
    );

    const client = new DocForgeClient();
    const file = new File(["docx"], "quarterly.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });

    const result = await client.convertStatelessDirect({
      files: [file],
      toolId: "docx_to_pdf",
      options: { include_comments: false },
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/engine/stateless/convert",
      expect.objectContaining({ method: "POST" })
    );
    expect(result.ok).toBe(true);
    expect(result.outputFilename).toBe("quarterly.pdf");
    expect(result.stats).toEqual({ page_count: 2 });
  });

  it("surfaces 422 needs_password cleanly in stateless_direct mode", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          code: "needs_password",
          encryption_kind: "ooxml",
          detail: "Password required to unlock Office file.",
          file_index: 0,
        }),
        { status: 422, headers: { "content-type": "application/json" } }
      )
    );

    const client = new DocForgeClient();
    const file = new File(["enc"], "secret.docx");
    const result = await client.convertStatelessDirect({
      files: [file],
      toolId: "docx_to_pdf",
      options: {},
    });

    expect(result.ok).toBe(false);
    expect(result.needsPassword).toBe(true);
    expect(result.encryptionKind).toBe("ooxml");
  });

  it("builds collision-safe client-side ZIPs for stateless downloads", async () => {
    const client = new DocForgeClient();
    const makeCompletedItem = (localId: string, outName: string, body: string): QueueItem => ({
      localId,
      file: new File(["x"], outName),
      filename: outName,
      sizeBytes: 1,
      detectedFormat: "pdf",
      targetTool: "docx_to_pdf",
      options: {},
      inspecting: false,
      inspection: null,
      status: "completed",
      progress: 100,
      outputFilename: outName,
      memoryBlob: new Blob([body], { type: "application/pdf" }),
      warnings: [],
    });

    const zipBlob = await client.buildClientSideZip([
      makeCompletedItem("1", "report.pdf", "first"),
      makeCompletedItem("2", "report.pdf", "second"),
    ]);

    const buf = await zipBlob.arrayBuffer();
    const parsed = await JSZip.loadAsync(buf);
    expect(Object.keys(parsed.files).sort()).toEqual(["report (2).pdf", "report.pdf"]);
  });
});
