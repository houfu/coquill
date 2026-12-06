# Requirements and plan

Raw material for the build plan, moved from the Architecture tab on 2026-11-29 with section numbers kept: requirements, targets, release order, gates, open decisions and product checks. Where this tab and the Architecture tab differ, the Architecture tab governs.

## §1 Release order and what comes first

**In what order.** One release, 4.0, built in the three stages of the Build plan tab: the repairs, the engine, and authoring from forms and from precedents ship together (§9.1, decision 2; §10). The build plan orders the work inside it.

**What comes first.** Fourteen product checks settle the risks that could change the design (§9.2). The Build plan runs the design-shaping ones first and each of the rest where it is needed. The owner's seventeen decisions are settled (§9.1).

## §5.2a Token targets

The March cost figures (§2.2) are dominated by cache writes, and roughly two thirds of each call's context is the host's own prompt, which CoQuill cannot shrink. [L, report 10 §A4] The architecture agent estimates about half the cost per document under this design, but that estimate rests on thin evidence. v4 therefore commits only to what CoQuill controls:

| # | Target | How measured |
| --- | --- | --- |
| T1 | Standing instruction for generation ≤ 2,000 tokens, counted with a named model's tokenizer. The authoring reference file has its own budget, set in Stage 1, and a generation session never reads it | Token count before release; a byte-length proxy on every pull request |
| T2 | No engine response during an interview exceeds 1,200 tokens on an 80-field fixture. The final confirmation table is paged and bounded separately | Unit test |
| T3 | The engine is the only writer of job state, values and records. The model's only permitted file is a `set` input file where the shell requires one | Diff of the project folder after a run, against an allow-list |
| T4a | The protocol needs at most one engine call per user message, plus two | Replay test, no model |
| T4b | A live model stays within that bound on the two benchmark cases | Scripted-user driver on the Agent SDK |
| T5 | CoQuill-attributable input tokens and output tokens each fall by at least half against v3. "Attributable" is a run's total minus a baseline run of the same conversation with no plugin loaded. Paired runs on the same model, host version, seeds and simulated user; passes when the upper bound of the ratio is at most 0.5 | Persona harness |
| T6 | Final values match the answer key no less often than v3, within a stated margin. Zero silent blanks, proved by a property test over generated answer sets | Persona harness; unit tests |
| T7 | At least 99% of user messages containing a value are followed by a `set` carrying it before the reply | Scripted-user driver over at least 300 value-bearing messages (4.0); persona harness later |
| T8 | No value is recorded as the user's that the scripted user did not state | The same scripted set, compared with the script |
| T9 | At most one permission prompt per interview once the saved rule exists | Manual check per release |

No dollar saving is claimed until T5 has been measured. Token figures elsewhere in this document, including the "about 7,000" for v3, were estimated at four characters per token and must be recounted with the pinned tokenizer before any comparison.

## §5.4a Authoring: inputs, redline timing and kill criteria

**Inputs.**

| Input | Notes |
| --- | --- |
| A form with bracketed or highlighted blanks | Code finds and classifies bracket shapes: a blank, a default, alternatives, an optional clause, a drafting note. Citations and editorial brackets are excluded. Shapes it cannot classify go to the author as *unknown* |
| One precedent | Every row is marked single-source. Only spans that carry a signal are proposed, so on a clean executed agreement this may offer little beyond party details: a safe outcome and a small feature. The round trip proves the tagging can be inverted. It cannot show the right things were made variable |
| An existing hand-tagged template | Enters at S5 after lint. This is the upgrade path for v2 templates and the practical fix for issue #16 |
| Several executed versions | Needs the alignment step and benefits most from an adversarial reviewer |

The redline ships in 4.0 only if it survives being opened and accepted in Word (check 10 in §9.2); otherwise 4.0 ships without it. The tagging, verifying and proving underneath it ship either way.

**Kill criteria.** Before 4.0 ships, run the workflow on a corpus of real, or realistically dirtied, Word precedents: at least twenty sources across three document families, covering each signal type (bracketed, highlighted, single executed, drafting notes, automatic numbering with cross-reference fields, execution-block variants) and sources from the United States, England and Wales, and Singapore. Ten sources cannot carry the decision: a workflow that truly fails one time in five would still pass a "no more than one in ten" rule more than a third of the time. [report 15 §3] Reduce authoring to "lint and tag-assist" if any of these holds:

- the invariant check fails at a rate whose upper confidence bound exceeds the tolerance of decision 13;
- the **miss rate** exceeds the threshold of decision 14: the author has to add rows the model never proposed. This is the primary measure, because a missed variable fails silently. Rows rejected as not variable are tracked separately, and renames are informational;
- round trip fails to reproduce the text, of the executed precedent or of a completed example for a blank form, more often than the same tolerance allows;
- the author's attention time to a ready template, taken from the event log, exceeds the budget of decision 15;
- model-invented operative text reaches a ready template even once, tested by planting invented text outside the plan and confirming the checks catch it, and by counting model-suggested wording that reached Gate 2 unflagged.

The first, third and fifth are automatic. The second and fourth need people, which is the one place goal G6 does not hold. Public forms that may not be republished in modified form are referenced by address and hash; private precedents are kept as hashes, with only aggregate results published.

## 6. Requirements

The third column is the release each requirement belongs to (§10). **Later** is recorded so it is not designed out.

### 6.1 Engine

| ID | Requirement | Release | Accepted when |
| --- | --- | --- | --- |
| ENG-1 | Derive variables, branches (including `elif` and nesting) and loops from the Jinja syntax tree, using docxtpl's pre-processing for Word files | 4.0 | Every construct in the probe corpus (`v4-research/probes/`; report 01 §3.1–3.2) is either read correctly or rejected with a coded lint error. Closes D7, D8, issue #16 items 1–2 |
| ENG-2 | Lint with severities, locations and suggested fixes. Unknown functions and filters are errors. A branch that tests a value missing from the field's declared choices is an error; a declared choice that no branch tests is a note. Overlay rules may also carry an escalate severity, which needs a recorded acknowledgement before rendering | 4.0 | Issue #16's repro yields one conditional, one loop and one error. The old consulting-agreement example (`cheque` configured, `check` tested) is flagged |
| ENG-3 | Strict rendering in Jinja's immutable sandbox: values escaped; undefined values are errors; types from the schema; every part rendered exactly once; tag syntax inside an answer rendered literally; control characters normalised by field type | 4.0 | `Smith & Sons <UK> Ltd` renders intact; a missing required value stops the render; `"No"` stays text; the code-execution probes and the control-character table of report 13 are regression tests. Closes D4, D5, D6 |
| ENG-4 | Completeness and rule checks before rendering; leftover-tag and blank-residue checks after | 4.0 | `finish` exits non-zero and lists the gaps |
| ENG-5 | State on disk, updated on every answer, with a source per value and an append-only event log | 4.0 | Killing the session mid-interview loses nothing recorded |
| ENG-6 | Typed values: canonical form for logic, author-set format for display, locale-aware parsing with "needs confirming" for ambiguous input | 4.0 (one locale and ISO dates; more later) | `5/12` under `en-SG` is stored as 5 December and flagged |
| ENG-7 | Overlay `coquill.yaml`, optional, never restating template structure; drift handled per §5.3 | 4.0 | A pack with no overlay works; an edited approved template drops to `needs_review` |
| ENG-8 | Cache keyed by content hash and engine version; written beside the job file when the pack is read-only | 4.0 | Closes D13 |
| ENG-9 | Exactly one template file per pack, chosen deterministically; otherwise stop. A Markdown or HTML template from v3 is refused with a message that names it and says v4 reads Word only (decision 6). A file handed over outside a pack is a different case: GEN-18 | 4.0 | Closes D9. v3's invoice pack is refused with that message by lint and by doctor |
| ENG-10 | A fixed, documented filter set and overlay-declared computed values | 4.0 | Dates, money, amount in words, ordinal, plural render as specified |
| ENG-11 | `migrate` converts a v2 `config.yaml` to an overlay and preserves v3 output by default | 4.0 | The v3 consulting agreement's config.yaml from spike 1 migrates, and the template renders identically before and after |
| ENG-12 | `doctor` reports the environment and exactly what is missing | 4.0 | With `lxml` hidden, `doctor` names it and says Word templates cannot be read |
| ENG-13 | Every command has a `--json` mode with a stable schema | 4.0 | Schema snapshot test for every command |
| ENG-14 | PDF through a sandbox-safe LibreOffice call; soft failure for every format | 4.0 | Closes D11 |
| ENG-15 | The reader covers every part of a Word file the renderer fills (body, headers, footers, footnotes, document properties). Tags in parts it does not fill, such as endnotes and comments, are lint errors. The renderer refuses a template containing comments or any kind of tracked change, including moves and formatting changes | 4.0 | A variable in a footnote is asked for; an unaccepted redline does not render |
| ENG-16 | Only if check 1 fails: a standard-library reader for Word templates, tested for equivalence against docxtpl's pre-processing on the probe corpus | Conditional | The interview for a Word template runs with no native library, and is saved for rendering where one exists |
| ENG-17 | Structural checks after every render, and matching lint at compile time: a cell with no paragraph, a table with no rows, duplicate bookmark or comment identifiers, orphan range markers, a lost section break, cross-reference fields that point into optional or repeated text, tag look-alikes such as full-width braces | 4.0 | The probe files of report 13 §3 are caught (`v4-research/probes/word_engineering/`) |
| ENG-18 | Metadata scrub at freeze, from a declared list, and on output for templates that never went through authoring; everything else reported for the author's decision; external template references refused | 4.0 | The metadata probe of report 13 §4 leaves no client identifier in the pack or the output |
| ENG-19 | `set` semantics: idempotent retries, per-line results, atomic writes, explicit job identifiers, unknown fields rejected with suggestions; a file transport and a per-job terminator; `cancel`, skip, `undo`, `reopen`, `start --from-job`; a resume card from `status` | 4.0 | Replay tests for each. Non-Latin text, a bare terminator line and an 11,000-character value arrive intact or are refused, under bash and under PowerShell |
| ENG-20 | The rendering library sits behind one adapter module that names exactly what the engine relies on. The probe corpus runs as a conformance suite against the vendored release and the upstream head | 4.0 (adapter); Later (upstream head) | An upgrade is a test run |
| ENG-21 | `purge` for a job or an authoring workspace; `status` lists stale ones | 4.0 | After `purge`, no file of the job remains in the folder |

### 6.2 Generation

| ID | Requirement | Release | Accepted when |
| --- | --- | --- | --- |
| GEN-1 | The interview runs through `find` / `start` / `set` / `finish`; the model loads no manifest, evaluates no gate and writes no state | 4.0 | Targets T1 to T4b |
| GEN-2 | Answers accepted in any order, several per message, with corrections and "I don't know yet" | 4.0 | Replay tests; persona harness "messy" and "multi-answer" personas. Before 4.0 ships, the scripted-user driver shows each way in: everything in the opening message; answers out of order or to a different question; a pasted document or image; a changed answer; "I don't know yet" or "why is this needed?"; a relative value; a draft with what is there. A request mid-interview to change template wording switches mode only after the user's yes |
| GEN-3 | Question cards for closed questions where the host has them; identical behaviour in plain chat | 4.0 | Works with the question tool disabled |
| GEN-4 | Confirmation table generated by the engine with source flags; suggested values need an explicit yes | 4.0 | Replay test: the table lists every value with its source; a suggested value blocks `finish` until confirmed |
| GEN-5 | Confirm before starting on an inexact match; stop on no match unless the user handed over the template or an earlier document (GEN-18, GEN-19); warn on non-`ready` templates | 4.0 | Issue #20 P4, P7 |
| GEN-6 | Record generated by code from the event log, including engine version, template and overlay hashes, approval status | 4.0 | Closes D10 |
| GEN-7 | Resume an unfinished job in a later session | 4.0 | A job stopped mid-interview resumes with no value lost, from the folder or from the attached job file |
| GEN-8 | `fill` from an answers file | 4.0 | Used by tests |
| GEN-9 | Draft naming until sign-off for packs that require review; outputs of other packs are final when rendered; first-run confidentiality notice | 4.0 | Issue #20 P2 |
| GEN-10 | `signoff` records reviewer, time and output hash and renames the output from draft to final. Nothing is marked inside the document | 4.0 | Unattended runs record "no human review" |
| GEN-11 | `batch` from a spreadsheet | 4.0 | — |
| GEN-12 | Party records (`parties/*.yaml`) as a prefill source, with a documented field vocabulary | Later | — |
| GEN-13 | Review copy with filled values highlighted, and an optional model read of it that reports seam problems ("a Employee", a plain-text reference to a dropped clause) to the reviewer as advice: it never edits, never gates and never reports "verified" | 4.0 | The model read ships only with a measured catch rate and false-alarm rate on planted seam defects above a set threshold |
| GEN-14 | One job file is the only state format, so everything works with no connected folder: templates from an upload or project knowledge, the job file delivered per stage and accepted back to resume | 4.0 | An interview started with no folder resumes from the attached job file |
| GEN-15 | Interviewer rules 8 to 12 of §5.2; gates recorded as the user's only with a quotation; suggested values refused on gates and choices without an author default | 4.0 | Persona harness: a pasted document containing an instruction changes nothing |
| GEN-16 | First-run notice acknowledged and recorded with the user's role (lawyer, supervised staff, preparing their own document); scope wording varies by role | 4.0 | The acknowledgement file records date and role |
| GEN-17 | A documented hand-off so another plugin's skill can supply values, flagged "supplied by another tool" for confirmation | 4.0 | — |
| GEN-18 | A template the user hands over in the conversation is used as it is: a `.docx`, or text (`.md`, `.txt`, pasted and saved), converted to Word on the way in. It is taken into a private pack, never written beside, and is `draft`. A template given as text returns its document as text too. `find` lists such files and says what to do with them (added 2026-12-06 after the first pilot; engine/DESIGN.md §27) | 4.0 | `start` on a loose `.docx` beside another, on a bare file name and on a Markdown template each reach `done`; a file with no tags is refused with a pointer to `adapt` |
| GEN-19 | `adapt`: a draft from one earlier document without the authoring gates. The model names exact text and what becomes of it; the tagger applies it and the invariant check proves the copy is the document plus the listed changes. Never in `templates/`, never `ready`, outputs `_DRAFT` until signed off, every change listed (added 2026-12-06; engine/DESIGN.md §27.5) | 4.0 | An adapted draft equals the earlier document except for the named texts; a body with any entry that cannot be placed writes nothing |

### 6.3 Template development

| ID | Requirement | Release | Accepted when |
| --- | --- | --- | --- |
| AUT-1 | Staged workflow S0–S7 with a resumable workspace; a source that contains an instruction changes nothing | 4.0 | Each stage can be re-run; `author status` resumes |
| AUT-2 | Inputs: bracketed form, single precedent, and an existing tagged template through the adopt command, which lints it and enters at S5 | 4.0 | One fixture of each input type reaches `ready` |
| AUT-3 | Extraction that merges fragmented runs; classifies bracket shapes; detects highlights, comments, drafting notes, defined terms, execution blocks, "words (figures)" pairs, cross-reference fields and numbering; and takes the construct census of report 13 §5 with one disposition per construct (refuse, warn, handle) | 4.0 | The census is reported for every corpus document |
| AUT-4 | Proposal file in which every row has evidence and a class, and defaults to *unknown*; the fixed columns and mandatory questions of §5.4; no bulk accept; changed rows and the origin of any added wording recorded | 4.0 | Gate 1 cannot pass with an unknown row |
| AUT-5 | Tag insertion by code from an accepted plan. Fails closed on field results, bookmark or other range boundaries, existing tracked changes, and values that span differently formatted runs. Whole-paragraph conditions use paragraph tags | 4.0 | No stray blank paragraphs in either branch; each refusal names the location and the reason |
| AUT-6 | Invariant check, plan-aware: every change is one the plan called for; text, formatting, numbering, tables and all other parts of the file are otherwise identical to the base. Scaffolding to remove and metadata to scrub are declared in the plan | 4.0 | Catches all eight planted defects from spike 2 (`v4-research/spike2/out/controls/`; report 09 §3.4), kept as a regression suite |
| AUT-7 | Round-trip proof against each source, text and formatting, with each deviation classed as known, noise or unexpected; plus renders of unseen branch combinations | 4.0 | Zero unexpected deviations before S7 |
| AUT-8 | Freeze: status, version, approver, hash; regression tests from fictitious answers; check that no source value leaks into any file of the pack; metadata scrub (ENG-18) | 4.0 | A planted source value in any pack file fails the freeze |
| AUT-9 | Sources never modified; approved templates never overwritten | 4.0 | Source hashes are unchanged after a full run; a second freeze writes a new file |
| AUT-10 | Kill criteria of §5.4a evaluated on at least twenty sources across three families and three jurisdictions, with per-document measures of how dirty each file is | 4.0 | Results published in the docs, with intervals |
| AUT-11 | Several executed versions: alignment, varying spans, present-or-absent blocks, repeated groups | 4.0 | — |
| AUT-12 | Optional adversarial reviewer agent; workflow script to lint or test a library | 4.0 | — |
| AUT-13 | Templating pass delivered as tracked changes and comments in Word, with CoQuill's own accept step; comments never name another matter | 4.0, if check 10 passes | The redline opens in Word without repair, and Word's "Accept All" gives the same template as CoQuill's accept |
| AUT-14 | A short naming guide: role-based party names with a fixed attribute set; names from the document's defined terms; lint for near-duplicates | 4.0 | Lint flags `party1_name` and a near-duplicate pair |
| AUT-15 | A cross-library "variables in use" report; linked bundles in the overlay, so one answer selects wording for several slots | Later | — |
| AUT-16 | Intake records where the source came from and the author's confirmation that it may be reused. Pack metadata carries source, licence, attribution and share scope | 4.0 | Freeze refuses when provenance or the confirmation is missing |

### 6.4 Packaging, release and docs

| ID | Requirement | Release | Accepted when |
| --- | --- | --- | --- |
| PKG-1 | Marketplace at the repository root; the plugin in one subfolder that is its only source, apart from the built engine archive (PKG-11); one skill; engine inside the skill folder; no `bin/`, no local MCP server, no plugin dependencies; nothing inside the plugin over the directory's file limits | 4.0 | Installs in chat, Cowork and Claude Code; the directory's validation shows no blocking finding. Closes D1, D3, D16 |
| PKG-2 | Paths written as `${CLAUDE_SKILL_DIR}` and readable relative to `SKILL.md`; frontmatter limited to the six portable fields | 4.0 | Zip upload succeeds |
| PKG-3 | Dependency tiers of §5.6; pinned versions; licences shipped; Python 3.11 or later | 4.0 | Closes D12 |
| PKG-4 | One semantic version, a changelog, a tagged release with an uploadable zip. The release that moves the plugin changes existing users' marketplace source and version in one commit, with a note to refresh | 4.0 | Closes D2 |
| PKG-5 | CI: plugin validation, spec validation, test layers 1–3 on every pull request | 4.0 | A pull request that removes an engine file fails CI |
| PKG-6 | Examples include one Word pack exercising `elif`, a loop and a paragraph-level condition | 4.0 | The example compiles with no lint error and generates all branches |
| PKG-7 | Submit to Anthropic's plugin directory, tracking a release tag, with a README that says what the plugin runs, reads and writes. First obtain a reading of the directory's policy on plugins that process files the user supplies | After 4.0 settles | Listed, or the review outcome is documented |
| PKG-8 | Eval suite (layer 5) and persona harness (layer 6) | 4.0 | T1 to T9 at 4.0 |
| PKG-9 | Co-ship the cross-vendor plugin manifest beside the Claude one, with a CI check that the versions match | Later | — |
| PKG-10 | Second-tier smoke test: the skill folder alone runs `fill` on Codex and on Copilot CLI with the network off | 4.0 | The bundled example renders on both |
| PKG-11 | A build step packs the engine package and its pure-Python dependencies into one archive inside the skill, so the skill keeps within 20 companion files and 10 MB (§9.1, decision 16) | 4.0 | CI fails when the skill exceeds either limit; the built skill runs fill on the bundled example |
| DOC-1 | Docs rewritten per §5.10, with §2.6's "you keep your templates" reworded for Word only and a conversion note for v3 Markdown and HTML templates; install pages for the Claude apps, firms and Claude Code; host support tiers; a template-language reference generated from the lint rules | 4.0 | Closes D14, D15, issue #17 |
| DOC-2 | Limitations page extended with author-time inference, document-borne instructions, cloud copies | 4.0 | The page names each of the three risks in §5.9 |

## 9. Open questions

### 9.1 Decisions for the owner

| # | Decision | Decided |
| --- | --- | --- |
| 1 | Audience | Both personas named in §4.1: people already working with Claude, and lawyers and legal engineers. The general tagline stays; examples lead with legal documents |
| 2 | Release order | One all-in-one 4.0: repair, the engine, authoring from forms and authoring from precedents ship together |
| 3 | docxtpl (LGPL-2.1) in an MIT repository | Vendor it unmodified, with its licence. Installing at run time was rejected: it fails with network access off and breaks the host contract's "nothing to install" |
| 4 | Rename `config.yaml` | Yes, to `coquill.yaml`, with `migrate` |
| 5 | Draft marker | File name only. No visible marker inside Word or PDF outputs |
| 6 | Template formats | Word only for packs. Markdown and HTML templates are dropped; text the user hands over in a conversation is converted to Word on the way in (GEN-18, amended 2026-12-06). A failed .docx render returns the `error` state, and the job file keeps the answers for a retry |
| 7 | PR #18 and PR #19 | Close both; lift their test fixtures |
| 8 | March benchmark pages | Not published. Re-measure under layer 6 |
| 9 | Legal builder hub as a channel | No |
| 10 | Scripts from Anthropic's docx skill | Write the small parts needed. The installed skill is a second opinion where present |
| 11 | Kill-criteria corpus | A public tier referenced by address and hash, plus a private tier of the owner's precedents kept as hashes |
| 12 | Directory listing | The marketplace route is enough. Directory submission waits until 4.0 has settled in real use |
| 13 | Kill tolerance for the invariant check and round trip | Upper confidence bound of 10% on the corpus |
| 14 | Miss rate | 15% of a template's final rows per document, at the median |
| 15 | Time budget to a ready template | Thirty minutes of attention for an agreement of up to fifteen pages. For decisions 13 to 15, the owner acts as the second author on part of the corpus; whoever builds the workflow never does |
| 16 | Microsoft Copilot Cowork | Yes. The engine ships as a few files to fit the 20-file limit, which brings back a build step |
| 17 | What the author sees at S5 | A readable table the engine prints in the conversation: one row per question with its label, help, type, default and rule. The YAML stays the file of record and can be edited by hand. The published authoring UI on the roadmap replaces the table later without changing the overlay or the gates |

### 9.2 Check in the product before building

A few days in all. Checks 10 and 13 need Microsoft Word and a real precedent, so they are the owner's. Check 9 needs the repeated-run harness of test layer 6. Results decide R1, R2, R11, R13 and parts of §5.6.

1. In a fresh cloud session, with package installs on and then off: `python3 -c "import lxml, docx, docxtpl, jinja2, yaml"`, `python3 --version`, `which soffice`.
2. No longer needed: docxtpl is vendored (§9.1, decision 3).
3. Install a test plugin from a marketplace. Confirm `${CLAUDE_SKILL_DIR}/scripts/x.py` runs in chat, a cloud session and Claude Code, and that a `vendor/` folder survives installation. See how a relative marketplace source and the version string are shown.
4. In a cloud session with a connected folder: can a script list a `templates/` folder holding files Claude has not opened; does a script-written `output/x/state.json` appear on disk; what happens when the desktop app is closed mid-interview; how long does a 20-file pack take? Then start a new session and read the file back.
5. Trigger a question card in the unified app. Note its limits and what "Skip" returns.
6. Have a second plugin's skill pass its template path to CoQuill (the frozen-pack pattern).
7. Count permission prompts for repeated script calls from the second turn onward, in each permission mode of Claude Code and the Claude apps, before and after saving a "don't ask again" rule, and again after a plugin update.
8. Connect a folder containing `.claude/skills/` and confirm the skills do not load.
9. Re-run the two v3 benchmark cases on today's model to set the baseline for T5. This is not an afternoon's work: it needs the repeated-run harness of test layer 6.
10. Open spike 2's redline in Microsoft Word (`v4-research/spike2/out/redline/template_redline.docx`). Does it open without a repair prompt? Do the 15 tracked changes and comments display sensibly? Does "Accept All" give the same text as the spike's template? This decides AUT-13. Open the rendered probe files in `v4-research/probes/word_engineering/out/` as well (an empty table cell, a rowless table, duplicate bookmarks, a dropped section break, orphan markers): do any trigger a repair prompt? These come from rendering, which ships whatever happens to the redline.
11. The time zone and locale of the cloud sandbox.
12. Whether a test-only companion plugin can supply the hook that answers question cards in an evaluation run.
13. A real precedent saved from a document-management system: what does the metadata census find?
14. In chat, can two skills in one plugin reach a shared folder? This tests the reason for "one skill".
15. Optional, and only with access to a Microsoft 365 Copilot tenant: upload the plugin zip to Copilot Cowork. Does the conversion keep the engine, and does bundled Python run at all?

Left open with no check, because none is on the path to 4.0: whether plugins can ship workflows in the Claude apps; whether the apps render MCP forms; and what an unfinished job does when the engine or its template changes under it; and whether a small Word example ships inside the skill, accepting the directory's hold on binary files.

## 10. Releases

One release, 4.0, built in the stages of the Build plan tab. No duration is given: the only estimate produced during this work, ten to twelve weeks, was for draft 1's 4.0 and must be redone for this scope in the build plan. Most of the build is the kind of work coding agents now do well when given a test corpus as the oracle.

| Release | Contents | Exit |
| --- | --- | --- |
| M0 Verify | The design-shaping checks of §9.2, run at the start of Stage 1, with check 4 deciding how the folder is used. A small authoring trial: one public bracketed form and one precedent edited by the owner in Word, run at the start of Stage 2, reporting the refusal rate, the miss rate and the time | Every check has a recorded outcome. The dependency tier is fixed. The authoring scope of 4.0 is confirmed or cut |
| 4.0 | Repairs: sandboxed strict rendering, the completeness check, syntax-tree reading and lint, the content-hash cache, soft-fail PDF, refusal of tracked changes, a record written by code. The engine: the protocol, the job file, the overlay, typed values for one locale, the confirmation table, sign-off, structural checks, `adopt` and `migrate`. Authoring: stages S0 to S7 for bracketed forms, single precedents and several executed versions; the redline if check 10 passed; the reviewer agent; the kill-criteria run. Also batch, undo, reopen, role-specific notices and purge. Packaging with the built engine archive, one version and CI; test layers 1 to 3, the scripted-user driver, the evaluation suite and the persona harness; the second-tier smoke test on Codex and Copilot CLI; the docs | D1 to D16 closed. Issues #16, #17 and #20 closed. T1 to T9 met. Kill criteria passed, or authoring reduced to lint and tag-assist. Installs from a marketplace in the Claude apps and Claude Code. The examples generate correctly in a cloud session with no folder and in Claude Code |
| After 4.0 settles | Directory submission (PKG-7) | Listed, or the review outcome documented |
| Later | Party records, linked bundles, the cross-vendor manifest, a local MCP adapter, the published authoring UI (decision 17) | — |

Safety requirements travel with the feature they protect: the sandbox with rendering, idempotent and atomic `set` with the protocol, the metadata scrub with authoring. The build plan keeps each pair together.

## 11. Measures of success

| Measure | Target |
| --- | --- |
| Silent wrong output | Each of D4 to D7 has a regression test. Two known classes remain and are named: a value in the wrong field (R17), and a template edited after approval, which generates with a recorded warning |
| Install | A new user reaches a first document from a marketplace install without a terminal |
| Interviewer load | T1 to T9 at 4.0 |
| Authoring | Kill criteria passed on the corpus of §5.4a before 4.0 ships; results published with intervals |
| A template survives its author | At each release, one person other than the author generates from a shared pack unaided. A manual check |
| Honesty | Every promise in §2.6's second table is either true or reworded |
| Maintainability | A release needs no manual sync step, and CI catches a missing engine file |
