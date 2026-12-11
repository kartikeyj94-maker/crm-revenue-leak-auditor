"""End-to-end tests for explicitly configured currency assumptions."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import ingest_csv, load_mapping
from scripts.models import RecordType
from scripts.report_generator import generate_json, generate_markdown

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DATE = date(2026, 12, 11)


@pytest.fixture
def config():
    return load_config(ROOT / "config/audit_rules.yaml")


@pytest.fixture
def mapping():
    return load_mapping(ROOT / "config/hubspot_mapping.yaml")


def create_export(tmp_path, currency_column=False, currency=""):
    path = tmp_path / "deals.csv"

    header = (
        "Record ID,Deal Name,Deal Stage,Amount,"
        "Deal owner,Last Activity Date,Next step"
    )

    row = (
        "D001,Enterprise,Proposal,90000,"
        "Alex,2026-10-01,"
    )

    if currency_column:
        header += ",Currency"
        row += f",{currency}"

    path.write_text(
        header + "\n" + row + "\n",
        encoding="utf-8",
    )

    return path


@pytest.mark.parametrize("currency", ["USD", "EUR", "INR"])
def test_single_currency_export(
    tmp_path, mapping, config, currency
):
    config = replace(config, default_currency=currency)
    path = create_export(tmp_path)
    original = path.read_bytes()

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert run.exposure.flagged_deal_count == 1
    assert run.exposure.quantified_deal_count == 1
    assert run.exposure.flagged_value_by_currency == {
        currency: Decimal(90000),
    }
    assert run.exposure.default_currency_applied == currency
    assert run.exposure.default_currency_record_count == 1
    assert run.exposure.excluded_deals == {}
    assert path.read_bytes() == original

    report = generate_markdown(run.audit, run.exposure)

    assert f"Currency assumption: {currency}" in report
    assert "was applied to 1 deal records" in report
    assert "mapped currency column was absent" in report

    payload = json.loads(
        generate_json(run.audit, run.exposure)
    )

    assert payload["summary"]["default_currency_applied"] == currency
    assert payload["summary"]["default_currency_record_count"] == 1
    assert payload["financial_exposure"][
        "default_currency_applied"
    ] == currency


def test_no_default_currency_configured(
    tmp_path, mapping, config
):
    path = create_export(tmp_path)

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert run.exposure.flagged_deal_count == 1
    assert run.exposure.quantified_deal_count == 0
    assert run.exposure.flagged_value_by_currency == {}
    assert run.exposure.default_currency_applied is None
    assert run.exposure.excluded_deals["D001"] == (
        "Missing or invalid currency"
    )


@pytest.mark.parametrize("currency", ["", "INVALID"])
def test_default_does_not_repair_currency_cells(
    tmp_path, mapping, config, currency
):
    config = replace(config, default_currency="USD")

    path = create_export(
        tmp_path,
        currency_column=True,
        currency=currency,
    )

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert run.exposure.quantified_deal_count == 0
    assert run.exposure.flagged_value_by_currency == {}
    assert run.exposure.default_currency_applied is None
    assert run.exposure.default_currency_record_count == 0


def test_explicit_currency_takes_precedence(
    tmp_path, mapping, config
):
    config = replace(config, default_currency="USD")

    path = create_export(
        tmp_path,
        currency_column=True,
        currency="EUR",
    )

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert run.exposure.flagged_value_by_currency == {
        "EUR": Decimal(90000),
    }

    assert run.exposure.default_currency_applied is None

    report = generate_markdown(run.audit, run.exposure)

    assert "Currency assumption:" not in report


def test_unmapped_currency_not_assumed(
    tmp_path, mapping, config
):
    config = replace(config, default_currency="USD")

    mapping.mappings["deal"].pop("currency")

    path = create_export(tmp_path)

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert result.records[0].currency is None
    assert result.default_currency_applied is None
    assert result.default_currency_record_count == 0


def test_empty_export_has_no_currency_assumption(
    tmp_path, mapping, config
):
    config = replace(config, default_currency="USD")

    path = tmp_path / "empty.csv"
    path.write_text(
        "Record ID,Amount\n",
        encoding="utf-8",
    )

    result = ingest_csv(
        path, RecordType.DEAL, mapping, config
    )

    assert result.records == []
    assert result.default_currency_applied is None
    assert result.default_currency_record_count == 0


def test_cli_discloses_default_currency(tmp_path, capsys):
    from scripts.cli import main

    path = create_export(tmp_path)

    config_path = tmp_path / "audit_rules.yaml"

    original = (ROOT / "config/audit_rules.yaml").read_text(
        encoding="utf-8"
    )

    config_path.write_text(
        original.replace(
            "default_currency: null",
            "default_currency: USD",
        ),
        encoding="utf-8",
    )

    result = main([
        "--deals", str(path),
        "--mapping", str(ROOT / "config/hubspot_mapping.yaml"),
        "--config", str(config_path),
        "--audit-date", "2026-12-11",
        "--output", str(tmp_path / "reports"),
    ])

    assert result == 0

    output = capsys.readouterr().out

    assert output.count("Currency assumption: USD") == 1
    assert "mapped currency column was absent" in output
    assert "USD: 90,000" in output
    assert "Quantified opportunities: 1" in output
