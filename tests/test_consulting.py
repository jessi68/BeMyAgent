import unittest
from decimal import Decimal

from settlement_agent.consulting import (
    ContributionMarginInput,
    UnitEconomicsInput,
    calculate_contribution_margin,
    calculate_unit_economics,
    evaluate_acquisition_economics,
)


class TestConsultingEconomics(unittest.TestCase):
    def test_calculates_revenue_break_even_and_downside(self):
        result = calculate_unit_economics(UnitEconomicsInput(
            average_ticket=Decimal("7000"),
            customers_per_day=Decimal("80"),
            operating_days=Decimal("26"),
            fixed_cost=Decimal("6500000"),
            variable_cost_rate=Decimal("0.42"),
        ))
        self.assertEqual(result.monthly_revenue, Decimal("14560000"))
        self.assertEqual(result.contribution_margin_rate, Decimal("58.0"))
        self.assertEqual(result.break_even_revenue, Decimal("11206897"))
        self.assertEqual(result.operating_profit, Decimal("1944800"))
        self.assertEqual(result.downside_operating_profit, Decimal("255840"))

    def test_rejects_variable_cost_that_cannot_produce_margin(self):
        with self.assertRaises(ValueError):
            calculate_unit_economics(UnitEconomicsInput(
                average_ticket=Decimal("10000"),
                customers_per_day=Decimal("10"),
                operating_days=Decimal("25"),
                fixed_cost=Decimal("1000000"),
                variable_cost_rate=Decimal("1"),
            ))

    def test_calculates_product_contribution_margin(self):
        result = calculate_contribution_margin(ContributionMarginInput(
            selling_price=Decimal("50000"),
            variable_costs=(Decimal("12500"), Decimal("2000"), Decimal("1500")),
        ))
        self.assertEqual(result.contribution_margin, Decimal("34000"))
        self.assertEqual(result.contribution_margin_rate, Decimal("68.0"))

    def test_evaluates_allowable_cac_from_ltv(self):
        result = evaluate_acquisition_economics(
            ltv=Decimal("200000"),
            contribution_margin_rate=Decimal("0.6"),
            cac=Decimal("60000"),
            target_profit_share=Decimal("0.5"),
        )
        self.assertEqual(result.allowable_cac, Decimal("60000"))
        self.assertEqual(result.status, "흑자 가능")


if __name__ == "__main__":
    unittest.main()
