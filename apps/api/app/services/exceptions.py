from __future__ import annotations

from typing import Literal


class NeedsPasswordError(Exception):
    """Raised when an input PDF or OOXML document requires a password or received an invalid one."""

    def __init__(
        self,
        encryption_kind: Literal["pdf", "ooxml"],
        message: str = "Password required to unlock document.",
        file_index: int = 0,
    ) -> None:
        super().__init__(message)
        self.encryption_kind = encryption_kind
        self.message = message
        self.file_index = file_index


class ConversionError(Exception):
    """Raised when conversion fails with a user-actionable diagnostic message."""
