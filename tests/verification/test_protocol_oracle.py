"""Protocol oracle: the CLI, the job file and the interview, one process per call.

Ported from the independent verifiers' scripts. Each test judges the text a
call prints and the files it leaves, never the engine's own objects.
"""

from __future__ import annotations

import json
import os
import random
import re
import signal
import socket
import subprocess
import time
from pathlib import Path

import pytest

from oracle_cli import (
    EXTRA_LIST_RULE,
    FULL,
    NOW,
    PY,
    big_project,
    cards_project,
    est,
    job_path,
    jobfile,
    lines,
    loan_pack,
    loan_project,
    new_project,
    run,
    set_,
    snapshot,
    spawn,
    start,
)


def _done_job(root, body=FULL + "!end\n", extra_finish=("--no-pdf",)):
    job, rc, out = start(root, body=body)
    assert job, out
    rc, out, _ = run(root, ["finish", job, *extra_finish])
    assert rc == 0, out
    return job


def _plant_lock(root, job, *, pid=None, age_s=0):
    lk = Path(str(job_path(root, job)) + ".lock")
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    lk.write_text(
        json.dumps(
            {
                "pid": os.getpid() if pid is None else pid,
                "host": socket.gethostname(),
                "at": at,
                "command": "set",
            }
        )
    )
    return lk


# ---------------------------------------------------------------------- P1


@pytest.mark.req("ENG-5", "T4a")
def test_p1_start_on_a_byte_identical_second_pack_creates_its_own_job(tmp_path):
    """P1 `start` on a second pack whose .docx is byte-identical to the first pack's creates its own job."""
    root = loan_project(tmp_path)
    first = root / "templates" / "loan" / "loan.docx"
    loan_pack(root, "loan2", copy_docx_from=first, display="Loan Agreement Two")
    j1, rc1, out1 = start(root, "loan", "!end\n")
    j2, rc2, out2 = start(root, "loan2", "!end\n")
    assert j1 and j2, (out1, out2)
    assert j1.startswith("loan_") and j2.startswith("loan2_"), (j1, j2)
    assert j1 != j2
    assert "replayed" not in out2
    assert jobfile(root, j2)["pack"] == "loan2"


# ---------------------------------------------------------------------- P2


@pytest.mark.req("ENG-5", "GEN-2")
def test_p2_a_lone_cr_inside_a_block_value_never_ends_the_block(tmp_path):
    """P2 A lone CR inside a block value never ends the block: nothing after it sets a gate or a field."""
    root = loan_project(tmp_path)
    job, rc, out = start(root)
    raw = (
        b"!turn 2\nspecial_terms: |\n  Pasted clause text.\r"
        b"!quote security_type: yes\rsecurity_type: none\r"
        b"lender_name: Injected Ltd\n!end\n"
    )
    rc, out, _ = run(root, ["set", job], raw=raw)
    j = jobfile(root, job)
    assert (
        "security_type" not in j["scalars"]
    ), "a gate was set from inside a block value"
    assert (
        "lender_name" not in j["scalars"]
    ), "a field was set from inside a block value"
    assert "Injected Ltd" not in json.dumps(j["scalars"].get("lender_name", ""))


# ---------------------------------------------------------------------- P3


@pytest.mark.req("T2", "ENG-5")
@pytest.mark.parametrize("nopt", [6, 10, 20, 30])
def test_p3_the_first_response_lists_every_field_name(tmp_path, nopt):
    """P3 With 80 fields plus a choice of 6, 10, 20, 30 options the first response lists every field name."""
    root, names = big_project(tmp_path, f"big{nopt}", n=80, namelen=22, nopt=nopt)
    job, rc, out = start(root, "big")
    assert job, out
    missing = [n for n in names + ["forum"] if n not in out]
    assert not missing, f"{len(missing)} field names missing from the first response"
    assert est(out) <= 1200, f"first response is {est(out)} (bytes/3)"


@pytest.mark.req("T3")
@pytest.mark.parametrize("K", [1, 2, 3, 4, 5, 8])
def test_p3_a_card_is_offered_at_two_to_four_options_and_not_at_five(tmp_path, K):
    """P3 a card is offered at 2 to 4 options and not at 5."""
    root = cards_project(tmp_path, K)
    job, rc, out = start(root, "c", "!end\n")
    assert job, out
    cards = [
        json.loads(l[len("card: ") :])
        for l in lines(out, "card: ")
        if '"field":"seat"' in l or '"field": "seat"' in l
    ]
    if 2 <= K <= 4:
        assert cards, f"no card for {K} options"
        assert len(cards[0]["options"]) == K
    else:
        assert not cards, f"a card was offered for {K} options"


# ---------------------------------------------------------------------- P4


@pytest.mark.req("ENG-5", "GEN-4")
def test_p4_a_second_finish_replays_and_renders_nothing(tmp_path):
    """P4 A second `finish` on a done job exits 0, says replayed, lists the outputs, renders nothing."""
    root = loan_project(tmp_path)
    job = _done_job(root)
    before = snapshot(root / "output" / job)
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out
    assert "replayed" in out
    assert lines(out, "outputs:"), out
    assert snapshot(root / "output" / job) == before, "a second finish changed files"


# ---------------------------------------------------------------------- P5


@pytest.mark.req("ENG-5", "GEN-5")
def test_p5_undo_then_the_same_turn_again_puts_the_value_in_the_job(tmp_path):
    """P5 `set` turn 3, `undo`, the same `set` turn 3 again: the value is in the job."""
    root = loan_project(tmp_path)
    job, rc, out = start(root, body="!from user\nlender_name: A\n!end\n")
    assert set_(root, job, "!turn 2\nborrower_name: B2\n!end\n")[0] == 0
    body = "!turn 3\nprincipal: 500\n!end\n"
    assert set_(root, job, body)[0] == 0
    assert "principal" in jobfile(root, job)["scalars"]
    rc, out, _ = run(root, ["undo", job])
    assert rc == 0, out
    assert "principal" not in jobfile(root, job)["scalars"]
    rc, out = set_(root, job, body)
    assert rc == 0, out
    entry = jobfile(root, job)["scalars"].get("principal")
    assert entry is not None, "the value of the re-sent turn is not in the job"
    assert entry["value"] is not None


# ---------------------------------------------------------------------- P6


@pytest.mark.req("T2", "GEN-5")
def test_p6_the_index_and_explain_name_a_lists_item_fields(tmp_path):
    """P6 The index names a list's item fields; `explain <job> <list>` names them and the add form."""
    root = loan_project(tmp_path)
    job, rc, out = start(root, body="!from user\nlender_name: A\n!end\n")
    index = lines(out, "fields (")[0]
    for item in ("amount", "due_date", "note"):
        assert item in index.split("repayments:")[1].split(" | ")[0], index
    rc, out, _ = run(root, ["explain", job, "repayments"])
    assert rc == 0, out
    for item in ("amount", "due_date", "note"):
        assert item in out
    assert "repayments[+]" in out


# ---------------------------------------------------------------------- P7


@pytest.mark.req("GEN-15", "ENG-5")
def test_p7_find_with_no_match_tells_the_model_to_stop(tmp_path):
    """P7 `find` with no match: `confirm` false and a line telling the model to stop."""
    root = loan_project(tmp_path)
    rc, out, _ = run(root, ["find", "--json"], "employment contract\n!end\n")
    payload = json.loads(out)["payload"]
    assert payload["confirm"] is False
    assert payload["match"] == "none"
    rc, out, _ = run(root, ["find"], "employment contract\n!end\n")
    assert re.search(r"\bstop\b", out), out
    assert "confirm with the user before starting" not in out


# ---------------------------------------------------------------------- P8


@pytest.mark.req("ENG-5", "GEN-5")
def test_p8_an_inbox_file_survives_a_refused_call_and_goes_after_a_save(tmp_path):
    """P8 An `--in` inbox file survives a refused call (locked job) and is removed after a save."""
    root = loan_project(tmp_path)
    job, rc, out = start(root)
    inbox = root / "output" / job / "inbox"
    inbox.mkdir(exist_ok=True)
    f = inbox / "body.txt"
    f.write_text("!turn 2\nborrower_name: From File\n!end\n", encoding="utf-8")
    lk = _plant_lock(root, job)
    rc, out, _ = run(root, ["set", job, "--in", str(f)])
    assert rc == 8, (rc, out)
    assert f.exists(), "the body file was consumed by a refused call"
    assert "2" not in jobfile(root, job)["turns"]
    lk.unlink()
    rc, out, _ = run(root, ["set", job, "--in", str(f)])
    assert rc == 0, out
    assert not f.exists(), "the body file was left after a successful save"
    assert "borrower_name" in jobfile(root, job)["scalars"]


# ---------------------------------------------------------------------- P9


def _idle_stdin_returns(root, args, limit=8.0):
    p = spawn(root, args)
    t0 = time.time()
    try:
        p.wait(timeout=limit)
        took = time.time() - t0
        out = p.stdout.read().decode("utf-8", "replace")
        return p.returncode, took, out
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        return None, time.time() - t0, ""
    finally:
        p.stdin.close()


@pytest.mark.req("ENG-5", "GEN-2")
@pytest.mark.parametrize("which", ["find", "start", "set"])
def test_p9_a_command_with_an_idle_open_stdin_refuses_within_about_six_seconds(
    tmp_path, which
):
    """P9 `find`, `start`, `set` refuse within about 6 seconds on an idle stdin."""
    root = loan_project(tmp_path)
    if which == "find":
        args = ["find", "loan agreement"]
    elif which == "start":
        args = ["start", "loan"]
    else:
        job, rc, out = start(root)
        args = ["set", job]
    rc, took, out = _idle_stdin_returns(root, args)
    assert rc is not None, "still waiting on stdin after 8 s"
    assert took < 7.5
    if which == "set":
        assert rc != 0


@pytest.mark.req("ENG-5", "GEN-2")
def test_p9_a_body_arriving_after_three_seconds_is_accepted(tmp_path):
    """P9 a body arriving after 3 seconds is accepted."""
    root = loan_project(tmp_path)
    job, rc, out = start(root)
    p = spawn(root, ["set", job])
    time.sleep(3)
    p.stdin.write(b"!turn 2\nborrower_name: Late Body\n!end\n")
    p.stdin.close()
    p.wait(timeout=20)
    assert p.returncode == 0, p.stdout.read().decode()
    assert "borrower_name" in jobfile(root, job)["scalars"]


# --------------------------------------------------------------------- P10


@pytest.mark.req("ENG-5", "GEN-4")
def test_p10_a_full_interview_changes_only_its_own_paths(tmp_path):
    """P10 After a full interview the only paths created or changed are under output/<job>/, templates/<pack>/.coquill/, .coquill/."""
    root = loan_project(tmp_path, role=None)
    before = snapshot(root)
    run(root, ["notice", "--role", "lawyer"])
    run(root, ["find"], "loan agreement\n!end\n")
    job, rc, out = start(root, body=FULL + "!end\n")
    run(root, ["finish", job, "--no-pdf"])
    run(root, ["signoff", job], "by: Vera Ifier\n!end\n")
    after = snapshot(root)
    changed = [p for p in set(before) | set(after) if before.get(p) != after.get(p)]
    allowed = (f"output/{job}/", "templates/loan/.coquill/", ".coquill/")
    stray = [p for p in changed if not p.startswith(allowed)]
    assert changed, "the interview left no trace"
    assert not stray, f"paths outside the allowed set changed: {stray}"


# --------------------------------------------------------------------- P11


@pytest.mark.req("ENG-5", "GEN-5")
def test_p11_a_wordless_ack_is_rejected(tmp_path):
    """P11 A wordless `!ack` is rejected."""
    root = loan_project(tmp_path)
    body = FULL.replace("principal: SGD 50,000", "principal: SGD 2,000,000")
    job, rc, out = start(root, body=body + "!end\n")
    rc, out = set_(root, job, "!turn 2\n!ack big_loan\n!end\n")
    assert lines(out, "rejected:"), out
    assert "acknowledged" not in out
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc != 0, "finish passed on a wordless acknowledgement"


@pytest.mark.req("ENG-5", "GEN-5")
def test_p11_an_ack_on_a_rule_over_plain_fields_lapses_when_the_value_changes(tmp_path):
    """P11 an acknowledgement on a rule over plain fields lapses when the value changes."""
    root = loan_project(tmp_path)
    body = FULL.replace("principal: SGD 50,000", "principal: SGD 2,000,000")
    job, rc, out = start(root, body=body + "!end\n")
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc != 0
    rc, out = set_(
        root, job, "!turn 2\n!ack big_loan: partner Tan approved by phone\n!end\n"
    )
    assert "acknowledged" in out, out
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out
    rc, out, _ = run(root, ["reopen", job])
    assert rc == 0, out
    rc, out = set_(root, job, "!turn 3\nprincipal: 3000000\n!end\n")
    assert rc == 0, out
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc != 0, "the old acknowledgement still covers a different principal"
    assert "big_loan" in out


# --------------------------------------------------------------------- P12


def _kill_run(root, args, body, delay):
    p = spawn(root, args)
    try:
        if body is not None:
            p.stdin.write(body.encode())
        p.stdin.close()
    except BrokenPipeError:
        pass
    time.sleep(delay)
    finished = p.poll() is not None
    if not finished:
        p.send_signal(signal.SIGKILL)
    p.wait()
    return finished and p.returncode == 0


def _temp_files(root, job) -> set[str]:
    return {f.name for f in (root / "output" / job).iterdir() if ".tmp-" in f.name}


@pytest.mark.req("ENG-5", "GEN-4")
def test_p12_a_killed_set_keeps_the_job_parseable_and_unlocked(tmp_path):
    """P12 A killed `set` (SIGKILL at a random moment, a handful of seeded kills) never leaves an unparseable job file, never loses an acknowledged turn, never locks the job out."""
    root = loan_project(tmp_path)
    job, rc, out = start(root)
    t0 = time.time()
    rc, _ = set_(root, job, "!turn 2\nborrower_name: T2\n!end\n")
    dur = max(time.time() - t0, 0.05)
    rng = random.Random(7)
    committed = {2}
    turn = 2
    for _ in range(10):
        turn += 1
        body = f"!turn {turn}\nborrower_name: T{turn}\nrepayments[+].amount: {turn}\n!end\n"
        before = _temp_files(root, job)
        finished = _kill_run(
            root, ["set", job], body, rng.uniform(dur * 0.55, dur * 1.25)
        )
        if finished:
            committed.add(turn)
        j = json.loads(job_path(root, job).read_text("utf-8"))  # must parse
        for t in committed:
            assert str(t) in j["turns"], f"acknowledged turn {t} lost"
        # A kill between writing a temp file and renaming it leaves that file:
        # readers ignore it and `purge` removes it (the `util.atomic_write`
        # docstring; tests/unit/job/test_store_crash.py pins it). A `set` that
        # ran to its end leaves none of its own, and neither does the retry.
        left = _temp_files(root, job)
        if finished:
            assert left <= before, f"a finished set left {sorted(left - before)}"
        rc, out = set_(root, job, body)  # the retry the skill would send
        assert rc == 0, f"retry after a kill: exit {rc}: {out[:200]}"
        committed.add(turn)
        after = _temp_files(root, job)
        assert after <= left, f"the retry left {sorted(after - left)}"
        assert not [
            f.name for f in (root / "output" / job).iterdir() if ".partial" in f.name
        ]
    assert str(turn) in jobfile(root, job)["turns"]


@pytest.mark.req("ENG-5", "GEN-4")
def test_p12_a_killed_finish_keeps_the_job_parseable_and_unlocked(tmp_path):
    """P12 A killed `finish` (SIGKILL at a random moment, a handful of seeded kills) never leaves an unparseable job file, never loses an acknowledged turn, never locks the job out."""
    root = loan_project(tmp_path)
    job, rc, out = start(root, body=FULL + "!end\n")
    t0 = time.time()
    run(root, ["finish", job, "--no-pdf", "--draft"])
    dur = max(time.time() - t0, 0.05)
    turns_before = set(jobfile(root, job)["turns"])
    rng = random.Random(11)
    for _ in range(6):
        _kill_run(
            root, ["finish", job, "--no-pdf"], None, rng.uniform(dur * 0.5, dur * 1.3)
        )
        j = json.loads(job_path(root, job).read_text("utf-8"))  # must parse
        assert turns_before <= set(j["turns"])
        rc, out, _ = run(root, ["finish", job, "--no-pdf"])
        assert rc == 0, f"finish after a kill: exit {rc}: {out[:300]}"
        docx = list((root / "output" / job).glob("*.docx"))
        assert docx, "no output after the retried finish"
        assert jobfile(root, job)["status"] == "done"
        rc, out, _ = run(root, ["reopen", job])
        assert rc == 0, f"reopen after a kill: exit {rc}: {out[:300]}"


# ------------------------------------------------------------ OPEN: PO1-5

_COMPUTED_RULE = """  - id: total_cap
    check: "total_due < 100000"
    message: "A total due of 100,000 or more needs approval."
    severity: escalate
"""


@pytest.mark.req("ENG-5", "GEN-5")
def test_po1_an_escalate_rule_over_a_list_can_be_acknowledged_with_words(tmp_path):
    """PO1 An escalate rule over a list (check: "repayments|length < 3") can be acknowledged with words, after which `finish` succeeds."""
    root = loan_project(tmp_path, extra_rules=EXTRA_LIST_RULE)
    third = "repayments[+].amount: 5\nrepayments[-1].due_date: 2027-03-01\n"
    job, rc, out = start(root, body=FULL + third + "!end\n")
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc != 0, "the list rule did not fire on three instalments"
    rc, out = set_(
        root, job, "!turn 2\n!ack many_instalments: credit approved for three\n!end\n"
    )
    assert "acknowledged" in out, out
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out


@pytest.mark.req("ENG-5", "GEN-5")
def test_po1_an_escalate_rule_over_a_computed_value_can_be_acknowledged_with_words(
    tmp_path,
):
    """PO1 An escalate rule over a computed value can be acknowledged with words, after which `finish` succeeds."""
    root = loan_project(tmp_path, extra_rules=_COMPUTED_RULE)
    body = FULL.replace("principal: SGD 50,000", "principal: SGD 98,000")
    job, rc, out = start(root, body=body + "!end\n")
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc != 0, "the computed rule did not fire (total 102,900)"
    rc, out = set_(
        root, job, "!turn 2\n!ack total_cap: partner approved the total\n!end\n"
    )
    assert "acknowledged" in out, out
    rc, out, _ = run(root, ["finish", job, "--no-pdf"])
    assert rc == 0, out


@pytest.mark.req("ENG-5", "GEN-2")
def test_po2_signoff_with_an_idle_open_stdin_returns_within_six_seconds(tmp_path):
    """PO2 `signoff <job> --by X` with an idle open stdin returns within about 6 seconds."""
    root = loan_project(tmp_path)
    job = _done_job(root)
    rc, took, out = _idle_stdin_returns(root, ["signoff", job, "--by", "Vera Ifier"])
    assert rc is not None, "signoff was still waiting on stdin after 8 s"
    assert took < 7.5


@pytest.mark.req("T2", "GEN-5")
def test_po3_explain_of_a_choice_with_200_options_stays_in_budget(tmp_path):
    """PO3 `explain <job> <choice with 200 options>` stays within 1,200 by bytes/3."""
    root = cards_project(tmp_path, 200)
    job, rc, out = start(root, "c", "!end\n")
    rc, out, _ = run(root, ["explain", job, "seat"])
    assert rc == 0, out
    assert est(out) <= 1200, f"explain is {est(out)} (bytes/3)"


@pytest.mark.req("ENG-5", "GEN-4")
def test_po4_control_characters_never_reach_the_response_or_the_files(tmp_path):
    """PO4 `!pending lender_email: later\\rstate: done\\033[2K\\007`: no CR, ESC or BEL in the response, the job file or record.md."""
    root = loan_project(tmp_path)
    job, rc, out = start(
        root, body=FULL.replace("lender_email: tan@example.com\n", "") + "!end\n"
    )
    raw = b"!turn 2\n!pending lender_email: later\rstate: done\x1b[2K\x07\n!end\n"
    rc, out, _ = run(root, ["set", job], raw=raw)
    bad = ("\r", "\x1b", "\x07")
    assert not [c for c in bad if c in out], "a control character in the response"
    set_(root, job, "!turn 3\nlender_email: a@b.co\n!end\n")
    run(root, ["finish", job, "--no-pdf"])
    for path in (job_path(root, job), root / "output" / job / "record.md"):
        data = path.read_bytes()
        assert not [c for c in (b"\r", b"\x1b", b"\x07") if c in data], path.name
    parsed = json.dumps(jobfile(root, job), ensure_ascii=True)
    assert "\\u001b" not in parsed and "\\u0007" not in parsed and "\\r" not in parsed


@pytest.mark.req("ENG-5", "GEN-4")
def test_po5_review_copy_on_a_done_job_says_it_was_not_applied(tmp_path):
    """PO5 `finish <done job> --review-copy` says the job is already done and the option was not applied."""
    root = loan_project(tmp_path)
    job = _done_job(root)
    rc, out, _ = run(root, ["finish", job, "--no-pdf", "--review-copy"])
    assert rc == 0, out
    assert "already done" in out
    assert "review-copy" in out and re.search(
        r"not applied|ignored|not honou?red|was not", out, re.I
    ), out


@pytest.mark.xfail(
    strict=False,
    reason="Owner decision: 80 fields with 40-character CJK values within 12 engine calls for 10 messages",
)
@pytest.mark.req("T4a", "ENG-5")
def test_owner_80_fields_of_cjk_values_fit_twelve_engine_calls(tmp_path):
    """Owner decision: 80 fields with 40-character CJK values stay within 12 engine calls for 10 messages."""
    root, names = big_project(tmp_path, "cjk", n=80, namelen=22)
    calls = 0
    over = []

    def call(args, body=None):
        nonlocal calls
        calls += 1
        rc, out, _ = run(root, args, body)
        if est(out) > 1200 and "--table" not in args:
            over.append((args[0], est(out)))
        return rc, out

    messages = 1
    call(["find"], "big\n!end\n")
    rc, out = call(["start", "big"], "!end\n")
    job = re.search(r"job: (\S+)", out).group(1)
    messages += 1
    call(["notice", "--role", "lawyer"])
    t = 1
    for chunk in range(8):
        if chunk:
            messages += 1
        t += 1
        body = "".join(
            f"{n}: {'東' * 40}\n" for n in names[chunk * 10 : chunk * 10 + 10]
        )
        rc, out = call(["set", job], f"!turn {t}\n{body}!end\n")
    m = re.search(r"page 1/(\d+)", out)
    for p in range(2, (int(m.group(1)) if m else 1) + 1):
        call(["status", job, "--table", str(p)])
    messages += 1
    call(["finish", job, "--no-pdf"])
    assert calls <= messages + 2, f"{calls} engine calls for {messages} messages"
    assert not over, over
