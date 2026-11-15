"""Typed errors shared by source collectors and pipeline orchestration."""


class SourceAccessError(RuntimeError):
    """A source request failed before data could be retrieved."""

    def __init__(self, source_id: str, message: str):
        super().__init__(message)
        self.source_id = source_id
