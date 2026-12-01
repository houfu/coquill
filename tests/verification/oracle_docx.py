"""Independent verification harness. Builds .docx from scratch, drives the
engine's public functions, reads outputs back with zipfile + ElementTree only."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

os.environ.setdefault("COQUILL_NOW", "2026-12-01T09:30:00Z")

WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W = "{%s}" % WNS
TODAY = dt.date(2026, 12, 1)

NSDECL = (
    f'xmlns:w="{WNS}" xmlns:r="{RNS}" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)


def P(text: str, raw: bool = False) -> str:
    """One paragraph, one run. raw=True: text is run-content XML."""
    if raw:
        return f"<w:p>{text}</w:p>"
    return f'<w:p><w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def R(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def TBL(rows: list[list[str]]) -> str:
    """rows: list of rows, each a list of cell-content XML (paragraph XML)."""
    out = ["<w:tbl><w:tblPr/><w:tblGrid/>"]
    for row in rows:
        out.append("<w:tr>")
        for cell in row:
            out.append(f"<w:tc><w:tcPr/>{cell}</w:tc>")
        out.append("</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def make_docx(
    path: Path,
    body: str | list[str],
    *,
    headers: list[str] | None = None,
    footers: list[str] | None = None,
    footnotes: str | None = None,
    endnotes: str | None = None,
    comments: str | None = None,
    core: dict[str, str] | None = None,
    extra: dict[str, bytes] | None = None,
    sectpr_extra: str = "",
    raw_body: bool = False,
) -> Path:
    """body: XML of block content (or a list of plain paragraph texts)."""
    if isinstance(body, list):
        body = "".join(P(t) for t in body)
    headers = headers or []
    footers = footers or []
    ct = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>',
    ]
    rels = []
    refs = []
    files: dict[str, bytes] = {}
    rid = 1
    for i, h in enumerate(headers, 1):
        ct.append(
            f'<Override PartName="/word/header{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
        )
        rels.append(
            f'<Relationship Id="rId{rid}" Type="{RNS}/header" Target="header{i}.xml"/>'
        )
        kind = ["default", "first", "even"][(i - 1) % 3]
        refs.append(f'<w:headerReference w:type="{kind}" r:id="rId{rid}"/>')
        files[f"word/header{i}.xml"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr {NSDECL}>{h}</w:hdr>'
        ).encode()
        rid += 1
    for i, h in enumerate(footers, 1):
        ct.append(
            f'<Override PartName="/word/footer{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
        )
        rels.append(
            f'<Relationship Id="rId{rid}" Type="{RNS}/footer" Target="footer{i}.xml"/>'
        )
        kind = ["default", "first", "even"][(i - 1) % 3]
        refs.append(f'<w:footerReference w:type="{kind}" r:id="rId{rid}"/>')
        files[f"word/footer{i}.xml"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {NSDECL}>{h}</w:ftr>'
        ).encode()
        rid += 1
    for name, xml, tag, ctype in (
        ("footnotes", footnotes, "footnotes", "footnotes"),
        ("endnotes", endnotes, "endnotes", "endnotes"),
        ("comments", comments, "comments", "comments"),
    ):
        if xml is None:
            continue
        ct.append(
            f'<Override PartName="/word/{name}.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{ctype}+xml"/>'
        )
        rels.append(
            f'<Relationship Id="rId{rid}" Type="{RNS}/{name}" Target="{name}.xml"/>'
        )
        files[f"word/{name}.xml"] = (
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{tag} {NSDECL}>{xml}</w:{tag}>'
        ).encode()
        rid += 1
    pkg_rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    ]
    if core is not None:
        ct.append(
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        )
        pkg_rels.append(
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        )
        tagmap = {
            "title": "dc:title",
            "subject": "dc:subject",
            "author": "dc:creator",
            "keywords": "cp:keywords",
            "comments": "dc:description",
            "category": "cp:category",
            "last_modified_by": "cp:lastModifiedBy",
        }
        inner = "".join(
            f"<{tagmap[k]}>{escape(v)}</{tagmap[k]}>" for k, v in core.items()
        )
        files["docProps/core.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"{inner}</cp:coreProperties>"
        ).encode()
    ct.append("</Types>")
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {NSDECL}><w:body>{body}"
        f'<w:sectPr>{"".join(refs)}{sectpr_extra}<w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
        "</w:body></w:document>"
    )
    files["word/document.xml"] = doc.encode()
    files["[Content_Types].xml"] = "".join(ct).encode()
    files["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(pkg_rels)
        + "</Relationships>"
    ).encode()
    files["word/_rels/document.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + "</Relationships>"
    ).encode()
    files.update(extra or {})
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ["[Content_Types].xml", "_rels/.rels"] + sorted(
            n for n in files if n not in ("[Content_Types].xml", "_rels/.rels")
        ):
            z.writestr(name, files[name])
    return path


FN = (
    '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
    '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
)


def footnote(text: str, id: int = 1) -> str:
    return f'<w:footnote w:id="{id}">{P(text)}</w:footnote>'


FNREF = '<w:r><w:footnoteReference w:id="1"/></w:r>'


def mkjob(compiled, answers: dict, *, raw: bool = False, strict: bool = True):
    """answers: name -> text (through parse_value) | list of dict rows |
    ('skip',) | ('pending',) ; raw=True stores values as given (hand-built)."""
    from coquill_engine.schema.job import (
        JobFile,
        ListItem,
        SourceKind,
        ValueEntry,
        ValueSource,
        ValueState,
    )
    from coquill_engine.values.parse import parse_value

    job = JobFile(
        job_id="test_2026-12-01_01",
        job_uid="0" * 32,
        engine_version="4.0.0",
        pack="pack",
        template_sha256=compiled.template.sha256,
    )
    notes = {}

    def ent(spec, v, path):
        if v == ("skip",):
            return ValueEntry(
                None, None, ValueSource(SourceKind.USER), ValueState.SKIPPED
            )
        if v == ("pending",):
            return ValueEntry(
                None, None, ValueSource(SourceKind.USER), ValueState.PENDING
            )
        if raw or (isinstance(v, tuple) and v[0] == "raw"):
            val = v[1] if isinstance(v, tuple) else v
            return ValueEntry(val, str(val), ValueSource(SourceKind.USER))
        r = parse_value(spec, v, today=TODAY)
        notes[path] = (r.status, r.reason)
        if r.status == "rejected":
            if strict:
                raise ValueError(f"REJECTED {path}={v!r}: {r.reason}")
            return None
        st = ValueState.SET if r.status == "ok" else ValueState.NEEDS_CONFIRM
        if r.status != "ok" and not strict:
            st = ValueState.SET  # as if the user confirmed
        return ValueEntry(r.value, v, ValueSource(SourceKind.USER), st, r.reason)

    for name, v in answers.items():
        spec = compiled.fields.get(name)
        if spec is None:
            raise KeyError(f"no field {name}; fields={list(compiled.fields)}")
        if isinstance(v, list):
            rows = []
            for i, row in enumerate(v):
                fields = {}
                for a, x in row.items():
                    e = ent(spec.item_fields[a], x, f"{name}[{i+1}].{a}")
                    if e is not None:
                        fields[a] = e
                rows.append(ListItem(uid=f"{i:08x}", fields=fields))
            job.lists[name] = rows
        else:
            e = ent(spec, v, name)
            if e is not None:
                job.scalars[name] = e
    job._notes = notes  # type: ignore[attr-defined]
    return job


# ------------------------------------------------------- independent reader


def para_text(p: ET.Element) -> str:
    out = []
    for el in p.iter():
        if el.tag == W + "t":
            out.append(el.text or "")
        elif el.tag in (W + "br", W + "cr"):
            out.append("\n")
        elif el.tag == W + "tab":
            out.append("\t")
        elif el.tag == W + "delText":
            out.append("[DEL:" + (el.text or "") + "]")
        elif el.tag == W + "instrText":
            out.append("[INSTR:" + (el.text or "") + "]")
    return "".join(out)


def stray_text(root: ET.Element) -> list[str]:
    """Non-whitespace text that sits outside w:t / w:delText / w:instrText."""
    bad = []
    for el in root.iter():
        if el.tag in (W + "t", W + "delText", W + "instrText"):
            if el.tail and el.tail.strip():
                bad.append(f"tail of {el.tag}: {el.tail!r}")
            continue
        if el.text and el.text.strip() and el.tag.startswith(W):
            bad.append(f"text in {el.tag}: {el.text!r}")
        if el.tail and el.tail.strip():
            bad.append(f"tail of {el.tag}: {el.tail!r}")
    return bad


def read_docx(path: Path) -> dict:
    """part -> list of paragraph texts; '_problems' -> list; '_core' -> dict."""
    res: dict = {"_problems": []}
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad:
            res["_problems"].append(f"corrupt zip entry {bad}")
        for name in z.namelist():
            data = z.read(name)
            if name.endswith(".xml") or name.endswith(".rels"):
                try:
                    root = ET.fromstring(data)
                except ET.ParseError as e:
                    res["_problems"].append(f"{name}: not well-formed: {e}")
                    continue
                if name.startswith("word/") and name.count("/") == 1:
                    kinds = (
                        "document",
                        "header",
                        "footer",
                        "footnotes",
                        "endnotes",
                        "comments",
                    )
                    if any(name[5:].startswith(k) for k in kinds):
                        res[name] = [para_text(p) for p in root.iter(W + "p")]
                        st = stray_text(root)
                        if st:
                            res["_problems"].append(f"{name}: stray text {st}")
                if name == "docProps/core.xml":
                    res["_core"] = {
                        el.tag.split("}")[1]: (el.text or "") for el in root
                    }
    return res


def body(path: Path) -> list[str]:
    return read_docx(path)["word/document.xml"]


# ---------------------------------------------------------------- the engine


class Case:
    """One template taken through compile, job and render, with the outcome."""

    def __init__(self, base: Path, name: str):
        self.dir = base / name / "pack"
        self.dir.mkdir(parents=True)
        self.compiled = None
        self.compile_error = None
        self.job = None
        self.outcome = None
        self.render_error = None
        self.docx: Path | None = None
        self._out = self.dir.parent / "out"

    @property
    def template(self) -> Path:
        return self.dir / "template.docx"

    # -- compile
    def compile(self, allow_errors: bool = False):
        from coquill_engine.errors import CoquillError
        from coquill_engine.template.compiler import compile_pack
        from coquill_engine.template.pack import load_pack

        try:
            pack = load_pack(str(self.dir), [])
            self.compiled = compile_pack(pack, allow_errors=allow_errors)
        except CoquillError as e:
            self.compile_error = e
        return self

    def compile_codes(self) -> set[str]:
        """Finding codes at compile, whether it refused or not."""
        codes = set()
        if self.compiled is not None:
            codes |= {f.code for f in self.compiled.findings}
        if self.compile_error is not None:
            codes |= set(re.findall(r"\b[A-Z]{3}\d{3}\b", self.compile_error_text()))
        return codes

    def compile_error_text(self) -> str:
        e = self.compile_error
        parts = [getattr(e, "message", str(e))]
        for attr in ("findings", "details", "detail"):
            v = getattr(e, attr, None)
            if v:
                parts.append(str(v))
                try:
                    parts.extend(f"{f.code} {f.message}" for f in v)
                except Exception:
                    pass
        return "\n".join(parts)

    # -- job and render
    def answer(self, answers: dict, **kw):
        keep = {k: v for k, v in answers.items() if k in self.compiled.fields}
        self.job = mkjob(self.compiled, keep, **kw)
        return self

    def render(self, *, draft=False, review_copy=False):
        from coquill_engine.errors import CoquillError
        from coquill_engine.render.renderer import render_job

        if self._out.exists():
            shutil.rmtree(self._out)
        try:
            self.outcome = render_job(
                self.job,
                self.compiled,
                self.template,
                self._out,
                draft=draft,
                pdf=False,
                review_copy=review_copy,
            )
        except CoquillError as e:
            self.render_error = e
            return self
        d = [o for o in self.outcome.outputs if o.kind == "docx"][0]
        self.docx = self._out / d.path
        return self

    def render_codes(self) -> set[str]:
        codes = set()
        if self.outcome is not None:
            codes |= {f.code for f in self.outcome.findings}
        if self.render_error is not None:
            codes |= set(re.findall(r"\b[A-Z]{3}\d{3}\b", self.render_text()))
        return codes

    def render_text(self) -> str:
        e = self.render_error
        if e is None:
            return ""
        parts = [getattr(e, "message", str(e))]
        for attr in ("findings", "details", "detail", "gaps"):
            v = getattr(e, attr, None)
            if v:
                parts.append(str(v))
                try:
                    parts.extend(f"{f.code} {f.message}" for f in v)
                except Exception:
                    pass
        return "\n".join(parts)

    # -- the independent reader
    def parts(self) -> dict:
        return read_docx(self.docx)

    def body(self) -> list[str]:
        return body(self.docx)

    def text(self) -> str:
        return "\n".join(self.body())

    def raw(self, part: str = "word/document.xml") -> str:
        with zipfile.ZipFile(self.docx) as z:
            return z.read(part).decode("utf-8")


def go(
    base: Path,
    name: str,
    body_,
    answers: dict | None = None,
    overlay: str | None = None,
    *,
    render: bool = True,
    strict: bool = False,
    draft: bool = False,
    **kw,
) -> Case:
    """Build the pack, compile it, answer it, render it. Stops at the first refusal."""
    c = Case(Path(base), name)
    make_docx(c.template, body_, **kw)
    if overlay is not None:
        (c.dir / "coquill.yaml").write_text(overlay, encoding="utf-8")
    c.compile()
    if c.compiled is None or not render:
        return c
    c.answer(answers or {}, strict=strict)
    return c.render(draft=draft)


def compile_only(
    base: Path, name: str, body_, overlay: str | None = None, **kw
) -> Case:
    return go(base, name, body_, overlay=overlay, render=False, **kw)


def rendered_ok(c: Case) -> bool:
    return c.compile_error is None and c.render_error is None and c.docx is not None


def describe(c: Case) -> str:
    """Why a case went the way it did, for assertion messages."""
    if c.compile_error is not None:
        return "compile refused: " + c.compile_error_text()[:400]
    if c.render_error is not None:
        return "render refused: " + c.render_text()[:400]
    codes = sorted(c.compile_codes() | c.render_codes())
    return f"codes={codes}" + (f" body={c.body()}" if c.docx else "")


def lint_codes(
    base: Path, name: str, body_, overlay: str | None = None, **kw
) -> set[str]:
    """Every finding code the compiler gives a template (errors included)."""
    c = Case(Path(base), name)
    make_docx(c.template, body_, **kw)
    if overlay is not None:
        (c.dir / "coquill.yaml").write_text(overlay, encoding="utf-8")
    c.compile(allow_errors=True)
    assert c.compiled is not None, describe(c)
    return {f.code for f in c.compiled.findings}


def check_output_codes(path: Path) -> set[str]:
    """The engine's structural check of a finished .docx (OUT0xx codes)."""
    from coquill_engine.word.structure import check_output

    return {f.code for f in check_output(path)}


def patch_zip(path: Path, edits: dict | None = None, add: dict | None = None) -> Path:
    """Rewrite a package: edits maps a part name to a bytes->bytes function."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with (
        zipfile.ZipFile(path) as zin,
        zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for n in zin.namelist():
            data = zin.read(n)
            if edits and n in edits:
                data = edits[n](data)
            zout.writestr(n, data)
        for n, data in (add or {}).items():
            zout.writestr(n, data)
    os.replace(tmp, path)
    return path


def add_override(partname: str, ctype: str):
    tag = f'<Override PartName="{partname}" ContentType="{ctype}"/>'.encode()
    return lambda b: b.replace(b"</Types>", tag + b"</Types>")


def add_rel(rid: str, rtype: str, target: str, external: bool = False):
    mode = ' TargetMode="External"' if external else ""
    tag = f'<Relationship Id="{rid}" Type="{rtype}" Target="{target}"{mode}/>'.encode()
    return lambda b: b.replace(b"</Relationships>", tag + b"</Relationships>")


OFFREL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WML_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml"
