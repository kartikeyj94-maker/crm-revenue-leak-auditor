"""Verify concurrent audit execution safety."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("attempt", range(5))
def test_concurrent_audits_publish_once(tmp_path, attempt):
    directory = tmp_path / f"reports-{attempt}"

    command = [
        sys.executable,
        "-m", "scripts.cli",
        "--deals",
        str(ROOT / "examples/hubspot_deals.csv"),
        "--mapping",
        str(ROOT / "config/hubspot_mapping.yaml"),
        "--config",
        str(ROOT / "config/audit_rules.yaml"),
        "--audit-date", "2026-12-11",
        "--output", str(directory),
    ]

    with (
        subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as first,
        subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as second,
    ):
        first_output, first_error = first.communicate(timeout=30)
        second_output, second_error = second.communicate(timeout=30)

    assert sorted([
        first.returncode,
        second.returncode,
    ]) == [0, 1]

    assert (
        first_output + second_output
    ).count("GENERATED REPORTS") == 1

    assert "Audit failed" in (
        first_error + second_error
    )

    assert {
        path.name for path in directory.iterdir()
    } == {
        "audit_report.md",
        "remediation.csv",
        "audit_results.json",
    }

    payload = json.loads(
        (directory / "audit_results.json").read_text(
            encoding="utf-8"
        )
    )

    assert payload["summary"]["total_records_assessed"] == 12
    assert payload["summary"]["total_findings"] == 8

    assert payload["summary"]["flagged_value_by_currency"] == {
        "EUR": "15000",
        "USD": "37000",
    }

    assert list(tmp_path.iterdir()) == [directory]
