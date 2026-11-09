"""Translate domain validation failures into stable HTTP responses."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.intelligence.jd.corpus import CorpusValidationError
from app.intelligence.resume.validation import ResumeValidationError
from app.services.resume_corrections import ResumeCorrectionError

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

    @application.exception_handler(ResumeCorrectionError)
    async def resume_correction_error(_: Request, exc: ResumeCorrectionError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": str(exc), "code": "INVALID_CORRECTION"},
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
