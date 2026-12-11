"""Regression tests for indexed ingestion issue lookups."""

from datetime import date
from decimal import Decimal

from scripts.audit_rules import (
    build_issue_index,
    run_audit_rules,
    unavailable_value,
)
from scripts.config_loader import load_config
from scripts.data_mapper import IngestionIssue, IngestionResult
from scripts.models import DealRecord, DealStatus, RecordType


class CountingIssues(list):
    """Count iterations over ingestion issues."""

    def __init__(self, items):
        super().__init__(items)
        self.iterations = 0

    def __iter__(self):
        self.iterations += 1
        return super().__iter__()


def create_ingestion(size):
    records = []
    issues = []

    for i in range(size):
        invalid = i % 2 == 0

        records.append(
            DealRecord(
                record_id=f"D{i}",
                deal_name=f"Deal {i}",
                owner="Test Owner",
                stage="Proposal",
                status=DealStatus.OPEN,
                amount=None if invalid else Decimal(1000),
                currency="USD",
                last_activity_date=date(2026, 12, 11),
                next_step="Follow up",
                source_row=i + 2,
            )
        )

        if invalid:
            issues.append(
                IngestionIssue(
                    source_row=i + 2,
                    record_id=f"D{i}",
                    field_name="amount",
                    message="Invalid amount",
                )
            )

    return IngestionResult(
        record_type=RecordType.DEAL,
        records=records,
        issues=CountingIssues(issues),
        available_fields={
            "record_id",
            "deal_name",
            "owner",
            "stage",
            "amount",
            "currency",
            "last_activity_date",
            "next_step",
        },
        total_rows=size,
    )


def test_issue_index_preserves_matching_attributes():
    ingestion = create_ingestion(10)
    index = build_issue_index(ingestion)

    assert (2, "D0", "amount") in index
    assert (2, "D1", "amount") not in index
    assert (3, "D0", "amount") not in index
    assert (2, "D0", "currency") not in index


def test_invalid_amount_is_unavailable():
    ingestion = create_ingestion(10)
    index = build_issue_index(ingestion)

    assert unavailable_value(
        ingestion,
        ingestion.records[0],
        "amount",
        index,
    )


def test_valid_amount_is_available():
    ingestion = create_ingestion(10)
    index = build_issue_index(ingestion)

    assert not unavailable_value(
        ingestion,
        ingestion.records[1],
        "amount",
        index,
    )


def test_missing_column_remains_unavailable():
    ingestion = create_ingestion(10)
    index = build_issue_index(ingestion)

    assert unavailable_value(
        ingestion,
        ingestion.records[0],
        "close_date",
        index,
    )


def test_issue_collection_scanned_only_once():
    ingestion = create_ingestion(20000)
    config = load_config("config/audit_rules.yaml")

    result = run_audit_rules(
        ingestion,
        config,
        date(2026, 12, 11),
    )

    assert ingestion.issues.iterations == 1
    assert result.records_assessed["deal"] == 20000
    assert result.findings == []
