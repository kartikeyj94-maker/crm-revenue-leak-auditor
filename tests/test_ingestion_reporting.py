"""End-to-end ingestion remediation reporting tests."""

import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import RecordType
from scripts.report_generator import write_reports

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DATE = date(2026, 12, 11)


@pytest.fixture
def malformed_audit(tmp_path):
    config = load_config(ROOT / "config/audit_rules.yaml")
    mapping = load_mapping(ROOT / "config/hubspot_mapping.yaml")

    path = tmp_path / "deals.csv"

    path.write_text(
        "Record ID,Deal Name,Deal Stage,Amount,Currency,"
        "Deal owner,Last Activity Date,Close Date,Next step\n"
        "D001,Alpha,Proposal,INVALID,USD,"
        "Alex,2026-12-10,2027-01-01,Call customer\n"
        "D002,Beta,Proposal,50000,INVALID,"
        "Alex,2026-12-10,2027-01-01,Send proposal\n"
        "D003,Gamma,Proposal,75000,USD,"
        "Alex,INVALID,INVALID,Confirm requirements\n"
        ",Delta,Proposal,90000,USD,"
        "Alex,2026-12-10,2027-01-01,Call customer\n"
        "D004,Malformed\n"
        "D005,Epsilon,Proposal,25000,USD,"
        "Alex,2026-10-01,2027-01-01,\n",
        encoding="utf-8",
    )

    original = path.read_bytes()

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    paths = write_reports(
        run.audit,
        run.exposure,
        tmp_path / "reports",
    )

    return run, paths, path, original


def test_ingestion_remediation_count(malformed_audit):
    run, _, _, _ = malformed_audit

    assert len(run.audit.ingestion_remediations) == 6
    assert run.audit.metrics["total_ingestion_issues"] == 6


def test_skipped_records_not_assessed(malformed_audit):
    run, _, _, _ = malformed_audit

    assert run.audit.metrics["total_input_rows"] == 6
    assert run.audit.metrics["total_skipped_rows"] == 2
    assert run.audit.records_assessed["deal"] == 4


def test_financial_isolation(malformed_audit):
    run, _, _, _ = malformed_audit

    assert run.exposure.flagged_deal_count == 1
    assert run.exposure.quantified_deal_count == 1
    assert run.exposure.quantified_deal_ids == ["D005"]

    assert run.exposure.flagged_value_by_currency == {
        "USD": Decimal(25000),
    }


def test_business_findings_remain_separate(malformed_audit):
    run, _, _, _ = malformed_audit

    assert len(run.audit.findings) == 2
    assert run.audit.metrics["unique_flagged_records"] == 1

    assert {
        finding.record_id
        for finding in run.audit.findings
    } == {"D005"}


def test_missing_id_preserved(malformed_audit):
    run, _, _, _ = malformed_audit

    item = next(
        item
        for item in run.audit.ingestion_remediations
        if item.message == "Missing record ID"
    )

    assert item.record_id is None
    assert item.source_row == 5
    assert item.field_name == "record_id"


def test_json_remediation_reporting(malformed_audit):
    _, paths, _, _ = malformed_audit

    payload = json.loads(
        paths["json"].read_text(encoding="utf-8")
    )

    summary = payload["summary"]

    assert summary["total_findings"] == 2
    assert summary["total_ingestion_remediations"] == 6
    assert summary["total_remediation_actions"] == 8
    assert summary["total_records_assessed"] == 4
    assert len(payload["ingestion_remediations"]) == 6

    assert summary["flagged_value_by_currency"] == {
        "USD": "25000",
    }

    missing = next(
        item
        for item in payload["ingestion_remediations"]
        if item["message"] == "Missing record ID"
    )

    assert missing["record_id"] is None


def test_csv_remediation_reporting(malformed_audit):
    _, paths, _, _ = malformed_audit

    with paths["csv"].open(
        encoding="utf-8", newline=""
    ) as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 8

    corrections = [
        row for row in rows
        if row["action_type"] == "ingestion_remediation"
    ]

    findings = [
        row for row in rows
        if row["action_type"] == "audit_finding"
    ]

    assert len(corrections) == 6
    assert len(findings) == 2

    assert all(
        row["recommendation"] for row in corrections
    )

    missing = next(
        row for row in corrections
        if row["message"] == "Missing record ID"
    )

    assert missing["record_id"] == ""
    assert missing["source_row"] == "5"
    assert missing["field_name"] == "record_id"
    assert missing["rule_id"] == ""


def test_markdown_remediation_reporting(malformed_audit):
    _, paths, _, _ = malformed_audit

    report = paths["markdown"].read_text(encoding="utf-8")

    assert "## Ingestion remediation actions" in report
    assert "| Ingestion corrections | 6 |" in report
    assert "| Total remediation actions | 8 |" in report
    assert "Missing record ID" in report
    assert "Not available" in report
    assert "| USD | 25,000 |" in report


def test_original_source_preserved(malformed_audit):
    _, _, path, original = malformed_audit

    assert path.read_bytes() == original
