# CoQuill v4, Stage 1: exit record

Status on 2026-12-02: **all model-free tests pass, locally and in CI; one row is left and it is the
owner's**. Every Stage 1 package is built. Every finding from seven verification passes, four code
review passes and two re-checks of the fix rounds is fixed or recorded. The first CI run on GitHub
(draft pull request houfu/coquill pull 21, run 46818362198) passed every job: the whole suite on Ubuntu
under Python 3.11, 3.12 and 3.13 (2,666 passed, 2 skipped each), the PDF tests through a real
LibreOffice 26.2 (11 passed, none skipped), and skill validation.

What is left of Stage 1 is small and is the owner's: check 1 with package installs off, and check 15
(Copilot Cowork, which needs a tenant). The owner ran checks 4 (c), 5 and 7 and deferred checks 3, 6 and
14 to Stage 3 on 2026-12-02; the outcomes are in `checks/OUTCOMES.md`, merged from the Checks session's
branch `claude/competent-moser-4b0e21` on the owner's word. Stage 1 is not declared exited here: that is the owner's call once those
checks are in.

Nothing known is open in the code, but read the history before trusting that: every review pass and both re-checks found blocking
defects, and the last two rounds of them were regressions introduced by the fixes themselves. The last
round was closed by three minimal patches checked against the reviewer's own before-and-after probes,
not by another review.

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
| Design-shaping checks (1, 3, 4, 5, 6, 7, 11, 14) | Partly done; rest deferred by the owner | Run by the owner and recorded in `checks/OUTCOMES.md`: 1 (installs on), 4 (a to d), 5, 7 in Claude Code (phases 1 to 4), 11. Deferred to Stage 3 by the owner on 2026-12-02, because they need a test marketplace published on GitHub and Stage 3's exit already requires a marketplace install: 3, 6, 14, the apps half of 7, and 7 phase 5 | 1 with package installs off (the owner found no setting for it in the app) |
| Repair the core | Done locally | Three verification passes and the code reviews. D4 to D11 and D13 closed; one type rule (DESIGN §4.3a) with every filter and comparison side classed (§21, §23, §24) | None known |
| Protocol and job file | Done locally | Two verification passes and the code reviews. T3 met; 290 random kills with no torn file or lost answer; a body gives the same job in any line order, tested by shuffling every shipped answers file | None known. T2 and T4a are measured with a byte estimate |
| Authoring code | Done locally | Two verification passes and the code reviews. S0 to S7 run end to end on a blank form, a precedent pair and an adopted template; Gate 1, the tagger, the invariant check, S6 by source kind (§12.6a) and the leak check (§12.7a, §23, §24) hold | None known |
| Upgrade path | Done locally | `migrate` on the spike 1 pack renders `word/document.xml` byte-identical to v3; `adopt` takes the Bonterms NDA to ready; Markdown and HTML packs refused | None |
| Model-free CI | Done | First run on GitHub passed (pull 21, run 46818362198): tests on Ubuntu under Python 3.11, 3.12 and 3.13 (2,666 passed, 2 skipped, 4 expected failures each), PDF through a real LibreOffice 26.2 (11 passed, none skipped), skill validation. The same steps were also run by hand on macOS under all three versions | The PowerShell transport job is manual and was not run. Plugin validation is deferred to Stage 3 with the v4 manifest (PKG-1) |
| Built archive | Done locally | Reproducible; 5 companion files, 2.99 MB; `fill`, an interview and authoring run from the archive with only lxml | Claude cloud session, Claude Code as host, Copilot Cowork (check 15) |

"None known" is not "none". The find rate of the code review passes did not fall until the scope was
closed (see the history below), so more review before Stage 2 is a decision for the owner.

## Rulings made during the build

These were decided by the coordinator where the PRD was silent or ambiguous. Each is in `engine/DESIGN.md`.
The owner has not confirmed them.

1. **Implicit `other`.** A choice derived from template tests always has an `other` key unless the overlay declares the choice set.
2. **Boolean prefixes.** A name starting `is_`, `has_` or `include_` is boolean even when printed (it prints Yes or No). Any other field both tested and printed is text meaning "is not empty", with a warning.
3. **Skipped values.** Every comparison involving a skipped optional value is false, including two skipped values, with one exception: a skipped value equals the empty string. `not in` on a skipped value is true, and an `elif` chain on a skipped choice falls to its `else`; the compiler warns.
4. **Type unification.** One order-independent rule over every comparison and arithmetic expression in the template and the overlay; a real mismatch is a compile error. Every side of a comparison has a class, and every filter declares what it returns, so a string against `x|length`, or a number against `x|date(...)`, is an error.
5. **Scrub default.** Custom document properties are removed from every output unless the overlay keeps them or they held a tag. What is kept on purpose is reported.
6. **Unaccepted defaults.** Freeze refuses while any default is unaccepted, including defaults carried over by `migrate`.
7. **Printing overlay text.** A choice label, choice key, format or computed literal that prints is added wording: it needs a recorded origin and is shown at Gate 2.
8. **Plan binding.** The tag plan is recomputed from the Gate 1 decisions; a plan, proposal or tagged template edited by hand is refused at every later stage. Freeze re-runs the S6 comparison and does not trust the stored report.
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
20. **Leak rule.** Freeze guards whole values (one word or many), distinctive capitalised words, long digit strings and amounts taken from precedents and examples. It reads the template with runs joined and searches every file kept in the pack. The author may overrule a finding word by word with a recorded reason (`leak_ack`).
21. **Pending values.** The architecture governs: a render without `--draft` is refused while any value is pending. The overlay key `may_stay_pending` does nothing and draws a lint warning.
22. **Line order.** Applying a body gives the same job whatever the order of its lines; a value the body wrote for a field that ends closed is taken back and reported as rejected. A list line keeps the item it was written for.
23. **Computed gates.** A field behind a condition on a computed value is asked once the fields that value reads are answered, and those fields are gates: they need the user's words quoted. A computed value that reads a field it gates is a lint error.
24. **Computed arithmetic.** `+` with a quoted string joins text. Otherwise every operand needs a number, money or date type; adding untyped fields is a lint error, never a silent join.
25. **Batch rows.** A row is `ok` only when every line applied and every check is ok. A row with more or fewer cells than the header fails.
26. **Orphan files.** `finish` removes only the exact output names it can produce. A replay with a recorded output missing exits 12.
27. **Duplicate keys** in `coquill.yaml` are a lint error; in a YAML or JSON answers file the body is refused.
28. **Option wording.** An empty side of `wording` prints nothing; both empty is the default; two equal branches are refused at Gate 1. A whole-paragraph option with one empty side removes the paragraph.
29. **Occurrences** of a literal are whole words. "Every occurrence or only this one" is a closed vocabulary; any other answer is a gap.
30. **Nothing accepted.** Gate 1 fails when no row is accepted: a document in which nothing varies is not a template.
31. **Idle input.** A command that expects a body gives up after five seconds of silence; a body cut off before its end marker is refused whole.
32. **Empty-string tests.** A comparison with `''` says nothing about a field's type: it never makes it a yes/no field or a choice, and never stops other tests from doing so. A field tested only against `''` is text.
33. **Rules and unknown values.** An overlay rule is evaluated only when every part of it can be read. If any part reads an unanswered, pending, skipped or closed value, the rule is left unevaluated, except that a skipped value compared with `''` is read as the template reads it.
34. **Reworded text.** S6 accepts the author's own wording in place of the source's only for a blank form's bracket. A reworded clause in a precedent is an unexpected deviation for the author to decide.
35. **Sole paragraphs.** A whole-paragraph option on the only paragraph of a table cell, header or footer keeps the paragraph, empty on the empty branch. `x|iso` may be compared with a date.

## What the owner's checks mean for the build

- **Check 5 (question card).** A card takes at most 4 questions of 4 options; a skipped card returns no
  answer and names no question; free text comes back like a picked option; the host rewords question
  text. Ruling 12 (cards for two to four options) holds. The engine already checks every value against
  the option list. The skill now says a skipped card is no answer. Matching answers by position matters
  only if a card ever carries more than one question; the skill uses one.
- **Check 7 (permission prompts, Claude Code).** One saved rule narrowed to the engine's path covers every
  call form, here-documents and `--in` files included, so the fixed-prefix ruling holds and no one-line
  form is needed. The host suggests the far wider `python3 *`. For Stage 3's documentation: tell users to
  save the narrowed rule.
- **Check 4 (c) (app closed mid-run).** Quitting the app kills the running command and the session runs it
  again from the start. The job file is written whole (temporary file, then a link), verified by 290
  random kills. `start`, `set`, `finish` and the authoring commands replay a repeated turn. `fill` and
  `batch` do not: run twice, they make a second job and a second set of outputs. Nothing is overwritten
  or left half-written, but a retried `fill` leaves a duplicate. Recorded as a residual.

## Decisions for the owner

1. **More review before Stage 2.** Four code review passes found 8, 4, 6 and 4 blocking defects, and two re-checks of the fix rounds found 6 and 3 more, all introduced by the fixes. Everything that decides what prints or what is certified has now been read once, but the find rate never reached zero. The code not read line by line is listed under "Not reviewed" below.
2. **Hard rule 1.** Its middle sentence allows wording "suggested by the model and accepted", shown again at Gate 2; its last sentence says the model may "never draft" an option's wording. The build follows the first.
3. **Leak overrule.** Confirm that the author may overrule a leak finding with a recorded reason (ruling 20).
4. **Approval and the overlay.** Approval is tied to the template's hash, as the architecture says. An overlay edited after approval (a rule removed, a label changed) keeps its `ready` status. Should it drop to `needs_review` too?
5. **Non-Latin values.** T4a's bound of 12 engine calls for 10 messages does not hold for 80 fields of 40-character CJK values, because the token estimate is by bytes.
6. **Rules with a closed operand.** Should `check: "has_renewal and renewal_notice_days >= 30"` fire when `has_renewal` is no and the renewal field is therefore not asked? The build leaves such a rule unevaluated (ruling 33), so it never blocks; an author who wants it enforced writes it with `when: has_renewal`.

## Residuals (recorded, not blocking)

Rendering and templates:
- An answer written as `a {_{ b }_} c` is refused, not rendered literally.
- A block split by a hyperlink or smart tag is refused at render on the false branch, not at compile.
- A `w:sym` character or page break beside a block tag is dropped without lint.
- A computed text join with a number (`'Units: ' + qty`) and date arithmetic lint clean and are refused at render.
- A computed value over an optional or conditional field cannot be worked out when that field is absent; lint warns (OVL018) and the render is refused.

Jobs and files:
- A hand-edited job file is not detected as such; its values are validated against the template before rendering.
- A hand-edited compiled cache with its key left intact is trusted. A cache written by a different compiler is not.
- A boolean copied from another job into a text field is accepted as "needs confirming" and refused at `finish`.
- `fill` and `batch` are not replay-safe the way the interview commands are: a host that retries one after a kill makes a second job with its own outputs (check 4 (c)).
- `doctor` checks the whole library; there is no per-pack form.
- A resume in the middle of one conversation costs three engine calls beyond T4a's bound.
- T2 and T4a are measured with a bytes ÷ 3 estimator, not a tokenizer.

Authoring:
- `{%tc %}` column tags and text boxes stored in two copies are refused by the tagger.
- The leak check flags a place name that is part of a source value (for example "Singapore" in help text); the author overrules it.
- "Every occurrence" of a numeric literal also wraps it inside a grouped number (`100` inside `1,100`); Gate 1 shows the count.
- A bracketed inline option on a blank form, answered yes, is reported as an unexpected deviation at S6 (a safe refusal).
- S6 treats a missing or extra empty paragraph as known, and matches one-off text by its words without its position.
- S6 does not compare symbols, drawings, equations or footnote references, and treats differences in relationship and settings parts as format noise (read, not reproduced).
- The census, the tagger and the review copy find a document's parts by fixed file name, while the rest of the engine follows the package relationships. A document whose main part has another name is refused at intake.
- `find` judges a pack's status with its own code, more leniently than `start`; a hand-edited overlay can show `ready` in `find` and be refused by `start`.
- The paragraph model records no container for footnotes, endnotes and text boxes. An option on the only paragraph of a footnote is refused by lint at S5, as it always was.
- The leak check finds a value split across two paragraphs or table cells (a refusal the author overrules), misses a word split across two field-instruction runs, and does not search a kept file named `coquill_generated_*` or a UTF-16 readme.
- The interview does not show an escalate rule on `x != ''` for an optional field until that field is skipped or answered, although `finish` reports it. `x in ['', 'a']` on a skipped value is true in the template and unevaluated in a rule.

## Not reviewed line by line

Read by black-box verification and tests only, not by a code reviewer: `word/parts.py` (the walker),
`word/structure.py` lines 1 to 840, `protocol/text.py` lines 430 to 627, `authoring/extract.py`
(numbering), `authoring/align.py`, `authoring/brackets.py`, `lint/naming.py` outside lines 100 to 300,
`template/overlay.py` (`groups`, `hints`, `computed`, `rules`, `naming` in the merge), `upgrade/migrate.py`
apart from its entry path, and the commands not named in the history below. The three patches of §26
were not read by a reviewer after they were applied. Two are byte-identical to patches the reviewer
trialled; the third (paragraphs with no container) was checked by running the reviewer's probes on the
tree before the patch and after it: every table-cell and body case is unchanged, and only the footnote
case differs, back to what it was before the round. The whole suite was then run
under Python 3.11, 3.12 and 3.13.

## Suspected, not confirmed

Reviewers reported these from reading the code and could not reproduce them without a hand-edited
file, or did not try. They are not fixed and not tested. They belong with decision 1 (more review before Stage 2).

- The plan binding covers `plan.json` and `proposal.json` by hash, but not `candidates.json` or the
  extract files, which the plan is also computed from.
- The invariant check blanks planned and control paragraphs before its canonical comparison, so a
  bookmark, drawing or field instruction lost from a planned paragraph is checked only as text, run
  formatting and paragraph properties. The tagger refuses spans that touch such elements.
- A block condition on a paragraph never compares the plan's literal with the paragraph's text; the
  paragraph index was found to agree between extract and the tagger.
- S6 treats any difference in a relationship part, `settings.xml` or the content-types part as format
  noise, and a hyperlink's target lives in a relationship part. It compares formatting, numbering and
  paragraph properties only where the paragraph text is equal.
- In the leak check, item field names share one type map with top-level names, so a name collision
  could exempt a value from guarding.
- A pending value in a closed branch at a final `finish`, and a field whose condition reads a computed
  value built from that same field, were reasoned about and not run.
- A boolean copied between jobs reaches a text field as "needs confirming" (recorded above as a
  residual because `finish` refuses it).

## Owed outside this machine

- A real PowerShell run of the `--in` file transport (ENG-19).
- Microsoft Word opening the redline and the rendered probes (check 10, Stage 2 gate).
- The Open XML SDK validator (not set up).
- A model following the skill (T4b, T7, T8), which is Stage 2.

## Verification history

| Pass | Scope | Result |
| --- | --- | --- |
| Contract review | `engine/DESIGN.md` before any builder started | 15 findings, 8 blockers, all applied |
| Core 1 | Repair the core | 15 findings, 8 silent wrong output |
| Core 2 | After fixes | 10 of 15 fixed; 4 new |
| Core 3 | After fixes | 3 silent wrong output, 1 regression. Closed by the type rule (`e2d9f8b`) |
| Protocol 1 | Protocol and job file | 15 findings; T2 and T4a held only on tuned fixtures |
| Protocol 2 | After fixes | Five open items; all closed (`b8cb145`, `4ce6c65`) |
| Authoring 1 | Authoring, upgrade, CI, archive | 15 findings; holes in S6 and S7 |
| Authoring 2 | After fixes | Holes closed; S6 and the leak check refused faithful templates. Closed by §12.6a and §12.7a (`66d56a1`) |
| Design rules review | §4.3a, §12.6a, §12.7a before code | Applied |
| Code review 1 | render, values, expr, job, most of template, part of word, `finish`, `fill`, `batch` | 11 confirmed, 8 blocking. Fixed (`a420c37`, `564caa3`, `e3a6c7f`) |
| Code review 2 | authoring (proposal, tagger, invariant, redline, workspace), `adopt`, word helpers, `find`, protocol | 6 confirmed, 4 blocking. Fixed (`c60b06b`, `e7f5532`) |
| Code review 3 | The compiler's type resolution; the diff of the first fix rounds | 11 confirmed, 6 blocking (1 regression). Fixed (`a3fd0cc`, `c7303da`, `17d9a20`, `7490a26`) |
| Code review 4 | The diff of the later fix rounds; settling and acknowledgements; the "required" decision; the S6 comparison; the leak search | 11 confirmed, 4 blocking (2 from the previous round). Fixed (`23a96af`, `1a8a4b6`, `a97dd9f`) |
| Re-check 1 | The diff of that fix round only | 6 blocking, all regressions from the round (2 silent). Fixed (`e5dfe9d`, `e9d8c59`, `c263a82`) |
| Re-check 2 | The diff of those fixes only | 3 blocking, all regressions from fixes that went wider than their finding. Narrowed back by three minimal patches (§26), two of them the reviewer's own, verified by comparing its probes on the tree before the round and after |

How the fixes were made, after the early rounds overcorrected: each finding was first pinned as a test
ported from the reviewer's own reproduction, with a test for the legitimate input beside it; the rule was
written into `engine/DESIGN.md` (§21 to §26) before any code; then the owner of the file fixed it. Where a
builder's fix went wider than the finding it broke something beside it, so the last round was applied as
exact minimal patches. The
two classes that kept recurring were closed with generated tests instead of single cases: line order
(every shipped answers file shuffled under several seeds) and type classes (a walk over the whole filter
set against each kind of literal).

The verifiers' and reviewers' reproductions are kept as tests in `tests/verification/` (nine files,
271 tests). A finding that is still open is marked there as an expected failure, so the suite
fails the moment it is fixed and the marker has to be removed. Four markers remain: two owner decisions
(approval and the overlay; non-Latin values) and two residuals (the place-name leak case, the hand-edited cache).
