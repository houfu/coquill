"""First-run notice (GEN-9's notice, GEN-16): shown on the first ``start``
until acknowledged; ``notice --role`` records the role and the date; the scope
wording varies by role; jobs carry the acknowledgement."""

from __future__ import annotations

import json

import pytest


def job_data(root, job):
    return json.loads((root / "output" / job / f"{job}.job.json").read_text("utf-8"))


@pytest.mark.req("GEN-16", "GEN-9")
def test_notice_shown_until_acknowledged_then_recorded_with_role(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)

    first = eng("start", "small")
    notice = first.line("notice")
    assert notice.startswith("Your answers pass through Claude")
    assert "client information" in notice
    assert "notice --role lawyer|supervised|self" in notice
    assert job_data(root, first.job)["notice"] is None

    shown = eng("notice")
    assert shown.out.startswith("state: info  mode: admin\n")
    assert shown.line("notice") == notice

    ack = eng("notice", "--role", "supervised", now="2026-12-02T03:04:05Z")
    assert ack.line("checks") == "notice ok: acknowledged as supervised on 2026-12-02"
    saved = json.loads((root / ".coquill" / "notice.json").read_text("utf-8"))
    assert saved == {
        "role": "supervised",
        "at": "2026-12-02T03:04:05Z",
        "notice_version": "1",
    }
    assert "supervising lawyer" in ack.line("notice")

    second = eng("start", "small", body="!from user\nclient_name: Someone\n!end\n")
    assert second.line("notice") is None  # acknowledged: not shown again
    assert job_data(root, second.job)["notice"]["role"] == "supervised"

    # the job started before the acknowledgement carries it from its next call
    eng("set", first.job, body="!turn 2\nclient_name: Baker\n!end\n")
    data = job_data(root, first.job)
    assert data["notice"] == saved
    assert any(e["kind"] == "notice_ack" for e in data["events"])


@pytest.mark.req("GEN-16")
def test_scope_wording_varies_by_role(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    texts = {}
    for role in ("lawyer", "supervised", "self"):
        r = eng("notice", "--role", role, json=True)
        texts[role] = r.data["notice"]
        assert r.data["state"] == "info" and r.data["mode"] == "admin"
        saved = json.loads((root / ".coquill" / "notice.json").read_text("utf-8"))
        assert saved["role"] == role and saved["at"] == d_kit.NOW
    assert len(set(texts.values())) == 3
    assert "you remain responsible" in texts["lawyer"]
    assert "supervising lawyer" in texts["supervised"]
    assert "not a lawyer" in texts["self"]
    for t in texts.values():  # the common part of the notice stays
        assert t.startswith("Your answers pass through Claude")


@pytest.mark.req("GEN-16", "GEN-14")
def test_scratch_folder_job_carries_its_own_acknowledgement(tmp_path, d_kit):
    root = tmp_path / "scratch"
    root.mkdir()
    pack = d_kit.small_pack(root / "uploads")
    eng = d_kit.Engine(root)
    eng("notice", "--role", "self")
    job = eng("start", str(pack)).job
    data = job_data(root, job)
    assert data["notice"]["role"] == "self"
    assert data["notice"]["at"] == d_kit.NOW


@pytest.mark.req("GEN-16", "T4a")
def test_start_carries_the_acknowledgement_in_the_same_call(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small",))
    eng = d_kit.Engine(root)
    bad = eng("start", "small", body="!role client\n!end\n", expect=5)
    assert bad.line("error").startswith("E_GRAMMAR: line 1: !role takes one of")
    assert list((root / "output").iterdir()) == []

    r = eng("start", "small", body="!role self\n!from user\nclient_name: Me\n!end\n")
    assert len(eng.calls) == 2  # no separate notice call
    assert r.line("accepted") == "client_name"
    assert "not a lawyer" in r.line("notice")  # the role's wording, once
    saved = json.loads((root / ".coquill" / "notice.json").read_text("utf-8"))
    assert saved == {"role": "self", "at": d_kit.NOW, "notice_version": "1"}
    assert job_data(root, r.job)["notice"] == saved
    nxt = eng("start", "small", body="!from user\nclient_name: Other\n!end\n")
    assert nxt.line("notice") is None
