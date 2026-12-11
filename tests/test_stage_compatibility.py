"""Verify CRM stage classification and financial eligibility."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import DealStatus, RecordType

ROOT = Path(__file__).resolve().parents[1]

STAGES = [
    ("Appointment Scheduled", DealStatus.OPEN),
    ("appointmentscheduled", DealStatus.OPEN),
    ("Qualified to Buy", DealStatus.OPEN),
    ("qualifiedtobuy", DealStatus.OPEN),
    ("Presentation Scheduled", DealStatus.OPEN),
    ("presentationscheduled", DealStatus.OPEN),
    ("Decision Maker Bought-In", DealStatus.OPEN),
    ("decisionmakerboughtin", DealStatus.OPEN),
    ("Contract Sent", DealStatus.OPEN),
    ("contractsent", DealStatus.OPEN),
    ("Closed Won", DealStatus.CLOSED_WON),
    ("closedwon", DealStatus.CLOSED_WON),
    ("Closed Lost", DealStatus.CLOSED_LOST),
    ("closedlost", DealStatus.CLOSED_LOST),
    ("  CONTRACTSENT  ", DealStatus.OPEN),
    ("Unmapped Custom Stage", DealStatus.UNKNOWN),
    ("123456789", DealStatus.UNKNOWN),
]


@pytest.mark.parametrize("stage, expected", STAGES)
def test_hubspot_stage_financial_eligibility(
    tmp_path, stage, expected
):
    config = load_config(ROOT / "config/audit_rules.yaml")
    mapping = load_mapping(ROOT / "config/hubspot_mapping.yaml")

    path = tmp_path / "deals.csv"

    path.write_text(
        "Record ID,Deal Name,Deal Stage,Amount,Currency,"
        "Deal owner,Last Activity Date,Next step\n"
        f"D001,Enterprise,{stage},50000,USD,"
        "Alex,2026-10-01,\n",
        encoding="utf-8",
    )

    original = path.read_bytes()

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        date(2026, 12, 11),
    )

    deal = run.ingestions[RecordType.DEAL].records[0]

    assert deal.status == expected

    if expected == DealStatus.OPEN:
        assert run.exposure.flagged_deal_count == 1
        assert run.exposure.quantified_deal_count == 1
        assert run.exposure.flagged_value_by_currency == {
            "USD": Decimal(50000),
        }
    else:
        assert run.exposure.flagged_deal_count == 0
        assert run.exposure.quantified_deal_count == 0
        assert run.exposure.flagged_value_by_currency == {}

    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "stage, status",
    [
        ("123456789", DealStatus.OPEN),
        ("987654321", DealStatus.CLOSED_WON),
        ("Cancelled Pilot", DealStatus.CLOSED_LOST),
        ("Unmapped Stage", DealStatus.UNKNOWN),
    ],
)
def test_custom_pipeline_stage_mapping(
    tmp_path, stage, status
):
    import yaml

    config_data = yaml.safe_load(
        (ROOT / "config/audit_rules.yaml").read_text(
            encoding="utf-8"
        )
    )

    config_data["deal_status_mapping"]["open"].append(
        "123456789"
    )

    config_data["deal_status_mapping"]["closed_won"].append(
        "987654321"
    )

    config_data["deal_status_mapping"]["closed_lost"].append(
        "Cancelled Pilot"
    )

    config_path = tmp_path / "custom_rules.yaml"

    config_path.write_text(
        yaml.safe_dump(config_data),
        encoding="utf-8",
    )

    config = load_config(config_path)
    mapping = load_mapping(ROOT / "config/hubspot_mapping.yaml")

    path = tmp_path / "custom_deals.csv"

    path.write_text(
        "Record ID,Deal Name,Deal Stage,Amount,Currency,"
        "Deal owner,Last Activity Date,Next step\n"
        f"D001,Enterprise,{stage},75000,EUR,"
        "Alex,2026-10-01,\n",
        encoding="utf-8",
    )

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        date(2026, 12, 11),
    )

    deal = run.ingestions[RecordType.DEAL].records[0]

    assert deal.status == status

    if status == DealStatus.OPEN:
        assert run.exposure.quantified_deal_count == 1
        assert run.exposure.flagged_value_by_currency == {
            "EUR": Decimal(75000),
        }
    else:
        assert run.exposure.quantified_deal_count == 0
        assert run.exposure.flagged_value_by_currency == {}
