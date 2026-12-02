"""Shared helpers for the WP-C3 render-pipeline tests (no fixtures here).

Templates are built from the spike 1 consulting agreement package (so they
carry real styles, core properties and a section), compiled with the real
reader and compiler, and filled from ``JobFile`` objects built in memory.
Outputs are read back with ``word.text.docx_to_text`` or zipfile+ElementTree.
"""

from __future__ import annotations

import datetime as dt
import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

from coquill_engine.schema.job import (
    JobFile,
    ListItem,
    SourceKind,
    ValueEntry,
    ValueSource,
    ValueState,
)

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
SPIKE1 = CORPUS / "spike1" / "pack"
BASE = SPIKE1 / "consulting_agreement.docx"
CE = CORPUS / "word_engineering" / "code_execution"
CC = CORPUS / "word_engineering" / "control_characters"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NOW = "2026-12-01T09:30:00Z"
TODAY = dt.date(2026, 12, 1)

SPIKE1_OVERLAY = """coquill: 3
fields:
  compensation_amount: {type: money, currency: SGD}
"""


def make_docx(out: Path, paras: list[str], *, raw: bool = False) -> Path:
    """A one-section .docx whose body is ``paras`` (one paragraph each)."""
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{p if raw else escape(p)}</w:t>'
        "</w:r></w:p>"
        for p in paras
    )
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{WNS}"><w:body>{body}<w:sectPr/></w:body>'
        "</w:document>"
    )
    with zipfile.ZipFile(BASE) as zin, zipfile.ZipFile(out, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                data = doc.encode("utf-8")
            zout.writestr(info, data)
    return out


def compile_docx(
    template: Path, overlay: str | None = None, *, tmp: Path | None = None
):
    """Real reader + compiler; ``overlay`` is coquill.yaml text."""
    from coquill_engine import word
    from coquill_engine.template.compiler import compile_source
    from coquill_engine.template.overlay import load_overlay

    ov = None
    sha = None
    if overlay is not None:
        path = (tmp or template.parent) / "coquill.yaml"
        path.write_text(overlay, encoding="utf-8")
        ov, findings = load_overlay(path)
        bad = [f for f in findings if f.severity.value == "error"]
        assert not bad, [(f.code, f.message) for f in bad]
        sha = "0" * 64
    source = word.reader_for()(template)
    compiled = compile_source(source, ov, pack_name=template.stem, overlay_sha256=sha)
    compiled.template.sha256 = source.sha256
    compiled.template.file = template.name
    return compiled


def entry(
    value,
    *,
    state: ValueState = ValueState.SET,
    kind: SourceKind = SourceKind.USER,
    entered: str | None = None,
    reason: str | None = None,
) -> ValueEntry:
    return ValueEntry(
        value=value,
        entered=(
            entered if entered is not None else (None if value is None else str(value))
        ),
        source=ValueSource(kind),
        state=state,
        reason=reason,
    )


def job_with(scalars: dict | None = None, lists: dict | None = None, **kw) -> JobFile:
    job = JobFile(
        job_id=kw.pop("job_id", "test_2026-12-01_01"),
        job_uid="0" * 32,
        engine_version="4.0.0",
        **kw,
    )
    for name, value in (scalars or {}).items():
        job.scalars[name] = value if isinstance(value, ValueEntry) else entry(value)
    for name, rows in (lists or {}).items():
        job.lists[name] = [
            ListItem(
                uid=f"{i:08x}",
                fields={
                    a: v if isinstance(v, ValueEntry) else entry(v)
                    for a, v in row.items()
                },
            )
            for i, row in enumerate(rows)
        ]
    return job


def parsed(spec, text):
    """``text`` through the real parser, as ``fill`` would store it."""
    from coquill_engine.values.parse import parse_value

    if isinstance(text, bool):
        return ValueEntry(
            value=text,
            entered=str(text).lower(),
            source=ValueSource(SourceKind.ANSWERS),
        )
    r = parse_value(spec, text, today=TODAY)
    assert r.status == "ok", (spec.name, text, r.status, r.reason)
    return ValueEntry(
        value=r.value,
        entered=text,
        source=ValueSource(SourceKind.ANSWERS, ref="answers.json"),
    )


def spike1(tmp: Path, answers: str = "answers_merlion_robotics.json", **overrides):
    """(template, compiled, job) for the consulting agreement and an answers
    file, every value through ``parse_value``. ``overrides`` replace answers
    (None removes one)."""
    pack = tmp / "pack"
    pack.mkdir(exist_ok=True)
    template = pack / "consulting_agreement.docx"
    template.write_bytes(BASE.read_bytes())
    compiled = compile_docx(template, SPIKE1_OVERLAY, tmp=pack)
    data = json.loads((SPIKE1 / answers).read_text(encoding="utf-8"))
    data.update(overrides)
    job = job_with(
        job_id="consulting_agreement_2026-12-01_01", pack="consulting_agreement"
    )
    job.template_sha256 = compiled.template.sha256
    for name, value in data.items():
        if value is None:
            continue
        spec = compiled.fields[name]
        if isinstance(value, list):
            job.lists[name] = [
                ListItem(
                    uid=f"{i:08x}",
                    fields={a: parsed(spec.item_fields[a], x) for a, x in row.items()},
                )
                for i, row in enumerate(value)
            ]
        else:
            job.scalars[name] = parsed(spec, value)
    return template, compiled, job


def docx_text(path: Path) -> str:
    from coquill_engine.word.text import docx_to_text

    return docx_to_text(path)


def part_xml(path: Path, part: str) -> bytes:
    with zipfile.ZipFile(path) as z:
        return z.read(part)


def paragraphs(path: Path, part: str = "word/document.xml") -> list[str]:
    root = ET.fromstring(part_xml(path, part))
    return ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p")]


def listing(folder: Path) -> list[str]:
    if not folder.exists():
        return []
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))
