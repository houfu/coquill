---
name: pack-demo
description: Stand-in for a frozen template pack, for CoQuill design check 6. Use only when the user asks to run the pack demo or check 6. Hands the pack's template path to the cq-ctest plugin's probe-a skill.
---

# Pack demo

This is a test skill. It stands in for a firm's frozen template pack that wants to hand its template to CoQuill.

1. The template for this pack is the file `${CLAUDE_SKILL_DIR}/templates/sample.txt`. Write down its full path exactly as you see it after the substitution.
2. Invoke the skill `cq-ctest:probe-a` (use the Skill tool) with this argument, where PATH is the full path from step 1:

```
--template "PATH"
```

3. If that skill is not available, say so plainly and stop. Do not try to find or copy the file another way.
4. When the skill finishes, show its result block word for word, then add two lines:
   - `PACK_PATH_PASSED:` the exact path you passed.
   - `PACK_SAW:` what you did if the skill was not available, or the word `none`.
