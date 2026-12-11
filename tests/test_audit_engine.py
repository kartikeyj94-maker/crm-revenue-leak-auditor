"""Integration tests for unified CRM audit orchestration."""

from collections import Counter
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import IngestionError, load_mapping
from scripts.models import RecordType

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DATE = date(2026, 12, 11)


@pytest.fixture
def config():
    return load_config(ROOT / "config/audit_rules.yaml")


@pytest.fixture
def mapping():
    return load_mapping(ROOT / "config/hubspot_mapping.yaml")


@pytest.fixture
def datasets():
    return {
        RecordType.COMPANY: ROOT / "examples/hubspot_companies.csv",
        RecordType.CONTACT: ROOT / "examples/hubspot_contacts.csv",
        RecordType.DEAL: ROOT / "examples/hubspot_deals.csv",
    }


def test_full_audit(config, mapping, datasets):
    run = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    assert run.audit.records_assessed == {
        "company": 10,
        "contact": 8,
        "deal": 12,
    }

    assert len(run.audit.findings) == 20
    assert run.audit.metrics["unique_flagged_records"] == 17


def test_all_seven_rules(config, mapping, datasets):
    run = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    counts = Counter(
        finding.rule_id
        for finding in run.audit.findings
    )

    assert counts == {
        "duplicate_companies": 4,
        "duplicate_contacts": 2,
        "missing_ownership": 3,
        "missing_required_fields": 4,
        "invalid_domains": 1,
        "stale_deals": 3,
        "missing_next_steps": 3,
    }


def test_financial_exposure(config, mapping, datasets):
    run = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    assert run.exposure.flagged_value_by_currency == {
        "EUR": Decimal(15000),
        "USD": Decimal(37000),
    }

    assert run.exposure.flagged_deal_count == 5
    assert run.exposure.quantified_deal_count == 4

    assert set(run.exposure.excluded_deals) == {"D011"}

    assert run.audit.flagged_value_by_currency == (
        run.exposure.flagged_value_by_currency
    )


def test_ingestion_metrics(config, mapping, datasets):
    run = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    assert run.audit.metrics["total_input_rows"] == 30
    assert run.audit.metrics["total_ingestion_issues"] == 0
    assert run.audit.metrics["total_skipped_rows"] == 0

    assert len(run.ingestions) == 3


def test_assessment_limitations(config, mapping, datasets):
    run = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    assert len(run.audit.rules_not_assessed) == 4

    assert (
        "deal.stale_deals.8"
        in run.audit.rules_not_assessed
    )


def test_duplicate_evidence_consolidated(
    config, mapping, datasets
):
    run = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    findings = [
        finding
        for finding in run.audit.findings
        if finding.rule_id == "duplicate_companies"
    ]

    assert len(findings) == 4

    assert {
        finding.record_id for finding in findings
    } == {"C001", "C002", "C008", "C009"}

    for finding in findings:
        assert "company_name" in finding.evidence
        assert "domain" in finding.evidence


@pytest.mark.parametrize(
    "record_type, expected_records, expected_findings",
    [
        (RecordType.COMPANY, 10, 8),
        (RecordType.CONTACT, 8, 4),
        (RecordType.DEAL, 12, 8),
    ],
)
def test_single_dataset(
    config,
    mapping,
    datasets,
    record_type,
    expected_records,
    expected_findings,
):
    run = run_full_audit(
        {record_type: datasets[record_type]},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert run.audit.records_assessed == {
        record_type.value: expected_records
    }

    assert len(run.audit.findings) == expected_findings

    for missing_type in RecordType:
        if missing_type != record_type:
            assert (
                f"{missing_type.value}.dataset"
                in run.audit.rules_not_assessed
            )


def test_no_datasets(config, mapping):
    with pytest.raises(
        ValueError,
        match="At least one CRM dataset",
    ):
        run_full_audit(
            {}, mapping, config, AUDIT_DATE
        )


@pytest.mark.parametrize(
    "rule_id, expected_findings",
    [
        ("duplicate_companies", 16),
        ("duplicate_contacts", 18),
        ("stale_deals", 17),
        ("missing_next_steps", 17),
        ("invalid_domains", 19),
    ],
)
def test_disabled_rules(
    config,
    mapping,
    datasets,
    rule_id,
    expected_findings,
):
    config = replace(
        config,
        rules={
            **config.rules,
            rule_id: False,
        },
    )

    run = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    assert len(run.audit.findings) == expected_findings

    assert all(
        finding.rule_id != rule_id
        for finding in run.audit.findings
    )


def test_missing_duplicate_columns(
    config, mapping, tmp_path
):
    path = tmp_path / "companies.csv"

    path.write_text(
        "Record ID\nC001\nC002\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.COMPANY: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert run.audit.findings == []

    assert (
        "company.duplicate_companies.company_name"
        in run.audit.rules_not_assessed
    )

    assert (
        "company.duplicate_companies.domain"
        in run.audit.rules_not_assessed
    )


def test_partial_duplicate_columns(
    config, mapping, tmp_path
):
    path = tmp_path / "companies.csv"

    path.write_text(
        "Record ID,Company name\n"
        "C001,Acme\n"
        "C002,ACME\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.COMPANY: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    duplicates = [
        finding
        for finding in run.audit.findings
        if finding.rule_id == "duplicate_companies"
    ]

    assert len(duplicates) == 2

    assert (
        "company.duplicate_companies.domain"
        in run.audit.rules_not_assessed
    )


def test_missing_contact_email_column(
    config, mapping, tmp_path
):
    path = tmp_path / "contacts.csv"

    path.write_text(
        "Record ID\nCT001\nCT002\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.CONTACT: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert (
        "contact.duplicate_contacts.email"
        in run.audit.rules_not_assessed
    )


def test_ingestion_issues_disclosed(
    config, mapping, tmp_path
):
    path = tmp_path / "companies.csv"

    path.write_text(
        "Record ID,Company name\n"
        "C001,Acme\n"
        ",Missing ID\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.COMPANY: path},
        mapping,
        config,
        AUDIT_DATE,
    )

    assert run.audit.metrics["total_input_rows"] == 2
    assert run.audit.metrics["total_skipped_rows"] == 1
    assert run.audit.metrics["total_ingestion_issues"] == 1

    assert (
        "company.ingestion_issue.1"
        in run.audit.rules_not_assessed
    )


def test_missing_input_file(config, mapping, tmp_path):
    with pytest.raises(IngestionError):
        run_full_audit(
            {
                RecordType.COMPANY:
                tmp_path / "missing.csv"
            },
            mapping,
            config,
            AUDIT_DATE,
        )


def test_source_files_preserved(config, mapping, datasets):
    before = {
        key: path.read_bytes()
        for key, path in datasets.items()
    }

    run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    after = {
        key: path.read_bytes()
        for key, path in datasets.items()
    }

    assert before == after


def test_deterministic_audit(config, mapping, datasets):
    first = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    second = run_full_audit(
        dict(reversed(list(datasets.items()))),
        mapping,
        config,
        AUDIT_DATE,
    )

    assert first.audit == second.audit
    assert first.exposure == second.exposure


def test_independent_audit_runs(config, mapping, datasets):
    first = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    first.audit.findings.clear()

    second = run_full_audit(
        datasets, mapping, config, AUDIT_DATE
    )

    assert len(second.audit.findings) == 20
