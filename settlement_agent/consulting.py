"""Deterministic unit-economics helpers for Korean small-business consulting."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


_ZERO = Decimal("0")
_HUNDRED = Decimal("100")


@dataclass(frozen=True)
class UnitEconomicsInput:
    average_ticket: Decimal
    customers_per_day: Decimal
    operating_days: Decimal
    fixed_cost: Decimal
    variable_cost_rate: Decimal


@dataclass(frozen=True)
class UnitEconomicsResult:
    monthly_revenue: Decimal
    contribution_margin_rate: Decimal
    break_even_revenue: Decimal
    break_even_customers_per_day: Decimal
    operating_profit: Decimal
    downside_revenue: Decimal
    downside_operating_profit: Decimal


@dataclass(frozen=True)
class ContributionMarginInput:
    """Per-order inputs; advertising is treated as variable when supplied per order."""

    selling_price: Decimal
    variable_costs: tuple[Decimal, ...] = ()


@dataclass(frozen=True)
class ContributionMarginResult:
    contribution_margin: Decimal
    contribution_margin_rate: Decimal
    variable_cost: Decimal


@dataclass(frozen=True)
class AcquisitionEconomicsResult:
    ltv: Decimal
    contribution_margin_rate: Decimal
    contribution_value: Decimal
    cac: Decimal
    allowable_cac: Decimal
    status: str


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def _positive(value: Decimal, name: str) -> None:
    if value < _ZERO:
        raise ValueError(f"{name} must be non-negative")


def calculate_contribution_margin(data: ContributionMarginInput) -> ContributionMarginResult:
    """Calculate per-order contribution margin before fixed costs and tax."""
    _positive(data.selling_price, "selling_price")
    if data.selling_price == _ZERO:
        raise ValueError("selling_price must be greater than zero")
    for cost in data.variable_costs:
        _positive(cost, "variable_cost")
    variable_cost = sum(data.variable_costs, _ZERO)
    contribution_margin = data.selling_price - variable_cost
    return ContributionMarginResult(
        contribution_margin=_money(contribution_margin),
        contribution_margin_rate=(contribution_margin / data.selling_price * _HUNDRED).quantize(Decimal("0.1")),
        variable_cost=_money(variable_cost),
    )


def evaluate_acquisition_economics(
    *, ltv: Decimal, contribution_margin_rate: Decimal, cac: Decimal,
    target_profit_share: Decimal = Decimal("1"),
) -> AcquisitionEconomicsResult:
    """Compare CAC with LTV converted to contribution value."""
    for value, name in ((ltv, "ltv"), (contribution_margin_rate, "contribution_margin_rate"), (cac, "cac"), (target_profit_share, "target_profit_share")):
        _positive(value, name)
    if contribution_margin_rate > Decimal("1") or target_profit_share > Decimal("1"):
        raise ValueError("rates must be between 0 and 1")
    contribution_value = ltv * contribution_margin_rate
    allowable_cac = contribution_value * target_profit_share
    return AcquisitionEconomicsResult(
        ltv=_money(ltv),
        contribution_margin_rate=(contribution_margin_rate * _HUNDRED).quantize(Decimal("0.1")),
        contribution_value=_money(contribution_value),
        cac=_money(cac),
        allowable_cac=_money(allowable_cac),
        status="흑자 가능" if cac <= allowable_cac else "적자 위험",
    )


def calculate_unit_economics(data: UnitEconomicsInput) -> UnitEconomicsResult:
    """Calculate transparent monthly economics; no tax or legal conclusion is inferred."""
    for value, name in (
        (data.average_ticket, "average_ticket"),
        (data.customers_per_day, "customers_per_day"),
        (data.operating_days, "operating_days"),
        (data.fixed_cost, "fixed_cost"),
        (data.variable_cost_rate, "variable_cost_rate"),
    ):
        _positive(value, name)
    if data.average_ticket == _ZERO or data.operating_days == _ZERO:
        raise ValueError("average_ticket and operating_days must be greater than zero")
    if data.variable_cost_rate >= Decimal("1"):
        raise ValueError("variable_cost_rate must be less than 1")

    margin = _ZERO if data.variable_cost_rate == Decimal("1") else Decimal("1") - data.variable_cost_rate
    monthly_revenue = data.average_ticket * data.customers_per_day * data.operating_days
    break_even_revenue = data.fixed_cost / margin
    result = UnitEconomicsResult(
        monthly_revenue=_money(monthly_revenue),
        contribution_margin_rate=(margin * _HUNDRED).quantize(Decimal("0.1")),
        break_even_revenue=_money(break_even_revenue),
        break_even_customers_per_day=(break_even_revenue / data.average_ticket / data.operating_days).quantize(Decimal("0.1")),
        operating_profit=_money(monthly_revenue * margin - data.fixed_cost),
        downside_revenue=_money(monthly_revenue * Decimal("0.8")),
        downside_operating_profit=_money(monthly_revenue * Decimal("0.8") * margin - data.fixed_cost),
    )
    return result
