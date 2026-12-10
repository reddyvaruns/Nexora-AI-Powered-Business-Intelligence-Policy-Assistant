"""financial_calculator.py - loan EMI, interest, SIP, CAGR, ROI, GST."""
import json
import math

from langchain_core.tools import tool


def _r(x: float) -> float:
    return round(x, 2)


def _positive(**values) -> None:
    for name, v in values.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise ValueError(f"{name} must be greater than 0.")


def _finite(**values) -> None:
    for name, value in values.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number.")


def _dump(value: dict) -> str:
    def check(item):
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError("Financial result is not finite.")
        if isinstance(item, dict):
            for child in item.values():
                check(child)
    check(value)
    return json.dumps(value, allow_nan=False)


@tool
def loan_emi(principal: float, annual_rate_pct: float, years: float = 0, months: int = 0) -> str:
    """Monthly EMI for a loan (reducing balance). Tenure = years + months.
    Returns emi, total_payment and total_interest."""
    _finite(years=years, months=months, annual_rate_pct=annual_rate_pct)
    if years < 0 or months < 0:
        raise ValueError("Loan tenure components cannot be negative.")
    n = round(years * 12) + months
    _positive(principal=principal, tenure_months=n)
    if annual_rate_pct < 0:
        raise ValueError("annual_rate_pct cannot be negative.")
    r = annual_rate_pct / 1200
    emi = principal / n if r == 0 else principal * r * (1 + r) ** n / ((1 + r) ** n - 1)
    return _dump({
        "emi": _r(emi), "tenure_months": n,
        "total_payment": _r(emi * n), "total_interest": _r(emi * n - principal),
    })


@tool
def interest(principal: float, annual_rate_pct: float, years: float,
             compounds_per_year: int = 1, simple: bool = False) -> str:
    """Simple or compound interest. compounds_per_year: 1 yearly, 4 quarterly, 12 monthly.
    Set simple=true for simple interest. Returns maturity_amount and interest_earned."""
    _positive(principal=principal, years=years)
    _finite(annual_rate_pct=annual_rate_pct, compounds_per_year=compounds_per_year)
    if annual_rate_pct < 0:
        raise ValueError("annual_rate_pct cannot be negative.")
    rate = annual_rate_pct / 100
    if simple:
        amount = principal * (1 + rate * years)
    else:
        _positive(compounds_per_year=compounds_per_year)
        amount = principal * (1 + rate / compounds_per_year) ** (compounds_per_year * years)
    return _dump({
        "type": "simple" if simple else f"compound ({compounds_per_year}x/year)",
        "maturity_amount": _r(amount), "interest_earned": _r(amount - principal),
    })


@tool
def sip_future_value(monthly_investment: float, annual_return_pct: float, years: float,
                     payment_at_start: bool = True) -> str:
    """Future value of a monthly SIP / recurring investment with monthly compounding.
    payment_at_start=true (default) assumes each instalment is invested at the START of the
    month, as most Indian SIP calculators do; false means end of month."""
    _finite(years=years, annual_return_pct=annual_return_pct)
    n = round(years * 12)
    _positive(monthly_investment=monthly_investment, months=n)
    if annual_return_pct <= -1200:
        raise ValueError("annual_return_pct must be greater than -1200 for monthly compounding.")
    i = annual_return_pct / 1200
    fv = monthly_investment * n if i == 0 else monthly_investment * (((1 + i) ** n - 1) / i)
    if payment_at_start and i != 0:
        fv *= 1 + i
    invested = monthly_investment * n
    return _dump({
        "future_value": _r(fv), "total_invested": _r(invested), "estimated_gain": _r(fv - invested),
        "assumption": "instalment at start of month" if payment_at_start else "instalment at end of month",
    })


@tool
def cagr(begin_value: float, end_value: float, years: float) -> str:
    """Compound annual growth rate (%) from begin_value to end_value over `years`."""
    _positive(begin_value=begin_value, end_value=end_value, years=years)
    return _dump({"cagr_pct": round(((end_value / begin_value) ** (1 / years) - 1) * 100, 2)})


@tool
def roi(cost: float, final_value: float) -> str:
    """Return on investment (%) = (final_value - cost) / cost * 100."""
    _positive(cost=cost)
    _finite(final_value=final_value)
    return _dump({"roi_pct": round((final_value - cost) / cost * 100, 2), "profit": _r(final_value - cost)})


@tool
def gst(amount: float, rate_pct: float, inclusive: bool = False) -> str:
    """GST calculation. inclusive=false: amount is the pre-tax price, GST is added.
    inclusive=true: amount already includes GST, so GST is extracted from it."""
    _positive(amount=amount)
    _finite(rate_pct=rate_pct)
    if rate_pct < 0:
        raise ValueError("rate_pct cannot be negative.")
    if inclusive:
        base = amount / (1 + rate_pct / 100)
        tax, total = amount - base, amount
    else:
        base, tax = amount, amount * rate_pct / 100
        total = base + tax
    return _dump({
        "base_amount": _r(base), "gst_amount": _r(tax), "total_amount": _r(total),
        "cgst_or_sgst_each": _r(tax / 2),
    })


FINANCIAL_TOOLS = [loan_emi, interest, sip_future_value, cagr, roi, gst]
