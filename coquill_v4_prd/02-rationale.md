# Rationale

Why v4 is shaped the way the Architecture tab describes: what v3 did, the reasons for each choice, and worked examples. Headings carry the section of the Architecture tab they support. Where this tab and the Architecture tab differ, the Architecture tab governs.

## About this document and its evidence

**Version:** draft 3 (after a second research round and an independent evaluation). **Status:** draft; the owner's decisions were settled on 30 November 2026 (§9.1). **Extends:** `coquill_v2_spec.md`, `coquill_plugin_spec.md`, `coquill_monorepo_spec.md`. **Baseline:** `main` at `62e2070` (2026-03-21); last release `v3-cicero` (2026-03-11).

This document inventories the repo, compares the platform in March and November 2026, proposes v4 and records the alternatives weighed. The landscape survey, the evidence and the method are in `v4-research/companion.md`.

**Evidence labels used throughout**

| Label | Meaning |
| --- | --- |
| **[V]** | Verified in this review: a primary source was read, or code was run |
| **[L]** | Likely: secondary source, or inference from verified facts |
| **[O]** | Open: must be checked in the product before building on it (collected in §9.2) |

Sources are cited as `[A1]`, `[C3]` and so on and listed in `v4-research/companion.md` in the repository, which also holds the full landscape survey, both spikes and the method. "Report 01" to "report 18" are the research reports in `v4-research/reports/`. Labels on platform facts were applied by different agents and unevenly: read [V] there as "an agent read the page".

`v4-research/` is untracked (about 4 MB). Its reports contain local paths and the names of other projects on the machine, so for a public repository add it to `.gitignore`, or scrub it before committing.

## §1 What was found

- **Generation fails silently on real input.** A party name containing `&` loses the ampersand, a missing answer becomes a blank, and both pass validation (§2.4).
- **The shipped plugin is incomplete and pinned to an old version**, and the headline install route (unzip, open as a Cowork project) no longer works on the platform (§2.4, §3.1).
- **CoQuill has never generated templates from drafts.** That workflow is new in v4 (§2.5).
- **The platform moved.** Skills now load from the user's account, execution moved to the cloud, and Cowork is merging with chat. Most of what CoQuill improvised in March is now documented practice, and skills can be tested (§3).
- **Draft-to-template conversion is mechanically achievable today; the hard part is judgement** (§3.4).

**What generation saves to guide the interviewer today.** Less than it seems. v3 saves a manifest beside the template: the variables and their types, plus questions only where a `config.yaml` supplies them. The plan of questions is never saved. The model re-drafts it every session, evaluates every condition itself, and at the end writes the values file and the interview log by hand (§2.2).

## §4 Users, and why each goal now

### §4.1 Users

| Persona | Who | New in v4? |
| --- | --- | --- |
| **Template author** | A lawyer, legal engineer or knowledge manager who owns precedents and decides what a template says | Named for the first time. The docs call this person "author", "developer" and "template developer" interchangeably |
| **Document preparer** | Answers the interview and reviews the draft. In a small team, often the same person | No |
| **Firm administrator** | Installs and governs plugins for a group | Yes: the platform now supports this role |
| **Maintainer** | One person | No |

### §4.2 Why each goal now

| # | Goal | Why now |
| --- | --- | --- |
| G1 | **No silent wrong output.** A generated document is either complete and faithful to the answers, or the engine refuses and says why | D4–D7 make the current safety claims untrue |
| G2 | **Templates from drafts, with the author in control.** CoQuill turns a precedent into a tested template; the author approves every decision about what varies | The headline of v4; a gap no incumbent fills for small teams (§3.4) |
| G3 | **Put each piece of work in its right home**: code, author time, or interview time. The interviewer loads and does only what a language model is needed for | Owner's steer. Today the model re-plans, re-validates and re-serialises on every run (§2.2) |
| G4 | **One install that works where users are**, and that a firm can roll out | The old install route is dead (§3.1) |
| G5 | **Keep the philosophy** in §2.6 | It is the product |
| G6 | **Testable by one maintainer without a person in the loop** | Tools exist now (§3.2) |

## §5.1 Why one engine and one skill

In v3 a coordinating skill held all of that in the model's context and called three sub-skills by name. A coordinating agent would not serve, because a subagent cannot ask the user a question and chat has no agents (§5.4).

There is one skill because in chat a skill's folder is copied into the sandbox, so two skills probably could not share an engine [L; check 14], and duplicated scripts are how D1 happened. Authoring guidance sits in a reference file loaded only when needed.

**Two things to watch with one skill.** [raised by the owner in review]

- **Which person is this?** One skill serves an author changing a template and a user filling one, and a solo lawyer is both in one sitting. The engine should hold the answer, not the model. Authoring commands act on a pack and its plan; interview commands act on a job; neither accepts the other's identifier; and every engine response names its workflow. A change of workflow is said aloud and needs a yes, because an authoring change alters every future document and an answer alters one. Rule 11 (§5.2) already sends requests to change wording to the author. Where the user is the author, the interviewer offers to switch and never edits in place. A switch in the middle of an interview joins the scripted-user tests.
- **How heavy is it?** In context, `SKILL.md` stays within T1 and points to `references/authoring.md` only on an authoring request. That file needs its own token budget, and a test that a generation session never reads it. Neither exists yet. On disk, the build packs the engine, authoring code included, into one archive, so the skill stays within Copilot Cowork's 20-file limit (§9.1, decision 16).

If either proves hard to hold, the alternative is two skills over one engine (§7.3). Check 14 decides whether that is possible.

## §5.2 What moves out of the model

The allocation table of the Architecture tab, with what v3 does today beside each row:

| Work | Today | v4 home |
| --- | --- | --- |
| Find the template | Model lists folders and guesses | **Code** ranks candidates. **Interviewer** confirms with the user unless the match is exact |
| Read the template's structure | Regex, plus five checks done by the model | **Code**, from the syntax tree, every run, cached by content hash |
| Types, choice lists, gates, loops | Name suffixes and `config.yaml` | **Code** infers from how the template uses each variable. **Author** may override |
| Grouping and order | Model re-plans every session | **Author** (overlay). **Code** falls back to document order under headings |
| Question wording, help, examples | Model drafts every session unless the config supplies them | **Author**, reviewed once. **Code** falls back to "What is the {label}?". **Interviewer** may rephrase for flow |
| Understanding the user; mapping words to fields; reading pasted documents and images | Model | **Interviewer**. This is the irreducible job |
| Relative or ambiguous values ("next Friday", "same address as the client") | Model | **Interviewer** proposes a value. **Code** normalises and may answer "needs confirming" |
| Type checks and normalisation | Model ("looks like a date") | **Code** |
| Deciding which branch applies | Model | **Code**, with the same expression the renderer evaluates, so the two cannot disagree |
| Collecting list items | Model holds the list in its head | **Code** holds items and enforces minimums. **Interviewer** elicits them |
| Cross-field rules | Model interprets a rule string | **Code** evaluates. **Author** writes the rules |
| Remembering answers | Model's context | **Code**: the job file, updated on every answer |
| Consequences of changing an answer | Model | **Code** reports what opened, closed or was invalidated |
| Confirmation table | Model composes it | **Code** generates it with a source flag per value. **Interviewer** relays it |
| Values file for rendering; job name | Model writes JSON by hand and picks a name | **Eliminated.** Code reads its own state; the name comes from an overlay pattern |
| Rendering and output checks | Code, lenient | **Code**, strict: escapes values, refuses on gaps. A model may read the seams afterwards, as advice only (§5.5) |
| PDF | Code, plus a model fallback chosen by sniffing the host | **Code** checks capability. **Interviewer** offers the built-in PDF skill only if code reports failure |
| Transcript and record | Model re-serialises the conversation at the end | **Code**, from its own event log |
| Clarifying, explaining, tone, staying on the right side of legal advice | Model | **Interviewer** |
| Linting a template | Nothing | **Code** finds. **Author** resolves |
| Comparing precedents, inserting tags, proving a round trip, regression tests | Nothing | **Code** does the mechanics. At author time the model proposes and the author decides |
| Deciding what is variable, optional or a one-off | — | **Author**, on the model's proposal with evidence |

Today the standing load is roughly 6,000 tokens for a simple template and 7,000 with conditions or loops, by a rough count.

The state line is what keeps the worry of §7.2 a matter of experience and not of architecture. The architecture fixes only two things: a value must fit a field the template has, and the engine knows only what the interviewer passes to it (T7). Order, phrasing, sources and changes of mind stay with the model.

## §5.3 Why the engine reads and renders this way

- **Reading templates.** This closes most of issue #16 and removes the single-level, no-`elif`, no-filter restrictions, which were limits of the regex analyzer and never of the renderer. [V, report 06 §0.3]
- **Template language.** Supporting `elif` and nesting requires the interview structure to be a tree, so the flat v2 manifest is retired.
- **Sandboxed rendering.** A template is code. Under the rendering library's default settings a tag can reach Python's internals. In a Word file with footnotes and more than one section, the library also renders the footnotes a second time after substitution, so an *answer* containing tag syntax is evaluated as well. Both were reproduced. [V, report 13 §1; the first re-run by the coordinator]
- **Structural checks on output.** The renderer can produce files that are valid XML and that Word may still treat as corrupt. The first-party validator passes the first two. [V, report 13 §3]
- **Metadata.** All of them pass unchanged into every generated document. [V, report 13 §4]

**A cold call is cheap.** Because the engine starts cold on every call (§5.1), its start-up cost matters. It is about 80 ms on a laptop with the libraries imported and the bundled Word example opened, of which reading and rewriting the job file is about 3 ms. [V, measured 2026-11-29; not measured in a cloud sandbox]

## §5.4 The authoring workflow as a story, and the evidence behind its rules

**The same workflow as a story.** The names are invented. The story uses two signed agreements, the precedent input of authoring; a bracketed form takes the same path with fewer questions. The stage table in the Architecture tab is the reference.

Mei is a solo lawyer. Last year she drafted two consulting agreements, one for Harbour Analytics and one for Tern Design. She wants a template, so she gives CoQuill both files.

*Intake (S0).* The model tells her what will happen, reminds her that the files hold client information, and asks which agreement is the base. She picks Harbour's and confirms she may reuse both. Code copies the files, fingerprints them and looks for anything it must refuse, such as unresolved tracked changes. It finds nothing.

*Extract and propose (S1, S2).* Nobody asks Mei anything yet. Code breaks both agreements into numbered paragraphs, lines them up and marks every place they differ. The model reads each difference and writes a row: what it thinks this is, the evidence, and a name. The client's name, the fee and the start date are plainly variables. Three differences are harder. Harbour pays by bank transfer and Tern by cheque. Harbour's agreement has an expenses clause and Tern's has none. Tern's has a subcontracting clause and Harbour's has none. The model does not guess what these mean. Each starts as *unknown*.

*Decide (S3, Gate 1).* The model shows Mei the table and asks about the open rows. "The subcontracting clause is in one agreement only. Is it an option you offer, or something Tern negotiated?" Tern negotiated it, she says, and she would not offer it again. It becomes a one-off and stays out. Payment method and the expenses clause are choices she does offer, so they become options. She renames `fee` to `monthly_fee` and accepts the rest. Code will not go on while any row is still unknown, any name clashes, or any option lacks wording for one of its branches.

*Tag (S4).* Code, not the model, copies Harbour's agreement and puts the tags in. Then it checks its own work: with the tags stripped out again, the text must equal the original, apart from what the plan said to change. The model never touches the Word file.

*Enrich (S5).* The model drafts what a future user will be asked: the questions, the help text, the labels for the two payment choices, a rule that the end date follows the start date. Mei rewrites two questions and approves. Code compiles everything and stops on any error.

*Prove (S6).* The model writes down the answers that would recreate each original. Code fills the template with Harbour's answers and compares the result with Harbour's signed agreement, text and formatting. Then it does the same for Tern's, where the only difference is the subcontracting clause the plan left out. Neither original shows cheque payment together with an expenses clause, so code renders that combination too, and Mei reads it herself.

*Freeze (S7, Gate 2).* The model sums up what was built. Had it suggested any wording, Mei would be shown it again here; it suggested none. She signs off. Code records her name, the version and a fingerprint of the template, writes test cases with made-up answers, and strips the file's hidden metadata so that neither client's name leaves her workspace. The template is marked ready.

The three roles never swap. The model suggests and phrases. Mei decides. Code is the only one that changes the file, and the only one that says the result is correct.

**Evidence behind the rules.**

- **Hard rule 2.** Spike 1 is the evidence: the real template had a cheque branch that neither test draft exercised (§3.4).
- **The redline.** Spike 2 showed that the same pass can also be delivered as tracked changes and comments in the author's own Word file, which is the clearest way to show a lawyer exactly which characters became tags.

## §5.5 A session as the engine sees it, and the reasons for sign-off and the advisory read

**A session, as the engine sees it.** The user's messages are on the left; each engine call is one line.

| User says | Interviewer does | Engine answers |
| --- | --- | --- |
| "NDA with Baker & Finch, Singapore law" | `find "NDA"`, then `start nda` with two values | Job created; 2 of 13 filled; next: purpose, effective date |
| "It's for a solar distribution JV, starting today, two years" | `set` with three values | Accepted. "Today" is 29 November 2026; term stored as 2 years. Next: confidentiality period, courts |
| "Five years. Actually make the term three" | `set` with two values | Accepted; term changed from 2 to 3 years. Nothing invalidated. Next: signatories |
| "Tan Wei Ling signs for us, I don't know theirs yet" | `set` with one value and one pending | One field pending; the confirmation table shows it. Rendering refused until it is filled, or a draft with a visible marker is requested |

**Why the file name and not a marker.** Issue #20, the legal hub's QA framework and professional guidance all ask for an in-document marker on legal drafts. The owner chose the file name only (§9.1, decision 5). The sign-off record carries the review status, so a copy separated from its file name no longer shows that it is a draft.

**Why the advisory read is narrow.** Much of this is cheaper to stop earlier: a cross-field rule, a lint for plain-text clause references, or a golden test in the pack. The model read is for what those miss.
