# Full-course review

Use the same agent for three separate passes in the following order. Inspect the manuscript, evidence, actual rendered page, adjacent pages and destinations. A structural check cannot certify factual correctness. Keep drafts and unresolved issues private.

1. **Beginner** — For each slide state the question it answers. Check prerequisite terms, definition order, reading direction, missing steps, whether the case can be repeated, and whether the quiz is solvable from the material.
2. **Expert** — Check each claim against its source and version. Recompute numbers and units. Inspect boundaries, exceptions, commands, expected versus observed behavior, correct answers and plausible alternatives. Flag a missing source as unresolved.
3. **Designer** — Inspect every preview at reading size. Check hierarchy, chapter placement, density, contrast, margins, broken words, overflow, empty boxes, missing glyphs, line attachment, repeated scenes, focus and destination labels. Follow the links in exported formats. Verify that artwork conveys the intended action.

## Record evidence

Each row in the three JSONL files corresponds to one slide and one perspective. Find the image in `production/<topic>/<preview>` using `manifest.json`. Leave page, revision and perspective untouched. Set `decision` to `pass` only with a specific observation in `evidence`. Record the issue in `finding` and the actual correction in `fix` when applicable. Use `blocked` for unresolved problems. Do not fill the ledger with generated approvals. Use `--review-status` between batches. A partial, duplicate, stale, or unresolved review cannot release a bundle.

Correct the source or layout and regenerate in a new workspace. Compare the changed examples, then recheck the entire revision, including unchanged pages. Preserve earlier evidence. If a problem persists or a required source cannot be accessed, describe the limitation and stop claiming completion. Report actual counts and distinguish automated inspection from agent judgment.
