# Resolve the learning brief

Read explicit preferences from the request, attachments, and any prior configuration the user asks you to reuse. Do not carry a previous client's style into a new project. Ask the remaining questions in the user's language, together, with short numbered choices, free text, and a separate “choose for me” option. Where a reference could be ambiguous, show what you inferred for confirmation.

| Field | Decision to establish |
| --- | --- |
| audience | Learners, background, and assumed vocabulary |
| objective | The task learners should perform independently and its success criteria |
| mode | Self-study, workshop or hands-on lab |
| sources | Local files, authorized URLs, timestamps, source versions and exclusions |
| depth | Introductory, detailed or task-based coverage and any time budget |
| master | Existing PowerPoint, Google Slides, or a bundled theme. Obtain the exact reference for an existing master. |
| design | Consulting, diagram-led or narrative. Include palette, type, whitespace, density and visual references. |
| illustration | Workplace scenes, line art, flat drawings, technical diagrams, and styles to avoid |
| formats | Individual PPTX or PDF decks, combined PDF, study guide, exercise archives, ZIP, Google Slides |
| destination | Private local location or the exact authorized Drive parent |

For Drive, record the folder ID or the exact folder link in `destination`. Include `google` in `formats` only when native Slides were requested. For a Google master, record its ID in `google_master_id` and use the corresponding PPTX export for the preview. Never infer a missing Drive destination or master ID from a different course.

Keep the detailed brief in the private workspace. Record resolved rendering choices separately from free-text descriptions. For `master` use `bundled`, `pptx`, or `google`. For `illustration` use `flat` or `outline` and design the requested subject with editable parts. Preserve richer preferences in the learning plan. Never silently approximate an unavailable master or unsupported treatment. Offer feasible alternatives.

Save the fields supplied so far as a JSON object, then run `learning-slides answers.json --intake intake-01`. Show only the returned missing fields. Use `learning-slides additions.json --intake intake-02 --reuse intake-01` to resume. To start a new course with the same settings use the previous directory only at the user's request. A missing answer stays open. The string `auto` is valid only when the user explicitly delegated that choice. Record the chosen values and explain material assumptions.

The historical Scalar Theme FY27 and consulting treatment are examples only. Do not require a particular company, theme, agent or service.
