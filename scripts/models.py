"""Canonical data structures for CRM auditing."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum


class RecordType(StrEnum):
    COMPANY = "company"
    CONTACT = "contact"
    DEAL = "deal"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DealStatus(StrEnum):
    OPEN = "open"
    CLOSED_WON = "closed_won"
    CLOSED_LOST = "closed_lost"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class CompanyRecord:
    record_id: str
    company_name: str | None = None
    domain: str | None = None
    owner: str | None = None
    source_row: int | None = None


@dataclass(frozen=True)
class ContactRecord:
    record_id: str
    first_name: str | None = None
    last_name: str | None = None
    email: str | None = None
    company_id: str | None = None
    owner: str | None = None
    source_row: int | None = None


@dataclass(frozen=True)
class DealRecord:
    record_id: str
    deal_name: str | None = None
    company_id: str | None = None
    owner: str | None = None
    stage: str | None = None
    status: DealStatus = DealStatus.UNKNOWN
    amount: Decimal | None = None
    currency: str | None = None
    last_activity_date: date | None = None
    close_date: date | None = None
    next_step: str | None = None
    source_row: int | None = None


@dataclass(frozen=True)
class AuditFinding:
    rule_id: str
    record_type: RecordType
    record_id: str
    severity: Severity
    message: str
    recommendation: str
    evidence: str | None = None
    responsible_function: str = "Revenue Operations"
    source_row: int | None = None


@dataclass(frozen=True)
class IngestionRemediation:
    """Actionable correction for a CRM ingestion issue."""

    record_type: RecordType
    record_id: str | None
    source_row: int
    field_name: str
    message: str
    recommendation: str
    severity: Severity = Severity.MEDIUM
    responsible_function: str = "Revenue Operations"


@dataclass
class AuditResult:
    audit_date: date
    findings: list[AuditFinding] = field(
        default_factory=list
    )
    records_assessed: dict[str, int] = field(
        default_factory=dict
    )
    rules_not_assessed: dict[str, str] = field(
        default_factory=dict
    )
    metrics: dict[str, int | float | None] = field(
        default_factory=dict
    )
    flagged_value_by_currency: dict[str, Decimal] = field(
        default_factory=dict
    )

    ingestion_remediations: list[IngestionRemediation] = field(
        default_factory=list
    )
