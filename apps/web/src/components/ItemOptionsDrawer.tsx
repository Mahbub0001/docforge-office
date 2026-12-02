"use client";

import { validateOptionalPageRanges } from "@/lib/validators";
import type {
  CapabilitiesResponse,
  ConversionOptions,
  ToolId,
} from "@/lib/types";

interface ItemOptionsDrawerProps {
  itemId: string;
  toolId: ToolId;
  options: ConversionOptions;
  totalPages?: number | null;
  capabilities: CapabilitiesResponse | null;
  onChange: (next: ConversionOptions, rangeError?: string | null) => void;
  hidePerFileRange?: boolean;
}

export function ItemOptionsDrawer({
  itemId,
  toolId,
  options,
  totalPages,
  capabilities,
  onChange,
  hidePerFileRange = false,
}: ItemOptionsDrawerProps) {
  const update = (patch: Partial<ConversionOptions>) => {
    const next = { ...options, ...patch };
    let rangeErr: string | null = null;
    if (next.page_range && next.page_range.trim().length > 0) {
      const check = validateOptionalPageRanges(next.page_range, totalPages);
      if (!check.valid) {
        rangeErr = check.error || "Invalid page range.";
      }
    }
    onChange(next, rangeErr);
  };

  const rangeCheck = validateOptionalPageRanges(options.page_range ?? "", totalPages);
  const rangeErrorId = `${itemId}-range-error`;
  const hasBanglaTesseract = capabilities?.ocr.tesseract_ben ?? false;

  return (
    <div className="mt-3 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)]/70 p-3.5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {toolId === "docx_to_pdf" && (
          <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 text-sm text-[var(--ink-primary)] sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(options.include_comments)}
              onChange={(e) => update({ include_comments: e.target.checked })}
              className="h-4 w-4 rounded border-[var(--border-hairline)] accent-[var(--accent-primary)]"
            />
            <span>Include comments and markup</span>
          </label>
        )}

        {toolId === "pptx_to_pdf" && (
          <>
            <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 text-sm text-[var(--ink-primary)]">
              <input
                type="checkbox"
                checked={Boolean(options.include_hidden_slides)}
                onChange={(e) => update({ include_hidden_slides: e.target.checked })}
                className="h-4 w-4 rounded border-[var(--border-hairline)] accent-[var(--accent-primary)]"
              />
              <span>Include hidden slides</span>
            </label>
            <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 text-sm text-[var(--ink-primary)]">
              <input
                type="checkbox"
                checked={Boolean(options.include_notes)}
                onChange={(e) => update({ include_notes: e.target.checked })}
                className="h-4 w-4 rounded border-[var(--border-hairline)] accent-[var(--accent-primary)]"
              />
              <span>Include speaker notes</span>
            </label>
          </>
        )}

        {toolId === "xlsx_to_pdf" && (
          <>
            <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 text-sm text-[var(--ink-primary)]">
              <input
                type="checkbox"
                checked={options.fit_to_page_width ?? true}
                onChange={(e) => update({ fit_to_page_width: e.target.checked })}
                className="h-4 w-4 rounded border-[var(--border-hairline)] accent-[var(--accent-primary)]"
              />
              <span>Fit columns to page width</span>
            </label>
            <div>
              <label
                htmlFor={`${itemId}-xlsx-orient`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Page orientation
              </label>
              <select
                id={`${itemId}-xlsx-orient`}
                value={options.orientation ?? "auto"}
                onChange={(e) =>
                  update({
                    orientation: e.target.value as ConversionOptions["orientation"],
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value="auto">Auto (wide sheets landscape)</option>
                <option value="portrait">Portrait</option>
                <option value="landscape">Landscape</option>
              </select>
            </div>
          </>
        )}

        {(toolId === "docx_to_pptx" || toolId === "pdf_to_pptx") && (
          <>
            <div>
              <label
                htmlFor={`${itemId}-slide-mode`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Slide mode
              </label>
              <select
                id={`${itemId}-slide-mode`}
                value={options.slide_mode ?? "smart_editable"}
                onChange={(e) =>
                  update({
                    slide_mode: e.target.value as ConversionOptions["slide_mode"],
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value="smart_editable">Smart Editable (structured)</option>
                <option value="exact_visual">Exact Visual (page slides)</option>
              </select>
            </div>

            {toolId === "docx_to_pptx" && (
              <>
                <div>
                  <label
                    htmlFor={`${itemId}-theme`}
                    className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
                  >
                    Slide theme
                  </label>
                  <select
                    id={`${itemId}-theme`}
                    value={options.theme ?? "corporate_slate"}
                    onChange={(e) =>
                      update({
                        theme: e.target.value as ConversionOptions["theme"],
                      })
                    }
                    className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
                  >
                    <option value="corporate_slate">Corporate Slate</option>
                    <option value="executive_navy">Executive Navy</option>
                    <option value="minimal_daylight">Minimal Daylight</option>
                  </select>
                </div>

                <div>
                  <label
                    htmlFor={`${itemId}-ratio`}
                    className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
                  >
                    Aspect ratio
                  </label>
                  <select
                    id={`${itemId}-ratio`}
                    value={options.aspect_ratio ?? "16:9"}
                    onChange={(e) =>
                      update({
                        aspect_ratio: e.target.value as ConversionOptions["aspect_ratio"],
                      })
                    }
                    className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
                  >
                    <option value="16:9">16:9 Widescreen</option>
                    <option value="4:3">4:3 Standard</option>
                  </select>
                </div>
              </>
            )}
          </>
        )}

        {(toolId === "pdf_to_docx" || toolId === "pdf_to_pptx") && (
          <>
            {toolId === "pdf_to_docx" && (
              <div>
                <label
                  htmlFor={`${itemId}-pdf-layout`}
                  className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
                >
                  Layout fidelity
                </label>
                <select
                  id={`${itemId}-pdf-layout`}
                  value={options.pdf_layout_mode ?? "auto"}
                  onChange={(e) =>
                    update({
                      pdf_layout_mode: e.target.value as ConversionOptions["pdf_layout_mode"],
                    })
                  }
                  className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
                >
                  <option value="auto">Auto (Smart layout)</option>
                  <option value="exact_layout">Exact layout (slides / cards)</option>
                  <option value="flowing">Flowing text (reports / essays)</option>
                </select>
              </div>
            )}

            <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 text-sm text-[var(--ink-primary)]">
              <input
                type="checkbox"
                checked={Boolean(options.ocr_enabled)}
                onChange={(e) => update({ ocr_enabled: e.target.checked })}
                className="h-4 w-4 rounded border-[var(--border-hairline)] accent-[var(--accent-primary)]"
              />
              <span>Enable OCR for scanned pages</span>
            </label>

            <div>
              <label
                htmlFor={`${itemId}-ocr-lang`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                OCR language
              </label>
              <select
                id={`${itemId}-ocr-lang`}
                value={options.ocr_language ?? "eng"}
                disabled={!options.ocr_enabled}
                onChange={(e) =>
                  update({
                    ocr_language: e.target.value as ConversionOptions["ocr_language"],
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)] disabled:opacity-50"
              >
                <option value="eng">English (Built-in RapidOCR)</option>
                <option value="ben+eng">Bangla + English (Tesseract)</option>
              </select>
            </div>
          </>
        )}

        {toolId === "pdf_to_images" && (
          <>
            <div>
              <label
                htmlFor={`${itemId}-img-fmt`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Image format
              </label>
              <select
                id={`${itemId}-img-fmt`}
                value={options.image_format ?? "png"}
                onChange={(e) =>
                  update({
                    image_format: e.target.value as ConversionOptions["image_format"],
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value="png">PNG (Lossless)</option>
                <option value="jpg">JPG (Compact)</option>
              </select>
            </div>
            <div>
              <label
                htmlFor={`${itemId}-dpi`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Resolution
              </label>
              <select
                id={`${itemId}-dpi`}
                value={options.dpi ?? 200}
                onChange={(e) =>
                  update({
                    dpi: Number(e.target.value) as 150 | 200 | 300,
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value={150}>150 DPI</option>
                <option value={200}>200 DPI</option>
                <option value={300}>300 DPI</option>
              </select>
            </div>
          </>
        )}

        {toolId === "images_to_pdf" && (
          <>
            <div>
              <label
                htmlFor={`${itemId}-page-size`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Page size
              </label>
              <select
                id={`${itemId}-page-size`}
                value={options.page_size ?? "a4"}
                onChange={(e) =>
                  update({
                    page_size: e.target.value as ConversionOptions["page_size"],
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value="a4">A4</option>
                <option value="letter">US Letter</option>
                <option value="fit">Fit to image</option>
              </select>
            </div>
            <div>
              <label
                htmlFor={`${itemId}-img-orient`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Orientation
              </label>
              <select
                id={`${itemId}-img-orient`}
                value={options.orientation ?? "auto"}
                onChange={(e) =>
                  update({
                    orientation: e.target.value as ConversionOptions["orientation"],
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value="auto">Auto match image</option>
                <option value="portrait">Portrait</option>
                <option value="landscape">Landscape</option>
              </select>
            </div>
            <div>
              <label
                htmlFor={`${itemId}-margin`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Margin
              </label>
              <select
                id={`${itemId}-margin`}
                value={options.margin_mm ?? 10}
                onChange={(e) =>
                  update({
                    margin_mm: Number(e.target.value) as 0 | 10 | 20,
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value={0}>0 mm (Edge to edge)</option>
                <option value={10}>10 mm</option>
                <option value={20}>20 mm</option>
              </select>
            </div>
          </>
        )}

        {toolId === "split_pdf" && (
          <>
            <div>
              <label
                htmlFor={`${itemId}-split-mode`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                Split method
              </label>
              <select
                id={`${itemId}-split-mode`}
                value={options.split_mode ?? "every_page"}
                onChange={(e) =>
                  update({
                    split_mode: e.target.value as ConversionOptions["split_mode"],
                  })
                }
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
              >
                <option value="every_page">Every page (ZIP)</option>
                <option value="ranges">Custom page ranges</option>
                <option value="fixed_chunk">Fixed pages per file</option>
              </select>
            </div>

            {options.split_mode === "fixed_chunk" && (
              <div>
                <label
                  htmlFor={`${itemId}-chunk`}
                  className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
                >
                  Pages per file
                </label>
                <input
                  id={`${itemId}-chunk`}
                  type="number"
                  min={1}
                  max={500}
                  value={options.split_chunk_size ?? 2}
                  onChange={(e) =>
                    update({ split_chunk_size: Math.max(1, Number(e.target.value) || 1) })
                  }
                  className="tabular-nums min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
                />
              </div>
            )}
          </>
        )}

        {toolId === "compress_pdf" && (
          <div>
            <label
              htmlFor={`${itemId}-compress`}
              className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
            >
              Compression preset
            </label>
            <select
              id={`${itemId}-compress`}
              value={options.compression_preset ?? "balanced"}
              onChange={(e) =>
                update({
                  compression_preset: e.target
                    .value as ConversionOptions["compression_preset"],
                })
              }
              className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)]"
            >
              <option value="high_quality">High quality (200 DPI)</option>
              <option value="balanced">Balanced (144 DPI)</option>
              <option value="maximum">Maximum compression (96 DPI)</option>
            </select>
          </div>
        )}

        {!hidePerFileRange &&
          (toolId === "pdf_to_docx" ||
            toolId === "pdf_to_pptx" ||
            toolId === "pdf_to_images" ||
            toolId === "merge_pdf" ||
            (toolId === "split_pdf" && options.split_mode === "ranges")) && (
            <div>
              <label
                htmlFor={`${itemId}-range`}
                className="mb-1 block text-xs font-semibold text-[var(--ink-secondary)]"
              >
                {toolId === "split_pdf" ? "Split ranges (required)" : "Page range (optional)"}
              </label>
              <input
                id={`${itemId}-range`}
                type="text"
                placeholder="e.g. 1-3, 5"
                value={options.page_range ?? ""}
                aria-invalid={!rangeCheck.valid}
                aria-describedby={!rangeCheck.valid ? rangeErrorId : undefined}
                onChange={(e) => update({ page_range: e.target.value })}
                className={`tabular-nums min-h-[44px] w-full rounded-md border bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)] ${
                  !rangeCheck.valid
                    ? "border-[var(--status-error)]"
                    : "border-[var(--border-hairline)]"
                }`}
              />
              {!rangeCheck.valid && (
                <p
                  id={rangeErrorId}
                  className="mt-1 text-xs font-medium text-[var(--status-error)]"
                >
                  {rangeCheck.error}
                </p>
              )}
            </div>
          )}
      </div>

      {(toolId === "pdf_to_docx" || toolId === "pdf_to_pptx") &&
        options.ocr_enabled &&
        options.ocr_language === "ben+eng" &&
        !hasBanglaTesseract && (
          <p className="mt-2.5 text-xs font-medium text-[var(--status-warn)]">
            Bangla OCR requires Tesseract locally (or use Web deployment). Switch to English
            (RapidOCR) for offline Windows processing without Tesseract.
          </p>
        )}
    </div>
  );
}
