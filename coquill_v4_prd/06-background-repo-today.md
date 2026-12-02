# Background: where the repo stands today

Section 2 of the PRD, moved here unchanged on 2026-11-29. This tab records what was found in the repository. Where it differs from the Architecture tab, the Architecture tab governs.

## 2. Where the repo stands today

### 2.1 What exists

| Area | Contents | State |
| --- | --- | --- |
| Skills (`.claude/skills/`) | Orchestrator `coquill` (245 lines) plus `advanced_interview.md` (100 lines); thin wrappers `coquill-analyzer`, `coquill-renderer`, `coquill-transcriber` | Source of truth. About 7,000 tokens of instructions in total |
| Scripts (`scripts/`) | `analyze.py` (473 lines, regex analyzer, writes `manifest.yaml`), `render.py` (393 lines, docxtpl and Jinja2, optional PDF, leftover-tag check), `transcribe.py` (449 lines), `build-plugin.sh` | Run by the skills through Bash |
| Plugin (`plugin/`, `.claude-plugin/`) | A committed copy of the skills, two of the three scripts and the examples; a self-referencing marketplace | Out of sync with the source (§2.4) |
| Examples (`templates/_examples/`) | Bonterms Mutual NDA (.docx), invoice (.html), meeting notes (.md plus `config.yaml`) | Work. Two more examples, a consulting agreement using `elif` and an event invitation, were removed in February |
| Tests (`tests/`) | Three HTML substitution scenarios and two analyzer manifest suites | Pass, but never call `render.py` or `transcribe.py`, and no CI runs them |
| CI (`.github/workflows/`) | `release.yml` (tag, sync `plugin/`, commit back to `main`, build zips), `deploy-docs.yml` | No test or validation job |
| Docs (`docs/`) | Astro Starlight site, 21 pages | Changelog stops at v0.2.1; install story assumes a route that no longer works |
| Specs | MVP, v2, plugin, monorepo | Partly superseded |
| Outside the repo | `codraft-bench` (persona-driven benchmark; 2 of 6 planned tests ran), one unpushed benchmark docs branch | Being retired by the owner |

Open issues: **#16** (Word artefacts break the analyzer), **#17** (the Cowork folder install may not load skills), **#20** (a legal QA remediation checklist from LegalQuants). Two fixes were written and closed unmerged on 2026-11-29: PR #18 (decouple examples, marketplace-first install) and PR #19 (lint and sanitise).

### 2.2 How generation works as built

| Phase | What happens | Decided by | State kept in |
| --- | --- | --- | --- |
| Trigger and discovery | Match the request to a template folder by fuzzy name | Model | Context |
| Cache check | Compare template mtime with `analyzed_at` | Model, then code again | `manifest.yaml` |
| Analysis | Regex scan for variables, `if`, `for`; merge `config.yaml` | Code | `manifest.yaml`, written beside the template |
| Post-checks | Five sanity checks on the manifest | Model | Context |
| Interview plan | Group variables, draft every question | Model, every session | Context only |
| Interview | Ask, parse, type-check, evaluate gates, collect loop items | Model | Context only |
| Confirmation | Summary table, cross-field rules, gate-change cascades | Model | Context only |
| Render | Model writes `context.json` and chooses the job name; script renders and scans for leftover tags | Model, then code | `output/<job>/` |
| Log and transcript | Model re-serialises the conversation as `interview_log.json`; script formats `transcript.md` | Model, then code | Job folder |

The same phases as a flow, split by who decides. Each arrow to the right is a hand-off from the model to a script.

```
GENERATION AS BUILT: WHO DECIDES EACH PHASE

     MODEL decides                          CODE decides
     (judgement)                            (Python scripts)

 1   Trigger and discovery
        |
 2   Cache check -------------------------> Cache check again
                                               |
 3                                          Analysis: regex scan
                                               |
        +------ manifest.yaml <----------------+
        |
 4   Post-checks on the manifest
        |
 5   Interview plan, every session
        |
 6   Interview
        |
 7   Confirmation
        |
 8   Write context.json, name the job ----> Render, leftover-tag scan
                                               |
        +------ output/<job>/ <----------------+
        |
 9   Write interview_log.json ------------> Format transcript.md

Phases 1 and 4 to 7 keep state in the model's context, not on disk.
```

The deterministic share is small: parsing, config merge, substitution, a leftover-tag scan and transcript formatting. Template selection, every gate decision, all validation, the final values and the audit log are model judgement that no code checks. [V, report 01 §2]

**Cost baseline.** From the March 2026 benchmark logs (Claude Code, Sonnet 4.6, approximate sums of the logged usage fields): a 12-variable NDA took about 14 turns, 6,400 output tokens, 300,000 cache-read and 120,000 cache-creation input tokens, and USD 0.65. A conditional invoice took about 19 turns, 9,200 output tokens, 450,000 cache-read and 200,000 cache-creation tokens, and USD 1.04. [L: summed by the coordinator from the benchmark logs; the unpublished benchmark page gives USD 1.00 for the second case]

### 2.3 What is worth keeping

- **docxtpl as the Word engine.** In probes it handled split runs, `{%p %}` and `{%tr %}` tags, smart quotes, `elif`, nesting and filters. Its own variable discovery was correct on every probe. [V]
- **The manifest and `config.yaml` idea**: a sidecar that carries labels, questions, choices, groups and rules. It is the natural contract between an authoring workflow and a generation workflow.
- **Script delegation and progressive disclosure.** This is now official guidance, not a workaround.
- **Job folder with a transcript** as a per-document record.
- **The persona benchmark idea**, for the parts only a model-led run can test.
- **The Limitations page's candour.** It is a brand trait.

**docxtpl against Docform and similar engines.** Keep docxtpl for 3.5 and test [Docform](https://github.com/cvas22/docform) as a drop-in replacement at 4.0. Docform is a fork of docxtpl, three weeks old, with the same API and tags. It fixes two faults this PRD found independently, but v4 already works around both, and it has no track record yet. [V: both libraries read at source and on PyPI, 2026-11-29. Docform was not installed or run]

|  | docxtpl 0.20.2 (installed and probed) | [Docform 1.0.2](https://pypi.org/project/docform/) |
| --- | --- | --- |
| History | Since 2015. Last release 2025-11-13. 2,741 stars, 181 open issues and pull requests | Repository created 2026-11-09. Versions 1.0.0 to 1.0.2 all dated 2026-11-22. 25 stars, 35 open issues and pull requests |
| Maintainers | One | One |
| Licence | LGPL-2.1 | LGPL-2.1, so R9 is unchanged |
| Needs | python-docx, Jinja2 and `lxml`. Python 3.7 or later | The same three, so tier 2 of §5.6 is unchanged. Python 3.10 or later |
| API and tags | `DocxTemplate`, `{%p %}`, `{%tr %}` | The same names and tags. Templates need no change |
| Sandbox | None by default. A tag can reach Python's internals (§5.3) | Jinja's sandbox by default. An environment the caller passes is used as given |
| Footnotes | Rendered once per section, so in a multi-section file tag syntax in an answer runs (§5.3) | Each part rendered once |
| `&` and `<` in values | Not escaped by default (D4). Output that is not valid XML is cut silently | Still not escaped by default. Invalid output now raises a warning |
| Missing values | Render blank (D5) | Still render blank |
| Repairs after render | None of these | Keeps bookmarks that cross-references point at. Drops footnotes whose reference was removed, and duplicate bookmarks |

The engine passes its own immutable sandbox with escaping and strict undefined values (ENG-3), so Docform's new default changes nothing for v4, and D4 and D5 need the engine's settings under either library. What Docform would remove is the footnote workaround. Its repairs overlap what ENG-17 detects, but the checks stay. Because ENG-20 puts the library behind one adapter, the switch is a test run: add Docform as a second target of the probe corpus, and move only if it passes and is still maintained. R14 and §7.3 name only the engine's own renderer as the fallback and rule out another library. Docform would be a second, cheaper fallback if the owner wants one.

No other engine found is like for like. docxtemplater, docx-templates and Carbone are JavaScript with their own tag syntax, so every template would be rewritten; docxtemplater also sells images, HTML, subtemplates and footnotes as paid modules. docx-mailmerge2 is Python but fills Word merge fields: its `IF` support is experimental, and nested fields need Word itself to update them.

### 2.4 What is broken

| # | Defect | Evidence | Effect |
| --- | --- | --- | --- |
| D1 | The plugin ships without `transcribe.py` | `scripts/build-plugin.sh:23-24`; release commit `9cb744a` deleted it; missing from the copy installed on this machine | Transcript step cannot run in any plugin install [V] |
| D2 | Plugin version frozen at `"2"` since February | The `sed` at `build-plugin.sh:28` only matches `"0.0.0"` | A pinned version holds git-marketplace users on their cached copy [V mechanism, L effect] |
| D3 | Sub-skills read `CLAUDE_PLUGIN_ROOT` as an environment variable; the advanced-guide path points at a folder the plugin does not have | `coquill-analyzer/SKILL.md:12-20`, `coquill-renderer/SKILL.md:41`, `coquill-transcriber/SKILL.md:33`, `coquill/SKILL.md:46` | In a plugin install the model has to hunt for the scripts [V docs, L runtime] |
| D4 | Values containing `&` are silently dropped; `<` truncates or corrupts the document | `render.py:140` renders with docxtpl's default `autoescape=False` | `Smith & Sons <UK> Ltd` became `Smith  Sons`, with `validation.passed: true`. Found independently by three agents [V] |
| D5 | Missing values render as blanks and validation passes | `render.py:81-93` only looks for leftover tags; Jinja's default `Undefined` renders empty | An invoice with 9 of 11 values missing rendered "Payment is due within ." and passed. The docs claim the renderer "refuses to deliver" (`limitations.mdx:35`) [V] |
| D6 | Text answers "No", "Y", "yes" are turned into booleans | `render.py:32-50` | `additional_terms = "No"` rendered as `False` [V] |
| D7 | The regex analyzer silently drops `{%p %}`, `{%tr %}`, `elif`, `and`/`or`, nesting, filters, expressions and nested tables, and turns `loop.index` into a question | `analyze.py:115-121` | Whole clauses and party lists vanish from the output while validation passes [V] |
| D8 | The analyzer's docx XML branch is dead code | `analyze.py:77-79` calls `get_xml()` before the file is opened | It always falls back to plain paragraph text [V] |
| D9 | The template file is chosen by directory-listing order | `analyze.py:16-28`; the NDA folder also holds `Readme.md` | The readme can be analysed as a Markdown template [V by simulation] |
| D10 | The interview-log format in the skill does not match what `transcribe.py` reads | `SKILL.md:96` versus `transcribe.py:282`, `:145` | Empty group headings and missing confirmed values in the transcript [V] |
| D11 | HTML `--pdf` crashes when WeasyPrint is absent | `render.py:239-245` | Contradicts the "soft-fail" promise and leaves an orphan job folder [V] |
| D12 | No dependency declaration or pinning anywhere | No `pyproject.toml`, no script metadata | D8 is already a version-drift casualty [V] |
| D13 | The mtime cache can serve a stale manifest and ignores analyzer version | `analyze.py:37-67` | A fixed analyzer would keep serving old manifests [V] |
| D14 | `required`, per-variable limits and cross-field rules are documented but enforced by no code; the two config pages disagree on the default of `required` | `guides/config-yaml.mdx:82` versus `reference/config-yaml.mdx:82` | Rules depend on the model reading prose [V] |
| D15 | The docs' download button points at `coquill-latest.zip`, but no release has been cut since the rename | `index.mdx:167`; release history | The headline call to action probably 404s [L] |
| D16 | Release CI pushes the synced `plugin/` to `main` from a tag checkout | `release.yml:35-41` | The tag never matches the tree that shipped; D1 and D2 came from this step [V] |

D1, D2 and D16 all sit on the release path, which runs like this on every tag:

```
RELEASE PATH AS BUILT (release.yml)

  Push a tag
      |
  Check out the tag
      |
  build-plugin.sh syncs skills, scripts and examples into plugin/
      |     D1   copies analyze.py and render.py, not transcribe.py
      |     D2   rewrites the version only if it reads "0.0.0"
      |
  Commit plugin/ and push it to main
      |     D16  the tag never matches the tree that shipped
      |
  Build the zips and publish the GitHub release
```

### 2.5 What does not exist

**CoQuill does not generate templates from drafts.** A search of `main`, every branch, the stale worktree, the specs, the issues and the benchmark found no such capability. [V] Templates are hand-authored by typing Jinja tags into Word, and the MVP spec says outright that "CoQuill does not create templates" (`coquill_mvp_spec.md:78`). The nearest things are a benchmark case that extracts *values* from an old agreement into an existing template, and the unmerged lint pass in PR #19.

This PRD therefore reads the request "the development of templates (CoQuill generated templates from drafts)" as a new first-class workflow for v4, not an improvement to an existing one.

### 2.6 The philosophy v4 must respect

The docs carry the philosophy as selling points rather than as a stated list. Condensed [report 02 §1]:

1. **The template is the schema.** The interview is derived from the template; there is no second artefact to keep in sync.
2. **Standard formats the user owns.** Word, HTML and Markdown with plain Jinja. "If you switch tools later, you keep your templates."
3. **Conversation over forms.** Answer in any order, point to a source instead of typing, change your mind. Determinism of the *interview* is consciously traded away.
4. **The model interviews; code writes the document.**
5. **Zero infrastructure.** No server, no database, no separate app.
6. **Local plain files, and honesty about the Claude hop.**
7. **Human review is the safety mechanism.**
8. **Auditable because it is plain text.**
9. **Fill-in-the-blanks, not an editor.**
10. **Say the limits out loud.**

Promises that are currently stronger than the code or platform supports, and so must be made true or reworded in v4:

| Promise in the docs | Problem today |
| --- | --- |
| "The renderer … refuses to deliver" a document with gaps | False for omitted values (D5) |
| "Built-in audit trail … exactly which questions were asked" | The log is a summary written by the model afterwards |
| "No terminal required"; "zip it and share it" | Depended on Cowork loading skills from a folder (§3.2) |
| "Your documents never leave your machine" | In cloud sessions, copies of files are fetched to Anthropic's servers (§3.2) |
| "If you have a Word document … you already have a template" | Word silently breaks hand-typed tags (issue #16) |
| "Free", next to "requires at least Claude Pro" | Internal contradiction |
