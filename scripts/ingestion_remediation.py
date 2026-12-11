"""Convert CRM ingestion issues into actionable corrections."""

from scripts.data_mapper import IngestionResult
from scripts.models import IngestionRemediation, Severity

FIELD_RECOMMENDATIONS = {
    "amount": (
        "Verify the source amount and export a non-negative "
        "decimal without currency symbols or separators."
    ),
    "currency": (
        "Verify the source currency and provide its "
        "three-letter currency code."
    ),
    "last_activity_date": (
        "Verify the activity date and export it "
        "in YYYY-MM-DD format or as a supported ISO timestamp."
    ),
    "close_date": (
        "Verify the close date and export it "
        "in YYYY-MM-DD format or as a supported ISO timestamp."
    ),
    "row": (
        "Correct the CSV row structure or export "
        "the affected record again."
    ),
    "record_id": (
        "Verify the CRM record identifier and "
        "export the affected record again."
    ),
}


def build_ingestion_remediations(
    ingestion: IngestionResult,
) -> list[IngestionRemediation]:
    """Preserve ingestion evidence with corrective guidance."""

    remediations = []

    for issue in ingestion.issues:
        recommendation = FIELD_RECOMMENDATIONS.get(
            issue.field_name,
            "Review the source field and export a corrected value.",
        )

        severity = Severity.MEDIUM

        if issue.field_name in {"row", "record_id"}:
            severity = Severity.HIGH

        if issue.message == "Duplicate record ID":
            recommendation = (
                "Investigate repeated record identifiers "
                "and export an unambiguous record set. "
                "Do not merge records without verification."
            )

        remediations.append(
            IngestionRemediation(
                record_type=ingestion.record_type,
                record_id=issue.record_id,
                source_row=issue.source_row,
                field_name=issue.field_name,
                message=issue.message,
                recommendation=recommendation,
                severity=severity,
            )
        )

    return remediations
