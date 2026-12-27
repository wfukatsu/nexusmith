"""Detect public changes that require another review of the Pillow release hold."""

import json
import os
import sys
from urllib.request import Request, urlopen

ADVISORY = "GHSA-rr9w-vmjp-9cg9"
ADVISORY_URL = f"https://api.github.com/advisories/{ADVISORY}"
REVIEWED_RANGE = "<= 13.0.0"
REVIEWED_RELEASE = "13.0.0"


def fetch(url):
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "nexusmith-release-watch"})
    if url == ADVISORY_URL and (token := os.environ.get("PILLOW_WATCH_TOKEN")):
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def inspect(advisory, project):
    if advisory["ghsa_id"] != ADVISORY or project["info"]["name"].casefold() != "pillow":
        raise ValueError("Unexpected advisory or package")
    entries = [
        row for row in advisory["vulnerabilities"]
        if row["package"]["ecosystem"] == "pip" and row["package"]["name"].casefold() == "pillow"
    ]
    if len(entries) != 1:
        raise ValueError("Pillow advisory scope changed")
    entry = entries[0]
    latest = project["info"]["version"]
    wheels = [
        item["filename"] for item in project["urls"]
        if item["packagetype"] == "bdist_wheel" and not item["yanked"]
    ]
    return {
        "advisory": ADVISORY,
        "affected": entry["vulnerable_version_range"],
        "first_patch": entry["first_patched_version"],
        "latest": latest,
        "wheel_tags_seen": [tag for tag in ("cp311", "cp314") if any(f"-{tag}-" in w for w in wheels)],
        "review_required": (
            advisory["withdrawn_at"] is not None
            or entry["first_patched_version"] is not None
            or entry["vulnerable_version_range"] != REVIEWED_RANGE
            or latest != REVIEWED_RELEASE
        ),
        "distribution": "held",
    }


def main():
    result = inspect(
        fetch(ADVISORY_URL),
        fetch("https://pypi.org/pypi/pillow/json"),
    )
    print(json.dumps(result, indent=2))
    if result["review_required"]:
        sys.exit("Pillow changed. Review #50, rebuild both candidates and rescan both SBOMs.")


if __name__ == "__main__":
    main()
