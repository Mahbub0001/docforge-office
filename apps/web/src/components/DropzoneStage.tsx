"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, Upload } from "lucide-react";
import type { StorageMode } from "@/lib/types";

interface DropzoneStageProps {
  acceptAttr: string;
  acceptedSummary: string;
  storageMode: StorageMode;
  maxFileMb: number;
  onFilesAdded: (files: File[]) => void;
  sizeRejections: string[];
  onDismissRejections: () => void;
}

export function DropzoneStage({
  acceptAttr,
  acceptedSummary,
  storageMode,
  maxFileMb,
  onFilesAdded,
  sizeRejections,
  onDismissRejections,
}: DropzoneStageProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    const handlePaste = (event: ClipboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable)
      ) {
        return;
      }

      const items = event.clipboardData?.items;
      if (!items) return;
      const pastedFiles: File[] = [];
      for (const item of items) {
        if (item.kind === "file") {
          const file = item.getAsFile();
          if (file) pastedFiles.push(file);
        }
      }
      if (pastedFiles.length > 0) {
        event.preventDefault();
        onFilesAdded(pastedFiles);
      }
    };

    window.addEventListener("paste", handlePaste);
    return () => window.removeEventListener("paste", handlePaste);
  }, [onFilesAdded]);

  const openFilePicker = () => {
    inputRef.current?.click();
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const files = Array.from(event.dataTransfer.files || []);
    if (files.length > 0) {
      onFilesAdded(files);
    }
  };

  const effectiveLimitLabel =
    storageMode === "stateless_direct"
      ? "Up to 4 MB per file in direct web mode"
      : `Up to ${maxFileMb} MB per file`;

  return (
    <div className="space-y-3">
      <div
        role="button"
        tabIndex={0}
        aria-label={`Drop files here or press Enter to browse. ${acceptedSummary}. ${effectiveLimitLabel}.`}
        onClick={openFilePicker}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openFilePicker();
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed px-6 py-9 text-center transition-colors ${
          dragging
            ? "border-[var(--accent-primary)] bg-[var(--accent-tint)]"
            : "border-[var(--border-hairline)] bg-[var(--bg-surface)] hover:border-[var(--accent-primary)]/70 hover:bg-[var(--bg-subtle)]/40"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={acceptAttr}
          className="sr-only"
          onChange={(e) => {
            const selected = Array.from(e.target.files || []);
            if (selected.length > 0) {
              onFilesAdded(selected);
            }
            e.target.value = "";
          }}
        />

        <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)] text-[var(--accent-primary)]">
          <Upload className="h-5 w-5" aria-hidden="true" />
        </div>

        <p className="font-display text-base font-semibold text-[var(--ink-primary)]">
          Drop documents or images here
        </p>
        <p className="mt-1 max-w-xl text-sm text-[var(--ink-secondary)]">
          {acceptedSummary} · <span className="tabular-nums">{effectiveLimitLabel}</span> · Paste images with Ctrl+V
        </p>

        <span className="mt-4 inline-flex min-h-[44px] items-center rounded-md bg-[var(--accent-primary)] px-4 py-2 text-sm font-semibold text-white">
          Browse files
        </span>
      </div>

      {sizeRejections.length > 0 && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-md border border-[var(--status-error)]/40 bg-[var(--status-error-bg)] px-4 py-3 text-sm text-[var(--status-error)]"
        >
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <ul className="space-y-1">
              {sizeRejections.map((msg, idx) => (
                <li key={idx}>{msg}</li>
              ))}
            </ul>
          </div>
          <button
            type="button"
            onClick={onDismissRejections}
            className="min-h-[44px] shrink-0 rounded px-2.5 text-xs font-semibold underline"
          >
            Dismiss
          </button>
        </div>
      )}
    </div>
  );
}
