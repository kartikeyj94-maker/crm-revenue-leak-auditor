"""Verify ingestion remediation safety and duplicate handling."""

import csv
import json
from datetime import date
from pathlib import Path

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import RecordType
from scripts.report_generator import write_reports

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DATE = date(2026, 12, 11)


def audit_csv(tmp_path, content):
    config = load_config(ROOT / "config/audit_rules.yaml")
    mapping = load_mapping(ROOT / "config/hubspot_mapping.yaml")

    path = tmp_path / "deals.csv"
    path.write_text(content, encoding="utf-8")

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

    return run, paths


def test_duplicate_id_remediation_and_financial_exclusion(tmp_path):
    run, paths = audit_csv(
        tmp_path,
        "Record ID,Deal Name,Deal Stage,Amount,Currency,"
        "Deal owner,Last Activity Date,Next step\n"
        "D001,Alpha,Proposal,50000,USD,Alex,2026-10-01,\n"
        "D001,Beta,Proposal,75000,USD,Alex,2026-10-01,\n",
    )

    items = run.audit.ingestion_remediations

    assert len(items) == 1
    assert items[0].message == "Duplicate record ID"
    assert items[0].source_row == 3
    assert items[0].record_id == "D001"

    assert run.exposure.flagged_deal_count == 1
    assert run.exposure.quantified_deal_count == 0
    assert run.exposure.flagged_value_by_currency == {}

    assert "Duplicate deal ID" in (
        run.exposure.excluded_deals["D001"]
    )

    with paths["csv"].open(
        encoding="utf-8", newline=""
    ) as file:
        rows = list(csv.DictReader(file))

    corrections = [
        row for row in rows
        if row["action_type"] == "ingestion_remediation"
    ]

    assert len(corrections) == 1
    assert corrections[0]["record_id"] == "D001"
    assert corrections[0]["source_row"] == "3"


def test_ingestion_csv_formula_protection(tmp_path):
    _, paths = audit_csv(
        tmp_path,
        "Record ID,Amount\n"
        "=1+1,INVALID\n",
    )

    with paths["csv"].open(
        encoding="utf-8", newline=""
    ) as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 1
    assert rows[0]["action_type"] == "ingestion_remediation"
    assert rows[0]["record_id"] == "'=1+1"


def test_ingestion_markdown_html_protection(tmp_path):
    _, paths = audit_csv(
        tmp_path,
        "Record ID,Amount\n"
        "D001|<script>,INVALID\n",
    )

    report = paths["markdown"].read_text(encoding="utf-8")

    assert "<script>" not in report
    assert "D001&#124;&lt;script&gt;" in report


def test_json_preserves_original_identifier(tmp_path):
    _, paths = audit_csv(
        tmp_path,
        "Record ID,Amount\n"
        "=1+1,INVALID\n",
    )

    payload = json.loads(
        paths["json"].read_text(encoding="utf-8")
    )

    assert payload["ingestion_remediations"][0][
        "record_id"
    ] == "=1+1"
