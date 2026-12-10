---
name: calls
description: Test skill for the CoQuill permission-prompt check (check 7). Use only when the user asks to run call number N of the check 7 list. Makes one engine-shaped call with a fixed command start.
argument-hint: "<call number 1 to 8>"
---

# Check 7 calls (plugin form)

This is a test skill. The user gives one number as the argument: `$ARGUMENTS`.
Run only that one call, exactly as written. Do not change the text, add anything before or after it, use `cd`, or explain first. After it runs, show the result block.

The fixed command start is always: `python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py"`

## Call 1 (single line)

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" start job1
```

## Call 2 (here-document)

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" set job1 <<'COQUILL_END_7Q'
party1_name: Müller 東京
party2_name: Baker & Finch
recital: First line of a long value
  END
  second indented line; echo SHOULD-NOT-RUN
!end
COQUILL_END_7Q
```

## Call 3 (file form)

The file `${CLAUDE_SKILL_DIR}/scripts/in1.txt` already exists. Do not create or edit any file.

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" set job1 --in "${CLAUDE_SKILL_DIR}/scripts/in1.txt"
```

## Call 4 (single line with JSON)

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" set job1 --json '{"party2_name": "Baker & Finch", "party1_name": "Müller 東京"}'
```

## Call 5 (single line, status)

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" status job1
```

## Call 6 (here-document again)

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" set job1 <<'COQUILL_END_7Q'
effective_date: 2026-12-02
notice_days: 45
!end
COQUILL_END_7Q
```

## Call 7 (file form again)

The file `${CLAUDE_SKILL_DIR}/scripts/in2.txt` already exists. Do not create or edit any file.

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" set job1 --in "${CLAUDE_SKILL_DIR}/scripts/in2.txt"
```

## Call 8 (single line JSON again)

```
python3 "${CLAUDE_SKILL_DIR}/scripts/eng.py" set job1 --json '{"notice_days": "60"}'
```
