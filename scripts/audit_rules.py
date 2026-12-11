"""Configurable CRM data quality and pipeline audit rules."""

from datetime import date

from scripts.config_loader import AuditConfig
from scripts.data_mapper import IngestionResult
from scripts.domain_normalizer import normalize_domain
from scripts.models import (
    AuditFinding,
    AuditResult,
    DealStatus,
    RecordType,
    Severity,
)


def is_missing(value):
    """Identify missing values without treating zero as missing."""

    return value is None or (
        isinstance(value, str) and not value.strip()
    )


def build_issue_index(ingestion):
    """Index ingestion issues for constant-time membership checks."""

    return {
        (
            issue.source_row,
            issue.record_id,
            issue.field_name,
        )
        for issue in ingestion.issues
    }


def unavailable_value(
    ingestion, record, field_name, issue_index
):
    """Distinguish unavailable or invalid values from empty values."""

    if field_name not in ingestion.available_fields:
        return True

    return (
        record.source_row,
        record.record_id,
        field_name,
    ) in issue_index



def create_finding(
    record,
    record_type,
    rule_id,
    severity,
    message,
    recommendation,
    evidence=None,
    responsible_function="Revenue Operations",
):
    """Construct a standardised audit finding."""

    return AuditFinding(
        rule_id=rule_id,
        record_type=record_type,
        record_id=record.record_id,
        severity=severity,
        message=message,
        recommendation=recommendation,
        evidence=evidence,
        responsible_function=responsible_function,
        source_row=record.source_row,
    )


def check_missing_ownership(ingestion, config, result):
    rule_id = "missing_ownership"

    if not config.is_rule_enabled(rule_id):
        return

    if "owner" not in ingestion.available_fields:
        result.rules_not_assessed[
            f"{ingestion.record_type.value}.{rule_id}"
        ] = "Owner column is unavailable"
        return

    for record in ingestion.records:
        if is_missing(record.owner):
            result.findings.append(
                create_finding(
                    record,
                    ingestion.record_type,
                    rule_id,
                    Severity.HIGH,
                    "CRM record has no assigned owner",
                    "Assign an accountable record owner",
                    evidence="Owner field is empty",
                    responsible_function="Sales Operations",
                )
            )


def check_required_fields(
    ingestion, config, result, issue_index
):
    rule_id = "missing_required_fields"

    if not config.is_rule_enabled(rule_id):
        return

    fields = config.required_fields[
        ingestion.record_type.value
    ]

    for field_name in fields:
        if field_name not in ingestion.available_fields:
            result.rules_not_assessed[
                f"{ingestion.record_type.value}."
                f"{rule_id}.{field_name}"
            ] = "Required column is unavailable"

    for record in ingestion.records:
        for field_name in fields:
            if unavailable_value(
                ingestion, record, field_name, issue_index
            ):
                continue

            if (
                field_name == "owner"
                and config.is_rule_enabled("missing_ownership")
            ):
                continue

            value = getattr(record, field_name)

            if is_missing(value):
                result.findings.append(
                    create_finding(
                        record,
                        ingestion.record_type,
                        rule_id,
                        Severity.MEDIUM,
                        f"Required field is missing: {field_name}",
                        f"Complete the {field_name} field",
                        evidence=f"Empty field: {field_name}",
                    )
                )


def check_invalid_domains(ingestion, config, result):
    rule_id = "invalid_domains"

    if not config.is_rule_enabled(rule_id):
        return

    if ingestion.record_type != RecordType.COMPANY:
        return

    if "domain" not in ingestion.available_fields:
        result.rules_not_assessed[
            f"company.{rule_id}"
        ] = "Domain column is unavailable"
        return

    for record in ingestion.records:
        if is_missing(record.domain):
            continue

        if normalize_domain(record.domain) is None:
            result.findings.append(
                create_finding(
                    record,
                    RecordType.COMPANY,
                    rule_id,
                    Severity.MEDIUM,
                    "Company domain has invalid syntax",
                    "Verify and correct the company domain",
                    evidence="Domain failed syntax validation",
                )
            )


def check_stale_deals(
    ingestion, config, result, issue_index
):
    rule_id = "stale_deals"

    if not config.is_rule_enabled(rule_id):
        return

    if ingestion.record_type != RecordType.DEAL:
        return

    required = {"stage", "last_activity_date"}

    missing = required - ingestion.available_fields

    if missing:
        result.rules_not_assessed[
            f"deal.{rule_id}"
        ] = f"Unavailable columns: {', '.join(sorted(missing))}"
        return

    for record in ingestion.records:
        if record.status == DealStatus.UNKNOWN:
            result.rules_not_assessed[
                f"deal.{rule_id}.{record.source_row}"
            ] = "Deal status could not be classified"
            continue

        if record.status != DealStatus.OPEN:
            continue

        if record.last_activity_date is None:

            result.rules_not_assessed[
                f"deal.{rule_id}.{record.source_row}"
            ] = "No valid last activity date"

            if not unavailable_value(
                ingestion,
                record,
                "last_activity_date",
                issue_index,
            ):
                result.findings.append(
                    create_finding(
                        record,
                        RecordType.DEAL,
                        rule_id,
                        Severity.HIGH,
                        "Open deal has no recorded activity date",
                        "Verify activity history and confirm engagement",
                        evidence="Last activity date is empty",
                        responsible_function="Sales",
                    )
                )

            continue

        inactive_days = (
            result.audit_date - record.last_activity_date
        ).days

        if inactive_days < 0:
            result.rules_not_assessed[
                f"deal.{rule_id}.{record.source_row}"
            ] = "Last activity date is after audit date"
            continue

        if inactive_days > config.stale_threshold_days:
            result.findings.append(
                create_finding(
                    record,
                    RecordType.DEAL,
                    rule_id,
                    Severity.HIGH,
                    f"Open deal inactive for {inactive_days} days",
                    "Review opportunity and re-engage the customer",
                    evidence=(
                        f"{inactive_days} inactive days; "
                        f"threshold: {config.stale_threshold_days}"
                    ),
                    responsible_function="Sales",
                )
            )


def check_missing_next_steps(ingestion, config, result):
    rule_id = "missing_next_steps"

    if not config.is_rule_enabled(rule_id):
        return

    if ingestion.record_type != RecordType.DEAL:
        return

    required = {"stage", "next_step"}

    missing = required - ingestion.available_fields

    if missing:
        result.rules_not_assessed[
            f"deal.{rule_id}"
        ] = f"Unavailable columns: {', '.join(sorted(missing))}"
        return

    for record in ingestion.records:
        if record.status == DealStatus.UNKNOWN:
            result.rules_not_assessed[
                f"deal.{rule_id}.{record.source_row}"
            ] = "Deal status could not be classified"
            continue

        if record.status != DealStatus.OPEN:
            continue

        if is_missing(record.next_step):
            result.findings.append(
                create_finding(
                    record,
                    RecordType.DEAL,
                    rule_id,
                    Severity.HIGH,
                    "Open opportunity has no documented next step",
                    "Confirm and document the next customer action",
                    evidence="Next step field is empty",
                    responsible_function="Sales",
                )
            )


def run_audit_rules(
    ingestion: IngestionResult,
    config: AuditConfig,
    audit_date: date,
):
    """Execute applicable non-duplicate CRM audit rules."""

    result = AuditResult(
        audit_date=audit_date,
    )

    result.records_assessed[
        ingestion.record_type.value
    ] = len(ingestion.records)

    issue_index = build_issue_index(ingestion)

    check_missing_ownership(
        ingestion, config, result
    )

    check_required_fields(
        ingestion, config, result, issue_index
    )

    check_invalid_domains(
        ingestion, config, result
    )

    check_stale_deals(
        ingestion, config, result, issue_index
    )

    check_missing_next_steps(
        ingestion, config, result
    )

    return result