"""Translate domain validation failures into stable HTTP responses."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.copilot.errors import CopilotError
from app.intelligence.jd.corpus import CorpusValidationError
from app.intelligence.jd.upload import JDUploadError
from app.intelligence.resume.validation import ResumeValidationError
from app.observability import request_id_var
from app.services.resume_corrections import ResumeCorrectionError
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)


def register_error_handlers(application: FastAPI) -> None:
    @application.exception_handler(ResumeValidationError)
    async def resume_validation_error(
        _: Request,
        exc: ResumeValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": exc.message, "code": exc.code.value},
        )

    @application.exception_handler(JDUploadError)
    async def jd_upload_error(_: Request, exc: JDUploadError) -> JSONResponse:
        status = 413 if exc.code == "FILE_TOO_LARGE" else 422
        return JSONResponse(status_code=status, content={"detail": exc.message, "code": exc.code})

    @application.exception_handler(ResumeCorrectionError)
    async def resume_correction_error(_: Request, exc: ResumeCorrectionError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": str(exc), "code": "INVALID_CORRECTION"},
        )

    @application.exception_handler(WorkspaceError)
    async def workspace_error(request: Request, exc: WorkspaceError) -> JSONResponse:
        headers: dict[str, str] = {}
        retry_after = getattr(exc, "retry_after", None)
        if retry_after is not None:
            headers["Retry-After"] = str(int(retry_after))
        if exc.status_code == 401:
            headers["WWW-Authenticate"] = "Bearer"
            logger.info("auth.denied path=%s code=%s", request.url.path, exc.code)
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
            headers=headers,
        )

    @application.exception_handler(CopilotError)
    async def copilot_error(_: Request, exc: CopilotError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
        )

    @application.exception_handler(CorpusValidationError)
    async def corpus_validation_error(_: Request, exc: CorpusValidationError) -> JSONResponse:
        logger.exception("Job corpus validation failed", exc_info=exc)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "The job corpus is unavailable or invalid.",
                "code": "CORPUS_UNAVAILABLE",
            },
        )

    @application.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        # Full trace goes to the server log only; the client gets an ID to report.
        request_id = getattr(request.state, "request_id", None) or request_id_var.get()
        logger.exception(
            "Unhandled error on %s %s request_id=%s",
            request.method,
            request.url.path,
            request_id,
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Something went wrong on our side. Please try again.",
                "code": "INTERNAL_ERROR",
                "request_id": request_id,
            },
        )
