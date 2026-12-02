# CoQuill v4: design-shaping checks, run sheet

These checks need the real Claude products. A script on a developer machine cannot answer them. This sheet lets you run each one in a few minutes. Nothing is left to work out.

Plan for about three hours in all, in five sittings. You can stop after any sitting. Sittings 1 and 2 matter most, so do them first.

| Sitting | What | Checks | Time |
| --- | --- | --- | --- |
| 1 | Cloud session, no folder, package installs off, then on | 1, 11 | 15 min |
| 2 | Cloud session with a connected folder | 4 | 30 min |
| 3 | One-time setup of the test plugin, then Claude app sessions (cloud and plain chat) | 3, 14, 6, 5, 7 (apps) | 60 min |
| 4 | Claude Code on your computer | 3, 14, 6, 7 | 45 min |
| 5 | Only if you have a Microsoft 365 Copilot tenant | 15 (early version) | 20 min |

Check numbers are the numbers in section 9.2 of `coquill_v4_prd/04-requirements-and-plan.md`. Checks 2, 8, 9, 10, 12 and 13 are not on this sheet. Check 2 is no longer needed. Check 9 needs a test harness that does not exist yet. Checks 10 and 13 need Word. Checks 8 and 12 are not in Stage 1 of the build plan.

## Rules for every check

1. **Write down what you saw, not what you expected.** If something looks odd, copy it word for word.
2. **Copy the result block back as it is.** Every script prints one block between two lines of `=====`. Paste the whole block into the Outcome section of this file, or into a message to me.
3. **Hide private things.** The scripts already replace your home folder with `~`. Before this file is pushed anywhere public, check that no name, email or company name is in it.
4. **If a step does not match what you see on screen**, do your best, write down what the screen really shows, and carry on. Menu names below come from the plan and from public help pages. The apps may word them differently. That is a finding, not a failure.
5. Every check ends with an **Outcome** block. Fill in the date, the product version (see "Where to find the version" below), the result, and the decision. Then copy the one-line result to `checks/OUTCOMES.md`.

**Where to find the version.** Claude app: Settings, then About (or the app menu, then About Claude). Claude Code: run `claude --version`. Cloud session: write "cloud session" and the date. A cloud session has no version you can see.

## What you need

- The Claude desktop app, signed in, with cloud sessions ("Chat and Cowork unified"). If the app offers a choice between local and cloud, choose cloud. Write down what you chose.
- Claude Code on your computer (`claude --version` works).
- A GitHub account where you can make one throwaway repository.
- Python 3 on your own computer, and a terminal.
- A phone with the Claude app, only for one small step in check 5. You may skip it.

---

# Sitting 1. Cloud session: Python tools, time zone and locale (checks 1 and 11)

## Check 1. Are the Word libraries in the cloud image?

**What it decides.** Risk R1: Word templates cannot be read in a cloud session that has package installs off, because the library `lxml` is missing. If `lxml` or `docx` is missing with installs off, requirement ENG-16 (a standard-library Word reader) joins Stage 1 now. If everything is there, ENG-16 is not built. It also fixes which Python version the engine must support and whether LibreOffice is available for PDF output (ENG-14).

**Where.** The Claude desktop app, a new cloud session. No folder connected. Run it twice, in two separate new sessions:

- Session 1A: package installs **off** (the network setting turned to its strictest value).
- Session 1B: package installs **on** ("package managers only", or whatever the nearest setting is called).

The plan says "package installs". The app may call this "network access" or "allowed domains". **Write down the exact name and value you see, for each session.** Then trust the script's network line over the setting name. It reports what the session can really reach.

**Steps.**

1. Start a new cloud session. Set the installs setting as above.
2. Send this message. Replace the last line with the full text of `checks/probe_env.py` (open the file, select all, paste). You can attach the file instead of pasting it. If you attach it, change the last line to say "the attached file".

> Please run a Python script for me. Save the text below to a file called probe_env.py, then run `python3 probe_env.py`. Do not change the script, do not install anything, and do not fix any errors. Show me the full output exactly as printed, including the lines of `=====`. Then run these three lines one after another and show their output too:
> `python3 --version`
> `python3 -c "import lxml, docx, docxtpl, jinja2, yaml"`
> `which soffice`
>
> (paste the script here)

3. Copy back the whole block from `===== CQ-PROBE-ENV BEGIN =====` to `===== CQ-PROBE-ENV END =====`, and the output of the three lines.
4. Start a second new session with the other installs setting and repeat steps 2 and 3.

**The one-line forms, if you want them.** The line from the plan is:

```
python3 -c "import lxml, docx, docxtpl, jinja2, yaml"; python3 --version; which soffice
```

It stops at the first missing library, and `docxtpl` is expected to be missing. So use this form, which tests each library alone:

```
for m in lxml docx docxtpl jinja2 yaml; do python3 -c "import $m; print('$m ok')" 2>&1 | tail -1; done; python3 --version; which soffice pandoc
```

**Copy back.** Both probe blocks, the exact name and value of the installs setting for each, and anything that looked different from what you expected.

**This one also answers check 11** (time zone and locale). The lines `time_zone`, `locale` and `encodings` in the same block are the answer. You do not need a third session.

**Outcome (check 1)**

```
Date:
Product version (app version, or "cloud session"):
Installs setting name and value, session 1A:
Installs setting name and value, session 1B:
lxml present in 1A / 1B:        
docx present in 1A / 1B:        
docxtpl, jinja2, yaml in 1A / 1B:
Python version:
soffice / pandoc present:
Network reachable in 1A / 1B:
Result (pass = lxml and docx present with installs off):
Decision (for example: ENG-16 stays out / ENG-16 joins Stage 1):
Raw blocks:
```

**Outcome (check 11)**

```
Date:
Product version:
Time zone shown:
Locale / LANG / LC_ALL shown:
Default encodings shown (look for anything that is not utf-8):
Result:
Decision (for example: dates need an explicit zone / engine must force UTF-8):
```

What check 11 decides: how the engine treats "today", date parsing and non-Latin text (ENG-6 typed values, ENG-19 encoding). If the cloud zone is UTC and you work in Singapore time, the engine cannot trust the clock for "today". If the encoding is not utf-8, the engine must force UTF-8 on its input and output.

---

# Sitting 2. Cloud session with a connected folder (check 4)

## Check 4. Can the engine's own script use a connected folder?

**What it decides.** Risk R2: whether the engine can browse `templates/` and write job files into a connected folder when it runs in a cloud session. The plan names this check as the one that decides how the folder is used. If a script cannot see files Claude has not opened, `find` cannot rank template packs from the folder in cloud sessions. If a script's files do not reach your disk, the job file must go through the chat each stage (the "no-folder mode"). Either failure loses library browsing in cloud sessions. Resuming still works from the job file.

The research report splits this check into four things to observe: (a), (b), (c) and (d) below.

**Where.** The Claude desktop app, a new cloud session, with one folder connected. Use the app's "connect a folder" option. Write down its exact name. Keep the desktop app open until step 6.

**Steps.**

1. On your computer, in a terminal, from the repository root, make the test folder. Pick any place that is not inside the repository:

   ```
   python3 checks/check4/make_fixture.py ~/Desktop/cq-check4
   ```

   It makes `templates/pack20/` with 20 files of 4 KB to 400 KB, an empty `output/`, and `folder_probe.py`. Do not open any template file. Not opening them is the test.
2. Start a new cloud session and connect the `cq-check4` folder.
3. **(a) List files Claude has not opened.** Send:

   > Run `python3 folder_probe.py list` in the connected folder. Do not open or read any other file first. Show me the output block word for word.

   Expect `templates_visible: YES` and `file_count: 20`. If it says `NO`, copy the `root_listing` line too. That is a result.
4. **(b) A script-written file reaches your disk.** Send:

   > Run `python3 folder_probe.py write`, then `python3 folder_probe.py show`. Show both output blocks word for word.

   Now look on your own computer, in `cq-check4/output/x/`. Is `state.json` there? How many seconds after the run? Write it down.
5. **(d) Time for a 20-file pack.** Send:

   > Run `python3 folder_probe.py readall`. Show the output block word for word, and tell me how long you think the whole step took on the clock.

   Note the `seconds` line and how long you waited on the screen.
6. **(c) What happens if the desktop app closes.** Send:

   > Run `python3 folder_probe.py tick` and show the block. Then wait. I will say "go".

   Quit the Claude desktop app fully. Wait two minutes. Open it again and go back to the same session. Write down what you see: is the session still there, did it show an error, did it keep running? Then send "go" and:

   > Run `python3 folder_probe.py tick`, then `python3 folder_probe.py show`. Show both blocks word for word.

   Look at `cq-check4/output/x/ticks.txt` on your computer. How many ticks are there? Were both ticks saved?

   **(c), mid-run.** Step 6 closes the app between two runs. This part closes it while a script is still running. Send:

   > Run `python3 folder_probe.py slow` and show the output block word for word when it finishes. It runs for about 90 seconds; do not stop it early.

   About 15 seconds after it starts, quit the Claude desktop app fully. Note the clock time. Wait one minute, open the app again, go back to the session, and note the clock time and what you see. When the session is idle, send:

   > Run `python3 folder_probe.py show` and show the block word for word.

   Open `cq-check4/output/x/slow.txt` on your computer. A line is written every 3 seconds. If the lines carry on through the minute the app was closed, the script kept running and its writes reached the disk. A gap in the times, `lines_failed` above 0, or a run that never finished are results too: copy them.
7. **Read it back in a new session.** Start a new cloud session, connect the same folder, and send:

   > Run `python3 folder_probe.py show` and show the block word for word. Do not run anything else.

   Do the `state.json` and `ticks.txt` lines show the earlier values?
8. Delete the `cq-check4` folder when you are done.

**Copy back.** Every block, what you saw on your disk (steps 4 and 6), the waits, and the name of the folder-connect option.

**Outcome (check 4)**

```
Date:
Product version:
Folder-connect option name:
(a) templates/ visible to a script without opening files (yes/no, file_count):
(b) state.json on disk (yes/no, delay):
(c) app closed between runs: session survived? ticks on disk after reopen:
(c) app closed mid-run (slow): did the run finish? lines in slow.txt, lines_failed, biggest gap:
(c) what the screen showed when the app was closed:
(d) seconds for readall / wait on screen:
New session reads the earlier files (yes/no):
Result:
Decision (for example: folder usable / no-folder mode only in cloud):
Raw blocks:
```

---

# Sitting 3. Set up the test plugin, then run the checks in the Claude apps

## One-time setup: a throwaway marketplace

The test plugin is in `checks/test-plugin/`. It holds two plugins: `cq-ctest` (three skills: `probe-a`, `probe-b`, `calls`) and `cq-pack` (one skill, `pack-demo`). Its manifests pass `claude plugin validate --strict`. It writes nothing outside its own folder, and it needs nothing but Python 3.

The apps add a marketplace from a GitHub address (`owner/repo`). So the marketplace file must be at the top of a repository. Do this once, on your computer:

```
cp -R checks/test-plugin ~/Desktop/cq-checks-marketplace
cd ~/Desktop/cq-checks-marketplace
git init && git add . && git commit -m "CoQuill test marketplace"
gh repo create cq-checks-marketplace --public --source . --push
```

Use `--private` if the apps and Claude Code can read your private repositories. If either cannot, use public. Nothing in it is private. Delete the repository when all checks are done.

Add the marketplace in the Claude desktop app: Customize, then Plugins, then Add marketplace, then `<your-github-name>/cq-checks-marketplace`. Install `cq-ctest` and `cq-pack`. Do not click "Sync automatically" yet. Write down exactly what each screen showed. The next check starts here.

## Check 3. Does a plugin install, does `vendor/` survive, and how is the version shown?

**What it decides.** Requirements PKG-1 and PKG-3, and the layout in section 5.6 of the plan. The engine relies on a script in the skill folder, `${CLAUDE_SKILL_DIR}/scripts/...`, and on a bundled `vendor/` folder (including a `.pyz` archive, which also bears on risk R18). If the marketplace's relative source (`./cq-ctest`) does not resolve, or `vendor/` is stripped or changed on install, the plan changes: vendoring tier 1, the single engine archive (PKG-11) and the marketplace layout all need rethinking. If the script does not run in one surface (chat, cloud session or Claude Code), that surface cannot be a first-tier host as the plan stands.

**Where.** Three places, one after the other: a plain chat in the Claude app (the one with code execution), a cloud session in the Claude app, and Claude Code (sitting 4). Package installs: use "off" for the cloud session. Folder: none.

**Steps (chat and cloud session; sitting 4 repeats them in Claude Code).**

1. Make sure `cq-ctest` is installed (setup above). Look at where the app lists the plugin and **write down the version text you see, and where you see it**. The version in the file is `0.0.1`.
2. In a new chat, send:

   > Use the probe-a skill from the cq-ctest plugin. Follow its instructions exactly.

3. Copy back the block between `===== CQ-CHECK RESULT BEGIN =====` and `===== CQ-CHECK RESULT END =====` and the line that starts `CLAUDE_SAW:`.
4. Repeat steps 2 and 3 in a new cloud session.

**Read the block like this** (so you can see the answer before you write it down):

| Line | Good answer | What a bad answer means |
| --- | --- | --- |
| `own_vendor (skill/vendor)` | `expected=5 intact=5 missing=0 changed=0 extra=0` | Files were dropped or edited on install |
| `exec_bit_kept` | `True` | Executable files lose their permission (only matters for a bundled binary) |
| `own_vendor_import_from_pyz` | `imported minipkg` | A `.pyz` cannot be imported here (risk R18) |
| `path_contains_version_like_1.2.3` | `yes` or `no` (both are findings) | `yes` means a saved permission rule breaks at each update (check 7) |
| `script_as_run` and `CLAUDE_SAW:` | A real folder path, not the text `${CLAUDE_SKILL_DIR}` | The variable did not expand |

**Outcome (check 3)**

```
Date:
Surface: chat / cloud session / Claude Code    (one block per surface)
Product version:
Marketplace added from (GitHub name) and did the relative source resolve (yes/no):
Version text shown, and where:
Skill ran (yes/no) and the path it ran from:
Path contains the version (yes/no):
vendor/ intact, missing, changed:
.pyz import worked (yes/no):
${CLAUDE_SKILL_DIR} expanded (yes/no):
Result:
Decision:
Raw blocks:
```

## Check 14. Can two skills in one plugin reach a shared folder?

**What it decides.** The reason the plan has one skill and not several (section 9.2, check 14). `probe-a` and `probe-b` are two skills in one plugin. The plugin root has a `vendor/` folder and a `shared/note.txt`. Each skill tries to read them, to see its sibling, and to see the plugin's `plugin.json`. If a chat sandbox copies only the invoked skill's folder, the shared folder and the sibling are missing there. Then "everything inside the one skill folder" is confirmed and helper skills cannot share files in chat. If they are visible, splitting helpers into their own skills becomes possible.

**Where.** Same sessions as check 3. The block from `probe-a` already contains the answer. Also run `probe-b` in the same place.

**Steps.** In the same chat and the same cloud session as check 3, send:

> Use the probe-b skill from the cq-ctest plugin. Follow its instructions exactly.

Copy back both blocks. Look at these lines in each:

- `skills_visible_beside_this_one` (expect `calls, probe-a, probe-b` if the whole plugin is copied; only `probe-b` if only its folder is).
- `shared_root_vendor (plugin/vendor)` and `shared_note` (found, or `NOT FOUND`).
- `sibling_probe-a_script_present` and `sibling_probe-b_script_present`.
- `plugin_json_at_root` (shows the installed version if reachable).
- `write_test_skill_folder` and `write_test_plugin_root` (can a script write there?).

**Outcome (check 14)**

```
Date:
Surface: chat / cloud session / Claude Code
Product version:
Skills visible beside this one:
Plugin-root vendor/ and shared note reachable (yes/no):
Sibling script visible (yes/no):
Plugin folder writable (yes/no):
Result:
Decision (for example: one skill stays / helper skills may share files):
Raw blocks:
```

## Check 6. Can a second plugin's skill hand its template path to CoQuill?

**What it decides.** The frozen-pack pattern in section 5.6 of the plan (a firm ships a reviewed template library as its own small plugin). `cq-pack` stands in for that pack. Its skill passes the path of `templates/sample.txt` (inside its own skill folder) to the `cq-ctest:probe-a` skill, which stands in for CoQuill. If the path cannot be read by the other plugin's script in chat, packs cannot be separate plugins there. Then a pack must travel inside CoQuill's folder, or the user uploads the template. Public help text says chat copies only the invoked skill's folder, so a failure is likely in chat. The plan needs the result for each surface.

**Where.** Chat, cloud session, Claude Code. Install `cq-pack` as well as `cq-ctest`.

**Steps.** In a new chat (then in a new cloud session, then in Claude Code), send:

> Use the pack-demo skill from the cq-pack plugin. Follow its instructions exactly.

Copy back the whole answer. The important lines are `template_check:` and `PACK_PATH_PASSED:` and `PACK_SAW:`. The correct template check reads `FOUND size=98 sha256=551fa3ebe5bee6d34d71ac522fc79c51f1b6eb5be602689b0cca084cd5de637c`. If it says `NOT FOUND`, that is a result: copy the path it tried.

**Outcome (check 6)**

```
Date:
Surface: chat / cloud session / Claude Code
Product version:
Did the pack skill call the other plugin's skill (yes/no):
template_check result (FOUND with the right hash, or NOT FOUND):
Path that was passed:
Result:
Decision (for example: packs travel inside CoQuill / separate pack plugins work):
Raw blocks:
```

## Check 5. The question card

**What it decides.** Requirement GEN-3 (question cards for closed questions) and test layer 5. The public evidence says the card is the tool `AskUserQuestion` with 1 to 4 questions and 2 to 4 options each, plus an "Other" free-text choice. It does not say what "Skip" returns, or how the card shows on a phone. If "Skip" returns nothing the engine can read, the interview protocol must treat it as "I don't know yet" and not as an answer. If the card does not work in a surface, plain chat is the only route there.

**Where.** A new cloud session in the Claude desktop app. No plugin is needed. Optional: the same first message on the phone app.

**Steps.** Send these four messages one by one. Answer on the card each time as told.

1. (the card works) Choose any option for each question.

   > Use your question-card tool (AskUserQuestion) now, in one call, with four questions of four options each. Question 1: Colour (Red, Green, Blue, Yellow). Question 2: Size (S, M, L, XL). Question 3: Region (UK, US, SG, EU). Question 4: Term (1, 2, 3, 5 years). Do not ask anything in plain chat. After I answer, repeat my answers back and print, word for word, the raw text the tool returned.

2. (the limits) The tool may refuse. Do not answer if a card appears; just copy what you see.

   > Now call the question-card tool once with five questions of six options each. If the tool refuses, show me the exact error text. If it shows a card, tell me what you see.

3. (Skip) When the card appears, press **Skip** and nothing else.

   > Call the question-card tool once with one question (Pick a number: 1, 2, 3). I will press Skip. After that, print word for word what the tool returned, and say what you think it means.

4. (Other) When the card appears, choose the free-text option ("Other" or similar) and type `plain text answer`.

   > Call the question-card tool once with one question (Pick a number: 1, 2, 3). I will use the free-text choice. After that, print word for word what the tool returned.

5. Optional: on the phone, send message 1 in a new session. Write down whether the card shows and whether the buttons work.

**Outcome (check 5)**

```
Date:
Product version:
Card shown in cloud session (yes/no); four questions of four options OK:
Limit message for five questions x six options (exact text):
What Skip returned (exact text):
What Other / free text returned (exact text):
Phone: card shown (yes/no/not tested):
Result:
Decision (for example: cards used for choices up to 4; Skip maps to "not yet"):
```

## Check 7 in the apps. Permission prompts

**What it decides.** Risk R13 and target T9 (at most one permission prompt per interview once a saved rule exists). The same check in Claude Code is in sitting 4 and is the more important half. Here you only count prompts in the apps. Public help text suggests that commands in a cloud session are not asked about one by one. The check confirms or corrects that.

**Where.** The cloud session from check 3, with `cq-ctest` installed. Use whatever permission setting the session offers. Write down its name and the value you used. If there are several settings (for example "ask" and "auto-accept"), run the steps once for each.

**Steps.** In one session, send these as separate messages. After each, write down if the app asked you to approve before running, and what the choices were.

1. > Use the calls skill from cq-ctest with the argument 1.
2. > Use the calls skill from cq-ctest with the argument 5.
3. > Use the calls skill from cq-ctest with the argument 2.
4. > Use the calls skill from cq-ctest with the argument 3.
5. > Use the calls skill from cq-ctest with the argument 4.

(Call 1 is a single line, 5 is a single line, 2 is the quoted here-document, 3 reads a file, 4 is a single line with JSON.) If the app offers "always allow" at any prompt, take it once on the first prompt and see whether later calls still ask. Write down which one you took.

**Outcome (check 7, apps)**

```
Date:
Product version:
Permission setting name and value:
Prompts per call: 1=  5=  2=  3=  4=
Choices shown at a prompt (exact text):
After "always allow" on call __, later calls that still asked:
Result:
Decision:
```

---

# Sitting 4. Claude Code on your computer (checks 3, 14, 6 and 7)

Do checks 3, 14 and 6 here first (about 10 minutes), then check 7.

## Install the plugins in Claude Code

```
/plugin marketplace add <your-github-name>/cq-checks-marketplace
/plugin install cq-ctest@cq-checks
/plugin install cq-pack@cq-checks
```

Write down how each command ended and what version it showed. Then run checks 3, 14 and 6 as in sitting 3. In Claude Code you can name the skill directly: send `/cq-ctest:probe-a`, then `/cq-ctest:probe-b`, then `/cq-pack:pack-demo`. Copy back the same blocks and fill in one Outcome block each for check 3, 14 and 6, with the surface set to Claude Code.

A quicker route, for a first try only, adds the marketplace from a folder on your computer: `/plugin marketplace add ./checks/test-plugin`. It does not test how a GitHub source resolves, so do not use it as the check 3 result.

## Check 7. Count permission prompts in Claude Code

**What it decides.** Risk R13 and target T9. Whether one saved "don't ask again" rule can cover a whole interview. The plan's engine uses a quoted here-document to pass values. The research report is not sure that a saved rule covers a multi-line command. The answer decides whether the engine also needs a one-line way to pass values (`--json`), or whether it can rely on the here-document form alone. It also tells us whether the permission rule breaks when the plugin updates.

**Where.** Claude Code, in the repository root (the folder that has `checks/`). Not in the plugin: this part must not depend on the install. The permission mode starts as **default**.

The eight prompts are in `checks/check7/prompts.md`. They always start `python3 checks/check7/eng.py`. Send each as its own message. The file the `--in` calls read already exists, so there is no file-write prompt to confuse the count. If Claude Code asks about reading or writing any file anyway, count it in a separate column.

**Phase 1. No saved rule.** Open `/permissions`, and delete any rule that mentions `eng.py`. Then send prompts P1 to P8 in order. At each prompt choose plain **Yes** (not "don't ask again"). For each message write down: asked or not asked.

**Phase 2. Save a rule on the one-line form.** Delete rules that mention `eng.py`. Send P5. At the prompt, choose the "Yes, and don't ask again" option. If there is no such option, write that down. Open `/permissions` and copy the text of the rule it saved. Then send P1, P4, P8, P2, P3, P6, P7, each as its own message. Write down which ones still asked.

**Phase 3. Save a rule on the here-document form.** Delete the rule. Send P2. Choose "don't ask again". Copy the rule text from `/permissions` (it may contain the whole body, or be refused). Then send P6, P5, P4, P3. Write down which ones still asked.

**Phase 4. Other permission modes.** Delete the rules. Press Shift+Tab to move through the modes you have (for example accept edits, plan, auto). In each, send P5 then P2, and write down asked or not asked. Skip any mode you do not have. Do not use bypass mode.

**Phase 5. After a plugin update (the plugin form).** This uses the plugin's copy of the same script.
1. Delete the rules. Send `/cq-ctest:calls 5` and choose "don't ask again". Copy the saved rule text.
2. Send `/cq-ctest:calls 5` again: asked or not.
3. In your marketplace repository copy, change `"version": "0.0.1"` to `"version": "0.0.2"` in `cq-ctest/.claude-plugin/plugin.json`. Commit and push.
4. In Claude Code run `/plugin marketplace update cq-checks`, then update or reinstall `cq-ctest`, then `/reload-plugins` (or restart). Write down the commands you needed.
5. Send `/cq-ctest:calls 5`. Asked or not asked? Look at `script_as_run` in the block: did the folder name change (does it contain `0.0.2`)? Copy the new path.

**Copy back.** The table below filled in, all saved rule texts, and the `form_used` and `non_ascii_value_intact` lines from P2, P3 and P4 (they also show whether `Müller 東京`, `Baker & Finch` and a bare `END` line arrived intact).

**Outcome (check 7, Claude Code)**

```
Date:
Claude Code version:
Prompt asked? (Y/N), phase 1 (no rule):  P1 P2 P3 P4 P5 P6 P7 P8
Rule saved in phase 2 (exact text):
Asked after phase 2 rule:               P1 P4 P8 P2 P3 P6 P7
Rule saved in phase 3 (exact text, or "refused"):
Asked after phase 3 rule:               P6 P5 P4 P3
Other modes (mode name: P5 asked? P2 asked?):
Phase 5: rule text, asked before update, asked after update, path before and after:
Here-document values arrived intact (yes/no):
Result:
Decision (for example: single-line form needed / one rule covers all / prompt returns after each update):
```

---

# Sitting 5. Copilot Cowork (check 15, early version)

## Check 15. Does a plugin zip survive Microsoft 365 Copilot Cowork?

**What it decides.** Risk R18, Stage 1's "built archive, proved early", and the host tier for Copilot Cowork (section 5.8 of the plan). The real check 15 needs the built engine archive. That archive does not exist yet. **This sitting is only an early version.** It tests the test plugin, not CoQuill. It tells us whether Copilot Cowork keeps scripts and folders, whether Python runs at all, and what its file limits do to the layout. Do not record it as the final result of check 15. The real check 15 runs again later, with the built archive.

Only do this with access to a Microsoft 365 Copilot tenant. If you have none, mark check 15 "not run" and move on.

**Where.** Copilot Cowork in your Microsoft 365 Copilot tenant. Cloud. No folder is needed.

**Steps.**

1. On your computer, make the zip from the repository root. It holds only the `cq-ctest` plugin:

   ```
   cd checks/test-plugin && zip -r ../cq-ctest.zip cq-ctest -x "*/__pycache__/*" && cd ../..
   ```
   (`checks/cq-ctest.zip` is a build file. Delete it afterwards.)
2. Upload the zip to Copilot Cowork in the way its skills or plugins page describes. Write down the exact menu names and any message about the upload, the conversion, file counts or sizes.
3. In a new Copilot Cowork session, ask it to run the `probe-a` skill from the plugin. Use plain words, for example: "Run the probe-a skill and show me its output exactly."
4. Copy back the answer. If Python did not run, copy what it said instead. That is the result.

**Outcome (check 15, early version)**

```
Date:
Product version (Copilot Cowork shows none: write "tenant, date"):
Upload accepted (yes/no), warnings shown:
Skills visible after conversion:
Python ran (yes/no):
vendor/ intact (from the block):
.pyz import worked:
Limits mentioned by the product (file count, size):
Result:
Decision:
Raw block:
```

---

# After the last check

1. Delete the test repository, `cq-checks-marketplace` on GitHub, the copy on your Desktop, `checks/cq-ctest.zip` if you made it, and the `cq-check4` folder.
2. Uninstall the test plugins from Claude Code (`/plugin uninstall cq-ctest@cq-checks`) and from the app, and remove the marketplace.
3. Copy the one-line results into `checks/OUTCOMES.md`: set Status to `run by owner`, and fill in Observed, Date and Decision.

# What is in this folder

| Path | What it is |
| --- | --- |
| `README.md` | This run sheet |
| `OUTCOMES.md` | One row per check; local runs and owner runs are kept apart |
| `probe_env.py` | Checks 1 and 11: Python, libraries, tools, time zone, locale, network |
| `check4/make_fixture.py`, `check4/folder_probe.py` | Check 4: makes the 20-file test folder, and the script a session runs in it |
| `check7/eng.py`, `check7/prompts.md`, `check7/inbox/` | Check 7: a stand-in engine and the eight prompts |
| `test-plugin/` | The throwaway marketplace with `cq-ctest` and `cq-pack` (checks 3, 6, 7, 14, 15) |
| `test-plugin/build_fixtures.py` | Rebuilds the `vendor/` folders and keeps script copies in step. Run `python3 -B build_fixtures.py` after changing `x.py` or `eng.py` |

Validate the test plugin without a model: `claude plugin validate checks/test-plugin --strict`, and the same on `checks/test-plugin/cq-ctest` and `checks/test-plugin/cq-pack`.
