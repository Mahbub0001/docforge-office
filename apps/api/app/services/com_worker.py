from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import TypeVar

T = TypeVar("T")


class COMWorkerPool:
    """Dedicated single-threaded STA executor serializing all Windows MS Office COM calls."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="docforge-com-sta",
        )

    def run_com_task(self, fn: Callable[[], T], timeout_seconds: int = 120) -> T:
        """Execute a COM callable inside an initialized STA apartment with timeout watchdog."""

        def _sta_wrapper() -> T:
            import gc

            import pythoncom

            pythoncom.CoInitialize()
            try:
                return fn()
            finally:
                gc.collect()
                try:
                    pythoncom.PumpWaitingMessages()
                except Exception:
                    pass
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

        future = self._executor.submit(_sta_wrapper)
        try:
            return future.result(timeout=timeout_seconds)
        except FuturesTimeoutError as exc:
            raise TimeoutError(
                f"Microsoft Office COM conversion timed out after {timeout_seconds}s."
            ) from exc

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


_com_pool: COMWorkerPool | None = None


def get_com_worker_pool() -> COMWorkerPool:
    """Return the process-wide single-thread COM STA worker pool."""
    global _com_pool
    if _com_pool is None:
        _com_pool = COMWorkerPool()
    return _com_pool
