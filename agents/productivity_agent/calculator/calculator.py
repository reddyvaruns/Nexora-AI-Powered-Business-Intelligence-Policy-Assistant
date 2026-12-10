"""calculator.py - safe arithmetic evaluator (AST based, never uses eval)."""
import ast
import math
import operator

from langchain_core.tools import tool

MAX_EXPR_LEN = 200
MAX_EXPONENT = 1000

_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {
    "sqrt": math.sqrt, "abs": abs, "round": round, "min": min, "max": max,
    "log": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp,
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "floor": math.floor, "ceil": math.ceil,
}
_CONSTS = {"pi": math.pi, "e": math.e}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError("Exponent too large.")
        return _BIN[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise ValueError("Unsupported expression.")


def evaluate(expression: str):
    expr = (expression or "").strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    if not expr or len(expr) > MAX_EXPR_LEN:
        raise ValueError(f"Expression must be 1-{MAX_EXPR_LEN} characters.")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        raise ValueError("Invalid expression syntax.") from None
    try:
        result = _eval(tree)
    except (ZeroDivisionError, OverflowError, ValueError) as e:
        raise ValueError(f"Math error: {e}") from None
    except TypeError:
        raise ValueError("Invalid function arguments.") from None
    if isinstance(result, complex) or not isinstance(result, (int, float)):
        raise ValueError("Result is not a real number.")
    if not math.isfinite(result):
        raise ValueError("Result must be finite.")
    return result


def format_number(x) -> str:
    if isinstance(x, int):
        return str(x)
    if abs(x) >= 1e15:
        return f"{x:.10g}"
    return f"{round(x, 10):.10f}".rstrip("0").rstrip(".")


@tool
def calculate(expression: str) -> str:
    """Evaluate an arithmetic expression exactly. Supports + - * / // % ** ^ ( ) and
    sqrt, abs, round, min, max, log, log10, log2, exp, sin, cos, tan, floor, ceil, pi, e.
    Use it for ANY arithmetic instead of computing in your head. For percentages use the
    percentage tool; for loans, interest or investments use the finance tools."""
    return f"{expression.strip()} = {format_number(evaluate(expression))}"
