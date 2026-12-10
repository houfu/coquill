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
from typing import Any, NamedTuple

FREEZE_FILE = "freeze.json"
STAGING = "build/freeze"
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")
_SCOPES = ("private", "firm", "public")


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


def rerun_roundtrip(ws, *, now: str) -> list[str]:
    """Freeze runs the S6 comparison again on the template it is about to
    freeze and the answer sets S6 stored; it never trusts
    ``prove/roundtrip.json`` (DESIGN §12.6a). Returns the proof's notes."""
    import shutil

    from coquill_engine.authoring import prove as prove_mod

    answers = prove_mod.stored_answers(ws)
    if not answers:
        raise _blocked(
            "the template has not been proved",
            hint=f"run `author prove {ws.id}` first",
        )
    renders = ws.dir / "build" / "freeze_proof"
    if renders.exists():
        shutil.rmtree(renders)
    report, _jobs, _files, notes = prove_mod.roundtrip(
        ws, answers, now=now, renders=renders
    )
    shutil.rmtree(renders, ignore_errors=True)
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
    return notes


class Guarded(NamedTuple):
    """A value the pack must not contain (DESIGN §12.7a)."""

    value: str
    source_id: str
    origin: str  # row id, or "answer <field>"


NO_SOURCES = "leak check not applicable: no source documents"
_DATE_RE = re.compile(
    r"^\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4})\s*$"
)
_UNGUARDED_TYPES = ("boolean", "choice", "date")


def norm(text: str) -> str:
    """Case-folded, punctuation removed, runs of spaces collapsed."""
    return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())


def guarded_sources(ws) -> list[str]:
    """The sources whose values are guarded: precedents and examples (an
    adopted workspace has none: its one source is the template itself)."""
    from coquill_engine.authoring import prove as prove_mod

    if ws.record.entry == "S5":
        return []
    table = None
    if (ws.dir / "proposal.json").is_file():
        from coquill_engine.authoring.proposal import load_table

        table = load_table(ws)
    return sorted(
        s.source_id
        for s in ws.record.sources
        if not s.refused and prove_mod.source_kind(s, table) in ("precedent", "example")
    )


def guarded_values(ws, plan, compiled) -> list[Guarded]:
    """Only precedent and example sources are guarded, never a form's own
    text: the source literal at each accepted variable row (an option is a
    boolean or a choice), and every S6 answer for such a source. Not
    guarded: dates, numbers of fewer than 4 digits, boolean and choice
    values. An adopted pack with no sources guards nothing."""
    from coquill_engine.authoring import prove as prove_mod

    if ws.record.entry == "S5":
        return []
    table = None
    if (ws.dir / "proposal.json").is_file():
        from coquill_engine.authoring.proposal import load_table

        table = load_table(ws)
    sources = {
        s.source_id
        for s in ws.record.sources
        if not s.refused and prove_mod.source_kind(s, table) in ("precedent", "example")
    }
    out: list[Guarded] = []
    if table is not None:
        from coquill_engine.authoring.proposal import effective_class

        for row in table.rows:
            if effective_class(row) != "variable":
                continue
            if row.type is not None and row.type.value in _UNGUARDED_TYPES:
                continue
            for ev in row.evidence:
                if ev.source_id in sources:
                    out.append(Guarded(ev.text, ev.source_id, row.id))
    types = {}
    for name, spec in compiled.fields.items():
        types[name] = spec.type.value
        for attr, ispec in spec.item_fields.items():
            types[attr] = ispec.type.value
    for sid, answers in sorted(prove_mod.stored_answers(ws).items()):
        if sid not in sources:
            continue
        for name, value in _flat(answers):
            if types.get(name) in _UNGUARDED_TYPES:
                continue
            out.append(Guarded(value, sid, f"answer {name}"))
    clean, seen = [], set()
    for g in out:
        v = (g.value or "").strip()
        digits = re.sub(r"\D", "", v)
        if not v or _DATE_RE.match(v) or (v.isdigit() and len(v) < 4):
            continue
        if prove_mod._SCAFFOLD.match(v):
            continue  # form scaffolding ("[insert name]", "____") is no one's data
        if not re.search(r"[^\W\d_]", v) and len(digits) < 4:
            continue
        key = (norm(v), g.source_id)
        if key in seen:
            continue
        seen.add(key)
        clean.append(Guarded(v, g.source_id, g.origin))
    return clean


def _flat(obj, name: str = "") -> list[tuple[str, str]]:
    if isinstance(obj, str):
        return [(name, obj)]
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for x in _flat(v, str(k))]
    if isinstance(obj, list):
        return [x for v in obj for x in _flat(v, name)]
    return []


def fixed_words(template: Path, ws) -> set[str]:
    """Words of the base template's text outside tagged spans, and of text
    under a rejected row: the author decided it is fixed text."""
    from coquill_engine.word.text import docx_to_text

    text = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", " ", docx_to_text(template), flags=re.S)
    words = set(norm(text).split())
    if (ws.dir / "proposal.json").is_file():
        from coquill_engine.authoring.proposal import effective_class, load_table

        for row in load_table(ws).rows:
            if effective_class(row) == "rejected":
                for ev in row.evidence:
                    words |= set(norm(ev.text).split())
    return words


def _needles(
    g: Guarded, fixed: set[str]
) -> tuple[list[str], list[str], str | None, str | None]:
    """(phrases, tokens, digit string, amount integer) for one value:
    (a) the whole value; (b) each distinctive token: a word of at least 5
    letters, capitalised in the source, not in the fixed text; (c) the
    digits of a value with at least 6; (d) an amount's integer part of at
    least 4 digits."""
    whole = norm(g.value)
    # (a) the whole value, one word or many (DESIGN §23): only a one-word
    # value the template's own fixed text already says ("the courts of
    # Singapore") cannot be told from the template's wording.
    phrases = [whole] if whole and (" " in whole or whole not in fixed) else []
    words = re.findall(r"[^\W\d_]+", g.value)
    # A sentence's first word is capitalised by grammar, not as a name.
    sentence = any(len(w) >= 3 and w.islower() for w in words[1:])
    tokens = [
        w.casefold()
        for k, w in enumerate(words)
        if len(w) >= 5
        and w[0].isupper()
        and not (k == 0 and sentence)
        and w.casefold() not in fixed
    ]
    # (c) a number of 6+ digits written with separators (an account number
    # "003-918274-5", a phone "+65 9123 4567"): its digits, joined
    runs = [r for r in _digit_runs(g.value) if len(r) >= 6]
    digit_run = max(runs, key=len) if runs else None
    amount = None
    m = re.fullmatch(
        r"\s*(?:[A-Z]{3}|S?\$|US\$)?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*(?:[A-Z]{3})?\s*",
        g.value,
    )
    if m:
        integer = m.group(1).replace(",", "")
        if len(integer) >= 4:
            amount = integer
    return phrases, sorted(set(tokens)), digit_run, amount


_STORY_PART = re.compile(
    r"^word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$"
)


def _story_text(raw: bytes) -> str:
    """A story part's text paragraph by paragraph, runs joined (DESIGN §24):
    a value split across runs reads as one word, as ``fixed_words`` reads it."""
    from coquill_engine.word.text import all_paragraphs, paragraph_text, parse

    return "\n".join(paragraph_text(p) for p in all_paragraphs(parse(raw)))


def _file_texts(
    pack_dir: Path, extra: list[tuple[str, Path]] = ()
) -> list[tuple[str, str, str]]:
    """(relative file name, text, markup) for every pack file except the
    engine's generated tests, plus ``extra`` (other files kept in the pack
    root: a readme); a .docx gives one entry per part, with the unescaped
    markup (attribute values: alt text, link targets) apart."""
    files = [
        (p.relative_to(pack_dir).as_posix(), p)
        for p in sorted(pack_dir.rglob("*"))
        if p.is_file()
    ] + list(extra)
    out = []
    for rel, path in files:
        if path.name.startswith(GENERATED):
            continue  # the engine's fictitious sample vocabulary only
        if path.suffix.lower() == ".docx":
            try:
                out += _docx_texts(rel, path)
                continue
            except (zipfile.BadZipFile, OSError, KeyError):
                pass  # not a Word package (a "~$" lock file): plain bytes below
        out.append((rel, path.read_bytes().decode("utf-8", "replace"), ""))
    return out


def _docx_texts(rel: str, path: Path) -> list[tuple[str, str, str]]:
    """One entry per part. A story part is searched twice, as separate
    entries so the two readings never join into one match (DESIGN §25):
    paragraph by paragraph with the runs joined (a value split across runs),
    and with every tag replaced by a space (field instructions and any other
    text node: a link target in a HYPERLINK field)."""
    out = []
    with zipfile.ZipFile(path) as z:
        for name in sorted(z.namelist()):
            data = z.read(name)
            raw = data.decode("utf-8", "replace")
            spaced = html.unescape(re.sub(r"<[^>]+>", " ", raw))
            if _STORY_PART.match(name):
                try:
                    out.append((f"{rel}:{name}", _story_text(data), ""))
                except Exception:  # noqa: BLE001 - not XML: the spaced reading
                    pass
                out.append((f"{rel}:{name}", spaced, html.unescape(raw)))
            elif name.endswith((".xml", ".rels")):
                out.append((f"{rel}:{name}", spaced, html.unescape(raw)))
            else:
                out.append((f"{rel}:{name}", raw, ""))
    return out


def kept_root_files(pack_root: Path) -> list[tuple[str, Path]]:
    """Files freeze leaves in the pack root besides what it writes: anything
    other than the template, ``coquill.yaml``, ``tests/`` (carried into the
    staging copy), ``versions/`` and the ``.coquill`` cache. A readme."""
    if not pack_root.is_dir():
        return []
    out = []
    for p in sorted(pack_root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(pack_root)
        top = rel.parts[0]
        if top in ("versions", ".coquill", "tests"):
            continue
        if len(rel.parts) == 1 and (
            p.suffix.lower() == ".docx" or p.name == "coquill.yaml"
        ):
            continue
        out.append((rel.as_posix(), p))
    return out


def _digit_runs(text: str) -> list[str]:
    return [re.sub(r"\D", "", r) for r in re.findall(r"\d(?:[\d\s\-./()]*\d)?", text)]


def _numbers(text: str) -> set[str]:
    return {
        n.replace(",", "")
        for n in re.findall(
            r"(?<![\d.])\d{1,3}(?:,\d{3})+(?![\d,])|(?<![\d.,])\d+", text
        )
    }


def leak_check(
    pack_dir: Path,
    guarded: list[Guarded],
    fixed: set[str],
    extra: list[tuple[str, Path]] = (),
) -> list[dict]:
    """Findings: {file, matching, value, source_id, origin}."""
    prepared = [(g, *_needles(g, fixed)) for g in guarded]
    findings = []
    merged: dict[tuple, dict] = {}
    for name, text, markup in _file_texts(pack_dir, extra):
        hay = f" {norm(text)} "
        full = f" {norm(text + ' ' + markup)} " if markup else hay
        runs = [r for r in _digit_runs(text) if len(r) >= 6]
        nums = _numbers(text)
        for g, phrases, tokens, digit_run, amount in prepared:
            hits = [p for p in phrases if f" {p} " in (full if " " in p else hay)]
            hits += [t for t in tokens if f" {t} " in hay]
            if digit_run:
                hits += [r for r in runs if digit_run in r or r in digit_run][:1]
            if amount and amount in nums:
                hits.append(amount)
            if hits:
                key = (name, g.value, g.source_id)
                if key in merged:  # the same part read the other way
                    merged[key]["matching"] = sorted(
                        set(merged[key]["matching"]) | set(hits)
                    )
                    continue
                merged[key] = {
                    "file": name,
                    "matching": sorted(set(hits)),
                    "value": g.value,
                    "source_id": g.source_id,
                    "origin": g.origin,
                }
                findings.append(merged[key])
    return findings


def _as_written(finding: dict) -> list[str]:
    """The matching words as the source writes them (``merlion`` ->
    ``Merlion``), so the refusal names what is left to remove."""
    value = finding["value"]
    out = []
    for m in finding["matching"]:
        hit = re.search(
            r"(?i)(?<![\w])" + r"\W+".join(map(re.escape, m.split())) + r"(?![\w])",
            value,
        )
        out.append(hit.group(0) if hit else m)
    return out


def mask(value: str) -> str:
    return value[:2] + "…" + value[-1:] if len(value) > 4 else value[:1] + "…"


def apply_leak_acks(findings: list[dict], acks) -> tuple[list[dict], list[dict]]:
    """AWAITING THE OWNER'S CONFIRMATION (DESIGN §12.7a): the author may
    overrule a finding in the freeze body, ``leak_ack: [{value, reason}]``.
    An entry naming the guarded value overrules the finding; an entry
    naming a matching word removes only that word, and the finding stays
    while any other matching word is left (DESIGN §24). Returns (findings still blocking, acknowledged findings with the
    reason). The one code path for this rule; remove it here to withdraw it."""
    from coquill_engine.errors import GrammarError

    if not acks:
        return findings, []
    if not isinstance(acks, list) or not all(
        isinstance(a, dict) and a.get("value") and a.get("reason") for a in acks
    ):
        raise GrammarError("leak_ack is a list of {value, reason}")
    left, done = [], []
    named = {norm(str(a["value"])): str(a["reason"]) for a in acks}
    for f in findings:
        if norm(f["value"]) in named:  # the whole value is overruled
            done.append(dict(f, reason=named[norm(f["value"])]))
            continue
        # An entry removes only the word it names (DESIGN §24): the finding
        # stays while any other matching word is not overruled.
        rest = [m for m in f["matching"] if norm(m) not in named]
        if rest:
            left.append(dict(f, matching=rest))
        else:
            reasons = sorted({named[norm(m)] for m in f["matching"]})
            done.append(dict(f, reason="; ".join(reasons)))
    return left, done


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


def freeze(ws, *, by: str, version: str, now: str, leak_ack=None):
    """-> FreezeRecord; raises FreezeBlocked."""
    from coquill_engine import ENGINE_VERSION, util, yamlio
    from coquill_engine.authoring import enrich as enrich_mod
    from coquill_engine.authoring import prove as prove_mod
    from coquill_engine.authoring import workspace as wsmod
    from coquill_engine.errors import CoquillError, UsageError
    from coquill_engine.render.context import today_for
    from coquill_engine.schema._base import dumps
    from coquill_engine.schema.authoring import FreezeRecord, LeakFinding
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
    proof_notes = rerun_roundtrip(ws, now=now)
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

    # 3. leak check over every pack file (DESIGN §12.7a)
    guarded = guarded_values(ws, plan, final)
    from_sources = guarded_sources(ws)
    if not guarded and from_sources:
        # DESIGN §22 "Nothing accepted": never a clean check over nothing.
        # A warning, not a refusal: an option-only template is legitimate.
        n = len(from_sources)
        leak_line = (
            f"leak check: WARNING: no values to guard from {n} precedent or "
            f"example source(s) ({', '.join(from_sources)}): every name and "
            "figure in the source stays in the template as written; no check "
            "was run"
        )
    elif not guarded:
        why = (
            NO_SOURCES
            if ws.record.entry == "S5"
            else "no precedent or example source (a blank form)"
        )
        leak_line = f"leak check: no values to guard ({why}); no check was run"
    else:
        used = sorted({g.source_id for g in guarded})
        leak_line = (
            f"leak check: {len(guarded)} value(s) guarded from {len(used)} "
            f"source(s) ({', '.join(used)})"
        )
    leak_notes = [leak_line]
    findings = leak_check(
        staging, guarded, fixed_words(template, ws), kept_root_files(pack_root)
    )
    findings, acknowledged = apply_leak_acks(findings, leak_ack)
    if guarded and not findings:
        leak_notes = [
            leak_line
            + (
                f": none found in the pack ({len(acknowledged)} finding(s) "
                "overruled by the author)"
                if acknowledged
                else ": none found in the pack"
            )
        ]
    if findings:
        named = {}
        for f in findings:
            named.setdefault(f["file"], set()).update(_as_written(f))
        raise _blocked(
            "a source value is in the pack: "
            + "; ".join(
                f"{name} ({', '.join(sorted(words))})"
                for name, words in sorted(named.items())
            ),
            hint="remove the client's values from the listed files (use invented "
            "values), then freeze again",
            leaks=[
                {
                    "file": f["file"],
                    "matching": f["matching"],
                    "value": mask(f["value"]),
                    "source_id": f["source_id"],
                    "origin": f["origin"],
                }
                for f in findings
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
        leak_check=[
            LeakFinding(
                file=f["file"],
                value=f"{mask(f['value'])} ({', '.join(f['matching'])}; "
                f"acknowledged: {f['reason']})",
                source_id=f["source_id"],
            )
            for f in acknowledged
        ],
        scrubbed=list(result.removed),
        reported=[f"{k}: {v}" for k, v in sorted(result.reported.items())]
        + [f"kept on purpose (scrub.keep): {f.message}" for f in kept_on_purpose],
        model_wording_rows=[r for r, _ in model_rows],
        provenance=[s.source_id for s in sources],
    )
    rec.reported += proof_notes + leak_notes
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
        for p, t in sorted(
            enrich_mod.printed_texts(overlay, enrich_mod.source_literals(ws)).items()
        )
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
