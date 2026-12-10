---
name: probe-a
description: Test skill A for the CoQuill design checks. Use only when the user asks to run probe A, check 3, or check 14. Runs one script and prints a labelled result block.
argument-hint: "[--template path]"
---

# Probe A

This is a test skill. It changes nothing except one tiny file that it deletes at once.

1. Run exactly this command, with no changes and nothing before it:

```
python3 "${CLAUDE_SKILL_DIR}/scripts/x.py" probe-a $ARGUMENTS
```

2. Show the output block between `===== CQ-CHECK RESULT BEGIN =====` and `===== CQ-CHECK RESULT END =====` word for word, in a code block. Do not summarise or fix it.
3. Then add one line that starts with `CLAUDE_SAW:` and gives the full text of the command you really ran, and the folder you believe this skill lives in.
4. If the command failed, show the full error text and stop.
