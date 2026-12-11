"""Formula parsing, symbol discovery and a *safe* arithmetic evaluator.

No use of eval(): expressions are parsed with `ast` and only whitelisted
numeric operations are executed.
"""
from __future__ import annotations

import ast
import math
import operator
import re

_FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
          "log": math.log10, "ln": math.log, "exp": math.exp, "abs": abs}
_CONSTS = {"pi": math.pi, "π": math.pi, "e": math.e}
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "Δ": "Delta", "∆": "Delta", "θ": "theta",
          "λ": "lam", "μ": "mu", "σ": "sigma", "ω": "omega", "Ω": "Omega", "ρ": "rho", "τ": "tau"}
_GREEK_BACK = {v: k for k, v in _GREEK.items()}
_STOP = {"where", "and", "the", "of", "is", "in", "per", "for", "to", "unit", "units"}


class FormulaError(Exception):
    pass


def split_formula(expr: str) -> tuple[str, str] | None:
    expr = expr.strip().rstrip(".,;")
    if expr.count("=") != 1:
        return None
    lhs, rhs = (p.strip() for p in expr.split("="))
    if not lhs or not rhs:
        return None
    return lhs, rhs


def _normalise(expr: str) -> str:
    s = expr.replace("×", "*").replace("·", "*").replace("÷", "/").replace("−", "-").replace("–", "-")
    s = s.replace("½", "(1/2)").replace("¼", "(1/4)").replace("π", " pi ")
    s = s.replace("²", "^2").replace("³", "^3").replace("^", "**")
    s = re.sub(r"√\s*\(", "sqrt(", s)
    s = re.sub(r"√\s*([A-Za-z0-9_]+)", r"sqrt(\1)", s)
    for g, name in _GREEK.items():
        s = s.replace(g, f" {name} ")
    return s


def _tokens_to_python(expr: str, known_symbols: set[str]) -> str:
    """Insert explicit multiplication: 2x -> 2*x, mc**2 -> m*c**2, (a)(b) -> (a)*(b)."""
    s = _normalise(expr)
    toks = re.findall(r"\d+\.?\d*|[A-Za-z_][A-Za-z_0-9]*|\*\*|[()+\-*/,]", s)
    out: list[str] = []
    for t in toks:
        if re.match(r"[A-Za-z_]", t) and t not in _FUNCS and t not in _CONSTS and t not in known_symbols \
                and t not in _GREEK_BACK and len(t) > 1 and t.isalpha() and len(t) <= 4:
            # implicit product of single-letter symbols, e.g. "mc" -> m*c
            parts = list(t)
        else:
            parts = [t]
        for p in parts:
            if out:
                prev = out[-1]
                prev_val = re.match(r"[\w.)]", prev) and prev not in _FUNCS
                cur_val = re.match(r"[\w(]", p)
                if prev_val and cur_val and not (prev in _FUNCS):
                    out.append("*")
            out.append(p)
    return "".join(out)


def symbols_in(expr: str) -> list[str]:
    s = _normalise(expr)
    if re.fullmatch(r"\s*[A-Za-z]{1,4}(_\w+)?\s*", s):
        return [expr.strip()]
    py = _tokens_to_python(expr, set())
    names = re.findall(r"[A-Za-z_][A-Za-z_0-9]*", py)
    seen, out = set(), []
    for n in names:
        if n in _FUNCS or n in _CONSTS or n in seen:
            continue
        seen.add(n)
        out.append(_GREEK_BACK.get(n, n))
    del s
    return out


def safe_eval(py_expr: str, values: dict[str, float]) -> float:
    try:
        tree = ast.parse(py_expr, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"cannot parse: {py_expr}") from e

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 50:
                raise FormulaError("exponent too large")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Name):
            if node.id in values:
                return values[node.id]
            if node.id in _CONSTS:
                return _CONSTS[node.id]
            raise FormulaError(f"unknown symbol {node.id}")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and len(node.args) == 1:
            return _FUNCS[node.func.id](ev(node.args[0]))
        raise FormulaError("unsupported expression")

    try:
        return float(ev(tree))
    except (ZeroDivisionError, OverflowError, ValueError) as e:
        raise FormulaError(str(e)) from e


def find_symbol_meanings(symbols: list[str], context: str) -> dict[str, str]:
    """Look for 'where v is the speed', 'v = speed', 'v denotes ...', 'v (speed)' in source text."""
    meanings: dict[str, str] = {}
    for sym in symbols:
        esc = re.escape(sym)
        pats = [
            rf"(?:where|and|,)\s+{esc}\s+(?:is|are|=|denotes|represents|stands for|means)\s+(?:the\s+)?([^,;.]+)",
            rf"(?<![\w]){esc}\s*(?:=|:)\s*(?:the\s+)?([A-Za-z][A-Za-z \-]{{2,40}})(?:[,;.]|$)",
            rf"(?<![\w]){esc}\s+(?:denotes|represents|stands for)\s+(?:the\s+)?([^,;.]+)",
            rf"([A-Za-z][A-Za-z \-]{{2,30}})\s*\(\s*{esc}\s*\)",
        ]
        for p in pats:
            m = re.search(p, context, flags=re.I if len(sym) > 1 else 0)
            if m:
                meaning = m.group(1).strip()
                meaning = re.sub(r"\s+(?:and|while|whereas)\s+\S{1,3}\s+(?:is|are|=|denotes|represents)\b.*$", "", meaning)
                meaning = re.sub(r"\s+(?:and|in|measured)\b.*$", "", meaning) if len(meaning) > 45 else meaning
                words = meaning.split()
                if words and words[0].lower() not in _STOP and len(meaning) > 2 and not re.search(r"[=+*/^]", meaning):
                    meanings[sym] = meaning[:60]
                    break
    return meanings


def analyse_formula(expr: str, context: str = "") -> dict:
    parts = split_formula(expr)
    data: dict = {"expression": expr.strip()}
    if not parts:
        data["symbols"] = [{"symbol": s, "meaning": "", "from_source": False} for s in symbols_in(expr)]
        return data
    lhs, rhs = parts
    data["lhs"], data["rhs"] = lhs, rhs
    syms = []
    for s in symbols_in(lhs) + symbols_in(rhs):
        if s not in syms:
            syms.append(s)
    meanings = find_symbol_meanings(syms, context)
    data["symbols"] = [{"symbol": s, "meaning": meanings.get(s, ""), "from_source": s in meanings} for s in syms]
    data["example"] = worked_example(lhs, rhs)
    return data


def _fmt(x: float) -> str:
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.4g}"


def worked_example(lhs: str, rhs: str, values: dict[str, float] | None = None) -> dict | None:
    """Substitute sample values into rhs and compute lhs. Returns None if not computable."""
    lhs_syms = symbols_in(lhs)
    if len(lhs_syms) != 1:
        return None
    rhs_syms = [s for s in symbols_in(rhs) if s not in lhs_syms]
    if not rhs_syms or len(rhs_syms) > 5:
        return None
    py = _tokens_to_python(rhs, set())
    result = None
    for sample in ([4, 2, 5, 3, 10], [2, 6, 1, 4, 3], [1, 5, 2, 8, 3]):
        vals = dict(values or {})
        for i, s in enumerate(rhs_syms):
            vals.setdefault(s, float(sample[i % len(sample)]))
        py_vals = {_GREEK.get(k, k): v for k, v in vals.items()}
        try:
            result = safe_eval(py, py_vals)
            break
        except FormulaError:
            if values:
                return None
            continue
    if result is None:
        return None
    sub = py
    # substitute longest names first, as whole words
    for name in sorted(py_vals, key=len, reverse=True):
        sub = re.sub(rf"(?<![A-Za-z_]){re.escape(name)}(?![A-Za-z_0-9])", f"({_fmt(py_vals[name])})", sub)
    sub = sub.replace("**", "^").replace("*", " × ").replace("sqrt", "√")
    sub = re.sub(r"(?<![A-Za-z])pi(?![A-Za-z])", "π", sub)
    sub = re.sub(r"\s+", " ", sub).strip()
    return {
        "given": {k: _fmt(v) for k, v in vals.items() if k in rhs_syms},
        "substituted": f"{lhs} = {sub}",
        "result": f"{lhs} = {_fmt(result)}",
        "value": result,
    }
