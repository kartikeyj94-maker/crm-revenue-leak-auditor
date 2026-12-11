"""Regression tests for configurable CRM audit rules."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_rules import is_missing, run_audit_rules
from scripts.config_loader import load_config
from scripts.data_mapper import (
    IngestionIssue,
    IngestionResult,
    ingest_csv,
    load_mapping,
)
from scripts.models import (
    CompanyRecord,
    ContactRecord,
    DealRecord,
    DealStatus,
    RecordType,
    Severity,
)

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DATE = date(2026, 12, 11)


@pytest.fixture
def config():
    return load_config(ROOT / "config/audit_rules.yaml")


def make_ingestion(record_type, records, fields, issues=None):
    return IngestionResult(
        record_type=record_type,
        records=records,
        available_fields=set(fields),
        issues=issues or [],
        total_rows=len(records),
    )


def make_deal(**overrides):
    values = {
        "record_id": "D001",
        "deal_name": "Enterprise Expansion",
        "owner": "Alex",
        "stage": "Proposal",
        "status": DealStatus.OPEN,
        "amount": Decimal(25000),
        "currency": "USD",
        "last_activity_date": AUDIT_DATE - timedelta(days=10),
        "next_step": "Send proposal",
        "source_row": 2,
    }

    values.update(overrides)

    return DealRecord(**values)


DEAL_FIELDS = {
    "record_id",
    "deal_name",
    "owner",
    "stage",
    "amount",
    "currency",
    "last_activity_date",
    "next_step",
}


def findings_for(result, rule_id):
    return [
        finding
        for finding in result.findings
        if finding.rule_id == rule_id
    ]


def disable_rule(config, rule_id):
    return replace(
        config,
        rules={
            **config.rules,
            rule_id: False,
        },
    )


@pytest.mark.parametrize(
    "value",
    [None, "", "   ", "\t"],
)
def test_missing_values(value):
    assert is_missing(value)


@pytest.mark.parametrize(
    "value",
    [0, Decimal(0), False, "Acme", "0"],
)
def test_present_values(value):
    assert not is_missing(value)


@pytest.mark.parametrize(
    "record_type, record",
    [
        (
            RecordType.COMPANY,
            CompanyRecord(record_id="C001"),
        ),
        (
            RecordType.CONTACT,
            ContactRecord(record_id="CT001"),
        ),
        (
            RecordType.DEAL,
            DealRecord(record_id="D001"),
        ),
    ],
)
def test_missing_ownership(record_type, record, config):
    ingestion = make_ingestion(
        record_type,
        [record],
        {"record_id", "owner"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    findings = findings_for(
        result, "missing_ownership"
    )

    assert len(findings) == 1
    assert findings[0].severity == Severity.HIGH
    assert findings[0].record_id == record.record_id


def test_present_owner(config):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001", owner="Alex")],
        {"record_id", "owner"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "missing_ownership"
    ) == []


def test_missing_owner_column_not_assessed(config):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001")],
        {"record_id"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "missing_ownership"
    ) == []

    assert (
        "company.missing_ownership"
        in result.rules_not_assessed
    )


def test_disabled_ownership_rule(config):
    config = disable_rule(config, "missing_ownership")

    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001")],
        {"record_id", "owner"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "missing_ownership"
    ) == []

    assert len(findings_for(
        result, "missing_required_fields"
    )) == 1


def test_owner_finding_not_duplicated(config):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001")],
        {"record_id", "owner"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert len(result.findings) == 1
    assert result.findings[0].rule_id == "missing_ownership"


def test_missing_company_name(config):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [
            CompanyRecord(
                record_id="C001",
                domain="acme.com",
                owner="Alex",
            )
        ],
        {"record_id", "company_name", "domain", "owner"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert len(result.findings) == 1
    assert "company_name" in result.findings[0].message


def test_required_column_unavailable(config):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001")],
        {"record_id"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert result.findings == []

    assert (
        "company.missing_required_fields.company_name"
        in result.rules_not_assessed
    )


def test_disabled_required_fields_rule(config):
    config = disable_rule(
        config, "missing_required_fields"
    )

    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001")],
        {"record_id", "company_name"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "missing_required_fields"
    ) == []


def test_zero_amount_not_missing(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(amount=Decimal(0))],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert result.findings == []


def test_missing_amount(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(amount=None)],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    findings = findings_for(
        result, "missing_required_fields"
    )

    assert len(findings) == 1
    assert "amount" in findings[0].message


def test_invalid_amount_not_reported_as_missing(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(amount=None)],
        DEAL_FIELDS,
        issues=[
            IngestionIssue(
                source_row=2,
                record_id="D001",
                field_name="amount",
                message="Invalid monetary amount",
            )
        ],
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "missing_required_fields"
    ) == []


@pytest.mark.parametrize(
    "domain",
    ["bad..com", "invalid", "-bad.com"],
)
def test_invalid_company_domains(config, domain):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [
            CompanyRecord(
                record_id="C001",
                company_name="Acme",
                domain=domain,
                owner="Alex",
            )
        ],
        {"record_id", "company_name", "domain", "owner"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert len(findings_for(
        result, "invalid_domains"
    )) == 1


@pytest.mark.parametrize(
    "domain",
    ["acme.com", "www.acme.com", None, ""],
)
def test_valid_or_missing_domains(config, domain):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001", domain=domain)],
        {"record_id", "domain"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "invalid_domains"
    ) == []


def test_disabled_domain_rule(config):
    config = disable_rule(config, "invalid_domains")

    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001", domain="bad..com")],
        {"record_id", "domain"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "invalid_domains"
    ) == []


def test_unavailable_domain_column(config):
    ingestion = make_ingestion(
        RecordType.COMPANY,
        [CompanyRecord(record_id="C001")],
        {"record_id"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert (
        "company.invalid_domains"
        in result.rules_not_assessed
    )


@pytest.mark.parametrize(
    "days, expected",
    [
        (0, 0),
        (10, 0),
        (29, 0),
        (30, 0),
        (31, 1),
        (90, 1),
        (365, 1),
    ],
)
def test_stale_deal_threshold(config, days, expected):
    deal = make_deal(
        last_activity_date=(
            AUDIT_DATE - timedelta(days=days)
        )
    )

    ingestion = make_ingestion(
        RecordType.DEAL,
        [deal],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert len(findings_for(
        result, "stale_deals"
    )) == expected


@pytest.mark.parametrize(
    "status",
    [DealStatus.CLOSED_WON, DealStatus.CLOSED_LOST],
)
def test_closed_deals_excluded(config, status):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [
            make_deal(
                status=status,
                last_activity_date=(
                    AUDIT_DATE - timedelta(days=100)
                ),
                next_step=None,
            )
        ],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []
    assert findings_for(result, "missing_next_steps") == []


def test_unknown_stage_not_assessed(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(status=DealStatus.UNKNOWN)],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert result.findings == []

    assert "deal.stale_deals.2" in result.rules_not_assessed

    assert (
        "deal.missing_next_steps.2"
        in result.rules_not_assessed
    )


def test_future_activity_evidence(config):
    activity_date = AUDIT_DATE + timedelta(days=5)
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(last_activity_date=activity_date)],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []

    assert "deal.stale_deals.2" in result.rules_not_assessed


def test_missing_activity_flagged(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(last_activity_date=None)],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    findings = findings_for(result, "stale_deals")

    assert len(findings) == 1
    assert findings[0].severity == Severity.HIGH
    assert findings[0].record_id == "D001"
    assert findings[0].source_row == 2
    assert findings[0].evidence == "Last activity date is empty"
    assert findings[0].responsible_function == "Sales"
    assert "deal.stale_deals.2" in result.rules_not_assessed


def test_malformed_activity_not_reported_as_empty(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(last_activity_date=None)],
        DEAL_FIELDS,
        issues=[
            IngestionIssue(
                source_row=2,
                record_id="D001",
                field_name="last_activity_date",
                message="Invalid date",
            )
        ],
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []
    assert "deal.stale_deals.2" in result.rules_not_assessed


@pytest.mark.parametrize(
    "status",
    [
        DealStatus.CLOSED_WON,
        DealStatus.CLOSED_LOST,
        DealStatus.UNKNOWN,
    ],
)
def test_missing_activity_non_open_deals(config, status):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [
            make_deal(
                status=status,
                last_activity_date=None,
            )
        ],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []


def test_missing_activity_rule_disabled(config):
    config = disable_rule(config, "stale_deals")

    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(last_activity_date=None)],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []


def test_missing_activity_column_not_flagged(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(last_activity_date=None)],
        DEAL_FIELDS - {"last_activity_date"},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []
    assert "deal.stale_deals" in result.rules_not_assessed


def test_custom_stale_threshold(config):
    config = replace(
        config,
        stale_threshold_days=5,
    )

    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal()],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert len(findings_for(result, "stale_deals")) == 1


def test_disabled_stale_rule(config):
    config = disable_rule(config, "stale_deals")

    ingestion = make_ingestion(
        RecordType.DEAL,
        [
            make_deal(
                last_activity_date=(
                    AUDIT_DATE - timedelta(days=90)
                )
            )
        ],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []


@pytest.mark.parametrize(
    "field",
    ["stage", "last_activity_date"],
)
def test_stale_deal_unavailable_columns(config, field):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal()],
        DEAL_FIELDS - {field},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(result, "stale_deals") == []

    assert "deal.stale_deals" in result.rules_not_assessed


@pytest.mark.parametrize(
    "next_step",
    [None, "", "   "],
)
def test_missing_next_step(config, next_step):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(next_step=next_step)],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    findings = findings_for(
        result, "missing_next_steps"
    )

    assert len(findings) == 1
    assert findings[0].severity == Severity.HIGH
    assert findings[0].responsible_function == "Sales"
    assert findings[0].source_row == 2


def test_disabled_next_step_rule(config):
    config = disable_rule(config, "missing_next_steps")

    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(next_step=None)],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "missing_next_steps"
    ) == []


@pytest.mark.parametrize(
    "field",
    ["stage", "next_step"],
)
def test_next_step_unavailable_columns(config, field):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [make_deal(next_step=None)],
        DEAL_FIELDS - {field},
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert findings_for(
        result, "missing_next_steps"
    ) == []

    assert (
        "deal.missing_next_steps"
        in result.rules_not_assessed
    )


def test_empty_dataset(config):
    ingestion = make_ingestion(
        RecordType.DEAL,
        [],
        DEAL_FIELDS,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert result.records_assessed == {"deal": 0}
    assert result.findings == []


def test_original_records_preserved(config):
    records = [make_deal(next_step=None)]
    original = tuple(records)

    ingestion = make_ingestion(
        RecordType.DEAL,
        records,
        DEAL_FIELDS,
    )

    run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert tuple(records) == original


@pytest.mark.parametrize(
    "record_type, filename, records, findings, not_assessed",
    [
        (
            RecordType.COMPANY,
            "hubspot_companies.csv",
            10,
            4,
            0,
        ),
        (
            RecordType.CONTACT,
            "hubspot_contacts.csv",
            8,
            2,
            0,
        ),
        (
            RecordType.DEAL,
            "hubspot_deals.csv",
            12,
            8,
            4,
        ),
    ],
)
def test_end_to_end_audit(
    config,
    record_type,
    filename,
    records,
    findings,
    not_assessed,
):
    mapping = load_mapping(
        ROOT / "config/hubspot_mapping.yaml"
    )

    ingestion = ingest_csv(
        ROOT / "examples" / filename,
        record_type,
        mapping,
        config,
    )

    result = run_audit_rules(
        ingestion, config, AUDIT_DATE
    )

    assert len(ingestion.records) == records
    assert ingestion.issues == []
    assert len(result.findings) == findings
    assert len(result.rules_not_assessed) == not_assessed