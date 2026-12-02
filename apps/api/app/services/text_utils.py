from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

# XML 1.0 valid character ranges: #x9 | #xA | #xD | [#x20-#xD7FF] | [#xE000-#xFFFD] | [#x10000-#x10FFFF]
_ILLEGAL_XML_CHARS_RE = re.compile(
    r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]"
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_SAFE_DISK_STEM_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SAFE_EXT_RE = re.compile(r"^\.[a-z0-9]{1,10}$")


def sanitize_xml_text(text: str) -> str:
    """Strip XML 1.0 illegal control characters and lone surrogates while keeping valid Unicode."""
    if not text:
        return ""
    return _ILLEGAL_XML_CHARS_RE.sub("", text)


def sanitize_display_filename(filename: str, fallback: str = "document") -> str:
    """Strip directory components and control characters while preserving UTF-8 characters."""
    cleaned = filename.replace("\\", "/")
    base = Path(cleaned).name
    base = _CONTROL_CHARS_RE.sub("", base).strip()
    base = base.replace("/", "_").replace("\\", "_")
    if not base or base in {".", ".."}:
        return fallback
    # Strip Windows forbidden filename characters without removing Unicode letters
    for ch in '<>:"|?*':
        base = base.replace(ch, "_")
    return base


def sanitize_disk_filename(filename: str, fallback: str = "document") -> str:
    """Return a strict ASCII-safe filename suitable for temp disk paths and CLI/COM calls."""
    display = sanitize_display_filename(filename, fallback=fallback)
    p = Path(display)
    ext = p.suffix.lower()
    if not _SAFE_EXT_RE.match(ext):
        ext = ""
    stem = _SAFE_DISK_STEM_RE.sub("_", p.stem).strip("._-")
    if not stem:
        stem = fallback
    stem = stem[:80]
    return f"{stem}{ext}"


def build_rfc5987_content_disposition(
    filename: str,
    disposition: str = "attachment",
) -> str:
    """Build an RFC 5987 Content-Disposition header preserving UTF-8/Bangla filenames."""
    display = sanitize_display_filename(filename)
    p = Path(display)
    ext = p.suffix if _SAFE_EXT_RE.match(p.suffix.lower()) else ""
    ascii_stem = re.sub(r"[^A-Za-z0-9._ -]", "_", p.stem).strip("._ ")
    if not ascii_stem:
        ascii_stem = "document"
    ascii_fallback = f"{ascii_stem[:80]}{ext}".replace('"', "_")
    encoded = urllib.parse.quote(display, safe="")
    return f'{disposition}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}'


def parse_page_range_groups(spec: str, total_pages: int) -> list[list[int]]:
    """Parse a 1-indexed page range expression like '1-3, 5, 8-10' into ordered page groups."""
    if total_pages < 1:
        raise ValueError("Document has no pages to select.")
    if not spec or not spec.strip():
        raise ValueError("Page range cannot be empty.")

    groups: list[list[int]] = []
    parts = [part.strip() for part in spec.split(",")]
    if any(not part for part in parts):
        raise ValueError(f"Malformed page range '{spec}': empty segment.")

    for part in parts:
        if "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2 or not bounds[0].strip() or not bounds[1].strip():
                raise ValueError(f"Malformed range '{part}' in '{spec}'.")
            try:
                start = int(bounds[0].strip())
                end = int(bounds[1].strip())
            except ValueError as exc:
                raise ValueError(f"Non-numeric page range '{part}'.") from exc
            if start < 1 or end < 1:
                raise ValueError(f"Page numbers must be >= 1 (got '{part}').")
            if start > end:
                raise ValueError(f"Reversed page range '{part}': start exceeds end.")
            if end > total_pages:
                raise ValueError(
                    f"Page range '{part}' exceeds document length ({total_pages} pages)."
                )
            groups.append(list(range(start, end + 1)))
        else:
            try:
                page_num = int(part)
            except ValueError as exc:
                raise ValueError(f"Invalid page number '{part}'.") from exc
            if page_num < 1 or page_num > total_pages:
                raise ValueError(
                    f"Page {page_num} is out of bounds (1-{total_pages})."
                )
            groups.append([page_num])

    return groups


def parse_page_ranges(spec: str, total_pages: int) -> list[int]:
    """Parse a 1-indexed page range expression into a deduplicated ordered list of pages."""
    groups = parse_page_range_groups(spec, total_pages)
    seen: dict[int, None] = {}
    for group in groups:
        for page_num in group:
            seen[page_num] = None
    return list(seen.keys())
