import { describe, it, expect } from "vitest";
import { validatePageRanges, validateUploadSize, makeUniqueOutputFilename } from "../lib/validators";
import { getCompatibleTargets } from "../lib/tools";

describe("validators & tool mapping", () => {
  it("validates split/extract page ranges", () => {
    expect(validatePageRanges("1-3, 5", 6)).toEqual({
      valid: true,
      pages: [1, 2, 3, 5],
    });
    expect(validatePageRanges("5-2", 6).valid).toBe(false);
    expect(validatePageRanges("0-2", 6).valid).toBe(false);
    expect(validatePageRanges("1-99", 6).valid).toBe(false);
    expect(validatePageRanges("abc", 6).valid).toBe(false);
    expect(validatePageRanges("", 6).valid).toBe(false);
  });

  it("blocks >4MB uploads upfront when storage_mode is stateless_direct", () => {
    const tooBig = 5 * 1024 * 1024;
    const res = validateUploadSize(tooBig, "stateless_direct", 100);
    expect(res.allowed).toBe(false);
    expect(res.reason).toContain("4 MB");
    expect(validateUploadSize(tooBig, "local", 100).allowed).toBe(true);
    expect(validateUploadSize(tooBig, "vercel_blob", 100).allowed).toBe(true);
    expect(validateUploadSize(0, "local", 100).allowed).toBe(false);
  });

  it("maps compatible targets per extension and excludes multi-file-only merge_pdf", () => {
    expect(getCompatibleTargets("docx").map((t) => t.id)).toEqual([
      "docx_to_pdf",
      "docx_to_pptx",
    ]);
    const pdfTargets = getCompatibleTargets("pdf").map((t) => t.id);
    expect(pdfTargets).toContain("pdf_to_docx");
    expect(pdfTargets).not.toContain("merge_pdf");
    expect(getCompatibleTargets("xlsx").map((t) => t.id)).toEqual(["xlsx_to_pdf"]);
    expect(getCompatibleTargets("png").map((t) => t.id)).toEqual(["images_to_pdf"]);
  });

  it("deduplicates colliding output filenames cleanly", () => {
    const used = new Set<string>();
    expect(makeUniqueOutputFilename("report.pdf", used)).toBe("report.pdf");
    expect(makeUniqueOutputFilename("report.pdf", used)).toBe("report (2).pdf");
    expect(makeUniqueOutputFilename("report.pdf", used)).toBe("report (3).pdf");
  });
});
