"""paths: root discovery, connected vs scratch, ids (GEN-14, ENG-19)."""

from __future__ import annotations

import os
import sys

import pytest

from coquill_engine import paths


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("COQUILL_PROJECT", raising=False)
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:30:00Z")


@pytest.mark.req("GEN-14")
def test_folder_with_templates_is_connected(tmp_path):
    (tmp_path / "templates").mkdir()
    p = paths.discover(str(tmp_path))
    assert p.connected and p.root == tmp_path.resolve()
    assert p.output == tmp_path.resolve() / "output"
    assert p.inbox == tmp_path.resolve() / ".coquill" / "inbox"
    assert p.template_search == [tmp_path.resolve() / "templates"]
    assert not (tmp_path / ".coquill").exists()


@pytest.mark.req("GEN-14")
def test_scratch_decision_survives_start_creating_output(tmp_path):
    first = paths.discover(str(tmp_path))
    assert not first.connected
    assert (tmp_path / ".coquill" / "scratch").is_file()
    (tmp_path / "output" / "nda_2026-12-01_01").mkdir(parents=True)  # first start
    for _ in range(3):
        assert not paths.discover(str(tmp_path)).connected
    (tmp_path / "templates").mkdir()  # even a later templates/ does not flip it
    assert not paths.discover(str(tmp_path)).connected


@pytest.mark.req("GEN-14")
def test_existing_output_without_marker_is_connected(tmp_path):
    (tmp_path / "output").mkdir()
    assert paths.discover(str(tmp_path)).connected


@pytest.mark.req("GEN-14")
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_read_only_root_is_scratch_without_error(tmp_path):
    root = tmp_path / "ro"
    root.mkdir()
    root.chmod(0o555)
    try:
        p = paths.discover(str(root))
        assert not p.connected
        assert not (root / ".coquill").exists()
    finally:
        root.chmod(0o755)


@pytest.mark.req("GEN-14")
def test_root_order_project_env_ancestor_cwd(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    (project / "templates").mkdir(parents=True)
    deep = project / "a" / "b"
    deep.mkdir(parents=True)
    assert paths.discover(None, cwd=deep).root == project.resolve()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("COQUILL_PROJECT", str(other))
    assert paths.discover(None, cwd=deep).root == other.resolve()
    assert paths.discover(str(project), cwd=deep).root == project.resolve()
    monkeypatch.delenv("COQUILL_PROJECT")
    lone = tmp_path / "lone"
    lone.mkdir()
    # Nothing marks a root up the tree (tmp_path's ancestors are system
    # folders): the root is cwd itself.
    assert paths.discover(None, cwd=lone).root == lone.resolve()


@pytest.mark.req("ENG-19")
@pytest.mark.parametrize(
    "name,slug",
    [
        ("Bonterms_Mutual_NDA", "bonterms_mutual_nda"),
        ("consulting agreement (v2)", "consulting_agreement_v2"),
        ("--NDA--", "nda"),
        ("Société Générale", "soci_t_g_n_rale"),
        ("ÉÉÉ", "job"),
    ],
)
def test_pack_slug(name, slug):
    assert paths.pack_slug(name) == slug


@pytest.mark.req("ENG-19")
@pytest.mark.parametrize(
    "ident,kind",
    [
        ("nda_2026-11-29_01", "job"),
        ("bonterms_mutual_nda_2026-11-29_123", "job"),
        ("author/Bonterms_Mutual_NDA", "workspace"),
        ("author/nda.v2", "workspace"),
        ("NDA_2026-11-29_01", "invalid"),
        ("nda_2026-11-29_1", "invalid"),
        ("nda_2026-11-29_01\n", "invalid"),
        ("../nda_2026-11-29_01", "invalid"),
        ("output", "invalid"),
        ("author/..", "invalid"),
        ("author/a/b", "invalid"),
        ("author/", "invalid"),
        ("", "invalid"),
        (os.sep + "etc", "invalid"),
    ],
)
def test_classify_id(ident, kind):
    assert paths.classify_id(ident) == kind


@pytest.mark.req("ENG-19")
def test_well_known_locations(tmp_path):
    p = paths.discover(str(tmp_path))
    assert paths.job_file(p, "nda_2026-12-01_01") == (
        p.output / "nda_2026-12-01_01" / "nda_2026-12-01_01.job.json"
    )
    assert paths.workspace_dir(p, "author/NDA") == p.authoring / "NDA"


@pytest.mark.req("GEN-14")
def test_missing_root_is_never_created(tmp_path):
    ghost = tmp_path / "typo" / "project"
    p = paths.discover(str(ghost))
    assert not p.connected and not ghost.exists() and not (tmp_path / "typo").exists()


@pytest.mark.req("GEN-14")
def test_adding_a_template_pack_reconnects_a_scratch_root(tmp_path):
    marker = tmp_path / ".coquill" / "scratch"
    assert not paths.discover(str(tmp_path)).connected  # empty root
    assert marker.is_file()
    (tmp_path / "output" / "nda_2026-12-01_01").mkdir(parents=True)
    assert not paths.discover(str(tmp_path)).connected  # output/ appeared
    (tmp_path / "templates").mkdir()
    assert not paths.discover(str(tmp_path)).connected  # empty templates/
    pack = tmp_path / "templates" / "NDA"
    pack.mkdir()
    (pack / "~$NDA.docx").write_bytes(b"lock")  # Word's owner file is no pack
    assert not paths.discover(str(tmp_path)).connected
    (pack / "NDA.docx").write_bytes(b"PK")
    p = paths.discover(str(tmp_path))
    assert p.connected and not marker.exists()
    assert paths.discover(str(tmp_path)).connected


@pytest.mark.req("GEN-14")
def test_an_overlay_only_pack_also_reconnects(tmp_path):
    paths.discover(str(tmp_path))
    pack = tmp_path / "templates" / "NDA"
    pack.mkdir(parents=True)
    (pack / "coquill.yaml").write_text("schema: 3\n")
    assert paths.discover(str(tmp_path)).connected
    assert not (tmp_path / ".coquill" / "scratch").exists()
