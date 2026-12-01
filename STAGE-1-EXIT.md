# CoQuill v4, Stage 1: exit record

Status on 2026-12-01: **not exited**. Every Stage 1 package is built and the model-free suite passes
(2,171 passed, 1 skipped on a quiet tree at `f6c2426`), but independent verification still finds
silent wrong output on plausible input in two rows, CI has never run, and most of the design-shaping
product checks are not run.

The build plan is `coquill_v4_prd/05-build-plan.md`. Requirement IDs are in
`coquill_v4_prd/04-requirements-and-plan.md`. The contract the builders followed is `engine/DESIGN.md`.

## Stopping rule

Stage 1 exits when all of these hold.

| Blocks the exit | Recorded as residual, does not block |
| --- | --- |
| Silent wrong output on plausible input that nobody tampered with | A safe refusal of a valid template or answer (the engine says why) |
| Anything that breaks the literal "Done when" of a Stage 1 row | A case that needs a hand-edited workspace or job file |
| A regression introduced by a fix round | A stated limit of a heuristic (the leak check, look-alike detection) |
| A Stage 1 item that can be run from this repository and has not been | An item that needs Word, a live Claude host, PowerShell or a real tokenizer |

## Rows

| Row | Status | Evidence | Open |
| --- | --- | --- | --- |
| Design-shaping checks (1, 3, 4, 5, 6, 7, 11, 14) | Not done | Kit in `checks/`. Checks 1 (installs on only), 4 (a, b, d) and 11 are recorded by the owner on branch `claude/competent-moser-4b0e21`, not merged here | 1 with installs off, 3, 4 (c), 5, 6, 7, 14 |
| Repair the core | Not done | Three verification passes. D4 to D11 and D13 closed; ENG-2, 3, 8, 9, 14 (soft failure), 15, 20 and GEN-6 met on the verifier's own runs | Type derivation across comparisons; overlay rules skipped on a type error; a block split across two footnotes; one regression (optional header row plus a required row loop) |
| Protocol and job file | Not done | First pass: T3 met; 290 random kills with no torn file or lost answer. Fixes committed; second pass in progress | Second-pass result |
| Authoring code | Not done | Two passes. Gate 1, the tagger, the invariant check (8 spike 2 controls plus 30 more), provenance and scrub hold. S0 to S7 run end to end on the generated form and a precedent | A choice on a blank form cannot pass S6; a negotiated present-or-absent clause blocks S6; the leak check refuses a faithful pack; choice keys print without an origin; instruction removal on nearby shapes |
| Upgrade path | Done locally | `migrate` on the spike 1 pack renders `word/document.xml` byte-identical to v3; `adopt` takes the Bonterms NDA to ready; Markdown and HTML packs refused | None |
| Model-free CI | Not done | Layers 1 to 3, goldens, T1 byte proxy and the removed-file check pass locally | The workflow has never run (nothing is pushed). Plugin validation is deferred to Stage 3 with the v4 manifest (PKG-1) |
| Built archive | Done locally | Reproducible; 5 companion files, 2.93 MB; `fill`, an interview and authoring run from the archive with only lxml | Claude cloud session, Claude Code as host, Copilot Cowork (check 15) |

## Rulings made during the build

These were decided by the coordinator where the PRD was silent or ambiguous. Each is in `engine/DESIGN.md`.
The owner has not confirmed them.

1. **Implicit `other`.** A choice derived from template tests always has an `other` key unless the overlay declares the choice set.
2. **Boolean prefixes.** A name starting `is_`, `has_` or `include_` is boolean even when printed (it prints Yes or No). Any other field both tested and printed is text meaning "is not empty", with a warning.
3. **Skipped values.** Every comparison involving a skipped optional value is false, including two skipped values. `not in` on a skipped value is true, and an `elif` chain on a skipped choice falls to its `else`; the compiler warns.
4. **Type unification.** `==`, `!=`, `in` and ordered comparisons between fields unify their types; a real mismatch is a compile error.
5. **Scrub default.** Custom document properties are removed from every output unless the overlay keeps them or they held a tag. What is kept on purpose is reported.
6. **Unaccepted defaults.** Freeze refuses while any default is unaccepted, including defaults carried over by `migrate`.
7. **Printing overlay text.** A choice label, format or computed literal that prints is added wording: it needs a recorded origin and is shown at Gate 2.
8. **Plan binding.** The tag plan is recomputed from the Gate 1 decisions; a plan or tagged template edited by hand is refused at every later stage.
9. **Rejected bracket rows.** The author may reject any row; a rejected bracket is left as text.
10. **Author-added rows.** `author decide` takes rows the model never proposed; they are counted for the miss rate.
11. **Review table budget.** The confirmation table has its own page budget (1,900 estimated tokens), as T2 allows.
12. **Cards.** A question card is offered only for two to four options.
13. **Line structure.** Lines in a `set` body split on LF only; a lone CR is data.
14. **Gate from a file.** A gate set from a pasted or attached file needs no quote and is recorded with the file as its source.
15. **Lock.** A lock is broken at once if its process is dead on this host, or after 10 minutes on any host.
16. **Stale jobs.** `status` lists a job as stale 14 days after its last event.
17. **`batch`** reads CSV only. **`migrate`** turns v2 dates and numbers into text by default. **Locale** is en-SG only. **Nested loops** are a lint error.
18. **Text in arguments.** `find` and `signoff` take user text in the body, not as arguments.

## Decisions for the owner

1. **Hard rule 1.** Its middle sentence allows wording "suggested by the model and accepted", shown again at Gate 2; its last sentence says the model may "never draft" an option's wording. The build follows the first.
2. **Hand edits to a workspace.** Is a model editing `proposal.json` or the S6 report by hand inside the threat model? Today the plan and the tagged template are protected; the decisions file and the round-trip report are not.
3. **Leak check.** May the author overrule a leak finding with a recorded acknowledgement?
4. **Merging the Checks branch** (`claude/competent-moser-4b0e21`) into this one.
5. **Pushing this branch** or opening a draft pull request, which is the only way to run CI.

## Residuals (recorded, not blocking)

- An answer written as `a {_{ b }_} c` is refused, not rendered literally.
- A block split by a hyperlink or smart tag is refused at render on the false branch, not at compile.
- A `w:sym` character or page break beside a block tag is dropped without lint.
- `{%tc %}` column tags and text boxes stored in two copies are refused by the tagger.
- A hand-edited job file is not detected as such; its values are validated against the template before rendering.
- `doctor` checks the whole library; there is no per-pack form.
- A resume in the middle of one conversation costs three engine calls beyond T4a's bound.
- T2 and T4a are measured with a bytes ÷ 3 estimator, not a tokenizer.

## Owed outside this machine

- CI on GitHub: Ubuntu, Python 3.11 and 3.12, real LibreOffice PDF conversion, the skill validator.
- A real PowerShell run of the `--in` file transport (ENG-19).
- Microsoft Word opening the redline and the rendered probes (check 10, Stage 2 gate).
- The Open XML SDK validator (not set up).
- A model following the skill (T4b, T7, T8), which is Stage 2.

## Verification history

| Pass | Scope | Result |
| --- | --- | --- |
| Contract review | `engine/DESIGN.md` before any builder started | 15 findings, 8 blockers, all applied |
| Core 1 | Repair the core | 15 findings (F1 to F15), 8 silent wrong output |
| Core 2 | After fixes | 10 of 15 fixed; 4 new (N1 to N4) |
| Core 3 | After fixes | Most fixed; 3 silent wrong output remain, 1 regression |
| Protocol 1 | Protocol and job file | 15 findings; T2 and T4a held only on tuned fixtures |
| Authoring 1 | Authoring, upgrade, CI, archive | 15 findings; holes in S6 and S7 |
| Authoring 2 | After fixes | Holes closed; S6 and the leak check now refuse faithful templates |

## Code review, first pass (2026-12-01, at `b8cb145`): open

A Fable reviewer read render, values, expr, job, most of template, part of word, and `finish`, `fill`,
`batch`. It did not reach the compiler's type resolution, most of the authoring code, `adopt`, or
`word/{ox,census,review}`; a second pass on those is running. Reproductions are being ported to
`tests/verification/test_review_oracle.py`. None of these is fixed yet.

| # | Finding | Class |
| --- | --- | --- |
| 1 | `fill` drops an optional answer when it is listed before its two nested gates | Blocks |
| 2 | `batch` reports a row "ok" and discards the row's rejected lines and checks | Blocks |
| 3 | A field behind a condition on a computed value is never asked | Blocks |
| 4 | `x\|length == '1'` and `loop.index == '1'` pass lint and are silently false | Blocks |
| 5 | A final render with a pending value prints `[PENDING: …]` with no warning | Blocks |
| 6 | `finish` deletes user files in the job folder whose names start with the output stem | Blocks |
| 7 | A duplicate key in `coquill.yaml` silently drops the earlier block (a rule disappears) | Blocks |
| 8 | `batch` accepts a row with more cells than the header (unquoted comma) | Blocks |
| 9 | The compiled cache is trusted across compiler changes | Residual; fix with 4 |
| 10 | Approval binds the template hash only; an overlay edited later keeps its status | Owner decision |
| 11 | `finish` on a done job with a deleted output exits 0 | Residual; fix with 6 |

Rulings to write into `engine/DESIGN.md` before the fixes (not yet written):

- **Pending values.** The architecture (§5.2) governs: a `finish` without `--draft` is refused while any
  value is pending. The overlay key `may_stay_pending` is accepted and has no effect, with a lint warning.
- **Line order.** Applying a body gives the same result whatever the order of its lines. `fill` and
  `batch` judge "unused" from final reachability, never from the text of a rejection.
- **Computed gates.** Computed values are evaluated inside the reachability pass, so a field behind a
  condition on a computed value is asked once the fields the computed value reads are answered.
- **Comparison sides.** Every side of a comparison has a class (field, literal, filter result, loop
  built-in); a string literal against a number class is TPL027.
- **Orphan files.** `finish` removes only exact names it can produce, never by prefix.
- **Duplicate keys** in an overlay are a lint error; in an answers file the body is refused.
- **Ragged rows.** A batch row whose cell count differs from the header's is a failed row.

Also landed since the status line at the top: the type rule (`e2d9f8b`), the list-rule acknowledgement
(`b8cb145`), `explain` paging and one bounded stdin reader (`4ce6c65`), and the S6, leak-check and
choice-key rules (`66d56a1`). One authoring oracle case stays open as a residual: the leak check flags a
place name that is part of a source value; the author overrules with `leak_ack`.
