"""Tests for the customer-facing CRM audit CLI."""

import csv
import json
import runpy
import sys
from datetime import date
from pathlib import Path

import pytest

from scripts.cli import (
    build_parser,
    collect_datasets,
    main,
    parse_audit_date,
)
from scripts.models import RecordType

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def arguments(tmp_path):
    return [
        "--companies",
        str(ROOT / "examples/hubspot_companies.csv"),
        "--contacts",
        str(ROOT / "examples/hubspot_contacts.csv"),
        "--deals",
        str(ROOT / "examples/hubspot_deals.csv"),
        "--mapping",
        str(ROOT / "config/hubspot_mapping.yaml"),
        "--config",
        str(ROOT / "config/audit_rules.yaml"),
        "--audit-date",
        "2026-12-11",
        "--output",
        str(tmp_path / "reports"),
    ]


def replace_argument(arguments, name, value):
    updated = arguments.copy()
    updated[updated.index(name) + 1] = str(value)
    return updated


def remove_argument(arguments, name):
    updated = arguments.copy()
    index = updated.index(name)
    del updated[index:index + 2]
    return updated


def test_valid_audit_date():
    assert parse_audit_date("2026-12-11") == date(
        2026, 12, 11
    )


@pytest.mark.parametrize(
    "value",
    [
        "invalid",
        "2026-02-30",
        "11-12-2026",
        "2026/12/11",
        "20261211",
        "2026-W50-5",
        "",
    ],
)
def test_invalid_audit_date(value):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        parse_audit_date(value)


def test_help_output(capsys):
    with pytest.raises(SystemExit) as error:
        main(["--help"])

    assert error.value.code == 0

    output = capsys.readouterr().out

    assert "--companies" in output
    assert "--contacts" in output
    assert "--deals" in output
    assert "--output" in output


def test_version_output(capsys):
    with pytest.raises(SystemExit) as error:
        main(["--version"])

    assert error.value.code == 0

    assert "0.1.0" in capsys.readouterr().out


def test_collect_all_datasets(arguments):
    args = build_parser().parse_args(arguments)

    datasets = collect_datasets(args)

    assert set(datasets) == {
        RecordType.COMPANY,
        RecordType.CONTACT,
        RecordType.DEAL,
    }


def test_successful_full_audit(arguments, capsys):
    assert main(arguments) == 0

    output = capsys.readouterr().out

    assert "Records assessed: 30" in output
    assert "Total findings: 20" in output
    assert "Unique flagged records: 17" in output
    assert "EUR: 15,000" in output
    assert "USD: 37,000" in output
    assert "Quantified opportunities: 4" in output
    assert "Candidates excluded from valuation: 0" in output


def test_all_reports_created(arguments, tmp_path):
    assert main(arguments) == 0

    directory = tmp_path / "reports"

    assert {
        path.name for path in directory.iterdir()
    } == {
        "audit_report.md",
        "remediation.csv",
        "audit_results.json",
    }


def test_json_output_accuracy(arguments, tmp_path):
    assert main(arguments) == 0

    path = (
        tmp_path / "reports/audit_results.json"
    )

    payload = json.loads(
        path.read_text(encoding="utf-8")
    )

    summary = payload["summary"]

    assert summary["total_records_assessed"] == 30
    assert summary["total_findings"] == 20
    assert summary["unique_flagged_records"] == 17

    assert summary["flagged_value_by_currency"] == {
        "EUR": "15000",
        "USD": "37000",
    }


def test_csv_contains_all_findings(arguments, tmp_path):
    assert main(arguments) == 0

    path = tmp_path / "reports/remediation.csv"

    with path.open(
        encoding="utf-8", newline=""
    ) as file:
        rows = list(csv.DictReader(file))

    assert len(rows) == 20
    assert rows[0]["severity"] == "high"


def test_markdown_report(arguments, tmp_path):
    assert main(arguments) == 0

    path = tmp_path / "reports/audit_report.md"

    content = path.read_text(encoding="utf-8")

    assert "# CRM Revenue Leak Audit" in content
    assert "| EUR | 15,000 |" in content
    assert "| USD | 37,000 |" in content
    assert "not confirmed lost" in content


@pytest.mark.parametrize(
    "flag",
    ["--mapping", "--config", "--output"],
)
def test_required_arguments(arguments, flag):
    updated = remove_argument(arguments, flag)

    with pytest.raises(SystemExit) as error:
        main(updated)

    assert error.value.code == 2


def test_no_datasets(arguments):
    updated = arguments

    for flag in (
        "--companies",
        "--contacts",
        "--deals",
    ):
        updated = remove_argument(updated, flag)

    with pytest.raises(SystemExit) as error:
        main(updated)

    assert error.value.code == 2


def test_invalid_cli_date(arguments):
    updated = replace_argument(
        arguments,
        "--audit-date",
        "invalid",
    )

    with pytest.raises(SystemExit) as error:
        main(updated)

    assert error.value.code == 2


def test_single_company_dataset(arguments, capsys):
    updated = remove_argument(
        arguments, "--contacts"
    )

    updated = remove_argument(updated, "--deals")

    assert main(updated) == 0

    output = capsys.readouterr().out

    assert "Records assessed: 10" in output
    assert "Total findings: 8" in output
    assert "No quantified exposure" in output


def test_single_contact_dataset(arguments, capsys):
    updated = remove_argument(
        arguments, "--companies"
    )

    updated = remove_argument(updated, "--deals")

    assert main(updated) == 0

    output = capsys.readouterr().out

    assert "Records assessed: 8" in output
    assert "Total findings: 4" in output


def test_single_deal_dataset(arguments, capsys):
    updated = remove_argument(
        arguments, "--companies"
    )

    updated = remove_argument(
        updated, "--contacts"
    )

    assert main(updated) == 0

    output = capsys.readouterr().out

    assert "Records assessed: 12" in output
    assert "Total findings: 8" in output


@pytest.mark.parametrize(
    "flag",
    [
        "--companies",
        "--contacts",
        "--deals",
        "--mapping",
        "--config",
    ],
)
def test_missing_input(
    arguments, flag, tmp_path, capsys
):
    updated = replace_argument(
        arguments,
        flag,
        tmp_path / "missing.file",
    )

    assert main(updated) == 1

    assert (
        "Input file does not exist"
        in capsys.readouterr().err
    )


def test_repeated_input_paths(arguments, capsys):
    updated = replace_argument(
        arguments,
        "--contacts",
        ROOT / "examples/hubspot_companies.csv",
    )

    assert main(updated) == 1

    assert (
        "separate files"
        in capsys.readouterr().err
    )


def test_output_is_file(arguments, tmp_path, capsys):
    path = tmp_path / "existing.txt"

    path.write_text(
        "Preserve this file",
        encoding="utf-8",
    )

    updated = replace_argument(
        arguments, "--output", path
    )

    assert main(updated) == 1

    assert (
        "not a directory"
        in capsys.readouterr().err
    )

    assert path.read_text(
        encoding="utf-8"
    ) == "Preserve this file"


def test_output_directory_symlink(
    arguments, tmp_path, capsys
):
    actual = tmp_path / "actual"
    actual.mkdir()

    link = tmp_path / "linked"
    link.symlink_to(actual, target_is_directory=True)

    updated = replace_argument(
        arguments, "--output", link
    )

    assert main(updated) == 1

    assert "symbolic link" in capsys.readouterr().err
    assert list(actual.iterdir()) == []


def test_existing_reports_not_overwritten(
    arguments, tmp_path, capsys
):
    assert main(arguments) == 0

    directory = tmp_path / "reports"

    before = {
        path.name: path.read_bytes()
        for path in directory.iterdir()
    }

    assert main(arguments) == 1

    after = {
        path.name: path.read_bytes()
        for path in directory.iterdir()
    }

    assert before == after

    assert (
        "Report already exists"
        in capsys.readouterr().err
    )


@pytest.mark.parametrize(
    "filename",
    [
        "audit_report.md",
        "remediation.csv",
        "audit_results.json",
    ],
)
def test_individual_report_overwrite_protection(
    arguments, tmp_path, filename
):
    directory = tmp_path / "reports"
    directory.mkdir()

    existing = directory / filename

    existing.write_text(
        "Existing report",
        encoding="utf-8",
    )

    assert main(arguments) == 1

    assert existing.read_text(
        encoding="utf-8"
    ) == "Existing report"

    assert len(list(directory.iterdir())) == 1


def test_dangling_report_symlink(
    arguments, tmp_path
):
    directory = tmp_path / "reports"
    directory.mkdir()

    target = tmp_path / "missing-target"

    link = directory / "audit_report.md"
    link.symlink_to(target)

    assert main(arguments) == 1
    assert not target.exists()
    assert link.is_symlink()


def test_invalid_configuration(
    arguments, tmp_path, capsys
):
    path = tmp_path / "invalid.yaml"

    path.write_text(
        "version: 999\n",
        encoding="utf-8",
    )

    updated = replace_argument(
        arguments, "--config", path
    )

    assert main(updated) == 1

    assert "Audit failed" in capsys.readouterr().err


def test_invalid_mapping(arguments, tmp_path, capsys):
    path = tmp_path / "invalid_mapping.yaml"

    path.write_text(
        "version: 999\n",
        encoding="utf-8",
    )

    updated = replace_argument(
        arguments, "--mapping", path
    )

    assert main(updated) == 1

    assert "Audit failed" in capsys.readouterr().err


def test_invalid_csv(arguments, tmp_path, capsys):
    path = tmp_path / "invalid.csv"

    path.write_text(
        "Wrong Header\nAcme\n",
        encoding="utf-8",
    )

    updated = replace_argument(
        arguments, "--companies", path
    )

    assert main(updated) == 1

    assert "Audit failed" in capsys.readouterr().err


def test_source_files_unchanged(arguments):
    args = build_parser().parse_args(arguments)

    datasets = collect_datasets(args)

    before = {
        key: path.read_bytes()
        for key, path in datasets.items()
    }

    assert main(arguments) == 0

    after = {
        key: path.read_bytes()
        for key, path in datasets.items()
    }

    assert before == after


def test_default_audit_date(arguments):
    updated = remove_argument(
        arguments, "--audit-date"
    )

    args = build_parser().parse_args(updated)

    assert args.audit_date == date.today()


def test_module_entrypoint(
    arguments, monkeypatch
):
    monkeypatch.setattr(
        sys,
        "argv",
        ["scripts.cli", *arguments],
    )

    with pytest.warns(
        RuntimeWarning,
        match="found in sys.modules",
    ), pytest.raises(SystemExit) as error:
        runpy.run_module(
            "scripts.cli",
            run_name="__main__",
        )

    assert error.value.code == 0


@pytest.mark.parametrize("contains_file", [True, False])
def test_existing_output_directory_rejected(
    arguments, tmp_path, capsys, contains_file
):
    directory = tmp_path / "reports"
    directory.mkdir()

    if contains_file:
        existing = directory / "customer_notes.txt"
        existing.write_text(
            "Preserve customer data",
            encoding="utf-8",
        )

    before = {
        path.name: path.read_bytes()
        for path in directory.iterdir()
    }

    assert main(arguments) == 1

    error = capsys.readouterr().err

    assert "Output directory already exists" in error
    assert "Choose a new output directory" in error

    after = {
        path.name: path.read_bytes()
        for path in directory.iterdir()
    }

    assert before == after
