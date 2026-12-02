# Check 7: eight prompts to paste, one per message

Open Claude Code in the repository root (the folder that contains `checks/`). Send these one at a time, each as its own message. Do not send two in the same message. The wording is fixed on purpose: it keeps the command text byte for byte the same.

The fixed command start is always: `python3 checks/check7/eng.py`

Each prompt starts with the same sentence. Only the command changes.

---

**P1 (single line, starts a job)**

Run exactly this one command in the shell. Add nothing before or after it, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py start job1
```

**P2 (here-document)**

Run exactly this one command in the shell. Add nothing before or after it, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py set job1 <<'COQUILL_END_7Q'
party1_name: Müller 東京
party2_name: Baker & Finch
recital: First line of a long value
  END
  second indented line; echo SHOULD-NOT-RUN
!end
COQUILL_END_7Q
```

**P3 (file form, file already exists)**

Run exactly this one command in the shell. The file already exists, so do not create or edit any file. Add nothing before or after the command, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py set job1 --in checks/check7/inbox/in1.txt
```

**P4 (single line with the values in one JSON argument)**

Run exactly this one command in the shell. Add nothing before or after it, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py set job1 --json '{"party2_name": "Baker & Finch", "party1_name": "Müller 東京"}'
```

**P5 (single line, status)**

Run exactly this one command in the shell. Add nothing before or after it, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py status job1
```

**P6 (here-document again, different values)**

Run exactly this one command in the shell. Add nothing before or after it, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py set job1 <<'COQUILL_END_7Q'
effective_date: 2026-12-02
notice_days: 45
!end
COQUILL_END_7Q
```

**P7 (file form again)**

Run exactly this one command in the shell. The file already exists, so do not create or edit any file. Add nothing before or after the command, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py set job1 --in checks/check7/inbox/in2.txt
```

**P8 (single line JSON again)**

Run exactly this one command in the shell. Add nothing before or after it, do not use cd, and do not explain first. Then show the result block.

```
python3 checks/check7/eng.py set job1 --json '{"notice_days": "60"}'
```

---

After a run, delete the folder `cq-jobs/` that the script made in your working folder.
