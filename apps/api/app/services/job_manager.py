from __future__ import annotations

import asyncio
import io
import json
import secrets
import shutil
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import msoffcrypto
import pikepdf
from fastapi import HTTPException

from app.config import Settings
from app.models.schemas import (
    BatchManifest,
    BatchRecord,
    ConversionOptions,
    JobRecord,
    JobStatus,
    PreviewResponse,
    ToolId,
)
from app.services.capabilities import detect_capabilities
from app.services.conversion_dispatcher import infer_default_tool, run_tool_conversion
from app.services.exceptions import ConversionError, NeedsPasswordError
from app.services.inspector import inspect_file_bytes
from app.services.preview import generate_preview_for_file, render_pdf_page_png
from app.services.text_utils import sanitize_disk_filename, sanitize_display_filename


def make_unique_zip_name(raw_name: str, seen_lower: set[str]) -> str:
    """Deduplicate colliding ZIP archive entry filenames into 'name (2).ext' etc."""
    display = sanitize_display_filename(raw_name)
    if display.lower() not in seen_lower:
        seen_lower.add(display.lower())
        return display
    p = Path(display)
    stem, suffix = p.stem, p.suffix
    counter = 2
    while True:
        candidate = f"{stem} ({counter}){suffix}"
        if candidate.lower() not in seen_lower:
            seen_lower.add(candidate.lower())
            return candidate
        counter += 1


def _verify_unlock_password(path: Path, encryption_kind: str, password: str) -> bool:
    if encryption_kind == "pdf":
        try:
            with pikepdf.open(path, password=password):
                return True
        except pikepdf.PasswordError:
            return False
    if encryption_kind == "ooxml":
        try:
            with open(path, "rb") as f:
                office_file = msoffcrypto.OfficeFile(f)
                office_file.load_key(password=password)
                out = io.BytesIO()
                office_file.decrypt(out)
                out.seek(0)
                return zipfile.is_zipfile(out)
        except Exception:
            return False
    return True


@dataclass
class _JobState:
    record: JobRecord
    input_paths: list[Path]
    display_names: list[str]
    options: ConversionOptions
    job_dir: Path
    output_path: Path | None = None
    preview_dir: Path | None = None
    preview_cache: PreviewResponse | None = None
    passwords: list[str | None] = field(default_factory=list)


@dataclass
class _BatchState:
    batch_id: str
    session_id: str
    batch_dir: Path
    created_at: float
    expires_at: float
    ttl_seconds: int
    jobs: list[_JobState]
    subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = field(
        default_factory=set
    )

    def to_record(self) -> BatchRecord:
        statuses = [j.record.status for j in self.jobs]
        if not statuses:
            batch_status = "completed"
        elif any(s in {JobStatus.queued, JobStatus.inspecting, JobStatus.running} for s in statuses):
            batch_status = (
                "running"
                if any(s == JobStatus.running for s in statuses)
                else "queued"
            )
        elif all(s == JobStatus.completed for s in statuses):
            batch_status = "completed"
        elif all(s == JobStatus.failed for s in statuses):
            batch_status = "failed"
        else:
            batch_status = "partial"

        return BatchRecord(
            batch_id=self.batch_id,
            created_at=self.created_at,
            expires_at=self.expires_at,
            ttl_seconds=self.ttl_seconds,
            status=batch_status,
            jobs=[j.record.model_copy(deep=True) for j in self.jobs],
        )


def sweep_expired_batches(
    settings: Settings,
    manager: JobManager | None = None,
) -> int:
    """Remove expired temp batch folders from disk (and in-memory records if manager passed)."""
    now = time.time()
    removed = 0
    work_dir = settings.work_dir

    if manager is not None:
        with manager._lock:
            expired_ids = [
                bid
                for bid, b in list(manager._batches.items())
                if now >= b.expires_at
            ]
            for bid in expired_ids:
                b = manager._batches.pop(bid, None)
                if b is not None:
                    for j in b.jobs:
                        manager._jobs.pop(j.record.job_id, None)
                    shutil.rmtree(b.batch_dir, ignore_errors=True)
                    removed += 1

    if work_dir.is_dir():
        for entry in work_dir.iterdir():
            if not entry.is_dir():
                continue
            try:
                mtime = entry.stat().st_mtime
                if now - mtime >= settings.job_ttl_seconds:
                    shutil.rmtree(entry, ignore_errors=True)
                    removed += 1
            except OSError:
                continue
    return removed


class JobManager:
    """Session-scoped local/desktop bounded job queue with SSE and TTL cleanup."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.RLock()
        self._batches: dict[str, _BatchState] = {}
        self._jobs: dict[str, tuple[str, _JobState]] = {}
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, settings.max_concurrent_jobs),
            thread_name_prefix="docforge-job",
        )

    def _publish(self, batch: _BatchState, event_type: str) -> None:
        with self._lock:
            payload = {"type": event_type, "batch": batch.to_record().model_dump(mode="json")}
            subs = list(batch.subscribers)
        for loop, q in subs:
            if loop.is_closed():
                continue
            try:
                loop.call_soon_threadsafe(self._try_put, q, payload)
            except RuntimeError:
                pass

    @staticmethod
    def _try_put(q: asyncio.Queue[dict[str, Any]], payload: dict[str, Any]) -> None:
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            pass

    def _get_batch_for_session(self, batch_id: str, session_id: str | None) -> _BatchState:
        with self._lock:
            batch = self._batches.get(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="Batch not found or expired.")
        if not session_id or batch.session_id != session_id:
            raise HTTPException(
                status_code=403,
                detail="Access denied: batch belongs to a different browser session.",
            )
        return batch

    def _get_job_for_session(
        self,
        job_id: str,
        session_id: str | None,
    ) -> tuple[_BatchState, _JobState]:
        with self._lock:
            entry = self._jobs.get(job_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="Job not found or expired.")
        batch_id, job = entry
        batch = self._get_batch_for_session(batch_id, session_id)
        return batch, job

    async def create_batch(
        self,
        session_id: str,
        files_data: list[tuple[str, bytes]],
        manifest: BatchManifest,
    ) -> BatchRecord:
        if not files_data:
            raise HTTPException(status_code=400, detail="At least one file is required.")

        total_bytes = sum(len(data) for _, data in files_data)
        if total_bytes > self._settings.max_batch_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Batch exceeds {self._settings.max_batch_mb} MB limit.",
            )
        for fname, data in files_data:
            if len(data) > self._settings.max_file_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"File '{fname}' exceeds {self._settings.max_file_mb} MB limit.",
                )

        now = time.time()
        batch_id = f"b_{secrets.token_hex(8)}"
        batch_dir = self._settings.work_dir / batch_id
        inputs_dir = batch_dir / "inputs"
        inputs_dir.mkdir(parents=True, exist_ok=True)

        staged_paths: list[Path] = []
        display_names: list[str] = []
        inspections = []
        for idx, (raw_name, raw_bytes) in enumerate(files_data):
            disp = sanitize_display_filename(raw_name)
            disk_name = f"{idx:02d}_{sanitize_disk_filename(disp)}"
            disk_path = inputs_dir / disk_name
            disk_path.write_bytes(raw_bytes)
            staged_paths.append(disk_path)
            display_names.append(disp)
            inspections.append(inspect_file_bytes(raw_bytes, disp))

        jobs_state: list[_JobState] = []

        if manifest.mode == "combined":
            if manifest.tool_id is None:
                raise HTTPException(status_code=400, detail="tool_id is required for combined batch.")
            job_id = f"j_{secrets.token_hex(8)}"
            job_dir = batch_dir / job_id
            job_dir.mkdir(parents=True, exist_ok=True)
            opts = manifest.options.model_copy(deep=True)
            pws = (
                list(opts.passwords)
                if opts.passwords
                else [opts.password] + [None] * max(0, len(staged_paths) - 1)
            )
            if len(pws) < len(staged_paths):
                pws.extend([None] * (len(staged_paths) - len(pws)))
            opts.passwords = pws

            invalid_msg = next(
                (ins.error or ins.unsupported_reason for ins in inspections if not ins.is_valid),
                None,
            )
            primary_name = (
                display_names[0]
                if len(display_names) == 1
                else f"{display_names[0]} (+{len(display_names) - 1} more)"
            )
            rec = JobRecord(
                job_id=job_id,
                batch_id=batch_id,
                filename=primary_name,
                input_filenames=display_names,
                source_format=inspections[0].detected_format,
                tool_id=manifest.tool_id,
                status=JobStatus.failed if invalid_msg else JobStatus.queued,
                progress=0,
                stage="failed" if invalid_msg else "queued",
                error=invalid_msg,
                warnings=[w for ins in inspections for w in ins.warnings],
                created_at=now,
                updated_at=now,
            )
            jobs_state.append(
                _JobState(
                    record=rec,
                    input_paths=staged_paths,
                    display_names=display_names,
                    options=opts,
                    job_dir=job_dir,
                    passwords=pws,
                )
            )
        else:
            for idx, (disk_path, disp, ins) in enumerate(
                zip(staged_paths, display_names, inspections, strict=True)
            ):
                item_spec = manifest.items[idx] if idx < len(manifest.items) else None
                opts = (
                    item_spec.options.model_copy(deep=True)
                    if item_spec
                    else manifest.options.model_copy(deep=True)
                )
                if item_spec and item_spec.password is not None:
                    opts.password = item_spec.password

                tool_id: ToolId
                pre_error: str | None = None
                if not ins.is_valid:
                    pre_error = ins.error or ins.unsupported_reason or "Invalid or corrupted file."
                    tool_id = (
                        item_spec.tool_id
                        if item_spec
                        else (manifest.tool_id or ToolId.pdf_to_docx)
                    )
                else:
                    if item_spec:
                        tool_id = item_spec.tool_id
                    elif manifest.tool_id:
                        tool_id = manifest.tool_id
                    else:
                        tool_id = infer_default_tool(ins.detected_format)

                job_id = f"j_{secrets.token_hex(8)}"
                job_dir = batch_dir / job_id
                job_dir.mkdir(parents=True, exist_ok=True)
                rec = JobRecord(
                    job_id=job_id,
                    batch_id=batch_id,
                    filename=disp,
                    input_filenames=[disp],
                    source_format=ins.detected_format,
                    tool_id=tool_id,
                    status=JobStatus.failed if pre_error else JobStatus.queued,
                    progress=0,
                    stage="failed" if pre_error else "queued",
                    error=pre_error,
                    warnings=list(ins.warnings),
                    created_at=now,
                    updated_at=now,
                )
                jobs_state.append(
                    _JobState(
                        record=rec,
                        input_paths=[disk_path],
                        display_names=[disp],
                        options=opts,
                        job_dir=job_dir,
                        passwords=[opts.password],
                    )
                )

        batch_state = _BatchState(
            batch_id=batch_id,
            session_id=session_id,
            batch_dir=batch_dir,
            created_at=now,
            expires_at=now + self._settings.job_ttl_seconds,
            ttl_seconds=self._settings.job_ttl_seconds,
            jobs=jobs_state,
        )
        with self._lock:
            self._batches[batch_id] = batch_state
            for j in jobs_state:
                self._jobs[j.record.job_id] = (batch_id, j)
            snapshot = batch_state.to_record()

        for j in jobs_state:
            if j.record.status == JobStatus.queued:
                self._schedule_job(batch_state, j)

        return snapshot

    def _schedule_job(self, batch: _BatchState, job: _JobState) -> None:
        self._executor.submit(self._run_job_sync, batch, job)

    def _run_job_sync(self, batch: _BatchState, job: _JobState) -> None:
        with self._lock:
            if batch.batch_id not in self._batches:
                return
            rec = job.record
            rec.status = JobStatus.running
            rec.progress = 20
            rec.stage = "converting"
            rec.error = None
            rec.updated_at = time.time()
        self._publish(batch, "job_update")

        caps = detect_capabilities(self._settings)
        out_dir = job.job_dir / "output"
        preview_dir = job.job_dir / "preview"

        try:
            out_path, out_name, mime, stats, warnings = run_tool_conversion(
                rec.tool_id,
                job.input_paths,
                job.display_names,
                out_dir,
                job.options,
                caps,
                self._settings,
            )
            with self._lock:
                rec.progress = 85
                rec.stage = "generating_preview"
                rec.updated_at = time.time()
            self._publish(batch, "job_update")

            prev = generate_preview_for_file(
                out_path,
                preview_dir,
                rec.job_id,
                stats,
                warnings,
            )
            with self._lock:
                job.output_path = out_path
                job.preview_dir = preview_dir
                job.preview_cache = prev
                rec.output_filename = out_name
                rec.output_content_type = mime
                rec.output_size_bytes = out_path.stat().st_size
                rec.stats = stats
                rec.warnings = warnings
                rec.has_preview = True
                rec.encryption_kind = None
                rec.needs_password_file_index = None
                rec.status = JobStatus.completed
                rec.progress = 100
                rec.stage = "completed"
                rec.updated_at = time.time()
        except NeedsPasswordError as exc:
            with self._lock:
                rec.status = JobStatus.needs_password
                rec.encryption_kind = exc.encryption_kind
                rec.needs_password_file_index = exc.file_index
                rec.error = exc.message
                rec.progress = 0
                rec.stage = "needs_password"
                rec.updated_at = time.time()
        except (ConversionError, ValueError, TimeoutError) as exc:
            with self._lock:
                rec.status = JobStatus.failed
                rec.error = str(exc)
                rec.progress = 0
                rec.stage = "failed"
                rec.updated_at = time.time()
        except Exception as exc:
            with self._lock:
                rec.status = JobStatus.failed
                rec.error = f"Unexpected conversion error: {exc}"
                rec.progress = 0
                rec.stage = "failed"
                rec.updated_at = time.time()

        self._publish(batch, "job_update")
        with self._lock:
            batch_status = batch.to_record().status
        if batch_status in {"completed", "partial", "failed"}:
            self._publish(batch, "batch_complete")

    async def unlock_job(
        self,
        job_id: str,
        session_id: str | None,
        password: str,
        file_index: int = 0,
    ) -> tuple[bool, JobRecord]:
        batch, job = self._get_job_for_session(job_id, session_id)
        if not job.input_paths or file_index < 0 or file_index >= len(job.input_paths):
            raise HTTPException(status_code=400, detail="Invalid file_index for unlock.")

        target_path = job.input_paths[file_index]
        kind = job.record.encryption_kind
        if not kind:
            ins = inspect_file_bytes(target_path.read_bytes(), job.display_names[file_index])
            kind = ins.encryption_kind or "pdf"

        valid = await asyncio.to_thread(_verify_unlock_password, target_path, kind, password)
        if not valid:
            with self._lock:
                return False, job.record.model_copy(deep=True)

        with self._lock:
            if len(job.passwords) < len(job.input_paths):
                job.passwords.extend([None] * (len(job.input_paths) - len(job.passwords)))
            job.passwords[file_index] = password
            job.options.password = password
            job.options.passwords = list(job.passwords)

            job.record.status = JobStatus.queued
            job.record.error = None
            job.record.progress = 5
            job.record.stage = "queued"
            job.record.updated_at = time.time()
            rec_copy = job.record.model_copy(deep=True)

        self._publish(batch, "job_update")
        self._schedule_job(batch, job)
        return True, rec_copy

    def get_batch(self, batch_id: str, session_id: str | None) -> BatchRecord:
        batch = self._get_batch_for_session(batch_id, session_id)
        with self._lock:
            return batch.to_record()

    def get_job_preview(self, job_id: str, session_id: str | None) -> PreviewResponse:
        _, job = self._get_job_for_session(job_id, session_id)
        with self._lock:
            if job.record.status != JobStatus.completed or job.output_path is None:
                raise HTTPException(status_code=409, detail="Preview unavailable until job completes.")
            if job.preview_cache is None:
                job.preview_cache = generate_preview_for_file(
                    job.output_path,
                    job.preview_dir,
                    job.record.job_id,
                    job.record.stats,
                    job.record.warnings,
                )
            return job.preview_cache

    def get_job_preview_page(
        self,
        job_id: str,
        page_num: int,
        session_id: str | None,
    ) -> bytes:
        _, job = self._get_job_for_session(job_id, session_id)
        with self._lock:
            status = job.record.status
            output_path = job.output_path
            preview_dir = job.preview_dir
        if status != JobStatus.completed or output_path is None:
            raise HTTPException(status_code=409, detail="Job not completed.")
        if preview_dir is not None:
            cached = preview_dir / f"page_{page_num:03d}.png"
            if cached.is_file():
                return cached.read_bytes()
        if output_path.suffix.lower() == ".pdf":
            try:
                return render_pdf_page_png(output_path, page_num)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise HTTPException(status_code=404, detail="Preview page not found.")

    def get_job_download(
        self,
        job_id: str,
        session_id: str | None,
    ) -> tuple[Path, str, str]:
        _, job = self._get_job_for_session(job_id, session_id)
        with self._lock:
            status = job.record.status
            output_path = job.output_path
            out_name = job.record.output_filename or "output.bin"
            out_mime = job.record.output_content_type or "application/octet-stream"
        if status != JobStatus.completed or output_path is None or not output_path.is_file():
            raise HTTPException(status_code=409, detail="Output file not ready.")
        return output_path, out_name, out_mime

    def build_batch_zip(self, batch_id: str, session_id: str | None) -> Path:
        batch = self._get_batch_for_session(batch_id, session_id)
        with self._lock:
            completed = [
                (j.output_path, j.record.output_filename or j.output_path.name)
                for j in batch.jobs
                if j.record.status == JobStatus.completed
                and j.output_path is not None
                and j.output_path.is_file()
            ]
        if not completed:
            raise HTTPException(status_code=409, detail="No completed outputs available in batch.")

        zip_path = batch.batch_dir / f"{batch_id}_bundle.zip"
        seen_lower: set[str] = set()
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for out_path, raw_name in completed:
                assert out_path is not None
                arc_name = make_unique_zip_name(raw_name, seen_lower)
                zf.write(out_path, arcname=arc_name)
        return zip_path

    def wipe_batch(self, batch_id: str, session_id: str | None) -> None:
        batch = self._get_batch_for_session(batch_id, session_id)
        with self._lock:
            self._batches.pop(batch_id, None)
            for job in batch.jobs:
                self._jobs.pop(job.record.job_id, None)
            subs = list(batch.subscribers)
        for loop, q in subs:
            if not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(self._try_put, q, {"type": "wiped"})
                except RuntimeError:
                    pass
        shutil.rmtree(batch.batch_dir, ignore_errors=True)

    async def subscribe_batch_events(self, batch_id: str, session_id: str | None):
        batch = self._get_batch_for_session(batch_id, session_id)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        sub_entry = (loop, queue)
        with self._lock:
            batch.subscribers.add(sub_entry)
            snap = {"type": "snapshot", "batch": batch.to_record().model_dump(mode="json")}
        try:
            yield f"data: {json.dumps(snap)}\n\n"
            if snap["batch"]["status"] in {"completed", "partial", "failed"}:
                return

            while True:
                with self._lock:
                    exists = batch_id in self._batches
                if not exists:
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    if event.get("type") == "wiped":
                        return
                    yield f"data: {json.dumps(event)}\n\n"
                    b_status = event.get("batch", {}).get("status")
                    if b_status in {"completed", "partial", "failed"}:
                        return
                except TimeoutError:
                    yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
        finally:
            with self._lock:
                batch.subscribers.discard(sub_entry)
