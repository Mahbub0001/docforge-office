import type { StorageMode } from "./types";

export interface PageRangeValidationResult {
  valid: boolean;
  pages: number[];
  error?: string;
}

export interface UploadSizeValidationResult {
  allowed: boolean;
  reason?: string;
}

export const STATELESS_DIRECT_MAX_BYTES = 4 * 1024 * 1024;

export function validatePageRanges(
  spec: string,
  totalPages: number
): PageRangeValidationResult {
  const trimmed = spec.trim();
  if (!trimmed) {
    return { valid: false, pages: [], error: "Enter at least one page or range (e.g. 1-3, 5)." };
  }
  if (!Number.isInteger(totalPages) || totalPages < 1) {
    return { valid: false, pages: [], error: "Total page count must be at least 1." };
  }

  const seen = new Set<number>();
  const pages: number[] = [];
  const tokens = trimmed.split(",").map((part) => part.trim());

  for (const token of tokens) {
    if (!token) {
      return { valid: false, pages: [], error: "Remove empty commas in the page range." };
    }
    const rangeMatch = /^(\d+)\s*-\s*(\d+)$/.exec(token);
    if (rangeMatch) {
      const start = Number(rangeMatch[1]);
      const end = Number(rangeMatch[2]);
      if (start < 1 || end < 1) {
        return { valid: false, pages: [], error: "Page numbers must start at 1." };
      }
      if (start > end) {
        return {
          valid: false,
          pages: [],
          error: `Range "${start}-${end}" has a start page greater than the end page.`,
        };
      }
      if (end > totalPages) {
        return {
          valid: false,
          pages: [],
          error: `Page ${end} exceeds document length (${totalPages} pages).`,
        };
      }
      for (let p = start; p <= end; p++) {
        if (!seen.has(p)) {
          seen.add(p);
          pages.push(p);
        }
      }
      continue;
    }

    const singleMatch = /^(\d+)$/.exec(token);
    if (singleMatch) {
      const page = Number(singleMatch[1]);
      if (page < 1) {
        return { valid: false, pages: [], error: "Page numbers must start at 1." };
      }
      if (page > totalPages) {
        return {
          valid: false,
          pages: [],
          error: `Page ${page} exceeds document length (${totalPages} pages).`,
        };
      }
      if (!seen.has(page)) {
        seen.add(page);
        pages.push(page);
      }
      continue;
    }

    return {
      valid: false,
      pages: [],
      error: `Invalid page range token "${token}". Use formats like "1-3, 5".`,
    };
  }

  return { valid: true, pages };
}

export function validateOptionalPageRanges(
  spec: string | undefined,
  totalPages: number | null | undefined
): PageRangeValidationResult {
  const trimmed = (spec ?? "").trim();
  if (!trimmed) {
    return { valid: true, pages: [] };
  }
  if (!totalPages || totalPages < 1) {
    // Syntax check only when page count isn't known yet
    return validatePageRanges(trimmed, 99999);
  }
  return validatePageRanges(trimmed, totalPages);
}

export function validateUploadSize(
  fileSizeBytes: number,
  storageMode: StorageMode,
  maxFileMb: number
): UploadSizeValidationResult {
  if (fileSizeBytes <= 0) {
    return { allowed: false, reason: "File is empty (0 bytes)." };
  }

  if (storageMode === "stateless_direct" && fileSizeBytes > STATELESS_DIRECT_MAX_BYTES) {
    return {
      allowed: false,
      reason:
        "Files over 4 MB are blocked in direct stateless web mode. Connect Private Vercel Blob for up to 100 MB web uploads, or use the desktop app.",
    };
  }

  const maxBytes = maxFileMb * 1024 * 1024;
  if (fileSizeBytes > maxBytes) {
    return {
      allowed: false,
      reason: `File exceeds the ${maxFileMb} MB per-file limit.`,
    };
  }

  return { allowed: true };
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(kb >= 100 ? 0 : 1)} KB`;
  const mb = kb / 1024;
  return `${mb.toFixed(mb >= 100 ? 0 : 1)} MB`;
}

export function makeUniqueOutputFilename(
  filename: string,
  usedNames: Set<string>
): string {
  const safeName = filename.split(/[\\/]/).pop() || "output";
  if (!usedNames.has(safeName)) {
    usedNames.add(safeName);
    return safeName;
  }

  const dotIdx = safeName.lastIndexOf(".");
  const stem = dotIdx > 0 ? safeName.slice(0, dotIdx) : safeName;
  const ext = dotIdx > 0 ? safeName.slice(dotIdx) : "";
  let counter = 2;
  while (usedNames.has(`${stem} (${counter})${ext}`)) {
    counter++;
  }
  const unique = `${stem} (${counter})${ext}`;
  usedNames.add(unique);
  return unique;
}
