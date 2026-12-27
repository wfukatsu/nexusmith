"""Prepare and reconcile a private comparison from the fixed modernization trials, offline."""

import argparse
import json
import secrets
from pathlib import Path

from jsonschema import Draft202012Validator

from nexusmith.brief import ROOT, decode, digest, encoded, phrase, require
from nexusmith.discovery import save
from nexusmith.evaluation import costs, estimate_summary, invoices, read_estimates
from nexusmith.review_forms import write_page
from nexusmith.workspace import read_local
from tests.modernization_live import EXPECTED, INSTRUCTIONS, PIN, schema

HOSTS = {
    "solo": "codex",
    "finance": "claude",
    "migration": "codex",
    "synthesis": "codex",
}
GROUPS = {"solo": ("solo",), "synthesis": ("finance", "migration", "synthesis")}
FIELDS = ("major_omissions", "human_seconds", "rework_seconds")


def capture(source):
    fixture = decode((ROOT / "examples/modernization.json").read_bytes())
    require(digest(fixture) == PIN, "UNREVIEWED_FIXTURE")
    validator = Draft202012Validator(schema())
    keys, answers = {}, {}
    for role, host in HOSTS.items():
        record = decode(read_local(source, role + ".json"))
        require(
            isinstance(record, dict)
            and record.get("role") == role
            and record.get("host") == host
            and record.get("fixture") == PIN
            and "error" not in record,
            "INCOMPLETE_TRIAL",
            role,
        )
        answer = decode(read_local(source, role + "-private.json"))
        require(validator.is_valid(answer), "INVALID_TRIAL", role)
        # Recompute checks. A changed answer cannot inherit a successful result.
        facts = set(answer["facts"])
        require(
            all(encoded(answer[k]) == encoded(value) for k, value in EXPECTED.items())
            and {"F-015", "AS-028"} <= facts <= fixture["facts"].keys(),
            "TRIAL_MISMATCH",
            role,
        )
        keys[role] = digest([record, answer])
        answers[role] = answer
    return keys, answers


def timed_page(path, target, rows):
    fixture = decode((ROOT / "examples/modernization.json").read_bytes())
    require(digest(fixture) == PIN, "UNREVIEWED_FIXTURE")
    write_page(
        path,
        "Modernization · blind comparison",
        """
<p>Fictional exercise. Review each answer against the same case. No data is sent or saved automatically.</p>
<details><summary>Task and original case</summary><p id="task"></p><p id="fixture"></p></details>
<article><section>
<nav><button id="showA">Answer A</button><button id="showB">Answer B</button></nav>
<h2 id="title"></h2><p id="assessment"></p><p id="facts"></p>
</section><aside>
<h2>Optional timer</h2>
<nav><button id="work">Review</button><button id="fix">Rework</button><button id="pause">Pause</button></nav>
<p id="clock" role="timer"></p>
<button id="transfer">Use measured seconds</button>
<p>Switching answers or hiding the page pauses timing. Exclude waiting. Active time includes rework.
Check rounded seconds before exporting. Leave unknown values blank. Enter zero only if confirmed.</p>
<label>Major omissions that could change the decision<input id="major_omissions" type="number" min="0"></label>
<label>Active seconds<input id="human_seconds" type="number" min="0"></label>
<label>Of which rework seconds<input id="rework_seconds" type="number" min="0"></label>
</aside></article>
<label>Reviewer<input id="reviewer" maxlength="100" autocomplete="off"></label>
<button id="download">Download both observations</button>
<p>Download before closing. Unsaved entries and timers will be lost.</p>
""",
        {"target": target, "answers": rows, "task": INSTRUCTIONS, "fixture": fixture},
        r"""
const fields = ["major_omissions","human_seconds","rework_seconds"];
const observations = {A:{}, B:{}};
const timers = {A:{work:0,fix:0}, B:{work:0,fix:0}};
let alias = "A", mode = null, since = 0;
byId("task").textContent = data.task.trim();
byId("fixture").textContent = JSON.stringify(data.fixture,null,2);
function seconds() {
  const now = performance.now();
  const ms = id => timers[alias][id] + (mode === id ? now - since : 0);
  return [Math.round((ms("work")+ms("fix"))/1000), Math.round(ms("fix")/1000)];
}
function tick() {
  const [active, fix] = seconds();
  byId("clock").textContent = (mode || "Paused") + " · Active " + active + "s · Rework " + fix + "s";
}
function change(next) {
  const now = performance.now();
  if (mode) timers[alias][mode] += now - since;
  mode = next;
  since = now;
  for (const id of ["work","fix"]) byId(id).disabled = mode === id;
  byId("pause").disabled = !mode;
  byId("transfer").disabled = !!mode || !(timers[alias].work + timers[alias].fix);
  tick();
}
function record() {
  for (const id of fields) {
    const el = byId(id);
    if (!el.reportValidity() || (el.value && !Number.isSafeInteger(el.valueAsNumber))) {
      message("Use non-negative whole numbers or leave blank.");
      return false;
    }
    observations[alias][id] = el.value === "" ? null : el.valueAsNumber;
  }
  const row = observations[alias];
  if (row.human_seconds !== null && row.rework_seconds > row.human_seconds) {
    message("Rework exceeds active time.");
    return false;
  }
  return true;
}
function show(next) {
  alias = next;
  change(null);
  message("");
  for (const key of ["A","B"]) byId("show"+key).disabled = key === alias;
  const {assessment,...facts} = data.answers[alias];
  byId("title").textContent = "Answer " + alias;
  byId("assessment").textContent = assessment;
  byId("facts").textContent = Object.entries(facts).map(([k,v]) => k+" · "+v).join("\n");
  for (const id of fields) byId(id).value = observations[alias][id] ?? "";
}
for (const key of ["A","B"]) byId("show"+key).onclick = () => {
  change(null);
  if (record()) show(key);
};
for (const key of ["work","fix"]) byId(key).onclick = () => {
  message("Pause and use measured seconds to update the entries, or enter both times manually.");
  change(key);
};
byId("pause").onclick = () => change(null);
document.addEventListener("visibilitychange", () => { if (document.hidden) change(null); });
byId("transfer").onclick = () => {
  const [active,fix] = seconds();
  byId("human_seconds").value = active;
  byId("rework_seconds").value = timers[alias].fix ? fix : "";
  message("Confirm both times. Enter zero if you verified there was no rework.");
};
byId("download").onclick = () => {
  if (mode) return message("Pause the timer and check both times first.");
  if (!record()) return;
  const reviewer = byId("reviewer").value.trim();
  if (!reviewer) return message("Enter a reviewer.");
  save("observations.json", {target:data.target, reviewer, observations});
};
for (const row of Object.values(observations)) for (const id of fields) row[id] = null;
show("A");
setInterval(tick,250);
""",
    )


def prepare(source, output):
    keys, answers = capture(source)
    order = list(GROUPS)
    secrets.SystemRandom().shuffle(order)
    rows = {alias: answers[role] for alias, role in zip(("A", "B"), order, strict=True)}
    binding = {"trials": keys, "order": order}
    target = digest(binding)
    output.mkdir(mode=0o700)
    save(output, "binding.json", binding)
    save(output, "answers.json", {"target": target, "answers": rows})
    save(
        output,
        "review.json",
        {
            "target": target,
            "reviewer": None,
            "observations": {alias: dict.fromkeys(FIELDS) for alias in rows},
        },
    )
    save(
        output,
        "bills-template.json",
        {key: {"source": None, "yen": None} for key in keys.values()},
    )
    timed_page(output / "review.html", target, rows)


def summarize(source, packet, bills=(), *, review_file=None, estimates_file=None):
    keys, answers = capture(source)
    binding = decode(read_local(packet, "binding.json"))
    require(
        isinstance(binding, dict)
        and binding.get("trials") == keys
        and binding.get("order") in (list(GROUPS), list(reversed(GROUPS))),
        "STALE_COMPARISON",
    )
    order = dict(zip(("A", "B"), binding["order"], strict=True))
    target = digest(binding)
    expected = {
        "target": target,
        "answers": {alias: answers[role] for alias, role in order.items()},
    }
    require(
        encoded(decode(read_local(packet, "answers.json"))) == encoded(expected),
        "STALE_COMPARISON",
    )
    review_file = review_file or packet / "review.json"
    review = decode(read_local(review_file.parent, review_file.name))
    require(
        isinstance(review, dict)
        and set(review) == {"target", "reviewer", "observations"}
        and review["target"] == target
        and isinstance(review["observations"], dict)
        and review["observations"].keys() == order.keys(),
        "STALE_REVIEW",
    )
    charges = invoices(bills)
    require(set(charges) <= set(keys.values()), "UNKNOWN_ATTEMPT")
    estimates = read_estimates(estimates_file, set(keys.values()))
    result = {}
    for alias, role in order.items():
        values = review["observations"][alias]
        require(
            isinstance(values, dict)
            and values.keys() == set(FIELDS)
            and all(x is None or (type(x) is int and x >= 0) for x in values.values()),
            "INVALID_OBSERVATION",
        )
        if any(x is not None for x in values.values()):
            require(phrase(review["reviewer"]), "REVIEWER_REQUIRED")
        if values["rework_seconds"] is not None and values["human_seconds"] is not None:
            require(
                values["rework_seconds"] <= values["human_seconds"], "INVALID_REWORK"
            )
        attempts = {keys[member] for member in GROUPS[role]}
        billing = costs(attempts, charges)
        recorded = None not in values.values() and not billing["missing_invoices"]
        result["lead_only" if role == "solo" else "specialists"] = {
            **values,
            **billing,
            **estimate_summary(attempts, estimates),
            "coverage": "recorded" if recorded else "incomplete",
        }
    return {"fictional": True, "delivery": False, "comparison": result}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("trials", type=Path)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path)
    action.add_argument("--check", type=Path)
    cli.add_argument("--bills", type=Path, action="append")
    cli.add_argument("--estimates", type=Path, help="Separate API cost scenario for the recorded trials")
    cli.add_argument("--review", type=Path, help="Private observations downloaded from the comparison page")
    args = cli.parse_args()
    if args.out:
        require(not args.bills, "UNEXPECTED_BILL")
        require(not args.estimates, "UNEXPECTED_ESTIMATE")
        require(not args.review, "UNEXPECTED_REVIEW")
        prepare(args.trials, args.out)
    else:
        result = summarize(args.trials, args.check, args.bills, review_file=args.review, estimates_file=args.estimates)
        print(json.dumps(result, indent=2))
