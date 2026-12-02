from __future__ import annotations

import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import msoffcrypto
import openpyxl
import pymupdf

from app.config import Settings
from app.models.schemas import CapabilitiesResponse, ConversionOptions
from app.services.capabilities import find_soffice_path
from app.services.com_worker import get_com_worker_pool
from app.services.exceptions import ConversionError, NeedsPasswordError

_OLE2_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"

__all__ = [
    "NeedsPasswordError",
    "build_libreoffice_command",
    "convert_office_to_pdf",
    "prepare_office_input",
]


def prepare_office_input(
    input_path: Path,
    work_dir: Path,
    source_format: str,
    password: str | None = None,
    file_index: int = 0,
) -> Path:
    """Verify OOXML encryption and decrypt to a temporary unencrypted Office file if needed."""
    with open(input_path, "rb") as f:
        header = f.read(8)
        if not header.startswith(_OLE2_MAGIC):
            return input_path
        f.seek(0)
        office_file = msoffcrypto.OfficeFile(f)
        if not office_file.is_encrypted():
            return input_path

        if source_format in {"doc", "xls", "ppt"}:
            raise ConversionError(
                "Legacy encrypted binary Office files cannot be unlocked automatically—"
                "please remove the password or save as .docx/.xlsx/.pptx first."
            )

        if not password:
            raise NeedsPasswordError(
                "ooxml",
                "Password required to unlock encrypted Office document.",
                file_index=file_index,
            )

        decrypted_path = work_dir / f"unlocked_{input_path.name}"
        try:
            office_file.load_key(password=password)
            with open(decrypted_path, "wb") as out_f:
                office_file.decrypt(out_f)
        except Exception as exc:
            decrypted_path.unlink(missing_ok=True)
            raise NeedsPasswordError(
                "ooxml",
                "Incorrect password for Office document.",
                file_index=file_index,
            ) from exc

        if not zipfile.is_zipfile(decrypted_path):
            decrypted_path.unlink(missing_ok=True)
            raise NeedsPasswordError(
                "ooxml",
                "Incorrect password for Office document.",
                file_index=file_index,
            )
        return decrypted_path


def build_libreoffice_command(
    soffice_exe: Path,
    input_path: Path,
    out_dir: Path,
    profile_dir: Path,
) -> list[str]:
    """Build an isolated headless LibreOffice PDF conversion CLI command."""
    return [
        str(soffice_exe),
        "--headless",
        "--norestore",
        "--nofirststartwizard",
        f"-env:UserInstallation={profile_dir.as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(input_path),
    ]


def _prepare_xlsx_page_setup(input_path: Path, work_dir: Path, options: ConversionOptions) -> Path:
    """Apply auto-landscape and fit-to-page-width to an .xlsx copy for LibreOffice export."""
    prepared = work_dir / f"pagesetup_{input_path.name}"
    wb = openpyxl.load_workbook(input_path)
    try:
        for ws in wb.worksheets:
            max_col = 0
            for row in ws.iter_rows(values_only=True):
                for idx, val in enumerate(row, start=1):
                    if val is not None and idx > max_col:
                        max_col = idx
            if options.fit_to_page_width:
                ws.sheet_properties.pageSetUpPr.fitToPage = True
                ws.page_setup.fitToWidth = 1
                ws.page_setup.fitToHeight = 0
            if options.orientation == "landscape" or (
                options.orientation == "auto" and max_col > 6
            ):
                ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
            elif options.orientation == "portrait" or (
                options.orientation == "auto" and max_col <= 6
            ):
                ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
        wb.save(prepared)
    finally:
        wb.close()
    return prepared


def _convert_word_com(src: Path, dst: Path, options: ConversionOptions) -> None:
    import gc

    import win32com.client

    word = win32com.client.DispatchEx("Word.Application")
    doc = None
    try:
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(
            str(src.resolve()),
            ConfirmConversions=False,
            ReadOnly=True,
            AddToRecentFiles=False,
            PasswordDocument="",
            Visible=False,
        )
        if not options.include_comments:
            try:
                doc.ShowRevisions = False
            except Exception:
                pass
        item_mode = 7 if options.include_comments else 0
        doc.ExportAsFixedFormat(
            OutputFileName=str(dst.resolve()),
            ExportFormat=17,
            OpenAfterExport=False,
            OptimizeFor=0,
            Range=0,
            Item=item_mode,
            IncludeDocProps=True,
            KeepIRM=True,
            CreateBookmarks=1,
        )
    finally:
        if doc is not None:
            try:
                doc.Close(0)
            except Exception:
                pass
            doc = None
            gc.collect()
        try:
            word.Quit(0)
        except Exception:
            pass
        word = None
        gc.collect()


def _convert_ppt_com(src: Path, dst: Path, options: ConversionOptions) -> None:
    import gc

    import win32com.client

    ppt = win32com.client.DispatchEx("PowerPoint.Application")
    pres = None
    try:
        try:
            ppt.DisplayAlerts = 1
        except Exception:
            pass
        pres = ppt.Presentations.Open(
            str(src.resolve()),
            ReadOnly=1,
            Untitled=0,
            WithWindow=0,
        )
        if options.include_hidden_slides or options.include_notes:
            output_type = 5 if options.include_notes else 2
            pres.ExportAsFixedFormat(
                Path=str(dst.resolve()),
                FixedFormatType=2,
                Intent=1,
                FrameSlides=0,
                HandoutOrder=1,
                OutputType=output_type,
                PrintHiddenSlides=-1 if options.include_hidden_slides else 0,
            )
        else:
            pres.SaveAs(str(dst.resolve()), 32)
    finally:
        if pres is not None:
            try:
                pres.Close()
            except Exception:
                pass
            pres = None
            gc.collect()
        try:
            ppt.Quit()
        except Exception:
            pass
        ppt = None
        gc.collect()


def _convert_excel_com(src: Path, dst: Path, options: ConversionOptions) -> None:
    import gc

    import win32com.client

    excel = win32com.client.DispatchEx("Excel.Application")
    wb = None
    try:
        excel.Visible = False
        excel.DisplayAlerts = False
        excel.ScreenUpdating = False
        wb = excel.Workbooks.Open(
            str(src.resolve()),
            UpdateLinks=0,
            ReadOnly=True,
            IgnoreReadOnlyRecommended=True,
        )
        for sheet in wb.Worksheets:
            used = sheet.UsedRange
            col_count = int(used.Columns.Count) if used is not None else 0
            ps = sheet.PageSetup
            if options.fit_to_page_width:
                ps.Zoom = False
                ps.FitToPagesWide = 1
                ps.FitToPagesTall = False
            if options.orientation == "landscape":
                ps.Orientation = 2
            elif options.orientation == "portrait":
                ps.Orientation = 1
            elif col_count > 6:
                ps.Orientation = 2
            else:
                ps.Orientation = 1

        wb.ExportAsFixedFormat(
            Type=0,
            Filename=str(dst.resolve()),
            Quality=0,
            IncludeDocProperties=True,
            IgnorePrintAreas=False,
            OpenAfterPublish=False,
        )
    finally:
        if wb is not None:
            try:
                wb.Close(False)
            except Exception:
                pass
            wb = None
            gc.collect()
        try:
            excel.Quit()
        except Exception:
            pass
        excel = None
        gc.collect()


def _convert_via_libreoffice(
    src: Path,
    dst: Path,
    source_format: str,
    options: ConversionOptions,
    timeout_seconds: int,
) -> None:
    soffice = find_soffice_path()
    if soffice is None:
        raise ConversionError(
            "Neither Microsoft Office COM nor LibreOffice (soffice) is available in this runtime."
        )

    with tempfile.TemporaryDirectory(prefix="docforge_lo_") as tmp:
        tmp_dir = Path(tmp)
        profile_dir = tmp_dir / "profile"
        out_dir = tmp_dir / "out"
        profile_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        effective_src = src
        if source_format == "xlsx":
            effective_src = _prepare_xlsx_page_setup(src, tmp_dir, options)

        cmd = build_libreoffice_command(soffice, effective_src, out_dir, profile_dir)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        produced = out_dir / f"{effective_src.stem}.pdf"
        if proc.returncode != 0 or not produced.is_file():
            err = (proc.stderr or proc.stdout or "").strip()
            raise ConversionError(f"LibreOffice conversion failed: {err or 'unknown error'}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(produced), str(dst))


def convert_office_to_pdf(
    input_path: Path,
    output_path: Path,
    source_format: str,
    options: ConversionOptions,
    capabilities: CapabilitiesResponse,
    settings: Settings,
) -> dict[str, Any]:
    """Convert DOCX/DOC/PPTX/PPT/XLSX/XLS to PDF using MS Office COM or isolated LibreOffice."""
    fmt = source_format.lower().lstrip(".")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="docforge_office_") as tmp:
        tmp_dir = Path(tmp)
        prepared_input = prepare_office_input(
            input_path=input_path,
            work_dir=tmp_dir,
            source_format=fmt,
            password=options.password,
        )

        engine_used = "libreoffice"
        pool = get_com_worker_pool()
        if fmt in {"docx", "doc"} and capabilities.engines.word_com:
            engine_used = "word_com"
            pool.run_com_task(
                lambda: _convert_word_com(prepared_input, output_path, options),
                timeout_seconds=settings.com_timeout_seconds,
            )
        elif fmt in {"pptx", "ppt"} and capabilities.engines.ppt_com:
            engine_used = "ppt_com"
            pool.run_com_task(
                lambda: _convert_ppt_com(prepared_input, output_path, options),
                timeout_seconds=settings.com_timeout_seconds,
            )
        elif fmt in {"xlsx", "xls"} and capabilities.engines.excel_com:
            engine_used = "excel_com"
            pool.run_com_task(
                lambda: _convert_excel_com(prepared_input, output_path, options),
                timeout_seconds=settings.com_timeout_seconds,
            )
        elif capabilities.engines.libreoffice:
            _convert_via_libreoffice(
                prepared_input,
                output_path,
                fmt,
                options,
                timeout_seconds=settings.com_timeout_seconds,
            )
        else:
            raise ConversionError(
                f"No compatible conversion engine available for '.{fmt}' (Microsoft Office COM or LibreOffice required)."
            )

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise ConversionError("Office-to-PDF conversion produced an empty output file.")

    with pymupdf.open(output_path) as pdf:
        page_count = len(pdf)

    return {
        "engine_used": engine_used,
        "page_count": page_count,
        "size_bytes": output_path.stat().st_size,
    }
