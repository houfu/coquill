# CoQuill v4 engine: Stage 1 design contract

Status: frozen for Stage 1 builders, 2026-11-30; amended 2026-12-01 after independent review (15
findings) and product check 1; amended again 2026-12-01 to match wave 1 as built (§17 lists what changed). Governs: `coquill_v4_prd/01-architecture.md`.
Source of truth for shapes: the dataclasses in `engine/coquill_engine/schema/`, the registry in
`lint/registry.py`, the codes in `errors.py` and the parser in `cli.py`. This document explains them
and fixes the behaviour around them. Where this text and those files disagree, the files win and this
text is fixed. Section 15 lists where the PRD left a choice open or contradicted itself.

Contents: 1 Layers and import rules · 2 Module map · 3 Shared types · 4 Compiled template and cache ·
5 Expression model · 6 Lint · 7 Overlay · 8 Typed values and filters · 9 Job file · 10 Protocol
(`set` grammar, responses, budget) · 11 CLI, errors, exit codes · 12 Authoring workspace ·
13 Requirements map · 14 Work packages · 15 Conflicts and assumptions · 16 Things builders get wrong ·
27 Templates and earlier documents the user hands over.

---

## 1. Layers and import rules

```
cli.py ─► commands/* ─► job/*, render/*, template/*, authoring/*, upgrade/*, protocol/*
                         │            │                     │
                         ▼            ▼                     ▼
                     values/*,  expr/*,  lint/*,  word/* (the Word boundary)
                         └──────────► schema/*, errors.py, util.py, paths.py, context.py
```

| Rule | Detail |
|---|---|
| R1 Import cleanly with stdlib alone | Every module must import with only the standard library on `sys.path`. `tests/unit/test_skeleton.py` imports the whole package in a fresh interpreter without `vendor/` and fails if `lxml`, `docx`, `docxtpl`, `jinja2`, `yaml` or `markupsafe` got loaded. Import those **inside functions**. |
| R2 The Word boundary | Nothing outside `coquill_engine/word/` imports `lxml`, `docx` or `docxtpl`. Inside it, `word/adapter.py` is the only importer of `docxtpl` and `docx` (ENG-20) and `word/ox.py` the only importer of `lxml`. |
| R3 The protocol layer needs no native code | `job/*`, `protocol/*`, `paths.py`, `util.py`, and the commands `start`, `set`, `status`, `explain`, `skip`, `undo`, `cancel`, `reopen`, `resume`, `notice`, `find` use stdlib + vendored Jinja2/PyYAML only. They read the compiled cache; only a cache miss calls the reader (`word.reader_for()`), which needs lxml unless ENG-16 is built. |
| R4 One Jinja environment | Only `expr/environment.make_environment()` constructs a Jinja environment. Compiler, gate evaluator, rules, computed values, naming and renderer all use it (§5). |
| R5 Schemas are frozen | `schema/*`, `errors.py`, `yamlio.py`, `lint/registry.py`, `cli.py`, `context.py` and `protocol/jsonfmt.py` belong to no builder. Changes go through the coordinator. |
| R6 Package data | Never build a path from `__file__` to read package data: the engine runs from `scripts/coquill.pyz`. Use `importlib.resources.files("coquill_engine")`. This also bites python-docx (its default template is read from disk; never call `docx.Document()` without a path) (R18). |
| R7 Python 3.11 | No PEP 695 syntax, no `itertools.batched`, no nested same-quote f-strings, no 3.12+ stdlib. Black style. |
| R8 Deterministic | Time comes from `context.RunContext.now` / `util.utc_now_iso()`, both honouring `COQUILL_NOW`. Never depend on `os.listdir` order: sort. |
| R10 YAML | Every YAML read goes through `yamlio.load` (strings only, §8.6). Never call `yaml.safe_load`. |
| R9 Writes | The engine writes only: the job folder, the authoring workspace, the pack's `.coquill/` cache (or the fallback cache), the notice file, `<root>/.coquill/scratch` (the scratch marker), `<root>/.coquill/inbox/` (deleting ingested files), `<root>/.coquill/packs/` (the private packs of §27), and (at freeze) the pack. Every state file goes through `util.atomic_write` (T3). |

## 2. Module map

Owner codes refer to §14. "Frozen" = no builder. Signatures are in the stub files; the stubs' docstrings
are part of this contract.

### 2.1 Top level

| Module | Responsibility | May import | Public API |
|---|---|---|---|
| `__init__.py` (frozen) | Version and schema identifiers | — | `ENGINE_VERSION`, `COMPILED_SCHEMA`, `OVERLAY_SCHEMA_VERSION`, `JOB_SCHEMA`, `WORKSPACE_SCHEMA`, `RESPONSE_SCHEMA` |
| `__main__.py` (frozen) | `python -m coquill_engine` | cli | — |
| `cli.py` (frozen) | argparse for every command; lazy dispatch to `commands.<module>.run`; prints one response; maps errors to exit codes; UTF-8 stdout | stdlib, errors, schema, protocol, context, paths | `build_parser()`, `main(argv) -> int`, `COMMANDS` |
| `errors.py` (frozen) | Error taxonomy (§11) | stdlib | `ExitCode`, `CoquillError` and subclasses, `not_implemented(what)` |
| `context.py` (frozen) | Per-call context | stdlib, paths | `RunContext(paths, now, stdin, json, argv)` |
| `paths.py` (WP-E) | Project root discovery, connected vs scratch, well-known paths, id classification | stdlib | `discover(project, cwd=None) -> ProjectPaths`, `job_dir`, `job_file`, `workspace_dir`, `classify_id(id) -> "job"/"workspace"/"invalid"`, `pack_slug(name)`, `JOB_ID_RE`, `WORKSPACE_ID_RE`. `template_search` = the project's `templates/` only (plus an explicit path given to a command); no bundled examples ship inside the skill in Stage 1 |
| `yamlio.py` (frozen) | The only YAML reader/writer: string-only scalars (§8.6) | PyYAML (lazy) | `load(text)`, `dump(obj)`, `to_bool(v, where=)`, `to_int(v, where=)` |
| `util.py` (WP-E) | Hashing, atomic writes, file locks, clock | stdlib | `sha256_bytes`, `sha256_file`, `atomic_write(path, data)`, `FileLock(path, command=)`, `utc_now_iso()`, `temp_file_of(name)`, `writer_gone(path, pid)` |

### 2.2 Subpackages

| Module | Responsibility | May import | Public API |
|---|---|---|---|
| `schema/_base.py` (frozen) | One serializer for all shapes | stdlib | `to_jsonable`, `from_jsonable(cls, data)`, `dumps`, `loads(cls, text)` |
| `schema/common.py`, `lint.py`, `compiled.py`, `overlay.py`, `job.py`, `setinput.py`, `response.py`, `reader.py`, `authoring.py` (frozen) | The shapes of §3 | stdlib, schema | dataclasses and enums |
| `lint/registry.py` (frozen) | Every lint code with severity, stage, message, fix, requirement IDs | schema | `REGISTRY`, `get(code)`, `make(code, location=, subject=, severity=, **data) -> Finding` |
| `lint/runner.py` (WP-B) | Run all lint stages over a pack or library | template, lint | `lint_pack(pack_dir, project_root=) -> LintReport`, `lint_library(dir) -> list[LintReport]` |
| `lint/naming.py` (WP-B) | AUT-14 naming lint | stdlib, schema | `lint_names(fields, library_names=) -> list[Finding]`, `suggest_name(name)`, `PARTY_ROLES`, `PARTY_ATTRIBUTES` |
| `expr/model.py` (WP-A2) | Restricted expression AST, canonical source, plain-words description | stdlib (Jinja2 lazily for `parse`) | `Expr`, `UnsupportedExpression`, `from_jinja`, `parse`, `to_source`, `names`, `ref`, `conj`, `disj`, `negate`, `describe` |
| `expr/environment.py` (WP-A2) | The single sandboxed environment | Jinja2 (lazy), values | `make_environment(purpose=)`, `ALLOWED_TESTS` |
| `expr/evaluate.py` (WP-A2) | Tri-state truth and values, by Jinja itself | expr, schema | `Truth`, `truth(expr, context, answered=)`, `truth_for_item(expr, context, answered=, list_name=, index=, loop_var=)`, `value(expr, context)`, `reachable(compiled, context, answered)` |
| `values/types.py` (WP-A1) | Short codes, suffix rules, limits | schema | `SHORT`, `SUFFIX_TYPES`, `BOOLEAN_PREFIXES`, `MAX_VALUE_CHARS` |
| `values/normalise.py` (WP-A1) | Control characters by type | stdlib | `normalise(text, ftype) -> Normalised`; raises `EncodingRefused` for NUL, U+FFFD or a lone surrogate |
| `values/parse.py` (WP-A1) | Locale-aware parsing to canonical values | values | `parse_value(spec, text, today=, locale=) -> ParseResult`, `resolve_default(spec, today=)` |
| `values/display.py` (WP-A1) | Display wrappers used in every context | stdlib | `Value` and subclasses, `PendingValue`, `PendingGate`, `wrap(spec_type, canonical, fmt=, label=, display_mode=, mark=, choices=None)` (`choices`: the field's `ChoiceSpec`s, for label display), `finalize(obj)` |
| `values/filters.py` (WP-A1) | The fixed filter set | stdlib | `FILTERS`, `TYPE_FILTERS`, `f_*` |
| `values/locale.py` (WP-A1) | en-SG data | stdlib | constants |
| `template/pack.py` (WP-A2) | Locate packs; choose the single template file (ENG-9) | stdlib | `Pack`, `choose_template(dir)`, `load_pack(name, search_dirs)`, `list_packs(dirs)`, `resolve_for_job(pack_dir, pack_name, template_sha256, search_dirs, override=)` |
| `template/compiler.py` (WP-A2) | TemplateSource + overlay -> CompiledTemplate | expr, values, template, word (via `reader_for`), lint | `compile_pack(pack, cache_dirs=, allow_errors=)`, `compile_source(source, overlay, pack_name=, overlay_sha256=)` |
| `template/cache.py` (WP-A2) | Content-hash cache (ENG-8) | stdlib, util | `cache_key`, `read_cache`, `write_cache` |
| `template/overlay.py` (WP-B) | Load/validate overlay; merge; drift (ENG-7) | PyYAML (lazy), expr, values, lint | `load_overlay(path)` (fills `Overlay.lines`: dotted key path → YAML line), `merge(compiled, overlay, template_sha256=)`, `dump_overlay(overlay)`. **To adopt (B):** store lines in the frozen `Overlay.lines` field instead of the private `_coquill_lines` attribute, and take `today=` in `merge` instead of reading `COQUILL_NOW` itself |
| `template/find.py` (WP-D) | Rank packs for a request | stdlib, template.pack, overlay meta | `find(request, search_dirs, limit=) -> FindResult` |
| `template/takein.py` (§27) | Resolve a `start`/`fill`/`batch` template argument; take a handed-over file into a private pack | stdlib, template.pack, word.fromtext (lazy) | `resolve_template(arg, paths) -> Pack`, `take_in(path, paths) -> Pack`, `handed_file(arg, paths)`, `origin(pack_dir)`, `write_origin`, `require_fields(pack, compiled)`, `loose_files(paths)`, `packs_root(paths)`, `TEXT_SUFFIXES` |
| `word/__init__.py` (WP-C1) | Choose the template reader | word | `reader_for()` |
| `word/adapter.py` (WP-C1) | **The** docxtpl/python-docx adapter (ENG-20) | docxtpl, docx (lazy) | `available() -> Availability`, `read_template(path) -> TemplateSource`, `patch_xml(xml)`, `compile_text(...)` (the marked compile-time text of §4.2), `refusal(source)` (the ENG-15 refusal for tracked changes/comments), `render(template, context, env, out)` |
| `word/ox.py` (WP-C2) | lxml facade for faithful XML writes | lxml (lazy) | `NS`, `q("w:p")` (Clark name), `parse_xml`, `serialize`, `open_package(path) -> Package` with `names`, `has(part)`, `read(part)`, `xml(part)`, `set_xml(part, root)`, `write(part, bytes)`, `remove(part)`, relationship helpers, `save(out)` |
| `word/parts.py` (WP-C1) | Part names -> Story | stdlib | `story_of(part)`, `RENDERED_PARTS`, `paragraph_facts(...)`, `package_facts(...)`, `core_properties(...)` (stdlib readers shared by the adapter and an ENG-16 reader) |
| `word/structure.py` (WP-C2) | ENG-17 output checks; compile-time DOC lint | stdlib (zipfile+ElementTree) | `check_output(docx, *, expected_sections=None, literal_values=())` (`literal_values`: answers that legitimately contain tag-like text, so OUT001 skips them), `count_sections(docx)`, `lint_structure(source, tree)` (ranges from the raw text, §6.3) |
| `word/text.py` (WP-C2) | Plain-text rendition of outputs (§5.7) | stdlib | `docx_to_text(docx) -> str` |
| `word/fromtext.py` (§27) | A `.docx` from Markdown or plain text, deterministic; reads no `.docx` and imports no Word library | stdlib | `parse(text) -> list[Block]`, `inline(text) -> list[Span]`, `docx_bytes(text)`, `write_docx(text, out)`, `has_tags(text)` |
| `word/tomarkdown.py` (§27) | Markdown rendition of an output whose template was handed over as text | stdlib, word.text | `docx_to_markdown(docx) -> str` |
| `word/census.py` (WP-C2) | S0 construct census | stdlib | `census(path, source_id=) -> CensusReport` |
| `word/scrub.py` (WP-C2) | Metadata scrub (ENG-18) | ox | `scrub(docx, out, keep=, remove=, tagged_properties=) -> ScrubResult(removed, reported, refused, kept)` (`kept`: DEFAULT_SCRUB items left in place, which `verify_scrubbed` honours), `verify_scrubbed(docx, result, keep=)` (OUT010), `DEFAULT_SCRUB`, `REPORT_ONLY` |
| `word/review.py` (WP-C2) | Review-copy highlighting (GEN-13) | ox | `highlight_marked(docx, out) -> int` |
| `word/pdf.py` (WP-C1) | LibreOffice PDF, soft-fail (ENG-14) | stdlib | `find_soffice()`, `convert(docx, out_dir, timeout=) -> PdfResult` |
| `render/context.py` (WP-C3) | The one context (§5.2) | values, expr, schema | `build_context(job, compiled, mode=, mark=)`, `answered(job)` |
| `render/checks.py` (WP-C3) | Completeness and rules before render | render, expr | `completeness(job, compiled, draft=) -> list[Gap]`, `evaluate_rules(job, compiled) -> list[Finding]` |
| `render/renderer.py` (WP-C3) | The finish pipeline (§9.7) | render, word, expr | `output_stem(job, compiled)`, `render_job(job, compiled, template, job_dir, draft=, pdf=, review_copy=) -> RenderOutcome` |
| `render/record.py` (WP-C3) | Record from the event log (GEN-6) | schema | `write_record(job, compiled, job_dir) -> list[Path]` |
| `job/store.py` (WP-E) | Job file persistence, ids, lock, import, purge | util, paths, schema | `create`, `load`, `open_job`, `save`, `list_jobs`, `find_replayable_start`, `import_job_file`, `purge` |
| `job/turns.py` (WP-F) | Turn idempotency for every body-taking mutating command (§9.5) | schema | `check_turn(job, n, body_sha256)`, `record_turn(...)`, `next_turn(job)` |
| `job/events.py` (WP-E) | Append events | schema | `EVENT_KINDS`, `append(job, kind, at=, turn=, **data)` |
| `job/setgrammar.py` (WP-F) | Transports, decoding, parsing (§10.1) | stdlib | `read_body`, `decode`, `parse_body`, `consume_inbox_file`, `terminator_for`, `MAX_BODY_BYTES` |
| `job/apply.py` (WP-F) | Apply a body; undo; copy from job | values, expr, render.context | `apply_body(job, compiled, body, now=, today=) -> ApplyOutcome`, `undo_last_turn`, `copy_from_job` |
| `job/state.py` (WP-F) | Index, hidden, asks, cards, progress, review table | expr, render.context, protocol.budget | `view(job, compiled, today=, max_asks=) -> InterviewView`, `review_table(job, compiled, page=, changed_only=)` |
| `job/notices.py` (WP-D) | First-run notice and acknowledgement | paths, util | `notice_text(role)`, `current_ack(paths)`, `record_ack(paths, role, at=)`, `ROLES` |
| `protocol/budget.py` (WP-D0) | Token estimator and limits (§10.5) | stdlib | `estimate_tokens`, budget constants |
| `protocol/text.py` (WP-D0; interface frozen) | Text formatter (§10.2) | schema, budget | `format_text(resp) -> str`, `format_error_minimal(...)` |
| `protocol/jsonfmt.py` (frozen) | JSON envelope (ENG-13) | schema | `format_json(resp) -> str` |
| `commands/<module>.py` | One per command (§11.1): parse body, call domain code, build the Response | anything above | `run(args, ctx) -> Response` |
| `authoring/workspace.py` (WP-G) | Workspace lifecycle, stages, provenance | util, paths, schema | `create`, `load`, `open_workspace`, `save`, `mark_stage` |
| `authoring/intake.py` (WP-G) | S0 | word.census, util | `intake(ws, sources, base=, provenance=, now=)` |
| `authoring/extract.py` (WP-G) | S1 paragraph model and signals | word.ox, authoring.brackets | `extract(ws, source_id) -> ParagraphModel` |
| `authoring/brackets.py` (WP-G) | Bracket shapes, words-and-figures, execution blocks | stdlib | `classify(text)`, `words_figures(text)`, `execution_blocks(paragraphs)` |
| `authoring/align.py` (WP-H) | Multi-source alignment (AUT-11) | stdlib (difflib) | `align(models) -> CandidateSet` |
| `authoring/proposal.py` (WP-H) | Proposal table, decisions, Gate 1, plan | lint.naming | `build_candidates`, `record_proposals`, `record_decisions`, `gate1`, `render_markdown` |
| `authoring/tagger.py` (WP-I) | S4 tag insertion | word.ox | `apply_plan(base, plan, out)` |
| `authoring/invariant.py` (WP-I) | S4 invariant check | word.ox | `check(base, template, plan) -> InvariantReport` |
| `authoring/redline.py` (WP-I) | AUT-13 redline and accept | word.ox | `make_redline(base, plan, out)`, `accept(redline, out, plan)` |
| `authoring/adapt.py` (§27) | A draft pack from one earlier document, with no gate: place the named texts, tag with `tagger`, prove with `invariant` | authoring.extract, tagger, invariant, template | `build(source, data, body_sha256=, packs_root=) -> Adapted`, `place(paragraphs, data)`, `plan_for(spans, paragraphs, base_sha256)`, `Refused`, `OPS` |
| `authoring/enrich.py` (WP-J) | S5 compile, lint, question table | template, lint | `enrich(ws, overlay_yaml, now=)` |
| `authoring/prove.py` (WP-J) | S6 round trip and combinations | render, word | `prove(ws, answers, now=)` |
| `authoring/freeze.py` (WP-J) | S7 Gate 2 | word.scrub, render | `freeze(ws, by=, version=, now=)` |
| `authoring/packtest.py` (WP-K) | Run a pack's regression tests | render, word.text | `run_pack_tests(pack_dir)` |
| `upgrade/migrate.py` (WP-K) | v2 `config.yaml` -> overlay (ENG-11) | PyYAML (lazy), template.overlay | `migrate(pack_dir, write=, typed=)` |
| `upgrade/adopt.py` (WP-K) | Tagged template enters authoring at S5 | lint, authoring.workspace | `adopt(paths, pack_dir, now=)` |

## 3. Shared types

All in `schema/`. Persisted shapes carry a schema string (`coquill.compiled/4`, `coquill.job/1`,
`coquill.workspace/1`); responses carry `coquill.response/1` in the JSON envelope. `from_jsonable`
rejects unknown keys, so a new field is a schema change: bump the string and tell the coordinator.

| File | Shapes |
|---|---|
| `common.py` | `Severity` (error, warning, note, escalate), `Mode` (interview, author, admin), `FieldType`, `TemplateStatus` (draft, needs_review, ready), `Story`, `SourceLocation` |
| `lint.py` | `LintCode` (registry entry), `Finding`, `LintReport` |
| `reader.py` | `TemplateSource`, `PartSource`, `ParagraphFacts` (§4.2) |
| `compiled.py` | `CompiledTemplate`, `FieldSpec`, `ChoiceSpec`, `Occurrence`, `TreeNode`, `Branch`, `ExprRef`, `RuleSpec`, `ComputedSpec`, `GroupSpec`, `TemplateInfo`, `OverlayInfo` (§4) |
| `overlay.py` | `Overlay` and parts, `STRUCTURE_KEYS` (§7) |
| `job.py` | `JobFile`, `JobStatus`, `ValueEntry`, `ValueState`, `ValueSource`, `SourceKind`, `ListItem`, `Event`, `TurnRecord`, `OutputRecord`, `Signoff`, `RuleAck`, `NoticeAck` (§9) |
| `setinput.py` | `SetBody`, `SetLine`, `ValuePath`, `APPEND`, `LAST` (§10.1) |
| `response.py` | `Response`, `State`, line/gate/index/ask/card/handoff/progress/review/gap/output/check/error/footer shapes, command payloads (§10) |
| `authoring.py` | `Workspace`, `StageState`, `SourceRecord`, `ReuseConfirmation`, `CensusReport`, `ParagraphModel`, `Paragraph`, `Signal`, `CandidateSet`, `ProposalTable`, `ProposalRow`, `Decision`, `TagPlan`, `PlanEntry`, `InvariantReport`, `RoundTripReport`, `FreezeRecord`, `StageReport`, `STAGES`, `ROW_CLASSES`, `GATE1_QUESTIONS` (§12) |

## 4. Compiled template and cache

### 4.1 What it holds

`CompiledTemplate` (schema `coquill.compiled/4`): `cache_key`; `template` {file, sha256, size, parts};
`overlay` (effective status, approval match, review flag, meta); `fields` (name → `FieldSpec`);
`tree` (control structure in document order); `groups`; `order`; `rules`; `computed`; `naming`;
`hints`; `scrub_keep`/`scrub_remove` (overlay `scrub`, so the setting reaches `render_job`);
`tagged_properties` (core properties that held a tag); `findings` (every severity). Schema bumped to
`coquill.compiled/6` on 2026-12-01 (§21). Each `FieldSpec` records type and where the type came from,
required, label/ask/help/example, default, format, currency, choices (each with `derived` and the
locations that test it), `open_choice` (an `else` exists), `when` (reachability expression, None =
always), `gates` (fields whose `when` reads this one), group, order, multiline, may_stay_pending,
`enriched`, `occurrences` (kind output/test/iterate/filter_arg, location, enclosing `when`, filters),
and for lists `loop_var`, `min_items`, `max_items`, `item_fields`. Every location is a
`SourceLocation` (part, story, paragraph index, structural path, span, excerpt).

### 4.2 Reader contract (what the compiler depends on)

The compiler reads a `schema.reader.TemplateSource`, obtained from `word.reader_for()(path)`:

- One `PartSource` per part: body, every header and footer, footnotes, `docProps/core.xml`
  (`rendered=True`; one "paragraph" per property, `path` = `core:title` etc.), and endnotes and comments (`rendered=False`, read only so their tags can be lint
  errors DOC001/DOC002).
- `PartSource.text` is the **compile-time text**, in which Jinja's `lineno` of any node equals paragraph
  index + 1. docxtpl's pre-processing replaces a whole paragraph, row or cell by the bare tag for
  `{%p`, `{%tr`, `{%tc` (checked on probes d2/d3: 7 and 5 `<w:p` starts become 3), so markers go in
  **before** patching: insert `<!--cqp:N-->` before every `<w:p[ >]` (not `w:pPr`/`w:proofErr`) and
  before every `<w:tr[ >]`/`<w:tc[ >]` (N = its first paragraph), run `patch_xml`, delete all newlines,
  then replace each surviving marker by enough `\n` to reach line N+1. Paragraphs are counted in document
  order over all `w:p` in the part, including nested tables and both copies of text-box content. The
  block kind of a tag (`p`, `tr`, `tc`, `r`, inline) is lost by patching, so `TreeNode.block` is read
  from `ParagraphFacts.raw_text` of the node's paragraph (k-th block tag ↔ k-th `{%… ` in the raw
  text). This text is for analysis only; rendering always goes through `adapter.render` on the package.
- `PartSource.paragraphs` is a `ParagraphFacts` per paragraph, gathered from the DOM **before**
  patching (so anchors that the tag join deletes are still visible): cell membership and its paragraph
  count, table row count, `sectPr`, numbering, text box, field results and field instructions,
  content controls and data binding, hidden spans, bookmark/comment/footnote-reference anchors with
  character positions, raw text.
- **Document properties.** docxtpl 0.20.2 `render_properties` fills only author, comments,
  identifier, language, subject and title (`schema.reader.RENDERED_PROPERTIES`; verified: a tag in
  `cp:keywords` stayed literal). A tag in any other property is DOC020. The adapter renders those six
  without autoescape, because docxtpl's autoescaped property render double-escapes (`Smith &amp;amp;
  Sons`); python-docx escapes once on save. `word.scrub` keeps any property listed in
  `CompiledTemplate.tagged_properties`, so the scrub never deletes what was rendered.
- Package-level facts: tracked-change element kinds, comments present, external `attachedTemplate`.

**Product check 1 (owner, cloud session, installs on): lxml and python-docx present, docxtpl absent
(vendored anyway), Python 3.13, LibreOffice present. ENG-16 is therefore not built in Stage 1.** It stays
a documented conditional behind `word.reader_for()`. Under ENG-16 (only if a later check fails) a stdlib reader produces the same shape from `zipfile` +
`ElementTree` and a clean-room re-implementation of the pre-processing; its equivalence test compares
the Jinja AST of each `PartSource.text` and the `ParagraphFacts` with the docxtpl reader's on the probe
corpus. The DOC lint therefore needs no lxml of its own. Authoring (S1, S4–S7) and rendering still need
lxml and docxtpl; under ENG-16 they report `DependencyMissing`.

### 4.3 Derivation (ENG-1)

**Types: the table's type rows are superseded by §4.3a.** Walk each rendered part's AST in order. Precedence for every attribute: overlay > template > name > default.

| Template usage | Derived |
|---|---|
| `for item in xs` | `xs` is `list`; `item.attr` uses are item fields; `loop.index/first/last/length/revindex` are built-ins, never fields |
| A `for` inside a `for` | TPL011 error (nested loops are out of 4.0) |
| Name with an `is_`/`has_`/`include_` prefix, unless a stronger rule (iterated, compared with a literal, typed filter) applies | `boolean`, even when also printed (prints Yes/No) |
| Only in tests as a bare truth value (`if x`, `not x`, `x and y`) and never printed | `boolean` |
| Any other field used as a bare truth test **and** printed | `text`; the test means "is not empty"; warning TPL025 |
| Filtered by `join` or `length` as a bare name | `list` |
| `x == 'lit'`, `x != 'lit'`, `x in ['a','b']` with string literals | `choice`; literals become `derived` choices; an `else`/`!=` branch sets `open_choice` |
| Compared with a number literal or ordered comparison with a number | `number` |
| Filtered by `date`/`iso` | `date`; by `money` | `money`; by `in_words` | `number` |
| Ordered comparison between two fields | both must share a type; date if either is date-typed by name/overlay |
| Printed only | `text`; name suffix rules (`_date` date, `_amount`/`_value` money, `_email` email) apply when nothing above did |
| Used two incompatible ways (iterated and printed, compared to a string and to a number) | TPL012 error |

- **Reachability.** Each occurrence's `when` is the conjunction of the `effective` conditions of the
  branches enclosing it (an `elif` branch's effective condition is `not t1 and t2`; `else` is
  `not t1 and not t2`). A field's `when` is the OR over its occurrences; any unconditional occurrence
  makes it None. Inside a loop, conditions on `item.*` stay in the item field's `when` and are
  evaluated per item; a condition on a top-level field enclosing the loop goes onto the list field.
- **Required.** Every field is required when reachable, unless the overlay says `required: false`, or
  it is boolean with a default.
- **Choices.** Overlay may add keys (`derived=False`) and labels. A template test against a value
  missing from the overlay's declared choices is TPL013 (error); a declared choice no branch tests is
  TPL014 (note). A choice field accepts only declared keys (derived plus overlay); free values are never
  accepted. Ruling (coordinator to A2, 2026-12-01): a choice field derived from template tests
  **always** gets the automatic key `other` (label "Something else", `derived=True`) unless the overlay
  declares the field's choices, or the template's own literals already cover an explicit `else`. A test
  chain with no `else` has an implicit empty `else`, so `other` is how the user says "none of these"
  (report 10 §A2.4). Item fields of loops are named `list.attr` when they act as gates (`gates`, index,
  hidden lines).
- **Labels and asks.** Label = overlay `label` else the name with underscores as spaces, first letter
  capitalised (`counterparty_name` → `Counterparty name`). Ask = overlay `ask` else
  `What is the {label lower-case}?`; booleans `{Label}?`; lists `Add a {label}?`.
- **Order and groups.** Overlay groups give order and titles. Otherwise one group per nearest preceding
  heading paragraph (style `Heading*` or `Title`) in the body; fields in first-occurrence order (body,
  then headers, footers, footnotes, docProps). Fields not named in any overlay group go after the
  groups, in document order.
- **Structure lint.** `word.structure.lint_structure(source, tree)` emits DOC findings (§6.3).

### 4.3a The type rule (supersedes the type rows of the §4.3 table and §18's type text)

Types are decided once, for the whole pack, by one algorithm that does not depend on document order
(`template.compiler._resolve_types`).

**Nodes.** Every top-level field, every item field (named `list.attr`; a loop variable resolves to its
list) and every overlay computed value. Loop built-ins are not nodes. A filtered term has the filter's
result type: `x|length` is a `number` term whatever `x` is, `x|date(...)` is text. `length` claims
nothing for `x`: on a name that is printed or otherwise text it is the character count.
A computed value takes its overlay `type`, else the type of its class (`+`/`-` join it to its
operands, so a sum of money is `money`; `*` and `/` make it numeric).

**Claims** a node can carry, in three tiers:
1. *Declared:* the overlay's `type`.
2. *Fixed by use:*
   - iterated, or filtered by `join` → `list`;
   - filtered by `date`/`iso` → `date`; by `money` → `money`;
   - *numeric*, met by `money` or by `number`: compared (`<`, `<=`, `>`, `>=`, `==`, `!=` or `in`)
     with a number literal or a number term; filtered by `in_words`; an operand of `*` or `/` in a
     computed value. A node whose only claim is numeric keeps a `money` or `number` name (so
     `fee_amount > 10000` stays money), else it is `number`;
   - in an ordered comparison with a string literal of ISO date form `'YYYY-MM-DD'` → `date`;
   - compared with `true`/`false` → `boolean`.
3. *Named:* prefix `is_`/`has_`/`include_` → `boolean`, which beats any suffix (`has_end_date` is
   boolean); else suffix `_date` → `date`; `_amount`/`_value` → `money`; `_email` → `email`.

**Edges.** Every comparison `==`, `!=`, `<`, `<=`, `>`, `>=` whose two sides are both nodes joins them.
So does `+` or `-` between two nodes in an overlay computed value (and the computed value itself);
`*` and `/` make no edge. Edges are collected from all template conditions (body, headers, footers,
footnotes), every overlay rule's `check` and `when`, and every computed value, before anything is
decided. A class is a connected component of this graph; it is computed once, so the result is the
same whatever the order of the clauses.

**Deciding a class's type** (one type per class, applied to every member):
1. Each node resolves by its own strongest tier (declared, else fixed by use, else named). A declared
   type that contradicts a fixed-by-use claim on the same node is OVL004 (the template uses the field
   another way), and so is declaring `text`, `text_block` or `email` for a node the template tests with
`==`/`!=`/`in` against string literals (§7.2: a choice may not become text); two different
fixed-by-use claims on one node are TPL012. The resolved members of a
   class must agree (numeric agrees with money or number); unclaimed members inherit the class's type.
2. If resolved members of a class disagree, compilation fails with TPL027, whatever the tiers (a
   declared `money` member does not make a named `date` member money). The error names every member
   and its type (`data.members`). Types never merge: `number` with `money` and `email` with
   `text_block` are conflicts.
3. No claim in the class: `choice` only when it has at least one comparison and every comparison is
   `==`, `!=` or `in` against string literals; its keys are those literals, plus `other` (ruling 1).
   Else `number` when two members are in an ordered comparison (ruling F9). Else `boolean` if every
   member is only truth-tested (never printed, filtered or compared). Else `text` (a print-only field
   is text), with TPL025 for a printed, truth-tested member.

**Literals against a typed class.** A literal never creates a choice in a class that has a claim.
- `date` class: a string literal must be ISO form and is compared as a date; anything else is TPL027.
- `number`/`money` class: a number literal is compared numerically; a string literal is TPL027.
- `boolean` and `list` classes: a string literal is TPL027.
- `text`/`email`/`choice` classes: string literals in `==`, `!=` and `in` are compared after the
  class's normalisation; an ordered comparison with a string literal is TPL027.

**At render and at finish.** Values are stored and compared in their class's canonical form, so two
members always compare like with like. A condition or rule that raises a type error at evaluation is
never skipped. It is a refusal (`RenderError`, exit 11, or a RUL001 error at finish) naming the fields
and their values. A rule that reads a skipped, pending or unanswered value is still not evaluated (§18).

**Cases.**
- `delivery == completion` then `completion == signing_date`: one class; `signing_date` is named
  `date`, so all three are dates. The first test compares dates, in either clause order.
- `m.due_date == completion`: `milestones.due_date` and `completion` join, so both are dates.
  `m.start_date == m.finish`: `finish` is a date.
- `a == b`, `b == c_date`, `a == fee_amount`: one class with named `date` and named `money`. TPL027
  names all four fields.
- Rule `end >= start_date`: `end` is a date, and the rule is enforced.
- Rule `qty <= 10`: an ordered comparison with a number literal makes `qty` a number. 500 fails the rule.
- `start == '2026-01-02'` with `start` dated by any claim: the literal is a date, not a choice key.
  With `start` unclaimed and only `==` tests, it is a choice (`2026-01-02`, `other`).
- Rule `milestones|length < 1`: a `number` term against a number literal is type-checked and enforced.
  Rule `total_due < 100` with `total_due` computed from money fields: `total_due` is `money`, and `100`
  is compared as an amount. Any type error at finish is a refusal, not a skipped rule.
- An email field compared with an unclaimed text field: one class, `email`. Both values are normalised
  alike, so identical input compares equal.

### 4.4 Cache (ENG-8, D13)

`cache_key = sha256("\0".join([COMPILED_SCHEMA, ENGINE_VERSION, template_sha256, overlay_sha256 or "-"]))`.
Locations, first writable wins: `<pack>/.coquill/compiled.json`; the job folder
(`output/<job>/compiled.json`) when a job is in context; `<root>/.coquill/cache/<key>.json`. As built,
`compile_pack(cache_dirs=[...])` reads each entry by its shape: a path ending in `.json` is that file; a
directory named `cache` holds `<key>.json`; any other directory holds `compiled.json`. A cached file
is used only when its `cache_key` field equals the computed key. mtime is never consulted. Compiling
with errors (`allow_errors=True`, used by lint) is never cached.

### 4.5 Choosing the template file (ENG-9, D9)

Pack root only (not subfolders); ignore names starting with `~$` or `.`; suffix compared
case-insensitively. Exactly one `.docx` → chosen. None, and a `.md`/`.html`/`.htm` containing `{{` or
`{%` → PCK003 ("v4 reads Word only"); none otherwise → PCK001. Several `.docx` → PCK002 listing them,
sorted. A `.doc`/`.docm`/`.dotx`/`.rtf`/`.odt` that would otherwise be the template → PCK006. A
`config.yaml` without `coquill.yaml` → PCK004; a v3 `manifest.yaml` → PCK005. `doctor` and `lint` both
report these.

## 5. Expression model (shared by gates, rules and the renderer)

The aim (§5.2 of the PRD): "which branch applies" cannot disagree with what renders. The design makes
that true by construction: **there is no second interpreter**. Gate evaluation, rule checks and
computed values run through the same sandboxed Jinja environment as the renderer, over the same
context object.

### 5.1 The language

Allowed in template tests and overlay rules: field names; `loopvar.attr` inside a loop; `loop.index`,
`loop.first`, `loop.last`; string, integer, decimal, `true`/`false`, `none` literals; list literals of
those (only right of `in`); `==`, `!=`, `<`, `<=`, `>`, `>=`; `in [...]`; `and`, `or`, `not`;
parentheses; filters from the fixed set (§8.5). Overlay `computed` additionally allows `+ - * /`.
Anything else (calls, subscripts, `~`, conditional expressions, attribute of a non-loop name, tests
`is ...`) is rejected with a TPL code (TPL005/TPL009/TPL015/TPL016/TPL020).

`expr.model.Expr` is the analysis AST (names, reachability algebra, plain-words `describe` for
`explain`). `to_source` prints canonical Jinja: single-quoted strings, single spaces around operators,
parentheses around every `and`/`or` operand that is itself `and`/`or`/`not`. `parse(to_source(e)) == e`.
`ExprRef(src, names)` is what the compiled template stores.

### 5.2 One context, canonical inside, display outside

`render.context.build_context(job, compiled, mode, mark)` builds the only context. Each value is a
wrapper from `values.display`:

| Type | In the context | Compares / tests on | Prints (`str`) |
|---|---|---|---|
| number | `NumberValue` (Decimal) | Decimal | field `format`, else plain with thousands separators |
| money | `MoneyValue` ((Decimal, currency)) | amount; comparing different currencies raises | `format`, else `money('code')` style |
| date | `DateValue` (date) | date; also equal to its ISO string | `format`, else `d MMMM yyyy` |
| boolean | `BoolValue` | `__bool__` | `Yes` / `No` |
| choice | `ChoiceValue` | key (`== 'siac'`, `in [...]`) | key, or label when the field's `display: label` |
| list | `list` of `dict` (attr → wrapper) | length / truthiness | never printed directly |
| text (all three text types) | `TextValue` (a `str` subclass carrying `mark`) | itself | itself |
| skipped | `SkippedValue` | falsy; equal only to another skipped | empty string (never None) |
| draft placeholder | `PendingValue` | raises `PendingGate` on any test | `[PENDING: <label>]` |

`finalize` (the environment hook) prints wrappers in display form, so `{{ effective_date }}` prints
"5 December 2026" while `{% if effective_date > signature_date %}` compares dates. Filters unwrap to the
canonical value first. Wrappers never define `__html__`, so autoescape applies to the display string
(D4). A `None` reaching `finalize` is a bug and raises; output is never blank (D5).

Every value state in every mode (the one table `render.context`, `expr.evaluate` and `job.state`
follow):

| Value state | In `answered` | `gate` context | `final` context | `draft` context |
|---|---|---|---|---|
| set | yes | wrapper | wrapper | wrapper |
| no entry, author default | yes (from the start) | default wrapper | default wrapper | default wrapper |
| needs_confirm | no | absent | — (finish gap) | `PendingValue` |
| pending | no | absent | — (finish gap), unless `may_stay_pending`: `PendingValue` | `PendingValue` |
| skipped (explicit, or auto-skipped) | yes, falsy | `SkippedValue` | `SkippedValue` (prints "") | `SkippedValue` |
| optional, no entry | no | absent | — (auto-skipped at review, so never seen here) | `SkippedValue` |
| required, no entry | no | absent | — (finish gap) | `PendingValue` |
| closed (its `when` is FALSE), any entry | **no** | absent | absent | absent |

Rules: when the job first reaches review, every reachable optional field with no entry is written as
`skipped` (source default, reason "not given"), as defaults are. Values kept in a closed branch are
excluded from `answered` and the context, so StrictUndefined proves no closed branch printed them.
`may_stay_pending: true` (overlay) lets `finish` render without `--draft` while that field is pending,
printing `[PENDING: <label>]` and recording a warning; the output is still a draft if the pack requires
review. `mark=True` (review copy) makes every wrapper, `TextValue` included, print its display between
U+E000 and U+E001; filters given a marked input return a marked `TextValue`, so filtered values stay
highlighted.

### 5.3 Evaluation

`expr.evaluate.truth(expr, context, answered)` returns `TRUE`/`FALSE`/`UNKNOWN`:

1. The answered check is **per leaf**, not per expression: a leaf (step 2) whose names are not all in
   `answered` is `UNKNOWN`; the whole expression is then decided by step 2's logic, so `a and b` with
   `a` false and `b` unanswered is `FALSE`, and only an expression that step 2 cannot decide is `UNKNOWN`.
   A SKIPPED optional value counts as answered and is falsy. **A field with an author default and no
   entry counts as answered with its default from the start** (`render.context.answered` and
   `build_context` both apply it), so a defaulted gate opens or closes its branch immediately and never
   flips at review. Closed values are never in `answered`.
2. Three-valued logic over `and`/`or`/`not` (Kleene: `FALSE and UNKNOWN` = FALSE, `TRUE or UNKNOWN` =
   TRUE), so a branch whose outer test is false is closed even when an inner gate is unanswered. Each
   leaf (comparison, `in`, filtered or bare name) whose names are all answered is compiled with
   `make_environment().compile_expression(src, undefined_to_none=False)` (Jinja's default `True` would
   turn a missing name into None and silently close a branch) and called with the context; Python
   truthiness decides. Compiled callables are cached per `src`.
3. Loop items: `truth_for_item(expr, context, answered, list_name, index, loop_var)` rewrites
   `<loop_var>.<attr>` to `<list_name>[<index>].<attr>` (1-based) for the answered check and evaluates
   with `{loop_var: item, "loop": …}` added to the context. Nobody else maps between the two spellings.

Field visibility: `TRUE` → reachable (index lists it; required if required); `FALSE` → closed (value
kept in the job, excluded from the document; the response says `closed:`); `UNKNOWN` → "hidden until
gate" (the `hidden:` line names the gate expression). Rules use the same function; a rule whose
`when` is not `TRUE` or whose `check` is `UNKNOWN` is not evaluated yet. Computed values are evaluated
in declaration order after fields; a computed value reading a pending value is itself pending.

The renderer evaluates the same `src` strings inside the template, with the same environment and the
same context, so the interview's branch and the document's branch are the same computation.

## 6. Lint

### 6.1 Finding shape

`Finding(code, severity, message, location, fix, subject, data)`. `code` is a registry key; `severity`
is the registry's, except `RUL001`, whose severity is the overlay rule's. Build findings only with
`lint.registry.make(code, location=..., subject=..., **data)`; `message` and `fix` are formatted from
`data`. Builders may not invent codes; ask the coordinator.

Severities: **error** stops compilation (lint exit 9; `start` refuses), **warning** is shown to the
author and written into the job record when it affects a job, **note** is informational, **escalate**
(overlay rules only) needs a recorded `!ack <rule_id>` with the user's words before `finish` renders.

### 6.2 Registry

`lint/registry.py` holds 101 codes (TPL023–026, DOC022–024 and OUT011–013 were added after the independent verification of the core; PCK007 after wave 2). Families and what they cover:

| Family | Stage | Covers |
|---|---|---|
| PCK001–007 | pack | ENG-9 (file choice, v3 Markdown/HTML refusal, legacy config, old formats); GEN-5 (PCK007 warning: pack not `ready`, emitted by find, start, fill and batch instead of a `checks:` line) |
| TPL001–022 | compile | ENG-1, ENG-2 (syntax, `set`, macros, include/import, unknown functions and filters, `items()` loops, for-else, arithmetic, nesting > 3, nested loops, type conflicts, test outside declared choices (error), declared choice never tested (note), unsupported expressions, `loop.*` outside a loop, sandbox refusals, shadowing, unsupported tests, blank-line residue, hidden tags in comments); TPL023 reserved name as a field (error), TPL024 docxtpl-only tag forms such as `{{r }}`/`{%r %}` subdoc/rich-text (error), TPL025 truth test on a printed text field (warning), TPL026 optional field in an ordered comparison, false when skipped (warning) |
| DOC001–021 | structure | ENG-15 (endnotes, comments, tracked changes, unsupported objects), ENG-17 lint side (look-alikes incl. full-width braces, anchors in split tags, `{%p%}` emptying a cell, `{%tr%}` wrapping every row, conditional `sectPr`, anchors in loops, REF into optional text, typed cross-references, tags in field results, text boxes, data-bound controls, hidden text, DATE fields, update-fields note), ENG-18 (external attached template, metadata to review); DOC022 text sharing a block-tag paragraph or row, which the renderer deletes (error), DOC023 a condition or loop that can empty a header, footer or footnote (error), DOC024 a bookmark/comment range split by a condition or loop (error). DOC007/DOC008 are not raised for a `for` block over a list that cannot be empty (`min_items` ≥ 1) |
| OVL001–013 | overlay | ENG-7 (schema, drift W/E per §7.3, structure restated, bad expressions, unknown names, computed collisions, bad defaults, locale, schema version, ready without approval) |
| NAM001–005 | naming | AUT-14 (positional party names, near-duplicates, style, boolean prefix, party attributes) |
| OUT001–010 | render | ENG-4 (leftover tags, blank residue, scaffolding residue), ENG-17 check side (empty cell, rowless table, duplicate ids, orphan markers, lost section break, text-box copies), ENG-18 (metadata left); OUT011 table row with no cell, OUT012 header/footer/footnote with no paragraph, OUT013 text outside a run (all errors) |
| RUL001–002 | rule | ENG-2 escalate, ENG-4 rules |
| SRC001–011 | source | AUT-3 census, AUT-11 different form, AUT-1 instructions treated as data |

The template-language reference (DOC-1) is generated from `REGISTRY` (title, message, fix, doc,
requirements); keep the English user-facing.

### 6.3 Structure lint needs DOM facts, not lxml

DOC findings come from `ParagraphFacts` (§4.2), so they work with either reader. As built,
`lint_structure` finds condition and loop ranges itself by pairing the block tags (`{%p if %}` …
`{%p endif %}`, `{%tr for %}` … `{%tr endfor %}`) in each paragraph's `raw_text`, and does not read
`tree` (`TreeNode` has no end paragraph; the argument is kept for a later version and may be passed
empty). Examples: DOC007 = a `{%p if %}` range covering every paragraph of a cell
(`cell_paragraphs`); DOC008 = a `{%tr %}` range covering `row_count` rows; DOC009 = `has_sectpr` inside
a condition range; DOC010 = anchors inside a loop range; DOC011 = a REF/PAGEREF/NOTEREF `fields` entry
whose target bookmark's paragraph is inside a condition or loop; DOC006 = an anchor `pos` inside a tag
span in `raw_text`; DOC005 = regex over `raw_text` for `｛｛`, `{ {`, `{{ … }` unbalanced, `{%…%` unclosed.

## 7. Overlay `coquill.yaml` (schema 3)

### 7.1 Keys

```yaml
coquill: 3                         # required; other values -> OVL012
meta:
  display_name: Consulting Agreement
  description: "..."
  aliases: [consultancy, contractor agreement]
  category: legal                  # legal | general
  locale: en-SG                    # 4.0 parses en-SG only (OVL011 otherwise)
  timezone: Asia/Singapore         # for "today"; default by locale
  version: 1.0.0
  status: ready                    # draft | needs_review | ready
  approved: {by: "A. Reviewer", on: 2026-12-10, template_sha256: "9f2c…"}
  provenance: {source: "firm form", licence: null, attribution: null, share_scope: firm}
naming: "consulting_{{ client_name|slug }}_{{ effective_date|iso }}"
review: required                   # required | none (default none; authoring sets required)
fields:
  payment_method:
    label: Payment method
    ask: "How will the consultant be paid?"
    help: "Adds bank details at clause 4.1"
    choices:
      bank_transfer: {label: Bank transfer, help: "Adds bank details at clause 4.1"}
      cheque: {label: Cheque}
    default: bank_transfer
    display: label                 # choice fields: print the label
  effective_date: {type: date, format: "d MMMM yyyy", default: today}
  fee: {type: money, currency: SGD}
  notes: {type: text_block, required: false}   # may_stay_pending: no effect (OVL014, §21)
  milestones:
    label: Milestone
    min_items: 1
    max_items: 20
    fields:
      due_date: {type: date, format: "d MMMM yyyy"}
groups:
  - {id: parties, title: Parties, fields: [client_name, consultant_name]}
rules:
  - id: sign_after_start
    check: consultant_signature_date >= effective_date
    when: null
    message: "The consultant cannot sign before the agreement takes effect."
    severity: error                # error | warning | escalate
    fields: [consultant_signature_date, effective_date]
computed:
  milestone_count: "milestones|length"
  total_fee: {expr: "fee * 1.09", type: money}
hints:
  - {field: client_name, note: "Use the name on the ACRA record."}
scrub:
  keep: [custom:MatterType]
  remove: []
```

`scrub.keep`/`scrub.remove` are copied into `CompiledTemplate.scrub_keep`/`scrub_remove`.
`may_stay_pending` is read and has no effect (§21, OVL014).

Field keys: `label, ask, help, example, type, required, default, format, currency, display, multiline,
may_stay_pending, choices, min_items, max_items, fields`. Any key in `STRUCTURE_KEYS` (`when`,
`condition`, `conditional`, `visible_if`, `gate`, `depends_on`, `loop`, `variables`), at any level, is
OVL006: the overlay never restates structure. Unknown keys are OVL001. `computed` values may be a
plain string (the expression) or a mapping.

### 7.2 Merge

Overlay wins for wording, type (when compatible, §7.3), required, default, format, currency, display,
choices (labels; extra keys), list limits, item fields, order and groups, rules, computed, naming,
review, meta. The overlay cannot add a field the template does not use (OVL003, ignored), and cannot
change reachability.

Type compatibility: overlay may narrow `text` to `text_block`, `email`, `date`, `number`, `money` or
`choice`; may set `number` ↔ `money`; must agree with `boolean`, `list` and template-derived `choice`
(a choice field may not become `text`). Anything else is OVL004.

### 7.3 Drift (§5.3 of the PRD)

| Situation | Behaviour | Code |
|---|---|---|
| Template gains a variable the overlay does not mention | Still asked, with derived label/ask/type | OVL002 warning |
| Overlay names a field the template no longer uses | Ignored | OVL003 warning |
| Type conflict | Compilation error; `start` refuses (DriftConflict, exit 9) | OVL004 error |
| Template edited after approval (`approved.template_sha256` ≠ template hash) | Effective status `needs_review`; generation proceeds; the warning is written into the job's `warnings` and the record | OVL005 warning |
| `status: ready` with no `approved` | Treated as `draft` | OVL013 warning |

`find` and `start` warn on any effective status other than `ready` (GEN-5).

## 8. Typed values and filters

### 8.1 Type set and canonical forms

| Type | Canonical (job file JSON) | Python in context |
|---|---|---|
| `text` | string, one line, NFC, trimmed | `str` |
| `text_block` | string with `\n` line breaks, NFC, lines right-trimmed, outer blank lines removed | `str` |
| `number` | string decimal, e.g. `"48000"`, `"12.5"` (never a JSON float) | `NumberValue` |
| `money` | `{"amount": "48000.00", "currency": "SGD"}` (2 decimal places) | `MoneyValue` |
| `date` | `"YYYY-MM-DD"` | `DateValue` |
| `boolean` | `true` / `false` | `BoolValue` |
| `choice` | the key, e.g. `"bank_transfer"` | `ChoiceValue` |
| `email` | string, domain lower-cased | `str` |
| `list` | items in `JobFile.lists[name]`, each with a stable `uid` | `list[dict]` |

`entered` keeps the text exactly as received (before normalisation). Display uses the field's
`format`; the table shows display and, when it differs, nothing else (the entered text is in the
record).

### 8.2 Parsing (ENG-6), en-SG

| Input | Field | Result |
|---|---|---|
| `2026-12-05` | date | ok |
| `5 December 2026`, `5 Dec 2026`, `December 5, 2026` | date | ok |
| `5/12/2026`, `05.12.2026`, `5-12-2026` | date | 2026-12-05, **confirm** ("read as 5 December 2026, day/month") when both parts ≤ 12 and differ; ok when unambiguous (`25/12/2026`) |
| `5/12`, `5 Dec` | date | current year (in the pack's timezone), **confirm** ("year assumed") |
| `today` | date | today in the pack's timezone, ok; the echo and table show the concrete date |
| `next Friday`, `tomorrow`, `end of month` | date | **rejected**: "relative date: give the date (the interviewer may propose one with !from suggested)" |
| `SGD 48,000`, `S$48,000.50`, `48,000 SGD` | money | ok |
| `48000` | money | currency from field/meta; none known → **confirm** ("currency assumed SGD") |
| `$48,000` | money | **confirm** ("which dollar? assumed SGD") |
| `1.000,50`, `1,00,000` | money/number | **confirm** with the en-SG reading |
| `yes/no/y/n/true/false/1/0` | boolean | ok; anything else rejected. **Text fields never coerce** (D6) |
| key or label, case- and space-insensitive | choice | ok; otherwise rejected with the keys as suggestions |
| `a@b`, `A@Example.COM` | email | needs exactly one `@` and a dot in the domain; domain lower-cased |

A value whose normalisation flagged `encoding_suspect` (a `?` between letters with no other non-ASCII
in a stdin body) is **confirm** with "possible encoding loss: re-send via --in".

### 8.3 Locale

4.0 implements exactly one locale set: `en-SG` (day/month, `,` thousands, `.` decimal), plus ISO dates
everywhere. `meta.locale` with any other value gives OVL011 and en-SG parsing; every ambiguous form is
flagged for confirmation anyway, so nothing is guessed silently. Timezone: `meta.timezone`, else
`Asia/Singapore`; if `zoneinfo` has no data on the host, a fixed UTC+8 offset.

Integers that Jinja itself produces (`loop.index`, `|length`, `|plural`'s count) are plain Python
`int`s and print as plain digits (`1200`, never `1,200`); only `number`/`money` field values get
thousands separators. Values in the job file are their JSON forms: ISO date string, decimal string,
`{"amount", "currency"}`, `true`/`false`, choice key.

### 8.4 Control characters (ENG-3; report 13 item 2)

`values.normalise.normalise(text, type)` runs on every value before parsing. All types: NFC; strip BOM;
NUL, U+FFFD or a lone surrogate → `normalise` raises `EncodingRefused`, which `apply` reports as a
rejected line ("encoding loss: re-send via --in"); U+E000/U+E001 removed. Single
line types: CR, LF, VT (`\x0b`), TAB → one space; every other C0/C1 control removed; trimmed. `text_block`:
CRLF/CR/VT → `\n`; TAB kept; other controls (BEL `\a`, FF `\f`, …) removed. No other control character
reaches the renderer. Each character of report 13's table has a regression test.

### 8.6 YAML and JSON inputs are strings first

PyYAML's resolvers retype values before any CoQuill parser sees them (verified: `country: No` → False,
`1.10` → 1.1, `012` → 10, `12:30` → 750, choice keys `yes`/`no` → True/False, `on: 2026-12-10` → a date).
Rule: every YAML the engine reads (overlay, `fill` answers, authoring bodies, plans, `migrate` input)
is loaded with `yamlio.load` (PyYAML `BaseLoader`: every scalar a `str`). Field values then go through
`values.parse.parse_value` like any `set` value; structural overlay settings use `yamlio.to_bool`
(`true`/`false` only) and `yamlio.to_int` (digits only). `yamlio.dump` quotes any string a YAML 1.1
reader would retype. JSON answers files: a string goes through `parse_value`; a non-string scalar is
accepted only for a field of the matching type (bool for boolean, integer or decimal for number/money);
anything else is a rejected line.

### 8.5 Filters (ENG-10)

The environment holds exactly: `date(fmt)`, `iso`, `money(style)`, `in_words(style)`, `ordinal(style)`,
`plural(singular, plural)`, `join(sep, last, attribute)`, `length`, `slug`, `upper`, `lower`, `title`,
`capitalize`, `trim`. Anything else is TPL006. Date formats are an LDML subset (`d dd M MM MMM MMMM yy
yyyy EEEE`, quoted literals). Signatures and examples are in `values/filters.py`.

Computed values (overlay `computed`) are the only place arithmetic is allowed; they are evaluated with
the same environment over canonical-unwrapped inputs, typed by `type` when given, and printable in the
template by name. A computed name colliding with a field is OVL009.

## 9. The job file

### 9.1 Location and identity

- Path: `output/<job_id>/<job_id>.job.json` under the project root. The job folder also holds outputs,
  `record.md`/`record.json`, `inbox/` (for `--in` files), and possibly `compiled.json` (cache fallback).
- `job_id` = `<slug>_<YYYY-MM-DD>_<NN>`: `paths.pack_slug(pack folder name)` (lower-case; runs of other
  characters become `_`, so `Bonterms_Mutual_NDA` → `bonterms_mutual_nda`), the local date in the pack's timezone, `NN`
  the next free number for that prefix in `output/` (two digits minimum). Regex `paths.JOB_ID_RE`.
- `job_uid`: 32 random hex characters. `terminator` = `COQUILL_END_` + first 4 characters of base32 of
  the uid bytes (e.g. `COQUILL_END_7Q3F`).
- Authoring workspaces are `author/<pack>` with the pack folder name as is (`paths.WORKSPACE_ID_RE`). Interview commands given a workspace id, and authoring
  commands given a job id, raise `ModeError` (exit 7) naming the right command family.

### 9.2 Contents

`JobFile` (schema `coquill.job/1`): identity (`job_id`, `job_uid`, `terminator`, `version`), pack
identity (`pack`, `template_sha256`, `overlay_sha256`, `compiled_cache_key`, effective
`template_status`, `review_required`), `engine_version`, timestamps, `status`, `unattended`,
`start_fingerprint`, `from_job`, `scalars` (name → `ValueEntry`), `lists` (name → `ListItem[]`),
`acks`, `turns`, `events`, `outputs`, `signoff`, `notice`, `warnings`.

`ValueEntry`: `value` (canonical, None when pending/skipped), `entered` (as received), `source`
(`ValueSource(kind, ref, quote)`), `state` (`set`, `needs_confirm`, `pending`, `skipped`), `reason`,
`turn`, `seq`. Pending and skipped are ordinary entries with those states; "missing" is the absence of
an entry.

### 9.3 Sources and how the table names them

| `SourceKind` | Set by | State on arrival | Table "Source" |
|---|---|---|---|
| `user` | `!from user` (default) | set (gates/choices need `!quote`) | you |
| `file` (ref = file name) | `!from file:<name>` | set | from <name> |
| `default` | engine, when the author's default is accepted | set | default |
| `suggested` | `!from suggested` | needs_confirm | suggested by Claude, confirm |
| `job` (ref = job id) | `start --from-job` | needs_confirm | from job <id>, confirm |
| `tool` (ref = tool name; GEN-17) | `!from tool:<name>` | needs_confirm | supplied by <name>, confirm |
| `answers` (ref = file[:row]) | `fill`, `batch` | set | answers file |
| `party` | reserved (GEN-12, Later) | — | — |

Defaults: a reachable field with an author default and no entry is answered by its default from the
start (in `answered()`, in the context, and in the index as filled); when the job first reaches review,
each such default is written as a `default` entry (event `value_set`, source default) so the record
shows it. Nothing about reachability changes at that moment. A relative default (`today`) is resolved and shown as the concrete date (report 12 A7).

GEN-15: setting a gate field (non-empty `gates`) or any choice from `user` requires a `!quote` line for
that path (the user's own words); without it the line is rejected ("this answer opens or closes
clauses: include the user's words with !quote"). `!from suggested` on a gate or choice is rejected unless
the field has an author default. Suggested and other needs-confirm values block `finish` (GEN-4) until
`!confirm <path>` or a re-send from `user`.

### 9.4 Events

Append-only; `seq` increases by one; `at` is UTC ISO with `Z`. Kinds (`job.events.EVENT_KINDS`):
`job_created`, `imported_from_job`, `notice_ack`, `turn` (one per set: n, body sha, transport),
`value_set`, `value_changed`, `value_cleared`, `value_confirmed`, `pending`, `skipped`,
`line_rejected`, `item_added`, `item_removed`, `gate_opened`, `gate_closed`, `invalidated`,
`rule_ack`, `undo`, `cancel`, `reopen`, `status_warning`, `render`, `render_failed`, `signoff`,
`resumed`. Value events carry the full new `ValueEntry` (path, value, entered, source, state, reason)
so that the state can be rebuilt from the log alone (`job.apply` uses this for `undo`). `save` refuses
to write a job whose event list does not extend the on-disk list.

### 9.5 Idempotency, undo, start replay (ENG-19)

- Order inside every body-taking mutating command (`start`, `set`, `undo`, `signoff`, author bodies):
  lock → `job.turns.check_turn(job, n, body_sha)` (replay or conflict, **before** `apply_body`) → apply →
  build the Response → `job.turns.record_turn(...)` with that Response → save. F owns `job/turns.py`;
  the commands (D, L, G–J) call it.
- Every `set` body starts with `!turn <n>` (n ≥ 1; the model counts user messages). `turns[str(n)]`
  records the body hash, the event range and the response as first returned.
  - Same `n`, same body hash → no change; the stored response is re-emitted with `replayed: true` and
    its original exit code.
  - Same `n`, different body → `TurnConflict` (exit 5), message names the next free turn.
  - `n` need not be consecutive; the footer always says `next: !turn <max+1>`.
- `[+]` creates an item whose uid is `sha256(job_uid, n, lineno)[:8]`, so a replay or rebuild yields the
  same uid; a retried turn is a replay, so `[+]` never appends twice.
- `undo <job> [--turn N]`: with `--turn N`, undoes turn N only if it is the latest non-undone turn; a
  repeat when N is already undone is a no-op replay (idempotent); without it, the latest. It marks the
  turn `undone`, rebuilds values by replaying every value event
  except undone turns', and appends an `undo` event. The undone turn number stays used.
- `start` without `!turn` is turn 1. `start_fingerprint` = sha256 of (template sha, body sha,
  from_job). A `start` whose fingerprint matches a collecting job with no turn after its start turn
  returns that job (`replayed: true`) instead of creating another. Without a connected folder a
  duplicate is harmless and not deduplicated across sessions.

### 9.6 Notice (GEN-9, GEN-16)

The first `start` in a project with no acknowledgement carries `notice:` (answers pass through Claude;
job files and outputs hold client information; scope wording by role). `notice --role <role>` records
`NoticeAck(role, at, notice_version)` in `<root>/.coquill/notice.json` and the next jobs copy it into
`JobFile.notice`. In a scratch folder the acknowledgement travels inside the job file.

### 9.7 Finish pipeline

`finish <job>`: load (locked) → recompile check (template hash vs job; a changed template at
`needs_review` adds `OVL005` to `warnings`) → `render.checks.completeness` (gaps → exit 3, state stays
collecting/review) → `evaluate_rules` (error rules and unacked escalations → exit 3) → `build_context`
(`final` or `draft`) → `adapter.render` (sandboxed env, autoescape, StrictUndefined, footnotes once) →
`word.scrub` → `word.structure.check_output` (+ leftover/residue/scaffolding) → `word.text.docx_to_text`
(`<stem>.txt`) → review copy if asked (`<stem>.review.docx`) → `word.pdf.convert` (soft); that is
`render_job`, which returns a `RenderOutcome` and neither mutates the job nor writes the record. The
`finish` command then appends `render` events and outputs, sets status `done`, calls
`render.record.write_record`, and saves. `word.scrub.verify_scrubbed` (OUT010) runs after the scrub. Files are written under `.partial` names and
renamed at the end, so a failure leaves no output. A failed render keeps every answer (decision 6).

Naming: overlay `naming` rendered with the shared environment, else the job id; `_v<n>` for version > 1;
`_DRAFT` appended when the pack requires review and is not yet signed off, and for `--draft` renders with
`[PENDING: …]` markers (those never finish the job and can never be signed off). `signoff` renames
`<stem>_DRAFT.*` to `<stem>.*` and records `Signoff(by, at, output_sha256, output_path)`.

`reopen` (done → collecting) increments `version`; earlier outputs are never touched. `cancel` sets
`cancelled` (terminal; only `purge` and `status` act on it) and writes the record.

### 9.8 Atomic write and lock

`util.atomic_write`: temp file in the same directory, write, flush, fsync, `os.replace`, fsync the
directory where supported. `util.FileLock`: `<job file>.lock` created with `O_CREAT|O_EXCL` holding pid,
host, time, command. A lock is broken (event `resumed` notes it) when either holds: it was taken on
this host and its pid is no longer alive (at once: a command killed mid-call must not lock the job out,
ENG-5); or it is older than 10 minutes, whatever the host or pid (no engine call lasts that long, so
this clears a lock left by an earlier cloud session and one whose pid was reused). Otherwise
`LockedError` ("job open elsewhere", exit 8). Every mutating command holds the lock for the whole call
and writes the job file once. The one exception is a `fill` (or a `batch` row) with no gaps, which
writes it twice: before the render and after it (see below).

**Temp files a killed command left (owner's ruling, 2026-12-06).** A kill between writing a temp file
and renaming it leaves `<file>.tmp-<pid>-<8 hex>` in the job folder. For the job file and the record
that is a copy of the answers, in the folder the user sees. Readers ignore it. The next command that
takes the job's lock removes it, before it loads the job (`job.store.clear_leftovers`, called by
`open_job` and by `import_job_file`). The rule, by exact name and only for files directly in
`output/<job>/`:

- Temp files of `<job>.job.json`, `record.md` and `record.json` are removed. Every writer of those three
  holds the job's lock, so with the lock held none of them can still be in use.
- Temp files of the lock (`<job>.job.json.lock.tmp-…`) may belong to a command that is waiting for the
  lock right now. They are removed by the rule that breaks a lock: the pid in the name is not alive on
  this host, or the file is older than 10 minutes (`util.writer_gone`).
- Nothing else is touched: not a temp file of the compiled-template cache (commands that take no lock
  write it; it holds the template, not the answers), not a lock moved aside while it was being broken
  (`.lock.stale-…`), not a name of any other shape, not a folder or a link, not a file of the user's.
  `purge` removes the folder whole.

No event records the removal: the names carry a pid and random digits (R8), and the `resumed` event for
the broken lock already marks the kill. A file that cannot be removed is left, and the command goes on.
Commands that take no lock (`status`, `explain`) remove nothing. A command whose lock was broken after
10 minutes while it was still running would find its temp file gone and fail at the rename, having
written nothing; no engine call lasts that long.

**A folder a killed `start` or `fill` left (owner's rulings, 2026-12-06 and 2026-12-10).** `start` and
`fill` reserve `output/<job>/` and then save the job file. Killed before that first save they leave a
folder with no job file: no command opens it, `status` does not list it, and a retried `start` takes
the next number. It holds the answers, in a temp copy of the job file.

`fill` saves before it renders. A `fill` with no gaps saves the job file once the answers are applied,
runs the finish pipeline, and saves again. Until 2026-12-10 it saved once, at the end, so a kill after
the documents were moved into place left documents and a record in a folder with no job file, which no
command could remove. Now a `fill` killed in the render or after it leaves an open unattended job with
every answer recorded: `status` lists it, `finish <job>` completes it (removing the staging folder and
any document the killed run left, §9.7), and `purge` removes it. A rerun of `fill` makes a new job and
leaves that one; nothing marks the two as the same request. The second save extends the first by the
append-only rule; event data is a snapshot taken when the event is appended, so nothing the render
does to a value can make it refuse.

So the only thing either command writes in the folder before its first save is its lock and the temp
files of §9.8 above. `purge <job>` takes a folder with no job file when every entry directly in it is
one of these, by exact name, as a real file and never a link or a folder:

- the job's lock, `<job>.job.json.lock`;
- a temp file of the job file;
- a temp file of the lock whose writer is gone (`util.writer_gone`).

Each name carries the job's id. `purge` takes the job's own lock for it, not the lock it uses for an
empty folder, so a `start` or `fill` still running there refuses the purge (`LockedError`) and a dead
one's lock is broken by the usual rule. The folder is checked again once the lock is held; a job file
that appeared, or any other entry, refuses it, and nothing but that dead lock has been removed. The
preview and `--yes` apply the same check, and the preview breaks a dead lock as any locked command
does. One entry of any other name and the folder is refused as before ("not a CoQuill folder"): a
document, the record, a staging folder, an `inbox/`, another job's files.

Still open:

- **Nothing points at a folder with no job file.** `status` shows `open: none` for a `start` or `fill`
  killed at its first save; the user has to notice the folder.
- **Authoring workspaces.** Neither rule above covers them: workspace writers were not checked against
  the workspace lock, and `purge author/<pack>` is as strict as before.

### 9.9 No folder (GEN-14)

Same code path. `paths.discover` marks the root `scratch` when it has no `templates/` and no existing
`output/` (an empty or `authoring/`-only root is scratch), and writes `<root>/.coquill/scratch` the first
time it does; a root with that marker stays scratch even after `start` creates `output/`. **Unpinning
rule:** a marked root that later holds `templates/` with at least one pack is connected again, and the
marker is removed (a user who starts in an empty folder and then adds templates is not left in
deliver-the-file mode). `doctor` reports the folder case and whether the marker is present. *Module to
change: `paths.discover` (E); as built it keeps the marker for the life of the root.* In scratch mode responses at `review`, `done` and
`cancelled` (and `status <job>`) carry `deliver: <path to the job file>`: the interviewer hands that file
to the user. `resume <file> [--template PATH]` imports an attached job file into `output/<job_id>/`
(refusing a file whose job id already exists with a different `job_uid`, or whose event log has
diverged from, or is shorter than, the one on disk), binds it to the uploaded template when given, and
prints the resume card. Templates come from an upload or project knowledge: `start <path>` accepts a
pack path, and a file that is not inside a pack is taken into a private pack first (§27).

Pack resolution for every job command (`template.pack.resolve_for_job`): `resume --template` if given;
else `job.pack_dir` when its template's sha256 equals `job.template_sha256`; else the pack named
`job.pack` in the search dirs (a hash mismatch adds a `status_warning` event and OVL005 to `warnings`);
else `TemplateNotFound` naming the expected hash.

Job store behaviour the commands rely on (E, as built): `store.create` reserves `output/<id>/` and
returns the job without writing the file or taking the lock (the command saves it); `open_job` may
append a `resumed` event when it broke a stale lock; `list_jobs` skips damaged job files, and `status`
must report them (one line each, `damaged: <path>: <reason>`), never hide them. `status` marks a job or
workspace **stale** when its last event is more than 14 days old (ENG-21).

`--in` files: for job commands `output/<job>/inbox/`; for jobless bodies (`start`, `find`, author
commands, `adopt`) `<root>/.coquill/inbox/`
(`ProjectPaths.inbox`). The engine deletes a file it ingested from either inbox and never deletes files
elsewhere. These are the only paths the model writes. The T3 allow-list as tested (D): the engine writes only
`output/<job>/**`, `templates/<pack>/.coquill/**`, and under `<root>/.coquill/`: `cache/**`,
`notice.json`, `scratch`, `inbox/**`.

## 10. Protocol

### 10.1 The `set` input grammar

Transports (identical grammar):

- **Here-document** (POSIX shells): `… set <job> <<'COQUILL_END_7Q3F'` … `COQUILL_END_7Q3F`. Quoted
  terminator, so `&`, `$`, quotes and backslashes arrive intact. Use the job's own terminator (start
  uses `COQUILL_END`).
- **File**: `set <job> --in <path>`. Required under PowerShell, for bodies over 8,000 characters, and
  after an encoding refusal. Put the file in `output/<job>/inbox/` (jobless commands: `<root>/.coquill/inbox/`, §9.9); the engine
  deletes it there after a successful parse, and never deletes files elsewhere.

Decoding: read bytes (`sys.stdin.buffer` or the file); strip a UTF-8 BOM; strict UTF-8 (failure →
`EncodingRefused`, exit 5, nothing applied); CRLF and CR → LF; NUL or U+FFFD anywhere → `EncodingRefused`;
more than 2,000,000 bytes → `BodyTooLarge`.

Grammar (one logical line per item; `name` = any ASCII Jinja identifier `[A-Za-z_][A-Za-z0-9_]*`;
style is NAM003's business, not the grammar's):

```
body       = [ "!turn" SP n LF ] *line "!end" *(LF)          ; set: !turn required (GrammarError)
line       = blank / directive / assign
assign     = path ":" SP text LF                             ; text = everything after ": ", literal
           / path ":" SP "|" LF 1*( "  " text LF / LF )      ; block: lines indented 2 spaces; ends at
                                                             ;   the first non-empty line not indented
path       = name / name "[" ( "+" / "-1" / n ) "]" "." name ; items are 1-based
directive  = "!from" SP source                               ; applies to following lines
           / "!quote" SP path ":" SP text                    ; the user's words for that path (gates)
           / "!pending" SP path [ ":" SP reason ]            ; "I don't know yet"
           / "!skip" SP path                                 ; optional field: "not given"
           / "!unset" SP path
           / "!confirm" SP path                              ; promote needs_confirm to set
           / "!remove" SP name "[" n "]"
           / "!ack" SP rule-id [ ":" SP text ]               ; escalate rule, with the user's words
           / "!asked" SP name *( "," name )                  ; optional: what was asked (record only)
           / "!role" SP ( "lawyer" / "supervised" / "self" ) ; start bodies only: records the
                                                             ;   first-run notice acknowledgement
source     = "user" / "suggested" / "default" / "file:" text / "tool:" name / "job:" job-id
```

- `!end` must be the last non-blank line. A non-empty body without it is `TruncatedInput` (exit 5,
  nothing applied): this is how a here-document cut short by a stray terminator line is detected. Any
  non-blank line after `!end` is `GrammarError`. A line equal to `COQUILL_END…` inside the body is
  `GrammarError` (a broken here-document).
- An empty body (zero logical lines, `!end` optional) is legal for `start` only.
- Line structure comes from LF only. After decoding, CRLF is LF; a lone CR inside a line is data (it
  reaches the value and is normalised by type), never a line break, so it cannot inject a directive.
- `!role <role>` (start bodies only) records the GEN-16 acknowledgement in the same call as the opening
  answers, so a first interview whose opening message also gives the role stays within T4a.
- Lines are applied in order, each on its own. Per-line problems (no `:`, unknown directive, unknown
  field, wrong mode, parse rejection, hidden field, gate without quote) reject that line only and are
  reported `rejected: line <n> <path>: <reason>; did you mean <a>, <b>?`. A dependant set before its
  gate in the same body is retried once after the other lines.
- Lines starting with `#` are data, not comments. Leading/trailing spaces in `text` are kept until
  type normalisation.
- Correction = set the field again (response `changed:` and consequences). "I don't know yet" =
  `!pending`. Very long values: a block (`|`) via `--in`; up to 200,000 characters per value.
- `[+]` adds an item; `[-1]` is the last item, including one added earlier in the same body; an index
  beyond the list is rejected; `!remove list[n]` removes item n (uids of others unchanged).

Example:

```
python3 "${CLAUDE_SKILL_DIR}/scripts/coquill.py" set nda_2026-11-29_01 <<'COQUILL_END_7Q3F'
!turn 4
!from user
counterparty_name: Baker & Finch Energy LLP
!quote governing_law: let's go with Singapore law
governing_law: singapore
purpose: |
  Evaluating a joint venture for
  solar inverters in Southeast Asia
milestones[+].title: Site survey
milestones[-1].due_date: 5/12
!pending term_of_nda: client to confirm
!from file:Baker_Finch_letter.pdf
counterparty_address: 1 Raffles Place, #20-01, Singapore 048616
!end
COQUILL_END_7Q3F
```

### 10.2 Text responses

The table below fixes the order of text lines (it overrides `Response`'s field order). Payload
lines (`match:`/`candidate:`, `open:`, the resume card's `template:`/`unconfirmed:`/`recent:`/
`reminder:`, `field:`/`help:`/`clause:`, `folder:`/`can:`, `batch:`, `pack:`, `stage:`/`summary:`/
table/`question:`/`files:`) come right after `notice:`. `protocol.text.card_plain(card)` is the
plain-chat form of a card (GEN-3).

Line 1 is always `state: <state>  mode: <mode>` followed by `  job: <id>` or `  workspace: <id>` when
there is one. States (closed set, `schema.response.State`): `collecting`, `review`, `done`, `cancelled`
(job); `authoring` (author mode); `info` (jobless commands: find, status list, doctor, lint, purge,
migrate, notice, test); `error` (any failure). Then labelled lines in this fixed order, each omitted
when empty:

| Key | Content |
|---|---|
| `replayed:` | `same turn sent again; no changes applied` |
| `notice:` | first-run notice text |
| `accepted:` | `name; name=display (from "entered"); milestones[1].title` (display only when it differs from entered) |
| `confirm:` | one line per value: `path "entered" -> display: reason. Ask the user.` |
| `rejected:` | one line per input line: `line <n> <path>: <reason>[; did you mean a, b?]` (first 10, then `rejected: +N more`) |
| `changed:` | `path old -> new` |
| `opened:` / `closed:` / `invalidated:` | `f1*, f2 (because seat = icc)`; closed values are kept, excluded |
| `fields (* required, = filled, ? pending, ~ confirm, - skipped):` | the index, `name[:type][mark]` joined by ` | `; lists `name:list[2]` |
| `hidden:` | `name (when <expr>)`, comma separated |
| `ask:` | up to 3: `"<question>" (field, type[, optional][, default <display>][, help: <help>])` |
| `card:` | compact JSON `{"kind","field","question","header","options":[{"label","value","description"}],"multi"}` |
| `handoff:` | `pdf: <reason>; offer the host's PDF skill on <path>` |
| `rules:` | failed rules (RUL001 any severity, RUL002 escalations awaiting `!ack`): `rule_id: message`. They travel in `Response.findings` (from `InterviewView.rules`); a job whose required fields are all filled but has an error rule stays `collecting` and this line says why |
| `progress:` | `<filled>/<total> required[, <p> pending][, <c> to confirm]` |
| `review (relay as given) page i/n:` | then a Markdown table `| Field | Value | Source |` |
| `gaps:` | finish: `field: reason` |
| `outputs:` | `kind path[ (draft)]` per line |
| `checks:` | `name ok|warn|fail[: detail]` |
| `warning:` / `note:` | one finding per line: `CODE location: message` |
| `error:` / `hint:` | `CODE: message`; one-line advice |
| `deliver:` | scratch folder: the job file to hand to the user |
| `open:` / `workspace:` / `damaged:` | `status` list payload: `damaged: <path>: <reason>` for a job or workspace file that could not be read (never hidden) |
| `next:` | `!turn 5 · end the body with !end · terminator COQUILL_END_7Q3F` |

Collecting (after a `set`):

```
state: collecting  mode: interview  job: nda_2026-11-29_01
accepted: counterparty_name; governing_law=Singapore; purpose; milestones[1].title
confirm: milestones[1].due_date "5/12" -> 5 December 2026: year assumed, read as day/month. Ask the user.
rejected: line 9 counterparty_adress: unknown field; did you mean counterparty_address?
opened: seat_city* (because governing_law = singapore)
fields (* required, = filled, ? pending, ~ confirm, - skipped): purpose=* | effective_date:date* | term_of_nda? | governing_law:choice=* | seat_city* | counterparty_name=* | milestones:list[1]~
hidden: ea_days (when seat == 'icc' and emergency_arbitrator)
ask: "When does it take effect?" (effective_date, date, default 29 November 2026)
ask: "Which city is the seat of arbitration?" (seat_city, text)
card: {"kind":"add_another","field":"milestones","question":"Add another milestone?","header":"Milestones","options":[{"label":"Add another","value":"yes"},{"label":"That's all","value":"no"}],"multi":false}
progress: 4/7 required, 1 pending, 1 to confirm
next: !turn 5 · end the body with !end · terminator COQUILL_END_7Q3F
```

Review:

```
state: review  mode: interview  job: nda_2026-11-29_01
accepted: term_of_nda=2 years
review (relay as given) page 1/1:
| Field | Value | Source |
|---|---|---|
| Purpose | Evaluating a joint venture for solar inverters in Southeast Asia | you |
| Effective date | 29 November 2026 | default |
| Counterparty name | Baker & Finch Energy LLP | you |
| Counterparty address | 1 Raffles Place, #20-01, Singapore 048616 | from Baker_Finch_letter.pdf |
card: {"kind":"confirm","question":"Ready to create the document?","header":"Confirm","options":[{"label":"Create it","value":"finish"},{"label":"Change something","value":"change"}],"multi":false}
progress: 7/7 required
next: !turn 6 · end the body with !end · terminator COQUILL_END_7Q3F
```

In `review` the `fields:` index is omitted (the table replaces it, and `hidden:` and `ask:` are empty);
the whole review response, table page included, stays within the 1,100-token budget.

Done: `state: done …`, `outputs:` (docx, txt, pdf or `handoff: pdf`, record), `checks:`, warnings (e.g.
OVL005), `deliver:` in scratch mode, and for review-required packs a line `note: draft until signed off:
signoff <job>`. Error: `state: error  mode: <mode>[  job: …]`, `error: E_CODE: message`, `hint:`, plus
`gaps:`/`warning:` lines from `details`. Authoring: `state: authoring  mode: author  workspace:
author/<pack>`, then `stage: S3 decide (open)` and the StageReport's summary, table (Markdown), open
questions and files.

### 10.3 JSON mode (ENG-13)

`--json` prints `{"coquill": "coquill.response/1", "engine": "<version>", ...to_jsonable(Response)}`.
Every key of `Response` is always present (empty list/null when unused). JSON is not budgeted; the
review table is paged the same way. Schema snapshot tests: `tests/unit/protocol/test_json_schema.py`
records the key set and types per command; a change is a schema bump.

### 10.4 Payload per command

| Command | State on success | `payload` |
|---|---|---|
| find | info | `FindResult` |
| start, set, skip, undo, explain, cancel, reopen | collecting / review / cancelled | None (`explain`: `ExplainResult`) |
| status (no job) | info | `StatusList` (jobs, workspaces, damaged files; text lists each newest first, capped with `+N more`) |
| status <job>, resume | job state | `ResumeCard` |
| status <job> --table N | job state | None (the page is in `Response.review`) |
| finish, fill, signoff | done | None (outputs, checks) |
| batch | info | `BatchSummary` |
| doctor | info | `DoctorReport` |
| lint | info | `LintReport` (or list with `--all`) |
| purge, notice, migrate, test | info | None (lines in `checks`/`outputs`) |
| adopt, author * | authoring | `StageReport` |
| adapt | info | `AdaptReport` (source, template path for `start`, fields, change lines); state `error` with `rejected:` lines and exit 5 when an entry cannot be placed |

### 10.5 Token budget (T2, T4a)

Estimator: `protocol.budget.estimate_tokens(text) = ceil(utf8_bytes / 3)`, deterministic and pessimistic
(≈ 30% above a four-characters-per-token count, matching the newer tokenizer). Release CI also counts
with the pinned model tokenizer.

| Response | Budget (estimated tokens) |
|---|---|
| Any interview response (start, set, status, explain, skip, undo, …) | 1,100 (T2's 1,200 with margin) |
| One page of the confirmation table (rows 1,600 + the rest) | 1,900 (T2: "paged and bounded separately") |
| One page of `status <job> --fields N` (the index line) | 900 |
| Resume card (`status <job>`) | 400 |

Arithmetic (reviewer, bytes/3): an 80-field index with nothing filled is 687; ten rejected lines add
367; state, ask, progress and footer add 79; total 1,133 > 1,100. So line counts are capped from the
start and the shrink order goes further.

Caps always applied (`protocol.budget`): `confirm:` 8 lines, gate-change lines 6, finding/`rules:` lines
5, `rejected:` 10; beyond a cap one line `+M more (status <job>)`.

Shrink order when over budget, re-measuring after each step:

Always (no pressure needed): echoed values over 80 characters print as 60 + `… (N chars)`, help is cut
at 160, line breaks in values print as ` / `.

1. Drop help: `ask:` help and card option descriptions go; echoes shorten to 24 characters.
2. Drop `:type` codes from filled index entries.
3. Reduce `ask:` lines from 3 to 1; drop all but the first `card:`.
4. Print `hidden:` as names only, then as a count.
5. Collapse filled index entries to `+N filled (status <job> lists them)`; `FieldIndex.collapsed_filled = N`.
6. Drop the remaining `card:` (cards and asks are offers; they never crowd out the index).
7. Drop `:type` codes from **all** index entries.
8. Reduce `rejected:` to 3 lines plus `+M more`; `confirm:`, gate, `changed:`, findings, `gaps:`,
   `checks:` and status-list lines to their pressed caps.
9. Limit `accepted:` to a count.
10. Drop the `ask:` lines.
11. Last resort, `index_page`: keep as many unfilled, pending and to-confirm names as fit and end the
    index with `+M more fields (status <job> --fields 1 lists them all)`. Unfilled names are never
    dropped while they fit the budget on their own. `status <job> --fields N` pages the whole index
    (every reachable field, filled ones too) at 900 tokens a page, ends each page with
    `fields page: i/n` and `more: status <job> --fields <i+1>`, so the pointer always works in text.

Cards: a card is offered only for a closed question with 2 to 4 options (the host's question card,
AskUserQuestion, takes 2 to 4). A choice with more options is an `ask:` whose `choices:` lists the first 8
keys, then `+N more; labels and help: explain <job> <field>`.

Lists: an index entry for a list names its item fields with required marks,
`repayments:list[0]{amount*,due_date*,note}*` (`IndexEntry.item_fields`), so a whole item can be
recorded from one message (GEN-2).

Never dropped: the state line, at least 3 `confirm:` and `rejected:` lines with their counts, gate
changes (capped), `progress:`, `error:`, `next:`. A response still over budget after step 11 is a bug;
`tests/unit/protocol/test_budget.py` asserts T2 on an 80-field fixture for every interview state,
including "nothing filled + 10 rejected lines".

Table paging: rows in `compiled.order`; a page holds as many rows as fit `TABLE_ROWS_BUDGET` = 1,600
estimated tokens (why 1,600: 80 rows of a ~25-character label, a value up to ~75 characters and a short
source are about 40 tokens each, 3,200 in all, so two pages; measured through the real CLI: 20-character
values 1 page, 40 and 75 characters 2 pages, 11 or 12 calls for ten messages), measured with `protocol.budget.row_tokens(label, value, source)` on **raw** strings (it
truncates values at 160 → 140 + count and escapes pipes exactly as the formatter prints them; fold a
flag into the source with `budget.source_cell(source, flag)`). F should call
`budget.paginate_rows(rows)` (pages in order, each ≤ 1,600, a lone oversized row gets its own page) and
put raw values into `ReviewRow`. The formatter omits the index, `hidden:` and `ask:` in `review`. The rest of a review response
(state, accepted, card, progress, next) fits the remaining ~300, so the whole response stays within
1,900. The Source column is empty for a row nobody supplied (no entry and no author default, or an
empty list). `review … page i/n`; the next page is `status <job> --table <i+1>`. For an 80-field fixture that
is about two pages (T4a's "+2"). A correction after review re-shows only changed rows
(`ReviewTable.changed_only`). Resume card (≤ 400): template + status line, progress, index (collapsed per
steps 5–6 if needed), unconfirmed values, last three events, and the two-line reminder: "one `set` per
user message with `!turn`; relay the table as given; never draft the document yourself."

## 11. CLI, errors and exit codes

### 11.1 Commands

Fixed prefix for every call (R13): `python3 "${CLAUDE_SKILL_DIR}/scripts/coquill.py" <command> …`.
Options always follow the command; `--json` and `--project DIR` are accepted by every command. **Values
never travel in arguments**: identifiers, field names, file paths and flags do; user text goes in the body
(`find`'s request, `signoff`/`freeze`'s name, all values). `cli.COMMANDS` maps each to its module.

| Command | Mode | Arguments | Body | Exit codes |
|---|---|---|---|---|
| `find` | admin | `["<request>"] [--limit N] [--in F]` | the request text (preferred) | 0 |
| `adapt` | interview | `<file> [--in F]` | YAML: `replace`, `remove`, `optional`, `insert` (§27) | 0, 5, 6, 9, 13 |
| `start` | interview | `<template> [--from-job JOB] [--in F]` | optional values | 0, 4, 5, 6, 9, 10 |
| `set` | interview | `<job> [--in F]` | `!turn n` + values | 0, 4, 5, 6, 7, 8, 12 |
| `explain` | interview | `<job> <field>` | — | 0, 6, 7 |
| `status` | interview | `[<job>] [--table N \| --fields N]` | — | 0, 6 |
| `resume` | interview | `<job-file> [--template PATH]` | — | 0, 5, 6 |
| `finish` | interview | `<job> [--draft] [--no-pdf] [--review-copy]` | — | 0, 3, 8, 9, 10, 11, 12 |
| `fill` | interview | `<template> --answers F [--draft] [--no-pdf]` | — | 0, 3, 6, 9, 10, 11 |
| `batch` | interview | `<template> --rows F.csv [--map F.yaml] [--draft] [--no-pdf]` | — | 0, 3, 6, 9 |
| `signoff` | interview | `<job> [--by NAME] [--in F]` | `by: <name>` (preferred) | 0, 12 |
| `cancel` / `reopen` | interview | `<job>` | — | 0, 8, 12 |
| `undo` | interview | `<job> [--turn N]` | — | 0, 8, 12 |
| `skip` | interview | `<job> <field>` | — | 0, 6, 12 |
| `notice` | admin | `[--role lawyer|supervised|self]` | — | 0 |
| `doctor` | admin | — | — | 0, 10 |
| `purge` | admin | `<job|author/pack> [--yes]` | — | 0, 6, 8 |
| `lint` | admin | `<pack|dir> [--all]` | — | 0, 9 |
| `test` | admin | `<pack>` | — | 0, 11 |
| `migrate` | admin | `<pack> [--write] [--typed]` | — | 0, 6, 12 |
| `adopt` | author | `<pack> [--in F]` | YAML provenance for the one source (as intake) | 0, 9, 12 |
| `author intake` | author | `<pack> --source F... --base F [--in F]` | YAML provenance | 0, 9, 12 |
| `author extract` | author | `author/<pack>` | — | 0, 10 |
| `author propose` | author | `author/<pack> [--in F]` | none (code) or YAML rows (model) | 0, 4 |
| `author decide` | author | `author/<pack> [--check] [--in F]` | YAML decisions | 0, 4, 13 |
| `author tag` / `verify` | author | `author/<pack>` | — | 0, 13 |
| `author redline` | author | `author/<pack>` | — | 0, 13 |
| `author accept` | author | `author/<pack> [--redline F]` | — | 0, 13 |
| `author enrich` | author | `author/<pack> [--in F]` | YAML overlay draft | 0, 9 |
| `author prove` | author | `author/<pack> [--in F]` | YAML answers per source | 0, 13 |
| `author freeze` | author | `author/<pack> --version X.Y.Z [--in F]` | `by: <name>` | 0, 13 |
| `author status` | author | `[author/<pack>]` | — | 0, 6 |

`find`, `notice`, `status` (no job), `doctor`, `lint`, `test`, `purge`, `migrate` belong to neither job
nor workspace; they answer `state: info  mode: admin` (`mode: interview` for status). Authoring bodies are
YAML documents followed by a final `!end` line, using the same transports and decoding as `set`.

### 11.2 Exit codes (`errors.ExitCode`)

| Code | Name | Meaning |
|---|---|---|
| 0 | OK | Done as asked |
| 1 | INTERNAL | Bug, or a skeleton stub (`E_NOT_IMPLEMENTED`) |
| 2 | USAGE | Bad arguments. argparse errors are normal `state: error` responses (`E_USAGE`, hint = usage line), in text and `--json`; `--help`/`--version` still exit 0 |
| 3 | INCOMPLETE | finish/fill/batch: required values, confirmations or acks missing; gaps listed |
| 4 | PARTIAL | set/start/author bodies: some lines applied, some rejected |
| 5 | INPUT_REFUSED | Whole body refused: encoding, truncation, turn conflict, size, grammar; nothing applied |
| 6 | NOT_FOUND | Template, job, workspace, field or file |
| 7 | MODE | An identifier of the other mode |
| 8 | LOCKED | Job or workspace open elsewhere |
| 9 | TEMPLATE_INVALID | Lint errors, compile failure, drift type conflict, refused document, pack layout |
| 10 | DEPENDENCY | lxml / docxtpl / python-docx missing for this operation |
| 11 | RENDER_FAILED | Strict render error, sandbox refusal, failed structural or output check |
| 12 | STATE_CONFLICT | Not allowed in the current state (set on done, signoff without review, …) |
| 13 | GATE_BLOCKED | Gate 1, tagging refusal, invariant check, freeze check |

As built for the job store (E): `purge` exits 2 (USAGE) for a target that is neither a job id nor
`author/<pack>`, and 12 (STATE_CONFLICT) for a folder that is not CoQuill's; `load` and `resume`/import
exit 5 (INPUT_REFUSED) for a damaged job file; `save` exits 12 for an event log that does not extend
the one on disk, or for a different `job_uid` at the same path.

### 11.3 Error taxonomy (`errors.py`)

`CoquillError(message, hint=, details=)` with class attributes `code` and `exit_code`. Classes and codes:
`InternalError` E_INTERNAL, `NotImplementedYet` E_NOT_IMPLEMENTED, `UsageError` E_USAGE,
`IncompleteError` E_INCOMPLETE (`details.gaps`), `InputRefused` E_INPUT_REFUSED > `EncodingRefused`
E_ENCODING, `TruncatedInput` E_TRUNCATED, `TurnConflict` E_TURN_CONFLICT, `BodyTooLarge`
E_BODY_TOO_LARGE, `GrammarError` E_GRAMMAR; `NotFound` > `TemplateNotFound`, `JobNotFound`,
`WorkspaceNotFound`, `FieldNotFound` (with suggestions in `details.suggestions`), `FileMissing`;
`ModeError` E_MODE; `LockedError` E_LOCKED; `TemplateInvalid` > `CompileError`, `LintErrors`
(`details.findings`), `DriftConflict`, `PackLayoutError`, `RefusedDocument`, `OverlayInvalid`;
`DependencyMissing` E_DEPENDENCY (`details.missing`, `details.needed_for`); `RenderError` >
`SandboxViolation`, `StructuralCheckFailed`, `OutputCheckFailed`; `StateConflict` E_STATE;
`GateBlocked` > `Gate1Blocked`, `InvariantFailed`, `TagRefused`, `FreezeBlocked`.

Raise when the command did not do its job. A command that did its job with reservations returns a
Response with `exit_code` set (PARTIAL for rejected lines, INCOMPLETE for finish gaps). `cli.main` turns
any exception into a `state: error` response: an unexpected Python exception becomes E_INTERNAL with the
type and message, never a traceback.

## 12. Authoring workspace (S0–S7)

### 12.1 Layout and lifecycle

`authoring/<pack>/` (`schema/authoring.py` module docstring lists every file). `workspace.json`
(`Workspace`) holds sources and provenance, `stages` (S0…S7 → `StageState`: pending, done, stale,
blocked), authoring `turns` (YAML bodies *may* carry `turn: n`; when present the job idempotency rule
applies, when absent the body is applied as given; the skill always sends it) and an
event log (used to measure attention time). Re-running a stage marks every later stage `stale`; a stale
stage must be re-run before the next. `author status` prints stages and the next action.

Every stage writes files; nothing is held in the conversation. Sources are copied once into
`sources/<source_id>.docx` (hash-checked) and never written again (AUT-9). Gates stay in the main
conversation: the engine never "accepts all".

### 12.2 S0 intake and census

`author intake <pack> --source A.docx --source B.docx --base A.docx` with a YAML body:

```yaml
confirmed_by: Jane Tan
sources:
  A.docx: {origin: "our firm's 2024 NDA form", licence: null, attribution: null, share_scope: firm,
           reuse: {basis: firm_form, quote: "it's our own form, fine to reuse"}}
  B.docx: {origin: "executed NDA, client X, anonymised", share_scope: private,
           reuse: {basis: engagement_terms, quote: "our engagement terms allow reuse"}}
!end
```

Census (`word.census.census`, stdlib only) emits a `CensusItem` per construct with a disposition
(report 13 §5): `encrypted` refuse (SRC001); `legacy_format` (.doc/.rtf) refuse (SRC002); `template_format`
(.dotx) handle by content-type swap; `macro_enabled` (.docm) refuse; `editing_restriction` warn (SRC004);
`tracked_change:<kind>` for every revision element (`ins, del, moveFrom, moveTo, rPrChange, pPrChange,
sectPrChange, tblPrChange, trPrChange, tcPrChange, cellIns, cellDel, cellMerge, numberingChange`) refuse
(SRC003); `comments` warn (evidence; SRC005); `endnotes` note; `footnotes` handle; `textbox` warn;
`content_control` handle; `data_bound_control` warn (tagging it is refused at S4; DOC015 at lint); `field:<TYPE>` handle (DATE/SAVEDATE
warn); `bookmark` (`_GoBack` ignored, `_Ref*` barriers) handle; `sections`, `title_page`,
`even_odd_headers` handle; `hidden_text` warn; `merged_cells` warn; `equation`, `ole_object`, `chart`,
`smartart` handle (no tags inside); `compat_mode` note; `external_template` refuse; `custom_properties`,
`dms_properties` note (scrub decision later); `no_text_layer` refuse (SRC008). `dirtiness` carries report
15 A9 metrics (runs per paragraph, fields, controls, bookmarks, text boxes, tracked changes, comments,
manual vs automatic numbering, quote mix, footnotes). Text in a source that reads like an instruction to
the model is the construct `instruction_like_text`, disposition note (SRC011): reported, and it changes
nothing.

### 12.3 S1 paragraph model

`ParagraphModel` per source: `Paragraph(id, location, text, style, numbering, runs, barriers, signals,
in_textbox, hidden_spans)`. Ids are `<source_id>/<story>/<index:04d>` (index in document order within
the part), stable across re-runs because sources are immutable. `text` is the base view; `runs` are
merged by formatting signature (rsids and proofErr ignored); `barriers` list field results, bookmark and
comment ranges and content controls that tagging must not cross. `signals` come from
`authoring.brackets` (shapes: blank, default, alternatives, optional, drafting_note, unknown, excluded)
and detectors for highlight, comment, defined_term, xref_field, words_figures, execution_block,
underscore_blank, merge_field, footnote.

### 12.4 S2 proposal and S3 Gate 1

- `author propose author/<pack>` (no body): code writes `candidates.json` (signals for one source;
  `align` for several: varying spans, present-or-absent blocks, repeated groups). A single source
  proposes only spans that carry a signal.
- `author propose` with a YAML body: the model's rows.

```yaml
turn: 2
rows:
  - candidate: C003            # or where: {paragraph: src1/body/0042, span: [10, 24]}
    class: variable            # variable | option | one_off | artefact | unknown
    name: supplier_name
    type: text
    question: "Is the supplier always a company?"
    questions: [Q3, Q5]
    linked_to: []
!end
```

- `ProposalRow` columns are fixed: id, where (+ ~8 quoted words), class, proposed name, type and format,
  evidence (per source), occurrences, linked to, when absent, question, questions (Q1–Q8 that apply),
  proposed by, single source, decision, changed. Every row starts `unknown`; `artefact` means form
  scaffolding to remove (brackets, "[insert …]", "delete as appropriate", drafting notes).
- `author decide` YAML body, one entry per row id (no wildcard, no "all"):

```yaml
turn: 3
by: Jane Tan
decisions:
  R001: accept
  R002: {action: rename, name: supplier_name}
  R007: {action: accept, class: option, wording: {"true": "…", "false": ""}, wording_origin: author,
         answers: {Q1: designed option, Q2: nothing}}
  R009: reject
!end
```

- Gate 1 (`author decide --check`) passes only when: no row is `unknown`; every row has a decision;
  accepted names are valid snake_case, unique, not `loop`, and NAM-clean of errors; every option has
  wording for every branch with its origin (model wording only if the author accepted it, recorded as
  `model_accepted`); every row has evidence; every applicable mandatory question (Q1–Q8,
  `schema.authoring.GATE1_QUESTIONS`) has an answer. On pass it writes `plan.json`. Otherwise exit 13
  with the failing rows.

### 12.5 S4 tag plan and invariant check

`TagPlan(base_source_id, base_sha256, entries, scrub, metadata_decisions)`; `PlanEntry(row_id, op,
paragraph_id, span, literal, tag, expected_paragraph_text, block, format_policy, wording_origin,
end_paragraph_id)`. Ops: `wrap_variable`, `wrap_condition`, `remove_alternative`, `remove_scaffolding`,
`insert_control`, `loop_rows`. The tagger works on a copy, right to left within a paragraph, and fails
closed (`TagRefused`, exit 13, naming location and reason) on field results, range boundaries, existing
tracked changes, content controls, single-copy text boxes and mixed formatting (unless
`format_policy: first_char`). Whole-paragraph conditions use `{%p %}`.

`InvariantReport(result, template_sha256, base_sha256, plan_sha256, checks, unplanned, missing)`; check
names: `parts_identical`, `rels_content_types`, `inventory_matches_plan`, `accept_safety`,
`other_authors_unchanged`, `revert_text`, `revert_formatting`, `revert_structure`, `canonical_xml`,
`scrub_declared`. For a tagged template the check reverts each plan entry and requires canonical
equality with the base apart from declared removals. **`invariant.check` also accepts a redline-form
document** (detected by CoQuill-authored `w:ins`/`w:del`): the CoQuill del/ins pairs are then the
inventory compared with the plan (unplanned, missing, wrong tag), revert means rejecting those pairs,
and changes by other authors fail `other_authors_unchanged`. This is the form of spike 2's eight
planted defects (`tests/corpus/spike2/controls/nc1…nc8`, copies of the redline; nc3 and nc4 exist only in
redline form), kept as a regression suite in `tests/authoring/test_planted_defects.py`.

Spike 2's `tag_plan.json` is not a `TagPlan` (keys `author`, `classification`, `compared_with`, `source`;
entries with `location{part,path,idx}`, `start`, `end`, `var`). Package I writes the converted oracle
`tests/corpus/spike2/plan/tag_plan.v4.json`, a `TagPlan` that `from_jsonable` loads: `base_source_id`
`src1`, `base_sha256` of `p1.docx`, one `PlanEntry` per spike entry with `row_id` = its `diff_id`,
`op` `wrap_variable`, `paragraph_id` `src1/body/<idx:04d>` (§12.3 form; idx = the spike's paragraph index
in document order), `span` `[start, end]`, `literal`, `tag`, `expected_paragraph_text`, `format_policy`
`uniform`, empty `scrub`.

AUT-13 (code only): `author redline` writes the same plan as del/ins pairs authored "CoQuill" plus one
comment per row citing "precedent #n, <clause>" (never another matter's names); `author accept` accepts
only CoQuill's changes, strips comments, refuses if other authors' changes remain, then re-verifies.

### 12.6 S5 enrich and S6 prove

S5: YAML overlay draft body → `load_overlay` → compile the tagged template with it → lint (errors
block) → `StageReport.table` with one row per question: label, ask, help, type, default (marked
"proposed by Claude" until accepted), rule (decision 17).

#### 12.6a The S6 expectation (supersedes the earlier S6 text and §20's "exact per span")

**Definition.** For each comparison source `s`, render the S4 template with `s`'s answer set. Compare the
render with `s` on text, per-character formatting, numbering, tables, sections and other parts (XML
parts canonically, C14N; binary parts by bytes), paragraph by paragraph in every story. Paragraphs are
aligned on their *expected* text. Every deviation is classified by the **innermost** plan row whose span
(in `s`) holds it; a deviation that crosses a row's edge, and a missing or extra copy of a looped unit,
is UNEXPECTED:

| Row, as decided | Expected in the render | A deviation there is |
|---|---|---|
| `variable` | the answer, printed in its format | UNEXPECTED (a wrong answer), except paragraph-edge whitespace (NOISE) and the same typed value written in another format in `s` (equal canonical value, different text: NOISE, listed for the author to read) |
| `option` (present or absent) | the branch the answer selects, with the wording recorded for it | KNOWN when `s` shows that branch's wording; UNEXPECTED otherwise |
| option or choice on a bracket of `s` (`[cheque / bank transfer]`, `[one/two]`, `[optional clause]`) | what the decision yields for the answer: the selected key's wording, or the clause without its brackets, or the false wording | KNOWN when the render shows exactly that |
| `artefact` (scaffolding) | absent | KNOWN when `s` has exactly the removed scaffolding there |
| `one_off` decided in the base | the words without their brackets (the base supplies the text) | KNOWN at exactly the removed brackets |
| loop (`wrap_condition` on `p`/`tr`) | one copy of the block per answered item | compared copy by copy; a fixed "3.1" printed in every copy is UNEXPECTED |
| `one_off` or rejected, difference in a non-base source | the base text (the template keeps it) | KNOWN when the deviation is exactly the row's recorded difference for `s`, both sides and extent (a block present in only one of the two: extra or missing at exactly that text); anything wider is UNEXPECTED. A row inside an accepted row's span does not decide (the accepted row is innermost) |
| rejected, in the base | the base text, brackets included | no deviation for the base |
| metadata the plan declares scrubbed (`plan.scrub`) | absent | KNOWN; other scrubbed metadata is NOISE (ENG-18) |
| no row | identical | UNEXPECTED, except paragraph-edge whitespace (NOISE) |

A clause present only in a non-base source is one of the rows above by its decision: an option renders
it when the answer says present, and a one-off or rejected row is KNOWN at its exact extent. This holds
whichever source is the base (hard rule 2: nothing is an option until the author says so).

**Blank forms.** Intake records each source's kind, confirmed by the author and bound in the workspace
record: `precedent` (executed; the default), `form` (blank) or `example` (a completed example of the form,
which the author supplies). The comparison sources are every precedent and every example, each with the
table above.
- **With an example:** the model drafts the example's answer set from the example. A wrong answer, a fixed
  "3.1" and an edited clause are all UNEXPECTED.
- **Without an example:** the form itself is compared, exactly: the expected render is the form with each
  accepted row's span replaced by what that row's decision yields for the proof answers (a variable's
  answer as printed, an option's branch or a choice's wording, a removed artefact; a whole-paragraph
  option answered absent removes its paragraphs), computed from the decisions, not from the template's
  tags. Any other difference is UNEXPECTED. What stays unseen is only whether the plan itself was right.
  The prove report and `freeze.json` say "no completed example: the template was proved consistent with
  its plan, not against a filled document" (PRD §5.4a counts the round trip only for a completed
  example). The proof answers may set an optional clause either way.
- **Nothing slips through.** S6 refuses until every precedent and every example has an answer set (and a
  form with no example), and refuses a source recorded as `form` when no accepted row is a bracket or a
  blank in it (a precedent recorded as a form).

**Freeze** re-runs this comparison itself, on the template it freezes and the answer sets S6 stored
(`prove/answers/`). It never trusts `prove/roundtrip.json` or the S6 stage mark, as it already does for the
invariant check.

**Cases.**
- `[cheque / bank transfer]` and `[one/two]` accepted as a choice on the form: KNOWN (third row); `fill`
  renders each choice.
- An optional clause on a blank form (kind `form`) answered either way: KNOWN. The same form recorded as a
  precedent answered "absent": UNEXPECTED.
- A clause present in only one of two documents, decided one-off, rejected or (base has it) an option:
  KNOWN at its extent, whichever source is the base.
- A wrong answer, a fixed "3.1" in a loop, an edited clause, a real `styles.xml` change: UNEXPECTED
  against a precedent or an example. A re-serialised XML declaration is not a deviation.

Branch combinations no source shows are rendered to text (every gate assignment when there are at most
16, else pairwise) for the author to read. S7 requires zero UNEXPECTED.

A workspace with `entry: S5` (`adopt`) has no source under a plan, so S6 has **no round-trip
comparison**: it renders the branch combinations and runs the pack's own `tests/` (if any) and records
"round trip: not applicable (adopted)". Freeze's UNEXPECTED check is then vacuous; its provenance and
leak checks still apply.

### 12.7 S7 freeze and provenance (AUT-8, AUT-9, AUT-16)

`author freeze author/<pack> --version 1.0.0` with body `by: <name>`:

1. Refuse (`FreezeBlocked`) when any source lacks provenance or a reuse confirmation, when the re-run
   S6 comparison (§12.6a) finds an UNEXPECTED deviation, or when the leak check (§12.7a) finds a
   source value in any pack file.
2. Scrub metadata (`word.scrub`) after the invariant check; list removed and reported items.
3. Write fictitious regression tests `tests/<case>.answers.yaml` + `<case>.expected.txt` (values
   generated, never from sources).
4. Set `meta.status: ready`, `meta.approved {by, on, template_sha256}`, `meta.version`,
   `meta.provenance`, `review: required`.
5. Write `templates/<pack>/versions/<version>/` (write-once; an existing version folder is
   `FreezeBlocked`) and copy it to the pack root. ENG-9 reads only the root, so a pack keeps one
   template file; earlier versions are never overwritten (AUT-9).
6. Show again every row whose wording came from the model (`model_wording_rows`) for Gate 2.
7. `FreezeRecord` → `freeze.json`; offer `purge author/<pack>`.

#### 12.7a The leak check (supersedes §20's leak rule and the earlier text of this section)

**Guarded values** come only from `precedent` and `example` sources, never from a form's own text:
- the source literal at each accepted `variable` row (an option is a boolean or a choice, see below);
- every S6 answer value for such a source.

An adopted pack with no source documents has no guarded values: the freeze record says "leak check not
applicable: no source documents", and the metadata scrub is the only control.

**Not guarded:** dates; numbers of fewer than 4 digits; values of boolean and choice fields; form
scaffolding (`[insert name]`, `____`); text that sits under a rejected row (the author decided it is fixed
text); and the engine's generated tests (`tests/coquill_generated_*`), which use only the engine's
fictitious sample vocabulary and are not searched.

**Forms checked.** After case-folding and removing punctuation and runs of spaces, each guarded value is
looked for as:
- (a) the whole value, as whole words;
- (b) each distinctive token: a word of at least 5 letters that is capitalised in the source and occurs
  nowhere in the base template's text outside tagged spans (nor under a rejected row). The first word of
  a value that reads as a sentence (a later word of 3+ letters is lower case) is capitalised by grammar,
  not as a name, and is not a token;
- (c) for a number of at least 6 digits written with separators (an account number, a phone number), its
  digits with the separators removed, matching a digit run in the pack text that contains it or is
  contained in it (at least 6 digits);
- (d) for an amount, its integer part when that has at least 4 digits (`SGD 48,000.00` guards `48,000`).
One-word needles are looked for in text only; multi-word phrases also in the markup of the template's
parts (alt text, link targets).

**Where.** Every pack file but the generated tests: all strings of `coquill.yaml`, the author's test
answers and expected files, the template's text and metadata in every part, any readme.

**What the author sees.** One finding per file and value: the file (and part), the matching words, the
guarded value (masked in responses) and the row or answer field it came from, with its source id; freeze
refuses.

**Overruling a finding (awaiting the owner's confirmation).** The author may overrule a finding in the
freeze body with `leak_ack: [{value: …, reason: …}]`, one entry per finding (matched on the guarded value
or a matching word). It is recorded in `freeze.json` (`leak_check`) and shown at Gate 2. It lives in one
code path (`authoring.freeze.apply_leak_acks`) so it can be removed.

**Cases.** Refused: the exact planted value in the overlay, a test file and the template's metadata;
"Merlion Robotics Pte Ltd"; "e.g. Merlion"; "ask Raman"; an account number without its dashes; "China
Construction Bank" where that is a source value; "48,000" where the source has "SGD 48,000.00".
Accepted: the spike 1 pair's generated tests; help sharing only ordinary words with a source; a finding
the author overrules with `leak_ack`.

**Printing text in the overlay (hard rule 1).** Overlay text that can print in the document is added
wording: the labels of a `display: label` choice; the keys of a choice that prints its key, when a key is
neither a plain identifier nor the source's own words at that row (a literal, or one of a bracket's
alternatives); literal text quoted in a `format`; string literals in a computed value. Each needs a
recorded origin (`wording_origins: {path: author | model_accepted}` in the enrich body, bound to the
text); S5 blocks without one, S6 renders every such choice for the author to read, Gate 2 shows each with
its origin, and freeze refuses any without one. A default the author has not accepted
(`accept_defaults`, bound to its value) is likewise refused at freeze, not frozen with a note.

## 13. Requirements map

Replay tests are split by owner: `tests/replay/test_<wp>_*.py` (`test_d_`, `test_e_`, `test_f_`,
`test_l_`, `test_c3_`), each package writing only its own prefix; shared helpers in
`tests/replay/conftest.py` belong to D. Test directories: `tests/unit/<area>/`, `tests/golden/`, `tests/replay/`, `tests/authoring/`,
`tests/upgrade/`, `tests/build/`. Every test carries `@pytest.mark.req(...)`.

| ID | Module(s) | Tests | WP |
|---|---|---|---|
| ENG-1 | template/compiler, expr/model | unit/template (probe corpus: `test_probe_corpus.py`), unit/expr | A2 |
| ENG-2 | lint/registry, template/compiler, lint/runner | unit/template, unit/lint (issue #16 repro; `cheque`/`check` example) | A2, B |
| ENG-3 | expr/environment, values/normalise, values/display, word/adapter, render/renderer | unit/render (escaping, sandbox probes, control chars), unit/word | A1, A2, C1, C3 |
| ENG-4 | render/checks, word/structure, commands/finish | unit/render, unit/word | C3, C2, L |
| ENG-5 | job/store, job/events, util | unit/job, replay (kill mid-interview) | E |
| ENG-6 | values/parse, values/locale | unit/values (`5/12` → 5 Dec, flagged) | A1 |
| ENG-7 | template/overlay | unit/overlay (no overlay works; edited approved template → needs_review) | B |
| ENG-8 | template/cache | unit/template/test_cache.py | A2 |
| ENG-9 | template/pack, commands/doctor, commands/lint | unit/template (v3 invoice refused) | A2, L, B |
| ENG-10 | values/filters, render/context (computed) | unit/values, unit/render | A1, C3 |
| ENG-11 | upgrade/migrate | upgrade (spike 1 config renders identically) | K |
| ENG-12 | commands/doctor, word/adapter.available | unit/commands (lxml hidden) | L |
| ENG-13 | protocol/jsonfmt, every command | unit/protocol/test_json_schema.py | D0 |
| ENG-14 | word/pdf | unit/word/test_pdf.py | C1 |
| ENG-15 | word/adapter.read_template, word/census, word/structure | unit/word (footnote variable asked; redline refused) | C1, C2 |
| ENG-16 | Not built: check 1 passed (lxml present). Conditional `word/stdlib_reader.py` behind `word.reader_for()` | unit/word/test_reader_equivalence.py (if ever built) | C1 |
| ENG-17 | word/structure | unit/word (report 13 §3 probe files) | C2 |
| ENG-18 | word/scrub, authoring/freeze, render/renderer | unit/word/test_scrub.py, authoring | C2, J, C3 |
| ENG-19 | job/setgrammar, job/apply, job/store, util | replay (Müller 東京, bare terminator, 11,000-char value; bash and `--in`) | E, F |
| ENG-20 | word/adapter | unit/word/test_conformance.py | C1 |
| ENG-21 | job/store.purge, commands/purge, commands/status | unit/commands, replay | E, L |
| GEN-1 | commands start/set/finish, job/state | replay | D, F |
| GEN-2 | job/apply | replay (order, multi, correction, pending) | F |
| GEN-3 | job/state (cards), protocol/text | replay (same behaviour without cards) | F, D0 |
| GEN-4 | job/state.review_table, render/checks | replay (suggested blocks finish) | F, C3 |
| GEN-5 | template/find, commands/find, commands/start | replay | D |
| GEN-6 | render/record | unit/render/test_record.py | C3 |
| GEN-7 | commands/status, commands/resume, job/store | replay | D, E |
| GEN-8 | commands/fill | golden, replay | L |
| GEN-9 | render/renderer.output_stem, job/notices | replay | C3, D |
| GEN-10 | commands/signoff | replay (unattended: no review) | L |
| GEN-11 | commands/batch | replay | L |
| GEN-13 (review copy) | word/review, render/renderer | unit/word, unit/render | C2, C3 |
| GEN-14 | paths, job/store.import_job_file, protocol (`deliver:`) | replay (scratch folder resume) | E, D |
| GEN-15 | job/apply (quotes, suggested refusal) | replay | F |
| GEN-16 | job/notices, commands/notice | replay | D |
| GEN-17 | job/apply (`tool:` source), job/state | replay | F |
| AUT-1 | authoring/workspace, commands/author_* | authoring (re-run stages; instruction in a source changes nothing) | G |
| AUT-2 | upgrade/adopt, authoring/intake | upgrade, authoring (one fixture per input type to ready) | K, G |
| AUT-3 | word/census, authoring/extract, authoring/brackets | authoring | C2, G |
| AUT-4 | authoring/proposal | authoring/test_gate1.py | H |
| AUT-5 | authoring/tagger | authoring/test_tagger.py | I |
| AUT-6 | authoring/invariant | authoring/test_planted_defects.py | I |
| AUT-7 | authoring/prove | authoring/test_prove.py | J |
| AUT-8 | authoring/freeze, authoring/packtest | authoring/test_freeze.py (planted leak fails) | J, K |
| AUT-9 | authoring/intake, authoring/freeze | authoring (source hashes unchanged; second freeze → new folder) | G, J |
| AUT-11 | authoring/align | authoring/test_align.py | H |
| AUT-12 | lint/runner.lint_library, commands/packtest, `coquill/agents/template-reviewer.md` | unit/lint, upgrade, build | B, K, S |
| AUT-13 (code) | authoring/redline | authoring/test_redline.py | I |
| AUT-14 | lint/naming | unit/lint/test_naming.py (`party1_name`, near-duplicate pair) | B |
| AUT-16 | authoring/intake, authoring/freeze | authoring (freeze refuses without provenance) | G, J |
| PKG-5 | `.github/workflows/ci.yml` | build | M |
| PKG-11 | build step (foundation agent), `scripts/coquill.py` | build (archive runs fill; ≤ 20 files, ≤ 10 MB) | M |
| T1 | `coquill/skills/coquill/SKILL.md` ≤ 2,000 tokens; byte proxy ≤ 6,000 UTF-8 bytes (bytes/3) on every PR | build/test_skill_budget.py | S (file), M (test) |
| T2 | protocol/text, protocol/budget | unit/protocol/test_budget.py (80-field fixture) | D0 |
| T3 | util.atomic_write, every writer | replay/test_writes_allowlist.py | D |
| T4a | protocol design | replay/test_call_count.py | D |
| D4 | expr/environment (autoescape) | unit/render/test_escaping.py (`Smith & Sons <UK> Ltd`) | C3 |
| D5 | render/context (StrictUndefined), render/checks | unit/render/test_strict.py | C3 |
| D6 | values/parse | unit/values/test_no_coercion.py (`"No"` stays text) | A1 |
| D7 | template/compiler | unit/template/test_probe_corpus.py | A2 |
| D8 | word/adapter.read_template | unit/word/test_adapter_read.py | C1 |
| D9 | template/pack | unit/template/test_pack.py | A2 |
| D10 | render/record | unit/render/test_record.py | C3 |
| D11 | word/pdf | unit/word/test_pdf.py (no soffice → soft failure, no orphan folder) | C1 |
| D13 | template/cache | unit/template/test_cache.py (engine version change invalidates) | A2 |

Note for authoring bodies: the engine removes the final `!end` line (and checks it was there) before
handing the rest to `yaml.safe_load`; YAML would otherwise read `!end` as a tag.

## 14. Work packages

How the team runs: **wave 1** = A1, A2, B, C1, C2, C3, E, D0; **wave 2** = F, D, L, G, H, I; **wave 3** =
J, K, M, S. Packages within a wave run in parallel; each codes against the frozen schemas and the stubs
of what it depends on, using its own fakes until the real code lands, and swaps the fake out before its
wave ends.

Frozen files (no owner): `schema/**`, `errors.py`, `yamlio.py`, `lint/registry.py`, `cli.py`,
`context.py`, `__init__.py`, `__main__.py`, `protocol/jsonfmt.py`, `protocol/__init__.py`,
`commands/__init__.py`, `tests/unit/test_skeleton.py`. A package that needs a frozen change asks the
coordinator. Shared test assets: `tests/corpus/**` is read-only for builders, except the one file
package I creates (`tests/corpus/spike2/plan/tag_plan.v4.json`, §12.5). Each package may add
`conftest.py` only inside its own test globs.

| WP | Wave | Owns (engine/coquill_engine/… unless a path says otherwise) | Owns (tests/…) | Depends on |
|---|---|---|---|---|
| **A1** Typed values | 1 | `values/**` | `unit/values/**` | schema |
| **A2** Compiler and expressions | 1 | `expr/**`, `template/pack.py`, `template/compiler.py`, `template/cache.py`, `template/__init__.py` | `unit/expr/**`, `unit/template/**` | A1 (filter names frozen in the stub), C1 (fake `TemplateSource`), B (`overlay.merge`, `lint.naming`), C2 (`lint_structure`) |
| **B** Overlay, lint runner, naming | 1 | `template/overlay.py`, `lint/runner.py`, `lint/naming.py`, `lint/__init__.py`, `commands/lint.py` | `unit/overlay/**`, `unit/lint/**` | overlay part and naming: schema, A1, yamlio; runner: A2 (`compile_pack`) |
| **C1** Word adapter | 1 | `word/__init__.py`, `word/adapter.py`, `word/parts.py`, `word/pdf.py` | `unit/word/test_adapter*`, `test_conformance*`, `test_pdf*`, `test_reader*` | schema |
| **C2** Word checks and writes | 1 | `word/ox.py`, `word/structure.py`, `word/text.py`, `word/census.py`, `word/scrub.py`, `word/review.py` | `unit/word/test_structure*`, `test_text*`, `test_census*`, `test_scrub*`, `test_review*` | schema |
| **C3** Render pipeline | 1 | `render/**` | `unit/render/**`, `replay/test_c3_*` | A1, A2, C1, C2 (all wave 1: fakes, then real) |
| **E** Job store | 1 | `util.py`, `paths.py`, `job/store.py`, `job/events.py`, `job/__init__.py` | `unit/job/test_store*`, `test_events*`, `test_paths*`, `test_util*`, `replay/test_e_*` | schema |
| **D0** Response formatting and budget | 1 | `protocol/text.py`, `protocol/budget.py` | `unit/protocol/**` | schema |
| **F** Set grammar, apply, state, turns | 2 | `job/setgrammar.py`, `job/apply.py`, `job/state.py`, `job/turns.py` | `unit/job/test_grammar*`, `test_apply*`, `test_state*`, `test_turns*`, `replay/test_f_*` | A1, A2, C3, E, D0 (`row_tokens`) — all wave 1 |
| **D** Interview commands | 2 | `commands/{find,start,setvals,explain,status,resume,cancel,skip,undo,reopen,notice}.py`, `template/find.py`, `job/notices.py` | `replay/test_d_*`, `replay/conftest.py` | E, D0, A2, C3 (`write_record` for cancel), F (same wave: fake) |
| **L** Finish and admin commands | 2 | `commands/{finish,fill,batch,signoff,doctor,purge}.py` | `unit/commands/**`, `replay/test_l_*` | C3, E, D0, F (same wave: fake), yamlio |
| **G** Intake and extract | 2 | `authoring/__init__.py`, `authoring/{workspace,intake,extract,brackets}.py`, `commands/author_{intake,extract,status}.py` | `authoring/test_{workspace,intake,extract,brackets}*` | C2, E, F (`turns`, fake) |
| **H** Proposal and Gate 1 | 2 | `authoring/{align,proposal}.py`, `commands/author_{propose,decide}.py` | `authoring/test_{align,proposal,gate1}*` | G (same wave: fake `ParagraphModel`), B (naming) |
| **I** Tag, invariant, redline | 2 | `authoring/{tagger,invariant,redline}.py`, `commands/author_{tag,verify,redline,accept}.py`; creates `tests/corpus/spike2/plan/tag_plan.v4.json` | `authoring/test_{tagger,invariant,planted_defects,redline}*` | C2, G (paragraph ids, fake), H (plan shape only: frozen) |
| **J** Enrich, prove, freeze | 3 | `authoring/{enrich,prove,freeze}.py`, `commands/author_{enrich,prove,freeze}.py` | `authoring/test_{enrich,prove,freeze,end_to_end}*` | I, C3, B, G |
| **K** Upgrade path | 3 | `upgrade/**`, `authoring/packtest.py`, `commands/{migrate,adopt,packtest}.py` | `upgrade/**` | B, C3, G, J (same wave: adopt fakes freeze until J lands) |
| **M** CI, golden outputs, archive tests | 3 | `.github/workflows/ci.yml` (with the foundation agent) | `golden/**`, `build/**` (with foundation) | L (`fill`), everything |
| **S** Skill and agent | 3 | `coquill/skills/coquill/SKILL.md` (≤ 2,000 tokens; byte proxy ≤ 6,000 bytes), `coquill/skills/coquill/references/authoring.md` (≤ 4,000 tokens; ≤ 12,000 bytes), `coquill/skills/coquill/references/template-language.md` (generated), `tools/gen_template_language.py` (generator from `lint.registry` + `values.filters`; `scripts/` is the v3 tree), `coquill/agents/template-reviewer.md` | `build/test_skill_*` | registry (frozen), DESIGN §10–§12 (frozen), D/L/G–I command behaviour |

Satisfiability in this order: every wave-1 package depends only on schema or on other wave-1 packages
through frozen signatures (A2↔B↔C2 and C3→A1/A2/C1/C2 use fakes inside the wave); wave 2 depends on
wave 1 plus same-wave fakes (D/L/G fake F's `turns`; H and I fake G's `ParagraphModel`); wave 3 depends
on waves 1–2 plus K faking J. One real constraint: **D's and L's replay tests cannot pass end to end
until F lands**, so F should be started first in wave 2 and D/L hold their end-to-end replays until it
merges. M's golden tests need L's `fill`, which is wave 2, so M is not blocked. The authoring reference
budget (4,000 tokens) is the coordinator's default; nothing in the PRD argues for another number.

## 15. Conflicts and assumptions

Where the PRD left a choice open or contradicted itself. `01-architecture.md` governed every conflict.

1. **First response line.** §5.2's example opens with `job:`; its text says every response opens with the
   state. Chosen: one line `state: … mode: … job: …` (state first, mode named, job id kept).
2. **Closed set of states.** The PRD table lists collecting, review, done, error. Added `cancelled` (a job
   state `cancel` needs), `authoring` (author mode responses) and `info` (jobless commands), still closed.
3. **T2 versus "every response carries the index of every reachable field".** Kept the index in every
   response, but under budget pressure filled entries collapse to a count (§10.5 step 5); missing,
   pending and to-confirm fields are always listed. The table is paged (T2's "paged and bounded separately").
4. **Token count.** No tokenizer runs on a pull request: the estimator is bytes/3 (pessimistic). The
   real count with the pinned model's tokenizer is a release-CI step (report 15 A2).
5. **One job file.** Research (reports 10, 12) used `state.json` + `events.jsonl`; the PRD (§5.3, GEN-14)
   says one job file holding the log. One file wins.
6. **"One adapter module" (ENG-20) and lxml.** `word/adapter.py` is the single docxtpl/python-docx
   module. The engine also needs faithful XML writes (tagger, redline, scrub, review copy), which are not
   docxtpl's job; `word/ox.py` is the single lxml module. Both sit inside the `word/` boundary; nothing
   outside imports either library. Under ENG-16 only reading becomes lxml-free; authoring and rendering
   still need lxml and say so.
7. **Values in arguments.** `find "<request>"` (§5.2 table) and `signoff --by <name>` (§5.5) put user
   text in argv, which report 12 A2 advises against (quoting, `&`, permission prefix). Both forms are
   accepted as the PRD writes them, and both also take a body; the skill uses the body. When both are
   given, the argument is used only if the body is empty.
8. **`batch` "from a spreadsheet".** CSV (UTF-8, header row) only; no xlsx reader is vendored. Users save
   as CSV. Revisit if a stdlib xlsx reader is wanted.
9. **Freeze and "exactly one template file".** AUT-9 (a second freeze writes a new file) versus ENG-9 (one
   template per pack): versions live write-once in `templates/<pack>/versions/<version>/`, the root holds
   the current copy, ENG-9 reads the root only.
10. **`migrate` "preserves v3 output by default".** v3 printed dates and numbers as typed, so v2 `date`,
    `number`, `email` become `text` by default (with a note); `--typed` keeps the types.
11. **One locale.** ENG-6 says one locale for 4.0: en-SG. Packs declaring another locale get OVL011 and
    en-SG parsing; ambiguous forms are flagged regardless.
12. **Row classes.** The PRD's five classes are kept; `artefact` covers form scaffolding (hard rule 1's
    "remove the form's own scaffolding"). Report 14's extra `gap` class is not added in 4.0; a gap is
    raised as a row question.
13. **Nested loops** are a lint error (TPL011) in 4.0; `if` inside a loop is supported.
14. **Choice display.** A choice prints its key unless the overlay says `display: label`; with no overlay
    an `else` branch gets an automatic `other` key.
15. **Gate quotes (GEN-15).** "A gate is recorded as the user's only with their words quoted": a `user`
    gate line without `!quote` is rejected, not downgraded, because a suggested value on a gate is
    refused unless the author set a default.
16. **Draft naming.** Both senses of "draft" (review-required packs before sign-off, and `--draft`
    renders with `[PENDING]` markers) use `_DRAFT` in the file name; only the first can be signed off.
17. **Commands added** beyond the brief's list: `resume` (attach a job file, GEN-14), `notice` (GEN-16),
    `test` (run a pack's regression tests, AUT-8/AUT-12).
18. **Out of the engine but in Stage 1:** the reviewer agent file of AUT-12 and the skill files (package
    S). Out of Stage 1: GEN-13's model read (Stage 2); AUT-10; PKG-1–4, PKG-6; DOC-*.
19. **Text canonical form trims edges.** Spike 2's trailing-space case is handled at tagging (the space
    stays literal) and as NOISE in the round trip.
20. **Defaults count as answered from the start** (so a defaulted gate never flips at review); they are
    written into the job as `default` entries when review is first reached, so the record names them.
21. **Unsupported Jinja tests** (`is defined` etc.) are TPL020 **errors**: the environment has no tests,
    so they would always fail at `finish` after a complete interview (corrected 2026-12-01).
22. **YAML is read as strings** (§8.6) although the PRD's overlay example uses YAML dates and booleans;
    `yamlio` keeps author intent (`No` stays a word) and the overlay loader converts structural keys.
23. **Kleene logic for gates** (§5.3 step 2): needed so nested conditions close when an outer test is
    false; leaves are still evaluated by Jinja, so it cannot disagree with the renderer.
24. **Product check 1** passed for lxml: ENG-16 stays conditional and unbuilt.
25. **Review finding 11** was resolved as asked, plus the Kleene rule above, which the finding implied
    but did not state.

## 16. Things builders are likely to get wrong

1. **Importing a heavy library at module top.** This machine's system Python has lxml, python-docx,
   docxtpl and Jinja2, so it will pass locally and fail in a cloud session. Import inside functions;
   `test_skeleton.py` checks in a clean interpreter.
2. **A second Jinja environment** or evaluating a gate in Python. Always `make_environment()`, always
   `truth()` over `build_context()`. A Python-side `==` on canonical values will disagree with the
   renderer the first time a date or choice wrapper is involved.
3. **docxtpl's `get_undeclared_template_variables`** misses footnotes (spike 2). Walk the AST of every
   rendered part instead.
4. **Footnotes rendered once per section** by docxtpl: an answer becomes a template in any document with
   two sections. The adapter's override must render footnotes exactly once; probe P1/P1b is a test.
5. **python-docx `.text`** skips runs inside `w:ins`; never use it to read templates or outputs.
6. **Writing Word XML with ElementTree** renames namespace prefixes and breaks `mc:Ignorable`. Read with
   ElementTree if you like; write only through `word/ox.py`.
7. **Item indexes.** The grammar is 1-based (`milestones[1]`); storage uses uids. `[-1]` after `[+]` in
   the same body is the new item.
8. **Turn replay** must return the stored response, not recompute it.
9. **Atomic writes and the lock**: every mutating command locks first and writes once at the end;
   `save` refuses a shrinking event log.
10. **Paths from `__file__`** break inside `coquill.pyz`; use `importlib.resources` (foundation agent's
    warning; R18).
11. **Listing order.** Sort every directory listing (D9 came from `os.listdir` order).
12. **Coercing strings.** Only boolean fields parse yes/no (D6). Text is text.
13. **Blank output.** A missing value must raise (StrictUndefined) or render `[PENDING: …]` in draft;
    never an empty string (D5).
14. **`\x0b` and other controls** crash footers or split paragraphs; normalise before the value is stored,
    not at render time.
15. **Text responses leaking values or bloating**: echo only normalised-different values, truncate, and run
    the T2 budget test on any new response line.
16. **New lint codes, error classes, schema fields or CLI flags**: ask the coordinator; they are frozen.
17. **Tests** need `@pytest.mark.req("…")` (strict markers are on) and must not write outside `tmp_path`.
18. **Determinism**: use `COQUILL_NOW` in tests; golden outputs must not contain wall-clock times.
19. **`yaml.safe_load`** retypes `No`, `1.10`, `012`, dates and `yes`/`no` keys. Use `yamlio.load`.
20. **`compile_expression` defaults to `undefined_to_none=True`**, which silently closes a branch. Pass
    `False`; and evaluate items only through `truth_for_item`.
21. **docxtpl document properties**: only six are rendered, autoescape double-escapes them, and the
    scrub would delete them; see §4.2.

## 17. Amendments after wave 1 (2026-12-01)

Folded in from builders' reports; additive only. Schema changes: `Overlay.lines` (new, defaulted; not
persisted, so no version bump); docstring corrections in `schema/reader.py` (description is rendered as
`core:comments`; marker regex covers self-closed elements; anchors carry `end`/`role` and an
`endnote_ref` kind; `comments` also set by orphan comment anchors). Sections touched: R9, §2.2 rows for
paths, values, overlay, adapter, ox, parts, structure, scrub; §4.3 choices ruling and structure lint;
§4.4 cache paths; §5.3 step 1; §6.3; §8.3 integers and JSON forms; §8.4 encoding refusal; §9.9 scratch unpinning,
import refusals, store behaviour, stale threshold; §11.2 store exit codes; §12.2 census. Modules that
must change to match: `paths.discover` (E: unpinning rule), `template/overlay.py` (B: `Overlay.lines`,
`merge(today=)`), `commands/status.py` stub docstring says ">30 days" (D: use 14).

## 18. Amendments after waves 1–2 (2026-12-02)

Ratifies what was built. Where this section and an earlier one differ, this section governs.

**Formatter and CLI (D0).** Every repeated line family has a cap and a pressed cap (`protocol.budget`):
`rejected` 10/3, `confirm` 8/3, gate lines 6/3, `changed` 8/3, `rules`/findings 5/3, `gaps` 10/3,
`checks` 10/3, `outputs` 10/5, and each `status` list family (`open`, `workspace`, `damaged`) 15/5, newest
first. Step 7 of §10.5 presses all of them. New frozen shapes: `DamagedFile(path, reason)` and
`StatusList.damaged` (ENG-13 snapshot regenerated; `status` command entry now
`StatusList | ResumeCard | null`). Registry: PCK007 (§6.2). argparse errors are responses (§11.2).

**§4.3 (A2).** A list's `min_items` is 1 when the list is required (the default) and 0 with
`required: false`. Type rules as in the §4.3 table above (prefix booleans, TPL025, `join`/`length`).

**§5 (A2, C3).** List items in the context are item objects (attribute access), not dicts. A comparison
with a skipped value is false in a template condition; an overlay rule that reads a skipped, pending or
unanswered value is not evaluated. Stored values are validated against the compiled spec before
rendering. The adapter unescapes `&amp;`, `&quot;`, `&apos;` in tag text once. `render.context`
exposes `answered(job, compiled=)` and `resolve(...)` (public); `today_for(compiled)` gives the pack's
date and job code passes `today` as a `YYYY-MM-DD` string from it.

**Record and commands (C3, L).** The record marks an unattended run "no human review" and marks values
kept in a closed branch as not used. `finish` on a done job exits 12; a gaps response keeps the job's
state (collecting or review) with exit 3; `batch` exits 3 unless every row rendered.

**Set semantics (F, ratified).** A gate is a field with non-empty `spec.gates` or any name tested in a
condition. `!confirm` on a gate or choice needs a `!quote`. `!from file:<name>` may set a gate without a
quote and is recorded with the file as its source. `!from default` is accepted only for the author's
own default. `invalidated:` means reachable → hidden (unknown); reachable → closed is `closed:`.
Defaulted fields show as filled in the index.

**Interview commands (D).** T4a holds for a resume in a new session and costs +3 calls mid-conversation.
`reopen` clears `job.signoff`. `cancel` exits 6 when the template is missing.

**Authoring (G, H, I).** Paragraph ids are `<sid>/<story>/NNNN`, where `story` is the part's file stem
for headers and footers (`src1/header2/0003`). Workspace API: `handle(paths, id) -> WorkspaceHandle`,
`open_workspace(...)`, `require_ready(record, stage)`, `mark_stage(..., inputs_sha256=)`,
`read_yaml_body(ctx, in_file)`, `body_turn(data)`; the workspace keeps its own `check_turn`/`record_turn`
(same rule as `job.turns`). A refused source makes `author intake` exit 9 with S0 `blocked`; intake,
extract and propose exit codes are as built (see their command docstrings). The `author decide` body
may carry `add:` rows: rows the author adds that the model never proposed, stored with
`proposed_by: "author"` and counted for the miss rate (decision 14). Plan conventions from H: loops are
`wrap_condition` with `block: p` and loop variable `item`; options are `wrap_variable` carrying
`wording_origin`. Scaffolding of an accepted bracket row is always removed; a rejected bracket row is
left untouched. `redline.accept(redline, out, plan, *, base=None)`. `invariant.check` honours
`plan.scrub`. `ox` gained helpers beyond §2.2 (see `word/ox.py`).

**Follow-ups for other packages (not done here).** D: `tests/replay/test_d_repair.py::
test_confirming_eighty_copied_values_stays_in_budget` is a strict xfail that now passes (remove the
marker); `tests/replay/test_d_resume.py::test_status_lists_stale_jobs_and_reports_damaged_files`
expects oldest-first `open:` lines and `checks: damaged` (update to newest first and
`StatusList.damaged`); `commands/status.py` must fill `StatusList.damaged`; `commands/start.py` (and
find/fill/batch) must emit PCK007 instead of `checks: template_status warn`.

## 19. Amendments after the protocol verification (2026-12-02)

Where this section and an earlier one differ, this section governs.

- **T2, cards and the index (§10.5).** New shrink order (help first, cards and asks before any index
  name), the 2-to-4-option card rule, `status <job> --fields N` (new CLI flag, frozen file `cli.py`),
  `FieldIndex.page`/`pages` and `IndexEntry.item_fields` (schema, ENG-13 snapshot regenerated).
  Measured through the real CLI on the 80-field pack plus a choice of K options (bytes/3): K=6, 10,
  20 and 30 all list every field name, at about 800 estimated tokens. 120 fields fit at 1,094. With
  40-character names, 68 of 80 names fit and the rest are reached through `--fields`, two pages.
- **T4a and the table.** Table page budget 1,900 (rows 1,600): 20-, 40- and 75-character values give
  1, 2 and 2 pages, so 11, 12 and 12 calls for ten messages.
- **`!role`** in start bodies (§10.1); `start` records the acknowledgement. As built, the command owns
  it: `commands/start.py` (`split_role`) removes the `!role` line before `parse_body`, so the grammar
  never sees it (supersedes the earlier note that F's parser accepts it).
- **Set bodies:** line structure from LF only; a lone CR is data.
- **Replays and retries.** A retried `finish` on a done job whose outputs exist is a replay of the
  done response, not exit 12 (supersedes §18). After `undo`, the same turn number sent again is applied
  afresh (it is no longer a replay). The start replay fingerprint covers the pack and overlay hashes
  as well as the body.
- **find:** no match returns `match: none` with `confirm: false`, and the skill says stop.
- **Acknowledgements:** an `!ack` carries the user's words, and it lapses when a value its rule reads
  changes. The rule must then be acknowledged again.
- **doctor** exits 9 when the library holds a pack v4 refuses (there is no per-pack form).
- **Expressions (core re-verification).** `==` and `!=` between two fields unify types as ordered
  comparisons do, and a real mismatch is a lint error. Every comparison involving a skipped value is
  false, including one between two skipped values. Block tags at different nesting depths are a lint
  error.
- **`status <job>`** on a done job lists the latest version's outputs (`Response.outputs`).

## 20. Amendments after the fix round (2026-12-02)

Ratified as built by J, C2/I, C3/L and D; this section governs where it differs from earlier ones.

- **Plan binding (H, J).** `proposal.verify_plan` binds `plan.json` to the Gate 1 decisions, and S4–S7 check
  `build/template.docx` against the plan. A hand-edited plan, template or other workspace file is refused
  at every later stage; the only way to change one is to re-run the stage that writes it.
- **Enrich (J).** Body `{overlay, accept_defaults, wording_origins, by}` (or the bare overlay). Overlay text
  that can print in the document (labels of a `display: label` choice, quoted literals in a `format`,
  string literals in a computed value; `enrich.printed_texts`) is added wording: each path needs a
  recorded origin (`author` or `model_accepted`) in `overlay.accepted.json`, and Gate 2 shows it again.
  Freeze refuses while any default is unaccepted or any printing text has no origin.
- **Prove (J).** Every non-refused source needs an answer set; comparison is exact per span.
- **Freeze (J).** A pack root that was never frozen (an adopted template) is preserved in
  `authoring/<pack>/original/` before the frozen copy replaces it. Leak rule: case, punctuation and
  spacing are ignored; whole words only; a value also leaks partially when two or more consecutive words
  of it, at least 8 characters together and including one uncommon word, appear in a pack file.
- **Tagging (I).** A rejected bracket row is left untouched; an accepted one loses its scaffolding. A
  failed invariant check names its location (part, paragraph, check) in the text response.
- **doctor (L).** `doctor` checks every pack in the library (as built there is no per-pack form); it exits 9 on
  a pack v4 refuses.
- **finish (C3, L).** A retried `finish` on a done job is a replay. `finish` removes orphan output files a
  killed earlier run left (`.partial` names and files not in `job.outputs`).
- **stdin (D, F).** When a body is expected and stdin stays idle for 5 seconds with no data, the call is
  refused (`InputRefused`, exit 5) instead of waiting forever.
- **status (D0).** `status <job> --fields N` pages the whole index (§10.5, §19).

## 21. Amendments after the code review (2026-12-01)

Rules written before the fixes. This section governs where it differs from earlier ones. Each rule is
pinned by a test in `tests/verification/test_review_oracle.py` (RV1 to RV11).

- **Pending values (RV5; supersedes §5.2).** The architecture governs: a `finish`, `fill` or `batch`
  render without `--draft` is refused (exit 3, the pending fields listed as gaps) while any reachable
  value is pending or needs confirming. `may_stay_pending` is still read from an overlay and has no
  effect; lint reports OVL014. In the §5.2 table the `final` cell of the pending row is "— (finish gap)".
  A draft render that prints a marker says so: a `checks: pending warn` line naming the fields, a
  warning on the job, and `pending_markers: true` on the render event and in the record.
- **Line order (RV1).** Applying a body gives the same job whatever the order of its lines. A line
  deferred because its gate is not yet decided is retried until a whole pass applies nothing; only then
  is it rejected. `fill` and `batch` decide that a supplied value is unused from the final reachability
  of its field, never from the text of a rejection, and a supplied value for a reachable field that was
  not applied is a gap.
- **Batch rows (RV2, RV8).** A row is `ok` only when every line was applied and every check is ok. A row
  with a rejected line or a non-ok check is `warn`, and the batch response carries those lines and
  checks under the row. A row whose cell count differs from the header's is a failed row that names
  both counts. A header that names one field twice refuses the file (exit 5).
- **Computed gates (RV3; supersedes the last sentence of §5.3's visibility paragraph).** Computed
  values are part of the reachability pass. A computed value is known once every field it reads is
  answered; a gate that reads it is `UNKNOWN` until then and decided after. The pass repeats until
  nothing changes. A field behind such a gate is asked, listed and accepted exactly as one behind a
  field gate. A computed value that reads a field behind a gate on itself is a compile error (OVL016).
- **Comparison sides (RV4; clarifies §4.3a).** Every side of a comparison has a class: a field node, a
  literal, a filter result, or a loop built-in. `x|length`, `loop.index`, `loop.index0` and
  `loop.length` are number; `x|upper`, `x|lower`, `x|trim` and `x|title` are text. A string or boolean
  literal against a number-class side, or a number literal against a text-class side, is TPL027, for
  `==`, `!=`, ordered comparisons and each member of an `in` list.
- **Cache (RV9; amends §4.4).** `COMPILED_SCHEMA` is bumped with this change. The cache key also
  includes `compiler_digest`: the sha256 of the source bytes of every module under `template/`, `expr/`,
  `values/` and `schema/`, read through the package loader (so it works from the archive) and computed
  once per process. A compiler change therefore never reads an older compiler's cache.
- **Orphan files (RV6; supersedes §20 "finish").** `finish` removes only `.partial` names and the exact
  names a render of this job can produce (`<stem>.docx`, `.txt`, `.pdf`, `<stem>.review.docx` and their
  `_DRAFT` forms) that are not in `job.outputs`. It never deletes by prefix.
- **Replay (RV11; amends §19).** `finish` on a done job replays only when every recorded output exists.
  If one is missing the response lists it under `checks: missing fail` and exits 12, with the hint to
  `reopen` and finish again.
- **Scrub results.** OUT010 (metadata left after the scrub) is a render failure: exit 11, no output
  kept. What the scrub reports or refuses (`ScrubResult.reported`, `.refused`) reaches the render
  response as findings.
- **Duplicate keys (RV7).** `yamlio.load` refuses a mapping that gives one key twice. In `coquill.yaml`
  this is lint error OVL015 and the pack does not compile; in an answers file, a `set` body file or any
  authoring body it is `InputRefused` (exit 5) naming the key and line.
- **Approval (RV10).** Unchanged: approval binds the template hash only (§7.3). Whether an overlay
  edited after approval should also drop the status is an owner decision.

## 22. Amendments after the second code review (2026-12-01)

Rules written before the fixes; pinned by `tests/verification/test_review_authoring_oracle.py` (RA1 to
RA5). This section governs where it differs from §12.

- **Inline option wording (RA1).** `wording: {true, false}` on an inline option means what it says. Both
  empty: the default, true prints the base words and false prints nothing. One side empty and the other
  not: the empty side prints nothing. Gate 1 refuses an option whose two branches would print the same
  text, naming the row.
- **Occurrences are whole words (RA2).** An occurrence of a literal is a match with no letter or digit
  directly before or after it. The same test is used wherever occurrences are counted, listed or
  wrapped (one function).
- **Every or only this (RA3).** The answer to "every occurrence or only this one" is a closed
  vocabulary: the two documented values. Any other text is a Gate 1 gap for that row and no plan is
  written. The author's own words are kept beside the value as its quote.
- **Nothing accepted (RA4).** Gate 1 fails when no row is accepted as a variable, option or artefact,
  whatever the source kind, and writes no plan: a document in which nothing varies is not a template.
  The freeze leak line states how many values it guarded, and never reports a clean check over none.
- **Main part (RA5).** The census reads the story parts through the package relationships
  (`word.parts.package_facts`), the same way everything else does. A document whose main story has no
  paragraphs is refused at S0 (exit 9) with the part named.

## 23. Amendments after the third code review (2026-12-01)

Rules written before the fixes; pinned by `tests/verification/test_review_final_oracle.py` (RB1 to
RB11). This section governs where it differs from earlier ones.

- **List lines (RB1, RB11; completes §21 "Line order").** A `list[-1].attr` line belongs to the item
  that was current when the line was first read, and keeps that item on every retry. A `[+]` line that
  has already created its item is not counted against `max_items` when it is retried. The line-order
  property is tested by generation: every answers file under `examples/` and `tests/golden/`, plus a
  two-item list with different values per item, is applied with its lines shuffled under several seeds
  (item fields included, the `[+]` line of each item kept first within that item), and the rendered
  document must be identical every time.
- **Arithmetic in a computed value (RB2).** `+` with a quoted string among its operands joins text;
  that is the designed way to build text. Otherwise every field operand of `+` or `-` needs a number,
  money or date claim (its overlay type, or a claim from the template); an operand with none is lint
  error OVL017, never a silent join. An operand the overlay types as text, with no quoted string in
  the expression, is the same error. Operands of `+` or `-` nested under `*` or `/` carry the numeric
  claim. A computed value that reads a field which is optional or sits behind a condition draws
  warning OVL018.
- **Filter result classes (RB3; replaces the filter lists in §21 "Comparison sides").** Every filter
  in the fixed set (ENG-10) declares its result class in the filter registry: text, number, list, or
  same-as-input. No filter is "unknown". The compiler takes the class of a filtered side from there. A
  test walks the whole registry against each literal kind, so adding a filter without a class fails
  the suite.
- **Empty string (RB8).** `x == ''` and `x != ''` are truth tests on `x`. An empty-string literal never
  makes a choice key.
- **Declared choices (RB6).** When the overlay declares a field's choices, every string literal the
  template compares that field with is checked against the declared keys (TPL013) and counted as
  tested (TPL014), whatever type the template side would otherwise derive.
- **Type clash reporting (RB7).** A clash among three or more members reports the conflicting pair; it
  never raises.
- **Inputs to a computed gate (RB10).** A field read by a computed value that a condition tests is a
  gate, exactly as if the condition tested it directly: it needs the user's words quoted (GEN-15), and
  a pending one is a `pending_gate` gap (exit 3), not a render failure.
- **Duplicate keys in JSON (RB5; completes §21).** Every user-supplied YAML or JSON document (answers
  files, batch maps, bodies, `resume` imports) is read through `yamlio`, which refuses a repeated key
  in either format.
- **One-word source values (RB4; amends §12.7a form (a)).** The whole value is always looked for, one
  word or many, after case-folding, unless that exact word occurs in the base template's own text
  outside tagged spans. Form (b)'s limits (5 letters, capitalised) apply to tokens taken out of a
  longer value only. As built and kept: a value's first word that is capitalised only by grammar is
  not a token; scaffolding is never guarded; a place name inside a longer source value is still a
  token (the residual the author overrules).

## 24. Amendments after the final read (2026-12-02)

Rules written before the fixes; pinned by `tests/verification/test_review_last_oracle.py` (RC1 to RC7).

- **Empty-string tests (RC1, RC2; replaces §23 "Empty string" and makes one exception to §5.2's rule
  that every comparison with a skipped value is false).** A field compared with `''` is text unless
  something else types it; the comparison never makes it a boolean or a choice. A skipped optional
  value equals `''` and is not unequal to it, so `{% if x == '' %}` takes the true branch and
  `{% if x != '' %}` the false one when `x` is skipped. Against any non-empty literal a skipped value
  still compares false. A present text value compares as text.
- **Filter result against a field (RC7; completes §23 "Filter result classes").** A side whose class
  is text by its filter, compared with a field that resolves to a non-text type (or a number-class
  side with a field that resolves to text), is TPL027, as for literals.
- **Leak search text (RC3; amends §12.7a "Where").** In the template's story parts the searched text is
  built paragraph by paragraph with the runs joined, so a value split across runs is found. The markup
  search (alt text, link targets) is unchanged. Every file freeze keeps in the pack root, a readme
  included, is searched, not only the staging folder.
- **Leak overrule (RC6).** A `leak_ack` entry removes only the word or value it names. A finding stays
  while any other of its matching words is not overruled.
- **Whole-paragraph option with one empty side (RC4; completes §22 "Inline option wording").** When an
  option's span is the whole paragraph and exactly one side of its wording is empty, the tag is the
  block form (`{%p if name %}` or `{%p if not name %}` around the paragraph), so the empty branch
  removes the paragraph with its numbering and leaves no empty paragraph.

## 25. Amendments after the re-check of §24's fixes (2026-12-02)

Rules written before the fixes; pinned by `tests/verification/test_review_recheck_oracle.py` (RD1 to
RD8). Each case below worked before §24's fixes and must work again, without reopening §24's cases.

- **Empty-string tests claim nothing (RD1, RD2; refines §24).** A comparison with `''` contributes
  nothing to a field's type: it does not make it text, boolean or a choice, and it does not stop other
  tests from doing so. A field also compared with non-empty string literals is a choice as before
  (`tier == 'gold'` beside `tier != ''`). A field with a bare truth test beside a `''` comparison
  (`{% if x %}` and `{% if x != '' %}`) is text. A field tested only against `''` is text. This holds
  the same for `==`, `!=`, an `elif` branch, a member of an `in` list, and an overlay rule or `when`.
- **`iso` against a date (RD3; refines §24 "Filter result against a field").** A date value equals its
  ISO string (§5.2), so `x|iso` compared with a date field or a date-shaped literal is allowed. Every
  other text-class filter result against a non-text field stays TPL027.
- **Leak search text (RD4, RD6; refines §24).** The story parts are searched twice: paragraph by
  paragraph with runs joined, and as before with every tag replaced by a space, so text that is not in
  a `w:t` node (a field instruction, a link target written in a field) is still searched. A kept pack
  file that cannot be read as the format its name suggests (a `.docx` that is not a zip) is searched as
  plain bytes and never stops freeze.
- **Whole-paragraph option in a sole paragraph (RD7; refines §24).** The block form is used only where
  a paragraph may be removed. When the paragraph is the only one in its table cell, header or footer
  (footnotes and endnotes: see §26), the option keeps the inline form (the paragraph stays, empty on the empty
  branch), because Word requires a paragraph there.
- **Other words on a form (RD8).** A whole-paragraph bracket on a blank form accepted as an option whose
  non-empty side is the author's own words (not the bracket's words) proves with either answer: S6
  expects the author's words where the bracket was.
- **Rules and the empty string (RD9).** An overlay rule's `check` or `when` that compares a skipped
  value with `''` is evaluated, with the same result as in the template (§24): it is the one comparison
  with a skipped value that is not "unknown".

Recorded, not changed: a value split across two paragraphs or two table cells is still found by the
tag-stripped search (a refusal the author can overrule); a kept root file named `coquill_generated_*`
and a UTF-16 readme are not searched.

## 26. Amendments after the second re-check (2026-12-02)

Rules written before the fixes; pinned by `tests/verification/test_review_recheck2_oracle.py` (RE1 to
RE3). The fixes for §25 went wider than their findings; these rules narrow them back.

- **Rules and unknown values (RE1; overrides §5.3 for rules, narrows §25 "Rules and the empty
  string").** A rule is evaluated only when every leaf of its `check` and `when` can be read: if any
  leaf reads an unanswered, pending, skipped or closed value, the rule is not evaluated, whatever the
  other leaves say. The one exception is a leaf that compares a skipped value with `''`, which is read
  as the template reads it (§24). Three-valued logic is for gates; it is not applied to rules. So
  `check: "has_renewal and renewal_notice_days >= 30"` does not fire when `has_renewal` is no and the
  renewal field is closed. Whether such a rule should fire is an owner decision; the build keeps the
  behaviour verified before §25.
- **A reworded clause in a precedent (RE2; narrows §25 "Other words on a form").** S6 expects the
  author's own words in place of the source's only where the source text is a form's bracket (the
  source kind is `form`, or the literal is a bracket). An ordinary clause of a precedent that the author
  reworded is still an UNEXPECTED deviation against that precedent (§12.6a), for the author to decide.
- **Paragraphs with no container (RE3; narrows §25 "Whole-paragraph option in a sole paragraph").** The
  paragraph model records a container for body, table-cell, header and footer paragraphs only. For a
  paragraph with no recorded container (footnotes, endnotes, text boxes) the engine behaves as before
  §25: the block form is used and Gate 1 makes no "every paragraph of its container" refusal. A sole
  paragraph of a footnote accepted as a removable option is therefore still refused at S5 by lint, as
  it always was; that is recorded as a residual.

Recorded, not changed: the interview does not show an escalate rule on `x != ''` for an optional field
until that field is skipped or answered, although `finish` reports it; and `x in ['', 'a']` on a skipped
value is true in the template and unevaluated in a rule.

## 27. Templates and earlier documents the user hands over (2026-12-06)

Added after the first pilot (108 cases per condition). Every CoQuill run in it stopped at
`match: none`, because the reference material was in the request and `find` looks only in
`templates/`. The engine already took a pack path at `start` (§9.9); the skill never said so, and three
things around it did not work. This section fixes those and adds two routes. It amends PRD rows GEN-5,
GEN-14 and ENG-9 and decision 6, and adds GEN-18 and GEN-19; the owner asked for all three routes on
2026-12-06 and has not read this text.

**What was wrong with `start <path>` as built (probed, then fixed).**

- A loose `.docx` made a pack of its parent folder: the job took the folder's name (an empty name for
  `./file.docx`, which gave the job id `job_…` and `PCK007:  is draft`), the cache was written beside
  the user's file, and a second `.docx` in the same folder made every later `set` fail with
  `E_TEMPLATE_NOT_FOUND` (`resolve_for_job` wants exactly one `.docx` in `pack_dir`).
- A bare file name (`client_form.docx`) was read as a pack name and not found.
- A `.md` file answered "No template pack at …" with nothing about formats or what to do.

### 27.1 Resolving a template argument

`start`, `fill` and `batch` call `template.takein.resolve_template(arg, paths)`; nothing else calls
`load_pack` with a user's argument.

| The argument is | It resolves to |
|---|---|
| a pack name, or a folder | as before (`load_pack`) |
| a `.docx` whose folder has `coquill.yaml`, or sits directly under a templates folder | that pack, as before |
| any other existing file: a path, or a bare name found in the working folder or the project root | taken in (§27.2) |
| a name ending `.docx`, `.md`, `.markdown`, `.txt` (or a refused Word suffix) that matches no pack and no file | `E_TEMPLATE_NOT_FOUND` "No file at …" |

A taken-in file must be `.docx`, `.md`, `.markdown` or `.txt`. `.doc`, `.docm`, `.dotx`, `.dotm`,
`.rtf` and `.odt` raise `PackLayoutError` with PCK006's message; anything else raises
`TemplateNotFound` naming the formats. Text must be UTF-8 (a BOM is dropped) and at most 2,000,000
bytes, else `InputRefused`.

### 27.2 Taking a file in

```
<root>/.coquill/packs/<first 12 hex of the source file's sha256>/<name>/
    <name>.docx      a copy of a .docx; the conversion of a text file (§27.3)
    origin.json      {"schema": "coquill.origin/1", "kind": "template", "format": "word|markdown|text",
                      "source_name": ..., "source_sha256": ...}
```

`<name>` is the source's stem with every run of characters outside `[A-Za-z0-9_.-]` turned into `_`
(`template` when nothing is left). The pack is made on first use and reused while `origin.json` names
the same source hash, so the same file started twice is one pack, and `job.pack_dir` plus the template
hash find it again for every later command. Nothing is ever written beside the user's file. A taken-in
pack has no overlay: it is `draft`, and `start`, `fill` and `batch` warn with PCK007, exactly as for any
unapproved template. `.coquill/packs/` is engine state like the cache: `purge` of a job leaves it, and a
job whose private pack was deleted answers `E_TEMPLATE_NOT_FOUND` with the `resume --template` hint.

After compiling, `takein.require_fields` refuses a taken-in file with no field (`PackLayoutError`, exit
9): "`<file>` has no {{ }} tags, so there is nothing to fill in", with the hint to `adapt` it. No job is
created.

Decision 6 stands for packs: a `.md` or `.html` in a pack folder is still PCK003, and the engine still
compiles, tags and renders Word only. What changes is that text handed over in a conversation is
converted to Word at the door.

### 27.3 Text to Word and back

`word/fromtext.py` writes the `.docx` with `zipfile` alone (five parts, fixed order, 1980 timestamps,
no metadata): the same text gives the same bytes, and the file passes lint, scrub and the output checks
unchanged. It is in `word/` because it is the Word boundary, but it imports no Word library (R2 is about
`lxml`, `docx` and `docxtpl`; none is used).

| Text | Word |
|---|---|
| `#` … `######` | paragraph in style `Heading1` … `Heading6` |
| a run of lines with no blank line between | one paragraph, lines joined by `w:br` (an address or signature block) |
| a line starting with a list marker (`-`, `*`, `+`, `1.`, `1)`, `(a)`, `a)`) | its own paragraph in `ListParagraph`, indented 180 twips per leading space; **the marker stays in the text**, because the numbering of a legal document is part of its wording. An item with the next item on the very next line gets `w:spacing w:after="0"` (a tight list), which is how the reverse tells a tight list from a spaced one |
| a pipe table | `w:tbl`, first row bold and marked as header, each column's alignment kept on its cells |
| `**bold**`, `*italic*` | `w:b`, `w:i`. Asterisks only: an underscore is always literal. `\` escapes punctuation |
| a line that is only one block tag (`{% if %}`, `{% for %}`, `{% else %}`, `{% endif %}` …) | its own paragraph, the tag rewritten to `{%p … %}` |
| a table row whose only content is one block tag | the tag rewritten to `{%tr … %}` |
| `---` alone | empty paragraph in style `Rule` |

A tag is never split across runs and never read as Markdown. Not read: nested block structure (quotes,
code fences), links, images, HTML; they stay as the characters typed.

`word/tomarkdown.py` is the reverse, for outputs. `commands.finish.wants_markdown(pack)` is true when
the pack's `origin.json` says `markdown` or `text`; `render_job(..., markdown=True)` then writes
`<stem>.md` beside `<stem>.txt` (output kind `md`, listed after `txt`; `remove_orphans` knows the name).
A pack that began as Word gets no `.md`. For text that uses only the constructs in the table, text to
Word to Markdown gives the text back (tested, and checked by hand against the 15 distinct reference
files of the pilot, none of which is in this repository); that is a property of the two modules, not a
promise for arbitrary Word files.

### 27.4 `find`

`find` still ranks only packs, and `match:` still describes only them. Two additions:

- `FindResult.files`: files in the project root (not below it) that can be used as they are, at most
  five, by name: every `.docx` (kind `template` when `word/document.xml` holds `{{` or `{%`, else
  `document`) and a `.md`/`.markdown`/`.txt` only when it holds a tag (a project root is full of text
  that is no template). Text: `file: <name> (template; start ./<name>)` or
  `file: <name> (document; no tags: adapt ./<name>)`.
- The `checks: match fail` line of `match: none` no longer only says stop: it names `start <file>` for
  a template the user handed over and `adapt <file>` for an earlier document, then "Neither: stop and
  tell the user (nothing to start)".

### 27.5 `adapt`: a draft from one earlier document

For the user who hands over one completed document and wants the next one like it now. It is not
authoring, and it claims nothing authoring proves by a person's decision:

| | Authoring (§12) | `adapt` |
|---|---|---|
| Who decides what varies | the author, row by row, at Gate 1 | nobody: the model names texts, the engine lists them back |
| Where the result lives | `templates/<pack>/`, frozen | `<root>/.coquill/packs/<key>/<name>/`, never in `templates/` |
| Status | `ready` after Gate 2 | `draft`, always; overlay `review: required` |
| Outputs | final | `_DRAFT` until `signoff` (unattended: cannot be signed off) |
| A person's name recorded | `by:` at decide and freeze | none: no `by:` is taken, invented or implied |

What it keeps is what code can prove. The body names exact text and what becomes of it; the engine
never receives a rewritten document:

```yaml
name: demand_letter            # optional
replace:  [{find: "<text>", field: creditor_name, occurrence: 2, type: text_block}]
remove:   ["<text>"]           # or {find:, occurrence:}
optional: [{find: "<text>", field: include_x, row: true}]
insert:   [{after: "<text>", field: extra_sentence}]
```

- **Placing.** The source becomes Word (`takein.docx_for`), `authoring.extract.build_model` gives the
  paragraphs, and each `find`/`after` is searched as exact text inside one paragraph, in document
  order. A match that starts or ends on a letter or digit must start or end a word (`A-1` is not found
  inside `A-10`). Every match is taken unless `occurrence: n`; an `insert` anchor found more than once
  needs `occurrence`.
- **Ops.** `replace` → `wrap_variable` with `{{ field }}`. `remove` → `remove_alternative`; a `find`
  that is a whole paragraph removes the paragraph (`block: p`), otherwise one neighbouring space goes
  with it so that no double space is left. `optional` → `wrap_condition` on `{% if field %}`: inline
  (same space rule), `{%p %}` for a whole paragraph, `{%tr %}` with `row: true`. `insert` →
  `insert_control` with `{% if field != '' %} {{ field }}{% endif %}` after the anchor (the space only
  when the anchor does not end in one), so text that is not given leaves no trace; the overlay marks
  the field `required: false`.
- **A text inside a longer one.** A `replace` or `remove` match that lies wholly inside a longer text
  which another entry replaces or removes is dropped: the longer entry decides what stands there (a
  party's name inside a sentence that is replaced whole). An entry left with no match at all is
  rejected ("leave this entry out"), not dropped in silence. Any other overlap is rejected.
- **All or nothing.** Any entry that cannot be placed (text not there, a bad field name, two entries
  overlapping, one field as both yes/no and text, an unknown key) makes the response `state: error`,
  exit 5, with one `rejected: line N <op>[i]: <reason>` per entry and, for text not found, the nearest
  paragraph as a suggestion. Nothing is written.
- **Proof.** `tagger.apply_plan` writes the tagged copy (its refusals apply: field results, tracked
  changes, range boundaries, mixed formatting → `TagRefused`, exit 13). `invariant.check(base, copy,
  plan)` must PASS, else `InvariantFailed` and nothing is kept. So every word of an output that is not
  a recorded answer is a word of the earlier document.
- **The pack.** Built in a temporary folder under `.coquill/packs/` and renamed into place:
  `<name>.docx`, `coquill.yaml` (`meta.status: draft`, `review: required`, a `help` per field saying
  which text it replaces), `origin.json` (`kind: adapted`, hashes of source, base, body and plan, and
  the change records) and `source/<name>.docx` (the base, for a later comparison). `<key>` is the first
  12 hex of `sha256(source sha256 + NUL + body sha256)`: the same file and body give the same pack and
  the same bytes.
- **Response.** `adapted: <source> -> <template>`, one `change:` line per distinct edit with its count,
  `fields:`, `start: <template>` and PCK007. A source that already holds tags is refused (`E_GRAMMAR`,
  "it is a template: start it").

Limits, stated to the user by the skill: `adapt` cannot add or reorder clauses, add table rows, or
merge two documents. A set of precedents to be turned into something reusable is authoring.

**What this does not change.** Wording the model composes for a field is still `!from suggested` and
still needs the user's yes (rule 7, §9.3); an unattended run still cannot confirm it, so it is a gap or
a `[PENDING: …]` marker in a draft. `adapt` widens where the fixed words may come from. It does not let
the model write them.

### 27.6 Skill

`SKILL.md` step 2 sends a handed-over template or earlier document to `references/handed-over.md`
(read only then, as `authoring.md` is read only for authoring), and `none` now says "say so, and what
else blocks the document; stop": in the pilot the stop crowded out the account of what else was wrong
with the request. Rule 8 is unchanged. `SKILL.md` stays within T1 (5,988 of 6,000 bytes); the new
reference has its own 6,000-byte limit in `tests/build/test_skill_files.py`.

**Resume.** `resume --template <file>` takes a handed-over file in exactly as `start` does (the same
file gives the same private pack and the same hash, so no OVL005); a folder or a file inside a pack is
used as before. An adapted draft whose private pack is gone is recovered by sending the same `adapt`
again (same source and body: the same pack at the same place) and then `resume <job file> --template
<the start path>`. The body is not kept outside the pack, so without it the draft cannot be continued;
its outputs and job file are unaffected.

**Response schema.** `FindResult.files` and the `AdaptReport` payload are additions to
`coquill.response/1`. The snapshot was regenerated and the string was not bumped: no response of
either kind is persisted (find and adapt have no job), nothing has been released against `/1`, and §17
set the same precedent. This is a coordinator ruling the owner has not confirmed.

### 27.7 Not done, and why

- **Client text in the private packs.** `.coquill/packs/` holds a copy of every handed-over file (as
  Word), for an adapted draft also `source/<name>.docx`, and the overlay's `help:` lines quote the
  texts that were replaced. Nothing removes them: `purge <job>` leaves the pack (another job may use
  it). They are client data in the project's state folder, as the authoring workspace is, but with no
  `purge` of their own yet. Owner decision: a `purge` target for private packs, or a recorded residual.
- **One field at several places.** `replace` takes every occurrence by default, so two facts that
  happen to share a value (a delivery date and an invoice date on the same day) become one field. The
  response shows the count (`x2`) and the reference tells the model to check each; the engine cannot
  know.

- **The pilot cannot score this.** Its CoQuill condition runs `find` itself, asserts `match: none` and
  gives the model no tools, so no engine change can show there. The harness has to run the engine.
- **Rule 8 on Sonnet.** In the pilot Sonnet produced the document by other means after a stop in 25 of
  108 runs. That was measured with no route for the material in hand; whether it persists with these
  routes needs a run.
- **Suggested values in a one-turn draft** print as `[PENDING: …]`, not as the suggestion (§21). A draft
  that showed suggestions marked as such would serve a no-questions request better; that is a change to
  §21 and an owner decision.
- **A choice between packs and a handed-over file** when both fit the request: the skill prefers what
  the user handed over; `find` does not compare them.
