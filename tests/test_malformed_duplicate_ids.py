"""Regression tests for ambiguous source record identifiers."""

from datetime import date
from pathlib import Path

import pytest

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import RecordType

ROOT = Path(__file__).resolve().parents[1]

VALID_ROW = (
    "D001,Enterprise,Proposal,50000,USD,"
    "Alex,2026-10-01,\n"
)

MALFORMED_ROW = "D001,Incomplete\n"


@pytest.mark.parametrize(
    "rows",
    [
        VALID_ROW + MALFORMED_ROW,
        MALFORMED_ROW + VALID_ROW,
    ],
    ids=["valid-first", "malformed-first"],
)
def test_malformed_duplicate_excluded_from_exposure(
    tmp_path, rows
):
    config = load_config(ROOT / "config/audit_rules.yaml")
    mapping = load_mapping(ROOT / "config/hubspot_mapping.yaml")

    path = tmp_path / "deals.csv"

    path.write_text(
        "Record ID,Deal Name,Deal Stage,Amount,Currency,"
        "Deal owner,Last Activity Date,Next step\n"
        + rows,
        encoding="utf-8",
    )

    original = path.read_bytes()

    run = run_full_audit(
        {RecordType.DEAL: path},
        mapping,
        config,
        date(2026, 12, 11),
    )

    assert run.audit.records_assessed["deal"] == 1
    assert run.audit.metrics["total_skipped_rows"] == 1

    assert run.exposure.flagged_deal_count == 1
    assert run.exposure.quantified_deal_count == 0
    assert run.exposure.flagged_value_by_currency == {}

    assert "Duplicate deal ID" in (
        run.exposure.excluded_deals["D001"]
    )

    assert any(
        item.message == "Duplicate record ID"
        for item in run.audit.ingestion_remediations
    )

    assert path.read_bytes() == original
