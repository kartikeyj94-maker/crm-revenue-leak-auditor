"""Tests for currency-aware opportunity exposure calculations."""

from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from scripts.audit_rules import run_audit_rules
from scripts.config_loader import load_config
from scripts.data_mapper import ingest_csv, load_mapping
from scripts.models import (
    AuditFinding,
    DealRecord,
    DealStatus,
    RecordType,
    Severity,
)
from scripts.revenue_risk import (
    ExposureResult,
    calculate_revenue_exposure,
    sum_amounts,
    valid_amount,
    valid_currency,
)

ROOT = Path(__file__).resolve().parents[1]


def make_deal(
    record_id="D001",
    amount=Decimal(25000),
    currency="USD",
    status=DealStatus.OPEN,
):
    return DealRecord(
        record_id=record_id,
        amount=amount,
        currency=currency,
        status=status,
    )


def make_finding(
    record_id="D001",
    rule_id="stale_deals",
    record_type=RecordType.DEAL,
):
    return AuditFinding(
        rule_id=rule_id,
        record_type=record_type,
        record_id=record_id,
        severity=Severity.HIGH,
        message="Test finding",
        recommendation="Review record",
    )


@pytest.mark.parametrize(
    "amount",
    [
        Decimal(0),
        Decimal("0.01"),
        Decimal(25000),
        Decimal("999999999999999999999999.99"),
    ],
)
def test_valid_amounts(amount):
    assert valid_amount(amount)


@pytest.mark.parametrize(
    "amount",
    [
        None,
        -1,
        100,
        100.50,
        "100",
        True,
        Decimal(-1),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_invalid_amounts(amount):
    assert not valid_amount(amount)


@pytest.mark.parametrize(
    "currency",
    ["USD", "EUR", "INR", "GBP", "JPY"],
)
def test_valid_currencies(currency):
    assert valid_currency(currency)


@pytest.mark.parametrize(
    "currency",
    [None, "", "usd", "US", "USDD", "$", 123, " USD "],
)
def test_invalid_currencies(currency):
    assert not valid_currency(currency)


def test_empty_amount_sum():
    assert sum_amounts([]) == Decimal(0)


def test_decimal_precision():
    amounts = [
        Decimal("0.10"),
        Decimal("0.20"),
    ]

    assert sum_amounts(amounts) == Decimal("0.30")


def test_large_decimal_values():
    amounts = [
        Decimal("999999999999999999999999999999.99"),
        Decimal("0.01"),
    ]

    assert sum_amounts(amounts) == Decimal(
        "1000000000000000000000000000000.00"
    )


def test_low_precision_context():
    with localcontext() as context:
        context.prec = 4

        result = sum_amounts([
            Decimal("123456.78"),
            Decimal("0.01"),
        ])

    assert result == Decimal("123456.79")


def test_many_amounts():
    amounts = [Decimal("999.99")] * 1000

    assert sum_amounts(amounts) == Decimal(999990)


def test_empty_exposure():
    result = calculate_revenue_exposure([], [])

    assert result.flagged_deal_count == 0
    assert result.quantified_deal_count == 0
    assert result.flagged_value_by_currency == {}
    assert result.excluded_deals == {}
    assert result.quantified_deal_ids == []


def test_open_deal_exposure():
    result = calculate_revenue_exposure(
        [make_deal()],
        [make_finding()],
    )

    assert result.flagged_deal_count == 1
    assert result.quantified_deal_count == 1
    assert result.flagged_value_by_currency == {
        "USD": Decimal(25000),
    }


def test_multiple_findings_do_not_double_count():
    findings = [
        make_finding(rule_id="stale_deals"),
        make_finding(rule_id="missing_next_steps"),
        make_finding(rule_id="missing_ownership"),
    ]

    result = calculate_revenue_exposure(
        [make_deal()],
        findings,
    )

    assert result.flagged_deal_count == 1
    assert result.quantified_deal_count == 1
    assert result.flagged_value_by_currency["USD"] == (
        Decimal(25000)
    )


def test_duplicate_identical_findings():
    finding = make_finding()

    result = calculate_revenue_exposure(
        [make_deal()],
        [finding, finding, finding],
    )

    assert result.quantified_deal_count == 1


def test_unflagged_deal_excluded():
    result = calculate_revenue_exposure(
        [make_deal()],
        [],
    )

    assert result.flagged_value_by_currency == {}


def test_multiple_deals_same_currency():
    deals = [
        make_deal("D001", Decimal(25000)),
        make_deal("D002", Decimal(15000)),
    ]

    findings = [
        make_finding("D001"),
        make_finding("D002"),
    ]

    result = calculate_revenue_exposure(deals, findings)

    assert result.flagged_value_by_currency == {
        "USD": Decimal(40000),
    }

    assert result.quantified_deal_count == 2


def test_currencies_remain_separate():
    deals = [
        make_deal("D001", Decimal(25000), "USD"),
        make_deal("D002", Decimal(10000), "EUR"),
        make_deal("D003", Decimal(5000), "EUR"),
    ]

    findings = [
        make_finding("D001"),
        make_finding("D002"),
        make_finding("D003"),
    ]

    result = calculate_revenue_exposure(deals, findings)

    assert result.flagged_value_by_currency == {
        "USD": Decimal(25000),
        "EUR": Decimal(15000),
    }


@pytest.mark.parametrize(
    "status",
    [
        DealStatus.CLOSED_WON,
        DealStatus.CLOSED_LOST,
        DealStatus.UNKNOWN,
    ],
)
def test_non_open_deals_excluded(status):
    result = calculate_revenue_exposure(
        [make_deal(status=status)],
        [make_finding()],
    )

    assert result.quantified_deal_count == 0
    assert "D001" in result.excluded_deals
    assert result.flagged_value_by_currency == {}


@pytest.mark.parametrize(
    "amount",
    [
        None,
        Decimal(-1),
        Decimal("NaN"),
        Decimal("Infinity"),
    ],
)
def test_invalid_deal_amount_excluded(amount):
    result = calculate_revenue_exposure(
        [make_deal(amount=amount)],
        [make_finding()],
    )

    assert result.quantified_deal_count == 0

    assert result.excluded_deals["D001"] == (
        "Missing or invalid monetary amount"
    )


@pytest.mark.parametrize("currency", [None, "", "INVALID"])
def test_invalid_deal_currency_excluded(currency):
    result = calculate_revenue_exposure(
        [make_deal(currency=currency)],
        [make_finding()],
    )

    assert result.quantified_deal_count == 0

    assert result.excluded_deals["D001"] == (
        "Missing or invalid currency"
    )


def test_zero_value_deal_counted():
    result = calculate_revenue_exposure(
        [make_deal(amount=Decimal(0))],
        [make_finding()],
    )

    assert result.quantified_deal_count == 1
    assert result.flagged_value_by_currency["USD"] == Decimal(0)


def test_conflicting_duplicate_ids_excluded():
    deals = [
        make_deal("D001", Decimal(25000)),
        make_deal("D001", Decimal(30000)),
    ]

    result = calculate_revenue_exposure(
        deals,
        [make_finding()],
    )

    assert result.quantified_deal_count == 0
    assert result.flagged_value_by_currency == {}
    assert "Duplicate deal ID" in result.excluded_deals["D001"]


def test_identical_duplicate_ids_excluded():
    deal = make_deal()

    result = calculate_revenue_exposure(
        [deal, deal],
        [make_finding()],
    )

    assert result.quantified_deal_count == 0
    assert "D001" in result.excluded_deals


def test_missing_deal_record():
    result = calculate_revenue_exposure(
        [],
        [make_finding()],
    )

    assert result.flagged_deal_count == 1

    assert result.excluded_deals["D001"] == (
        "Deal record not available"
    )


@pytest.mark.parametrize(
    "record_type",
    [RecordType.COMPANY, RecordType.CONTACT],
)
def test_non_deal_findings_ignored(record_type):
    result = calculate_revenue_exposure(
        [make_deal()],
        [make_finding(record_type=record_type)],
    )

    assert result.flagged_deal_count == 0
    assert result.flagged_value_by_currency == {}


def test_deterministic_output():
    deals = [
        make_deal("D002", Decimal(5000), "USD"),
        make_deal("D001", Decimal(10000), "EUR"),
    ]

    findings = [
        make_finding("D002"),
        make_finding("D001"),
    ]

    forward = calculate_revenue_exposure(deals, findings)

    backward = calculate_revenue_exposure(
        list(reversed(deals)),
        list(reversed(findings)),
    )

    assert forward == backward
    assert forward.quantified_deal_ids == ["D001", "D002"]


def test_original_inputs_preserved():
    deals = [make_deal()]
    findings = [make_finding()]

    original_deals = tuple(deals)
    original_findings = tuple(findings)

    calculate_revenue_exposure(deals, findings)

    assert tuple(deals) == original_deals
    assert tuple(findings) == original_findings


def test_independent_exposure_results():
    first = ExposureResult()
    second = ExposureResult()

    first.flagged_value_by_currency["USD"] = Decimal(100)
    first.quantified_deal_ids.append("D001")
    first.excluded_deals["D002"] = "Missing amount"

    assert second.flagged_value_by_currency == {}
    assert second.quantified_deal_ids == []
    assert second.excluded_deals == {}


def test_end_to_end_revenue_exposure():
    config = load_config(
        ROOT / "config/audit_rules.yaml"
    )

    mapping = load_mapping(
        ROOT / "config/hubspot_mapping.yaml"
    )

    ingestion = ingest_csv(
        ROOT / "examples/hubspot_deals.csv",
        RecordType.DEAL,
        mapping,
        config,
    )

    audit = run_audit_rules(
        ingestion,
        config,
        date(2026, 12, 11),
    )

    exposure = calculate_revenue_exposure(
        ingestion.records,
        audit.findings,
    )

    assert len(ingestion.records) == 12
    assert len(audit.findings) == 8

    assert exposure.flagged_deal_count == 4
    assert exposure.quantified_deal_count == 4

    assert exposure.flagged_value_by_currency == {
        "EUR": Decimal(15000),
        "USD": Decimal(37000),
    }

    assert exposure.quantified_deal_ids == [
        "D001",
        "D003",
        "D006",
        "D009",
    ]

    assert exposure.excluded_deals == {}


@pytest.mark.parametrize(
    "rule_id",
    [
        "missing_required_fields",
        "invalid_domains",
        "duplicate_companies",
        "duplicate_contacts",
        "unknown_rule",
    ],
)
def test_hygiene_only_findings_not_valued(rule_id):
    result = calculate_revenue_exposure(
        [make_deal(amount=Decimal(1000000))],
        [make_finding(rule_id=rule_id)],
    )

    assert result.flagged_deal_count == 0
    assert result.quantified_deal_count == 0
    assert result.flagged_value_by_currency == {}
    assert result.excluded_deals == {}


@pytest.mark.parametrize(
    "rule_id",
    [
        "missing_ownership",
        "stale_deals",
        "missing_next_steps",
    ],
)
def test_pipeline_risk_findings_are_valued(rule_id):
    result = calculate_revenue_exposure(
        [make_deal(amount=Decimal(1000000))],
        [make_finding(rule_id=rule_id)],
    )

    assert result.flagged_deal_count == 1
    assert result.quantified_deal_count == 1
    assert result.flagged_value_by_currency == {
        "USD": Decimal(1000000),
    }


def test_mixed_hygiene_and_risk_findings():
    result = calculate_revenue_exposure(
        [make_deal(amount=Decimal(1000000))],
        [
            make_finding(rule_id="missing_required_fields"),
            make_finding(rule_id="stale_deals"),
            make_finding(rule_id="missing_next_steps"),
        ],
    )

    assert result.flagged_deal_count == 1
    assert result.quantified_deal_count == 1
    assert result.flagged_value_by_currency == {
        "USD": Decimal(1000000),
    }


def test_pipeline_risk_with_missing_amount():
    result = calculate_revenue_exposure(
        [make_deal(amount=None)],
        [make_finding(rule_id="missing_next_steps")],
    )

    assert result.flagged_deal_count == 1
    assert result.quantified_deal_count == 0
    assert result.flagged_value_by_currency == {}
    assert result.excluded_deals == {
        "D001": "Missing or invalid monetary amount",
    }
