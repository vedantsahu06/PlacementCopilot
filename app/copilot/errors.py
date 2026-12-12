"""Copilot runtime errors that the API maps to stable HTTP responses.

The ``code`` strings are part of the public API contract; keep them stable.
"""


class CopilotError(Exception):
    """A copilot-thread failure that the API can translate."""

    status_code = 400
    code = "COPILOT_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class CopilotThreadNotFoundError(CopilotError):
    status_code = 404
    # Unchanged from the retired /api/agent stack so clients keep working.
    code = "AGENT_THREAD_NOT_FOUND"
