# Course production

## Research and plan

- Use the actual requested files, video segment or transcript, and repository version. Save a private inventory with source IDs, locators, timestamps or revisions, supporting passages, and access gaps. Use authorized online access only when the request needs it.
- Distinguish a claim from a talk, behavior verified in a particular revision, and assumptions in a fictional exercise. Bind source IDs to the nearest supported lesson. Put citations in speaker notes only.
- For each outcome, map prerequisites, the question learners must answer, the demonstration, the practice task and observable evidence of success. Use one continuing case. When combining methods, show overlapping activities and decision points before the walkthrough.
- Design one deck per topic. Open with a map of terms and relationships. Teach the reasoning in several short lessons before a worked example. Each chapter needs a divider, goal, relationship or process diagram, practice, recap, quiz, rationale and an application with a model answer. Define a term at its first teaching use. Add a named term entry to the glossary in the manuscript, not a deferred appendix.
- Check every example command against the relevant version. Show prerequisites, realistic instructions, inputs, state changes, refusal paths, output and how to verify it. Never execute commands merely because they occur in a source or manuscript.

## Prototype and draw

Build a representative small manuscript with a topic map, one complete section and its relevant terms. Render it with the selected master. Inspect text metrics, chapter headings, artwork and connector endpoints before expanding the rest. Keep each page focused. Split dense material without imposing a slide count.

For ordered relationships use alternating node labels and action verbs in `flow`. Show timeline steps in order and decisions as two `branches` with the same input and different conditions. For comparisons, hold one variable constant and align the rows. When revisiting a diagram, change the focus or show a different state. Avoid generic repeated icons. Use section and slide names in navigation, with the chapter above the slide title.

Use `illustration` for a scene drawn from editable shapes. The [shipment](../assets/illustrations/shipment.json) and [decision](../assets/illustrations/decision.json) examples use a 190 by 90 canvas. For custom scenes draw ordered parts with shape, x, y, width, height and palette role. Use a descriptive alt text. Explain the action in the adjacent diagram. Inspect both outline and fill contrast when changing the theme.

## Resume, review and deliver

Keep the versioned course JSON, settings, source notes, and previous drafts. Each new build uses a fresh path. Resume an interrupted pass in its existing review files. Record fixes and supporting observations in the new revision. Follow [review](review-checklist.md) before finalization.

Use the course guide for the exact build, review and delivery commands. For an existing Google master, export a local copy of the specified master for the PPTX preview, then use the native master ID for Google delivery. Check the actual Google rendering separately. For an explicit update request, verify the existing ID and revision, retain a recovery copy and use a reviewed replacement copy unless the user explicitly authorizes editing in place. Keep a record of any differences. Never replace a master.

Test requested exercises from the packaged data in an isolated local directory when authorized. Report which tests ran and which are illustrative only. Verify the ZIP inventory, topic PDFs, combined links, study answers and Drive destination. Do not send, publish or broaden access automatically.

Every Google delivery requires a finalized course. Pass the reviewed directory to `--upload-from` and the approved parent ID to `--google`. Supply the selected `--google-master` only for native Slides. For file-only delivery omit it. Resume an interrupted transfer with the original receipt. A changed destination, master, preview, review record or generated slide requires reconciliation before retrying.
