"""S7 freeze, Gate 2 (AUT-8, AUT-9, AUT-16, ENG-18). Owner: WP-J.

Refuses without provenance and reuse confirmation for every source, with any
UNEXPECTED deviation, or with a leak (any source value of >= 4 chars that is
not in the template's base text, found in any pack file incl. docProps and
tests). Scrubs metadata, writes fictitious regression tests
(``tests/<name>.answers.yaml`` + ``.expected.txt``), sets status ready,
approved {by,on,template_sha256}, writes ``templates/<pack>/versions/<version>/``
(write-once) and the pack root copy. Shows model-suggested wording rows again.

As built (WP-J):

* Order: provenance (AUT-16) -> round trip (``prove/roundtrip.json`` exists,
  was made from the current working template, zero UNEXPECTED) -> S0-S6 done
  -> lint of the draft (errors block) -> build the pack in
  ``build/freeze/`` -> scrub check (OUT010) -> leak check -> write the version
  folder (an existing one is refused) -> replace the root copy.
* Source values for the leak check: every plan entry's literal and the
  evidence text of every accepted (variable, option, artefact) proposal row,
  from any source; at least 4 characters, not form scaffolding (``[...]``,
  ``____``), and not in the frozen template's own text. Every file of the
  pack is searched (each XML part of the template, ``docProps`` included,
  ``coquill.yaml`` and every file under ``tests/``), case-insensitively. A
  leak is ``FreezeBlocked`` naming each file.
* Tests: the author's cases are kept: the pack's own ``tests/`` (an
  adopted or earlier-frozen pack) and ``<workspace>/tests/`` are copied in
  (and so are leak-checked); a name clash between them, or an author file
  named ``coquill_generated_*``, is refused, never overwritten. Two cases
  ``coquill_generated_1``/``_2`` are added from invented values (never from
  a source), rendered with the frozen pack to get ``.expected.txt``
  (``word.text.docx_to_text``, what ``test <pack>`` compares); a re-freeze
  regenerates them and drops the earlier generated ones only.
* Provenance in the overlay: ``source`` joins each source's origin;
  ``share_scope`` is the narrowest of the sources'; licence and attribution
  join the given ones.
"""

from __future__ import annotations

import html
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

FREEZE_FILE = "freeze.json"
STAGING = "build/freeze"
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_SCOPES = ("private", "firm", "public")
MIN_LEAK_CHARS = 4


def _blocked(message: str, *, hint: str | None = None, **details):
    from coquill_engine.errors import FreezeBlocked

    return FreezeBlocked(message, hint=hint, details=details)


# --- checks -----------------------------------------------------------------------


def check_provenance(record) -> None:
    """AUT-16: every source has its origin and a reuse confirmation."""
    problems = []
    for s in record.sources:
        if s.refused:
            continue
        missing = []
        if not (s.origin or "").strip():
            missing.append("origin")
        if s.reuse is None or not (s.reuse.by or "").strip():
            missing.append("reuse confirmation")
        if s.share_scope not in _SCOPES:
            missing.append("share scope")
        if missing:
            problems.append({"source_id": s.source_id, "missing": missing})
    if problems:
        raise _blocked(
            "provenance is incomplete: "
            + "; ".join(
                f"{p['source_id']} lacks {', '.join(p['missing'])}" for p in problems
            ),
            hint="record the origin and the author's reuse confirmation for every "
            "source (author intake), then freeze again",
            sources=problems,
        )


def check_roundtrip(ws, template_sha256: str):
    from coquill_engine.authoring.prove import ROUNDTRIP
    from coquill_engine.schema._base import loads
    from coquill_engine.schema.authoring import RoundTripReport

    path = ws.dir / ROUNDTRIP
    if not path.is_file():
        raise _blocked(
            "the template has not been proved",
            hint=f"run `author prove {ws.id}` first",
        )
    report = loads(RoundTripReport, path.read_text(encoding="utf-8"))
    bad = [
        {
            "source_id": r.source_id,
            "where": d.location.path or d.location.part,
            "kind": d.kind,
            "before": d.before,
            "after": d.after,
        }
        for r in report.results
        for d in r.deviations
        if d.label == "UNEXPECTED"
    ]
    if bad:
        raise _blocked(
            f"{len(bad)} unexpected round-trip deviation(s): "
            + "; ".join(
                f"{b['source_id']} {b['where']} ({b['kind']})" for b in bad[:5]
            ),
            hint="fix the plan, template or answers and run `author prove` again",
            deviations=bad[:25],
        )
    if report.template_sha256 != template_sha256:
        raise _blocked(
            "the template changed since it was proved",
            hint=f"run `author prove {ws.id}` again",
        )
    return report


def source_values(ws, plan) -> list[tuple[str, str]]:
    """(value, source id) pairs the pack must not contain: every plan
    literal; the evidence text of every proposal row and code candidate,
    whatever was decided (each is a span that varies between, or is marked
    in, the sources); and every answer in the S6 answer sets of the sources
    (they recreate the sources). Form scaffolding is not a value."""
    from coquill_engine.authoring.prove import _SCAFFOLD

    out: list[tuple[str, str]] = []
    if plan is not None:
        for e in plan.entries:
            out.append((e.literal, plan.base_source_id))
    if (ws.dir / "proposal.json").is_file():
        from coquill_engine.authoring.proposal import load_table

        for row in load_table(ws).rows:
            for ev in row.evidence:
                out.append((ev.text, ev.source_id))
    if (ws.dir / "candidates.json").is_file():
        from coquill_engine.authoring.proposal import load_candidates

        try:
            cs = load_candidates(ws)
        except Exception:  # noqa: BLE001 - an unreadable file adds nothing
            cs = None
        for c in cs.candidates if cs is not None else []:
            out.append((c.text, c.evidence[0].source_id if c.evidence else ""))
            for ev in c.evidence:
                out.append((ev.text, ev.source_id))
    sources = {s.source_id for s in ws.record.sources if not s.refused}
    if ws.record.entry != "S5":
        from coquill_engine import yamlio

        folder = ws.dir / "prove" / "answers"
        for f in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
            if f.stem not in sources:
                continue
            for v in _strings(yamlio.load(f.read_text(encoding="utf-8"))):
                out.append((v, f.stem))
    seen = set()
    clean = []
    for value, sid in out:
        for line in (value or "").split("\n"):
            v = line.strip()
            key = norm(v)
            if not _distinctive(key) or _SCAFFOLD.match(v) or key in seen:
                continue
            seen.add(key)
            clean.append((v, sid))
    return clean


def _strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _strings(v)]
    return []


#: Words that never make a match on their own (company forms, function
#: words, months): "Merlion Robotics" is distinctive, "Pte Ltd" is not.
COMMON = frozenset(
    """a an and as at be by for from in into is it of on or per the to with
    pte ltd llp llc inc plc co corp company limited group sdn bhd gmbh sa
    january february march april may june july august september october
    november december mr ms mrs dr none nil na not applicable yes no""".split()
)


def norm(text: str) -> str:
    """Case-folded, punctuation and spacing ignored: "Merlion Robotics Pte.
    Ltd." and "merlion robotics pte ltd" are the same."""
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


def _distinctive(key: str) -> bool:
    words = key.split()
    if not words:
        return False
    if len(key) < MIN_LEAK_CHARS:
        return False
    if len(words) == 1 and len(key) < 5:
        return False
    if all(w in COMMON or (w.isdigit() and len(w) < 5) for w in words):
        return False
    return True


def _needles(value: str) -> list[str]:
    """The whole value, and every run of two or more consecutive words of
    it that is distinctive (at least one word neither common nor a short
    number) and at least 8 characters."""
    key = norm(value)
    words = key.split()
    out = {key} if _distinctive(key) else set()
    for n in range(2, len(words)):
        for i in range(len(words) - n + 1):
            part = words[i : i + n]
            gram = " ".join(part)
            if len(gram) >= 8 and any(
                w not in COMMON and not (w.isdigit() and len(w) < 5) for w in part
            ):
                out.add(gram)
    return sorted(out, key=len, reverse=True)


def _file_texts(pack_dir: Path) -> list[tuple[str, str, str]]:
    """(relative file name, text, attribute text) for every file of the
    pack; a .docx contributes one entry per part (``x.docx:docProps/core.xml``):
    element text, and separately the unescaped markup, where attribute
    values (alt text, link targets, names) live."""
    out = []
    for path in sorted(p for p in pack_dir.rglob("*") if p.is_file()):
        rel = path.relative_to(pack_dir).as_posix()
        if path.suffix.lower() == ".docx":
            with zipfile.ZipFile(path) as z:
                for name in sorted(z.namelist()):
                    data = z.read(name)
                    raw = data.decode("utf-8", "replace")
                    if name.endswith((".xml", ".rels")):
                        text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
                        out.append((f"{rel}:{name}", text, html.unescape(raw)))
                    else:
                        out.append((f"{rel}:{name}", raw, ""))
        else:
            out.append((rel, path.read_bytes().decode("utf-8", "replace"), ""))
    return out


def leak_check(pack_dir: Path, values, template_text: str) -> list:
    """LeakFindings: a value, or a distinctive run of its words, found in a
    pack file (case, punctuation and spacing ignored, whole words). A run
    that is also in the template's own text is not a leak (static text)."""
    from coquill_engine.schema.authoring import LeakFinding

    base = f" {norm(template_text)} "
    wanted = []
    for v, sid in values:
        needles = [n for n in _needles(v) if f" {n} " not in base]
        if needles:
            wanted.append((v, sid, needles))
    leaks = []
    for name, text, markup in _file_texts(pack_dir):
        hay = f" {norm(text)} "
        full = f" {norm(text + ' ' + markup)} " if markup else hay
        for v, sid, needles in wanted:
            # One-word needles are looked for in text only: markup is full of
            # short words ("none", "single") that are attribute values.
            if any(f" {n} " in (full if " " in n else hay) for n in needles):
                leaks.append(LeakFinding(file=name, value=v, source_id=sid))
    return leaks


def mask(value: str) -> str:
    return value[:2] + "…" + value[-1:] if len(value) > 4 else value[:1] + "…"


# --- fictitious tests ---------------------------------------------------------------


def _fake(spec, case: int, name: str) -> Any:
    from coquill_engine.schema.common import FieldType

    t = spec.type
    label = (spec.label or name).strip()
    if t is FieldType.BOOLEAN:
        return "yes" if case == 1 else "no"
    if t is FieldType.CHOICE:
        keys = [c.key for c in spec.choices] or ["other"]
        return keys[0] if case == 1 else keys[-1]
    if t is FieldType.DATE:
        return "15 January 2031" if case == 1 else "3 March 2032"
    if t is FieldType.NUMBER:
        return "12" if case == 1 else "7"
    if t is FieldType.MONEY:
        cur = spec.currency or "SGD"
        return f"{cur} 1,234.00" if case == 1 else f"{cur} 987.50"
    if t is FieldType.EMAIL:
        return f"sample{case}@example.com"
    if t is FieldType.TEXT_BLOCK:
        return f"Sample {label.lower()} {case}, first line\nsecond line"
    return f"Sample {label.lower()} {case}"


def fake_answers(compiled, case: int) -> dict[str, Any]:
    from coquill_engine.schema.common import FieldType

    out: dict[str, Any] = {}
    for name in compiled.order or sorted(compiled.fields):
        spec = compiled.fields[name]
        if spec.type is FieldType.LIST:
            n = max(spec.min_items or 1, 1)
            out[name] = [
                {a: _fake(s, case, a) for a, s in spec.item_fields.items()}
                for _ in range(n)
            ]
        else:
            out[name] = _fake(spec, case, name)
    return out


# --- the stage -----------------------------------------------------------------------


def freeze(ws, *, by: str, version: str, now: str):
    """-> FreezeRecord; raises FreezeBlocked."""
    from coquill_engine import ENGINE_VERSION, util, yamlio
    from coquill_engine.authoring import enrich as enrich_mod
    from coquill_engine.authoring import prove as prove_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import CoquillError, UsageError
    from coquill_engine.render.context import today_for
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import FreezeRecord
    from coquill_engine.schema.common import Severity, TemplateStatus
    from coquill_engine.schema.overlay import Approval, PackProvenance
    from coquill_engine.template.overlay import dump_overlay, parse_overlay
    from coquill_engine.word import scrub as word_scrub
    from coquill_engine.word.text import docx_to_text

    if not _VERSION.match(version or ""):
        raise UsageError(f"version must be X.Y.Z, got {version!r}")
    if not isinstance(by, str) or not by.strip():
        raise UsageError(
            "freeze needs the approver's name", hint="send a body `by: <name>`"
        )
    by = by.strip()
    record = ws.record
    check_provenance(record)
    compiled, working, overlay, findings = enrich_mod.working_compiled(ws, rescrub=True)
    plan = enrich_mod.load_plan(ws)
    if plan is not None:
        # The invariant check again, on the template about to be frozen.
        from coquill_engine.authoring import invariant

        base = ws.dir / "sources" / f"{plan.base_source_id}.docx"
        again = invariant.check(base, enrich_mod.tagged_template(ws), plan)
        if again.result != "PASS":
            raise _blocked(
                "the tagged template fails the invariant check",
                hint=f"run `author tag {ws.id}` again",
                failed=[c.name for c in again.checks if c.status == "FAIL"],
            )
    check_roundtrip(ws, compiled.template.sha256)
    wsmod.require_ready(record, "S7")
    errors = [f for f in findings if f.severity is Severity.ERROR]
    if errors:
        raise _blocked(
            f"{len(errors)} lint error(s) in the template or overlay",
            hint=f"run `author enrich {ws.id}`",
            findings=[f"{f.code}: {f.message}" for f in errors[:10]],
        )
    defaults, wording = enrich_mod.unaccepted(ws, overlay)
    if defaults or wording:
        raise _blocked(
            "the author has not accepted: "
            + "; ".join(
                [f"default of {n}" for n in defaults]
                + [f"printing text at {p}" for p in wording]
            ),
            hint="accept each default (accept_defaults) and record who wrote each "
            "printing text (wording_origins) with `author enrich`, or remove them",
            defaults=defaults,
            wording=wording,
        )
    pack = record.pack
    pack_root = ws.paths.templates / pack
    version_dir = pack_root / "versions" / version
    if version_dir.exists():
        raise _blocked(
            f"version {version} of {pack} is already frozen; versions are written once",
            hint="freeze with a new version number",
        )

    # 1. build the pack in staging
    staging = ws.dir / STAGING
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "tests").mkdir(parents=True)
    template = staging / f"{pack}.docx"
    result = enrich_mod.scrub_template(
        enrich_mod.tagged_template(ws), template, overlay, plan, pack=pack
    )
    keep, _remove = enrich_mod.scrub_lists(overlay, plan)
    checked = word_scrub.verify_scrubbed(template, result, keep=keep)
    left = [f for f in checked if f.code == "OUT010"]
    kept_on_purpose = [f for f in checked if f.code == "DOC021"]
    if left:
        raise _blocked(
            "metadata is left in the template after the scrub: "
            + ", ".join(f.subject or "" for f in left),
            findings=[f.message for f in left],
        )
    template_sha = enrich_mod.sha256_file(template)

    sources = [s for s in record.sources if not s.refused]
    overlay.meta.status = TemplateStatus.READY
    overlay.meta.version = version
    overlay.meta.approved = Approval(by=by, on=now[:10], template_sha256=template_sha)
    overlay.meta.provenance = PackProvenance(
        source="; ".join(s.origin for s in sources),
        licence="; ".join(s.licence for s in sources if s.licence) or None,
        attribution="; ".join(s.attribution for s in sources if s.attribution) or None,
        share_scope=min(
            (s.share_scope for s in sources), key=_SCOPES.index, default="private"
        ),
    )
    overlay.review = "required"
    overlay_text = dump_overlay(overlay)
    (staging / "coquill.yaml").write_text(overlay_text, encoding="utf-8")
    final_overlay, _ = parse_overlay(overlay_text)
    final = enrich_mod.compile_file(
        template,
        final_overlay,
        pack=pack,
        overlay_sha256=enrich_mod.sha256_file(staging / "coquill.yaml"),
    )
    final_errors = [f for f in final.findings if f.severity is Severity.ERROR]
    if final_errors or final.overlay.status is not TemplateStatus.READY:
        raise _blocked(
            "the frozen pack does not compile as ready",
            findings=[f"{f.code}: {f.message}" for f in final_errors[:10]],
        )

    # 2. the author's regression cases, kept; fictitious ones added beside
    tests = carry_author_tests(ws, pack_root, staging / "tests")
    today = today_for(final).isoformat()
    for case in (1, 2):
        answers = fake_answers(final, case)
        name = f"{GENERATED}{case}"
        (staging / "tests" / f"{name}.answers.yaml").write_text(
            yamlio.dump(answers), encoding="utf-8"
        )
        try:
            _job, docx, _o = prove_mod._render(
                final,
                template,
                answers,
                name,
                ws.dir / "build" / "freeze_renders" / name,
                now=now,
                today=today,
                draft=False,
            )
        except CoquillError as exc:
            raise _blocked(
                f"the invented answers for the regression test {name} do not "
                f"render: {exc.message}",
                hint="check the overlay's rules and defaults (a rule the invented "
                "values break), or add a test of your own under the workspace's "
                "tests/ folder",
                gaps=(exc.details or {}).get("gaps", []),
            ) from None
        (staging / "tests" / f"{name}.expected.txt").write_text(
            docx_to_text(docx), encoding="utf-8", newline="\n"
        )
        tests += [f"tests/{name}.answers.yaml", f"tests/{name}.expected.txt"]

    # 3. leak check over every pack file
    # What the author deliberately put in the overlay (an accepted default,
    # printing text with a recorded origin) is not a leak of a source.
    acc = enrich_mod.load_accepted(ws)
    chosen = {norm(v) for v in acc["defaults"].values()}
    chosen |= {norm(w["text"]) for w in acc["wording"].values()}
    values = [(v, sid) for v, sid in source_values(ws, plan) if norm(v) not in chosen]
    leaks = leak_check(staging, values, docx_to_text(template))
    if leaks:
        files = sorted({lk.file for lk in leaks})
        raise _blocked(
            "a source value is in the pack: " + ", ".join(files),
            hint="remove the client's values from the listed files (use invented "
            "values), then freeze again",
            leaks=[
                {"file": lk.file, "value": mask(lk.value), "source_id": lk.source_id}
                for lk in leaks
            ],
        )

    # 4. write the version folder once, then the root copy
    version_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = version_dir.parent / f".{version}.partial"
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(staging, tmp)
    tmp.rename(version_dir)
    kept = preserve_unfrozen_root(pack_root, ws.dir / "original")
    for old in sorted(pack_root.iterdir()):
        if old.name in ("versions", ".coquill"):
            continue
        if old.is_file() and (
            old.suffix.lower() == ".docx" or old.name == "coquill.yaml"
        ):
            old.unlink()
        elif old.is_dir() and old.name == "tests":
            shutil.rmtree(old)
    for item in sorted(staging.iterdir()):
        if item.is_dir():
            shutil.copytree(item, pack_root / item.name)
        else:
            shutil.copy2(item, pack_root / item.name)

    model_rows = model_wording_rows(ws)
    rec = FreezeRecord(
        pack=pack,
        version=version,
        status="ready",
        approved_by=by,
        approved_on=now[:10],
        template_sha256=template_sha,
        overlay_sha256=enrich_mod.sha256_file(pack_root / "coquill.yaml"),
        engine_version=ENGINE_VERSION,
        pack_dir=_rel(ws.paths.root, pack_root),
        snapshot_dir=_rel(ws.paths.root, version_dir),
        tests=tests,
        leak_check=[],
        scrubbed=list(result.removed),
        reported=[f"{k}: {v}" for k, v in sorted(result.reported.items())]
        + [f"kept on purpose (scrub.keep): {f.message}" for f in kept_on_purpose],
        model_wording_rows=[r for r, _ in model_rows],
        provenance=[s.source_id for s in sources],
    )
    if kept:
        rec.reported.append(
            "the pack root held a template no version folder had: kept in "
            + _rel(ws.paths.root, Path(kept))
        )
    util.atomic_write(ws.dir / FREEZE_FILE, dumps(rec).encode("utf-8"))
    shutil.rmtree(ws.dir / "build" / "freeze_renders", ignore_errors=True)
    wsmod.mark_stage(
        record,
        "S7",
        "done",
        now=now,
        inputs_sha256=template_sha[:32] + rec.overlay_sha256[:32],
    )
    return rec


#: Name prefix of the cases freeze generates; no author case may use it.
GENERATED = "coquill_generated_"


def carry_author_tests(ws, pack_root: Path, dest: Path) -> list[str]:
    """Copy the author's regression cases into ``dest``: the pack's own
    ``tests/`` (an adopted or earlier-frozen pack) and ``<workspace>/tests/``.
    Cases freeze generated earlier (``coquill_generated_*``) are not carried:
    they are generated again. The same file name from both places with
    different content, or an author file using the generated prefix, is
    refused; nothing is overwritten (hard rule 5)."""
    dest.mkdir(parents=True, exist_ok=True)
    taken: dict[str, Path] = {}
    out = []
    for folder, generated_ok in (
        (pack_root / "tests", True),
        (ws.dir / "tests", False),
    ):
        if not folder.is_dir():
            continue
        for f in sorted(p for p in folder.iterdir() if p.is_file()):
            if f.name.startswith(GENERATED):
                if generated_ok:
                    continue
                raise _blocked(
                    f"tests/{f.name}: the prefix {GENERATED} is reserved for the "
                    "cases freeze generates",
                    hint="rename the case",
                )
            prev = taken.get(f.name)
            if prev is not None:
                if prev.read_bytes() == f.read_bytes():
                    continue
                raise _blocked(
                    f"two different regression files are named tests/{f.name} "
                    f"({_rel(ws.paths.root, prev)} and {_rel(ws.paths.root, f)})",
                    hint="rename one of them; freeze never overwrites a case",
                )
            taken[f.name] = f
            shutil.copy2(f, dest / f.name)
            out.append(f"tests/{f.name}")
    return out


def preserve_unfrozen_root(pack_root: Path, keep_dir: Path) -> str | None:
    """Before the root copy is replaced: a root template that no
    ``versions/`` folder holds (a hand-made pack, an ``adopt`` source) is
    copied, with its overlay and tests, to ``<keep_dir>/unfrozen-<sha12>/``
    in the authoring workspace, so freezing never deletes a template (AUT-9)
    and the unscrubbed original never stays in the shareable pack (hard rule
    4). Returns that folder or None."""
    if not pack_root.is_dir():
        return None
    docs = sorted(
        p for p in pack_root.iterdir() if p.is_file() and p.suffix.lower() == ".docx"
    )
    if not docs:
        return None
    frozen = {
        _sha(p)
        for p in (pack_root / "versions").rglob("*.docx")
        if (pack_root / "versions").is_dir()
    }
    if all(_sha(d) in frozen for d in docs):
        return None
    dest = keep_dir / f"unfrozen-{_sha(docs[0])[:12]}"
    if dest.exists():
        return str(dest)
    dest.mkdir(parents=True)
    for item in sorted(pack_root.iterdir()):
        if item.name in ("versions", ".coquill"):
            continue
        if item.is_file() and (
            item.suffix.lower() == ".docx" or item.name == "coquill.yaml"
        ):
            shutil.copy2(item, dest / item.name)
        elif item.is_dir() and item.name == "tests":
            shutil.copytree(item, dest / "tests")
    return str(dest)


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def printed_wording(ws) -> list[tuple[str, str, str]]:
    """(path, text, origin) of every overlay text that prints (Gate 2)."""
    from coquill_engine.authoring import enrich as enrich_mod

    overlay = enrich_mod.load_draft(ws)[0]
    acc = enrich_mod.load_accepted(ws)["wording"]
    return [
        (p, t, acc.get(p, {}).get("origin", "?"))
        for p, t in sorted(enrich_mod.printed_texts(overlay).items())
    ]


def model_wording_rows(ws) -> list[tuple[str, dict[str, str]]]:
    """Accepted rows whose added wording the model drafted (Gate 2 shows them)."""
    if not (ws.dir / "proposal.json").is_file():
        return []
    from coquill_engine.authoring.proposal import effective_class, load_table

    out = []
    for row in load_table(ws).rows:
        d = row.decision
        if d is None or effective_class(row) in ("rejected", "unknown"):
            continue
        if d.wording_origin == "model_accepted":
            out.append((row.id, dict(d.wording)))
    return out


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()
