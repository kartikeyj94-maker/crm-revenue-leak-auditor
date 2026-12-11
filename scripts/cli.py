"""Command-line interface for the CRM Revenue Leak Auditor."""

import argparse
import sys
from datetime import date
from pathlib import Path

from scripts.audit_engine import run_full_audit
from scripts.config_loader import load_config
from scripts.data_mapper import load_mapping
from scripts.models import RecordType
from scripts.report_generator import (
    build_summary,
    write_reports,
)


def parse_audit_date(value):
    """Validate ISO-formatted audit dates."""

    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Audit date must use YYYY-MM-DD format"
        ) from error

    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError(
            "Audit date must use YYYY-MM-DD format"
        )

    return parsed


def build_parser():
    """Configure supported command-line arguments."""

    parser = argparse.ArgumentParser(
        prog="crm-revenue-leak-auditor",
        description=(
            "Non-destructive CRM data quality and "
            "flagged opportunity value audit."
        ),
    )

    parser.add_argument(
        "--companies",
        type=Path,
        help="Company CRM export CSV",
    )

    parser.add_argument(
        "--contacts",
        type=Path,
        help="Contact CRM export CSV",
    )

    parser.add_argument(
        "--deals",
        type=Path,
        help="Deal CRM export CSV",
    )

    parser.add_argument(
        "--mapping",
        type=Path,
        required=True,
        help="CRM field mapping YAML file",
    )

    parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Audit rules YAML configuration",
    )

    parser.add_argument(
        "--audit-date",
        type=parse_audit_date,
        default=date.today(),
        help="Audit date in YYYY-MM-DD format",
    )

    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Directory for generated audit reports",
    )

    parser.add_argument(
        "--version",
        action="version",
        version="CRM Revenue Leak Auditor 0.1.0",
    )

    return parser


def collect_datasets(args):
    """Collect supplied CRM export paths."""

    candidates = {
        RecordType.COMPANY: args.companies,
        RecordType.CONTACT: args.contacts,
        RecordType.DEAL: args.deals,
    }

    return {
        record_type: path
        for record_type, path in candidates.items()
        if path is not None
    }


def validate_paths(datasets, args):
    """Validate inputs and prevent report overwrites."""

    inputs = [
        args.mapping,
        args.config,
        *datasets.values(),
    ]

    for path in inputs:
        if not path.is_file():
            raise ValueError(
                f"Input file does not exist: {path}"
            )

    resolved_inputs = [
        path.resolve() for path in inputs
    ]

    if len(set(resolved_inputs)) != len(resolved_inputs):
        raise ValueError(
            "Input paths must refer to separate files"
        )

    output = args.output

    if output.is_symlink():
        raise ValueError(
            "Output directory must not be a symbolic link"
        )

    if output.exists() and not output.is_dir():
        raise ValueError(
            "Output path is not a directory"
        )

    for filename in (
        "audit_report.md",
        "remediation.csv",
        "audit_results.json",
    ):
        destination = output / filename

        if destination.exists() or destination.is_symlink():
            raise ValueError(
                f"Report already exists: {destination}. "
                "Choose a different output directory."
            )


    if output.exists():
        raise ValueError(
            f"Output directory already exists: {output}. "
            "Choose a new output directory."
        )


def print_summary(run, paths):
    """Display concise customer-facing audit results."""

    summary = build_summary(run.audit, run.exposure)

    print("CRM REVENUE LEAK AUDIT")
    print("=" * 45)

    print(
        "Audit date:",
        run.audit.audit_date.isoformat(),
    )

    print(
        "Records assessed:",
        summary["total_records_assessed"],
    )

    print(
        "Total findings:",
        summary["total_findings"],
    )

    print(
        "Unique flagged records:",
        summary["unique_flagged_records"],
    )

    print(
        "Ingestion issues:",
        run.audit.metrics["total_ingestion_issues"],
    )

    print(
        "Total remediation actions:",
        summary["total_remediation_actions"],
    )

    print(
        "Skipped input rows:",
        summary["total_skipped_rows"],
    )

    print(
        "Assessment limitations:",
        summary["assessment_limitation_count"],
    )

    print("\nFLAGGED OPPORTUNITY VALUE")

    if run.exposure.default_currency_applied is not None:
        print(
            "Currency assumption: "
            f"{run.exposure.default_currency_applied} applied to "
            f"{run.exposure.default_currency_record_count} deal records "
            "because the mapped currency column was absent."
        )
        print("Verify the configured currency against the source CRM.")

    if run.exposure.flagged_value_by_currency:
        for currency, amount in sorted(
            run.exposure.flagged_value_by_currency.items()
        ):
            print(f"{currency}: {amount:,f}")
    else:
        print("No quantified exposure")

    print(
        "Quantified opportunities:",
        run.exposure.quantified_deal_count,
    )

    print(
        "Candidates excluded from valuation:",
        len(run.exposure.excluded_deals),
    )

    print("\nGENERATED REPORTS")

    for name, path in paths.items():
        print(f"{name}: {path}")

    print(
        "\nFlagged opportunity value is not confirmed "
        "lost or recoverable revenue."
    )

    print("No source CRM records were modified.")


def main(argv=None):
    """Execute the CRM auditor."""

    parser = build_parser()
    args = parser.parse_args(argv)

    datasets = collect_datasets(args)

    if not datasets:
        parser.error(
            "Provide at least one CRM export: "
            "--companies, --contacts or --deals"
        )

    try:
        validate_paths(datasets, args)

        config = load_config(args.config)
        mapping = load_mapping(args.mapping)

        run = run_full_audit(
            datasets,
            mapping,
            config,
            args.audit_date,
        )

        paths = write_reports(
            run.audit,
            run.exposure,
            args.output,
        )

    except (ValueError, OSError) as error:
        print(
            f"Audit failed: {error}",
            file=sys.stderr,
        )

        return 1

    print_summary(run, paths)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
