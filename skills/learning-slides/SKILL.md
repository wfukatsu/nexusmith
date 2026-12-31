---
name: learning-slides
description: Create or revise self-study courses, training decks, illustrated lessons, quizzes, hands-on exercises, study guides and distribution packages from documents, videos or code. Use for instructional design and full-course review, including editable PowerPoint, Google Slides and PDF delivery.
---

# Build a course learners can use on their own

Work as the active agent throughout. Perform the research, instructional design, drawing, three review passes and corrections yourself. Use the bundled materials and the nexusmith CLI. No delegation, external skills, sibling checkouts or image services are required.

1. Read [intake](references/intake.md). Check the request and supplied materials first. Ask about any missing slide master, design and illustration preferences, even for a familiar customer. Ask only for unresolved decisions. Wait for an answer before using an unspecified preference.
2. Follow the [workflow](references/workflow.md). Separate source evidence, observed behavior and teaching assumptions. Design backwards from a task learners should perform. Prototype the opening map, a lesson and a quiz before scaling up.
3. Write the manuscript in the requested course language. Keep filenames and stable IDs in English. Show how things relate, how decisions branch and what changes. Give the learner a specific question to answer with each figure.
4. Use the [review checklist](references/review-checklist.md) on **every rendered page**. Work sequentially as a beginner, a subject expert and a designer. Correct the manuscript or layout, regenerate and repeat all passes. Report any evidence or review gaps.
5. Deliver only the selected outputs. Verify the files after export or upload. Keep private sources and review records out of the learner ZIP. Leave sharing permissions unchanged.

The plugin root is two directories above this file. Run `sh "$ROOT/scripts/nexusmith" setup --learning-slides` on first installation, then use `sh "$ROOT/scripts/nexusmith" learning-slides ...`. In an installed Python environment use `nexusmith learning-slides ...`. See the [course guide](../../docs/learning-slides.md) for CLI examples and the [English](../../docs/examples/learning-slides.en.json) and [Japanese](../../docs/examples/learning-slides.ja.json) examples for manuscript structure.

In a standalone Python installation, the same guide and examples are packaged under `nexusmith/learning_docs/` next to `nexusmith/learning_assets/`. Read the schema from `nexusmith/learning.schema.json`.
