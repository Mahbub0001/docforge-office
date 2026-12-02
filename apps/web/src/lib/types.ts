export type StorageMode = "local" | "vercel_blob" | "stateless_direct";

export type ToolId =
  | "docx_to_pdf"
  | "docx_to_pptx"
  | "pdf_to_docx"
  | "pdf_to_pptx"
  | "pptx_to_pdf"
  | "xlsx_to_pdf"
  | "images_to_pdf"
  | "pdf_to_images"
  | "merge_pdf"
  | "split_pdf"
  | "compress_pdf";

export type ActiveWorkbenchTool = "smart_convert" | ToolId;

export type PdfType = "native_text" | "hybrid" | "scanned";

export type EncryptionKind = "pdf" | "ooxml" | "legacy_office" | null;

export type JobStatus =
  | "queued"
  | "inspecting"
  | "running"
  | "needs_password"
  | "completed"
  | "failed";

export interface EngineCapabilities {
  word_com: boolean;
  ppt_com: boolean;
  excel_com: boolean;
  libreoffice: boolean;
}

export interface OcrCapabilities {
  rapidocr: boolean;
  tesseract_eng: boolean;
  tesseract_ben: boolean;
}

export interface CapabilitiesResponse {
  runtime: "local" | "desktop" | "vercel";
  storage_mode: StorageMode;
  max_file_mb: number;
  max_batch_mb: number;
  job_ttl_seconds: number;
  engines: EngineCapabilities;
  ocr: OcrCapabilities;
}

export interface ConversionOptions {
  // Word -> PDF
  include_comments?: boolean;
  // PPTX -> PDF
  include_hidden_slides?: boolean;
  include_notes?: boolean;
  // XLSX -> PDF & Images -> PDF
  fit_to_page_width?: boolean;
  orientation?: "auto" | "portrait" | "landscape";
  // OCR & PDF layout
  ocr_enabled?: boolean;
  ocr_language?: "eng" | "ben+eng";
  pdf_layout_mode?: "auto" | "exact_layout" | "flowing";
  // DOCX / PDF -> PPTX
  slide_mode?: "smart_editable" | "exact_visual";
  aspect_ratio?: "16:9" | "4:3";
  theme?: "corporate_slate" | "executive_navy" | "minimal_daylight";
  max_bullets_per_slide?: number;
  // Images -> PDF
  page_size?: "fit" | "a4" | "letter";
  margin_mm?: 0 | 10 | 20;
  // PDF -> Images
  image_format?: "png" | "jpg";
  dpi?: 150 | 200 | 300;
  // Page range / Split / Merge
  page_range?: string | null;
  per_file_ranges?: (string | null)[] | null;
  split_mode?: "every_page" | "ranges" | "fixed_chunk";
  split_chunk_size?: number;
  // Compress PDF
  compression_preset?: "high_quality" | "balanced" | "maximum";
  // Optional upfront password
  password?: string | null;
  passwords?: (string | null)[] | null;
}

export interface InspectFileResult {
  filename: string;
  size_bytes: number;
  detected_format: string;
  mime_type: string;
  is_valid: boolean;
  error?: string | null;
  unsupported_reason?: string | null;
  is_encrypted: boolean;
  encryption_kind?: EncryptionKind;
  page_count?: number | null;
  pdf_type?: PdfType | null;
  warnings: string[];
  recommended_tools: ToolId[];
}

export interface PreviewPageItem {
  page: number;
  url?: string | null;
  data_url?: string | null;
  width?: number | null;
  height?: number | null;
}

export interface SlideSummaryItem {
  index: number;
  title: string;
  bullets: string[];
  has_table: boolean;
  has_image: boolean;
}

export interface ConversionStats {
  original_bytes?: number;
  compressed_bytes?: number;
  saved_percent?: number;
  anti_bloat_kept_original?: boolean;
  slide_count?: number;
  page_count?: number;
  mode?: string;
  [key: string]: unknown;
}

export interface PreviewResponse {
  job_id?: string | null;
  kind: "images" | "slides_summary" | "doc_summary";
  total_pages: number;
  rendered_pages: number;
  pages: PreviewPageItem[];
  slides: SlideSummaryItem[];
  paragraphs: string[];
  warnings: string[];
  stats: ConversionStats;
  output_filename?: string;
  content_type?: string;
  pdf_object_url?: string;
}

export interface JobRecord {
  job_id: string;
  batch_id: string;
  filename: string;
  input_filenames: string[];
  source_format: string;
  tool_id: ToolId;
  status: JobStatus;
  progress: number;
  stage: string;
  encryption_kind?: EncryptionKind;
  needs_password_file_index?: number | null;
  error?: string | null;
  warnings: string[];
  output_filename?: string | null;
  output_content_type?: string | null;
  output_size_bytes?: number | null;
  stats: ConversionStats;
  has_preview: boolean;
  created_at: number;
  updated_at: number;
}

export interface BatchRecord {
  batch_id: string;
  created_at: number;
  expires_at: number;
  ttl_seconds: number;
  status: "queued" | "running" | "completed" | "partial" | "failed";
  jobs: JobRecord[];
}

export interface QueueItem {
  localId: string;
  file: File;
  filename: string;
  sizeBytes: number;
  detectedFormat: string;
  targetTool: ToolId | null;
  options: ConversionOptions;
  inspecting: boolean;
  inspection: InspectFileResult | null;
  blobUrl?: string;
  password?: string;
  passwordError?: string | null;
  rangeError?: string | null;
  status: "staged" | JobStatus;
  progress: number;
  stageLabel?: string;
  backendBatchId?: string;
  backendJobId?: string;
  outputFilename?: string;
  outputContentType?: string;
  outputBlobUrl?: string;
  outputSizeBytes?: number;
  memoryDownloadUrl?: string;
  memoryBlob?: Blob;
  preview?: PreviewResponse | null;
  warnings: string[];
  error?: string | null;
  stats?: ConversionStats;
}
