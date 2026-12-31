# Learning slides implementation review

Reviewed the standalone course workflow against [Issue 156](https://github.com/wfukatsu/nexusmith/issues/156). All examples and review decisions used in regression tests are synthetic.

## Findings and corrections

| Finding | Correction | Regression coverage |
| --- | --- | --- |
| A native Slides request could contact Google before a course passed review. | All Google delivery paths require a finalized course. Local verification precedes authentication. | Missing draft, incomplete review and native-only release |
| A Drive transfer could create unwanted presentations or use a different parent or master. | Compare the request with saved preferences and separate file uploads from native Slides creation. | File-only and native-only delivery, changed IDs and invalid intake |
| A changed preview, compiled slide or review spreadsheet could go unnoticed when uploading. | Share the local review checks with the uploader and bind the ordered slide content and report to the reviewed revision. | Changed slide text, preview, workbook and delivered PDF |
| A copyable, read-only Google master might have no Slides revision ID. | Check the Drive version and copy permission before cloning and recheck the version after cloning. Check each target presentation's revision during drawing and readback. | Missing editor revision, denied copy, changed master and concurrent target edit |
| Interrupted local finalization could leave records that prevented a retry. | Reuse identical private records and stop if they differ. | Simulated interruption just before the delivery directory became visible |
| An exercise archive could contain production records or conflicting paths. | Reject production directories, known private records, noncanonical paths, special files and ambiguous names. | Private workbook, case collisions, path aliases and file/directory collisions |
| A different PowerPoint master with the same dimensions passed validation. | Check master parts, layouts, themes and related artwork. | Changed background on a same-size master |
| Term insertion could depend on JSON key order or a substring in an unrelated English word. | Use teaching order and word boundaries when looking up terms. | Reordered manuscript and ID inside GUID |

## How to reproduce

Run in a source checkout with the [course dependencies](../../docs/learning-slides.md) installed.

```sh
python -m unittest tests.test_learning_slides tests.test_learning_pdf tests.test_learning_review
python -m tests.learning_scale
```

The scale test renders five decks, verifies a 1,159-page combined PDF, checks 3,477 distinct review records and inspects 12 learner files. It also checks that missing, duplicate and obsolete records prevent finalization. The [installed package test](../../tests/installed_learning.py) builds English and Japanese examples with Python network connections disabled after installation.

## Limits and migration

Google behavior was tested with mocks. No live master, Drive file, permission or existing course was changed. Confirm native rendering and inherited sharing separately on an authorized Google delivery. Verification of review records cannot establish the accuracy of the underlying instructional content.

Earlier private drafts without a compiled slide digest require a new build and review. Existing manuscripts and the flat PPTX commands remain usable. For Google delivery, set the exact destination in the intake and supply the finalized directory via `--upload-from`.
