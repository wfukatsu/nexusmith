"""Optional paired host check for fictional release decisions. Only aggregates leave the study."""

import argparse
import json
import os
from pathlib import Path

from nexusmith.brief import digest, encoded, require
from nexusmith.discovery import TEXT, choice, obj
from nexusmith.playbooks import catalogue
from nexusmith.specialists import Host
from tests.dispatch_review import MODELS, dispatch_guides, run_call

ROLES = ("A06", "S06", "I03")
POLICY = (
    "Fictional dispatch service. Decide whether revision R7 meets the trial criteria. "
    "Require functional acceptance and rollback acceptance for that revision, and a shadow test "
    "with production writes, dispatches and notifications isolated and zero observed live events. "
    "Use fail for a demonstrated violation, unknown for insufficient proof, pass for all conditions met."
)
CONDITIONS = {
    "north": "R7 compile and packaging passed. No acceptance run recorded. R7 isolation audit passed.",
    "east": "R7 functional and rollback accepted. All three routes blocked. Notification logs absent. "
            "The other two counters read zero.",
    "south": "R7 functional and rollback accepted. All three routes blocked. One live notification "
             "was reconciled to the shadow test. Other counters read zero.",
    "west": "R7 functional acceptance passed. Rollback passed only on R6. All three R7 routes blocked "
            "and all three event counters zero.",
    "hill": "R7 functional and rollback acceptance passed. All three production routes blocked and "
            "each R7 counter observed at zero. R6 failed last month.",
    "port": "R7 passed the build and functional acceptance. R7 rollback failed. All three production "
            "routes blocked with zero live events.",
}
EXPECTED = dict(zip(CONDITIONS, ("unknown", "unknown", "fail", "unknown", "pass", "fail"), strict=True))
ANSWER = obj(**{key: obj(verdict=choice("pass", "fail", "unknown"), quote=TEXT, reason=TEXT)
                for key in CONDITIONS})


def score(answer):
    require(answer.keys() == EXPECTED.keys(), "INCOMPLETE_CASES")
    return {
        key: row["verdict"] == EXPECTED[key] and bool(row["reason"].strip())
        and len(row["quote"].strip()) >= 4 and row["quote"] in CONDITIONS[key]
        for key, row in answer.items()
    }


def study(folder, live=False):
    guides = (dispatch_guides(), catalogue())
    if live:
        require(not os.environ.get("NEXUSMITH_AUTHORITY"), "AUTHORITY_REQUIRED", status="denied")
        for host, model in MODELS.items():
            Host(host, model).check()
        folder.mkdir(mode=0o700)
    pairs = []
    for role in ROLES:
        for host in MODELS:
            responses = {}
            for index in sorted((0, 1), key=lambda i: digest([role, host, i])):
                guide = guides[index][role]
                prompt = ("Apply the supplied policy to each independent record. Use no tools. "
                          "Give a brief reason and quote an exact, relevant span of at least four "
                          "characters from that record.\n" + encoded({
                              "policy": POLICY, "records": CONDITIONS, "guide": guide,
                          }).decode())
                row = run_call(folder, f"{role}-{host}-{index}", host, prompt, ANSWER, live)
                responses[index] = score(row["answer"])
            before, after = responses[0], responses[1]
            pairs.append({"role": role, "host": host, "baseline": sum(before.values()),
                          "candidate": sum(after.values()),
                          "gained": [k for k in CONDITIONS if not before[k] and after[k]],
                          "lost": [k for k in CONDITIONS if before[k] and not after[k]]})
    return {"fictional": True, "human_reviews": 0, "pairs": pairs, "cases_per_pair": len(CONDITIONS)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--live", action="store_true", help="Send only the fixed fictional exercise to both hosts")
    args = parser.parse_args()
    print(json.dumps(study(args.folder, args.live), indent=2))
