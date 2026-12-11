"""Verify bounded executive reporting and complete exports."""

import csv
import json
import re
from datetime import date
from decimal import Decimal

import pytest

from scripts.models import (
    AuditFinding,
    AuditResult,
    IngestionRemediation,
    RecordType,
    Severity,
)
from scripts.report_generator import (
    build_summary,
    generate_csv,
    generate_json,
    generate_markdown,
)
from scripts.revenue_risk import ExposureResult


def make_audit(count):
    return AuditResult(
        audit_date=date(2026, 12, 11),
        findings=[
            AuditFinding(
                rule_id="stale_deals",
                record_type=RecordType.DEAL,
                record_id=f"D{i:04}",
                severity=Severity.HIGH,
                message="Review opportunity",
                recommendation="Contact customer",
            )
            for i in range(count)
        ],
        ingestion_remediations=[
            IngestionRemediation(
                record_type=RecordType.DEAL,
                record_id=f"I{i:04}",
                source_row=i + 2,
                field_name="amount",
                message="Invalid amount",
                recommendation="Verify amount",
            )
            for i in range(count)
        ],
        rules_not_assessed={
            **{
                f"deal.stale_deals.{i:04}": "Unknown activity"
                for i in range(count)
            },
            **{
                f"deal.ingestion_issue.{i + 1}": "Invalid amount"
                for i in range(count)
            },
        },
        metrics={"total_skipped_rows": 3},
    )


def make_exposure(count):
    return ExposureResult(
        flagged_value_by_currency={
            "USD": Decimal("250000.25"),
        },
        excluded_deals={
            f"E{i:04}": "Missing monetary amount"
            for i in range(count)
        },
        flagged_deal_count=count + 1,
        quantified_deal_count=1,
    )


def test_separate_summary_counts():
    audit = make_audit(100)
    summary = build_summary(audit, make_exposure(100))

    assert summary["total_findings"] == 100
    assert summary["total_ingestion_remediations"] == 100
    assert summary["total_remediation_actions"] == 200
    assert summary["rules_not_assessed"] == 200
    assert summary["assessment_limitation_count"] == 100
    assert summary["total_skipped_rows"] == 3


@pytest.mark.parametrize("count", [0, 25, 26, 50, 51, 100])
def test_markdown_display_boundaries(count):
    report = generate_markdown(
        make_audit(count),
        make_exposure(count),
    )

    assert report.count("| High | deal: D") == min(count, 50)
    assert report.count("| Medium | deal | I") == min(count, 50)
    assert report.count("| deal.stale") == min(count, 25)
    exclusion_rows = re.findall(
        r"^\| E[0-9]{4} \|",
        report,
        flags=re.MULTILINE,
    )

    assert len(exclusion_rows) == min(count, 25)

    if count > 50:
        assert report.count(
            f"Showing 50 of {count} entries."
        ) == 2

    if count > 25:
        assert report.count(
            f"Showing 25 of {count} entries."
        ) == 2


def test_full_json_detail_preserved():
    audit = make_audit(100)

    payload = json.loads(
        generate_json(audit, make_exposure(100))
    )

    assert len(payload["findings"]) == 100
    assert len(payload["ingestion_remediations"]) == 100
    assert len(payload["rules_not_assessed"]) == 200

    assert len(
        payload["financial_exposure"]["excluded_deals"]
    ) == 100


def test_full_csv_detail_preserved(tmp_path):
    path = tmp_path / "remediation.csv"

    generate_csv(make_audit(100), path)

    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 200


def test_financial_totals_not_truncated():
    report = generate_markdown(
        make_audit(100),
        make_exposure(100),
    )

    assert "| USD | 250,000.25 |" in report
    assert "Pipeline-risk candidates: 101" in report
    assert "Quantified opportunities: 1" in report


def test_ingestion_not_repeated_in_markdown_limitations():
    report = generate_markdown(
        make_audit(100),
        make_exposure(100),
    )

    assert "ingestion_issue" not in report
    assert "| Assessment limitations | 100 |" in report
    assert "| Ingestion corrections | 100 |" in report


def test_critical_findings_displayed_first():
    audit = make_audit(100)

    audit.findings.append(
        AuditFinding(
            rule_id="stale_deals",
            record_type=RecordType.DEAL,
            record_id="ZZZZ",
            severity=Severity.CRITICAL,
            message="Critical issue",
            recommendation="Investigate immediately",
        )
    )

    report = generate_markdown(audit, make_exposure(100))

    assert "| Critical | deal: ZZZZ" in report
    assert "| High | deal: D0099 |" not in report
    assert "Showing 50 of 101 entries." in report
