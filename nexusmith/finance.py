"""Compile explicit year-end cash flows into native, independently checkable formulas."""

from pathlib import Path

from .brief import compute, decode, numeric, phrase, require
from .discovery import save


def scenario(data, name, inputs):
    currency = data["currency"]
    tax = data["tax"]
    require(currency.isascii() and currency.isalpha() and currency.isupper() and len(currency) == 3)
    require(tax in ("including", "excluding"), "TAX_MISMATCH")
    require(phrase(name, 24) and inputs.keys() == {"investment", "discount", "years", "source"})
    require(isinstance(inputs["years"], list) and 1 <= len(inputs["years"]) <= 20)
    nodes = {}

    def leaf(label, value, ratio=False, source=None):
        key = f"AS-{len(nodes) + 1:03}"
        amount = numeric(value, key)
        if amount is not None:
            require(amount >= 0, "INVALID_CASH_FLOW", key)
        nodes[key] = {
            "label": label,
            "unit": "ratio" if ratio else currency,
            "tax": None if ratio else tax,
            "source": source or inputs["source"],
            "value": value,
        }
        return key

    def formula(label, op, left, right, ratio=False):
        key = f"CALC-{len(nodes) + 1:03}"
        nodes[key] = {"label": label, "unit": "ratio" if ratio else currency, "op": op, "inputs": [left, right]}
        return key

    upfront = leaf("Initial investment", inputs["investment"])
    rate = leaf("Annual discount rate", inputs["discount"], True)
    one = leaf("Unit factor", "1", True, "Discount factor convention")
    zero = leaf("NPV floor", "0", False, "Recover the cost of capital")
    factor = formula("Annual factor", "add", one, rate, True)
    divisor = one
    cost = upfront
    net = formula("Initial cash flow", "subtract", zero, upfront)
    present = net
    for year, item in enumerate(inputs["years"], 1):
        require(item.keys() == {"cost", "benefit"}, "INVALID_CASH_FLOW")
        expense = leaf(f"Y{year} operating cost", item["cost"])
        benefit = leaf(f"Y{year} gross benefit", item["benefit"])
        divisor = formula(f"Y{year} discount factor", "multiply", divisor, factor, True)
        delta = formula(f"Y{year} net cash flow", "subtract", benefit, expense)
        net = formula(f"Y{year} cumulative net", "add", net, delta)
        cost = formula(f"Y{year} cumulative cost", "add", cost, expense)
        pv = formula(f"Y{year} present value", "divide", delta, divisor)
        present = formula(f"Y{year} cumulative NPV", "add", present, pv)
    roi = formula("ROI on total cost", "divide", net, cost, True)
    nodes[cost]["label"] = "TCO"
    nodes[present]["label"] = "NPV"
    nodes["CR-001"] = {"label": "Nonnegative NPV", "op": "ge", "unit": "verdict", "inputs": [present, zero]}
    return dict(
        title="Investment / " + name[:23],
        question="Is discounted value nonnegative?",
        owner=data["owner"],
        alternative="Keep the current operating model and compare equivalent cash flows.",
        challenge="Year-end timing, cost growth and unverified benefits can change the conclusion.",
        flow=["Invest", "Operate", "Realize benefits"],
        topics=["finance", "strategy"],
        metrics=[cost, roi, present],
        nodes=nodes,
        next="Compare sensitivity scenarios before deciding.",
        **{
            "pass": "NPV meets the floor. Validate delivery risks before committing.",
            "fail": "Reconsider the investment. Discounted benefits do not cover the costs.",
        },
    )


def finance(args):
    data = decode(args.input.read_bytes())
    require(data.keys() == {"currency", "tax", "owner", "scenarios"} and 1 <= len(data["scenarios"]) <= 20)
    require(len({len(x["years"]) for x in data["scenarios"].values()}) == 1, "PERIOD_MISMATCH")
    outputs = {}
    for i, (name, inputs) in enumerate(data["scenarios"].items(), 1):
        spec = scenario(data, name, inputs)
        report = compute(spec)
        outputs[f"scenario-{i}.json"] = (
            spec,
            {
                "name": name,
                "verdict": report["verdict"],
                "metrics": [report["rows"][key]["display"] for key in spec["metrics"]],
            },
        )
    args.out.mkdir(mode=0o700, exist_ok=False)
    for file, (brief, _) in outputs.items():
        save(args.out, file, brief)
    rows = {k: v[1] for k, v in outputs.items()}
    save(args.out, "sensitivity.json", rows)
    return {
        "status": "needs_input" if any(r["verdict"] == "unknown" for r in rows.values()) else "ok", "result": rows
    }


def configure(commands):
    p = commands.add_parser("finance", help="Generate comparable TCO, ROI and NPV briefs")
    p.add_argument("input", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(handler=finance)
