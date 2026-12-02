import type { ConversionOptions, ToolId } from "./types";

export type ToolCategory = "smart" | "documents" | "office_images" | "pdf_utils";

export interface ToolDefinition {
  id: ToolId;
  label: string;
  fromLabel?: string;
  toLabel?: string;
  category: Exclude<ToolCategory, "smart">;
  description: string;
  acceptedExtensions: string[];
  acceptAttr: string;
  outputExtension: string;
  multiFileCombined?: boolean;
  minFiles?: number;
}

export const TOOL_REGISTRY: ToolDefinition[] = [
  {
    id: "docx_to_pdf",
    label: "Word to PDF",
    fromLabel: "Word",
    toLabel: "PDF",
    category: "documents",
    description:
      "Convert DOCX and DOC documents to print-ready PDF preserving tables and Bangla Unicode.",
    acceptedExtensions: ["docx", "doc"],
    acceptAttr: ".docx,.doc",
    outputExtension: "pdf",
  },
  {
    id: "docx_to_pptx",
    label: "Word to PPTX",
    fromLabel: "Word",
    toLabel: "PPTX",
    category: "documents",
    description:
      "Turn structured DOCX headings, bullets, tables, and figures into overflow-safe PowerPoint slides.",
    acceptedExtensions: ["docx"],
    acceptAttr: ".docx",
    outputExtension: "pptx",
  },
  {
    id: "pdf_to_docx",
    label: "PDF to Word",
    fromLabel: "PDF",
    toLabel: "Word",
    category: "documents",
    description:
      "Extract native or scanned PDF pages into editable DOCX documents with Hybrid OCR.",
    acceptedExtensions: ["pdf"],
    acceptAttr: ".pdf",
    outputExtension: "docx",
  },
  {
    id: "pdf_to_pptx",
    label: "PDF to PPTX",
    fromLabel: "PDF",
    toLabel: "PPTX",
    category: "documents",
    description:
      "Convert PDF pages into editable slide blocks (with OCR support) or exact visual page slides.",
    acceptedExtensions: ["pdf"],
    acceptAttr: ".pdf",
    outputExtension: "pptx",
  },
  {
    id: "pptx_to_pdf",
    label: "PPTX to PDF",
    fromLabel: "PPTX",
    toLabel: "PDF",
    category: "office_images",
    description:
      "Export PowerPoint decks to PDF with optional speaker notes and hidden slides.",
    acceptedExtensions: ["pptx", "ppt"],
    acceptAttr: ".pptx,.ppt",
    outputExtension: "pdf",
  },
  {
    id: "xlsx_to_pdf",
    label: "Excel to PDF",
    fromLabel: "Excel",
    toLabel: "PDF",
    category: "office_images",
    description:
      "Print spreadsheets to PDF with automatic wide-sheet landscape detection and fit-to-page width.",
    acceptedExtensions: ["xlsx", "xls"],
    acceptAttr: ".xlsx,.xls",
    outputExtension: "pdf",
  },
  {
    id: "images_to_pdf",
    label: "Images to PDF",
    fromLabel: "Images",
    toLabel: "PDF",
    category: "office_images",
    description:
      "Combine PNG, JPG, WEBP, BMP, or TIFF scans into a single ordered PDF with EXIF correction.",
    acceptedExtensions: ["png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"],
    acceptAttr: ".png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff,image/*",
    outputExtension: "pdf",
    multiFileCombined: true,
    minFiles: 1,
  },
  {
    id: "pdf_to_images",
    label: "PDF to Images",
    fromLabel: "PDF",
    toLabel: "Images",
    category: "office_images",
    description:
      "Render PDF pages as crisp PNG or JPG assets at 150, 200, or 300 DPI.",
    acceptedExtensions: ["pdf"],
    acceptAttr: ".pdf",
    outputExtension: "png",
  },
  {
    id: "merge_pdf",
    label: "Merge PDF",
    category: "pdf_utils",
    description:
      "Combine two or more PDFs in exact custom order with optional per-file page ranges.",
    acceptedExtensions: ["pdf"],
    acceptAttr: ".pdf",
    outputExtension: "pdf",
    multiFileCombined: true,
    minFiles: 2,
  },
  {
    id: "split_pdf",
    label: "Split PDF",
    category: "pdf_utils",
    description:
      "Extract custom page ranges, split every page, or divide into fixed page chunks.",
    acceptedExtensions: ["pdf"],
    acceptAttr: ".pdf",
    outputExtension: "zip",
  },
  {
    id: "compress_pdf",
    label: "Compress PDF",
    category: "pdf_utils",
    description:
      "Shrink oversized scanned PDFs with an anti-bloat guard that keeps originals if already compact.",
    acceptedExtensions: ["pdf"],
    acceptAttr: ".pdf",
    outputExtension: "pdf",
  },
];

export const TOOL_BY_ID: Record<ToolId, ToolDefinition> = Object.fromEntries(
  TOOL_REGISTRY.map((t) => [t.id, t])
) as Record<ToolId, ToolDefinition>;

export function getFileExtension(filename: string): string {
  const parts = filename.toLowerCase().split(".");
  return parts.length > 1 ? parts[parts.length - 1] : "";
}

export function getCompatibleTargets(extOrFormat: string): ToolDefinition[] {
  const ext = extOrFormat.toLowerCase().replace(/^\./, "");
  return TOOL_REGISTRY.filter(
    (tool) =>
      tool.acceptedExtensions.includes(ext) &&
      !(tool.multiFileCombined && (tool.minFiles ?? 1) > 1)
  );
}

export function getDefaultTargetForExtension(extOrFormat: string): ToolId | null {
  const ext = extOrFormat.toLowerCase().replace(/^\./, "");
  switch (ext) {
    case "docx":
    case "doc":
      return "docx_to_pdf";
    case "pptx":
    case "ppt":
      return "pptx_to_pdf";
    case "xlsx":
    case "xls":
      return "xlsx_to_pdf";
    case "pdf":
      return "pdf_to_docx";
    case "png":
    case "jpg":
    case "jpeg":
    case "webp":
    case "bmp":
    case "tif":
    case "tiff":
      return "images_to_pdf";
    default:
      return null;
  }
}

export function getDefaultOptionsForTool(toolId: ToolId | null): ConversionOptions {
  switch (toolId) {
    case "docx_to_pdf":
      return { include_comments: false };
    case "pptx_to_pdf":
      return { include_hidden_slides: false, include_notes: false };
    case "xlsx_to_pdf":
      return { fit_to_page_width: true, orientation: "auto" };
    case "docx_to_pptx":
      return {
        slide_mode: "smart_editable",
        theme: "corporate_slate",
        aspect_ratio: "16:9",
        max_bullets_per_slide: 6,
      };
    case "pdf_to_pptx":
      return {
        slide_mode: "smart_editable",
        ocr_enabled: false,
        ocr_language: "eng",
        page_range: "",
      };
    case "pdf_to_docx":
      return {
        ocr_enabled: false,
        ocr_language: "eng",
        page_range: "",
      };
    case "pdf_to_images":
      return {
        image_format: "png",
        dpi: 200,
        page_range: "",
      };
    case "images_to_pdf":
      return {
        page_size: "a4",
        orientation: "auto",
        margin_mm: 10,
      };
    case "split_pdf":
      return {
        split_mode: "every_page",
        page_range: "",
        split_chunk_size: 2,
      };
    case "compress_pdf":
      return {
        compression_preset: "balanced",
      };
    case "merge_pdf":
      return {
        page_range: "",
      };
    default:
      return {};
  }
}

export function getTargetBadgeLabel(toolId: ToolId | null): string {
  if (!toolId) return "Select format";
  switch (toolId) {
    case "docx_to_pdf":
    case "pptx_to_pdf":
    case "xlsx_to_pdf":
    case "images_to_pdf":
    case "merge_pdf":
      return "PDF";
    case "docx_to_pptx":
    case "pdf_to_pptx":
      return "PPTX";
    case "pdf_to_docx":
      return "DOCX";
    case "pdf_to_images":
      return "Images";
    case "split_pdf":
      return "Split PDF";
    case "compress_pdf":
      return "Compressed PDF";
  }
}
