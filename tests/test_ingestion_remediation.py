"""Tests for actionable CRM ingestion corrections."""

import pytest

from scripts.data_mapper import IngestionIssue, IngestionResult
from scripts.ingestion_remediation import (
    build_ingestion_remediations,
)
from scripts.models import RecordType, Severity


@pytest.mark.parametrize(
    "field_name, message, severity, guidance",
    [
        (
            "amount",
            "Invalid monetary amount",
            Severity.MEDIUM,
            "non-negative decimal",
        ),
        (
            "currency",
            "Invalid currency",
            Severity.MEDIUM,
            "three-letter currency code",
        ),
        (
            "last_activity_date",
            "Invalid date",
            Severity.MEDIUM,
            "YYYY-MM-DD",
        ),
        (
            "close_date",
            "Invalid date",
            Severity.MEDIUM,
            "YYYY-MM-DD",
        ),
        (
            "row",
            "Incorrect number of CSV columns",
            Severity.HIGH,
            "CSV row structure",
        ),
        (
            "record_id",
            "Missing record ID",
            Severity.HIGH,
            "CRM record identifier",
        ),
        (
            "record_id",
            "Duplicate record ID",
            Severity.HIGH,
            "repeated record identifiers",
        ),
        (
            "future_field",
            "Unsupported value",
            Severity.MEDIUM,
            "corrected value",
        ),
    ],
)
def test_actionable_recommendations(
    field_name, message, severity, guidance
):
    ingestion = IngestionResult(
        record_type=RecordType.DEAL,
        issues=[
            IngestionIssue(
                source_row=5,
                record_id="D001",
                field_name=field_name,
                message=message,
            )
        ],
    )

    results = build_ingestion_remediations(ingestion)

    assert len(results) == 1

    item = results[0]

    assert item.record_type == RecordType.DEAL
    assert item.record_id == "D001"
    assert item.source_row == 5
    assert item.field_name == field_name
    assert item.message == message
    assert item.severity == severity
    assert guidance in item.recommendation
    assert item.responsible_function == "Revenue Operations"


def test_missing_identifier_remains_missing():
    ingestion = IngestionResult(
        record_type=RecordType.COMPANY,
        issues=[
            IngestionIssue(
                source_row=7,
                record_id=None,
                field_name="record_id",
                message="Missing record ID",
            )
        ],
    )

    item = build_ingestion_remediations(ingestion)[0]

    assert item.record_id is None
    assert item.source_row == 7
    assert item.record_type == RecordType.COMPANY


def test_clean_ingestion_has_no_remediations():
    ingestion = IngestionResult(
        record_type=RecordType.CONTACT,
    )

    assert build_ingestion_remediations(ingestion) == []


def test_multiple_issues_preserved():
    ingestion = IngestionResult(
        record_type=RecordType.DEAL,
        issues=[
            IngestionIssue(
                source_row=2,
                record_id="D001",
                field_name="amount",
                message="Invalid monetary amount",
            ),
            IngestionIssue(
                source_row=2,
                record_id="D001",
                field_name="currency",
                message="Invalid currency",
            ),
        ],
    )

    original = list(ingestion.issues)

    results = build_ingestion_remediations(ingestion)

    assert len(results) == 2
    assert [item.field_name for item in results] == [
        "amount",
        "currency",
    ]
    assert ingestion.issues == original
