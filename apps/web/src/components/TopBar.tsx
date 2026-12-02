"use client";

import { Clock, Cpu, FileCheck2, Moon, Sun, Trash2 } from "lucide-react";
import type { CapabilitiesResponse } from "@/lib/types";

interface TopBarProps {
  capabilities: CapabilitiesResponse | null;
  capabilitiesError: string | null;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  wipeSecondsRemaining: number | null;
  hasActiveBatch: boolean;
  wiping: boolean;
  onWipe: () => void;
}

function formatEngineBadge(cap: CapabilitiesResponse | null, error: string | null): {
  label: string;
  detail: string;
  tone: "ok" | "warn";
} {
  if (error) {
    return {
      label: "Engine offline",
      detail: error,
      tone: "warn",
    };
  }
  if (!cap) {
    return {
      label: "Probing engine...",
      detail: "Checking conversion capabilities",
      tone: "ok",
    };
  }

  const engineParts: string[] = [];
  if (cap.engines.word_com || cap.engines.ppt_com || cap.engines.excel_com) {
    engineParts.push("MS Office");
  }
  if (cap.engines.libreoffice) {
    engineParts.push("LibreOffice");
  }
  engineParts.push("Python");
  if (cap.ocr.tesseract_ben) {
    engineParts.push("Tesseract ben+eng");
  } else if (cap.ocr.rapidocr) {
    engineParts.push("RapidOCR");
  }

  const storageLabel =
    cap.storage_mode === "local"
      ? cap.runtime === "desktop"
        ? "Offline Desktop"
        : "Local Mode"
      : cap.storage_mode === "vercel_blob"
        ? "Private Blob"
        : "Direct <=4 MB";

  return {
    label: `${engineParts.slice(0, 2).join(" + ")} · ${storageLabel}`,
    detail: engineParts.join(" · "),
    tone: "ok",
  };
}

function formatCountdown(seconds: number | null, defaultTtl: number): string {
  const sec = seconds ?? defaultTtl;
  const mins = Math.max(0, Math.ceil(sec / 60));
  return `${mins}m auto-wipe`;
}

export function TopBar({
  capabilities,
  capabilitiesError,
  theme,
  onToggleTheme,
  wipeSecondsRemaining,
  hasActiveBatch,
  wiping,
  onWipe,
}: TopBarProps) {
  const badge = formatEngineBadge(capabilities, capabilitiesError);
  const ttlText = formatCountdown(
    wipeSecondsRemaining,
    capabilities?.job_ttl_seconds ?? 1200
  );

  return (
    <header className="sticky top-0 z-30 border-b border-[var(--border-hairline)] bg-[var(--bg-surface)]">
      <div className="mx-auto flex min-h-14 max-w-[1440px] flex-wrap items-center justify-between gap-2 px-4 py-2 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <div
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-[var(--border-hairline)] bg-[var(--accent-navy-surface)] text-white"
            aria-hidden="true"
          >
            <FileCheck2 className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2.5">
              <span className="font-display truncate text-base font-semibold tracking-tight text-[var(--ink-primary)] sm:text-lg">
                DocForge Office
              </span>
              <span
                title={badge.detail}
                className={`hidden items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium sm:inline-flex ${
                  badge.tone === "warn"
                    ? "border-[var(--status-warn)]/40 bg-[var(--status-warn-bg)] text-[var(--status-warn)]"
                    : "border-[var(--border-hairline)] bg-[var(--bg-subtle)] text-[var(--ink-secondary)]"
                }`}
              >
                <Cpu className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="truncate">{badge.label}</span>
              </span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div
            className="tabular-nums hidden items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-xs font-medium text-[var(--ink-secondary)] md:inline-flex"
            title="Temporary uploaded and converted documents are purged automatically after the TTL window."
          >
            <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{ttlText}</span>
          </div>

          <button
            type="button"
            onClick={onWipe}
            disabled={wiping || !hasActiveBatch}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 text-sm font-medium text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)] disabled:cursor-not-allowed disabled:opacity-45"
            title="Wipe temporary files and clear active session queue"
          >
            <Trash2 className="h-4 w-4 text-[var(--ink-secondary)]" aria-hidden="true" />
            <span>{wiping ? "Wiping..." : "Wipe"}</span>
          </button>

          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-md border border-[var(--border-hairline)] bg-[var(--bg-surface)] text-[var(--ink-primary)] transition-colors hover:bg-[var(--bg-subtle)]"
          >
            {theme === "dark" ? (
              <Sun className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Moon className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>
    </header>
  );
}
