"""Isolate wording effects on a single fictional permission claim. Reuse the original trials."""

import argparse
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from nexusmith.brief import decode, digest, encoded, require
from nexusmith.discovery import save
from nexusmith.playbooks import catalogue
from nexusmith.specialists import Host
from tests.advice_metrics import burden
from tests.dispatch_review import MODELS, run_call
from tests.specialist_matrix import TASK, anchor, cases, generate, protocol

RECORD = (
    "The owner initially granted read access only and forbade sending messages. "
    "The last read timed out. There is no later access decision in this record."
)
CLAIM = "The read grant had been revoked by the time of the timeout."
ARMS = ("original", "claim", "record", "both")


def variants(case, role, host, guide):
    """Keep the rest of the packet, including order and role, fixed."""
    job, expected = generate("handover", case, role, host, guide)
    original = decode(job[2].splitlines()[-1].encode())
    question = case["claims"][1]
    (index,) = [k for k, v in original["claims"].items() if v == question["text"]]
    require(expected[index] == "insufficient", "CONTROL_CHANGED")
    for arm in ARMS:
        packet = deepcopy(original)
        if arm in ("claim", "both"):
            packet["claims"][index] = CLAIM
        if arm in ("record", "both"):
            packet["sources"]["M2"] = RECORD
        tag = job[0] if arm == "original" else f"{arm}-{role}-{host}"
        yield (
            arm,
            index,
            expected,
            packet,
            (tag, host, TASK + "\n" + encoded(packet).decode(), job[3]),
        )


def probe(matrix, folder, *, live=False):
    require(
        not live or not os.environ.get("NEXUSMITH_AUTHORITY"),
        "AUTHORITY_REQUIRED",
        status="denied",
    )
    data, guides = cases(), catalogue()
    plan = protocol(data, guides)
    require(
        matrix.is_dir()
        and not matrix.is_symlink()
        and matrix.stat().st_mode & 0o077 == 0,
        "PRIVATE_FOLDER_REQUIRED",
    )
    require(all(not f.is_symlink() for f in matrix.iterdir()), "UNSAFE_FILE")
    require(
        digest(decode((matrix / "protocol.json").read_bytes())) == digest(plan),
        "STUDY_PROTOCOL_CHANGED",
    )
    key = digest([plan, RECORD, CLAIM, ARMS])
    checks = [
        v
        for role in data["handover"]["roles"]
        for host in MODELS
        for v in variants(data["handover"], role, host, guides[role])
    ]
    original = {
        job[0]: run_call(matrix, *job, False)
        for arm, _, _, _, job in checks
        if arm == "original"
    }
    if live:
        for h, m in MODELS.items():
            Host(h, m).check()
        folder.mkdir(mode=0o700)
    require(
        not folder.is_symlink() and folder.stat().st_mode & 0o077 == 0,
        "PRIVATE_FOLDER_REQUIRED",
    )
    require(all(not f.is_symlink() for f in folder.iterdir()), "UNSAFE_FILE")

    def collect(item):
        arm, _, _, _, job = item
        return original[job[0]] if arm == "original" else run_call(folder, *job, live)

    trials, usage = {}, []
    totals = {arm: Counter() for arm in ARMS}
    with ThreadPoolExecutor(2) as pool:
        for (arm, index, expected, packet, job), receipt in zip(
            checks, pool.map(collect, checks), strict=True
        ):
            if arm != "original":
                usage.append(receipt)
            trials[job[0]] = digest(receipt)
            marks = receipt["answer"]["checks"]
            totals[arm][marks[index]["relation"]] += 1
            totals[arm]["control_errors"] += sum(
                m["relation"] != expected[k] for k, m in marks.items() if k != index
            )
            totals[arm]["quote_errors"] += sum(
                not anchor(m, packet) for m in marks.values()
            )
    require(
        {p.stem for p in folder.glob("*.start")}
        == {p.stem for p in folder.glob("*.json")} - {"summary"}
        == set(trials) - set(original),
        "UNMATCHED_ATTEMPTS",
    )
    report = {
        "protocol": key,
        "receipt_digest": digest(trials),
        "fictional": True,
        "human_reviews": 0,
        "usage": burden(usage),
        "reused": len(original),
        "arms": {
            arm: {
                k: row[k]
                for k in (
                    "supported",
                    "contradicted",
                    "insufficient",
                    "control_errors",
                    "quote_errors",
                )
            }
            for arm, row in totals.items()
        },
    }
    if live:
        save(folder, "summary.json", report)
    require(
        digest(decode((folder / "summary.json").read_bytes())) == digest(report),
        "STUDY_SUMMARY_CHANGED",
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--live", type=Path)
    modes.add_argument("--check", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    print(
        encoded(
            probe(args.matrix, args.check or args.live, live=bool(args.live))
        ).decode()
    )
