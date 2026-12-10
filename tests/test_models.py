"""Regression tests for canonical CRM data models."""

from dataclasses import FrozenInstanceError
from datetime import date
from decimal import Decimal

import pytest

from scripts.models import (
    AuditFinding,
    AuditResult,
    CompanyRecord,
    ContactRecord,
    DealRecord,
    DealStatus,
    RecordType,
    Severity,
)


def test_company_record_creation():
    company = CompanyRecord(
        record_id="C001",
        company_name="Acme Technologies",
        domain="acme.com",
        owner="Alex",
        source_row=2,
    )

    assert company.record_id == "C001"
    assert company.company_name == "Acme Technologies"
    assert company.domain == "acme.com"
    assert company.owner == "Alex"
    assert company.source_row == 2


def test_company_missing_fields():
    company = CompanyRecord(record_id="C001")

    assert company.company_name is None
    assert company.domain is None
    assert company.owner is None


def test_company_record_is_immutable():
    company = CompanyRecord(record_id="C001")

    with pytest.raises(FrozenInstanceError):
        company.owner = "New Owner"


def test_contact_record_creation():
    contact = ContactRecord(
        record_id="CT001",
        first_name="Alex",
        last_name="Smith",
        email="alex@example.com",
        company_id="C001",
    )

    assert contact.record_id == "CT001"
    assert contact.company_id == "C001"
    assert contact.email == "alex@example.com"


def test_contact_missing_fields():
    contact = ContactRecord(record_id="CT001")

    assert contact.email is None
    assert contact.owner is None
    assert contact.company_id is None


def test_contact_record_is_immutable():
    contact = ContactRecord(record_id="CT001")

    with pytest.raises(FrozenInstanceError):
        contact.email = "new@example.com"


def test_deal_record_creation():
    deal = DealRecord(
        record_id="D001",
        deal_name="Enterprise Partnership",
        company_id="C001",
        amount=Decimal("25000.00"),
        currency="USD",
        status=DealStatus.OPEN,
        last_activity_date=date(2026, 11, 1),
    )

    assert deal.amount == Decimal("25000.00")
    assert deal.currency == "USD"
    assert deal.status == DealStatus.OPEN
    assert deal.last_activity_date == date(2026, 11, 1)


def test_deal_defaults_to_unknown_status():
    deal = DealRecord(record_id="D001")

    assert deal.status == DealStatus.UNKNOWN
    assert deal.amount is None
    assert deal.currency is None
    assert deal.last_activity_date is None


def test_deal_record_is_immutable():
    deal = DealRecord(record_id="D001")

    with pytest.raises(FrozenInstanceError):
        deal.amount = Decimal("10000.00")


def test_decimal_precision():
    first = DealRecord(
        record_id="D001",
        amount=Decimal("0.10"),
    )

    second = DealRecord(
        record_id="D002",
        amount=Decimal("0.20"),
    )

    assert first.amount + second.amount == Decimal("0.30")


@pytest.mark.parametrize(
    "status, expected",
    [
        (DealStatus.OPEN, "open"),
        (DealStatus.CLOSED_WON, "closed_won"),
        (DealStatus.CLOSED_LOST, "closed_lost"),
        (DealStatus.UNKNOWN, "unknown"),
    ],
)
def test_deal_status_values(status, expected):
    assert status.value == expected


def test_audit_finding_creation():
    finding = AuditFinding(
        rule_id="missing_owner",
        record_type=RecordType.DEAL,
        record_id="D001",
        severity=Severity.HIGH,
        message="Deal owner is missing",
        recommendation="Assign a sales owner",
        source_row=4,
    )

    assert finding.rule_id == "missing_owner"
    assert finding.severity == Severity.HIGH
    assert finding.responsible_function == "Revenue Operations"
    assert finding.source_row == 4


def test_audit_finding_is_immutable():
    finding = AuditFinding(
        rule_id="missing_owner",
        record_type=RecordType.DEAL,
        record_id="D001",
        severity=Severity.HIGH,
        message="Missing owner",
        recommendation="Assign owner",
    )

    with pytest.raises(FrozenInstanceError):
        finding.severity = Severity.LOW


def test_empty_audit_result():
    result = AuditResult(
        audit_date=date(2026, 12, 11)
    )

    assert result.findings == []
    assert result.records_assessed == {}
    assert result.rules_not_assessed == {}
    assert result.metrics == {}
    assert result.flagged_value_by_currency == {}


def test_audit_results_have_independent_defaults():
    first = AuditResult(
        audit_date=date(2026, 12, 11)
    )

    second = AuditResult(
        audit_date=date(2026, 12, 11)
    )

    first.records_assessed["company"] = 10
    first.metrics["ownership_coverage"] = 80.0
    first.flagged_value_by_currency["USD"] = Decimal(5000)
    first.rules_not_assessed["stale_deals"] = "Missing activity date"

    first.findings.append(
        AuditFinding(
            rule_id="missing_owner",
            record_type=RecordType.DEAL,
            record_id="D001",
            severity=Severity.HIGH,
            message="Missing owner",
            recommendation="Assign owner",
        )
    )

    assert second.findings == []
    assert second.records_assessed == {}
    assert second.rules_not_assessed == {}
    assert second.metrics == {}
    assert second.flagged_value_by_currency == {}


def test_multiple_currency_values_remain_separate():
    result = AuditResult(
        audit_date=date(2026, 12, 11)
    )

    result.flagged_value_by_currency["USD"] = Decimal(25000)
    result.flagged_value_by_currency["EUR"] = Decimal(15000)

    assert len(result.flagged_value_by_currency) == 2
    assert result.flagged_value_by_currency["USD"] == Decimal(25000)
    assert result.flagged_value_by_currency["EUR"] == Decimal(15000)