import unittest

from agents.productivity_agent.calculator.calculator import evaluate
from agents.productivity_agent.calculator.financial_calculator import loan_emi, sip_future_value
from agents.productivity_agent.calculator.percentage import compute


class CalculatorValidationTests(unittest.TestCase):
    def test_arithmetic_rejects_non_finite_results_and_domain_errors(self):
        for expression in ("1e308 * 1e308", "sqrt(-1)", "log(0)", "1 / 0"):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                evaluate(expression)

    def test_financial_tools_reject_non_finite_and_invalid_rates(self):
        with self.assertRaises(ValueError):
            loan_emi.invoke({"principal": 1000, "annual_rate_pct": float("nan"), "years": 1})
        with self.assertRaises(ValueError):
            sip_future_value.invoke({"monthly_investment": 100, "annual_return_pct": -1200, "years": 1})

    def test_percentage_tools_validate_ranges_and_overflow(self):
        with self.assertRaises(ValueError):
            compute("decrease", 100, 101)
        with self.assertRaises(ValueError):
            compute("percent_of", 1e308, 1e308)
        with self.assertRaises(ValueError):
            compute("percent_change", 0, 100)


if __name__ == "__main__":
    unittest.main()
