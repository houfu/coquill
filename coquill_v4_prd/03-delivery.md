# Delivery: packaging, testing, hosts, trust and docs

How v4 ships, is tested, where it runs, and how it is described. Moved from the Architecture tab on 2026-11-29 with section numbers kept. Where this tab and the Architecture tab differ, the Architecture tab governs.

## 5.6 Packaging, dependencies, distribution and release

**Layout.** The marketplace file sits at the repository root and the plugin is one subfolder beside it. There is no second copy: the subfolder is the source, apart from one built archive (below). The reason for the split is the plugin directory, which scans everything inside the plugin folder, stops on any file of 5 MiB or more and holds non-image binaries for review, so tests, docs and Word fixtures must live outside it. [V, reports 16 and 18]

```
.claude-plugin/marketplace.json                      source: ./coquill
coquill/                                             the plugin: everything the directory scans
  .claude-plugin/plugin.json                         one version string, bumped each release
  skills/coquill/
    SKILL.md                                         ≤ 2,000 tokens
    references/{authoring.md, template-language.md}  loaded on demand
    scripts/coquill.py                               entry point
    scripts/coquill.pyz                              built: engine package + pinned pure-Python dependencies
    scripts/LICENSES/                                licences of the vendored dependencies
  agents/template-reviewer.md                        ignored in chat
engine/   vendor/                                    engine source and pinned dependencies; the build packs them
examples/   evals/   tests/   docs/                  outside the plugin
CHANGELOG.md  README.md  LICENSE  .github/workflows/ci.yml
```

Deleted: the synced `plugin/` copy, `scripts/build-plugin.sh`, `release-manifest.txt`, the CI commit-back step, `.claude/skills/` as a second home, the three helper skills. Added: one build step, which packs the engine package and its vendored dependencies into coquill.pyz, so the skill keeps within 20 companion files (§9.1, decision 16). CI runs it. The archive is a binary file, which the directory holds for review at each version. The Word example is a separate download; whether a small one ships inside the skill is open (§9.2).

**Dependencies.** The constraint is a cloud session with package installs switched off, which is the default for new Enterprise organisations.

| Tier | Contents | How supplied |
| --- | --- | --- |
| 0 | Standard library plus vendored pure-Python Jinja2, MarkupSafe and PyYAML | Packed into the engine archive (PKG-11). Enough to run the protocol and keep a job; reading or rendering a Word template also needs tiers 1 and 2 |
| 1 | docxtpl, python-docx and typing_extensions (pure Python) | Vendored with their licences and packed into the engine archive (§9.1, decisions 3 and 16). python-docx carries two style files over the directory's review threshold and a binary default document; trim them (it is MIT-licensed) or accept a reviewer hold on every version |
| 2 | `lxml` (native) | Needed even to *read* a Word template, because python-docx imports it. From the sandbox image, which is likely because Anthropic's own docx skill imports it [L; O]. Nothing is installed at run time (§5.1); without it, the standard-library reader of ENG-16 |
| 3 | A standard-library reader for Word templates (ENG-16) | Built only if check 1 in §9.2 fails. Bundled `lxml` wheels are not an option for a directory-listed plugin, because the files exceed its size limit; they could ride only in the upload zip |

The engine and its vendored code target Python 3.11 or later. Without `lxml` a Word template cannot be read at all, so a `doctor` command says so plainly before any interview starts. Markdown and HTML templates are dropped, so nothing renders without it (§9.1, decision 6). PDF uses LibreOffice through the sandbox-safe invocation pattern from Anthropic's Apache-2.0 docx skill.

**Install.**

| Who | Route |
| --- | --- |
| An individual | Customize → Plugins → Add marketplace → `owner/repo` → Install. One click from the directory once listed. Works in the Claude apps and syncs to Claude Code |
| A firm | An owner syncs the repository, or a fork, under organisation settings and marks it "Installed by default" or "Required" |
| Restricted environments | Upload the release zip |
| Claude Code only | `/plugin marketplace add owner/repo` |

**Sharing templates** is separate from installing the tool: "install once, share templates forever".

| Mode | Editable | For |
| --- | --- | --- |
| A `templates/` folder in the user's project; zip a pack to share it | Yes | Individuals and small teams |
| A shared drive or connector folder that each person connects, with a shared project carrying the instructions | Yes | Teams. Sharing a project does not share its local folder; the files stay on each person's computer [V, report 18] |
| A frozen pack shipped as its own small plugin | No | A firm's reviewed library. Plugin dependencies are Claude Code-only, so the pack cannot declare that it needs CoQuill; the firm installs both. Cross-plugin discovery is untested [O] |

**Release.** Semantic version in `plugin.json` only; a changelog; codenames, if kept, in release titles. A release is cut by bumping the version, updating the changelog, building the engine archive, passing CI, tagging, and publishing the upload zip. Never reuse a version string; to roll back, republish the previous code under a higher patch number. Existing users are the awkward case: their marketplace entry points at `./plugin`, and their copy is pinned at version "2". The release that moves the plugin changes the marketplace source and the version in one commit, and its notes tell Claude Code users to refresh the marketplace once. [O: how a pinned git-sourced install behaves, check 3] CI on every pull request runs `claude plugin validate --strict`, the spec validator and the test layers that need no model. A directory submission tracks a release tag, not `main`.

## 5.7 Testing and evaluation

| Layer | What | Needs a model? |
| --- | --- | --- |
| 1 | Engine unit tests over a corpus of template constructs; typed parsing; rules; escaping; strictness | No |
| 2 | Golden outputs per example pack | No |
| 3 | **Protocol replay**: scripted `start` / `set` / `finish` sequences with assertions on every response. The main regression net for the interview | No |
| 4 | Authoring fixtures: real Word-authored precedents with expected proposals and invariant results | Partly |
| 5 | `claude plugin eval`: triggering, and single turns resumed from a seeded conversation (does the next turn call `set` with the right values?) | Yes |
| 6 | On the Agent SDK: a scripted-user driver (targets T3, T4b, T7, T8) and a persona harness with messy, multi-answer and adversarial users (T5, T6), both in 4.0 | Yes, before release |

The old benchmark's ideas (personas, expected values, repeated runs) carry into layer 6. Its harness does not.

Three limits shape this plan [V, report 15]. The plugin evaluation command runs a single prompt with no later user turns, has no custom-code graders and cannot read Word or PDF files. It also loads only the plugin under test, so a hook that answers question cards has to ship in a separate test-only companion plugin, or be replaced by the Agent SDK's callback. The engine therefore emits a plain-text rendition of every output for graders to read, and 4.0 includes a minimal scripted-user driver on the Agent SDK.

The simulated user in layer 6 reveals facts only when asked, from a ledger held in code, so it cannot leak the answer key. Outcomes are graded on the job file and the rendered text, not on the transcript.

CI runs in three tiers. On every pull request, with no model and no secrets: validation, layers 1 to 3 and the planted-defect suite. On the maintainer's branch: the evaluation suite under a cost cap. Before a tag: the scripted-user runs, the manual product checks, and two steps that need extra tooling and so are not run per change, the Open XML SDK validator (a .NET step) and one PowerShell run (a Windows runner).

## 5.8 Host support

| Tier | Hosts | Meaning |
| --- | --- | --- |
| 1 | Claude apps (cloud and local sessions), Claude Code | Tested every release |
| 2 | OpenAI Codex, GitHub Copilot CLI and VS Code | Skill folder is spec-conformant and self-contained; smoke-tested; questions in plain chat; dependency setup documented |
| 3 | OpenCode, Cursor, Gemini CLI | Best effort |
| Untested | Microsoft Copilot Cowork, ChatGPT Work | Labelled as such until the bundled example has been rendered there |

The docs stop claiming more than has been tested. The engine's `--json` mode is the seam for any later adapter.

Where each of the five host needs of §5.1 is in doubt:

| A host must | Where it is in doubt |
| --- | --- |
| Load a skill folder with its companion files | The vendored libraries alone are about 177 files [V: counted from the installed packages]; Copilot Cowork allows 20 companion files and 10 MB a skill, so the build packs them into one archive (PKG-11) |
| Run bundled Python with `lxml` present and no installs | Microsoft documents a script sandbox for Microsoft 365 Copilot skills: no network, no installs, python-docx preinstalled, so `lxml` should be. Jinja2, PyYAML and docxtpl are not listed, so they must travel in the skill. The page names Copilot Chat and declarative agents, not Cowork [V for the [page](https://learn.microsoft.com/en-us/plugins/declarative-agent-skills), 2026-11-19; L for Cowork]. ChatGPT Work: not documented |
| Give the script a place to read templates and write the job file and outputs | Copilot Cowork works only on OneDrive and SharePoint files |
| Hold a plain conversation | Nowhere. Cowork's cards can be skipped; Codex's work only in plan mode |
| Supply a model that calls the engine once per user message | Unmeasured on any model but Claude |

Nothing has been run off Claude, so every row is untested elsewhere until check 15. Copilot Cowork is a target (§9.1, decision 16), and check 15 is the first run there.

## 5.9 Trust, privacy and legal QA

Issue #20's checklist is adopted except where it no longer applies. ("P2", "P4" and so on elsewhere in this document are that checklist's priority headings.)

| Item | v4 |
| --- | --- |
| Ship auditable scripts | One tree; the engine is small enough to read |
| Mark output as draft; privilege warnings | Draft naming; first-run notice; warning not to commit `output/` or `authoring/` |
| Audience and scope-out statements | One of each, in the single skill |
| Confirm before filling on a fuzzy match; halt on no match | `find` reports match strength; the skill must confirm or stop |
| Severity-tagged warnings and a halt list | Lint severities; errors stop compilation |
| Confidence signals | Per-value source flags; defaults, suggested values and non-`ready` templates recorded |
| Versioning and changelog | §5.6 |
| "Work shape" labels | Kept, one for each workflow: generation is bounded and transactional, authoring involves judgement. The per-sub-skill blocks go, since the sub-skills no longer exist |
| Reviewer sign-off; escalation on unusual values | Adopted: `signoff` (§5.5), and an `escalate` severity for overlay rules that needs a recorded acknowledgement |

New risks that v4 introduces, and says out loud:

- **Inference moves to author time.** A wrong decision about what is variable is invisible at interview time and repeated in every document. The two gates, the invariant check and the round-trip proof are the controls.
- **Precedents carry client data and may carry instructions.** Authoring sends whole contracts through Claude, which is a larger exposure than interview answers.
- **In cloud sessions, copies of files leave the machine.** "Your documents never leave your machine" becomes "your files are stored where you keep them; what Claude reads and what you tell it pass through Claude, and cloud sessions work on fetched copies".
- **A template pack is executable content.** Rendering is sandboxed (§5.3), and packs should still come only from people the user trusts.
- **What the platform keeps.** "Passes through Claude" understates it. Conversations, projects and cloud sessions are stored in the account, retention differs by plan, and consumer plans may be used for training depending on a setting. The security page will state these facts with dates and recommend a commercial plan for client matters. [L, report 17 §4]
- **Whose precedent is it?** At intake the author confirms they may reuse the source, under the engagement terms or with consent. The docs recommend a firm form first, an anonymised precedent second, a client's executed agreement last. [report 17]
- **Deleting.** `purge` removes a job folder or an authoring workspace, and is offered when authoring ends. Copies held by the platform are deleted through the account.

## 5.10 Documentation and positioning

| Today | v4 |
| --- | --- |
| "Document assembly tool for Claude Cowork" | "…for Claude", with Claude Code as the local option |
| "Download a zip and open the folder" | "Install once, share templates forever" |
| "Add `{{ placeholders }}` … that's a working template" | Still true, and now one of two paths: "or give CoQuill a precedent you are entitled to reuse" |
| "The template author controls the structure, the AI collects the values" | "The author approves the structure; code checks it; the AI collects the values" |
| "Hallucination is largely prevented by design" | Scoped to generation; a new section on author-time inference |
| "The renderer refuses to deliver" | Now true |
| "Built-in audit trail" | "A record of every value and where it came from" |
| "Never modify template files" | "Never modify your sources or an approved template without your say-so" |
| Changelog at v0.2.1; versions v2 / v3-cicero / "2" | One scheme |
| A long, candid Limitations page | Kept, extended |

A new feature-tour page, "Bring your precedent", becomes the lead.

## 5.11 What the platform's newer primitives are used for

The owner asked whether shifts such as a persistent folder change how a tool like this should be built. They do, with one caveat about the folder. The full table is in the companion, part 2. The folder layout itself is in the Architecture tab, §5.3.

| Primitive | v4's use | Status |
| --- | --- | --- |
| A project with a connected folder | Library browsing, automatic resume, a home for authoring workspaces. An accelerator, not a requirement: it exists only while the desktop app is open, and whether a script in a cloud session can write to it is open | Used where present [O, check 4] |
| The job file (§5.3) | The only state format. Works with or without a folder | Relied on |
| `${CLAUDE_SKILL_DIR}` | Locating the engine. Claude Code and Cowork substitute it; chat uses the path relative to `SKILL.md` | Relied on |
| Marketplaces, organisation sync | Distribution | Relied on |
| Plugin evaluation command; Agent SDK | Testing | Relied on for release |
| Question cards | Closed questions only | Accelerator |
| Subagents, workflow scripts, scheduled tasks | A reviewer agent in authoring; linting or testing a whole library; batch runs. None can ask the user anything, so none runs the interview or a gate | The reviewer agent and the library script ship in 4.0 (AUT-12); scheduled tasks later |
| Hooks | Tests only, and then in a separate test-only plugin | Not used at run time: chat ignores them |
| Memory; plugin data directories | Nothing that must be exact | Deliberately not used |
