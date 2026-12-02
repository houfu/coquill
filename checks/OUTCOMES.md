# Outcomes of the design-shaping checks

Written 2026-11-30. Owner run 1 (checks 1 and 11) added the same day. Owner run 2 (check 4) added 2026-12-01. Owner run 3 (check 5) owner run 4 (check 7 in Claude Code) and owner run 5 (check 4, app closed mid-run) added 2026-12-02.

**How to read this table.**

- **Status** is `not run`, `run locally` or `run by owner`.
- **Observed** holds only what a run actually showed. A `run locally` row starts "Local machine only" and says what the run does not show. A local run answers none of these checks.
- **Decision** stays blank until the owner has run the check in the real product.
- The last column is **not an outcome**. It is the best public evidence from research report 18 (and report 12 for check 7). Those are inferences from help pages, changelogs and third-party notes. Do not copy them into Observed.
- The full text of each local run is below the table. The owner's outcomes go in the Outcome blocks of `README.md`, and one line per check goes here.

| Check | Decides | Status | Observed | Date | Decision | What public evidence suggests (not an outcome) |
| --- | --- | --- | --- | --- | --- | --- |
| 1. Python libraries, `soffice`, Python version in a cloud session, installs on and off | R1. If `lxml` or `docx` is missing with installs off, ENG-16 (standard-library Word reader) joins Stage 1. Also the Python floor and PDF route (ENG-14) | run by owner (installs on only; 1A not run) | **Owner run 1 (cloud session, network reachable, so this is 1B):** Python 3.13.18 on Ubuntu 24.04.5; lxml 6.1.3, python-docx 1.2.0, Jinja2 3.1.6, PyYAML 6.0.3 present; docxtpl NOT IMPORTABLE; `soffice`, `libreoffice` and `pandoc` present. Nothing was installed in the session. No network or install setting could be found in the app (looked in Settings > Capabilities and in the session), so an installs-off run (1A) was not possible. Full block below. **Earlier local run:** Local machine only (a Mac, not a cloud session): `probe_env.py` ran to the end with no error. It showed Python 3.13.5, lxml 6.0.2, python-docx 1.2.0, docxtpl 0.20.2, Jinja2 3.1.6, PyYAML 6.0.3, pandoc present, `soffice` not found. This says nothing about the cloud image. The network line (`NOT REACHABLE`) comes from this sandbox's proxy, not from a cloud session. | 2026-11-30 | Pass, accepted by the owner without a 1A run. ENG-16 stays out of Stage 1. `docxtpl` is vendored in `vendor/`. Python floor for the cloud image: 3.13. PDF output through LibreOffice (ENG-14) is available. Caveat: lxml and python-docx with installs off is inferred (they came with the image, and nothing was installed), not observed. Rerun 1A if an installs-off setting turns up. | LIKELY from a 2025 third-party inventory and Anthropic's skill text: lxml, python-docx, Jinja2, PyYAML, LibreOffice and pandoc present; docxtpl absent; Python 3.11 or 3.12. Nothing official covers the apps' image with installs off (report 18, A8) |
| 3. Marketplace install; `${CLAUDE_SKILL_DIR}/scripts/x.py` runs; `vendor/` survives; how a relative source and the version are shown | PKG-1, PKG-3, section 5.6 layout, R18 | run locally; deferred to Stage 3 by owner (2026-12-02): needs a marketplace published on GitHub | Local machine only: `claude plugin validate --strict` passed on the marketplace and on both plugins (manifests are valid; the `--profile directory` check warns only that the plugins have no icon). `x.py` run straight from the source tree reported `vendor/` 5 of 5 files intact, executable bit kept, folder and `.pyz` imports worked. No install was made, so nothing here shows how any product copies the folder or shows the version. | 2026-11-30 | | LIKELY for relative sources (Anthropic's own marketplaces use them; one user report lists them as working). VERIFIED for update behaviour. `version` display unknown (report 18, check 3 row) |
| 4. Script can list a connected `templates/` of unopened files; script-written file reaches disk; app closed mid-run; time for 20 files; read back in a new session | R2; how the folder is used (M0 exit); no-folder mode | run by owner | **Owner run 2 (cloud session, folder connected with "Add Folder", mounted at `~/mnt/cq-check4`):** (a) `list` gave `templates_visible: YES`, `file_count: 20` with no file opened first. (b) `write` made `output/x/state.json`, which was on the owner's disk within a few seconds. (d) `readall` of the 20-file pack took a few seconds on screen (exact `seconds` line not kept). (c) One `tick`, then the desktop app was quit for about two minutes and reopened: the session was still there, and a second `tick` after reopening worked. `ticks.txt` on disk held both ticks, 121 seconds apart. A fresh cloud session with the same folder read back `state.json` and both ticks with `show`. **Owner run 5, (c) mid-run (2026-12-02, new `slow` mode, a line every 3 s):** the desktop app was quit about 12 s into a 90 s run. The run stopped at once (5 lines, nothing written while the app was closed). The session reported "Used your computer, 3 failed" and "your computer disconnected while `python3 folder_probe.py slow` was running"; it had retried by itself, and the retries started the script again from the beginning (runs of 27 s and 12 s, also cut off). No result block came back. Control, a new session with the app left open: `slow 60` finished, 21 of 21 lines written, no failures, all 21 on disk live. The session's root was `~/mnt/cq-check4` in every run. Full notes below. **Earlier local run:** Local machine only, on an ordinary folder with no cloud involved: `make_fixture.py` built 20 files (3.4 MB) and `folder_probe.py` list, write, tick, show and readall all worked. When run from a folder with no `templates/`, it reported `templates_visible: NO` as a result, not an error. This shows the scripts work, nothing about connected folders. | 2026-12-01 | Pass. The connected folder is usable in cloud sessions: the engine's own scripts can browse `templates/` and write job files that reach the disk and survive the app closing and a new session. No-folder mode stays a fallback, not the only cloud route. Closing the app mid-run kills the running script, and the session may retry it from the start on its own. So every engine command must be safe to run twice, and must write the job file whole (write a temporary file, then rename) so a cut-off run never leaves half a file. Resume reads the job file as it is. A 60 s command with the app open is fine. | VERIFIED that the desktop app must be open for a cloud session to reach a connected folder. Script-level listing and writing: undocumented. Report 18, A3 and A4 |
| 5. Question card: limits, what Skip returns | GEN-3; test layer 5; how the engine treats Skip | run by owner | **Owner run 3 (cloud session, desktop app):** (1) Four questions of four options showed as one card and worked. The tool returned `Your questions have been answered: "Which colour would you like?"="Red", ...` with each answer keyed by the question text as Claude reworded it ("Colour" became "Which colour would you like?"). (2) Five questions of six options: refused before any card showed, with `InputValidationError` `too_big`, `maximum: 4` on each question's `options` and on `questions`. So at most 4 questions per call and 4 options per question, enforced by the tool's schema. (3) Skip: the card showed "Skipped" and the tool returned only `The user did not answer the questions.` It names no question, and Claude said it cannot tell Skip from a dismissal or timeout. (4) Free text (the owner typed `15`): returned `The user answered: "Pick a number?"="15". Read the answers carefully ...`, the same `"question"="answer"` form as a picked option, with nothing marking it as free text. (5) Phone: the card showed with all options, Skip and free-text entry; using the buttons not confirmed. Not tested: fewer than 2 options; skipping one question of several. Full text below. | 2026-12-02 | Pass. Cards are used for closed questions of 2 to 4 options, at most 4 questions per card; more options go to plain chat or are split. The ruling that the card is offered for two to four options only is not contradicted (the upper bound is confirmed; the lower bound of 2 was not tested). Skip maps to "not answered yet", never to an answer, and covers the whole card. A free-text reply looks like an option, so the engine checks every reply against the option list itself. Answers are matched to questions by position, not by question text, because Claude rewords the questions. | The card is the tool `AskUserQuestion`: 1 to 4 questions, 2 to 4 options, free-text "Other" (VERIFIED tool, LIKELY limits). What Skip returns and how it shows on a phone: unknown (report 18, A5) |
| 6. Second plugin's skill passes its template path to CoQuill (frozen pack) | The frozen-pack pattern in section 5.6 | run locally; deferred to Stage 3 by owner (2026-12-02): needs a marketplace published on GitHub | Local machine only: `x.py --template` found the sample template (98 bytes, SHA-256 starting `551fa3eb`). Both plugins' manifests pass `claude plugin validate --strict`. No skill was invoked and no model ran, so how a skill hands over a path is untested. | 2026-11-30 | | VERIFIED premise: in chat only the invoked skill's folder is copied into the sandbox, so a template outside it is probably invisible. Whether two skill folders coexist: unknown (report 18, A10) |
| 7. Permission prompts per call form, by mode, before and after a saved rule, and after a plugin update | R13; target T9; whether a one-line form is needed beside the here-document | run by owner in Claude Code (phases 1 to 4); the apps half and phase 5 (plugin update) deferred to Stage 3 by owner (2026-12-02): they need a marketplace published on GitHub. Phases 1 to 4 in Claude Code need no plugin and stay in Stage 1 | **Owner run 4 (Claude Code 2.1.334 in a terminal, started in default mode with sandbox auto-allow off):** Phase 1, no matching rule: all 8 calls asked (an old `Bash(python:*)` rule did not match `python3 ...`). "Don't ask again" opens a rule box that suggests `python3 *` for both the one-line form (P5) and the here-document (P2). It does not say where the rule is saved; on disk it went into the main checkout's `.claude/settings.local.json`, not the worktree's. Phase 2a, suggested rule `python3 *` saved from P5: P1, P4, P8, P2, P3, P6, P7 none asked. Phase 2b, rule edited to `python3 checks/check7/eng.py *` (kept as typed, shown as `Bash(python3 checks/check7/eng.py *)`): P1, P4, P8, P2, P3, P6, P7 none asked, including both here-documents and both `--in` calls. Phase 3, suggested rule saved from P2 (here-document): P6, P5, P4, P3 none asked. Phase 4, no rules: default P5 Y, P2 Y; accept edits P5 Y, P2 Y; auto P5 N, P2 N; plan mode wrote a plan and ran neither. Bypass mode not offered, not tested. `Müller 東京`, `Baker & Finch` and the indented `END` line arrived intact, and `echo SHOULD-NOT-RUN` stayed a value. Full notes below. **Earlier local run:** Local machine only: `eng.py` made all five call forms in a row in a scratch folder (start; here-document; `--in` file; `--json` one line; status) with exit 0 and no error. `Müller 東京`, `Baker & Finch` and an indented `END` line arrived intact. No permission system was involved, so nothing was counted. | 2026-12-02 | Pass for Claude Code. One saved rule naming the engine covers every call form, here-documents included, so T9 (at most one prompt per interview once a rule exists) is reachable and R13 is settled for Claude Code. The ruling that the engine is always called with one fixed command prefix and a here-document body is not contradicted; the `--json` one-line form is not needed to avoid prompts. CoQuill tells users to save a rule narrowed to the engine (`Bash(python3 <engine path> *)`) rather than the suggested `python3 *`, which allows any Python. Auto mode needs no rule; accept edits does not cover these commands; plan mode does not run them. Still open (Stage 3): whether the rule survives a plugin update when the engine path holds a version (phase 5, check 3), and the apps half. | In Claude Code the `allowed-tools` grant lasts one turn (VERIFIED), rules match whole command text with newlines as separators (VERIFIED), and how a here-document is matched is not documented (inference). In Cowork, sandbox commands are probably not asked about one by one (LIKELY). Report 18, A6; report 12, A2 |
| 11. Time zone and locale of the cloud sandbox | ENG-6 (dates, locale), ENG-19 (encoding), what "today" means | run by owner | **Owner run 1 (cloud session):** `TZ` env set to `Asia/Singapore`, so Python reports +08; but `/etc/localtime` and `/etc/timezone` are UTC. Locale `C.UTF-8` (`LANG` and `LC_ALL` unset). Every encoding utf-8, `utf8_mode=1`. Full block below. **Earlier local run:** Local machine only (a Mac in the Singapore zone, UTF-8 everywhere): `probe_env.py` printed time zone, locale and encodings without error. This is this computer, not the cloud sandbox. | 2026-11-30 | ENG-6: the engine does not trust the sandbox's idea of "today". `TZ` and the system files disagree (Singapore vs UTC), so any tool that ignores `TZ` sees UTC; the engine confirms the date with the user or works out the zone explicitly. The locale is `C`, so there are no local month or day names: the engine formats dates itself. ENG-19: everything is UTF-8 in the cloud image, so no extra work there. | Nothing found in public sources |
| 14. Two skills in one plugin reach a shared folder | The reason for "one skill" in section 5.6 | run locally; deferred to Stage 3 by owner (2026-12-02): needs a marketplace published on GitHub | Local machine only: from the source tree `x.py` found the plugin-root `vendor/` (5 of 5 intact), `shared/note.txt`, both sibling scripts and `plugin.json` (version 0.0.1). On a normal disk everything is visible, so this says nothing about what a chat sandbox copies. | 2026-11-30 | | VERIFIED text: "the skill's whole folder, scripts included, is copied into the code execution sandbox". It implies siblings and the plugin root may be missing in chat. Not tested (report 18, A10) |
| 15. Upload the plugin zip to Copilot Cowork; does conversion keep the engine and does bundled Python run | R18; host tier for Copilot Cowork | not run | The real check needs the built engine archive (PKG-11), which does not exist yet. `README.md` gives an early version that uploads the test plugin instead. If the owner runs it, record it as an early version, not as the result of check 15. | | | Microsoft documents a script sandbox for Copilot skills with no network, no installs and python-docx preinstalled. It names Copilot Chat and agents, not Cowork (PRD section 5.8) |

## Deferred to Stage 3

On 2026-12-02 the owner moved every step that needs a test marketplace published on GitHub to Stage 3 (Package and release), whose exit already requires installing from a marketplace in the Claude apps and Claude Code. That covers checks 3, 6 and 14, the apps half of check 7, and check 7 phase 5. Until they run, the section 5.6 layout (one skill, a bundled `vendor/` folder, a `.pyz` archive, separate pack plugins) rests on the local runs and public evidence only. If a deferred check fails in Stage 3, the layout is reopened then.

## What the local runs do not show

- Anything about a Claude product. No model was started, no plugin was installed into any Claude configuration, nothing was published.
- The sandbox this work ran in blocks writes to the home folder and sends web traffic through a filtering proxy. Both appear in the `probe_env.py` output below (`home_writable: NO`, `network_pypi_head: NOT REACHABLE`). They describe that sandbox. A retry with `pypi.org` allowed failed on the proxy's certificate, so the script's "reachable" branch was not exercised.

## Local run 1: `probe_env.py` (local machine, not a cloud session), 2026-11-30

Run with `python3 -B` from a scratch folder. Paths shortened to `<scratch>`.

```
===== CQ-PROBE-ENV BEGIN =====
python_version: 3.13.5 (v3.13.5:6cb20a219a8, Jun 11 2025, 12:23:45) [Clang 16.0.0 (clang-1600.0.26.6)]
python_executable: /Library/Frameworks/Python.framework/Versions/3.13/bin/python3
os: macOS-27.2.1-arm64-arm-64bit-Mach-O
lxml: ok, 6.0.2, etree imports, libxml2 2.14.6
docx (python-docx): ok, 1.2.0
docxtpl: ok, 0.20.2
jinja2: ok, 3.1.6
yaml (PyYAML): ok, 6.0.3
typing_extensions: ok, 4.15.0
pip: ok, 25.1.1
soffice / libreoffice: soffice=not found; libreoffice=not found
pandoc: pandoc=/opt/homebrew/bin/pandoc
time_zone: time.tzname=('+08', '+08'); strftime=+08 +0800; TZ env=(not set); /etc/localtime -> .../zoneinfo/Asia/Singapore
locale: getlocale=('C', 'UTF-8'); env: LANG=-, LC_ALL=-, LC_CTYPE=C.UTF-8
encodings: default=utf-8; preferred=utf-8; filesystem=utf-8; stdin=utf-8; stdout=utf-8; utf8_mode=1
working_directory: <scratch>
working_directory_writable: yes (created and removed a temporary file)
home_writable: NO ([Errno 1] Operation not permitted: '~/.cq_probe_...')
temp_dir_writable: yes (created and removed a temporary file)
disk_free_in_cwd_MB: 409190
proxy_variables_set: yes
network_pypi_head: NOT REACHABLE after 0.0s: Tunnel connection failed: 403 (blocked by this sandbox's proxy)
===== CQ-PROBE-ENV END =====
```

## Local run 2: `x.py` from the source tree (no install), 2026-11-30

Paths shortened to `<repo>`. Both probe scripts gave the same vendor, shared and sibling results.

```
===== CQ-CHECK RESULT BEGIN =====
label: probe-a
args: ['probe-a', '--template', '<repo>/checks/test-plugin/cq-pack/skills/pack-demo/templates/sample.txt']
python: 3.13.5 on macOS-27.2.1-arm64-arm-64bit-Mach-O
env CLAUDE_SKILL_DIR / CLAUDE_PLUGIN_ROOT: (not set) / (not set)
path_contains_version_like_1.2.3: no
skill_folder_contents: 8 files: SKILL.md, scripts/x.py, vendor/MANIFEST.sha256, vendor/data.bin, vendor/mini.pyz, vendor/run.sh, vendor/nested/deeper/marker.txt, vendor/tinylib/__init__.py
own_vendor (skill/vendor): expected=5 intact=5 missing=0 changed=0 extra=0 exec_bit_kept=True
own_vendor_import_folder: imported tinylib, VERSION=tiny-1
own_vendor_import_from_pyz: imported minipkg, VERSION=mini-1
skills_visible_beside_this_one: calls, probe-a, probe-b
plugin_json_at_root: {"name": "cq-ctest", "version": "0.0.1", ... "author": {"name": "CoQuill checks"}}
shared_root_vendor (plugin/vendor): expected=5 intact=5 missing=0 changed=0 extra=0 exec_bit_kept=True
shared_note: This note sits in shared/ at the plugin root. ...
sibling_probe-a_script_present: yes
sibling_probe-b_script_present: yes
write_test_skill_folder: can write here
write_test_plugin_root: can write here
template_check: FOUND size=98 sha256=551fa3ebe5bee6d34d71ac522fc79c51f1b6eb5be602689b0cca084cd5de637c first_line='SAMPLE TEMPLATE v1 for check 6. If you can read this line, the path hand-off wor'
===== CQ-CHECK RESULT END =====
```

(Some lines are shortened with `...`. `CLAUDE_SKILL_DIR` is not an environment variable here, because the script was run by hand. A real skill run substitutes the text in the command.)

## Local run 3: `claude plugin validate`, version 2.1.332, 2026-11-30

No model was used. The command also tried to reach `api.anthropic.com` and two logging hosts, which the sandbox refused. That did not change the result.

| Target | Command | Result |
| --- | --- | --- |
| `checks/test-plugin` (marketplace) | `claude plugin validate checks/test-plugin --strict` | Passed, no warnings |
| `checks/test-plugin/cq-ctest` | `claude plugin validate ... --strict` | Passed. Provides skills `cq-ctest:calls`, `cq-ctest:probe-a`, `cq-ctest:probe-b`. One directory-profile warning: no icon |
| `checks/test-plugin/cq-pack` | `claude plugin validate ... --strict` | Passed. Provides skill `cq-pack:pack-demo`. Same icon warning |

An earlier run, before `author` was added to each `plugin.json`, passed with two warnings about missing author information.

## Local run 4: `eng.py` call forms and the check 4 scripts, 2026-11-30

`eng.py`, in a scratch folder, `python3 -B`: `start job1`; `set job1` with a quoted here-document (terminator `COQUILL_END_7Q`; values `Müller 東京`, `Baker & Finch`, an indented `END` line and an indented `; echo SHOULD-NOT-RUN` line); `set job1 --in` with each of the two inbox files; `set job1 --json '{...}'`; and `status job1`. Every call exited 0. The here-document call reported `stdin_bytes: 146`, `terminator_seen: True`, `non_ascii_value_intact: True` and `ampersand_value_intact: True`. The `--in` and `--json` calls reported the same two flags `True`. The final state file held all six keys, and the indented `END` line was kept. The `echo SHOULD-NOT-RUN` text stayed a value and was not run.

`make_fixture.py` made a folder with 20 files totalling 3,365,656 bytes. `folder_probe.py` from that folder: `list` gave `templates_visible: YES`, `file_count: 20`; `write` made `output/x/state.json` (58 bytes); `tick` twice made `output/x/ticks.txt` with two lines; `show` read both back; `readall` read all 20 files (3,365,656 bytes). Run from a folder with no `templates/`, `list` gave `templates_visible: NO` and a root listing.

All scratch folders were deleted afterwards. The plugin copy of `eng.py` is byte-identical to `check7/eng.py`.

## Owner run 1: `probe_env.py` in a cloud session, 2026-11-30

Product version: cloud session, 2026-11-30. Session kind (chat/Cowork or Code tab) not recorded. No network or install setting was found in the app, so the session ran with its default. The network line shows PyPI was reachable, so this is the installs-on case (1B). The session reported that nothing was installed and no error was fixed.

```
===== CQ-PROBE-ENV BEGIN =====
python_version: 3.13.18 (main, Oct 26 2026, 14:08:19) [Clang 23.1.3 ]
python_executable: /usr/local/bin/python3
os: Linux-6.18.44-fc-v880-x86_64-with-glibc2.39 | Ubuntu 24.04.5 LTS
lxml: ok, 6.1.3, etree imports, libxml2 2.14.6
docx (python-docx): ok, 1.2.0
docxtpl: NOT IMPORTABLE (ModuleNotFoundError: No module named 'docxtpl')
jinja2: ok, 3.1.6
yaml (PyYAML): ok, 6.0.3
typing_extensions: ok, 4.16.0
pip: ok, 26.2.1
soffice / libreoffice: soffice=/usr/bin/soffice; libreoffice=/usr/bin/libreoffice
pandoc: pandoc=/usr/bin/pandoc
time_zone: time.tzname=('+08', '+08'); strftime=+08 +0800; TZ env=Asia/Singapore; /etc/localtime -> /usr/share/zoneinfo/Etc/UTC; /etc/timezone=Etc/UTC
locale: getlocale=('C', 'UTF-8'); env: LANG=-, LC_ALL=-, LC_CTYPE=C.UTF-8
encodings: default=utf-8; preferred=utf-8; filesystem=utf-8; stdin=utf-8; stdout=utf-8; utf8_mode=1
working_directory: /home/claude/probe_run
working_directory_writable: yes (created and removed a temporary file)
home_writable: yes (created and removed a temporary file)
temp_dir_writable: /tmp: yes (created and removed a temporary file)
disk_free_in_cwd_MB: 32220
proxy_variables_set: yes
network_pypi_head: REACHABLE: HTTP 200 in 0.1s
===== CQ-PROBE-ENV END =====
```

Extra lines: `python3 --version` gave `Python 3.13.18`. `python3 -c "import lxml, docx, docxtpl, jinja2, yaml"` failed with `ModuleNotFoundError: No module named 'docxtpl'` (exit 1). `which soffice` gave `/usr/bin/soffice`.

## Owner run 2: check 4 in a cloud session with a connected folder, 2026-12-01

Product version: cloud session, 2026-12-01. The folder-connect option is called "Add Folder". The test folder was made with `make_fixture.py` on the owner's Desktop. The owner reported steps (a), (b), (d) and the app-closed step in words; only the final read-back block was kept word for word.

- (a) `list`: `templates_visible: YES`, `file_count: 20`.
- (b) `write` then `show`: `state.json` appeared on disk within a few seconds.
- (d) `readall`: a few seconds on screen.
- (c) After quitting the app for about two minutes and reopening it, the session was still there. `ticks.txt` on disk:

```
tick at unix_time 1796054737
tick at unix_time 1796054858
```

Read back in a fresh cloud session with the same folder added:

```
===== CQ-FOLDER BEGIN =====
command: show
root: ~/mnt/cq-check4
script: ~/mnt/cq-check4/folder_probe.py
state.json: {"written_by": "folder_probe.py", "unix_time": 1796054611}
ticks.txt: tick at unix_time 1796054737 | tick at unix_time 1796054858
seconds: 0.00
===== CQ-FOLDER END =====
```

## Owner run 3: check 5 in a cloud session, 2026-12-02

Product version: cloud session, 2026-12-02. The owner sent the four messages from `README.md` and sent message 1 again on the phone. Tool returns below were copied from the session's word-for-word reprints.

1. Four questions of four options. The card showed; the owner chose Red, M, SG, 1 year. Tool returned:

```
Your questions have been answered: "Which colour would you like?"="Red", "Which size would you like?"="M", "Which region applies?"="SG", "Which term would you like?"="1 year". You can now continue with these answers in mind.
```

2. Five questions of six options. No card showed. Tool returned an `InputValidationError` with six entries: `too_big`, `maximum: 4`, `inclusive: true`, `"message": "Too big: expected array to have <=4 items"`, at paths `questions[0..4].options` and `questions`. (Claude made up the question text, "Pick a letter?" with options A to F.)

3. One question, Skip pressed. The card showed "Skipped". Tool returned:

```
The user did not answer the questions.
```

4. One question, free-text choice, owner typed `15`. Tool returned:

```
The user answered: "Pick a number?"="15". Read the answers carefully — they may request clarification, changes, or that you not proceed — and follow what they actually say.
```

5. Phone app, message 1: the card showed with all options, a Skip choice and free-text entry. Whether the buttons worked was not recorded.

## Owner run 4: check 7 in Claude Code, phases 1 to 4, 2026-12-02

Claude Code 2.1.334, in a terminal, from the worktree root. Started with:

```
claude --permission-mode default --settings '{"sandbox":{"autoAllowBashIfSandboxed":false}}'
```

The owner's own settings have `defaultMode: auto` and the Bash sandbox on, so without these flags the commands would not have been asked about at all. The flags change no settings file. The prompts are the eight in `check7/prompts.md`. The owner reported results in words; Y means a permission prompt appeared.

| Phase | Rule in force | Calls and result |
| --- | --- | --- |
| 1 | None that matches (`Bash(python:*)` was present and did not match) | P1 to P8: all Y |
| 2a | `python3 *`, saved by "don't ask again" on P5 with the suggested text | P1 P4 P8 P2 P3 P6 P7: all N |
| 2b | `Bash(python3 checks/check7/eng.py *)`, typed by the owner, kept as typed | P1 P4 P8 P2 P3 P6 P7: all N |
| 3 | `python3 *`, saved by "don't ask again" on P2 (here-document) with the suggested text | P6 P5 P4 P3: all N |
| 4 | None | default: P5 Y, P2 Y. accept edits: P5 Y, P2 Y. auto: P5 N, P2 N. plan: wrote a plan, ran neither. Bypass: not offered |

- "Don't ask again" opens a box to set the rule. Its suggested text was `python3 *` for the one-line form and for the here-document alike.
- The box does not say where the rule is saved. On disk, the rules appeared in `/Users/houfu/Projects/Codraft/.claude/settings.local.json` (the main checkout), not in the worktree's own `.claude/settings.local.json`.
- The final job state held `Müller 東京`, `Baker & Finch`, and a recital with the `END` line and the `; echo SHOULD-NOT-RUN` text kept as values. The `cq-jobs/` folder was deleted afterwards.

## Owner run 5: check 4 (c), app closed mid-run, 2026-12-02

Product version: cloud session, 2026-12-02, folder connected with "Add Folder". `folder_probe.py` gained a `slow` mode for this run: it adds a line to `output/x/slow.txt` every 3 seconds and syncs each line to disk. The fixture was made fresh. Times below are the owner's local time, read from the timestamps in `slow.txt` on the owner's disk.

| Run | What happened | Lines on disk |
| --- | --- | --- |
| 1 | `slow` (90 s). The owner quit the desktop app about 12 s in and reopened it later | 5, 20:43:38 to 20:43:50, then nothing |
| 2 | Started by the session itself (a retry), apparently after the app came back | 10, 20:44:34 to 20:45:01, then cut off |
| 3 | A further start, with the app open | 5, 20:46:03 to 20:46:15, then cut off |
| Control | New session, app left open, `slow 60` | 21, 20:51:22 to 20:52:23, all written |

The first session's reply showed "Used your computer, 3 failed" and said: "your computer disconnected while `python3 folder_probe.py slow` was running, and I can't reach it now (I retried once)". It gave no result block, and it declined to run the script again because a second run could repeat its writes. Why runs 2 and 3 stopped is not known; the app had been reopened by then.

`show` in that session afterwards:

```
===== CQ-FOLDER BEGIN =====
command: show
root: ~/mnt/cq-check4
script: ~/mnt/cq-check4/folder_probe.py
state.json: NOT FOUND at output/x/state.json
ticks.txt: NOT FOUND at output/x/ticks.txt
slow.txt: 20 lines; first: slow 001 at unix_time 1796215418; last: slow 005 at unix_time 1796215575; biggest gap between lines: 62s
seconds: 0.00
===== CQ-FOLDER END =====
```

Control run:

```
===== CQ-FOLDER BEGIN =====
command: slow
root: ~/mnt/cq-check4
script: ~/mnt/cq-check4/folder_probe.py
started_utc: 2026-12-02 12:51:22
lines_attempted: 21
lines_written_ok: 21
lines_failed: 0
first_error: none
biggest_gap_between_good_writes_s: 3.0
finished_utc: 2026-12-02 12:52:23
seconds: 60.25
===== CQ-FOLDER END =====
```
