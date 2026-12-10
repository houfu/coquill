# Alternatives and risks

Sections 7 and 8 of the PRD, moved here unchanged on 2026-11-29. This tab supports the design. Where it differs from the Architecture tab, the Architecture tab governs.

**What was rejected** (§7): a patched v3 as the end state; an MCP server or form-based interface; template formats other than the lawyer's own Word file; one-shot template generation with no author gates; an engine that checks in only two or three times per document.

## 7. Alternatives considered

Three whole architectures were worked up independently before choosing (report 10 §B). The recommendation is the second.

### 7.1 Whole architectures

|  | A. Skill-native, minimal change | **B. Deterministic engine, thin skill (chosen)** | C. Protocol-shaped |
| --- | --- | --- | --- |
| What it is | Keep the model-run pipeline. Move scripts into the skill, swap the regex analyzer for the syntax tree, harden the renderer, have a small script save answers | §5 | Expose the engine as MCP tools; collect answers through elicitation forms, an MCP App, or an Artifact form |
| Best argument | Fastest route to fixing D1–D7; character of v3 untouched | The only option that moves bookkeeping and logic out of the model without leaving the one surface that works everywhere; makes the docs' promises true; most tests need no model | Typed inputs and outputs, mockable tools, real forms with repeating rows; a remote server would reach Copilot Cowork |
| What kills it | Gates and rules stay as prose, and `elif` and nesting make that prose longer. Token cost barely moves. The record stays model-written. The interview cannot be tested without a model | Could fail if the cloud image lacks `lxml` with installs off, or if the protocol makes the interview stilted. The first is checkable in an afternoon; the second is what the scripted-user and persona tests are for | A local MCP server does not load in chat or in cloud sessions, which is where most individual users now are. A remote server is infrastructure and moves client documents onto it. Forms replace conversation |
| Philosophy fit | High | High | Low |
| Works for a non-technical user in a cloud session | Yes, if packages install | Only where lxml is present: v4 renders Word only, and Word needs `lxml` from the image or an install [O] | Local: no. Remote: yes |
| Determinism and auditability | Low to medium | High | High |
| Token cost | Somewhat lower than v3 once code writes the answers file and the record | Lower again, by an unmeasured amount | Low per turn, more round trips |
| Maintainer burden | Low | Medium | High |

**What is borrowed from the losers.** A's repairs ship inside the single 4.0 rather than first (§9.1, decision 2). From C, the protocol: every command has a stable `--json` mode, so a thin local MCP adapter for Claude Code and Enterprise-local users is a later add-on, not a redesign. This overrules one research agent's first-ranked recommendation of a local MCP server (report 03 §6), which was written before the cloud-session facts were established.

### 7.2 The strongest case against the chosen design

It deserves stating plainly (report 10 §D5). v4 risks rebuilding the form builder CoQuill was positioned against: the overlay is a second file, and code that tracks what is missing could make the product feel like docassemble. The token saving is partly an artefact of the benchmark harness, since most of each call's context is the host's own prompt. Models improved sharply through 2026, so the share of logic worth moving into code may shrink each quarter while one maintainer pays for the engine's upkeep. A patched v3 might deliver most of what users notice in a third of the time.

The answer has two parts. Conditions and rules in code are small and testable, and making the docs' safety promises true is a matter of credibility now, whatever models do next. And the owner has chosen to ship the repairs with the engine in one 4.0 (§9.1, decision 2), accepting that nothing ships until B is ready; R16 carries that risk.

### 7.3 Other options weighed

The full log of narrower choices is in the companion, part 3. These are the ones the owner might reverse, plus three options raised by the evaluation.

| Choice | Alternative | Why not, or when to revisit |
| --- | --- | --- |
| One engine call per user message | **A checkpointed engine**: the model interviews freely and the engine validates and records at two or three points (after the opening, at confirmation, at render) | About three engine calls per document, and far fewer permission prompts. But answers live in the model's context between checkpoints, which gives up resuming and makes the record a reconstruction again. It is the fallback if check 7 shows prompts are intolerable: relax rule 1 to "call `set` before any question that depends on a condition, and before confirmation" |
| docxtpl as the Word renderer | **The engine's own reader and renderer** over the paragraph model spike 2 built | Would remove `lxml`, the LGPL question, the adapter and the directory's holds in one move. Probably more work than it saves today; it is the named fallback if the library stalls (R14), and ENG-16 is half of it |
| The model in every interview | Compile a template into an offline form that needs no model | A different product: it gives up the conversation that is the point. Worth a look only if a user needs guaranteed wording |
| Inline Jinja in the user's Word file | Content controls; Markdown as the canonical source; a neutral contract format | Each gives up either Word fidelity or portability. The lawyer's own precedent stops being the template |
| One skill | Separate generation and authoring skills | In chat a skill's folder is copied into the sandbox, so two skills probably cannot share an engine [L; check 14], and duplicated scripts caused D1. The cost: one description must trigger for both "prepare an NDA" and "turn this agreement into a template" |
| An optional overlay beside the template | Everything in the template; or a required schema file | Questions and rules have no home in a Word file; a required file breaks "the template is the schema" |
| Vendored pure-Python dependencies plus the image's `lxml` | Install at run time; a local MCP server outside the sandbox | Run-time install fails for locked-down organisations; a local server does not load where users are |
| Templates shared as folders | Each pack as a plugin that depends on CoQuill | Plugin dependencies are Claude Code-only, and bundled templates are read-only. Kept as the "frozen pack" option for firms |
| Author approves every structural decision | One-shot "make me a template" | Spike 1: byte-exact output and still an incomplete design |
| Rebuild | Patch v3 and stop; or retire the project | Patching alone leaves every decision with the model at run time. Retiring ignores a real, if narrow, gap (§3.4) |

## 8. Risks

| # | Risk | Likelihood | Mitigation |
| --- | --- | --- | --- |
| R1 | Word templates cannot be read or rendered in an egress-off cloud image because `lxml` is absent | Low to medium [O] | Check 1 before building. If it fails: the standard-library reader of ENG-16 (wheels could ride only in the upload zip). With Word only, nothing renders without it |
| R2 | Cloud sessions do not write engine files back to the connected folder | Medium: writing to connected folders is supported, script-level behaviour is unverified [O] | Check 4, at the start of Stage 1. The job file is the only state format, so resuming works either way; only library browsing is lost |
| R3 | Authoring quality on real Word precedents is far below the spike | Medium | Forms and precedents both ship in 4.0, so the authoring trial at the start of Stage 2, a corpus of real documents and the kill criteria run before release. If they fail, authoring is reduced to lint and tag-assist |
| R4 | The engine-led interview feels like a form, or models drift from the protocol | Medium | The engine suggests and never sequences. Twelve short rules. Replay tests, evals, persona harness before final release; the ways-in cases of GEN-2 before 4.0. If v4 needs more user turns than v3 on the same conversations, or forces an order, fall back to the checkpointed engine of §7.3 |
| R5 | The `set` transport fails outside a POSIX shell, or models drift from the grammar | Medium | The risk lies in the shell more than the grammar: a file transport, strict decoding, a per-job terminator (ENG-19), and adherence measured as T7 |
| R6 | v4 quietly rebuilds the form builder CoQuill was positioned against | Medium | The overlay stays optional and never restates structure. A hand-authored template with no overlay is a tested path |
| R7 | One maintainer, monthly platform churn | High | One tree, no server, no host adapters, dated support tiers, most tests model-free |
| R8 | The token saving is smaller than estimated because most context is the host's | Medium | Commit to T1 to T4 and T7 to T9 only; measure T5 before claiming anything |
| R9 | Vendoring an LGPL library in an MIT project | Low | Ship it unmodified with its licence; do not copy its code into the engine. Decided (§9.1, decision 3) |
| R10 | Platform facts in this document go stale | High | Every such claim is dated in the companion; the checks in §9.2 are re-run at each release |
| R11 | Word mishandles files the engine writes (repair prompts, re-fragmented tags, a different result from "Accept All") | Unknown [O] | Check 10. The redline is optional; plain tagging plus the invariant check does not depend on it. Add Word-opened files to the fixture corpus |
| R12 | Real precedents are dominated by things the tagger must refuse: fields, content controls, text boxes, cross-references into optional clauses | Medium | Refusals are explicit and located, so the author can fix the source. Counted in the kill-criteria run |
| R13 | Permission prompts on every engine call after the first turn make the interview tiresome | Medium [O] | One stable command prefix, one saved rule, a managed rule for firms; T9; check 7 |
| R14 | The rendering library is slow-moving and maintained by one person | Medium | ENG-20. The fallback is the engine's own renderer over the paragraph model spike 2 built, not another library |
| R15 | The plugin directory holds or refuses the plugin, under a policy about extracting data from uploaded files or because binary files are held at each version | Unknown [O] | Ask for a reading before submitting, which waits until 4.0 has settled (decision 12). The built engine archive is a binary file, so expect a hold at each version. The marketplace and upload routes do not depend on the directory |
| R16 | The plan is still too large for one maintainer | High | One release, by the owner's choice (§9.1, decision 2), so nothing ships until all of it is ready; an independent evaluation judged an all-in-one 4.0 undeliverable by one maintainer. The build plan orders the work inside 4.0, and the kill criteria can cut authoring to lint and tag-assist. The safety requirements travel with the feature they protect, never ahead of it |
| R17 | A value lands in the wrong field. Code cannot see it | Medium | Rule 12, target T8, and the confirmation table in the author's own wording remain the checks. This class of silent error is reduced, not removed |
| R18 | The built engine archive fails on a host: python-docx reads its default files from disk paths, which do not exist inside an archive, or a host refuses to import from one | Medium [O] | PKG-11 tests the built skill, not the source tree. Unpack data files to a temporary folder on first run, or keep python-docx outside the archive within the 20-file count. The archive and check 15 come first, in Stage 1; PKG-10 runs the built skill |
