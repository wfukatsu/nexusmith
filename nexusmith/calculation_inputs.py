"""Required numeric disclosures, determined from the decision graph before rendering."""

from decimal import Decimal
from html import escape

from .brief import RATIO_UNITS

SECTION = "Calculation inputs"
HEADINGS = ("Evidence ID", "Input", "Value", "Basis")
TAX = {None: "", "including": "Including tax", "excluding": "Excluding tax"}


def required_inputs(spec, report):
    """Map every reachable leaf to the versioned metrics and tests that use it."""
    required = {}
    roots = [*spec["metrics"], *report["criteria"], *(s["basis"] for s in spec.get("roadmap", []))]
    for root in dict.fromkeys(roots):
        pending, seen = [root], set()
        while pending:
            key = pending.pop()
            if key in seen:
                continue
            seen.add(key)
            node = spec["nodes"][key]
            if "inputs" in node:
                pending.extend(node["inputs"])
            else:
                required.setdefault(key, []).append(report["rows"][root]["ref"])
    return {key: required[key] for key in sorted(required)}


def input_value(row):
    """Keep extra input precision when the usual two-decimal display would lose it."""
    value = row["display"]
    if row["value"] is not None:
        amount = Decimal(row["value"])
        percent = row["unit"] in RATIO_UNITS
        if percent:
            amount *= 100
        if amount != round(amount, 2):
            number = format(amount, ",f").rstrip("0")
            value = number + ("%" if percent else " " + row["unit"])
    tax = TAX[row["tax"]]
    return f"{value} ({tax})" if tax else value


def input_fields(row):
    return (
        row["ref"],
        f"{row['type'].capitalize()} · {row['label']}",
        input_value(row),
        row["source"],
    )


def markdown_cell(text):
    """Keep table delimiters, inline markup and HTML in source text literal."""
    text = escape(text, quote=False).replace("|", "&#124;")
    for char in ("\\", "\x60", "*", "_", "[", "]", "~"):
        text = text.replace(char, "\\" + char)
    return text
