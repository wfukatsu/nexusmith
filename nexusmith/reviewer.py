"""Isolated numeric reviewer. No imports from the renderer or the case store."""

import base64
from fractions import Fraction
from io import BytesIO
import json
from math import ceil, isclose
import sys

from openpyxl import load_workbook


def check(ledger, workbook):
    rows = ledger["entries"]
    sheet = load_workbook(BytesIO(workbook), data_only=True, read_only=True)["Cost"]
    results = {}
    for ref, name, cached, unit, _, _ in list(sheet.values)[1:]:
        key = ref.split("@")[0]
        item = rows[key]
        if key in results or (ref, name, unit) != (item["ref"], item["label"], item["unit"]):
            return False
        if item["type"] in ("fact", "assumption"):
            value = Fraction(item["value"])
        else:
            inputs = [results[r.split("@")[0]] for r in item["basis_refs"]]
            left = inputs[0]
            right = inputs[-1]
            match item["op"]:
                case "multiply":
                    value = left * right
                case "divide":
                    value = left / right
                case "add":
                    value = left + right
                case "subtract":
                    value = left - right
                case "ceil":
                    value = Fraction(ceil(left))
                case "copy":
                    value = left
                case "le":
                    value = left <= right
                case "lt":
                    value = left < right
                case "ge":
                    value = left >= right
                case "gt":
                    value = left > right
                case "eq":
                    value = left == right
                case _:
                    return False
        if type(value) is bool:
            if cached is not value or item["exact"] is not value:
                return False
        elif Fraction(item["exact"]) != value or not isclose(cached, float(value), rel_tol=1e-14):
            return False
        results[key] = value
    if "selection" in ledger:
        # Recompute the minimum independently. A passing cap alone is insufficient.
        selection = ledger["selection"]
        options = selection["options"]
        criterion = rows["CR-001"]
        selected, ceiling = criterion["inputs"]
        if (
            selection["rule"] != "lowest_eligible"
            or criterion["op"] != "le"
            or len(options) != 3
            or len(set(options)) != 3
            or selection["selected"] != selected
            or selected not in options
            or ceiling in options
            or not results["CR-001"]
            or any(results[key] <= results[selected] for key in options if key != selected)
        ):
            return False
    decisions = [v for v in results.values() if type(v) is bool]
    return (
        bool(decisions)
        and ledger["verdict"] == ("pass" if all(decisions) else "fail")
        and results.keys() == rows.keys() - {"OPN-001", "REC-001"}
    )


if __name__ == "__main__":
    packet = json.load(sys.stdin)
    valid = check(packet["ledger"], base64.b64decode(packet["workbook"], validate=True))
    print("ok" if valid else "hold")
