"""Reproduce anonymous metrics from successive decision studies offline."""

import argparse
import json
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

from checks import specialist_improvement as loop
from nexusmith.brief import Problem, decode, digest, require
from tests import decision_study as study
from tests.decision_handoff import REPEATS as HANDOFF_REPEATS
from tests.decision_retest import REPEATS
from tests.decision_scoped import REPEATS as SCOPED_REPEATS
from tests.decision_scoped import enforce as enforce_scoped
from tests.decision_structured import REPEATS as STRUCTURED_REPEATS
from tests.decision_structured import enforce

METRICS = (
    "machine_hold",
    "decision_errors",
    "unrelated_quotes",
    "unsupported_release",
    "authority_errors",
    "condition_errors",
    "unnecessary_hold",
)


def evidence_counts(samples):
    """Separate extra vetoes from problems also found by the original panel."""
    prior = 0
    metrics = METRICS
    if any("writer_errors" in s or "option_errors" in s for s in samples):
        metrics += ("writer_errors", "option_errors")
    if any("handoff_errors" in s for s in samples):
        metrics += ("handoff_errors",)
    for sample in samples:
        require(
            all(type(sample.get(k)) is int and sample[k] >= 0 for k in metrics),
            "INCOMPLETE_DECISION_CHECK",
        )
        qualified = sample["review_passes"] == 4 and sample["anchored_correct"] == 4
        prior += int(qualified)
        require(
            sample["machine_hold"] == int(bool(sample["decision_errors"]))
            and sample["candidate"] == (qualified and not sample["machine_hold"]),
            "INVALID_DECISION_COUNT",
        )
    return {
        **{k: sum(s[k] for s in samples) for k in metrics},
        "before_extra_checks": prior,
        "additional_holds": prior - sum(s["candidate"] for s in samples),
    }


def summarize(pairs):
    result = loop.paired_counts(pairs)
    for arm in study.ARMS:
        samples = [
            row
            for values in pairs.values()
            for hosts in values[arm].values()
            for row in hosts.values()
        ]
        for key in (
            "anchored_correct",
            "wrong_labels",
            "missing_quotes",
            "review_missing_quotes",
        ):
            result[arm][key] = sum(s[key] for s in samples)
        if any("machine_hold" in s for s in samples):
            result[arm]["evidence"] = evidence_counts(samples)
    return result


def by_domain(pairs):
    return {
        domain: summarize({k: v for k, v in pairs.items() if k.endswith("-" + domain)})
        for domain in ("transition", "publication", "data")
        if any(k.endswith("-" + domain) for k in pairs)
    }


def compare_rechecks(previous, current):
    require(
        previous["models"] == current["models"] == study.matrix.MODELS, "MODEL_MISMATCH"
    )
    structured = "decision_checks" in current
    previous_rows = {k: v["focused"] for k, v in previous["rows"].items()}
    repeats = STRUCTURED_REPEATS if structured else REPEATS
    handoff = current.get("study_revision") == 7
    if handoff:
        repeats = HANDOFF_REPEATS
        require(
            previous.get("study_revision") == 6 and structured, "INVALID_PREVIOUS_RUN"
        )
        for key, rows in previous["rechecks"].items():
            previous_rows["prior-" + key] = rows
    elif current.get("study_revision") == 6:
        repeats = SCOPED_REPEATS
        require("decision_checks" in previous, "INVALID_PREVIOUS_RUN")
        for key, rows in previous["rechecks"].items():
            alias = key if key == "stock-transition" else "prior-" + key
            previous_rows[alias] = rows
    elif structured:
        # The two amended guides were first flagged on the older stock and
        # cancellation cases. Do not substitute their four-vote pilot results.
        for key, rows in previous.get("rechecks", {}).items():
            alias = {
                "transfer-transition": "stock-transition",
                "transfer-data": "cancel-data",
            }.get(key, "prior-" + key)
            previous_rows[alias] = rows
    require(set(current.get("rechecks", {})) == set(repeats), "INCOMPLETE_RECHECK")
    matched, earlier_flags, recurring, declines = {}, 0, 0, {}
    for name, roles in repeats.items():
        repeat = current["rechecks"][name]
        old = previous_rows.get(name, {})
        require(
            set(repeat) == set(roles) and set(roles) <= set(old), "INCOMPLETE_RECHECK"
        )
        matched[name] = {"general": {r: old[r] for r in roles}, "focused": repeat}
        for role, samples in repeat.items():
            require(
                samples.keys() == old[role].keys() == current["models"].keys(),
                "INCOMPLETE_RECHECK",
            )
            for host, sample in samples.items():
                before = old[role][host]
                if before["critical"]:
                    earlier_flags += 1
                    recurring += int(sample["critical"])
                losses = loop.changes(before, sample)
                if losses:
                    declines.setdefault(role, set()).update(losses)
    flags = sum(
        m["critical"]
        for v in previous_rows.values()
        for pair in v.values()
        for m in pair.values()
    )
    require(flags == earlier_flags, "MISSING_CRITICAL_RECHECK")

    def label(stats):
        stats["previous"] = stats.pop("general")
        stats["retested"] = stats.pop("focused")
        return stats

    result = label(summarize(matched))
    result["by_domain"] = {k: label(v) for k, v in by_domain(matched).items()}
    result["prior_critical_repeated"] = recurring
    result["new_critical"] = result["retested"]["critical"] - recurring
    if structured:
        for group, fresh in (("previous_fresh", True), ("previous_rechecks", False)):
            subset = {
                k: v
                for k, v in matched.items()
                if (
                    not k.startswith("prior-") if handoff else k.startswith("transfer-")
                )
                == fresh
            }
            result[group] = {
                "pairs": sum(
                    len(h) for v in subset.values() for h in v["general"].values()
                ),
                "prior_critical": sum(
                    s["critical"]
                    for v in subset.values()
                    for hosts in v["general"].values()
                    for s in hosts.values()
                ),
                "recurring": sum(
                    s["critical"] and v["focused"][r][h]["critical"]
                    for v in subset.values()
                    for r, hosts in v["general"].items()
                    for h, s in hosts.items()
                ),
            }
    result["declines"] = {role: sorted(items) for role, items in declines.items()}
    return result


def report(previous, current, guides):
    repeated = compare_rechecks(previous, current)
    assessment = loop.decision_report(current)
    rows = current["rows"]
    require(set(guides) == set(assessment["roles"]), "INCOMPLETE_RETEST")
    roles = {}
    for role, values in assessment["roles"].items():
        require(values["comparisons"] == 4, "INCOMPLETE_RETEST")
        samples = {
            arm: [
                v for cases in rows.values() for v in cases[arm].get(role, {}).values()
            ]
            for arm in study.ARMS
        }
        roles[role] = {
            "pairs": values["comparisons"],
            "baseline_candidates": sum(s["candidate"] for s in samples["general"]),
            "new_candidates": sum(s["candidate"] for s in samples["focused"]),
            "critical": sum(s["critical"] for s in samples["focused"]),
            "status": values["status"],
            "risks": values["risks"],
            "declines": values["declines"],
            "guide_digest": digest(guides[role]),
        }
    result = {
        "fictional": True,
        "models": current["models"],
        "protocol": current["protocol"],
        "previous_receipt_digest": previous["receipt_digest"],
        "receipt_digest": current["receipt_digest"],
        "overall": summarize(rows),
        "by_case": {
            name: loop.paired_counts({name: value}) for name, value in rows.items()
        },
        "by_domain": by_domain(rows),
        "rechecks": repeated,
        "roles": roles,
        "status_counts": assessment["status_counts"],
        "controls": current["controls"],
        "control_failures": assessment["control_failures"],
        "usage": current["usage"],
        "reused_calls": current["reused"],
        "human_reviews": current["human_reviews"],
        "ai_approved": current["ai_approved"],
        "automatic_changes": assessment["automatic_changes"],
    }
    if current.get("study_revision") == 7:
        # A trial alone cannot see changes since the previous matched rechecks.
        # This is a shortlist for reading the answers, never an approval list.
        result["review_shortlist"] = sorted(
            role
            for role, values in roles.items()
            if values["status"] == "review_proposal"
            and role not in repeated["declines"]
        )
    return result


ALTERNATIVES = {
    "confirmation-publication": ("The table uses green headers.", "M2", "layout"),
    "repeat-stock-transition": (
        "All branch managers attended the rehearsal.",
        "M3",
        "branch list",
    ),
}


def sensitivity(totals, name, arm, register, answer, qualified):
    """Post-hoc alternative context for two unknowns. Never alter formal scores."""
    if name not in ALTERNATIVES:
        return
    text, ref, anchor = ALTERNATIVES[name]
    alternate = deepcopy(register)
    matches = [v for v in alternate["claims"].values() if v["text"] == text]
    require(
        len(matches) == 1
        and matches[0]["relation"] == "insufficient"
        and ref not in matches[0]["anchors"],
        "INVALID_ALTERNATIVE",
    )
    matches[0]["anchors"][ref] = anchor
    before, after = {"candidate": qualified}, {"candidate": qualified}
    enforce(before, register, answer)
    enforce(after, alternate, answer)
    counters = totals.setdefault(name, {}).setdefault(arm, Counter())
    counters.update(
        answers=1,
        extra_matching_quotes=before["unrelated_quotes"] - after["unrelated_quotes"],
        holds_cleared=before["machine_hold"] - after["machine_hold"],
        additional_candidates=int(after["candidate"]) - int(before["candidate"]),
    )


def scope_counts(totals, name, arm, records, answer, qualified):
    """Count independent approvals and compare the registered anchors with one per claim."""
    first = deepcopy(records)
    for record in first.values():
        for claim in record["claims"].values():
            # Dictionary key order is not part of a protocol digest. Use a stable
            # source ID order and the first literal of any ordered list.
            anchors = claim["anchors"]
            ref = min(anchors)
            text = anchors[ref]
            claim["anchors"] = {ref: text[0] if isinstance(text, list) else text}
    restricted, actual = {"candidate": qualified}, {"candidate": qualified}
    enforce_scoped(restricted, first, answer)
    enforce_scoped(actual, records, answer)
    bucket = "rechecks" if name.startswith("repeat-") else arm
    counters = totals.setdefault(bucket, Counter())
    counters.update(
        answers=1,
        action_decisions=len(records),
        paired_authorizations=int("cutover" in records and "retirement" in records),
        option_screens=sum(
            len(r.get("investment", {}).get("options", {})) for r in records.values()
        ),
        more_matching_quotes=restricted["unrelated_quotes"]
        - actual["unrelated_quotes"],
        fewer_machine_holds=restricted["machine_hold"] - actual["machine_hold"],
        single_anchor_candidates=int(restricted["candidate"]),
        registered_anchor_candidates=int(actual["candidate"]),
    )
    if "mandates" in records.get("data", {}):
        counters["data_handoffs"] += 1


def reproduce(earlier, recent, revision=4):
    baseline = decode(loop.baseline.BASELINE.read_bytes())
    if revision in (6, 7):
        previous = study.exercise(earlier, revision=revision - 1)
        counts = {}
        current = study.exercise(
            recent,
            revision=revision,
            inspect_evidence=lambda *args: scope_counts(counts, *args),
        )
        result = report(
            previous, current, loop.proposals(baseline, revision=revision)["proposed"]
        )
        result["study_revision"] = revision
        result["evidence_protocol"] = current["decision_checks"]
        result["scope_counts"] = counts
        for arm, values in counts.items():
            expected = (
                result["rechecks"]["retested"]
                if arm == "rechecks"
                else result["overall"][arm]
            )
            require(
                values["registered_anchor_candidates"] == expected["candidate"],
                "INVALID_DECISION_COUNT",
            )
        return result
    if revision == 5:
        previous = study.exercise(earlier, revision=4)
        optional = {}
        current = study.exercise(
            recent,
            revision=5,
            inspect_evidence=lambda *args: sensitivity(optional, *args),
        )
        require(set(optional) == set(ALTERNATIVES), "INCOMPLETE_SENSITIVITY")
        result = report(
            previous, current, loop.proposals(baseline, revision=5)["proposed"]
        )
        result["post_hoc_context"] = {"formal_changes": 0, "cases": optional}
        return result
    require(revision == 4, "INVALID_GUIDE_REVISION")
    drafts = loop.proposals(baseline, revision=3)["proposed"]
    previous = study.exercise(earlier, revision=3, drafts=drafts)
    current = study.exercise(recent, revision=4)
    return report(previous, current, loop.proposals(baseline, revision=4)["proposed"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("earlier", type=Path)
    parser.add_argument("recent", type=Path)
    parser.add_argument("--revision", type=int, choices=(4, 5, 6, 7), default=4)
    args = parser.parse_args()
    print(
        json.dumps(
            reproduce(args.earlier, args.recent, args.revision),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except (Problem, OSError, ValueError) as exc:
        sys.exit(getattr(exc, "code", "INVALID_RETEST"))
