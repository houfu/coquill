"""T3: "The engine is the only writer of job state, values and records. The
model's only permitted file is a ``set`` input file where the shell requires
one." Measured as the PRD says: a diff of the project folder after a whole
interview run in subprocesses, against the allow-list of DESIGN.md §1 R9.

Allow-list as tested (paths relative to the project root):

* ``output/<job_id>/**``: the job folder (job file, outputs, record, the
  job's ``inbox/``, a fallback ``compiled.json``);
* ``templates/<pack>/.coquill/**``: the pack's compiled cache;
* ``.coquill/cache/**``: the fallback cache;
* ``.coquill/notice.json``: the notice acknowledgement;
* ``.coquill/scratch``: the scratch marker;
* ``.coquill/inbox/**``: bodies of jobless commands (``find``, ``start``).

The model writes only ``--in`` files, and only inside an inbox; the engine
deletes each one it ingested. Nothing outside the allow-list is created,
changed or deleted, and the template files are never touched.
"""

from __future__ import annotations

import re

import pytest

ALLOWED = [
    r"output/[a-z0-9][a-z0-9_]*_\d{4}-\d{2}-\d{2}_\d{2,}/.+",
    r"templates/[^/]+/\.coquill/.+",
    r"\.coquill/cache/.+",
    r"\.coquill/notice\.json",
    r"\.coquill/scratch",
    r"\.coquill/inbox/.+",
]
MODEL_INBOXES = [r"output/[^/]+/inbox/[^/]+", r"\.coquill/inbox/[^/]+"]


def allowed(rel: str) -> bool:
    return any(re.fullmatch(p, rel) for p in ALLOWED)


@pytest.mark.req("T3", "GEN-1")
def test_whole_interview_writes_only_allowed_paths(tmp_path, d_kit):
    root = d_kit.project(tmp_path, ("small", "spike1"))
    (root / "README.txt").write_text("the user's own file\n", encoding="utf-8")
    before = d_kit.snapshot_tree(root)
    eng = d_kit.Engine(root)

    eng("find", body="services agreement\n!end\n", via="file", in_name="find.txt")
    eng("notice", "--role", "lawyer")
    s = eng(
        "start",
        "small",
        body="!from user\nclient_name: Baker & Finch\n!end\n",
        via="file",
        in_name="start.txt",
    )
    job = s.job
    eng(
        "set",
        job,
        body="!turn 2\nprovider_name: Acme\n!quote governing_law: Singapore\n"
        "governing_law: singapore\nseat_city: Singapore\n!end\n",
        via="file",
    )
    eng(
        "set",
        job,
        body="!turn 3\n!pending fee: asking\n!end\n",
        via="heredoc",
        terminator=s.terminator,
    )
    eng("explain", job, "fee")
    eng("status")
    eng("status", job)
    eng("skip", job, "notes")
    eng(
        "set",
        job,
        body="!turn 4\nfee: 5000\n!quote include_confidentiality: none\n"
        "include_confidentiality: no\nmilestones[+].title: Survey\n"
        "milestones[-1].due_date: 1 Mar 2027\n!end\n",
    )
    eng("undo", job)
    eng(
        "set",
        job,
        body="!turn 5\nfee: 5000\n!quote include_confidentiality: none\n"
        "include_confidentiality: no\nmilestones[+].title: Survey\n"
        "milestones[-1].due_date: 1 Mar 2027\n!end\n",
    )
    eng("status", job, "--table", "1")
    assert eng("finish", job, "--no-pdf").state == "done"
    eng("reopen", job)
    second = eng("start", "consulting_agreement", "--from-job", job).job
    eng("cancel", second)

    after = d_kit.snapshot_tree(root)
    created_or_changed = sorted(
        p for p in after if p not in before or after[p] != before[p]
    )
    deleted = sorted(p for p in before if p not in after)
    assert created_or_changed, "the run wrote nothing?"
    bad = [p for p in created_or_changed if not allowed(p)]
    assert bad == [], bad
    assert deleted == []
    # the templates themselves and the user's own file are untouched
    for p, digest in before.items():
        if not p.startswith("templates/") or "/.coquill/" not in p:
            assert after.get(p) == digest, p
    # the model's files: inbox only, every one consumed by the engine
    model = [f.relative_to(root).as_posix() for f in eng.model_files]
    assert len(model) == 3
    for rel in model:
        assert any(re.fullmatch(p, rel) for p in MODEL_INBOXES), rel
        assert rel not in after, f"{rel} was not consumed"
    # no lock or temporary file is left behind
    assert not [p for p in after if p.endswith(".lock") or ".tmp-" in p]
    assert f"output/{job}/{job}.job.json" in after
    assert f"output/{second}/record.md" in after
