from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

from app.config import Settings
from app.models.schemas import CapabilitiesResponse, EngineCapabilities, OcrCapabilities

_OFFICE16_DIRS = [
    Path(r"C:\Program Files\Microsoft Office\root\Office16"),
    Path(r"C:\Program Files (x86)\Microsoft Office\root\Office16"),
    Path(r"C:\Program Files\Microsoft Office\Office16"),
    Path(r"C:\Program Files (x86)\Microsoft Office\Office16"),
    Path(r"C:\Program Files\Microsoft Office\Office15"),
    Path(r"C:\Program Files (x86)\Microsoft Office\Office15"),
]

_LIBREOFFICE_PATHS = [
    Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
    Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    Path("/usr/bin/soffice"),
    Path("/usr/bin/libreoffice"),
    Path("/usr/local/bin/soffice"),
]

_TESSERACT_PATHS = [
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    Path("/usr/bin/tesseract"),
    Path("/usr/local/bin/tesseract"),
]


def find_office_exe(exe_name: str) -> Path | None:
    """Locate an MS Office executable via PATH, common install dirs, or Windows registry."""
    if sys.platform != "win32":
        return None
    from_path = shutil.which(exe_name)
    if from_path:
        return Path(from_path)
    for folder in _OFFICE16_DIRS:
        candidate = folder / exe_name
        if candidate.is_file():
            return candidate
    try:
        import winreg

        subkey = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    if val and Path(val).is_file():
                        return Path(val)
            except OSError:
                continue
    except Exception:
        pass
    return None


def find_soffice_path() -> Path | None:
    """Locate LibreOffice soffice executable if installed."""
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return Path(found)
    for path in _LIBREOFFICE_PATHS:
        if path.is_file():
            return path
    return None


def find_tesseract_path() -> Path | None:
    """Locate Tesseract OCR binary if installed."""
    found = shutil.which("tesseract")
    if found:
        return Path(found)
    for path in _TESSERACT_PATHS:
        if path.is_file():
            return path
    return None


def _probe_tesseract_langs(tesseract_exe: Path) -> set[str]:
    try:
        proc = subprocess.run(
            [str(tesseract_exe), "--list-langs"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        langs = set()
        for line in output.splitlines():
            token = line.strip()
            if token and not token.lower().startswith("list of available"):
                langs.add(token)
        return langs
    except Exception:
        return set()


def _has_pywin32() -> bool:
    if sys.platform != "win32":
        return False
    return (
        importlib.util.find_spec("win32com") is not None
        and importlib.util.find_spec("pythoncom") is not None
    )


def detect_capabilities(settings: Settings) -> CapabilitiesResponse:
    """Probe available local office COM, LibreOffice, OCR engines, and storage mode."""
    com_allowed = (
        sys.platform == "win32"
        and not settings.disable_com
        and os.environ.get("DOCFORGE_DISABLE_COM") != "1"
        and _has_pywin32()
    )

    engines = EngineCapabilities(
        word_com=bool(com_allowed and find_office_exe("WINWORD.EXE") is not None),
        ppt_com=bool(com_allowed and find_office_exe("POWERPNT.EXE") is not None),
        excel_com=bool(com_allowed and find_office_exe("EXCEL.EXE") is not None),
        libreoffice=find_soffice_path() is not None,
    )

    has_rapidocr = (
        importlib.util.find_spec("rapidocr_onnxruntime") is not None
        and importlib.util.find_spec("onnxruntime") is not None
    )

    tesseract_eng = False
    tesseract_ben = False
    if importlib.util.find_spec("pytesseract") is not None:
        tess_exe = find_tesseract_path()
        if tess_exe is not None:
            langs = _probe_tesseract_langs(tess_exe)
            tesseract_eng = "eng" in langs
            tesseract_ben = "ben" in langs

    ocr = OcrCapabilities(
        rapidocr=has_rapidocr,
        tesseract_eng=tesseract_eng,
        tesseract_ben=tesseract_ben,
    )

    return CapabilitiesResponse(
        runtime=settings.resolved_runtime,
        storage_mode=settings.resolved_storage_mode,
        max_file_mb=settings.max_file_mb,
        max_batch_mb=settings.max_batch_mb,
        job_ttl_seconds=settings.job_ttl_seconds,
        engines=engines,
        ocr=ocr,
    )
