"""Currency-aware flagged opportunity value calculations."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, localcontext

from scripts.models import (
    AuditFinding,
    DealRecord,
    DealStatus,
    RecordType,
)

EXPOSURE_ELIGIBLE_RULES = frozenset({
    "missing_ownership",
    "stale_deals",
    "missing_next_steps",
})


@dataclass
class ExposureResult:
    flagged_value_by_currency: dict[str, Decimal] = field(
        default_factory=dict
    )
    flagged_deal_count: int = 0
    quantified_deal_count: int = 0
    excluded_deals: dict[str, str] = field(default_factory=dict)
    quantified_deal_ids: list[str] = field(default_factory=list)
    default_currency_applied: str | None = None
    default_currency_record_count: int = 0


def valid_amount(amount):
    """Check whether an amount can be safely aggregated."""

    return (
        isinstance(amount, Decimal)
        and amount.is_finite()
        and amount >= 0
    )


def valid_currency(currency):
    """Check the format of a currency code."""

    return (
        isinstance(currency, str)
        and re.fullmatch(r"[A-Z]{3}", currency) is not None
    )


def sum_amounts(amounts):
    """Aggregate decimal values without premature rounding."""

    if not amounts:
        return Decimal(0)

    integer_digits = max(
        1,
        max(amount.adjusted() + 1 for amount in amounts),
    )

    decimal_places = max(
        0,
        max(-amount.as_tuple().exponent for amount in amounts),
    )

    with localcontext() as context:
        context.prec = (
            integer_digits
            + decimal_places
            + len(str(len(amounts)))
        )

        return sum(amounts, Decimal(0))


def calculate_revenue_exposure(
    deals: list[DealRecord],
    findings: list[AuditFinding],
    *,
    ambiguous_source_ids: set[str] | None = None,
):
    """Calculate unique flagged open-deal value by currency."""

    result = ExposureResult()

    flagged_ids = {
        finding.record_id
        for finding in findings
        if finding.record_type == RecordType.DEAL
        and finding.rule_id in EXPOSURE_ELIGIBLE_RULES
    }

    result.flagged_deal_count = len(flagged_ids)

    id_counts = Counter(
        deal.record_id for deal in deals
    )

    deal_index = {
        deal.record_id: deal for deal in deals
    }

    currency_amounts = defaultdict(list)

    for deal_id in sorted(flagged_ids):
        deal = deal_index.get(deal_id)

        if deal is None:
            result.excluded_deals[deal_id] = (
                "Deal record not available"
            )
            continue

        if (
            id_counts[deal_id] > 1
            or deal_id in (ambiguous_source_ids or ())
        ):
            result.excluded_deals[deal_id] = (
                "Duplicate deal ID; monetary value is ambiguous"
            )
            continue

        if deal.status != DealStatus.OPEN:
            result.excluded_deals[deal_id] = (
                "Deal is not classified as open"
            )
            continue

        if not valid_amount(deal.amount):
            result.excluded_deals[deal_id] = (
                "Missing or invalid monetary amount"
            )
            continue

        if not valid_currency(deal.currency):
            result.excluded_deals[deal_id] = (
                "Missing or invalid currency"
            )
            continue

        currency_amounts[deal.currency].append(
            deal.amount
        )

        result.quantified_deal_ids.append(deal_id)

    result.flagged_value_by_currency = {
        currency: sum_amounts(amounts)
        for currency, amounts in sorted(
            currency_amounts.items()
        )
    }

    result.quantified_deal_count = len(
        result.quantified_deal_ids
    )

    return result
