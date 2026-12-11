"""Verify missing column disclosures and CLI consistency."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_engine import run_full_audit
from scripts.cli import main
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import RecordType
from scripts.report_generator import build_summary

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DATE = date(2026, 12, 11)


@pytest.mark.parametrize(
    "record_type,content,field_name,header",
    [
        (
            RecordType.COMPANY,
            "Record ID,Company name\nC001,Acme\n",
            "owner",
            "Company owner",
        ),
        (
            RecordType.CONTACT,
            "Record ID,First Name\nP001,Alice\n",
            "email",
            "Email",
        ),
        (
            RecordType.DEAL,
            "Record ID,Deal Name\nD001,Enterprise\n",
            "amount",
            "Amount",
        ),
    ],
)
def test_missing_mapped_column_disclosed(
    tmp_path, record_type, content, field_name, header
):
    path = tmp_path / "records.csv"
    path.write_text(content, encoding="utf-8")

    run = run_full_audit(
        {record_type: path},
        load_mapping(ROOT / "config/hubspot_mapping.yaml"),
        load_config(ROOT / "config/audit_rules.yaml"),
        AUDIT_DATE,
    )

    key = f"{record_type.value}.missing_column.{field_name}"

    assert key in run.audit.rules_not_assessed
    assert header in run.audit.rules_not_assessed[key]
    assert run.audit.ingestion_remediations == []


def test_present_but_empty_column_is_not_absent(tmp_path):
    path = tmp_path / "companies.csv"

    path.write_text(
        "Record ID,Company name,Company owner\n"
        "C001,Acme,\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.COMPANY: path},
        load_mapping(ROOT / "config/hubspot_mapping.yaml"),
        load_config(ROOT / "config/audit_rules.yaml"),
        AUDIT_DATE,
    )

    assert (
        "company.missing_column.owner"
        not in run.audit.rules_not_assessed
    )

    assert any(
        item.rule_id == "missing_ownership"
        for item in run.audit.findings
    )


def test_unmapped_field_not_reported_as_missing_column(tmp_path):
    mapping = load_mapping(
        ROOT / "config/hubspot_mapping.yaml"
    )

    del mapping.mappings["company"]["owner"]

    path = tmp_path / "companies.csv"
    path.write_text(
        "Record ID,Company name\nC001,Acme\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.COMPANY: path},
        mapping,
        load_config(ROOT / "config/audit_rules.yaml"),
        AUDIT_DATE,
    )

    assert (
        "company.missing_column.owner"
        not in run.audit.rules_not_assessed
    )


def test_currency_assumption_preserved(tmp_path):
    config = replace(
        load_config(ROOT / "config/audit_rules.yaml"),
        default_currency="USD",
    )

    path = tmp_path / "deals.csv"

    path.write_text(
        "Record ID,Deal Name,Deal Stage,Amount,"
        "Deal owner,Last Activity Date,Next step\n"
        "D001,Enterprise,Proposal,50000,"
        "Alex,2026-10-01,\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.DEAL: path},
        load_mapping(ROOT / "config/hubspot_mapping.yaml"),
        config,
        AUDIT_DATE,
    )

    assert (
        "deal.missing_column.currency"
        in run.audit.rules_not_assessed
    )

    assert run.exposure.default_currency_applied == "USD"

    assert run.exposure.flagged_value_by_currency == {
        "USD": Decimal(50000),
    }


def test_header_only_export_discloses_columns(tmp_path):
    path = tmp_path / "companies.csv"

    path.write_text(
        "Record ID,Company name\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.COMPANY: path},
        load_mapping(ROOT / "config/hubspot_mapping.yaml"),
        load_config(ROOT / "config/audit_rules.yaml"),
        AUDIT_DATE,
    )

    assert run.audit.records_assessed["company"] == 0

    assert (
        "company.missing_column.owner"
        in run.audit.rules_not_assessed
    )

    assert run.audit.ingestion_remediations == []


def test_cli_matches_json_summary(tmp_path, capsys):
    path = tmp_path / "deals.csv"

    path.write_text(
        "Record ID,Deal Name,Deal Stage,Amount,"
        "Currency,Deal owner,Last Activity Date,Next step\n"
        "D001,Enterprise,Proposal,INVALID,"
        "USD,Alex,2026-10-01,\n"
        ",Missing ID,Proposal,10000,"
        "USD,Alex,2026-12-10,Call\n",
        encoding="utf-8",
    )

    output = tmp_path / "reports"

    assert main([
        "--deals", str(path),
        "--mapping",
        str(ROOT / "config/hubspot_mapping.yaml"),
        "--config",
        str(ROOT / "config/audit_rules.yaml"),
        "--audit-date", "2026-12-11",
        "--output", str(output),
    ]) == 0

    terminal = capsys.readouterr().out

    payload = json.loads(
        (output / "audit_results.json").read_text(
            encoding="utf-8"
        )
    )

    summary = payload["summary"]

    labels = {
        "Records assessed": "total_records_assessed",
        "Total findings": "total_findings",
        "Unique flagged records": "unique_flagged_records",
        "Ingestion issues": "total_ingestion_remediations",
        "Total remediation actions": "total_remediation_actions",
        "Skipped input rows": "total_skipped_rows",
        "Assessment limitations": "assessment_limitation_count",
    }

    for label, key in labels.items():
        assert f"{label}: {summary[key]}\n" in terminal

    assert summary["total_ingestion_remediations"] == 2
    assert summary["total_skipped_rows"] == 1

    assert (
        summary["assessment_limitation_count"]
        < summary["rules_not_assessed"]
    )


def test_complete_company_export_has_no_missing_columns():
    run = run_full_audit(
        {
            RecordType.COMPANY:
                ROOT / "examples/hubspot_companies.csv"
        },
        load_mapping(ROOT / "config/hubspot_mapping.yaml"),
        load_config(ROOT / "config/audit_rules.yaml"),
        AUDIT_DATE,
    )

    assert not any(
        ".missing_column." in key
        for key in run.audit.rules_not_assessed
    )

    summary = build_summary(run.audit, run.exposure)
    assert summary["total_records_assessed"] == 10
