"""Generate actionable CRM audit reports."""

import csv
import json
from collections import Counter
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from scripts.models import AuditResult, Severity
from scripts.revenue_risk import ExposureResult

SEVERITY_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
}

DISCLAIMER = (
    "Flagged opportunity value is not confirmed lost "
    "or recoverable revenue."
)


def sort_findings(findings):
    """Prioritise findings by severity and record."""

    return sorted(
        findings,
        key=lambda finding: (
            SEVERITY_ORDER[finding.severity],
            finding.record_type.value,
            finding.record_id,
            finding.rule_id,
            finding.source_row or 0,
        ),
    )


def build_summary(audit, exposure):
    """Build a reusable audit summary."""

    severity_counts = Counter(
        finding.severity.value
        for finding in audit.findings
    )

    rule_counts = Counter(
        finding.rule_id
        for finding in audit.findings
    )

    flagged_records = {
        (finding.record_type, finding.record_id)
        for finding in audit.findings
    }

    return {
        "audit_date": audit.audit_date.isoformat(),
        "records_assessed": dict(audit.records_assessed),
        "total_records_assessed": sum(
            audit.records_assessed.values()
        ),
        "total_findings": len(audit.findings),
        "unique_flagged_records": len(flagged_records),
        "findings_by_severity": {
            severity.value: severity_counts[severity.value]
            for severity in SEVERITY_ORDER
        },
        "findings_by_rule": dict(
            sorted(rule_counts.items())
        ),
        "rules_not_assessed": len(
            audit.rules_not_assessed
        ),
        "flagged_deal_count": exposure.flagged_deal_count,
        "quantified_deal_count": exposure.quantified_deal_count,
        "flagged_value_by_currency": {
            currency: format(amount, "f")
            for currency, amount in sorted(
                exposure.flagged_value_by_currency.items()
            )
        },
        "excluded_deal_count": len(
            exposure.excluded_deals
        ),
        "default_currency_applied": exposure.default_currency_applied,
        "default_currency_record_count": (
            exposure.default_currency_record_count
        ),
        "disclaimer": DISCLAIMER,
    }


def json_default(value):
    """Preserve dates and exact decimal amounts."""

    if isinstance(value, Decimal):
        return format(value, "f")

    if isinstance(value, date):
        return value.isoformat()

    raise TypeError(
        f"Unsupported JSON type: {type(value).__name__}"
    )


def csv_safe(value):
    """Reduce spreadsheet formula injection risk."""

    if value is None:
        return ""

    if not isinstance(value, str):
        return value

    stripped = value.lstrip()

    if (
        stripped.startswith(("=", "+", "-", "@"))
        or value.startswith(("\t", "\r", "\n"))
    ):
        return "'" + value

    return value


def markdown_safe(value):
    """Escape untrusted content in Markdown tables."""

    if value is None:
        return ""

    text = str(value)

    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    text = text.replace("|", "&#124;")
    text = text.replace("\r\n", " ")
    text = text.replace("\n", " ")
    text = text.replace("\r", " ")

    for character in ("\\", "`", "*", "_", "[", "]", "!"):
        text = text.replace(character, "\\" + character)

    return text


def generate_json(audit, exposure):
    """Generate structured machine-readable audit results."""

    payload = {
        "schema_version": 1,
        "summary": build_summary(audit, exposure),
        "findings": [
            asdict(finding)
            for finding in sort_findings(audit.findings)
        ],
        "rules_not_assessed": audit.rules_not_assessed,
        "metrics": audit.metrics,
        "financial_exposure": asdict(exposure),
    }

    return json.dumps(
        payload,
        indent=2,
        ensure_ascii=False,
        default=json_default,
        allow_nan=False,
    ) + "\n"


def generate_csv(audit, output_path):
    """Write a prioritised remediation CSV."""

    fields = [
        "severity",
        "rule_id",
        "record_type",
        "record_id",
        "source_row",
        "message",
        "evidence",
        "recommendation",
        "responsible_function",
    ]

    with Path(output_path).open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fields,
        )

        writer.writeheader()

        for finding in sort_findings(audit.findings):
            data = asdict(finding)

            writer.writerow({
                key: csv_safe(data.get(key))
                for key in fields
            })


def generate_markdown(audit, exposure):
    """Generate an executive-friendly audit report."""

    summary = build_summary(audit, exposure)

    lines = [
        "# CRM Revenue Leak Audit",
        "",
        f"**Audit date:** {summary['audit_date']}",
        "",
        "## Executive summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
        (
            "| CRM records assessed | "
            f"{summary['total_records_assessed']} |"
        ),
        (
            "| Total audit findings | "
            f"{summary['total_findings']} |"
        ),
        (
            "| Unique flagged records | "
            f"{summary['unique_flagged_records']} |"
        ),
        (
            "| Not-assessed entries | "
            f"{summary['rules_not_assessed']} |"
        ),
        "",
        "## Findings by severity",
        "",
        "| Severity | Findings |",
        "|---|---:|",
    ]

    for severity, count in (
        summary["findings_by_severity"].items()
    ):
        lines.append(
            f"| {severity.title()} | {count} |"
        )

    lines.extend([
        "",
        "## Findings by audit rule",
        "",
        "| Audit rule | Findings |",
        "|---|---:|",
    ])

    if summary["findings_by_rule"]:
        for rule, count in (
            summary["findings_by_rule"].items()
        ):
            label = rule.replace("_", " ").title()

            lines.append(
                f"| {markdown_safe(label)} | {count} |"
            )
    else:
        lines.append("| No findings | 0 |")

    lines.extend([
        "",
        "## Flagged opportunity value",
        "",
        "| Currency | Amount |",
        "|---|---:|",
    ])

    if exposure.flagged_value_by_currency:
        for currency, amount in sorted(
            exposure.flagged_value_by_currency.items()
        ):
            lines.append(
                f"| {markdown_safe(currency)} "
                f"| {amount:,f} |"
            )
    else:
        lines.append("| No quantified exposure | N/A |")

    if exposure.default_currency_applied is not None:
        lines.extend([
            "",
            (
                "Currency assumption: "
                f"{markdown_safe(exposure.default_currency_applied)} "
                "was applied to "
                f"{exposure.default_currency_record_count} deal records "
                "because the mapped currency column was absent."
            ),
            "",
            "Verify the configured currency against the source CRM.",
        ])

    lines.extend([
        "",
        (
            f"Pipeline-risk candidates: "
            f"{exposure.flagged_deal_count}"
        ),
        (
            f"Quantified opportunities: "
            f"{exposure.quantified_deal_count}"
        ),
        "",
        f"> {DISCLAIMER}",
        "",
        "## Prioritised remediation actions",
        "",
        "| Severity | Record | Issue | Action | Owner function |",
        "|---|---|---|---|---|",
    ])

    for finding in sort_findings(audit.findings):
        values = [
            finding.severity.value.title(),
            (
                f"{finding.record_type.value}: "
                f"{finding.record_id}"
            ),
            finding.message,
            finding.recommendation,
            finding.responsible_function,
        ]

        lines.append(
            "| "
            + " | ".join(
                markdown_safe(value)
                for value in values
            )
            + " |"
        )

    if not audit.findings:
        lines.append("| - | - | No findings | - | - |")

    lines.extend([
        "",
        "## Assessment limitations",
        "",
        "| Check | Reason |",
        "|---|---|",
    ])

    for check, reason in sorted(
        audit.rules_not_assessed.items()
    ):
        lines.append(
            f"| {markdown_safe(check)} "
            f"| {markdown_safe(reason)} |"
        )

    if not audit.rules_not_assessed:
        lines.append("| None reported | - |")

    lines.extend([
        "",
        "## Excluded financial exposure",
        "",
        "| Deal ID | Exclusion reason |",
        "|---|---|",
    ])

    for deal_id, reason in sorted(
        exposure.excluded_deals.items()
    ):
        lines.append(
            f"| {markdown_safe(deal_id)} "
            f"| {markdown_safe(reason)} |"
        )

    if not exposure.excluded_deals:
        lines.append("| None | - |")

    lines.extend([
        "",
        "## Methodology",
        "",
        ("Financial exposure candidates are identified "
        "by missing ownership, stale or missing activity, "
        "or missing next steps."),
        "",
        ("Only open deals with unambiguous IDs and valid "
        "amounts and currencies are quantified. "
        "CRM hygiene findings alone do not qualify."),
        "",
        (
            "This audit applies configurable deterministic rules "
            "to supplied CRM exports."
        ),
        "",
        (
            "Results depend on export completeness, field mappings "
            "and deal-stage configuration."
        ),
        "",
        "Duplicate candidates require human verification.",
        "",
        "No source CRM records are modified.",
        "",
    ])

    return "\n".join(lines)


def write_reports(
    audit: AuditResult,
    exposure: ExposureResult,
    output_dir,
):
    """Write all three audit deliverables."""

    directory = Path(output_dir)

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    paths = {
        "markdown": directory / "audit_report.md",
        "csv": directory / "remediation.csv",
        "json": directory / "audit_results.json",
    }

    paths["markdown"].write_text(
        generate_markdown(audit, exposure),
        encoding="utf-8",
    )

    generate_csv(audit, paths["csv"])

    paths["json"].write_text(
        generate_json(audit, exposure),
        encoding="utf-8",
    )

    return paths
