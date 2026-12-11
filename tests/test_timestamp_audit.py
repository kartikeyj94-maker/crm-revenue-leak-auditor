"""End-to-end CRM timestamp compatibility tests."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import RecordType

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "activity,expected_stale",
    [
        ("2026-10-01T10:30:00Z", True),
        ("2026-12-10T23:30:00-08:00", False),
        ("2026-11-11T12:30:00+05:30", False),
        ("2026-11-10T12:30:00+05:30", True),
        ("2026-12-11T00:30:00+14:00", False),
    ],
)
def test_timestamp_pipeline(
    tmp_path, activity, expected_stale
):
    config = load_config(ROOT / "config/audit_rules.yaml")
    mapping = load_mapping(ROOT / "config/hubspot_mapping.yaml")

    path = tmp_path / "deals.csv"

    path.write_text(
        "Record ID,Deal Name,Deal Stage,Amount,Currency,"
        "Deal owner,Last Activity Date,Close Date,Next step\n"
        f"D001,Enterprise,Proposal,50000,USD,Alex,{activity},"
        "2027-01-15T10:30:00Z,Call customer\n",
        encoding="utf-8",
    )

    original = path.read_bytes()

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        date(2026, 12, 11),
    )

    assert run.audit.ingestion_remediations == []

    record = run.ingestions[RecordType.DEAL].records[0]

    assert record.last_activity_date == date.fromisoformat(
        activity[:10]
    )

    assert record.close_date == date(2027, 1, 15)

    stale = [
        finding
        for finding in run.audit.findings
        if finding.rule_id == "stale_deals"
    ]

    assert bool(stale) == expected_stale

    expected_exposure = (
        {"USD": Decimal(50000)}
        if expected_stale
        else {}
    )

    assert (
        run.exposure.flagged_value_by_currency
        == expected_exposure
    )

    assert path.read_bytes() == original
