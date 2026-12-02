from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolId(StrEnum):
    docx_to_pdf = "docx_to_pdf"
    docx_to_pptx = "docx_to_pptx"
    pdf_to_docx = "pdf_to_docx"
    pdf_to_pptx = "pdf_to_pptx"
    pptx_to_pdf = "pptx_to_pdf"
    xlsx_to_pdf = "xlsx_to_pdf"
    images_to_pdf = "images_to_pdf"
    pdf_to_images = "pdf_to_images"
    merge_pdf = "merge_pdf"
    split_pdf = "split_pdf"
    compress_pdf = "compress_pdf"


class JobStatus(StrEnum):
    queued = "queued"
    inspecting = "inspecting"
    running = "running"
    needs_password = "needs_password"
    completed = "completed"
    failed = "failed"


class EngineCapabilities(BaseModel):
    word_com: bool = False
    ppt_com: bool = False
    excel_com: bool = False
    libreoffice: bool = False


class OcrCapabilities(BaseModel):
    rapidocr: bool = False
    tesseract_eng: bool = False
    tesseract_ben: bool = False


class CapabilitiesResponse(BaseModel):
    runtime: Literal["local", "desktop", "vercel"]
    storage_mode: Literal["local", "vercel_blob", "stateless_direct"]
    max_file_mb: int
    max_batch_mb: int
    job_ttl_seconds: int
    engines: EngineCapabilities
    ocr: OcrCapabilities


class ConversionOptions(BaseModel):
    # Word -> PDF
    include_comments: bool = False

    # PPTX -> PDF
    include_hidden_slides: bool = False
    include_notes: bool = False

    # XLSX -> PDF
    fit_to_page_width: bool = True
    orientation: Literal["auto", "portrait", "landscape"] = "auto"

    # OCR & PDF layout
    ocr_enabled: bool = False
    ocr_language: Literal["eng", "ben+eng"] = "eng"
    pdf_layout_mode: Literal["auto", "exact_layout", "flowing"] = "auto"

    # DOCX / PDF -> PPTX
    slide_mode: Literal["smart_editable", "exact_visual"] = "smart_editable"
    aspect_ratio: Literal["16:9", "4:3"] = "16:9"
    theme: Literal["corporate_slate", "executive_navy", "minimal_daylight"] = "corporate_slate"
    max_bullets_per_slide: int = Field(default=6, ge=2, le=12)

    # Images -> PDF
    page_size: Literal["fit", "a4", "letter"] = "a4"
    margin_mm: int = Field(default=10, ge=0, le=50)

    # PDF -> Images
    image_format: Literal["png", "jpg"] = "png"
    dpi: int = Field(default=200, ge=72, le=600)

    # Page range / Split / Merge
    page_range: str | None = None
    per_file_ranges: list[str | None] | None = None
    split_mode: Literal["every_page", "ranges", "fixed_chunk"] = "every_page"
    split_chunk_size: int = Field(default=1, ge=1, le=500)

    # Compress PDF
    compression_preset: Literal["high_quality", "balanced", "maximum"] = "balanced"

    # Passwords (optional upfront or retry)
    password: str | None = None
    passwords: list[str | None] | None = None


class InspectFileResult(BaseModel):
    filename: str
    size_bytes: int
    detected_format: str
    mime_type: str
    is_valid: bool
    error: str | None = None
    unsupported_reason: str | None = None
    is_encrypted: bool = False
    encryption_kind: Literal["pdf", "ooxml", "legacy_office"] | None = None
    page_count: int | None = None
    pdf_type: Literal["native_text", "hybrid", "scanned"] | None = None
    warnings: list[str] = Field(default_factory=list)
    recommended_tools: list[ToolId] = Field(default_factory=list)


class InspectResponse(BaseModel):
    files: list[InspectFileResult]


class InspectUrlItem(BaseModel):
    url: str
    filename: str


class InspectUrlRequest(BaseModel):
    files: list[InspectUrlItem]


class BatchItemSpec(BaseModel):
    tool_id: ToolId
    options: ConversionOptions = Field(default_factory=ConversionOptions)
    password: str | None = None


class BatchManifest(BaseModel):
    mode: Literal["per_file", "combined"] = "per_file"
    tool_id: ToolId | None = None
    options: ConversionOptions = Field(default_factory=ConversionOptions)
    items: list[BatchItemSpec] = Field(default_factory=list)


class UnlockRequest(BaseModel):
    password: str
    file_index: int = 0


class JobRecord(BaseModel):
    job_id: str
    batch_id: str
    filename: str
    input_filenames: list[str]
    source_format: str
    tool_id: ToolId
    status: JobStatus
    progress: int = Field(default=0, ge=0, le=100)
    stage: str = "queued"
    encryption_kind: Literal["pdf", "ooxml", "legacy_office"] | None = None
    needs_password_file_index: int | None = None
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    output_filename: str | None = None
    output_content_type: str | None = None
    output_size_bytes: int | None = None
    stats: dict[str, Any] = Field(default_factory=dict)
    has_preview: bool = False
    created_at: float
    updated_at: float


class BatchRecord(BaseModel):
    batch_id: str
    created_at: float
    expires_at: float
    ttl_seconds: int
    status: Literal["queued", "running", "completed", "partial", "failed"]
    jobs: list[JobRecord]


class PreviewPageItem(BaseModel):
    page: int
    url: str | None = None
    data_url: str | None = None
    width: int | None = None
    height: int | None = None


class SlideSummaryItem(BaseModel):
    index: int
    title: str
    bullets: list[str] = Field(default_factory=list)
    has_table: bool = False
    has_image: bool = False


class PreviewResponse(BaseModel):
    job_id: str | None = None
    kind: Literal["images", "slides_summary", "doc_summary"]
    total_pages: int = 0
    rendered_pages: int = 0
    pages: list[PreviewPageItem] = Field(default_factory=list)
    slides: list[SlideSummaryItem] = Field(default_factory=list)
    paragraphs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stats: dict[str, Any] = Field(default_factory=dict)


class StatelessUrlFile(BaseModel):
    url: str
    filename: str


class StatelessConvertJsonRequest(BaseModel):
    files: list[StatelessUrlFile]
    tool_id: ToolId
    options: ConversionOptions = Field(default_factory=ConversionOptions)
    password: str | None = None
    passwords: list[str | None] | None = None


class StatelessPreviewJsonRequest(BaseModel):
    url: str
    filename: str
    max_pages: int = Field(default=12, ge=1, le=24)
