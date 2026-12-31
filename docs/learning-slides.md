# Build and review a self-study course

Use the [learning-slides skill](../skills/learning-slides/SKILL.md) with the agent already running. The agent handles research, instruction, illustration choices and all three review passes. The CLI renders the authored material, checks output, preserves progress and verifies what goes into distribution. It never runs example commands. You can work entirely from local materials after setup.

## Setup

Install Python 3.11 or later, LibreOffice Impress and Writer, Poppler tools and fonts for the course language. For Japanese on Linux use Noto CJK. On macOS use Hiragino Sans or Noto Sans JP. Python packaging installs the PDF and document libraries. The following commands assume the repository or extracted plugin root.

```sh
sh scripts/nexusmith setup --learning-slides
```

This installs the Python dependencies and runs `doctor --require learning-slides` to check for `soffice`, `pdftotext` and `pdftoppm`. Install missing system tools before rendering. On Debian or Ubuntu the packages are `libreoffice-impress libreoffice-writer poppler-utils fonts-noto-cjk`. On macOS make the LibreOffice command available as `soffice` and install Poppler. Google support is opt-in. The existing flat PPTX path works without Office and Poppler.

In a Python virtual environment, use `python -m pip install .` and replace `sh scripts/nexusmith` with `nexusmith`. In that installation, find the skill under `nexusmith/learning_assets/`, the guide and examples under `nexusmith/learning_docs/`, and the schema under `nexusmith/`. No other agent, skill, renderer repository or hosted image generator is needed.

## Intake and resume

Start with the [intake questions](../skills/learning-slides/references/intake.md) in the user's preferred language. Write one JSON object containing only supplied answers. For example, a partially specified course can start with this file.

```json
{
  "audience": "New engineers",
  "objective": "Explain what an order limit guarantees",
  "mode": "self-study",
  "sources": "One fictional case and the supplied product specification",
  "depth": "Two examples followed by a practical task",
  "formats": ["pptx", "pdf", "combined", "guide", "zip"],
  "destination": "local"
}
```

```sh
sh scripts/nexusmith learning-slides answers.json --intake intake-01
```

This returns `needs_input` for missing fields and preserves all answers. Ask specifically for the master, visual design and illustration treatment when omitted. Record the reply, for example `{"master":"bundled","design":"diagram-led","illustration":"flat"}`, in `additional.json`.

```sh
sh scripts/nexusmith learning-slides additional.json --reuse intake-01 --intake intake-02
```

Reuse a saved intake only on request or to continue the same course. The string `auto` delegates a particular field explicitly. The resolved value is recorded in `intake.json`. For an existing master choose `pptx` or `google` and pass the matching widescreen PPTX file to `--master` for local rendering. For Google, export a local copy of the chosen master for this preview and use its actual ID for native output. A local preview cannot establish exact Google font metrics or layout fidelity. Keep the full design brief and source versions with the working files.

## Author the manuscript

Read the [workflow](../skills/learning-slides/references/workflow.md), [schema](../nexusmith/learning.schema.json), and [English](examples/learning-slides.en.json) or [Japanese](examples/learning-slides.ja.json) example. The format is `nexusmith/learning-slides@1`. An agent may translate learner-facing strings independently of the English topic IDs. Use single-line fields.

| Field | Meaning |
| --- | --- |
| `labels` | Localized headings. Defaults to English. Preserve the chapter and term placeholders. |
| `theme`, `illustration_style` | Select `ocean` or `plum`, and `flat` or `outline`. Match the intake. |
| `sources`, `refs` | Bind evidence to topics, sections and individual lessons or terms. Put the exact version or timestamp in the source. The nearest applicable reference is used in notes. |
| `topics` | One deck per topic. Keep the English `id` stable. Use optional `next_topic` to link to another deck from the final answer in PDF exports. |
| `map`, `flow` | Put alternating node labels and verbs in each row. Maps paginate every three rows. A flow has two or three nodes. Use exact term names as link labels. |
| `terms`, `vocabulary` | Declare terms with a definition, example and flow. The compiler inserts these before first teaching use. A course-level list of required vocabulary detects missing entries by exact spelling. Inspect synonyms and domain-specific terms yourself. |
| `sections` | Give every chapter a title, goal, overview flow, lessons, summary, quiz and application. Older manuscripts without an application remain usable with the flat PPTX commands. |
| `lessons` | Start with a point and question. Use an example for a worked case. Set `focus` to a one-based node index. To compare outcomes use two `branches` with the same starting node and distinct paths. |
| `illustration` | Use a scene named `shipment`, `decision` or `custom` with a description. For custom scenes supply `parts` as arrays of shape, x, y, width, height and palette role. Supported shapes are rect, ellipse, arrow, triangle and diamond on a 190 by 90 canvas. |
| Practical instructions | Supply `before`, `command`, `prompt` and `check`. These are inert text, including in the notes. |
| `quiz` | Use two or three different choices, a key from A through C and a rationale. Add `expected` to independently cross-check the answer text. |
| `application` | Supply a question and solution. The answer goes in speaker notes and in the printable study guide. |

Split overflowing content into additional lessons. Use the chapter or slide title when directing the learner. Source URLs, page-number jumps and unresolved references are rejected. Do not include private references in notes destined for an audience that cannot see them.

## Build and review

```sh
input=docs/examples/learning-slides.en.json
sh scripts/nexusmith learning-slides "$input" --validate
sh scripts/nexusmith learning-slides "$input" --course course-01 --settings intake-02
sh scripts/nexusmith learning-slides "$input" --review-status course-01
```

The draft is private. Its `production/` folder holds the settings, manuscript, source inventory, learning plan, editable PPTX, PDFs, page images, manifest, and three JSONL review files. Two courses with identical English IDs keep the same path structure across languages. Each build receives a new revision bound to its manuscript, output files and previews, even if no pages changed. Do not edit the manifest or generated artifacts.

Follow the [review checklist](../skills/learning-slides/references/review-checklist.md). Read each slide and its corresponding rendered image. Review all of `beginner.jsonl`, then `expert.jsonl`, then `designer.jsonl`. For each record preserve its page, perspective and revision. Set a decision and specific evidence. Keep the finding and actual fix when correcting a previous problem. Unavailable evidence belongs in a blocked record. The CLI checks coverage and structural defects. Only the reviewing agent can judge the factual content and teaching quality.

Resume by editing pending records in the same folder and checking status. To correct a slide, revise the source, generate `course-02` in a fresh folder and review all pages again. Keep previous drafts for comparison. No partial review, duplicated record, changed artifact or stale revision qualifies for release.

The revision includes the ordered slide content, figures, layout, notes and links. A change to a bundled theme or a compiler change that alters those scenes requires another build and review. A draft made before these checks were added also requires a fresh build. The flat PPTX commands continue to accept existing manuscripts.

```sh
sh scripts/nexusmith learning-slides "$input" --finalize course-01
```

If finalization stopped after writing the private review report and before creating `delivery/`, run the same command again. It can reuse identical records. A conflicting report or receipt stops the operation. Keep the existing directory for investigation and use a fresh draft for corrections.

After a complete review, `delivery/` contains only requested files. Options in `formats` select `pptx`, `pdf`, `combined`, `guide`, `exercises`, `zip` and `google`. Google delivery requires a separate explicit action. If exercises are selected, pass `--exercises path/to/exercises` to the draft command. Put only approved, English-named ZIP files with safe relative paths there. Verify exercises separately and record the scope of testing. The ZIP is reopened and checked. The review spreadsheet and release receipt stay under `production/`. The combined PDF resolves cross-topic links internally. Individual PDFs need a reader that supports local file links and must stay together.

An exercise without test evidence is reported as `untested`. To record a run, add a top-level `exercise_checks` object to the manuscript. Use the archive stem as its key. For each archive supply `status` (`tested`, `partial` or `untested`), `evidence` describing the checks and omissions, and `digest` (`v1:sha256:` followed by the lowercase SHA-256 of the ZIP bytes). The private report in `production/exercise-checks.json` records the exact file version. Replacing the archive invalidates an old claim. Archive integrity alone never establishes that an exercise worked.

### Existing flat PPTX workflow

```sh
sh scripts/nexusmith learning-slides "$input" --out slides
sh scripts/nexusmith learning-slides "$input" --check slides
```

These commands retain the flat `<topic>.pptx` and `index.json` interface. They check notes, text, layout, navigation, illustration geometry and connector endpoints without certifying the three review passes. Pass the same optional `--master` path to both commands. Existing output directories are preserved.

## Optional Google Slides and Drive delivery

Use `sh scripts/nexusmith setup --google` or install `.[google]` in a virtual environment. Configure Google Application Default Credentials authorized to use Slides and Drive. Keep credentials outside the course directory. Confirm the exact parent and inherited permissions, including access to notes.

Before building, set `destination` to the requested Drive folder ID or its folder URL. Use the folder ID for `--google`. Every Google delivery requires `--upload-from` pointing to a finalized course, including a course with only native Slides. The client checks the original choices, current slide content, all previews, review evidence, report and output bytes before contacting Google.

| Requested output | Intake preferences | Delivery option |
| --- | --- | --- |
| Native Slides from a Google master | Include `google` in `formats`, use `master: google` and set `google_master_id` to the exact ID. Pass its exported PPTX to `--master` during the local build. | `--google-master "$MASTER_ID"` |
| Native Slides with a bundled theme | Include `google` in `formats` and use `master: bundled`. | `--google-master bundled` |
| Files only | Select the file formats and leave `google` out of `formats`. | Omit `--google-master`. |

For example, to deliver native Slides and any requested files from a course reviewed with a Google master, run the following command.

```sh
sh scripts/nexusmith learning-slides "$input" --google "$PARENT_ID" \
  --google-master "$MASTER_ID" --receipt google-delivery.json \
  --upload-from course-01
```

A fresh receipt identifies a new delivery. The native master path copies a widescreen presentation for each topic. Read access with permission to copy is sufficient for the master. The client checks its Drive version before and after copying and leaves the original untouched. For native Slides alone, use `"formats": ["google"]`. In this case the local delivery folder is empty and the private release record identifies the reviewed revision. The CLI does not change permissions.

After interruption, keep the receipt and repeat the identical command. The client locates prior creations, validates their parent and identity, and continues at the saved request batch. A changed revision or destination stops the operation. Inspect the copy and reconcile any concurrent changes before proceeding. Never discard a receipt just to retry. Verify the native display and exported pages separately after delivery. Tests using mocks establish request and recovery behavior only.

For an explicitly requested new edition of a managed course, add `--revise-from previous-receipt.json` and use a new receipt path. The client checks the previous folder, document identities and revisions before writing the new edition. It records the previous IDs and revisions for recovery. The prior edition remains in place. If a revision can no longer be verified, inspect the original and reconcile the changes before proceeding.
