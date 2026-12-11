"""Raw async PyMongo repository for generated ATS and match reports."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pymongo import ASCENDING, DESCENDING

from app.db.mongo import get_db
from app.schemas.ats import ATSReport
from app.schemas.match import MatchReport

ATS_COLLECTION = "ats_reports"
MATCH_COLLECTION = "match_reports"


class ReportRepository:
    def __init__(self, ats_reports: Any, match_reports: Any) -> None:
        self.ats_reports = ats_reports
        self.match_reports = match_reports

    @classmethod
    def from_db(cls) -> "ReportRepository":
        database = get_db()
        return cls(database[ATS_COLLECTION], database[MATCH_COLLECTION])

    async def ensure_indexes(self) -> None:
        for collection, prefix in (
            (self.ats_reports, "ix_ats"),
            (self.match_reports, "ix_match"),
        ):
            await collection.create_index(
                [("resume_id", ASCENDING), ("generated_at", DESCENDING)],
                name=f"{prefix}_resume_generated",
            )

    async def save_ats(self, report: ATSReport) -> ATSReport:
        report_id = report.report_id or f"ats_{uuid4().hex}"
        await self.ats_reports.insert_one(_document(report, report_id))
        return report.model_copy(update={"report_id": report_id})

    async def save_match(self, report: MatchReport) -> MatchReport:
        report_id = report.report_id or f"match_{uuid4().hex}"
        await self.match_reports.insert_one(_document(report, report_id))
        return report.model_copy(update={"report_id": report_id})

    async def get_ats(self, report_id: str) -> ATSReport | None:
        document = await self.ats_reports.find_one({"_id": report_id})
        if document is None:
            return None
        return ATSReport.model_validate(_without_internal_fields(document))

    async def get_match(self, report_id: str) -> MatchReport | None:
        document = await self.match_reports.find_one({"_id": report_id})
        if document is None:
            return None
        return MatchReport.model_validate(_without_internal_fields(document))


def _without_internal_fields(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key not in {"_id", "created_at"}}


def _document(report: ATSReport | MatchReport, report_id: str) -> dict[str, Any]:
    document = report.model_dump(mode="json")
    document["_id"] = report_id
    document["report_id"] = report_id
    document["created_at"] = datetime.now(UTC).isoformat()
    return document
