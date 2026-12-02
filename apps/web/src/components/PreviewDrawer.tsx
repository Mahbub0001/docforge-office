"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Download,
  FileText,
  Image as ImageIcon,
  Table2,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { formatBytes } from "@/lib/validators";
import type { PreviewResponse } from "@/lib/types";

interface PreviewDrawerProps {
  open: boolean;
  loading: boolean;
  error: string | null;
  preview: PreviewResponse | null;
  downloadUrl: string | null;
  filename: string;
  onClose: () => void;
}

export function PreviewDrawer({
  open,
  loading,
  error,
  preview,
  downloadUrl,
  filename,
  onClose,
}: PreviewDrawerProps) {
  const [zoomPercent, setZoomPercent] = useState(100);

  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open, onClose]);

  if (!open) return null;

  const stats = preview?.stats;
  const hasCompressionStats =
    typeof stats?.original_bytes === "number" &&
    typeof stats?.compressed_bytes === "number";

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#0F172A]/45"
      role="dialog"
      aria-modal="true"
      aria-labelledby="preview-drawer-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-2xl flex-col border-l border-[var(--border-hairline)] bg-[var(--bg-surface)]">
        {/* Header */}
        <div className="flex items-center justify-between gap-3 border-b border-[var(--border-hairline)] px-5 py-3.5">
          <div className="min-w-0">
            <h2
              id="preview-drawer-title"
              className="font-display truncate text-base font-semibold text-[var(--ink-primary)]"
            >
              {filename}
            </h2>
            {preview && (
              <p className="tabular-nums text-xs text-[var(--ink-secondary)]">
                {preview.kind === "slides_summary"
                  ? `${preview.slides.length || stats?.slide_count || 0} slides`
                  : `${preview.total_pages} ${preview.total_pages === 1 ? "page" : "pages"}`}
              </p>
            )}
          </div>

          <div className="flex items-center gap-2">
            {preview?.kind === "images" && preview.pages.length > 0 && (
              <div className="hidden items-center gap-1 rounded-md border border-[var(--border-hairline)] px-1 sm:flex">
                <button
                  type="button"
                  onClick={() => setZoomPercent((z) => Math.max(60, z - 20))}
                  aria-label="Zoom out preview"
                  className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center text-[var(--ink-primary)]"
                >
                  <ZoomOut className="h-4 w-4" aria-hidden="true" />
                </button>
                <span className="tabular-nums px-1 text-xs font-semibold text-[var(--ink-secondary)]">
                  {zoomPercent}%
                </span>
                <button
                  type="button"
                  onClick={() => setZoomPercent((z) => Math.min(180, z + 20))}
                  aria-label="Zoom in preview"
                  className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center text-[var(--ink-primary)]"
                >
                  <ZoomIn className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            )}

            {downloadUrl && (
              <a
                href={downloadUrl}
                download={filename}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md bg-[var(--accent-primary)] px-3.5 text-sm font-semibold text-white hover:bg-[var(--accent-primary-hover)]"
              >
                <Download className="h-4 w-4" aria-hidden="true" />
                <span>Download</span>
              </a>
            )}

            <button
              type="button"
              onClick={onClose}
              aria-label="Close preview"
              className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md border border-[var(--border-hairline)] text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto bg-[var(--bg-canvas)] p-5">
          {hasCompressionStats && (
            <div className="tabular-nums mb-4 rounded-md border border-[var(--status-success)]/35 bg-[var(--status-success-bg)] px-4 py-3 text-sm text-[var(--status-success)]">
              {stats?.anti_bloat_kept_original ? (
                <span>
                  Already compact — kept original (
                  {formatBytes(stats.original_bytes as number)})
                </span>
              ) : (
                <span>
                  Size reduced: {formatBytes(stats?.original_bytes as number)} to{" "}
                  {formatBytes(stats?.compressed_bytes as number)} (
                  {typeof stats?.saved_percent === "number"
                    ? `-${Math.round(stats.saved_percent)}%`
                    : "optimized"}
                  )
                </span>
              )}
            </div>
          )}

          {preview?.warnings && preview.warnings.length > 0 && (
            <div className="mb-4 rounded-md border border-[var(--status-warn)]/40 bg-[var(--status-warn-bg)] px-4 py-3 text-sm text-[var(--status-warn)]">
              <ul className="space-y-1">
                {preview.warnings.map((w, idx) => (
                  <li key={idx} className="flex items-start gap-2">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{w}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {loading && (
            <div className="flex h-56 items-center justify-center rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] text-sm text-[var(--ink-secondary)]">
              Rendering preview...
            </div>
          )}

          {!loading && error && (
            <div className="rounded-lg border border-[var(--status-error)]/40 bg-[var(--status-error-bg)] p-4 text-sm text-[var(--status-error)]">
              {error}
            </div>
          )}

          {!loading && !error && preview && preview.kind === "images" && (
            <div className="space-y-4">
              {preview.pages.length > 0 ? (
                preview.pages.map((page) => {
                  const src = page.data_url || page.url || "";
                  return (
                    <figure
                      key={page.page}
                      className="overflow-hidden rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-3"
                    >
                      <figcaption className="tabular-nums mb-2 text-xs font-semibold text-[var(--ink-secondary)]">
                        Page {page.page}
                      </figcaption>
                      <div className="overflow-auto">
                        {src ? (
                          <img
                            src={src}
                            alt={`Page ${page.page} of ${filename}`}
                            style={{ width: `${zoomPercent}%` }}
                            className="mx-auto max-w-none rounded border border-[var(--border-hairline)] bg-white"
                          />
                        ) : (
                          <div className="p-8 text-center text-xs text-[var(--ink-secondary)]">
                            Page thumbnail unavailable
                          </div>
                        )}
                      </div>
                    </figure>
                  );
                })
              ) : preview.pdf_object_url ? (
                <iframe
                  title={`PDF preview for ${filename}`}
                  src={preview.pdf_object_url}
                  className="h-[70vh] w-full rounded-lg border border-[var(--border-hairline)] bg-white"
                />
              ) : (
                <div className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-6 text-center text-sm text-[var(--ink-secondary)]">
                  Preview thumbnails unavailable for this output. Use Download above to open the file.
                </div>
              )}
            </div>
          )}

          {!loading && !error && preview && preview.kind === "slides_summary" && (
            <div className="space-y-3">
              {preview.slides.map((slide) => (
                <div
                  key={slide.index}
                  className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-4"
                >
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h3 className="font-display text-sm font-semibold text-[var(--ink-primary)]">
                      <span className="tabular-nums mr-2 text-[var(--accent-primary)]">
                        Slide {slide.index}
                      </span>
                      {slide.title || "Untitled slide"}
                    </h3>
                    <div className="flex items-center gap-2 text-xs text-[var(--ink-secondary)]">
                      {slide.has_table && (
                        <span className="inline-flex items-center gap-1 rounded border border-[var(--border-hairline)] px-2 py-0.5">
                          <Table2 className="h-3 w-3" aria-hidden="true" />
                          <span>Table</span>
                        </span>
                      )}
                      {slide.has_image && (
                        <span className="inline-flex items-center gap-1 rounded border border-[var(--border-hairline)] px-2 py-0.5">
                          <ImageIcon className="h-3 w-3" aria-hidden="true" />
                          <span>Image</span>
                        </span>
                      )}
                    </div>
                  </div>
                  {slide.bullets.length > 0 && (
                    <ul className="list-disc space-y-1 pl-5 text-sm text-[var(--ink-secondary)]">
                      {slide.bullets.map((bullet, idx) => (
                        <li key={idx}>{bullet}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          )}

          {!loading && !error && preview && preview.kind === "doc_summary" && (
            <div className="space-y-3">
              {preview.pdf_object_url && (
                <iframe
                  title={`PDF preview for ${filename}`}
                  src={preview.pdf_object_url}
                  className="h-[65vh] w-full rounded-lg border border-[var(--border-hairline)] bg-white"
                />
              )}
              <div className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-4">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-[var(--ink-primary)]">
                  <FileText className="h-4 w-4 text-[var(--accent-primary)]" aria-hidden="true" />
                  <span>Document outline</span>
                </div>
                {preview.paragraphs.length > 0 ? (
                  <div className="space-y-2 text-sm text-[var(--ink-secondary)]">
                    {preview.paragraphs.map((p, idx) => (
                      <p key={idx} className="leading-relaxed">
                        {p}
                      </p>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-[var(--ink-secondary)]">
                    Document converted cleanly. Download above to inspect full formatting.
                  </p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
