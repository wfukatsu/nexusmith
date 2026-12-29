"""Plan editable executive graphics and reconcile their versioned bindings on refresh."""

import json
import re
from fractions import Fraction
from io import BytesIO
from itertools import pairwise

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE

from .brief import RATIO_UNITS, display, require
from .calculation_inputs import TAX

INK, PALE, WHITE, MINT = "102B40", "EDF5F4", "FFFFFF", "6DE0C8"


def width(text):
    return sum(1 if c.isascii() else 2 for c in text)


def amount(row):
    return Fraction(row["exact"])


def selected_strategy(spec, report, key):
    refs = report["strategy_comparison"]["options"][key.removeprefix("strategy.")]["refs"]
    return all(
        refs[axis] == report["rows"][metric]["ref"]
        for axis, metric in zip(("cost", "months", "availability"), spec["metrics"], strict=True)
    )


def _ranked_pair(report):
    """Do not single out one of several tied offers as the runner-up."""
    ranking = report.get("ranking", {})
    tiers = ranking.get("order", [])
    if len(tiers) >= 2 and len(tiers[0]) == len(tiers[1]) == 1:
        pair = tiers[1][0], tiers[0][0]
        if all(key in ranking["eligible"] for key in pair):
            return pair
    return None


def difference(report):
    """Return a signed difference and its operands in subtraction order."""
    rows = report["rows"]
    if report.get("ranking", {}).get("status", "current") != "current":
        return None
    if pair := _ranked_pair(report):
        left, right = pair
    else:
        tests = report["criteria"]
        selected = next((key for key, status in tests.items() if status == "fail"), next(iter(tests)))
        left, right = rows[selected]["inputs"]
    return _gap(rows, left, right)


def _gap(rows, left, right):
    a, b = rows[left], rows[right]
    if (a["unit"], a["tax"]) != (b["unit"], b["tax"]) or None in (a["exact"], b["exact"]):
        return None
    value = amount(a) - amount(b)
    # Rounding can hide either the gap itself or the distinction between the two figures.
    if value and (display(abs(value), a["unit"]).startswith(("0.00 ", "0.00%"))
                  or display(amount(a), a["unit"]) == display(amount(b), b["unit"])):
        return None
    return (left, right), display(value, a["unit"]), f"{a['label']} − {b['label']}", TAX[a["tax"]]


def criterion_gap(rows, key):
    """Compare each test with its own target, independent of offer ranking."""
    left, right = rows[key]["inputs"]
    gap = _gap(rows, left, right)
    if not gap:
        return "Unverified" if rows[key]["exact"] is None else "See comparison"
    a, b = rows[left], rows[right]
    if amount(a) == amount(b):
        return "At target"
    value = gap[1].removeprefix("-")
    if value == "1 units":
        value = "1 unit"
    if a["unit"] in RATIO_UNITS:
        value = value.removesuffix("%") + " pp"
    return value + (" above" if amount(a) > amount(b) else " below")


def _difference_labels(report, keys, value):
    """Show the selected offer first while keeping the subtraction bindings intact."""
    a, b = (report["rows"][key] for key in keys)
    gap = value.removeprefix("-")
    if a["unit"] in RATIO_UNITS:
        points = gap.removesuffix("%")
        gap = f"{points} percentage point" + ("" if points == "1.00" else "s")
    if keys == _ranked_pair(report):
        a, b = b, a
        headline = f"{a['label']} costs {gap} less"
        if width(headline) > 44:
            headline = f"{gap} less"
    elif amount(a) == amount(b):
        headline = "No difference"
    else:
        direction = "over" if amount(a) > amount(b) else "under"
        headline = f"{gap} {direction} target"
    lines = [f"{row['label']}   {row['display']}" for row in (a, b)]
    if max(map(width, lines)) > 46:
        return headline, f"{a['label']} vs. {b['label']}"
    return headline, "\n".join(lines)


def chart(rows, metrics):
    """Infer a time axis only for one labelled series with explicit, ordered years."""
    data = [rows[k] for k in metrics]
    if len(data) < 2 or any(row["exact"] is None or type(row["exact"]) is bool for row in data):
        return "values"
    if len({(row["unit"], row["tax"]) for row in data}) != 1:
        return "values"
    if any(amount(row) < 0 or row.get("op") == "subtract" for row in data):
        return "diverging"
    for row in data:
        if row.get("op") == "add" and set(row["inputs"]) == set(metrics) - {row["ref"].split("@")[0]}:
            return "composition"
    years = [re.fullmatch(r"(.*?)(?:FY\s*)?((?:19|20)\d{2})(\u5e74?)(.*)", row["label"]) for row in data]
    if all(years) and len({match.group(1, 3, 4) for match in years}) == 1:
        values = [int(match[2]) for match in years]
        if all(b == a + 1 for a, b in pairwise(values)):
            return "trend"
    return "comparison"


def threshold_position(rows, key):
    """Compare two nonnegative amounts on one zero-based axis without rounding them."""
    row = rows[key]
    actual, target = (rows[item] for item in row["inputs"])
    if (row["op"] not in ("lt", "le", "gt", "ge") or row["exact"] is None
            or (actual["unit"], actual["tax"]) != (target["unit"], target["tax"])
            or actual["exact"] is None or target["exact"] is None):
        return None
    value, limit = amount(actual), amount(target)
    if value < 0 or limit <= 0 or (value != limit and actual["display"] == target["display"]):
        return None
    scale = max(value, limit)
    return float(value / scale), float(limit / scale)


def illustrate(spec, report, section, content, prefix, box, label, accent, *,
               prior_design=False, overview=True):
    """Use native objects throughout. No embedded files, externally sourced icons or bitmaps."""
    if spec.get("profile") == "technical":
        return False
    rows = report["rows"]
    metrics = spec["metrics"]
    criteria = list(report["criteria"])
    basis = criteria + (metrics if report.get("comparison") else [])

    def mark(key, kind, sources, x, y, w, h, color, shape=MSO_SHAPE.RECTANGLE, text=None, size=14,
             steps=()):
        name = "flow" if key == "flow" else "visual." + prefix + key
        if text is None:
            obj = box(name, x, y, w, h, color, shape)
        else:
            obj = label(name, text, x, y, w, h, size, color, True)
        metadata = {
            "kind": kind,
            "source": "nexusmith native geometry",
            "rights": "Original shapes; no external assets",
            "basis": [{k: rows[i][k] for k in ("ref", "unit", "tax", "exact")} for i in sources],
        }
        if steps:
            metadata["flow_indices"] = list(steps)
        obj._element.nvSpPr.cNvPr.set("descr", json.dumps(metadata, sort_keys=True))

    if section == "Strategy comparison":
        options = report["strategy_comparison"]["options"]
        costs = {k: item["refs"]["cost"].split("@")[0] for k, item in options.items()}
        scale = max(amount(rows[k]) for k in costs.values())
        for i, (key, title, body) in enumerate(content):
            y = 2.12 + i * 1.51
            chosen = selected_strategy(spec, report, key)
            fg, emphasis = (WHITE, MINT) if chosen else (INK, accent)
            box(prefix + key + ".panel", .75, y, 11.82, 1.34, INK if chosen else PALE)
            label(key + ".title", title, 1.02, y+.06, 11.25, .41, 16 if width(title) <= 72 else 12, fg, True)
            label(key, body, 1.02, y+.48, 11.25, .43, 15 if width(body) <= 80 else 12, fg)
            cost = amount(rows[costs[key.removeprefix("strategy.")]])
            if cost:
                mark(key+".cost", "comparison", list(costs.values()), 1.02, y+1.01,
                     max(.000002, 11.25 * float(cost / scale)), .13, emphasis)
        return True

    if section == "Decision summary":
        primary, alternative = content
        if overview and not prior_design:
            # The counts summarize requirements, not the overall recommendation.
            states = list(report["criteria"].values())
            for i, (status, caption, tint) in enumerate((
                ("pass", "met", accent), ("fail", "missed", "AA3B21"), ("unknown", "open", "80530B"),
            )):
                count = states.count(status)
                x = 7.15 + i * 1.84
                color = tint if count else "586D78"
                mark("count-" + status, "criteria-count", criteria, x, .40, .06, .34, color)
                mark("label-" + status, "criteria-count", criteria, x+.13, .37, 1.63, .40,
                     color, text=f"{count} {caption}", size=13)
        box(prefix + "REC-001.panel", .75, 2.05, 7.05, 2.99, INK)
        label(primary[0] + ".title", primary[1], 1.06, 2.28, 6.38, .34, 14, MINT, True)
        size = 24 if width(primary[2]) <= 55 else 19 if width(primary[2]) <= 105 else 14
        label(primary[0], primary[2], 1.06, 2.69, 6.38, 2.10, size, WHITE, True)
        box(prefix + "alternative.panel", .75, 5.22, 11.82, 1.39, PALE)
        label(alternative[0] + ".title", alternative[1], 1.06, 5.42, 1.66, .94, 14, accent, True)
        label(alternative[0], alternative[2], 2.82, 5.38, 9.45, 1.03, 16 if width(alternative[2]) < 114 else 12)
        delta = difference(report)
        if overview and not prior_design and report["verdict"] == "unknown":
            # A favorable partial result is misleading when a prerequisite is missing.
            delta = None
        if delta:
            keys, value, _, tax = delta
            headline, caption = _difference_labels(report, keys, value)
            tint = "AA3B21" if not prior_design and report["verdict"] == "fail" else accent
            mark("difference", "difference", keys, 8.19, 2.28, 4.36, .82, tint, text=headline,
                 size=24 if width(headline) <= 18 else 18 if width(headline) <= 28 else 15)
            mark("operands", "difference", keys, 8.19, 3.17, 4.36, 1.03, INK, text=caption,
                 size=14 if max(map(width, caption.splitlines())) <= 36 else 11)
            if tax:
                mark("tax", "difference", keys, 8.19, 4.30, 4.36, .43, accent, text=tax)
        elif prior_design:
            mark("decision", "decision", basis, 9.32, 2.47, 1.9, 1.9, accent, MSO_SHAPE.DIAMOND)
        else:
            mark("decision", "decision", basis, 8.19, 2.57, 4.36, 1.5, accent,
                 text={"unknown": "Decision pending", "pass": "Criteria met",
                       "fail": "Criteria not met"}[report["verdict"]], size=24)
        return True

    if section == "Key estimates":
        kind = chart(rows, metrics)
        common = {rows[k]["tax"] for k in metrics}
        tax = TAX[next(iter(common))] if len(common) == 1 else ""
        if tax:
            mark("tax", kind, metrics, 10.8, .4, 1.85, .36, accent, text=tax, size=12)
        if kind != "values":
            scale = max(abs(amount(rows[k])) for k in metrics) or 1
        for i, (key, title, value) in enumerate(content):
            chosen = report.get("comparison") and report["verdict"] == "pass" and key == spec["comparison"]["selected"]
            fg, emphasis = (WHITE, MINT) if chosen else (INK, accent)
            if kind in ("values", "trend"):
                x = .75 + 4.0 * i
                box(prefix + key + ".panel", x, 2.11, 3.81, 4.38, INK if chosen else PALE)
                label(key + ".title", title, x+.22, 2.29, 3.38, 1.05, 15 if width(title) < 45 else 12, fg, True)
                mark(key + ".ref", kind, [key], x+.22, 5.94, 3.39, .36, fg,
                     text="  ".join(filter(None, [rows[key]["ref"], TAX[rows[key]["tax"]]])), size=11)
                if kind == "trend":
                    height = float(amount(rows[key]) / scale) * 1.55
                    if height > 0:
                        mark(key, kind, metrics, x+.22, 5.85-height, 3.37, height, emphasis)
                else:
                    # A separate scale for each metric keeps unlike units out of the same chart.
                    for test in criteria:
                        actual, limit = rows[test]["inputs"]
                        supported = ("lt", "le") if prior_design else ("lt", "le", "gt", "ge")
                        if (actual != key or rows[test]["op"] not in supported
                                or None in (rows[key]["exact"], rows[limit]["exact"])
                                or (not prior_design and rows[key]["unit"] != rows[limit]["unit"])
                                or amount(rows[key]) < 0 or amount(rows[limit]) <= 0):
                            continue
                        refs = [key, limit, test]
                        if not prior_design and report["criteria"][test] == "fail" and not chosen:
                            emphasis = "AA3B21"
                        factor = 3.32 / max(float(amount(rows[key])), float(amount(rows[limit])))
                        mark(key+".rail", "threshold", refs, x+.22, 4.55, 3.32, .20, "C5DBDA")
                        mark(key+".actual", "threshold", refs, x+.22, 4.55,
                             max(.000002, factor*float(amount(rows[key]))), .20, emphasis)
                        mark(key+".limit", "threshold", refs, x+.22+factor*float(amount(rows[limit])),
                             4.46, .033, .38, INK)
                        mark(key+".limit-label", "threshold", refs, x+.22, 5.02, 3.37, .58, fg,
                             text=rows[limit]["label"]+" · "+rows[limit]["display"], size=11)
                        break
                size = 26 if width(value) <= 13 else 20 if width(value) < 19 else 13
                label(key, value, x+.22, 3.37, 3.38, .75, size, MINT if chosen else INK, True)
                continue
            y = 2.1 + i * 1.51
            box(prefix + key + ".panel", .75, y, 11.82, 1.34, INK if chosen else PALE)
            label(key + ".title", title, 1.01, y+.08, 7.13, .68, 16 if width(title) < 49 else 13, fg, True)
            label(key, value, 8.36, y+.12, 4.00, 1.08, 21 if width(value) < 19 else 15, fg, True)
            left, extent = (4.54, 3.5) if kind == "diverging" else (1.04, 7)
            length = extent * float(amount(rows[key]) / scale)
            if kind == "diverging":
                mark(key+".zero", kind, metrics, left-.012, y+.765, .024, .426, fg)
            if kind == "composition" and rows[key].get("op") == "add" and length:
                start = left
                for part, color in zip(rows[key]["inputs"], (emphasis, "5196B1")):
                    component = extent * float(amount(rows[part]) / scale)
                    if component:
                        mark(key+"."+part, kind, metrics, start, y+.84, component, .26, color)
                    start += component
            else:
                mark(key, kind, metrics, min(left, left+length), y+.84, max(abs(length), .000002), .26,
                     "B55231" if length < 0 else emphasis)
        return True

    if section in ("Decision criteria", "Migration roadmap"):
        for i, (key, title, body) in enumerate(content):
            y = 2.1 + i * 1.51
            if section == "Decision criteria":
                if not prior_design:
                    color = {"pass": accent, "fail": "AA3B21", "unknown": "80530B"}[report["criteria"][key]]
                    box(prefix + key + ".panel", .75, y, 11.82, 1.34, PALE)
                    box(prefix + key + ".divider", 9.23, y+.22, .02, .9, "C3D8D8")
                    label(key+".title", title, 1, y+.07, 8.03, .45, 16 if width(title) < 55 else 13, INK, True)
                    label(key, body, 1, y+.53, 8.03, .73, 14 if width(body) < 88 else 11, INK)
                    text = criterion_gap(rows, key)
                    sources = [key, *rows[key]["inputs"]]
                    position = threshold_position(rows, key) if overview else None
                    mark(key, "decision", sources, 9.5, y+.1, 2.9, .76 if position else 1.14, color,
                         text=text, size=19 if width(text) <= 16 else 14 if width(text) <= 30 else 11)
                    if position:
                        actual, target = position
                        # Leave a margin at the right so the target tick remains legible.
                        mark(key+".scale", "decision-scale", sources, 9.5, y+1.0, 2.82, .12, "C5DBDA")
                        if actual:
                            mark(key+".value", "decision-scale", sources, 9.5, y+1.0,
                                 max(.000002, 2.82*actual), .12, color)
                        mark(key+".target", "decision-scale", sources, 9.5+2.82*target-.018,
                             y+.91, .036, .30, INK)
                    continue
                kind, source, shape = "decision", [key, *rows[key]["inputs"]], MSO_SHAPE.DIAMOND
                color = accent if report["criteria"][key] == "pass" else "B55231"
            else:
                kind, shape, color = "milestone", MSO_SHAPE.OVAL, accent
                source = [next(s["basis"] for s in spec["roadmap"] if "milestone." + s["id"] == key)]
            mark(key, kind, source, .91, y+.20, .85, .85, color, shape)
            label(key+".title", title, 2.08, y, 10.37, .56, 16, color, True)
            label(key, body, 2.08, y+.59, 10.37, .77, 18 if width(body) < 75 else 13, INK)
        return True

    if section == "Next steps":
        for i, (key, title, body) in enumerate(content[:2]):
            x = .75 + 6.3 * i
            box(prefix+key+".panel", x, 2.1, 5.52, 2.85, PALE if i else INK)
            label(key+".title", title, x+.24, 2.26, 5.04, .48, 14, accent if i else MINT, True)
            label(key, body, x+.24, 2.8, 5.04, 1.94, 16 if width(body) < 102 else 12, INK if i else WHITE)
        mark("response", "action", basis, 6.41, 3.28, .49, .48, accent, MSO_SHAPE.RIGHT_ARROW)
        key, title, body = content[2]
        label(key+".title", title, .75, 5.24, 11.82, .38, 14, accent, True)
        if prior_design:
            label(key, body, .75, 5.7, 11.82, .91, 19 if width(body) < 77 else 13, INK, True)
            return True
        steps = spec["flow"]
        stride = 12.22 / len(steps)
        for i, step in enumerate(steps):
            x = .75 + i * stride
            if i:
                mark(f"arrow-{i}", "link", [], x-.32, 6.06, .24, .26, accent,
                     MSO_SHAPE.RIGHT_ARROW, steps=(i-1, i))
            box(prefix+f"step-{i}.panel", x, 5.71, stride-.4, .99, PALE)
            size = 15 if width(step) < 10 * (stride-.6) else 12 if width(step) < 20 * (stride-.6) else 10
            mark(f"step-{i}" if i else "flow", "step", [], x+.11, 5.73, stride-.62, .95,
                 INK, text=step, size=size, steps=(i,))
        return True
    return False


def graphics(deck):
    items = {}
    for number, slide in enumerate(deck.slides, 1):
        for shape in slide.shapes:
            if shape.name.startswith("visual.") or (
                shape.name == "flow" and shape._element.nvSpPr.cNvPr.get("descr")
            ):
                require(shape.name not in items, "AMBIGUOUS_ELEMENT", shape.name)
                items[shape.name] = (number, shape)
    return items


def signature(item):
    page, shape = item
    native = shape._element.nvSpPr.cNvPr
    transform = shape._element.spPr.xfrm
    return (page, shape.text, native.get("descr"), native.get("hidden"),
            transform.get("flipH"), transform.get("flipV"), shape.left, shape.top,
            shape.width, shape.height, shape.rotation, shape.auto_shape_type if not shape.text else None,
            str(shape.fill.fore_color.rgb) if not shape.text else None)


def check_graphics(actual, reference):
    expected, found = graphics(reference), graphics(actual)
    require(expected.keys() == found.keys(), "VISUAL_MISMATCH", next(iter(expected.keys() ^ found.keys()), ""))
    for name, item in expected.items():
        require(signature(item) == signature(found[name]), "VISUAL_MISMATCH", name)
    return {name: shape.text for name, (_, shape) in expected.items() if shape.text}


def refresh_graphics(baseline, current, fresh):
    """Replace only changed data marks. Never overwrite manual changes to such marks."""
    before, live, after = [Presentation(BytesIO(data)) for data in (baseline, current, fresh)]
    old, now, new = map(graphics, [before, live, after])
    require(old.keys() == now.keys() == new.keys(), "FULL_REBUILD_REQUIRED", "visuals")
    changed = []
    for key, target in new.items():
        if signature(target) == signature(old[key]):
            continue
        require(signature(now[key]) in (signature(old[key]), signature(target)), "MERGE_REQUIRED", key,
                status="conflict")
        changed.append(key)
        element = now[key][1]._element
        element.getparent().replace(element, target[1]._element)
    if not changed:
        return current, []
    output = BytesIO()
    live.save(output)
    return output.getvalue(), changed
