"""S0 intake (AUT-1, AUT-3, AUT-9, AUT-16). Owner: WP-G.

Copies each source into ``sources/<source_id>.docx`` (hash checked after copy),
runs ``word.census.census``, records provenance and the reuse confirmation.
Refuse-disposition constructs block the source with SRC findings.

As built:

* ``sources`` are paths in the order given; ids are ``src1``, ``src2``, ... in
  that order. ``base`` names one of them (same path or same file name).
* ``provenance`` is the YAML body as loaded (all strings)::

      confirmed_by: <name>
      sources:
        <file name>: {kind, completes, origin, licence, attribution,
                      share_scope, reuse: {basis, quote}}

  ``kind``: precedent (default) | form | example; at most one form; an
  example names the form it completes (``completes: <form file name>``).
  A bad kind is InputRefused (exit 5) before anything is written. Kind is
  part of the S0 input hash, so changing it makes later stages stale.

  A source with no entry, no origin or no valid reuse confirmation is still
  taken in (freeze refuses later, package J); the gap is listed in
  ``open_questions``. ``basis`` must be one of :data:`REUSE_BASES`;
  ``share_scope`` one of private, firm, public (default private).
* Re-running intake on a workspace that already has sources must name the
  same files (same hashes, same order); a copy already present with the same
  hash is never rewritten (AUT-9). A different set is StateConflict: purge.
* ``census.json`` maps source id -> CensusReport. A ``refuse`` item marks the
  source ``refused`` and the stage ``blocked``; :func:`findings` turns the
  census into located SRC findings (SRC011 for instruction-like text, which
  is reported and changes nothing else).
* An identical re-run leaves ``census.json`` byte-identical and does not make
  later stages stale (``workspace.mark_stage`` compares input hashes).
"""

from __future__ import annotations

from pathlib import Path

REUSE_BASES = ("own_form", "firm_form", "engagement_terms", "consent", "public_licence")
SHARE_SCOPES = ("private", "firm", "public")
SOURCE_KINDS = ("precedent", "form", "example")


def _kinds(paths, given, prov_sources) -> list[str]:
    """Each source's kind from the body (default ``precedent``). Refused
    (InputRefused, nothing written): an unknown kind, more than one form, an
    example whose ``completes`` does not name the form among the sources."""
    from coquill_engine.errors import InputRefused

    kinds, completes = [], []
    for p, g in zip(paths, given):
        entry = _entry_for(prov_sources, p, g)
        entry = entry if isinstance(entry, dict) else {}
        kind = _none(entry.get("kind")) or "precedent"
        if kind not in SOURCE_KINDS:
            raise InputRefused(
                f"{p.name}: kind {kind!r} is not one of {', '.join(SOURCE_KINDS)}; "
                "nothing was applied",
                hint="kind: form (blank), precedent (executed) or example "
                "(a completed example of the form)",
            )
        kinds.append(kind)
        completes.append(_none(entry.get("completes")))
    forms = [p.name for p, k in zip(paths, kinds) if k == "form"]
    if len(forms) > 1:
        raise InputRefused(
            f"more than one form among the sources ({', '.join(forms)}); "
            "nothing was applied",
            hint="a workspace builds one template from one form",
        )
    for p, k, c in zip(paths, kinds, completes):
        if k != "example":
            continue
        names = {
            n
            for q, gq, kk in zip(paths, given, kinds)
            if kk == "form"
            for n in (q.name, gq, str(q))
        }
        if c not in names:
            raise InputRefused(
                f"{p.name}: an example must name the form it completes "
                f"(completes: {forms[0] if forms else '<the form file>'}); "
                + ("no source has kind: form" if not forms else f"got {c!r}")
                + "; nothing was applied",
                hint="give the blank form as a source with kind: form, and "
                "completes: <its file name> on the example",
            )
    return kinds


def _none(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        return None if v in ("", "null", "~", "None") else v
    return v


def _entry_for(prov_sources: dict, path: Path, given: str):
    for key in (given, path.name, str(path)):
        if key in prov_sources:
            return prov_sources[key]
    return None


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b


def intake(ws, sources: list, *, base: str, provenance: dict, now: str):
    """-> schema.authoring.StageReport."""
    from coquill_engine import util
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import (
        FileMissing,
        InternalError,
        StateConflict,
        UsageError,
    )
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import (
        ReuseConfirmation,
        SourceRecord,
        StageReport,
    )
    from coquill_engine.word.census import census

    record = ws.record
    given = [str(s) for s in sources]
    paths = [Path(s) for s in sources]
    if not paths:
        raise UsageError("intake needs at least one --source")
    for p, g in zip(paths, given):
        if not p.is_file():
            raise FileMissing(f"no source file {g}")
    for i, p in enumerate(paths):
        for q in paths[i + 1 :]:
            if _same(p, q):
                raise UsageError(f"{p.name} is given twice as --source")
    base_path = Path(base)
    base_idx = next(
        (i for i, p in enumerate(paths) if _same(p, base_path)),
        None,
    )
    if base_idx is None:
        named = [i for i, p in enumerate(paths) if p.name == base_path.name]
        if len(named) == 1:
            base_idx = named[0]
    if base_idx is None:
        raise UsageError(
            f"--base {base} is not one of the --source files",
            hint="--base must name one of the sources",
        )
    provenance = provenance if isinstance(provenance, dict) else {}
    confirmed_by = _none(provenance.get("confirmed_by"))
    prov_sources = provenance.get("sources")
    prov_sources = prov_sources if isinstance(prov_sources, dict) else {}

    kinds = _kinds(paths, given, prov_sources)
    shas = [util.sha256_file(p) for p in paths]
    if record.sources:
        old = [s.sha256 for s in record.sources]
        if old != shas:
            raise StateConflict(
                f"{record.workspace} already holds other sources "
                f"({', '.join(s.original_name for s in record.sources)}); sources "
                "are never replaced",
                hint=f"run intake with the same files, or `purge {record.workspace}` "
                "and start again",
            )

    src_dir = ws.dir / "sources"
    src_dir.mkdir(parents=True, exist_ok=True)
    open_questions: list[str] = []
    new_sources: list[SourceRecord] = []
    for i, (p, g, sha) in enumerate(zip(paths, given, shas)):
        sid = f"src{i + 1}"
        dst = src_dir / f"{sid}.docx"
        previous = record.sources[i] if i < len(record.sources) else None
        if dst.exists():
            if util.sha256_file(dst) != sha:
                raise StateConflict(
                    f"the workspace copy {sid}.docx does not match {p.name}",
                    hint=f"`purge {record.workspace}` and start again",
                )
        else:
            data = p.read_bytes()
            if util.sha256_bytes(data) != sha:
                raise StateConflict(f"{p.name} changed while it was being read")
            util.atomic_write(dst, data)
            if util.sha256_file(dst) != sha:
                dst.unlink()
                raise InternalError(f"copy of {p.name} does not match its source")
            wsmod.append_event(
                record, "source_copied", at=now, source_id=sid, name=p.name, sha256=sha
            )
        entry = _entry_for(prov_sources, p, g)
        entry = entry if isinstance(entry, dict) else {}
        origin = _none(entry.get("origin")) or ""
        scope = _none(entry.get("share_scope")) or "private"
        if scope not in SHARE_SCOPES:
            open_questions.append(
                f"{sid} ({p.name}): share_scope {scope!r} is not one of "
                f"{', '.join(SHARE_SCOPES)}; recorded as private"
            )
            scope = "private"
        reuse = None
        r = entry.get("reuse")
        if isinstance(r, dict):
            basis = _none(r.get("basis"))
            quote = _none(r.get("quote"))
            if basis not in REUSE_BASES:
                open_questions.append(
                    f"{sid} ({p.name}): reuse basis {basis!r} is not one of "
                    f"{', '.join(REUSE_BASES)}; reuse not recorded"
                )
            elif not confirmed_by:
                open_questions.append(
                    f"{sid} ({p.name}): no confirmed_by name; reuse not recorded"
                )
            else:
                at = now
                if (
                    previous is not None
                    and previous.reuse is not None
                    and (previous.reuse.by, previous.reuse.basis, previous.reuse.quote)
                    == (confirmed_by, basis, quote)
                ):
                    at = previous.reuse.at
                reuse = ReuseConfirmation(
                    by=confirmed_by, at=at, basis=basis, quote=quote
                )
        if not entry:
            open_questions.append(
                f"{sid} ({p.name}): where did it come from, and may it be reused? "
                "(no provenance given; freeze will refuse without it)"
            )
        else:
            if not origin:
                open_questions.append(f"{sid} ({p.name}): origin not given")
            if reuse is None and not isinstance(r, dict):
                open_questions.append(
                    f"{sid} ({p.name}): the author's confirmation that it may be "
                    "reused is missing (freeze will refuse without it)"
                )
        new_sources.append(
            SourceRecord(
                source_id=sid,
                original_name=p.name,
                sha256=sha,
                size=p.stat().st_size,
                copied_at=previous.copied_at if previous is not None else now,
                role="base" if i == base_idx else "other",
                origin=origin,
                licence=_none(entry.get("licence")),
                attribution=_none(entry.get("attribution")),
                share_scope=scope,
                reuse=reuse,
                refused=False,
                kind=kinds[i],
            )
        )

    reports = {}
    for s in new_sources:
        rep = census(src_dir / f"{s.source_id}.docx", source_id=s.source_id)
        if not rep.refused:
            problem = main_part_problem(
                src_dir / f"{s.source_id}.docx", source_id=s.source_id
            )
            if problem is not None:
                rep.items.insert(0, problem)
        s.refused = rep.refused
        reports[s.source_id] = rep
    record.sources = new_sources
    census_path = ws.dir / "census.json"
    data = dumps(reports).encode("utf-8")
    if not census_path.exists() or census_path.read_bytes() != data:
        util.atomic_write(census_path, data)

    refused = [s for s in new_sources if s.refused]
    status = "blocked" if refused else "done"
    inputs = wsmod.sha256_json(
        {
            "sources": [
                (s.original_name, s.sha256, s.role, s.kind) for s in new_sources
            ],
            "provenance": provenance,
        }
    )
    wsmod.mark_stage(record, "S0", status, now=now, inputs_sha256=inputs)
    st = record.stages["S0"]
    st.note = (
        "refused: " + ", ".join(f"{s.source_id} ({s.original_name})" for s in refused)
        if refused
        else None
    )
    wsmod.append_event(
        record,
        "provenance",
        at=now,
        confirmed_by=confirmed_by,
        sources={
            s.source_id: {
                "origin": s.origin,
                "reuse": s.reuse is not None,
                "kind": s.kind,
            }
            for s in new_sources
        },
    )

    summary = []
    table = [["source", "file", "role", "kind", "format", "census", "reuse confirmed"]]
    for s in new_sources:
        rep = reports[s.source_id]
        counts = {}
        for it in rep.items:
            counts[it.disposition] = counts.get(it.disposition, 0) + 1
        cell = (
            ", ".join(
                f"{k} {counts[k]}"
                for k in ("refuse", "warn", "handle", "note")
                if k in counts
            )
            or "clean"
        )
        table.append(
            [
                s.source_id,
                s.original_name,
                s.role,
                s.kind,
                rep.format,
                cell,
                "yes" if s.reuse is not None else "no",
            ]
        )
        for it in rep.items:
            if it.construct == "instruction_like_text":
                summary.append(
                    f"{s.source_id}: text that reads like an instruction was found and "
                    "treated as data (SRC011); nothing else changed"
                )
                break
    if refused:
        summary.insert(
            0,
            "refused: "
            + "; ".join(
                f"{s.source_id} ({s.original_name}): "
                + ", ".join(
                    it.construct
                    for it in reports[s.source_id].items
                    if it.disposition == "refuse"
                )
                for s in refused
            )
            + ". The author gets this report, not a template.",
        )
    else:
        summary.insert(
            0,
            f"{len(new_sources)} source(s) copied and hashed; base "
            f"{new_sources[base_idx].source_id}. Next: `author extract {record.workspace}`",
        )
    return StageReport(
        stage="S0",
        status=status,
        summary=summary,
        table=table,
        open_questions=open_questions,
        files=["workspace.json", "census.json"]
        + [f"sources/{s.source_id}.docx" for s in new_sources],
    )


# --- main part (DESIGN §22) ---------------------------------------------------

MAIN_PART = "word/document.xml"


def main_part_problem(path: Path, *, source_id: str):
    """A refusing ``CensusItem`` (construct ``main_part``) when the package's
    main part, as ``_rels/.rels`` names it (``word.parts.package_facts``), is
    not ``word/document.xml``, or when the main story has no paragraphs;
    None otherwise. Later stages address paragraphs in ``word/document.xml``
    only, so such a source is stopped at S0 with the part named rather than
    reaching S1 as an empty document. Packages ``package_facts`` itself
    refuses are left to the census."""
    import zipfile

    from coquill_engine.schema.authoring import CensusItem
    from coquill_engine.schema.common import SourceLocation, Story
    from coquill_engine.word.parts import PackageRefused, package_facts
    from coquill_engine.word.text import all_paragraphs, parse

    try:
        with zipfile.ZipFile(path) as z:
            try:
                main = package_facts(z).main
            except PackageRefused:
                return None
            if main != MAIN_PART:
                return CensusItem(
                    construct="main_part",
                    disposition="refuse",
                    count=1,
                    locations=[
                        SourceLocation(
                            part=main, story=Story.OTHER, source_id=source_id
                        )
                    ],
                    detail=(
                        f"a package whose main document part is {main}, not "
                        f"{MAIN_PART} (open it in Word and save it again)"
                    ),
                )
            n = len(all_paragraphs(parse(z.read(main))))
    except (zipfile.BadZipFile, KeyError, ValueError, OSError):
        return None
    except Exception:  # ElementTree.ParseError: the census reports it
        return None
    if n == 0:
        return CensusItem(
            construct="main_part",
            disposition="refuse",
            count=1,
            locations=[
                SourceLocation(part=main, story=Story.BODY, source_id=source_id)
            ],
            detail=f"a document whose main part {main} has no paragraphs",
        )
    return None


# --- census -> findings ------------------------------------------------------

_REFUSE_CODES = {
    "encrypted": "SRC001",
    "legacy_format": "SRC002",
    "macro_enabled": "SRC002",
    "external_template": "SRC002",
    "no_text_layer": "SRC008",
    "main_part": "SRC002",
}


def findings(record, reports: dict) -> list:
    """Located SRC findings for every census item of every source."""
    from coquill_engine.lint.registry import make
    from coquill_engine.schema.common import Severity

    out = []
    names = {s.source_id: s.original_name for s in record.sources}
    for sid in sorted(reports, key=lambda k: (len(k), k)):
        rep = reports[sid]
        file = names.get(sid, sid)
        for it in rep.items:
            loc = it.locations[0] if it.locations else None
            subject = f"{sid}:{it.construct}"
            c = it.construct
            if c == "instruction_like_text":
                text = (
                    loc.excerpt if loc is not None and loc.excerpt else it.detail
                ) or ""
                out.append(
                    make("SRC011", location=loc, subject=subject, text=text[:80])
                )
            elif it.disposition == "refuse":
                if c.startswith("tracked_change:"):
                    out.append(
                        make(
                            "SRC003",
                            location=loc,
                            subject=subject,
                            file=file,
                            kinds=c.split(":", 1)[1],
                        )
                    )
                else:
                    code = _REFUSE_CODES.get(c, "SRC002")
                    fmt = it.detail or rep.format
                    out.append(
                        make(code, location=loc, subject=subject, file=file, format=fmt)
                    )
            elif c == "editing_restriction":
                out.append(make("SRC004", location=loc, subject=subject, file=file))
            elif c == "comments":
                out.append(
                    make(
                        "SRC005",
                        location=loc,
                        subject=subject,
                        file=file,
                        count=it.count,
                    )
                )
            elif it.disposition == "warn":
                out.append(
                    make(
                        "SRC007",
                        location=loc,
                        subject=subject,
                        construct=c,
                        count=it.count,
                        detail=it.detail or "see census.json",
                    )
                )
            else:
                f = make(
                    "SRC006", location=loc, subject=subject, construct=c, count=it.count
                )
                out.append(f)
    # refuse findings first, then warnings, then notes
    order = {Severity.ERROR: 0, Severity.WARNING: 1}
    out.sort(key=lambda f: order.get(f.severity, 2))
    return out


def load_census(ws) -> dict:
    from coquill_engine.schema._base import from_jsonable
    from coquill_engine.schema.authoring import CensusReport
    import json

    path = ws.dir / "census.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text("utf-8"))
    return {k: from_jsonable(CensusReport, v) for k, v in raw.items()}


__all__ = ["intake", "findings", "load_census", "REUSE_BASES", "SHARE_SCOPES"]
