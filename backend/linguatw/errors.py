"""Structured application errors with safe, user-facing messages."""

from __future__ import annotations


class AppError(Exception):
    """An error that maps to a documented JSON error response.

    Messages must never include raw audio, transcripts, file paths, or
    credentials; they are shown directly in the UI.
    """

    def __init__(self, code: str, message: str, status_code: int = 500, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retryable = retryable


def error_body(code: str, message: str, *, retryable: bool = False) -> dict[str, object]:
    return {"error": {"code": code, "message": message, "retryable": retryable}}
