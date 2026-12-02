# Build plan

4.0 is built in three stages: build until the work needs a Word file only the owner can supply, finish testing with it, then package and release. Each stage ends with a recorded exit; requirement IDs refer to the Requirements and plan tab.

![4.0 build plan: three stages and one gate](build-plan-roadmap.png)

Stage 1 needs nothing from the owner. Stage 2 cannot start until the gate's Word files arrive.

## Stage 1: Build to the Word example

Everything that can be built and tested without a real Word file from the owner. Tests run on generated files, the probe corpus, spike 2's fixtures, the Bonterms Mutual NDA, and the development example: the consulting agreement from spike 1, a Word template with two executed drafts. The stage opens with the product checks that could change the design.

| Work | Covers | Done when |
| --- | --- | --- |
| Design-shaping checks | Checks 1, 3, 4, 5, 6, 7, 11 and 14 (§9.2). Check 2 is no longer needed, since docxtpl is vendored | Each has a recorded outcome; R1, R2 and R13 are settled. If check 1 fails, ENG-16 joins this stage |
| Repair the core | ENG-1 to ENG-4, ENG-8, ENG-9, ENG-14, ENG-15, ENG-17, ENG-20 (the adapter), GEN-6 | The probe corpus passes as regression tests; D4 to D11 and D13 closed |
| Protocol and job file | ENG-5 to ENG-7, ENG-10, ENG-12, ENG-13, ENG-19, ENG-21; GEN-1 to GEN-5, GEN-7 to GEN-11, GEN-13's review copy, GEN-14 to GEN-17 | Replay tests for every command; T2, T3 and T4a met |
| Authoring code | AUT-1 to AUT-9, AUT-11, AUT-12, AUT-14, AUT-16, ENG-18, and the redline code of AUT-13 | Spike 2's eight planted defects are caught; stages S0 to S7 run end to end on a generated form |
| Upgrade path | ENG-11 (`migrate`) and `adopt` for existing tagged templates | The spike 1 consulting agreement's config.yaml migrates and renders identically; adopt takes the Bonterms NDA to ready; a v3 Markdown or HTML pack is refused with a clear message |
| Model-free CI | PKG-5, test layers 1 to 3 only, with golden outputs for the consulting agreement and the Bonterms NDA; T1 counted on every pull request | Every pull request runs them |
| Built archive, proved early | PKG-11 and the R18 tests; check 15, run by the owner on a Microsoft 365 Copilot tenant | The built skill runs fill on the consulting agreement in a Claude cloud session, in Claude Code and in Copilot Cowork |

**Exit.** All model-free tests pass. What remains needs a Word file or a Word installation only the owner can supply.

## Gate: the owner's Word files

Stage 2 starts when the owner has supplied these. Items 1 and 3 block it; items 2 and 4 block only the kill-criteria run.

| # | The owner supplies | Used for |
| --- | --- | --- |
| 1 | More example agreements in Word, drawn up by the owner for building and testing. Between them they use an `elif`, a loop and a paragraph-level condition, and one is publishable with the plugin | PKG-6; the example packs and the evaluation suite of Stage 2 |
| 2 | Real precedents of your own, kept as hashes only (decision 11), including one saved from a document-management system | The private tier of the corpus; check 13's metadata census |
| 3 | Check 10, done in Microsoft Word: open spike 2's redline and the rendered probe files | Whether AUT-13 ships; R11 |
| 4 | The owner's own time as the second author on part of the corpus. The builder never acts as author | The miss rate and time budget of decisions 14 and 15 |

## Stage 2: Finish with testing

The owner's files turn the model-free build into a measured one. Test layers 5 and 6 run here, on the example pack and the corpus.

| Work | Covers | Done when |
| --- | --- | --- |
| Authoring trial | One public bracketed form and one precedent edited by the owner in Word | Refusal rate, miss rate and time recorded; the authoring scope of 4.0 confirmed or cut |
| Example pack | PKG-6, built from gate item 1 through authoring | Compiles with no lint error and generates every branch |
| Scripted-user driver and evaluation suite | Test layer 5, PKG-8, the ways-in cases of GEN-2, check 12 | T4b, T7 and T8 met |
| Persona harness | Test layer 6; check 9 sets the v3 baseline | T5 and T6 met; the March benchmarks re-measured (decision 8) |
| Kill-criteria run | AUT-10 and test layer 4 on at least twenty sources across three families and three jurisdictions | Within decisions 13 to 15, or authoring reduced to lint and tag-assist |
| Redline | AUT-13, decided by check 10 | Ships, or is cut from 4.0 |
| Model read of the review copy | GEN-13's catch rate and false-alarm rate on planted seam defects | Ships above its threshold, or is held back |

**Exit.** T1 to T8 met. The authoring scope of 4.0 is final.

## Stage 3: Package and release

The tested engine becomes the built skill, and every host claim is checked against that build, not the source tree.

| Work | Covers | Done when |
| --- | --- | --- |
| Built skill | PKG-1 to PKG-4; PKG-11 and the R18 tests re-run on the release build | The built skill has at most 20 companion files and 10 MB, and `claude plugin validate --strict` passes |
| Hosts | Check 8; check 15 and PKG-10 re-run on the release build; T9 | The bundled example renders on every host the docs claim |
| Docs | DOC-1, DOC-2 | Issue #17 closed; the limitations page names the three risks of §5.9 |
| Release | Version, changelog, tag, upload zip; the marketplace move for existing users | Installs from a marketplace in the Claude apps and Claude Code; someone other than the author generates from a shared pack unaided |

**Exit.** 4.0 is tagged and published. Directory submission (PKG-7) follows once 4.0 has settled in real use.

## Open questions

- [ ] Durations: none yet. Estimate after the design-shaping checks, when the size of Stage 1 is known.
- [ ] Whether a small Word example ships inside the skill, despite the directory's hold on binary files (§9.2); decided in Stage 3.
