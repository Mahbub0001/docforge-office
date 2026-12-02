"use client";

import { useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Download,
  Eye,
  GripVertical,
  Lock,
  ScanText,
  SlidersHorizontal,
  X,
  XCircle,
} from "lucide-react";
import { getCompatibleTargets, getTargetBadgeLabel } from "@/lib/tools";
import { formatBytes } from "@/lib/validators";
import type {
  CapabilitiesResponse,
  ConversionOptions,
  QueueItem,
  StorageMode,
  ToolId,
} from "@/lib/types";
import { ItemOptionsDrawer } from "./ItemOptionsDrawer";

interface QueueItemCardProps {
  item: QueueItem;
  index: number;
  totalCount: number;
  isSmartConvert: boolean;
  isReorderable: boolean;
  activeToolId: ToolId | null;
  storageMode: StorageMode;
  capabilities: CapabilitiesResponse | null;
  downloadUrl: string | null;
  onChangeTarget: (localId: string, toolId: ToolId) => void;
  onChangeOptions: (
    localId: string,
    options: ConversionOptions,
    rangeError?: string | null
  ) => void;
  onMoveUp: (index: number) => void;
  onMoveDown: (index: number) => void;
  onDragReorder: (fromIndex: number, toIndex: number) => void;
  onUnlock: (localId: string, password: string) => Promise<void>;
  onPreview: (item: QueueItem) => void;
  onRemove: (localId: string) => void;
}

function getFormatBadgeText(format: string): string {
  const f = (format || "file").toUpperCase();
  if (["PNG", "JPG", "JPEG", "WEBP", "BMP", "TIFF", "TIF"].includes(f)) return "IMG";
  return f.slice(0, 4);
}

export function QueueItemCard({
  item,
  index,
  totalCount,
  isSmartConvert,
  isReorderable,
  activeToolId,
  capabilities,
  downloadUrl,
  onChangeTarget,
  onChangeOptions,
  onMoveUp,
  onMoveDown,
  onDragReorder,
  onUnlock,
  onPreview,
  onRemove,
}: QueueItemCardProps) {
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [passwordDraft, setPasswordDraft] = useState(item.password || "");
  const [unlocking, setUnlocking] = useState(false);

  const effectiveTool = isSmartConvert ? item.targetTool : activeToolId;
  const compatibleTargets = getCompatibleTargets(item.detectedFormat);
  const isScannedPdf =
    item.inspection?.pdf_type === "scanned" || item.inspection?.pdf_type === "hybrid";
  const supportsOcr =
    effectiveTool === "pdf_to_docx" || effectiveTool === "pdf_to_pptx";
  const isLegacyEncrypted =
    item.inspection?.encryption_kind === "legacy_office" ||
    Boolean(item.inspection?.unsupported_reason);
  const needsPassword =
    !isLegacyEncrypted &&
    (item.status === "needs_password" || Boolean(item.inspection?.is_encrypted));

  const passwordInputId = `pw-input-${item.localId}`;
  const passwordErrorId = `pw-error-${item.localId}`;
  const hasBanglaTesseract = capabilities?.ocr.tesseract_ben ?? false;

  const handleUnlockSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setUnlocking(true);
    try {
      await onUnlock(item.localId, passwordDraft);
    } finally {
      setUnlocking(false);
    }
  };

  return (
    <article
      draggable={isReorderable}
      onDragStart={(e) => {
        if (!isReorderable) return;
        e.dataTransfer.setData("text/plain", String(index));
        e.dataTransfer.effectAllowed = "move";
      }}
      onDragOver={(e) => {
        if (!isReorderable) return;
        e.preventDefault();
      }}
      onDrop={(e) => {
        if (!isReorderable) return;
        e.preventDefault();
        const from = Number(e.dataTransfer.getData("text/plain"));
        if (Number.isInteger(from) && from !== index) {
          onDragReorder(from, index);
        }
      }}
      className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-4"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 flex-1 items-start gap-3">
          {isReorderable && (
            <div className="flex shrink-0 items-center gap-1 pt-0.5">
              <span
                className="hidden cursor-grab text-[var(--ink-secondary)] sm:inline-flex"
                title="Drag to reorder"
                aria-hidden="true"
              >
                <GripVertical className="h-4 w-4" />
              </span>
              <button
                type="button"
                onClick={() => onMoveUp(index)}
                disabled={index === 0}
                aria-label={`Move ${item.filename} up`}
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)] disabled:opacity-35"
              >
                <ArrowUp className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => onMoveDown(index)}
                disabled={index >= totalCount - 1}
                aria-label={`Move ${item.filename} down`}
                className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)] disabled:opacity-35"
              >
                <ArrowDown className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          )}

          <div className="flex h-10 w-12 shrink-0 items-center justify-center rounded-md border border-[var(--border-hairline)] bg-[var(--accent-navy-surface)] text-xs font-bold tracking-wide text-white">
            {getFormatBadgeText(item.detectedFormat)}
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
              <h3 className="font-display truncate text-sm font-semibold text-[var(--ink-primary)] sm:text-base">
                {item.filename}
              </h3>
              <span className="tabular-nums text-xs font-medium text-[var(--ink-secondary)]">
                {formatBytes(item.sizeBytes)}
              </span>
              {item.inspection?.page_count != null && (
                <span className="tabular-nums text-xs font-medium text-[var(--ink-secondary)]">
                  {item.inspection.page_count}{" "}
                  {item.inspection.page_count === 1 ? "page" : "pages"}
                </span>
              )}
              {item.inspecting && (
                <span className="text-xs font-medium text-[var(--accent-primary)]">
                  Inspecting file...
                </span>
              )}
            </div>

            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              {isScannedPdf && (
                <span className="inline-flex items-center gap-1 rounded border border-[var(--status-warn)]/40 bg-[var(--status-warn-bg)] px-2 py-0.5 text-xs font-medium text-[var(--status-warn)]">
                  <ScanText className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {item.inspection?.pdf_type === "scanned"
                      ? "Scanned PDF"
                      : "Hybrid PDF"}
                  </span>
                </span>
              )}

              {needsPassword && (
                <span className="inline-flex items-center gap-1 rounded border border-[var(--status-warn)]/40 bg-[var(--status-warn-bg)] px-2 py-0.5 text-xs font-medium text-[var(--status-warn)]">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {item.inspection?.encryption_kind === "ooxml"
                      ? "Encrypted Office file"
                      : "Password protected"}
                  </span>
                </span>
              )}

              {item.status === "completed" && (
                <span className="inline-flex items-center gap-1 rounded border border-[var(--status-success)]/40 bg-[var(--status-success-bg)] px-2 py-0.5 text-xs font-semibold text-[var(--status-success)]">
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    Ready
                    {item.outputSizeBytes != null
                      ? ` · ${formatBytes(item.outputSizeBytes)}`
                      : ""}
                    {typeof item.stats?.saved_percent === "number" &&
                    item.stats.saved_percent > 0
                      ? ` (-${Math.round(item.stats.saved_percent)}%)`
                      : ""}
                  </span>
                </span>
              )}

              {item.status === "failed" && (
                <span className="inline-flex items-center gap-1 rounded border border-[var(--status-error)]/40 bg-[var(--status-error-bg)] px-2 py-0.5 text-xs font-semibold text-[var(--status-error)]">
                  <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{item.error || "Conversion failed"}</span>
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Right Controls */}
        <div className="flex flex-wrap items-center gap-2">
          {isSmartConvert && compatibleTargets.length > 0 && (
            <div className="min-w-[160px]">
              <label htmlFor={`target-${item.localId}`} className="sr-only">
                Target format for {item.filename}
              </label>
              <select
                id={`target-${item.localId}`}
                value={item.targetTool || ""}
                disabled={item.status === "running"}
                onChange={(e) => onChangeTarget(item.localId, e.target.value as ToolId)}
                className="min-h-[44px] w-full rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm font-medium text-[var(--ink-primary)]"
              >
                {compatibleTargets.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>
          )}

          {effectiveTool &&
            effectiveTool !== "images_to_pdf" &&
            (isSmartConvert || effectiveTool === "merge_pdf") && (
              <button
                type="button"
                aria-expanded={optionsOpen}
                onClick={() => setOptionsOpen((prev) => !prev)}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]"
              >
                <SlidersHorizontal className="h-4 w-4" aria-hidden="true" />
                <span>Options</span>
              </button>
            )}

          {item.status === "completed" && (
            <>
              <button
                type="button"
                onClick={() => onPreview(item)}
                className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm font-medium text-[var(--ink-primary)] hover:bg-[var(--bg-subtle)]"
              >
                <Eye className="h-4 w-4" aria-hidden="true" />
                <span>Preview</span>
              </button>

              {downloadUrl && (
                <a
                  href={downloadUrl}
                  download={item.outputFilename || true}
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md bg-[var(--accent-primary)] px-3.5 text-sm font-semibold text-white hover:bg-[var(--accent-primary-hover)]"
                >
                  <Download className="h-4 w-4" aria-hidden="true" />
                  <span>
                    Download{" "}
                    {effectiveTool
                      ? `.${item.outputFilename?.split(".").pop() || getTargetBadgeLabel(effectiveTool).toLowerCase()}`
                      : ""}
                  </span>
                </a>
              )}
            </>
          )}

          <button
            type="button"
            onClick={() => onRemove(item.localId)}
            aria-label={`Remove ${item.filename}`}
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] text-[var(--ink-secondary)] hover:bg-[var(--bg-subtle)] hover:text-[var(--ink-primary)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      {/* Unsupported / Invalid inspection message */}
      {(item.inspection?.is_valid === false || isLegacyEncrypted) && (
        <div
          role="alert"
          className="mt-3 flex items-start gap-2 rounded-md border border-[var(--status-error)]/35 bg-[var(--status-error-bg)] px-3 py-2.5 text-sm text-[var(--status-error)]"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            {item.inspection?.unsupported_reason ||
              item.inspection?.error ||
              "This file cannot be processed."}
          </span>
        </div>
      )}

      {/* Inline Scanned PDF OCR Controls */}
      {isScannedPdf && supportsOcr && (
        <div className="mt-3 flex flex-col gap-2.5 rounded-md border border-[var(--status-warn)]/40 bg-[var(--status-warn-bg)] px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2 text-sm text-[var(--status-warn)]">
            <ScanText className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">
                Scanned PDF detected — enable OCR for editable text
              </p>
              {item.options.ocr_enabled &&
                item.options.ocr_language === "ben+eng" &&
                !hasBanglaTesseract && (
                  <p className="mt-0.5 text-xs">
                    Bangla OCR requires Tesseract locally (or use Web deployment).
                  </p>
                )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="flex min-h-[44px] cursor-pointer items-center gap-2 text-sm font-semibold text-[var(--ink-primary)]">
              <input
                type="checkbox"
                checked={Boolean(item.options.ocr_enabled)}
                onChange={(e) =>
                  onChangeOptions(item.localId, {
                    ...item.options,
                    ocr_enabled: e.target.checked,
                  })
                }
                className="h-4 w-4 accent-[var(--accent-primary)]"
              />
              <span>Enable OCR</span>
            </label>

            <label htmlFor={`inline-ocr-lang-${item.localId}`} className="sr-only">
              OCR language for {item.filename}
            </label>
            <select
              id={`inline-ocr-lang-${item.localId}`}
              value={item.options.ocr_language ?? "eng"}
              disabled={!item.options.ocr_enabled}
              onChange={(e) =>
                onChangeOptions(item.localId, {
                  ...item.options,
                  ocr_language: e.target.value as "eng" | "ben+eng",
                })
              }
              className="min-h-[44px] rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)] disabled:opacity-50"
            >
              <option value="eng">English</option>
              <option value="ben+eng">Bangla + English</option>
            </select>
          </div>
        </div>
      )}

      {/* Inline Password Unlock for Encrypted PDF / OOXML */}
      {needsPassword && (
        <form
          onSubmit={handleUnlockSubmit}
          className="mt-3 rounded-md border border-[var(--status-warn)]/40 bg-[var(--status-warn-bg)] p-3"
        >
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
            <div className="flex-1">
              <label
                htmlFor={passwordInputId}
                className="mb-1 block text-xs font-semibold text-[var(--ink-primary)]"
              >
                {item.inspection?.encryption_kind === "ooxml"
                  ? "Office document password"
                  : "PDF password required"}
              </label>
              <input
                id={passwordInputId}
                type="password"
                value={passwordDraft}
                onChange={(e) => setPasswordDraft(e.target.value)}
                placeholder="Enter document password"
                aria-invalid={Boolean(item.passwordError)}
                aria-describedby={item.passwordError ? passwordErrorId : undefined}
                className={`min-h-[44px] w-full rounded-md border bg-[var(--bg-surface)] px-3 text-sm text-[var(--ink-primary)] ${
                  item.passwordError
                    ? "border-[var(--status-error)]"
                    : "border-[var(--border-hairline)]"
                }`}
              />
            </div>

            <button
              type="submit"
              disabled={unlocking || !passwordDraft}
              className="min-h-[44px] shrink-0 rounded-md bg-[var(--accent-primary)] px-4 text-sm font-semibold text-white hover:bg-[var(--accent-primary-hover)] disabled:opacity-50"
            >
              {unlocking ? "Unlocking..." : "Unlock and convert"}
            </button>
          </div>

          {item.passwordError && (
            <p
              id={passwordErrorId}
              role="alert"
              className="mt-1.5 text-xs font-semibold text-[var(--status-error)]"
            >
              {item.passwordError}
            </p>
          )}
        </form>
      )}

      {/* Active Progress Bar */}
      {(item.status === "queued" ||
        item.status === "inspecting" ||
        item.status === "running") && (
        <div className="mt-3">
          <div className="mb-1 flex items-center justify-between text-xs font-medium text-[var(--ink-secondary)]">
            <span>{item.stageLabel || "Converting document..."}</span>
            <span className="tabular-nums">{item.progress}%</span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-subtle)]">
            <div
              className="h-full bg-[var(--accent-primary)] transition-all"
              style={{ width: `${Math.max(8, item.progress)}%` }}
            />
          </div>
        </div>
      )}

      {/* Warnings on completed job */}
      {item.warnings.length > 0 && (
        <ul className="mt-2.5 space-y-1 text-xs text-[var(--status-warn)]">
          {item.warnings.map((w, idx) => (
            <li key={idx} className="flex items-center gap-1.5">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span>{w}</span>
            </li>
          ))}
        </ul>
      )}

      {/* Expandable Item Options Drawer */}
      {optionsOpen && effectiveTool && (
        <ItemOptionsDrawer
          itemId={item.localId}
          toolId={effectiveTool}
          options={item.options}
          totalPages={item.inspection?.page_count}
          capabilities={capabilities}
          onChange={(next, rangeErr) => onChangeOptions(item.localId, next, rangeErr)}
        />
      )}
    </article>
  );
}
