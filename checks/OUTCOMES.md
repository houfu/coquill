# Outcomes of the design-shaping checks

Written 2026-11-30, before any owner run.

**How to read this table.**

- **Status** is `not run`, `run locally` or `run by owner`.
- **Observed** holds only what a run actually showed. A `run locally` row starts "Local machine only" and says what the run does not show. A local run answers none of these checks.
- **Decision** stays blank until the owner has run the check in the real product.
- The last column is **not an outcome**. It is the best public evidence from research report 18 (and report 12 for check 7). Those are inferences from help pages, changelogs and third-party notes. Do not copy them into Observed.
- The full text of each local run is below the table. The owner's outcomes go in the Outcome blocks of `README.md`, and one line per check goes here.

| Check | Decides | Status | Observed | Date | Decision | What public evidence suggests (not an outcome) |
| --- | --- | --- | --- | --- | --- | --- |
| 1. Python libraries, `soffice`, Python version in a cloud session, installs on and off | R1. If `lxml` or `docx` is missing with installs off, ENG-16 (standard-library Word reader) joins Stage 1. Also the Python floor and PDF route (ENG-14) | run locally | Local machine only (a Mac, not a cloud session): `probe_env.py` ran to the end with no error. It showed Python 3.13.5, lxml 6.0.2, python-docx 1.2.0, docxtpl 0.20.2, Jinja2 3.1.6, PyYAML 6.0.3, pandoc present, `soffice` not found. This says nothing about the cloud image. The network line (`NOT REACHABLE`) comes from this sandbox's proxy, not from a cloud session. | 2026-11-30 | | LIKELY from a 2025 third-party inventory and Anthropic's skill text: lxml, python-docx, Jinja2, PyYAML, LibreOffice and pandoc present; docxtpl absent; Python 3.11 or 3.12. Nothing official covers the apps' image with installs off (report 18, A8) |
| 3. Marketplace install; `${CLAUDE_SKILL_DIR}/scripts/x.py` runs; `vendor/` survives; how a relative source and the version are shown | PKG-1, PKG-3, section 5.6 layout, R18 | run locally | Local machine only: `claude plugin validate --strict` passed on the marketplace and on both plugins (manifests are valid; the `--profile directory` check warns only that the plugins have no icon). `x.py` run straight from the source tree reported `vendor/` 5 of 5 files intact, executable bit kept, folder and `.pyz` imports worked. No install was made, so nothing here shows how any product copies the folder or shows the version. | 2026-11-30 | | LIKELY for relative sources (Anthropic's own marketplaces use them; one user report lists them as working). VERIFIED for update behaviour. `version` display unknown (report 18, check 3 row) |
| 4. Script can list a connected `templates/` of unopened files; script-written file reaches disk; app closed mid-run; time for 20 files; read back in a new session | R2; how the folder is used (M0 exit); no-folder mode | run locally | Local machine only, on an ordinary folder with no cloud involved: `make_fixture.py` built 20 files (3.4 MB) and `folder_probe.py` list, write, tick, show and readall all worked. When run from a folder with no `templates/`, it reported `templates_visible: NO` as a result, not an error. This shows the scripts work, nothing about connected folders. | 2026-11-30 | | VERIFIED that the desktop app must be open for a cloud session to reach a connected folder. Script-level listing and writing: undocumented. Report 18, A3 and A4 |
| 5. Question card: limits, what Skip returns | GEN-3; test layer 5; how the engine treats Skip | not run | | | | The card is the tool `AskUserQuestion`: 1 to 4 questions, 2 to 4 options, free-text "Other" (VERIFIED tool, LIKELY limits). What Skip returns and how it shows on a phone: unknown (report 18, A5) |
| 6. Second plugin's skill passes its template path to CoQuill (frozen pack) | The frozen-pack pattern in section 5.6 | run locally | Local machine only: `x.py --template` found the sample template (98 bytes, SHA-256 starting `551fa3eb`). Both plugins' manifests pass `claude plugin validate --strict`. No skill was invoked and no model ran, so how a skill hands over a path is untested. | 2026-11-30 | | VERIFIED premise: in chat only the invoked skill's folder is copied into the sandbox, so a template outside it is probably invisible. Whether two skill folders coexist: unknown (report 18, A10) |
| 7. Permission prompts per call form, by mode, before and after a saved rule, and after a plugin update | R13; target T9; whether a one-line form is needed beside the here-document | run locally | Local machine only: `eng.py` made all five call forms in a row in a scratch folder (start; here-document; `--in` file; `--json` one line; status) with exit 0 and no error. `Müller 東京`, `Baker & Finch` and an indented `END` line arrived intact. No permission system was involved, so nothing was counted. | 2026-11-30 | | In Claude Code the `allowed-tools` grant lasts one turn (VERIFIED), rules match whole command text with newlines as separators (VERIFIED), and how a here-document is matched is not documented (inference). In Cowork, sandbox commands are probably not asked about one by one (LIKELY). Report 18, A6; report 12, A2 |
| 11. Time zone and locale of the cloud sandbox | ENG-6 (dates, locale), ENG-19 (encoding), what "today" means | run locally | Local machine only (a Mac in the Singapore zone, UTF-8 everywhere): `probe_env.py` printed time zone, locale and encodings without error. This is this computer, not the cloud sandbox. | 2026-11-30 | | Nothing found in public sources |
| 14. Two skills in one plugin reach a shared folder | The reason for "one skill" in section 5.6 | run locally | Local machine only: from the source tree `x.py` found the plugin-root `vendor/` (5 of 5 intact), `shared/note.txt`, both sibling scripts and `plugin.json` (version 0.0.1). On a normal disk everything is visible, so this says nothing about what a chat sandbox copies. | 2026-11-30 | | VERIFIED text: "the skill's whole folder, scripts included, is copied into the code execution sandbox". It implies siblings and the plugin root may be missing in chat. Not tested (report 18, A10) |
| 15. Upload the plugin zip to Copilot Cowork; does conversion keep the engine and does bundled Python run | R18; host tier for Copilot Cowork | not run | The real check needs the built engine archive (PKG-11), which does not exist yet. `README.md` gives an early version that uploads the test plugin instead. If the owner runs it, record it as an early version, not as the result of check 15. | | | Microsoft documents a script sandbox for Copilot skills with no network, no installs and python-docx preinstalled. It names Copilot Chat and agents, not Cowork (PRD section 5.8) |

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
