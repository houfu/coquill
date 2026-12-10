# Appendices

Appendices B, C and D of the PRD, moved here unchanged on 2026-11-29.

## Appendix B. Defects mapped to requirements

| Defect | Closed by |
| --- | --- |
| D1, D3, D16 | PKG-1 |
| D2 | PKG-4 |
| D4, D5, D6 | ENG-3, ENG-4 |
| D7, D8 | ENG-1, ENG-2 |
| D9 | ENG-9 |
| D10 | GEN-6 |
| D11 | ENG-14 |
| D12 | PKG-3 |
| D13 | ENG-8 |
| D14 | ENG-4, ENG-7, DOC-1 |
| D15 | DOC-1, PKG-4 |

## Appendix C. Open issues mapped to v4

| Issue | Resolution |
| --- | --- |
| #16 Word artefacts break the analyzer | ENG-1, ENG-2, then AUT-2's `adopt` path, which lints and repairs an existing tagged template |
| #17 Cowork may not load project skills | Confirmed. PKG-1, DOC-1; "install once, share templates forever" |
| #20 Legal QA checklist | §5.9 |

## Appendix D. Evidence, method and evaluation

The sources, both spikes, the method and the list of what the second research round changed are in `v4-research/companion.md`. In brief: the brief capped the work at ten Opus and Sonnet agents, and the first round used exactly ten. A second round of seven ran afterwards only because the owner asked for one during the session. An agent on a stronger model then evaluated the result. The coordinator re-read five platform claims at source, scored both spikes against held-out answer keys, re-ran three second-round findings, and checked the evaluator's corrections against the repo before applying them.

**What the evaluation found, and what was done** (`v4-research/reports/11_prd_evaluation.md`):

| Finding | Response in this draft |
| --- | --- |
| 4.0 was over-scoped for one maintainer | Re-cut into four releases; since replaced by one 4.0 built in stages (decision 2) |
| The storage design was undecided | One job file is the only state format; the folder is an accelerator (§5.3, §5.5) |
| The spikes tested the input type scheduled last | Said so (§3.4); an authoring trial defined; the limit of single-precedent proof stated (§5.4a) |
| "Code enforces that no operative text is invented" overstated the mechanism | Reworded; the plan records who wrote any added wording (§5.4) |
| Targets and kill criteria had no instrument or no number | Targets given an instrument (§5.2a); decisions 13 to 15 added |
| The reason for one skill was uncited | Marked as inference; check 14 added |
| About ten platform statements were firmer than their sources | Corrected here or noted at the head of the companion |
| Alternatives lacked the strongest case against, a checkpointed engine and an own renderer | Added (§7.2, §7.3) |
| Thin on release practice, on Codex and Copilot Cowork, and on the direct answer to the owner's question | Added: §3.5 to §3.8 (the detailed comparison, release practice, the two workflows, and what the coding advances change), §5.6, §1 |
| A legal-first default on a general tool | Draft naming is keyed to packs that require review (§5.5) |
| Too long | Draft 2 was about 20,800 words; the survey, the evidence and the method moved to the companion |

Not adopted: removing every [V] and [L] label from this document, and moving authoring into a separate specification.

**Known limits.** No live session of the Claude apps was run, so everything marked [O] is unverified. Both spikes used machine-filled documents, and nothing was opened in Microsoft Word. Vendor claims about competitors were not tested. Platform pages change monthly.
