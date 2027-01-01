#!/bin/sh
# For an opt-in local scheduler in a trusted checkout with both hosts installed.
set -eu
umask 077
cd "$(dirname "$0")/.."
mode=measure
if [ "${1-}" = "--cycle" ]; then
    mode=cycle
    shift
fi
if [ "$#" -ne 2 ] || [ "$1" != --max-calls ]; then
    echo "Usage: sh checks/weekly_specialists.sh [--cycle] --max-calls COUNT" >&2
    exit 2
fi
case "$2" in
    ''|*[!0-9]*|0*) echo "Expected a positive call budget" >&2; exit 2 ;;
esac

week=$(date +%G-W%V)
out=".nexusmith/specialists-$week"
mkdir -p .nexusmith
test ! -L .nexusmith
if [ "$mode" = cycle ]; then
    # The cycle claims its own directory after validating the entire budget.
    exec .venv/bin/python -m checks.specialist_cycle --live "$out" --max-calls "$2"
fi
# Claim the week before launching either host, including on overlapping runs.
mkdir "$out"
echo "Specialist evaluation: $out"
.venv/bin/python -m checks.specialist_regression --refresh "$out/run" --all \
    --max-calls "$2" --out "$out/proposed.json" --markdown > "$out/report.md"
