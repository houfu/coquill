# CoQuill v4, Stage 1: exit record

Status on 2026-12-01: **not exited**. Every Stage 1 package is built and the model-free suite passes
(2,455 passed, 2 skipped on a quiet tree at `e3a6c7f`). Three things still stand between here and the
exit: the fixes for the second code review pass are in progress and the third pass has not reported;
CI has never run because nothing is pushed; and most of the design-shaping product checks are not run.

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
| Design-shaping checks (1, 3, 4, 5, 6, 7, 11, 14) | Not done | Kit in `checks/`. Checks 1 (installs on only), 4 (a, b, d) and 11 are recorded by the owner on branch `claude/competent-moser-4b0e21`, not merged here | 1 with installs off, 3, 4 (c), 5, 6, 7, 14. All need the owner's Claude hosts |
| Repair the core | Fixes committed; third review pass running | Three verification passes and one code review pass. The type rule (DESIGN §4.3a) closed the three remaining wrong-output cases; the review's findings 3, 4, 5, 7 and 9 are fixed (§21) | The compiler's type-resolution code has not been read by a reviewer yet |
| Protocol and job file | Fixes committed; third review pass running | Two verification passes: T3 met; 290 random kills with no torn file or lost answer. List-rule acknowledgement, `explain` paging and the bounded stdin reader are fixed; the review's findings 1, 2, 6, 8 and 11 are fixed (§21) | The fix round itself has not been reviewed yet |
| Authoring code | Not done | Two verification passes and one code review pass. S6 by source kind (§12.6a), the leak rule (§12.7a), printing choice keys and the freeze re-run are in; the authoring oracle passes except one residual | Four Gate 1 defects from the second review pass (§22), fixes in progress |
| Upgrade path | Done locally | `migrate` on the spike 1 pack renders `word/document.xml` byte-identical to v3; `adopt` takes the Bonterms NDA to ready; Markdown and HTML packs refused | None |
| Model-free CI | Not done | Layers 1 to 3, goldens, T1 byte proxy and the removed-file check pass locally | The workflow has never run (nothing is pushed). Plugin validation is deferred to Stage 3 with the v4 manifest (PKG-1) |
| Built archive | Done locally | Reproducible; 5 companion files, 2.93 MB; `fill`, an interview and authoring run from the archive with only lxml | Claude cloud session, Claude Code as host, Copilot Cowork (check 15) |

## Rulings made during the build

These were decided by the coordinator where the PRD was silent or ambiguous. Each is in `engine/DESIGN.md`.
The owner has not confirmed them.

1. **Implicit `other`.** A choice derived from template tests always has an `other` key unless the overlay declares the choice set.
2. **Boolean prefixes.** A name starting `is_`, `has_` or `include_` is boolean even when printed (it prints Yes or No). Any other field both tested and printed is text meaning "is not empty", with a warning.
3. **Skipped values.** Every comparison involving a skipped optional value is false, including two skipped values. `not in` on a skipped value is true, and an `elif` chain on a skipped choice falls to its `else`; the compiler warns.
4. **Type unification.** One order-independent rule over every comparison and arithmetic expression in the template and the overlay; a real mismatch is a compile error. Every side of a comparison has a class, so a string literal against `x|length` or `loop.index` is an error too.
5. **Scrub default.** Custom document properties are removed from every output unless the overlay keeps them or they held a tag. What is kept on purpose is reported.
6. **Unaccepted defaults.** Freeze refuses while any default is unaccepted, including defaults carried over by `migrate`.
7. **Printing overlay text.** A choice label, choice key, format or computed literal that prints is added wording: it needs a recorded origin and is shown at Gate 2.
8. **Plan binding.** The tag plan is recomputed from the Gate 1 decisions; a plan or tagged template edited by hand is refused at every later stage. Freeze re-runs the S6 comparison and does not trust the stored report.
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
19. **Source kind.** Each source is recorded at intake as a precedent, a blank form or a completed example. S6 judges a difference by the innermost row and the kind; format-only differences are a separate class that does not block.
20. **Leak rule.** Freeze guards whole values, distinctive capitalised words, long digit strings and amounts taken from precedents and examples. The author may overrule a finding with a recorded reason (`leak_ack`).
21. **Pending values.** The architecture governs: a render without `--draft` is refused while any value is pending. The overlay key `may_stay_pending` does nothing and draws a lint warning.
22. **Line order.** Applying a body gives the same job whatever the order of its lines; a value the body wrote for a field that ends closed is taken back and reported as rejected.
23. **Computed gates.** A field behind a condition on a computed value is asked once the fields that value reads are answered. A computed value that reads a field it gates is a lint error.
24. **Batch rows.** A row is `ok` only when every line applied and every check is ok. A row with more or fewer cells than the header fails.
25. **Orphan files.** `finish` removes only the exact output names it can produce. A replay with a recorded output missing exits 12.
26. **Duplicate keys** in `coquill.yaml` are a lint error; in an answers file the body is refused.
27. **Inline option wording.** An empty side of `wording` prints nothing; both empty is the default; two equal branches are refused at Gate 1.
28. **Occurrences** of a literal are whole words. "Every or only this" is a closed vocabulary; any other answer is a gap.
29. **Nothing accepted.** Gate 1 fails when no row is accepted: a document in which nothing varies is not a template.
30. **Idle input.** A command that expects a body gives up after five seconds of silence; a body cut off before its end marker is refused whole.

## Decisions for the owner

1. **Hard rule 1.** Its middle sentence allows wording "suggested by the model and accepted", shown again at Gate 2; its last sentence says the model may "never draft" an option's wording. The build follows the first.
2. **Hand edits to a workspace.** Is a model editing `proposal.json` by hand inside the threat model? Today the plan, the tagged template and the S6 result are protected; the decisions file is not.
3. **Leak overrule.** Confirm that the author may overrule a leak finding with a recorded reason (ruling 20).
4. **Approval and the overlay.** Approval is tied to the template's hash, as the architecture says. An overlay edited after approval (a rule removed, a label changed) keeps its `ready` status. Should it drop to `needs_review` too?
5. **Non-Latin values.** T4a's bound of 12 engine calls for 10 messages does not hold for 80 fields of 40-character CJK values, because the token estimate is by bytes.
6. **Merging the Checks branch** (`claude/competent-moser-4b0e21`) into this one.
7. **Pushing this branch** or opening a draft pull request, which is the only way to run CI.

## Residuals (recorded, not blocking)

- An answer written as `a {_{ b }_} c` is refused, not rendered literally.
- A block split by a hyperlink or smart tag is refused at render on the false branch, not at compile.
- A `w:sym` character or page break beside a block tag is dropped without lint.
- `{%tc %}` column tags and text boxes stored in two copies are refused by the tagger.
- A hand-edited job file is not detected as such; its values are validated against the template before rendering.
- A hand-edited compiled cache with its key left intact is trusted. A cache written by a different compiler is not (the key includes a digest of the compiler's sources).
- A resume in the middle of one conversation costs three engine calls beyond T4a's bound.
- T2 and T4a are measured with a bytes ÷ 3 estimator, not a tokenizer.
- The leak check flags a place name that is part of a source value (for example "Singapore" in help text); the author overrules it.
- `find` judges a pack's status with its own code, more leniently than `start`; a hand-edited overlay can show `ready` in `find` and be refused by `start`.
- The census, the tagger and the review copy find a document's parts by fixed file name, while the rest of the engine follows the package relationships. A document whose main part has another name is refused at intake.
- A boolean copied from another job into a text field is accepted as "needs confirming" and refused at `finish`.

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
| Core 3 | After fixes | Most fixed; 3 silent wrong output remain, 1 regression. Closed by the type rule (`e2d9f8b`) |
| Protocol 1 | Protocol and job file | 15 findings; T2 and T4a held only on tuned fixtures |
| Protocol 2 | After fixes | Five open items; all closed (`b8cb145`, `4ce6c65`) |
| Authoring 1 | Authoring, upgrade, CI, archive | 15 findings; holes in S6 and S7 |
| Authoring 2 | After fixes | Holes closed; S6 and the leak check refused faithful templates. Closed by §12.6a and §12.7a (`66d56a1`) |
| Design rules review | §4.3a, §12.6a, §12.7a before code | Applied |
| Code review 1 | render, values, expr, job, most of template, part of word, `finish`, `fill`, `batch` | 11 confirmed; 8 block. All fixed (`a420c37`, `564caa3`, `e3a6c7f`); 2 residual; 1 owner decision |
| Code review 2 | authoring (proposal, tagger, invariant, redline, workspace), `adopt`, word helpers, `find`, protocol | 6 confirmed; 4 block (Gate 1). Fixes in progress; 2 residual |
| Code review 3 | The compiler's type resolution, and the diff of the fix rounds | Running |

The verifiers' and reviewers' reproductions are kept as tests in `tests/verification/` (five files).
A finding that is still open is marked there as an expected failure, so the suite fails the moment it
is fixed and the marker has to be removed.
