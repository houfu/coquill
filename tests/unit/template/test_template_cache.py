"""ENG-8 / D13: the compiled cache is keyed by content hash and engine
version; it is written beside the job file when the pack is read-only; a
changed engine version or template invalidates it; mtime is never consulted."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import a2_fakes as F
import pytest

import coquill_engine
from coquill_engine import word
from coquill_engine.errors import LintErrors
from coquill_engine.schema._base import dumps, loads
from coquill_engine.schema.compiled import CompiledTemplate
from coquill_engine.template import cache
from coquill_engine.template.compiler import compile_pack
from coquill_engine.template.pack import load_pack


class Reader:
    """A fake reader over a text 'template' (one paragraph per line)."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, path):
        self.calls += 1
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        src = F.body(*lines)
        src.path = str(path)
        return src


@pytest.fixture
def reader(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T00:00:00Z")
    r = Reader()
    monkeypatch.setattr(word, "reader_for", lambda: r)
    return r


def make_pack(root: Path, text: str = "Hello {{ client_name }}"):
    d = root / "templates" / "nda"
    d.mkdir(parents=True)
    (d / "nda.docx").write_text(text, encoding="utf-8")
    return load_pack("nda", [root / "templates"])


@pytest.mark.req("ENG-8", "D13")
def test_cache_key_inputs(monkeypatch):
    k = cache.cache_key("t" * 64, None)
    assert k == cache.cache_key("t" * 64, None)
    assert k != cache.cache_key("u" * 64, None)
    assert k != cache.cache_key("t" * 64, "o" * 64)
    monkeypatch.setattr(coquill_engine, "ENGINE_VERSION", "4.0.1")
    assert k != cache.cache_key("t" * 64, None)
    monkeypatch.setattr(coquill_engine, "COMPILED_SCHEMA", "coquill.compiled/99")
    assert k != cache.cache_key("t" * 64, None)


@pytest.mark.req("ENG-8", "D13")
def test_hit_needs_no_reader_and_ignores_mtime(tmp_path, reader, monkeypatch):
    p = make_pack(tmp_path)
    first = compile_pack(p)
    assert reader.calls == 1
    cached = p.dir / ".coquill" / "compiled.json"
    assert cached.is_file()
    assert loads(CompiledTemplate, cached.read_text(encoding="utf-8")) == first

    # mtime moved both ways, content unchanged: still a hit, no reader at all
    def boom():
        raise AssertionError("reader called on a cache hit")

    monkeypatch.setattr(word, "reader_for", boom)
    for when in (1_000_000_000, 4_000_000_000):
        os.utime(p.template, (when, when))
        os.utime(cached, (when - 10**8, when - 10**8))
        assert compile_pack(p) == first

    # content changed with the old mtime restored: a miss
    monkeypatch.setattr(word, "reader_for", lambda: reader)
    st = p.template.stat()
    p.template.write_text("Hello {{ consultant_name }}", encoding="utf-8")
    os.utime(p.template, (st.st_atime, st.st_mtime))
    second = compile_pack(p)
    assert reader.calls == 2 and list(second.fields) == ["consultant_name"]


@pytest.mark.req("ENG-8", "D13")
def test_engine_version_change_invalidates(tmp_path, reader, monkeypatch):
    p = make_pack(tmp_path)
    compile_pack(p)
    compile_pack(p)
    assert reader.calls == 1
    monkeypatch.setattr(coquill_engine, "ENGINE_VERSION", "4.0.0.dev1")
    again = compile_pack(p)
    assert reader.calls == 2
    assert again.cache_key == cache.cache_key(again.template.sha256, None)


@pytest.mark.req("ENG-8")
def test_read_only_pack_writes_beside_the_job_file(tmp_path, reader):
    p = make_pack(tmp_path)
    job_dir = tmp_path / "output" / "nda_2026-12-01_01"
    job_dir.mkdir(parents=True)
    os.chmod(p.dir, stat.S_IRUSR | stat.S_IXUSR)
    try:
        p = load_pack("nda", [tmp_path / "templates"])
        assert not p.writable
        compile_pack(p, cache_dirs=[job_dir])
        assert not (p.dir / ".coquill").exists()
        assert (job_dir / "compiled.json").is_file()
        compile_pack(p, cache_dirs=[job_dir])
        assert reader.calls == 1  # read back from the job folder
    finally:
        os.chmod(p.dir, stat.S_IRWXU)


@pytest.mark.req("ENG-8")
def test_root_cache_fallback_and_unwritable_locations(tmp_path, reader):
    p = make_pack(tmp_path)
    os.chmod(p.dir, stat.S_IRUSR | stat.S_IXUSR)
    try:
        p.writable = True  # claims writable; the write still falls through on OSError
        root_cache = tmp_path / ".coquill" / "cache"
        c = compile_pack(p, cache_dirs=[root_cache])
        assert (root_cache / f"{c.cache_key}.json").is_file()
    finally:
        os.chmod(p.dir, stat.S_IRWXU)
    assert cache.write_cache(c, []) is None  # nowhere writable: not an error


@pytest.mark.req("ENG-8", "D13")
def test_stale_or_corrupt_cache_is_a_miss(tmp_path, reader):
    p = make_pack(tmp_path)
    c = compile_pack(p)
    f = p.dir / ".coquill" / "compiled.json"
    f.write_text("{not json", encoding="utf-8")
    assert cache.read_cache(c.cache_key, [f]) is None
    other = loads(CompiledTemplate, dumps(c))
    other.cache_key = "0" * 64
    f.write_text(dumps(other), encoding="utf-8")
    assert cache.read_cache(c.cache_key, [f]) is None
    f.write_text('{"schema": "coquill.compiled/4", "unknown": 1}', encoding="utf-8")
    assert cache.read_cache(c.cache_key, [f]) is None
    compile_pack(p)
    assert reader.calls == 2


@pytest.mark.req("ENG-8", "ENG-2")
def test_errors_raise_and_are_never_cached(tmp_path, reader):
    p = make_pack(tmp_path, "{{ country_name(law) }}")
    with pytest.raises(LintErrors) as info:
        compile_pack(p)
    assert [f.code for f in info.value.details["findings"]] == ["TPL005"]
    c = compile_pack(p, allow_errors=True)
    assert [f.code for f in c.findings if f.severity.value == "error"] == ["TPL005"]
    assert not (p.dir / ".coquill" / "compiled.json").exists()


@pytest.mark.req("ENG-7", "ENG-8")
def test_overlay_type_conflict_raises_drift_conflict(tmp_path, reader):
    from coquill_engine.errors import DriftConflict

    p = make_pack(tmp_path, "{% for x in parties %}{{ x.name }}{% endfor %}")
    (p.dir / "coquill.yaml").write_text(
        'coquill: "3"\nfields:\n  parties: {type: date}\n', encoding="utf-8"
    )
    p = load_pack("nda", [tmp_path / "templates"])
    with pytest.raises(DriftConflict):
        compile_pack(p)
    c = compile_pack(p, allow_errors=True)
    assert "OVL004" in [f.code for f in c.findings]
    assert not (p.dir / ".coquill" / "compiled.json").exists()


@pytest.mark.req("ENG-8", "D13")
def test_compiler_digest_is_in_the_key(monkeypatch):
    d = cache.compiler_digest()
    assert len(d) == 64 and d == cache.compiler_digest()
    k = cache.cache_key("t" * 64, None)
    monkeypatch.setattr(cache, "compiler_digest", lambda: "0" * 64)
    assert cache.cache_key("t" * 64, None) != k


@pytest.mark.req("ENG-8", "D13")
def test_compiler_digest_reads_through_the_loader_from_an_archive(tmp_path):
    """Same digest from a zip archive (as ``coquill.pyz``) as from the tree;
    a one-byte change to a compiler module changes it."""
    import subprocess
    import sys
    import zipfile

    engine = Path(coquill_engine.__file__).resolve().parent

    def archive(name: str, patch: bool) -> Path:
        z = tmp_path / name
        with zipfile.ZipFile(z, "w") as zf:
            for f in sorted(engine.rglob("*.py")):
                data = f.read_bytes()
                if patch and f.name == "compiler.py":
                    data += b"\n# changed\n"
                zf.writestr("coquill_engine/" + f.relative_to(engine).as_posix(), data)
        return z

    def digest(path: Path) -> str:
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "from coquill_engine.template import cache;"
            "import coquill_engine; assert '.zip' in coquill_engine.__file__;"
            "print(cache.compiler_digest())"
        )
        out = subprocess.run(
            [sys.executable, "-I", "-c", code, str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()

    assert digest(archive("same.zip", False)) == cache.compiler_digest()
    assert digest(archive("patched.zip", True)) != cache.compiler_digest()
