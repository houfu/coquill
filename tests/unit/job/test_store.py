"""job.store: ids, load/save, the append-only check, import and purge
(ENG-5, ENG-19, ENG-21, GEN-7, GEN-14)."""

from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import sys

import pytest

from coquill_engine import JOB_SCHEMA, paths, util
from coquill_engine.errors import (
    FileMissing,
    InputRefused,
    JobNotFound,
    LockedError,
    ModeError,
    StateConflict,
    UsageError,
    WorkspaceNotFound,
)
from coquill_engine.job import events, store
from coquill_engine.schema.job import (
    JobStatus,
    SourceKind,
    TurnRecord,
    ValueEntry,
    ValueSource,
)

NOW = "2026-12-01T09:30:00Z"
TODAY = "2026-12-01"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("COQUILL_PROJECT", raising=False)
    monkeypatch.setenv("COQUILL_NOW", NOW)


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "templates").mkdir()
    return paths.discover(str(tmp_path))


def set_value(job, name, value, turn=1):
    entry = ValueEntry(value=value, entered=value, source=ValueSource(SourceKind.USER))
    ev = events.append(job, "value_set", at=NOW, turn=turn, path=name, entry=entry)
    entry.seq, entry.turn = ev.seq, turn
    job.scalars[name] = entry


def new_job(proj, pack="Bonterms_Mutual_NDA", **values):
    job = store.create(proj, pack=pack, today=TODAY)
    for k, v in values.items():
        set_value(job, k, v)
    store.save(proj, job)
    return job


# --- create -------------------------------------------------------------------


@pytest.mark.req("ENG-19")
def test_create_numbers_ids_and_reserves_the_folder(proj):
    a = store.create(proj, pack="Bonterms_Mutual_NDA", today=TODAY)
    b = store.create(proj, pack="Bonterms_Mutual_NDA", today=TODAY)
    assert (a.job_id, b.job_id) == (
        "bonterms_mutual_nda_2026-12-01_01",
        "bonterms_mutual_nda_2026-12-01_02",
    )
    assert (proj.output / a.job_id).is_dir()
    assert not paths.job_file(proj, a.job_id).exists()  # create writes nothing
    (proj.output / "bonterms_mutual_nda_2026-12-01_09").mkdir()
    c = store.create(proj, pack="Bonterms_Mutual_NDA", today=TODAY)
    assert c.job_id.endswith("_10")
    assert store.create(proj, pack="Other", today="2026-12-02").job_id == (
        "other_2026-12-02_01"
    )


@pytest.mark.req("ENG-19")
def test_create_identity_and_first_event(proj):
    job = store.create(proj, pack="NDA", today=TODAY)
    assert len(job.job_uid) == 32 and int(job.job_uid, 16) >= 0
    expected = base64.b32encode(bytes.fromhex(job.job_uid)).decode()[:4]
    assert job.terminator == "COQUILL_END_" + expected
    assert job.schema == JOB_SCHEMA and job.created_at == NOW
    ev = job.events[0]
    assert (ev.seq, ev.kind) == (1, "job_created")
    assert ev.data == {"job_id": job.job_id, "job_uid": job.job_uid, "pack": "NDA"}
    other = store.create(proj, pack="NDA", today=TODAY)
    assert other.job_uid != job.job_uid


# --- load / save --------------------------------------------------------------


@pytest.mark.req("ENG-5", "GEN-7")
def test_save_then_load_returns_every_value_and_source(proj):
    job = new_job(proj, client_name="Merlion Robotics Pte. Ltd.", fee="S$ 12,000")
    back = store.load(proj, job.job_id)
    assert back == job
    assert back.scalars["fee"].source.kind == SourceKind.USER
    text = paths.job_file(proj, job.job_id).read_text(encoding="utf-8")
    assert text.endswith("\n") and json.loads(text)["schema"] == JOB_SCHEMA


@pytest.mark.req("ENG-19")
def test_load_errors(proj):
    with pytest.raises(ModeError):
        store.load(proj, "author/NDA")
    with pytest.raises(JobNotFound):
        store.load(proj, "nda_2026-12-01_07")
    with pytest.raises(JobNotFound):
        store.load(proj, "../../etc/passwd")
    job = new_job(proj, a="1")
    path = paths.job_file(proj, job.job_id)
    for damage in (b"{not json", b'{"schema": "other/1"}', b"[]", b""):
        path.write_bytes(damage)
        with pytest.raises(InputRefused):
            store.load(proj, job.job_id)
    raw = json.loads(json.dumps({"schema": JOB_SCHEMA, "job_id": job.job_id}))
    raw["surprise"] = 1
    path.write_text(json.dumps(raw))
    with pytest.raises(InputRefused):
        store.load(proj, job.job_id)


@pytest.mark.req("ENG-5", "ENG-19")
@pytest.mark.parametrize("how", ["truncated", "altered", "reordered"])
def test_save_refuses_a_log_that_does_not_extend_the_disk(proj, how):
    job = new_job(proj, a="1", b="2", c="3")
    path = paths.job_file(proj, job.job_id)
    before = path.read_bytes()
    stale = store.load(proj, job.job_id)
    if how == "truncated":
        del stale.events[-1]
    elif how == "altered":
        stale.events[-1].data["path"] = "z"
    else:
        stale.events[1], stale.events[2] = stale.events[2], stale.events[1]
    with pytest.raises(StateConflict) as err:
        store.save(proj, stale)
    assert err.value.exit_code == 12
    assert path.read_bytes() == before


@pytest.mark.req("ENG-5")
def test_save_accepts_an_extended_log_and_bumps_updated_at(proj, monkeypatch):
    job = new_job(proj, a="1")
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T10:00:00Z")
    set_value(job, "b", "2", turn=2)
    store.save(proj, job)
    back = store.load(proj, job.job_id)
    assert [e.seq for e in back.events] == [1, 2, 3]
    assert back.updated_at == "2026-12-01T10:00:00Z" and back.created_at == NOW


@pytest.mark.req("ENG-19")
def test_save_refuses_another_job_with_the_same_id(proj):
    job = new_job(proj, a="1")
    impostor = store.load(proj, job.job_id)
    impostor.job_uid = "f" * 32
    with pytest.raises(StateConflict):
        store.save(proj, impostor)


# --- open_job and the lock ----------------------------------------------------


@pytest.mark.req("ENG-19")
def test_open_job_holds_the_lock(proj):
    job = new_job(proj, a="1")
    with store.open_job(proj, job.job_id, command="set") as held:
        set_value(held, "b", "2", turn=2)
        with pytest.raises(LockedError):
            with store.open_job(proj, job.job_id, command="set"):
                pass
        assert store.load(proj, job.job_id).job_id == job.job_id  # reads unlocked
        store.save(proj, held)
    assert not (proj.output / job.job_id / f"{job.job_id}.job.json.lock").exists()
    with pytest.raises(JobNotFound):
        with store.open_job(proj, "nda_2026-12-01_55", command="set"):
            pass
    assert not (proj.output / "nda_2026-12-01_55").exists()


@pytest.mark.req("ENG-19", "ENG-5")
def test_open_job_breaks_a_dead_sessions_lock_and_records_it(proj):
    job = new_job(proj, a="1")
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    lock = proj.output / job.job_id / f"{job.job_id}.job.json.lock"
    lock.write_text(
        json.dumps(
            {"pid": proc.pid, "host": socket.gethostname(), "at": NOW, "command": "set"}
        )
    )
    with store.open_job(proj, job.job_id, command="set") as held:
        assert held.events[-1].kind == "resumed"
        assert held.events[-1].data["stale_lock"]["pid"] == proc.pid
        store.save(proj, held)
    assert store.load(proj, job.job_id).events[-1].kind == "resumed"


# --- listing and start replay -------------------------------------------------


# --- temp files a killed command left (DESIGN.md §9.8) -------------------------

DEAD_PID = 2**22 + 12345  # above any pid a test machine hands out


def leftover(folder, target, pid=DEAD_PID, rand="0a1b2c3d", data="left behind"):
    path = folder / f"{target}.tmp-{pid}-{rand}"
    path.write_text(data)
    return path


@pytest.mark.req("ENG-5")
def test_open_job_removes_temp_files_of_the_job_file_and_the_record(proj):
    job = new_job(proj, a="1")
    folder = proj.output / job.job_id
    state = f"{job.job_id}.job.json"
    mine = [
        leftover(folder, state),
        leftover(folder, state, pid=os.getpid(), rand="ffffffff"),
        leftover(folder, "record.md"),
        leftover(folder, "record.json"),
    ]
    assert store.load(proj, job.job_id) == job  # reading removes nothing
    assert all(p.exists() for p in mine)
    with store.open_job(proj, job.job_id, command="set") as held:
        assert not [p.name for p in mine if p.exists()]
        store.save(proj, held)
    assert sorted(p.name for p in folder.iterdir()) == [state]


@pytest.mark.req("ENG-5")
def test_open_job_leaves_every_other_file_alone(proj):
    job = new_job(proj, a="1")
    folder = proj.output / job.job_id
    state = f"{job.job_id}.job.json"
    (folder / "inbox").mkdir()
    kept = [
        leftover(folder, "compiled.json"),  # written without the lock
        leftover(folder, "notes"),  # the user's own
        leftover(folder, "Advice.docx"),
        leftover(folder / "inbox", state),  # not directly in the folder
        folder / f"{state}.tmp-1-abcd",  # not the engine's shape
        folder / f"{state}.tmp-1-0A1B2C3D",
        folder / f"{state}.tmp-x-0a1b2c3d",
        folder / f"{state}.tmp-1-0a1b2c3d.bak",
        folder / f"x{state}.tmp-1-0a1b2c3d",
    ]
    for p in kept[4:]:
        p.write_text("not ours")
    a_folder = folder / f"{state}.tmp-{DEAD_PID}-00000000"
    a_folder.mkdir()
    with store.open_job(proj, job.job_id, command="set"):
        pass
    assert all(p.exists() for p in kept) and a_folder.is_dir()
    other = new_job(proj, pack="Other", a="2")
    in_other = leftover(proj.output / other.job_id, f"{other.job_id}.job.json")
    assert store.clear_leftovers(proj, job.job_id) == []
    assert in_other.exists()  # another job's folder is that job's business


@pytest.mark.req("ENG-5", "ENG-19")
def test_a_lock_temp_file_goes_only_when_its_writer_is_gone(proj):
    """A command still waiting for the lock may own a temp file of the lock:
    it is removed by the rule that breaks a lock, never just for being there."""
    job = new_job(proj, a="1")
    folder = proj.output / job.job_id
    lock = f"{job.job_id}.job.json.lock"
    dead = leftover(folder, lock)
    live = leftover(folder, lock, pid=os.getpid(), rand="11111111")
    old = leftover(folder, lock, pid=os.getpid(), rand="22222222")
    long_ago = old.stat().st_mtime - util.STALE_LOCK_SECONDS - 60
    os.utime(old, (long_ago, long_ago))
    with store.open_job(proj, job.job_id, command="set"):
        assert not dead.exists() and not old.exists()
        assert live.exists()
    assert live.exists()


@pytest.mark.req("ENG-5")
def test_a_temp_file_that_cannot_be_removed_does_not_fail_the_command(
    proj, monkeypatch
):
    job = new_job(proj, a="1")
    stuck = leftover(proj.output / job.job_id, f"{job.job_id}.job.json")

    real = type(stuck).unlink

    def refuse(self, *a, **k):
        if self.name == stuck.name:
            raise PermissionError(13, "not permitted", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(type(stuck), "unlink", refuse)
    with store.open_job(proj, job.job_id, command="set") as held:
        set_value(held, "b", "2")
        store.save(proj, held)
    monkeypatch.undo()
    assert stuck.exists()
    assert "b" in store.load(proj, job.job_id).scalars


@pytest.mark.req("GEN-14", "ENG-5")
def test_import_removes_temp_files_too(proj, tmp_path):
    job = new_job(proj, a="1")
    folder = proj.output / job.job_id
    left = leftover(folder, f"{job.job_id}.job.json")
    attached = tmp_path / "attached.job.json"
    attached.write_bytes((folder / f"{job.job_id}.job.json").read_bytes())
    assert store.import_job_file(proj, attached) == job
    assert not left.exists()


@pytest.mark.req("ENG-5")
def test_temp_file_names_are_recognised_exactly():
    assert util.temp_file_of("a.job.json.tmp-12-0a1b2c3d") == ("a.job.json", 12)
    assert util.temp_file_of("a.job.json.lock.tmp-7-ffffffff") == ("a.job.json.lock", 7)
    for name in (
        "a.job.json",
        "a.job.json.tmp-12-0a1b2c3",
        "a.job.json.tmp-12-0a1b2c3d4",
        "a.job.json.tmp--0a1b2c3d",
        ".tmp-12-0a1b2c3d",
        "a.job.json.tmp-12-0a1b2c3d\n",
    ):
        assert util.temp_file_of(name) is None, name


@pytest.mark.req("ENG-19", "ENG-21")
def test_list_jobs_is_sorted_and_skips_non_jobs(proj):
    b = new_job(proj, pack="beta")
    a = new_job(proj, pack="alpha")
    store.create(proj, pack="gamma", today=TODAY)  # reserved, never saved
    (proj.output / "notes").mkdir()
    (proj.output / "readme.txt").write_text("x")
    assert [j.job_id for j in store.list_jobs(proj)] == [a.job_id, b.job_id]


@pytest.mark.req("ENG-19")
def test_find_replayable_start(proj):
    job = store.create(proj, pack="NDA", today=TODAY)
    job.start_fingerprint = "fp1"
    job.turns["1"] = TurnRecord(
        n=1, body_sha256="x", first_seq=1, last_seq=1, response={}
    )
    store.save(proj, job)
    assert store.find_replayable_start(proj, "fp1").job_id == job.job_id
    assert store.find_replayable_start(proj, "fp2") is None
    assert store.find_replayable_start(proj, "") is None
    job.turns["2"] = TurnRecord(
        n=2, body_sha256="y", first_seq=2, last_seq=2, response={}
    )
    store.save(proj, job)
    assert store.find_replayable_start(proj, "fp1") is None
    del job.turns["2"]
    job.status = JobStatus.CANCELLED
    store.save(proj, job)
    assert store.find_replayable_start(proj, "fp1") is None


# --- import (resume <file>) ---------------------------------------------------


@pytest.fixture
def other_root(tmp_path):
    root = tmp_path / "elsewhere"
    root.mkdir()
    return paths.discover(str(root))


@pytest.mark.req("GEN-7", "GEN-14")
def test_import_copies_the_attached_file_with_nothing_lost(proj, other_root):
    job = new_job(proj, client="Merlion", note="Line one\nline two — ünïcode")
    attached = paths.job_file(proj, job.job_id)
    got = store.import_job_file(other_root, attached)
    assert got == job
    assert paths.job_file(other_root, job.job_id).read_bytes() == attached.read_bytes()
    assert store.load(other_root, job.job_id) == job


@pytest.mark.req("GEN-7", "GEN-14")
def test_import_keeps_the_longer_log(proj, other_root):
    job = new_job(proj, a="1")
    old_copy = paths.job_file(proj, job.job_id).read_bytes()
    store.import_job_file(other_root, paths.job_file(proj, job.job_id))
    set_value(job, "b", "2", turn=2)
    store.save(proj, job)
    newer = paths.job_file(proj, job.job_id)
    store.import_job_file(other_root, newer)  # newer file: replaces
    assert len(store.load(other_root, job.job_id).events) == 3
    stale = other_root.root / "stale.job.json"
    stale.write_bytes(old_copy)
    target = paths.job_file(other_root, job.job_id)
    before = target.read_bytes()
    with pytest.raises(InputRefused) as err:
        store.import_job_file(other_root, stale)
    assert "newer" in err.value.message and target.read_bytes() == before
    assert store.import_job_file(other_root, newer) == store.load(
        other_root, job.job_id
    )  # same log again: no-op


@pytest.mark.req("GEN-14", "ENG-19")
def test_import_refuses_a_different_job_with_the_same_id(proj, other_root):
    """Without a folder every session numbers from _01: ids collide."""
    mine = new_job(other_root, pack="NDA", a="mine")
    theirs = new_job(proj, pack="NDA", a="theirs")
    assert mine.job_id == theirs.job_id
    target = paths.job_file(other_root, mine.job_id)
    before = target.read_bytes()
    with pytest.raises(InputRefused) as err:
        store.import_job_file(other_root, paths.job_file(proj, theirs.job_id))
    assert "different job" in err.value.message and target.read_bytes() == before


@pytest.mark.req("GEN-14")
def test_import_refuses_what_is_not_a_job_file(other_root, tmp_path):
    with pytest.raises(FileMissing):
        store.import_job_file(other_root, tmp_path / "absent.job.json")
    bad = tmp_path / "bad.job.json"
    for content in (b"\x00\xff", b"{}", b'{"schema": "coquill.job/1", "job_id": "x"}'):
        bad.write_bytes(content)
        with pytest.raises(InputRefused):
            store.import_job_file(other_root, bad)
    assert not other_root.output.exists()


@pytest.mark.req("GEN-14")
def test_import_of_a_diverged_log_is_refused(proj, other_root):
    job = new_job(proj, a="1")
    store.import_job_file(other_root, paths.job_file(proj, job.job_id))
    here = store.load(other_root, job.job_id)
    set_value(here, "b", "folder", turn=2)
    store.save(other_root, here)
    set_value(job, "b", "attached", turn=2)
    set_value(job, "c", "more", turn=3)
    store.save(proj, job)
    with pytest.raises(InputRefused) as err:
        store.import_job_file(other_root, paths.job_file(proj, job.job_id))
    assert "diverged" in err.value.message


# --- purge (ENG-21) -----------------------------------------------------------


def files_of(root):
    return sorted(p for p in root.rglob("*"))


@pytest.mark.req("ENG-21")
def test_purge_removes_every_file_of_the_job(proj):
    job = new_job(proj, a="1")
    folder = proj.output / job.job_id
    (folder / "inbox").mkdir()
    (folder / "inbox" / "body.txt").write_text("!end\n")
    (folder / "compiled.json").write_text("{}")
    (folder / f"{job.job_id}.job.json.tmp-1-abcd").write_text("torn")
    (folder / "out.docx").write_bytes(b"PK")
    keep = new_job(proj, pack="Other", a="2")
    preview = store.purge(proj, job.job_id, dry_run=True)
    assert folder.is_dir() and preview == sorted(preview)
    assert folder in preview and folder / "inbox" / "body.txt" in preview
    removed = store.purge(proj, job.job_id, dry_run=False)
    assert removed == preview
    assert not folder.exists()
    assert not [p for p in proj.root.rglob("*") if job.job_id in str(p)]
    assert store.load(proj, keep.job_id) == keep
    with pytest.raises(JobNotFound):
        store.purge(proj, job.job_id, dry_run=False)


@pytest.mark.req("ENG-21")
def test_purge_a_workspace(proj):
    ws = proj.authoring / "Bonterms_Mutual_NDA"
    (ws / "sources").mkdir(parents=True)
    (ws / "workspace.json").write_text("{}")
    (ws / "sources" / "s1.docx").write_bytes(b"PK")
    removed = store.purge(proj, "author/Bonterms_Mutual_NDA", dry_run=False)
    assert ws / "sources" / "s1.docx" in removed and not ws.exists()
    assert proj.authoring.is_dir()
    with pytest.raises(WorkspaceNotFound):
        store.purge(proj, "author/Bonterms_Mutual_NDA", dry_run=False)


@pytest.mark.req("ENG-21")
@pytest.mark.parametrize(
    "ident",
    [
        "..",
        "../x",
        "/etc",
        "output",
        "templates",
        "author/..",
        "author/a/b",
        "nda_2026-12-01_01/..",
        "nda_2026-12-01_01\n",
        "",
        "NDA_2026-12-01_01",
    ],
)
def test_purge_refuses_what_is_not_an_id(proj, ident):
    new_job(proj, pack="nda")
    with pytest.raises(UsageError):
        store.purge(proj, ident, dry_run=False)
    assert (proj.output / "nda_2026-12-01_01").is_dir()
    assert proj.templates.is_dir()


@pytest.mark.req("ENG-21")
def test_purge_refuses_folders_that_are_not_ours(proj, tmp_path):
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "client.docx").write_bytes(b"PK")
    proj.output.mkdir(exist_ok=True)
    (proj.output / "nda_2026-12-01_03").symlink_to(outside, target_is_directory=True)
    with pytest.raises(StateConflict):
        store.purge(proj, "nda_2026-12-01_03", dry_run=False)
    assert (outside / "client.docx").exists()
    stray = proj.output / "nda_2026-12-01_04"
    stray.mkdir()
    (stray / "client.docx").write_bytes(b"PK")
    with pytest.raises(StateConflict):
        store.purge(proj, "nda_2026-12-01_04", dry_run=False)
    assert (stray / "client.docx").exists()
    ws = proj.authoring / "NDA"
    ws.mkdir(parents=True)
    (ws / "draft.docx").write_bytes(b"PK")
    with pytest.raises(StateConflict):
        store.purge(proj, "author/NDA", dry_run=False)
    empty = proj.output / "nda_2026-12-01_05"  # a create that never saved
    empty.mkdir()
    assert store.purge(proj, "nda_2026-12-01_05", dry_run=False) == [empty]
    assert not empty.exists()


# --- purge of a folder a killed start or fill left (DESIGN.md §9.8) -------------

KILLED = "nda_2026-12-01_07"


def lock_record(pid):
    return json.dumps(
        {"pid": pid, "host": socket.gethostname(), "at": NOW, "command": "start"}
    )


def killed_folder(proj, *, lock_pid=DEAD_PID):
    """What a ``start`` killed at the rename leaves: a lock and a temp copy of
    the job file, and no job file."""
    folder = proj.output / KILLED
    folder.mkdir(parents=True)
    state = f"{KILLED}.job.json"
    if lock_pid is not None:
        (folder / f"{state}.lock").write_text(lock_record(lock_pid))
    leftover(folder, state, data='{"scalars": "the answers"}')
    return folder


def tree(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


@pytest.mark.req("ENG-21", "ENG-5")
def test_purge_takes_a_folder_a_killed_start_left(proj):
    folder = killed_folder(proj)
    state = f"{KILLED}.job.json"
    leftover(folder, f"{state}.lock", rand="99999999")  # its writer is gone
    staging = folder / ".nda_acme_2026-12-01_DRAFT.partial"
    staging.mkdir()
    (staging / "render.partial.docx").write_bytes(b"PK")
    keep = new_job(proj, pack="Other", a="2")
    with pytest.raises(JobNotFound):
        store.load(proj, KILLED)

    preview = store.purge(proj, KILLED, dry_run=True)
    assert folder.is_dir() and folder in preview
    assert staging / "render.partial.docx" in preview
    assert [p.name for p in preview if ".tmp-" in p.name]
    # the dry run broke the dead command's lock; the folder still qualifies
    assert not (folder / f"{state}.lock").exists()
    removed = store.purge(proj, KILLED, dry_run=False)
    assert removed == preview and not folder.exists()
    assert store.load(proj, keep.job_id) == keep


@pytest.mark.req("ENG-21")
def test_purge_takes_a_folder_holding_only_a_dead_lock(proj):
    folder = proj.output / KILLED
    folder.mkdir(parents=True)
    (folder / f"{KILLED}.job.json.lock").write_text(lock_record(DEAD_PID))
    assert store.purge(proj, KILLED, dry_run=False) == [folder]
    assert not folder.exists()


def _a_document(folder):
    (folder / "nda_acme_2026-12-01.docx").write_bytes(b"PK")


def _the_record(folder):
    (folder / "record.md").write_text("# Record")


def _an_inbox(folder):
    (folder / "inbox").mkdir()


def _another_jobs_temp_file(folder):
    leftover(folder, "nda_2026-12-01_08.job.json")


def _a_live_commands_lock_temp_file(folder):
    leftover(folder, f"{KILLED}.job.json.lock", pid=os.getpid())


def _a_link_named_like_a_temp_file(folder):
    target = folder.parent.parent / "precious.docx"
    target.write_bytes(b"PK")
    (folder / f"{KILLED}.job.json.tmp-{DEAD_PID}-aaaaaaaa").symlink_to(target)


def _a_folder_named_like_a_temp_file(folder):
    (folder / f"{KILLED}.job.json.tmp-{DEAD_PID}-bbbbbbbb").mkdir()


def _a_staging_name_that_is_a_file(folder):
    (folder / ".nda.partial").write_text("not a folder")


def _a_staging_name_that_is_a_link(folder):
    target = folder.parent.parent / "precious"
    target.mkdir()
    (target / "client.docx").write_bytes(b"PK")
    (folder / ".nda.partial").symlink_to(target, target_is_directory=True)


def _a_partial_name_without_the_dot(folder):
    (folder / "chapter.partial").mkdir()


def _a_temp_file_of_the_wrong_shape(folder):
    (folder / f"{KILLED}.job.json.tmp-1-abcd").write_text("not the engine's shape")


@pytest.mark.req("ENG-21")
@pytest.mark.parametrize(
    "extra",
    [
        _a_document,
        _the_record,
        _an_inbox,
        _another_jobs_temp_file,
        _a_live_commands_lock_temp_file,
        _a_link_named_like_a_temp_file,
        _a_folder_named_like_a_temp_file,
        _a_staging_name_that_is_a_file,
        _a_staging_name_that_is_a_link,
        _a_partial_name_without_the_dot,
        _a_temp_file_of_the_wrong_shape,
    ],
    ids=lambda f: f.__name__.strip("_"),
)
@pytest.mark.parametrize("dry_run", [True, False])
def test_purge_still_refuses_a_killed_folder_holding_anything_else(
    proj, extra, dry_run
):
    """One name off the list and the folder is not provably ours: nothing in
    it is removed, the dead lock included."""
    folder = killed_folder(proj)
    extra(folder)
    before = tree(proj.root)  # the folder, and what its links point at
    with pytest.raises(StateConflict) as err:
        store.purge(proj, KILLED, dry_run=dry_run)
    assert "not a CoQuill folder" in err.value.message
    assert tree(proj.root) == before


@pytest.mark.req("ENG-21", "ENG-19")
def test_purge_waits_for_a_start_still_running_in_the_folder(proj):
    folder = killed_folder(proj, lock_pid=os.getpid())  # alive: not killed at all
    before = tree(folder)
    for dry_run in (True, False):
        with pytest.raises(LockedError):
            store.purge(proj, KILLED, dry_run=dry_run)
    assert tree(folder) == before


@pytest.mark.req("ENG-21")
def test_purge_refuses_a_folder_that_became_a_job_while_it_waited(proj, monkeypatch):
    """Checked again once the lock is held: a job saved in the meantime is a
    job, not a killed command's leftovers."""
    folder = killed_folder(proj, lock_pid=None)
    real_enter = util.FileLock.__enter__

    def enter(self):
        got = real_enter(self)
        (folder / f"{KILLED}.job.json").write_text("{}")
        return got

    monkeypatch.setattr(util.FileLock, "__enter__", enter)
    before = tree(folder)
    with pytest.raises(StateConflict) as err:
        store.purge(proj, KILLED, dry_run=False)
    assert "changed while purge was starting" in err.value.message
    assert tree(folder) == sorted(before + [f"{KILLED}.job.json"])


@pytest.mark.req("ENG-21")
def test_purge_of_a_workspace_without_its_file_is_as_strict_as_before(proj):
    ws = proj.authoring / "NDA"
    ws.mkdir(parents=True)
    left = leftover(ws, "workspace.json")
    with pytest.raises(StateConflict):
        store.purge(proj, "author/NDA", dry_run=False)
    assert left.exists()


@pytest.mark.req("ENG-21", "ENG-19")
def test_purge_waits_for_a_job_in_use(proj):
    job = new_job(proj, a="1")
    with store.open_job(proj, job.job_id, command="set"):
        with pytest.raises(LockedError):
            store.purge(proj, job.job_id, dry_run=False)
    assert paths.job_file(proj, job.job_id).exists()


@pytest.mark.req("ENG-21")
def test_status_can_tell_stale_jobs_from_the_listing(proj, monkeypatch):
    """The store exposes updated_at and status for `status` to judge staleness."""
    old = new_job(proj, pack="old", a="1")
    monkeypatch.setenv("COQUILL_NOW", "2026-12-20T09:30:00Z")
    fresh = new_job(proj, pack="fresh", a="1")
    listed = {j.job_id: j.updated_at for j in store.list_jobs(proj)}
    assert listed[old.job_id] < listed[fresh.job_id]


@pytest.mark.req("GEN-14")
def test_import_refuses_bad_turn_numbers(proj, other_root, tmp_path):
    job = new_job(proj, a="1")
    raw = json.loads(paths.job_file(proj, job.job_id).read_text(encoding="utf-8"))
    raw["turns"] = {
        "one": {
            "n": 1,
            "body_sha256": "x",
            "first_seq": 1,
            "last_seq": 1,
            "response": {},
        }
    }
    bad = tmp_path / "bad_turns.job.json"
    bad.write_text(json.dumps(raw))
    with pytest.raises(InputRefused):
        store.import_job_file(other_root, bad)
