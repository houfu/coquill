# Background: March 2026 versus November 2026

Section 3 of the PRD, moved here unchanged on 2026-11-29. This tab is research into what changed on the platform and around it. Where it differs from the Architecture tab, the Architecture tab governs.

## 3. March 2026 versus November 2026

### 3.1 Five shifts that reshape the project

1. **Skills and plugins became account objects.** The Claude apps load what is enabled on the user's account under Customize. No documented route loads a connected folder's `.claude/skills`, and user reports say it does not happen. Issue #17 is almost certainly correct, and the zip-as-project install should be treated as dead. [V: A5, A7; L: A16; check 8]
2. **Cowork moved to the cloud and is merging with chat.** Since 2026-10-06 new tasks on Pro, Max and Ultra run in a temporary environment on Anthropic's servers and fetch copies of files from connected folders. Team defaults to cloud. Enterprise used a local VM by default, but its unified experience, on by default since 2026-11-16 according to the Enterprise admin article, runs in the cloud as well [L: reported by the evaluation, not re-read]. Chat and Cowork are merging into one experience: it is rolling out on individual plans now, becomes the default for Team on 2026-12-01, and Team's separate Cowork experience is retired on 2027-02-01. [V: A1, A3, A4]
3. **The platform now says how to do what CoQuill improvised.** Bundled-script paths, hidden helper skills, persistent plugin data, version semantics, marketplaces without a build step and directory submission are all documented. [V: C1, C2, A14]
4. **Skills can be tested.** `claude plugin eval`, the skill-creator evaluation loop and a hook that answers questions from a fixture did not exist in March. [V: C4, C6]
5. **Agents got much better at long, self-verifying mechanical work, and are still weak at judgement and at editing Word files safely.** That is exactly the profile of draft-to-template conversion. [§3.4]

### 3.2 What changed, and what follows

The full comparison tables, with sources, are in the companion (part 0). The rows that shape the design:

| Topic | March 2026 | November 2026 | What follows for CoQuill |
| --- | --- | --- | --- |
| Where skills come from | A folder opened as a project, an undocumented route | The user's account: a directory, a marketplace added by `owner/repo`, an upload, organisation sync | One marketplace install. The zip-as-project route is dead |
| Where code runs | A VM on the user's computer | Anthropic's cloud for most plans, working on fetched copies of files | State must survive with no persistent machine and, for web and phone users, no folder |
| Surface | A desktop tab in research preview | Desktop, web and mobile, merging with chat | Write for "Claude", not "the Cowork tab" |
| Paths to bundled scripts | Improvised through an environment variable | A documented placeholder, `${CLAUDE_SKILL_DIR}` | Scripts live in the skill folder |
| Plugin components | Skills, agents, hooks, MCP servers | Many more. Only skills with bundled scripts work in chat, Cowork and Claude Code alike; a `bin/` folder blocks installation in the apps; a local MCP server does not load in cloud sessions | Skills plus scripts are the portable core |
| Versions and releases | Ad hoc | Documented: a pinned version holds users until it changes; a marketplace needs no build step; a public directory scans every version | One version string, one source folder, CI validation |
| Testing | Structural validation only | An evaluation command with a with-and-without baseline; a hook or the Agent SDK can answer question cards | A real test pyramid (§5.7) |
| Packages | Unknown | Installs allowed on individual plans, off for new Enterprise organisations | Vendor what can be vendored (§5.6) |
| Asking the user | "Interactive options" | Question cards: one to four questions, two to four options each, free text; no typed fields; unavailable to subagents | Cards for closed questions, conversation for the rest |
| Persistence | None between sessions | Projects, memory, scheduled tasks; a connected folder only while the desktop app is open | The job file (§5.3) |
| Word tooling | Built-in docx and pdf skills | The same skills, now open-licensed, with run-merging and tracked-change tooling | Patterns to reuse; a route to redlines |
| Legal ecosystem | — | Anthropic's legal plugins, which draft generatively and have no assembly engine | CoQuill can be the deterministic layer they lack |

The March workarounds in the repo (two release channels, path guessing, helper skills, a regex analyzer, state held in the model's context) each map to one of these rows. Their one-by-one disposition is in the companion. Sections 3.5 to 3.8 give the detail the brief asked for: skill and plugin development, release practice, the two workflows, and what the coding advances change.

### 3.3 Asking the user: prior art for the interview

Every host's question tool has the same shape: a few multiple-choice questions with free text, no typed fields and no repeating items (table in the companion). Typed forms exist only through an MCP server or a web page. Older systems solved interview design long ago. The patterns worth taking [report 08 §A2–A3]:

- **docassemble:** ask only what is still undefined; invalidate dependants when an answer changes; review screens with edit links; saved, resumable sessions.
- **`claude-for-legal` cold-start interviews:** state on disk, `[PENDING]` markers, pause and resume, never re-ask, ask for a document before asking for typing, at most two or three questions a turn, "never write with silent gaps".
- **Rasa's CALM architecture** is the closest published match to this design. Business logic runs as deterministic flows, and the language model only emits commands such as "set slot" or "cancel flow". It ships default repair patterns for corrections, digressions, cancellations, skipped questions and requests to clarify. [V, report 12]
- **Dialogue systems generally:** a rule-based manager decides *what* is still needed; the language model decides *how* to ask and parses the reply. No study measures this hybrid for document assembly specifically. [L]

### 3.4 Other hosts, the market, and what agents can do

The full survey is in `v4-research/companion.md`, part 1. What matters for the design:

**Other hosts.** Every host the owner named reads `SKILL.md` skill folders. They differ in everything around the skill: how it is installed, whether bundled Python runs, the network, and how the user is asked a question.

- **Microsoft Copilot Cowork** is a Microsoft 365 Copilot product built on the technology behind Claude Cowork (announced 2026-03-09, generally available 2026-06-16). It converts Claude plugins, dropping commands, agents and hooks, and works only on OneDrive and SharePoint files. How it runs bundled Python is undocumented. [O]
- **OpenAI Codex** reads skill folders and Claude marketplace files. Its network is off by default and its skill folder is read-only. **ChatGPT Work** is OpenAI's agent for documents; whether it runs skill scripts is undocumented.
- **Nothing found in Codex or Copilot Cowork changes the design of either workflow.** They matter as places the skill might run later (§5.8), not as sources of technique.

**The market.** In 2026 draft-to-template tools converged on one pattern: AI proposes fields and logic, a human reviews in Word before the template is marked ready, and a deterministic engine fills it. No hosted product was found that delivers the templating pass as a redline in the lawyer's own file, or that serves small teams with executed-versions-to-template. The second round reported two public skills that already convert filled Word documents into templates; a search by the coordinator did not confirm them. CoQuill's claim should be the narrow one: a conversational interview, portable Jinja in the author's own file, a proof that nothing changed outside the accepted plan, and published kill criteria.

**What agents can do.** Independent benchmarks agree on a profile: long, self-verifying mechanical work is now reliable; judgement about quality that is hard to verify, and safe editing of Word files, are not. In one Word-editing benchmark the best agent passed 62.9% of descriptive edits and 40.7% of inferential ones.

**Two spikes run for this review** (details in the companion, appendix D):

- **Spike 1.** A blind agent turned two executed consulting agreements into a template that reproduced both byte-for-byte. It found 23 of the 24 inputs in the real template. It modelled the payment clause as yes/no where the real template has three branches, because neither test draft exercised the cheque branch. That was partly an accident of the test data, and it exposed a real defect in the old example: its config offered `cheque` while its template tested for `check`.
- **Spike 2.** A second blind agent delivered a templating pass as tracked changes in a Word file, entirely by code, and proved by reverting them that nothing else had changed. Its own verifier caught 8 of 8 planted defects; Anthropic's docx validator caught 2. Rendering an unaccepted redline leaks the source client's details.
- **What neither showed.** Both used two machine-filled executed versions, which is the input this plan now schedules last. Neither tested a bracketed form or a single precedent, and nothing was opened in Microsoft Word.

The conclusion for design: let the agent own mechanical work it can prove, put deterministic code under anything that touches Word XML, and put the author in front of every decision about what is variable or optional.

### 3.5 Skill and plugin development, March versus now, in detail

This is the comparison the brief asked for first. The matching table for the Claude apps is in the companion, part 0.

| Topic | March 2026 | November 2026 | Consequence for CoQuill |
| --- | --- | --- | --- |
| Skill listing | Each description cut at about 250 characters | 1,536 characters shared by `description` and `when_to_use` (raised 2026-04-13); 1,024 under the open spec and on upload [V: C3] | The 426-character orchestrator description now fits whole |
| Frontmatter | `name`, `description`, `argument-hint`, `disable-model-invocation`, `user-invocable`, `allowed-tools`, `model`, `context`, `agent`, `hooks` | Adds `when_to_use`, `arguments`, `disallowed-tools`, `effort`, `background`, `paths`, `shell`. Only six fields are accepted by claude.ai upload and the spec [V: C1, C5] | Keep shipped frontmatter to the portable six. `user-invocable: false` existed in March and was never used |
| Paths to bundled files | `${CLAUDE_PLUGIN_ROOT}` documented for hooks and MCP; `${CLAUDE_SKILL_DIR}` had just landed (2026-03-04) | `${CLAUDE_SKILL_DIR}` is a text placeholder replaced when the skill loads, explicitly "not an environment variable". `${CLAUDE_PLUGIN_ROOT}` is substituted in skill text the same way and exported only to hook and MCP processes. `${CLAUDE_PLUGIN_DATA}` (2026-03-17) persists across updates in Claude Code [V: A9, C2] | Scripts live inside the skill folder and are referenced by placeholder plus a path that also reads correctly relative to `SKILL.md` |
| Skill lifetime in a session | Undocumented | The skill text enters once and is never re-read; after compaction only its first 5,000 tokens are re-attached [V: C1] | Critical rules first; interview state must live on disk |
| Composition | Skill tool and `context: fork` existed; subagents could not find plugin skills until May | Forks run in the background by default (2026-07-22). `AskUserQuestion` is unavailable in subagents [V: C1, C6] | The interview stays in the main conversation. Only self-contained steps may fork |
| Plugin components | Skills, agents, hooks, MCP, LSP | Adds `bin/` (April), `userConfig`, monitors, workflows (2026-05-28), plugin dependencies, `engines` [V: C2] | Avoid `bin/` and plugin dependencies; both are Claude Code-only (§3.2) |
| Marketplaces | `github`, `url`, `git-subdir`, `npm` sources and `strict: false` already existed | Adds `archive` and `command` sources, renames, `claude plugin tag`. Version resolution is documented: a pinned `version` holds users until the string changes [V: C2] | One repository can be the marketplace and hold the plugin's only source, with no build step. The committed, CI-synced `plugin/` copy was never necessary |
| Validation and tests | `claude plugin validate` gained frontmatter checks on 2026-03-16 | `claude plugin eval` (2026-09-11) with a with-and-without-plugin baseline; skill-creator's evaluation loop and description optimiser; `/skill-doctor` [V: C4] | A real test pyramid is possible (§5.7) |
| Python in skills | Ad hoc | Agent Skills guidance: inline script metadata (PEP 723) with `uv run`. Claude Code guidance: install from a hook into `${CLAUDE_PLUGIN_DATA}` [V: C5, C2] | Neither covers a cloud session with egress off; see §5.6 |
| Workflows | Did not exist | Deterministic multi-agent scripts (2026-05-28); plugins can ship them; no mid-run user input. The Cowork changelog mentions dynamic workflows; whether a plugin can ship one there is undocumented [V: C7; O] | Useful for batch generation and regression runs. Not for the interview |

### 3.6 Release practice, March versus now

| Aspect | March 2026, in this repo | Documented practice now | v4 |
| --- | --- | --- | --- |
| Version | Codename tags (`v3-cicero`); `plugin.json` frozen at `"2"` | Resolved from `plugin.json`, then the marketplace entry, then the commit. A set version holds users on their cached copy until the string changes. `claude plugin tag` validates and creates a `name--vX.Y.Z` tag [C2] | One semantic version in `plugin.json`, raised on every release |
| Build step | CI copies skills into `plugin/` and commits the copy back to `main` from a tag | None needed. A marketplace serves a source folder directly, and did in March too | The plugin subfolder is the source |
| Gate before release | None. No test runs in CI | `claude plugin validate --strict`; the open spec's validator; `claude plugin eval` with a pass threshold and CI exit codes [C4] | Three CI tiers (§5.7) |
| Channels | A zip on GitHub Releases; a self-hosted marketplace | User-added marketplaces; organisation sync with "Installed by default" or "Required"; a public directory that scans every version; upload of a zip; stable and preview channels as two marketplace entries [A14, C2] | Marketplace and upload zip from 3.5; the directory in 4.2 |
| How updates reach users | Unknown; in effect they did not | Auto-update is on for official marketplaces and off for others unless the user turns it on; the apps offer "Check for updates" and "Sync automatically" per marketplace [C2, A14] | Release notes ask users to refresh once; firms use organisation sync |
| Changelog and notes | Docs changelog stopped at v0.2.1 | No official format. The directory asks for a README that says what the plugin does, and a licence | `CHANGELOG.md` |
| Rollback | None | Never reuse a version string; republish | §5.6 |

### 3.7 The two workflows, March versus now

|  | March 2026: the repo and the market | Available now | What v4 does with it |
| --- | --- | --- | --- |
| **Template development** |  |  |  |
| Writing a template | Jinja typed by hand into Word; Word silently damages tags (issue #16). No tool in the repo creates a template | Agents can edit a Word file's XML by code and prove the result by running it (two spikes, §3.4). The first-party docx skill ships run-merging, tracked-change and comment tooling. Commercial tools ship AI template builders with a human review state | A staged workflow in which code tags and proves and the author decides (§5.4) |
| Reading a template | A regex scan that drops what it does not recognise | The rendering library's own pre-processing and syntax tree, which were available in March and unused | ENG-1, ENG-2 |
| Reviewing a template | Nothing | A redline in the author's own file; validators; a plan-aware check | Gates 1 and 2, the invariant check, round trip |
| Testing a template | Nothing per template | Answer sets with golden outputs; the plugin evaluation command; scheduled or workflow runs over a library | Tests inside each pack |
| Sharing templates | Zip the whole tool | Account-level plugins, organisation sync, projects | Packs as folders; a frozen pack for firms (§5.6) |
| **Contract generation** |  |  |  |
| Who runs the interview | The model plans, asks, evaluates every condition and remembers every answer | Documented question cards; documented rules for what survives context compaction; established prior art for code-directed, model-phrased interviews (§3.3) | The engine protocol (§5.2) |
| Where it runs | A VM on the user's desktop | Cloud sessions, the web and phones, often with no folder | The job file (§5.3) |
| Rendering | Lenient: blanks and corrupted values pass | The libraries are unchanged. What changed is that the failure modes are now known and tested | Strict, sandboxed rendering (ENG-3) |
| The record | A log re-typed by the model at the end | Nothing new from the platform | A record written by code (GEN-6) |
| Review of the draft | Nothing | Tracked-change review in Word through first-party tools; professional guidance that asks for a named reviewer | Sign-off and a draft marker (§5.5) |
| Testing the interview | An external benchmark, two of six cases run | The evaluation command for single turns; the Agent SDK for scripted and simulated users | Test layers 3, 5 and 6 (§5.7) |

### 3.8 What the coding advances in Cowork, Code, Codex and Copilot Cowork change

The brief asked what follows from the advance in these tools' coding ability. Four things do, and they differ between the two workflows. [report 05 §2, §6]

**1. Agents can now be handed "make it pass" work.** Claude Code and Codex both run long loops of writing, running and repairing code, both spawn subagents, and both offer cloud runs. That is why template development can end in a proof instead of an inspection: tag by code, render every precedent, compare, repeat. Spike 1 reached byte-exact output this way with no human. It is also why v4 is buildable by one maintainer: the engine has a test corpus as its oracle.

**2. They still edit Word badly by hand, on every vendor's model.** In the one independent Word-editing benchmark found, Claude Code passed 60% of tasks on average and Codex 42%, against a human baseline of 43%. Both failed most often by editing XML directly or by changing things they were not asked to change. So v4 lets no model edit a precedent's XML. The model proposes spans; deterministic code inserts the tags and checks that nothing else moved. The rule would hold on Codex or Copilot exactly as on Claude.

**3. Their judgement is the weak point, so the author keeps the decisions.** The same sources find agents worse than experts where quality is hard to verify. Deciding what is variable, what is optional and what was a one-off concession is exactly that. Hence two human gates, and no one-shot "make me a template".

**4. For generation, capability matters less than the host.** The interview is a conversation plus deterministic code, and it worked in March. What differs between hosts is plumbing, and each difference shaped a requirement:

| Host fact | Consequence in v4 |
| --- | --- |
| Codex's question tool works only in plan mode; Copilot's and Cursor's are reported as unreliable; Copilot Cowork's cards can be skipped | Plain conversation is the baseline; cards are an accelerator (GEN-3) |
| Codex runs with the network off and a read-only skill folder | Dependencies are vendored; caches are written beside the job file (PKG-3, ENG-8) |
| Copilot Cowork converts Claude plugins but drops commands, agents and hooks, and limits a skill to 20 companion files and 10 MB | Nothing at run time depends on commands, agents or hooks. The vendored engine will not fit that limit as designed, so Copilot Cowork stays untested [O, check 15] |
| Copilot Cowork works only on OneDrive and SharePoint files, and edits Office files in place with version history | No local folder is assumed (the job file). For a firm on Microsoft 365 it is a natural place to review a redline later. It is not a place the engine can run today |
| Codex and the Copilot cloud agent run unattended in the cloud, installing dependencies in a set-up phase | `fill` and `test` are non-interactive, so a template library kept in git can be regression-tested on every push from any of these hosts |
| Codex and Copilot CLI read Claude marketplace files and skill folders | A spec-conformant, self-contained skill folder gives second-tier support at low cost (§5.8, PKG-10) |

One more consequence follows from moving logic into code: a cheaper model can probably run the interview, because it no longer has to track conditions or remember answers. That is unmeasured.
