"""Rank packs against a request (``find``; GEN-5). Owner: WP-D (interview commands).

Deterministic, stdlib only (difflib + token overlap over pack name,
display_name, aliases, description). ``exact``: the request names a pack or
an alias exactly (case/punctuation-insensitive); ``probable``: top score >= 0.6
and >= 0.2 ahead of the next; ``weak``: top >= 0.3; ``none`` otherwise.
Reads overlays (meta only) and never compiles.

Readings this module makes (WP-D):

* "names exactly": after normalising (lower case, every run of characters
  outside ``[a-z0-9]`` becomes one space), the whole request equals a pack's
  folder name, display name or alias, or contains one of several words as a
  whole run of words (a one-word name must be the whole request once common
  words are dropped: "I need an NDA" names ``nda``, "a small favour" does not
  name ``small``); and exactly one pack is named that way. Two packs named in
  one request is not exact.
* score per pack = the best of, over its names (folder name, display name,
  aliases): the ``difflib`` ratio of request and name when it is at least
  0.75 (a near-exact name with a typo; lower ratios between short phrases are
  character noise), and the share of the name's words found in the request
  (a word counts when some request word has a ratio of 0.8 with it: plurals,
  typos); the description contributes its word overlap at 0.6 weight.
  Common words ("a", "the", "need", ...) are ignored.
* status is the *effective* status from the overlay's meta: ``ready`` only
  when ``approved.template_sha256`` equals the template's hash, as the
  overlay merge decides (OVL005 ``needs_review``, OVL013 ``draft``).
* ``match: none`` has ``confirm`` False and no candidates: there is nothing
  to confirm or start (PRD §5.5 step 1: stop and say so).
* candidates: packs scoring at least 0.3 (all of them for an exact match's
  runners-up), best first, at most ``limit``; none for ``match: none``.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

from coquill_engine.schema.response import FindCandidate, FindResult

EXACT, PROBABLE, WEAK, NONE = "exact", "probable", "weak", "none"
PROBABLE_MIN = 0.6
PROBABLE_LEAD = 0.2
WEAK_MIN = 0.3
DESCRIPTION_WEIGHT = 0.6
WORD_MATCH = 0.8  # difflib ratio for one word to count as present
WHOLE_MATCH = 0.75  # whole-request ratio below this counts for nothing

_STOP = frozenset(
    """a an the and or of for to in on with by from my our your their this that
    i we you me us please need want would like make draft prepare create new
    document template some can could help start do get""".split()
)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _words(text: str) -> list[str]:
    return [w for w in _norm(text).split() if w not in _STOP]


def _contains_phrase(request: str, name: str) -> bool:
    """``request`` names ``name`` (both normalised). A name of several words
    may sit anywhere in the request; a one-word name ("nda", "small") must be
    the whole request once common words are dropped, since a single word
    inside a sentence is too often an ordinary word."""
    if not name:
        return False
    if " " not in name:
        rest = [w for w in request.split() if w not in _STOP]
        return rest == [name] or request == name
    return f" {name} " in f" {request} "


def _meta(pack_dir: Path) -> dict:
    """``meta`` of the pack's overlay as strings (yamlio), or {}."""
    path = pack_dir / "coquill.yaml"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        from coquill_engine import yamlio

        data = yamlio.load(text)
    except Exception:  # noqa: BLE001 - a broken overlay is lint's business
        return {}
    meta = data.get("meta") if isinstance(data, dict) else None
    return meta if isinstance(meta, dict) else {}


def _str(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _effective_status(pack_dir: Path, meta: dict) -> str:
    declared = _str(meta.get("status")) or "draft"
    if declared != "ready":
        return declared if declared in ("draft", "needs_review") else "draft"
    approved = meta.get("approved")
    want = _str(approved.get("template_sha256")) if isinstance(approved, dict) else None
    if not want:
        return "draft"  # OVL013: ready without approval
    from coquill_engine.template.pack import choose_template

    template, _ = choose_template(pack_dir)
    if template is None:
        return "draft"
    from coquill_engine import util

    try:
        actual = util.sha256_file(template)
    except OSError:
        return "draft"
    return "ready" if actual == want else "needs_review"  # OVL005


def _aliases(meta: dict) -> list[str]:
    raw = meta.get("aliases")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [a for a in (_str(x) for x in raw) if a]


def _display(pack_dir: Path, meta: dict) -> str:
    return _str(meta.get("display_name")) or pack_dir.name.replace("_", " ")


def _hit(word: str, request_words: set[str]) -> bool:
    """A name word is in the request, allowing a typo or a plural."""
    if word in request_words:
        return True
    return any(
        difflib.SequenceMatcher(None, word, w).ratio() >= WORD_MATCH
        for w in request_words
    )


def _score(
    request: str, names: list[str], description: str | None
) -> tuple[float, str]:
    req_n = _norm(request)
    req_w = set(_words(request))
    best, why = 0.0, ""
    for label, name in names:
        n = _norm(name)
        if not n:
            continue
        ratio = difflib.SequenceMatcher(None, req_n, n).ratio()
        if ratio < WHOLE_MATCH:  # character noise between unrelated phrases
            ratio = 0.0
        words = _words(name) or n.split()
        overlap = sum(1 for w in words if _hit(w, req_w)) / len(words) if words else 0.0
        s = max(ratio, overlap)
        if s > best:
            best, why = s, f"{label} {name!r}"
    if description:
        words = set(_words(description))
        if words and req_w:
            hit = len(words & req_w) / len(req_w)
            s = DESCRIPTION_WEIGHT * hit
            if s > best:
                best, why = s, "description"
    return round(min(best, 1.0), 2), why


def find(request: str, search_dirs: list[Path], *, limit: int = 5) -> FindResult:
    from coquill_engine.template.pack import list_packs

    request = request or ""
    req_n = _norm(request)
    seen: set[str] = set()
    rows: list[tuple[float, FindCandidate, bool]] = []
    for pack_dir in list_packs(search_dirs):
        if pack_dir.name in seen:  # earlier search dirs win
            continue
        seen.add(pack_dir.name)
        meta = _meta(pack_dir)
        display = _display(pack_dir, meta)
        names = [("name", pack_dir.name), ("display name", display)] + [
            ("alias", a) for a in _aliases(meta)
        ]
        named = req_n != "" and any(
            _contains_phrase(req_n, _norm(n)) for _, n in names if _norm(n)
        )
        score, why = _score(request, names, _str(meta.get("description")))
        if named:
            score, why = 1.0, next(
                f"request names {label} {n!r}"
                for label, n in names
                if _norm(n) and _contains_phrase(req_n, _norm(n))
            )
        cand = FindCandidate(
            pack=pack_dir.name,
            display_name=display,
            score=score,
            status=_effective_status(pack_dir, meta),
            reason=why or "no overlap",
        )
        rows.append((score, cand, named))
    rows.sort(key=lambda r: (-r[0], r[1].pack))
    exact = [r for r in rows if r[2]]
    if len(exact) == 1:
        rest = [r for r in rows if not r[2] and r[0] >= WEAK_MIN]
        picked = [exact[0][1]] + [r[1] for r in rest]
        return FindResult(match=EXACT, confirm=False, candidates=picked[:limit])
    top = rows[0][0] if rows else 0.0
    second = rows[1][0] if len(rows) > 1 else 0.0
    if top >= PROBABLE_MIN and top - second >= PROBABLE_LEAD:
        match = PROBABLE
    elif top >= WEAK_MIN:
        match = WEAK
    else:
        return FindResult(match=NONE, confirm=False, candidates=[])
    picked = [r[1] for r in rows if r[0] >= WEAK_MIN]
    return FindResult(match=match, confirm=True, candidates=picked[:limit])
