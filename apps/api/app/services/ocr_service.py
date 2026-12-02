from __future__ import annotations

import io
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image

from app.models.schemas import CapabilitiesResponse
from app.services.exceptions import ConversionError
from app.services.text_utils import sanitize_xml_text


@dataclass(slots=True)
class OcrLine:
    text: str
    bbox: tuple[float, float, float, float]
    confidence: float


@dataclass(slots=True)
class OcrPageResult:
    lines: list[OcrLine]
    full_text: str
    engine_used: str
    language: str


_RAPID_LOCK = threading.Lock()
_RAPID_OCR_INSTANCE = None


def _get_rapidocr():
    global _RAPID_OCR_INSTANCE
    with _RAPID_LOCK:
        if _RAPID_OCR_INSTANCE is None:
            from rapidocr_onnxruntime import RapidOCR

            _RAPID_OCR_INSTANCE = RapidOCR()
        return _RAPID_OCR_INSTANCE


def _run_rapidocr(image_bytes: bytes) -> list[OcrLine]:
    engine = _get_rapidocr()
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        arr = np.array(rgb)

    result, _ = engine(arr)
    if not result:
        return []

    lines: list[OcrLine] = []
    for entry in result:
        box, raw_text, score = entry
        text = sanitize_xml_text(str(raw_text)).strip()
        if not text:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        lines.append(
            OcrLine(
                text=text,
                bbox=(min(xs), min(ys), max(xs), max(ys)),
                confidence=float(score),
            )
        )

    lines.sort(key=lambda ln: (round(ln.bbox[1] / 12.0), ln.bbox[0]))
    return lines


def _run_tesseract(image_bytes: bytes, lang: str) -> list[OcrLine]:
    import pytesseract

    with Image.open(io.BytesIO(image_bytes)) as img:
        rgb = img.convert("RGB")
        data = pytesseract.image_to_data(
            rgb,
            lang=lang,
            config="--psm 6",
            output_type=pytesseract.Output.DICT,
        )

    grouped: dict[tuple[int, int, int], list[tuple[float, float, float, float, str, float]]] = {}
    count = len(data.get("text", []))
    for i in range(count):
        word = sanitize_xml_text(str(data["text"][i])).strip()
        if not word:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue
        key = (
            int(data["block_num"][i]),
            int(data["par_num"][i]),
            int(data["line_num"][i]),
        )
        x0 = float(data["left"][i])
        y0 = float(data["top"][i])
        x1 = x0 + float(data["width"][i])
        y1 = y0 + float(data["height"][i])
        grouped.setdefault(key, []).append((x0, y0, x1, y1, word, conf))

    lines: list[OcrLine] = []
    for words in grouped.values():
        words.sort(key=lambda w: w[0])
        text = " ".join(w[4] for w in words)
        x0 = min(w[0] for w in words)
        y0 = min(w[1] for w in words)
        x1 = max(w[2] for w in words)
        y1 = max(w[3] for w in words)
        avg_conf = sum(w[5] for w in words) / max(1, len(words)) / 100.0
        lines.append(OcrLine(text=text, bbox=(x0, y0, x1, y1), confidence=avg_conf))

    lines.sort(key=lambda ln: (ln.bbox[1], ln.bbox[0]))
    return lines


def run_ocr_on_image(
    image_bytes: bytes,
    language: str,
    capabilities: CapabilitiesResponse,
) -> OcrPageResult:
    """Run Hybrid OCR (Tesseract for ben+eng, RapidOCR or Tesseract for eng)."""
    lang = language or "eng"
    if lang == "ben+eng":
        if not capabilities.ocr.tesseract_ben:
            raise ConversionError(
                "Bangla OCR ('ben+eng') requires Tesseract with Bengali traineddata locally "
                "(or use the Web deployment)."
            )
        lines = _run_tesseract(image_bytes, "ben+eng")
        engine_used = "tesseract_ben+eng"
    elif lang == "eng":
        if capabilities.ocr.rapidocr:
            lines = _run_rapidocr(image_bytes)
            engine_used = "rapidocr"
        elif capabilities.ocr.tesseract_eng:
            lines = _run_tesseract(image_bytes, "eng")
            engine_used = "tesseract_eng"
        else:
            raise ConversionError("No English OCR engine (RapidOCR or Tesseract) is available.")
    else:
        raise ConversionError(f"Unsupported OCR language '{lang}'. Choose 'eng' or 'ben+eng'.")

    full_text = "\n".join(line.text for line in lines)
    return OcrPageResult(
        lines=lines,
        full_text=full_text,
        engine_used=engine_used,
        language=lang,
    )
