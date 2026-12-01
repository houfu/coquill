"""Drive the authoring stages (`author intake ... freeze`, `adopt`) through the
real CLI, as the skill does, and read the results with the standard library.

The bracketed form and the two spike 1 drafts are read from the repository's
fixtures by path. Row numbers (R003, R016 ...) are the proposal rows the
engine writes for those fixtures.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FORM = REPO / "tests" / "authoring" / "fixtures" / "bracketed_form.docx"
SPIKE1 = REPO / "tests" / "corpus" / "spike1" / "drafts"
SPIKE2_P1 = (
    REPO
    / "tests"
    / "corpus"
    / "spike2"
    / "precedents"
    / "p1_helios_grid_baker_finch_signed_2026-04.docx"
)
NOW = "2026-12-01T10:00:00+08:00"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

QA = (
    "answers: {Q1: designed option, Q2: nothing, Q3: 'no', Q4: as shown, "
    "Q5: definition only, Q6: always asked, Q7: free text, Q8: deal fact}"
)
ONE = "{action: accept, class: one_off, answers: {Q1: negotiated, Q2: nothing}}"


def V_(name: str, typ: str = "text") -> str:
    return f"{{action: accept, class: variable, name: {name}, type: {typ}, {QA}}}"


SPECIAL = {
    "R003": V_("supplier_name"),
    "R007": V_("customer_address"),
    "R015": "{action: accept, class: artefact}",
}
OVERLAY = (
    "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Services, category: legal}\n"
    "  fields:\n    supplier_name: {label: Supplier}\n"
    "    customer_address: {label: Customer address}\nby: Vera Verifier\n!end\n"
)
ANSWERS = (
    "turn: 6\nsrc1:\n  supplier_name: Kestrel Analytics Pte. Ltd.\n"
    "  customer_address: 9 Imaginary Lane\n!end\n"
)
FREEZE = "turn: 9\nby: Vera Verifier\n!end\n"


class Cli:
    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "templates").mkdir(parents=True, exist_ok=True)
        self.env = dict(os.environ)
        self.env["PYTHONPATH"] = f"{REPO / 'engine'}:{REPO / 'vendor'}"
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.env["COQUILL_NOW"] = NOW

    def __call__(self, *argv, body=None, js=False):
        args = [
            sys.executable,
            "-m",
            "coquill_engine",
            *argv,
            "--project",
            str(self.root),
        ]
        if js:
            args.append("--json")
        if body is not None:
            n = len(list(self.root.glob("_body_*.yaml"))) + 1
            f = self.root / f"_body_{n:02d}.yaml"
            f.write_text(body, encoding="utf-8")
            args += ["--in", str(f)]
        p = subprocess.run(
            args,
            capture_output=True,
            text=True,
            env=self.env,
            cwd=self.root,
            stdin=subprocess.DEVNULL,
        )
        if js:
            try:
                return p.returncode, json.loads(p.stdout)
            except Exception:
                return p.returncode, {"_raw": p.stdout, "_err": p.stderr}
        return p.returncode, p.stdout


def copy_ws(src_root: Path, dst_parent: Path) -> tuple[Path, Cli]:
    """A fresh copy of a whole project (so one stage can be tried on it)."""
    dst = Path(dst_parent) / "proj"
    Path(dst_parent).mkdir(parents=True, exist_ok=True)
    shutil.copytree(src_root, dst)
    return dst, Cli(dst)


# ----------------------------------------------------------- workspace parts


def mutate(docx: Path, part: str, fn) -> None:
    """Rewrite one XML part of a .docx in place; the part must change."""
    tmp = docx.with_suffix(".tmp")
    changed = False
    with (
        zipfile.ZipFile(docx) as zin,
        zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == part:
                new = fn(data.decode("utf-8")).encode("utf-8")
                changed = new != data
                data = new
            zout.writestr(item, data)
    tmp.replace(docx)
    assert changed, f"mutation did not change {part}"


def sub1(old: str, new: str):
    def f(s: str) -> str:
        assert old in s, old
        return s.replace(old, new, 1)

    return f


def paras(docx: Path, part: str = "word/document.xml") -> list[str]:
    """Visible paragraph texts of one part (deleted text left out), read with lxml."""
    import lxml.etree as E

    with zipfile.ZipFile(docx) as z:
        if part not in z.namelist():
            return []
        root = E.fromstring(z.read(part))
    out = []
    for p in root.iter(W + "p"):
        s = []
        for el in p.iter():
            if el.tag == W + "t":
                anc, dead = el.getparent(), False
                while anc is not None and anc is not p:
                    if anc.tag in (W + "del", W + "moveFrom"):
                        dead = True
                    anc = anc.getparent()
                if not dead:
                    s.append(el.text or "")
            elif el.tag == W + "tab":
                s.append("\t")
            elif el.tag in (W + "br", W + "cr"):
                s.append("\n")
        out.append("".join(s))
    return out


def intake(
    base: Path,
    name: str,
    sources: list[Path],
    *,
    pack="t",
    base_src=None,
    origin="fictitious form",
    basis="firm_form",
    scope="firm",
    mut=None,
):
    """Create a project with one workspace through S0, S1 and S2 (propose)."""
    root = Path(base) / name / "proj"
    root.mkdir(parents=True)
    copies = []
    for i, src in enumerate(sources):
        d = (
            Path(base)
            / name
            / (f"form.docx" if len(sources) == 1 else f"src{i + 1}.docx")
        )
        shutil.copy2(src, d)
        copies.append(d)
    if mut:
        mutate(copies[0], *mut)
    cli = Cli(root)
    entries = "".join(
        f'  {d.name}: {{origin: "{origin}", share_scope: {scope}, '
        f'reuse: {{basis: {basis}, quote: "our own form"}}}}\n'
        for d in copies
    )
    body = f"turn: 1\nconfirmed_by: Vera Verifier\nsources:\n{entries}!end\n"
    args = ["author", "intake", pack]
    for d in copies:
        args += ["--source", str(d)]
    args += ["--base", str(base_src or copies[0])]
    rc, out = cli(*args, body=body)
    assert rc == 0, out[:600]
    rc, out = cli("author", "extract", f"author/{pack}")
    assert rc == 0, out[:600]
    rc, out = cli("author", "propose", f"author/{pack}")
    assert rc == 0, out[:600]
    return root, cli


def decide_all(root, cli, pack, special=None, default="reject", add="", turn=3):
    tbl = json.loads((root / f"authoring/{pack}/proposal.json").read_text("utf-8"))
    special = special or {}
    rows = "\n".join(
        f"  {r['id']}: {special.get(r['id'], default)}" for r in tbl["rows"]
    )
    body = f"turn: {turn}\nby: Vera Verifier\ndecisions:\n{rows}\n{add}!end\n"
    return cli("author", "decide", f"author/{pack}", "--check", body=body)


def stage(cli, pack, name, body=None, version=False):
    args = ["author", name, f"author/{pack}"]
    if version:
        args += ["--version", "1.0.0"]
    return cli(*args, body=body)


def services_to_s4(base: Path, name="svc", special=None, mut=None, default=ONE):
    """The bracketed form after Gate 1 and `author tag`."""
    root, cli = intake(base, name, [FORM], mut=mut)
    rc, out = decide_all(root, cli, "t", special or SPECIAL, default)
    assert rc == 0, out[:600]
    rc, out = stage(cli, "t", "tag")
    assert rc == 0, out[:600]
    return root, cli


def run_stages(
    cli, pack="t", overlay=OVERLAY, answers=ANSWERS, freeze=FREEZE, stop=None
):
    """enrich, prove, freeze; returns {stage: (rc, text)} up to the first refusal."""
    done = {}
    for s, body in (("enrich", overlay), ("prove", answers), ("freeze", freeze)):
        rc, out = stage(cli, pack, s, body, version=(s == "freeze"))
        done[s] = (rc, out)
        if rc != 0 or s == stop:
            break
    return done


def roundtrip(root, pack="t") -> dict:
    return json.loads(
        (root / f"authoring/{pack}/prove/roundtrip.json").read_text("utf-8")
    )


def unexpected(root, pack="t") -> list[dict]:
    r = roundtrip(root, pack)
    return [
        d
        for res in r["results"]
        for d in res["deviations"]
        if d["label"] == "UNEXPECTED"
    ]


def frozen_texts(root, pack="t") -> list[str]:
    return paras(root / "templates" / pack / f"{pack}.docx")


def is_ready(root, pack="t") -> bool:
    f = root / "templates" / pack / "coquill.yaml"
    return (
        f.is_file() and re.search(r"status:\s*ready", f.read_text("utf-8")) is not None
    )


def fill(cli, root, pack, answers_text: str, name="a.yaml"):
    f = Path(root) / name
    f.write_text(answers_text, encoding="utf-8")
    rc, out = cli("fill", pack, "--answers", str(f), "--no-pdf", js=True)
    docx = None
    for o in (out.get("outputs") or []) if isinstance(out, dict) else []:
        if o.get("kind") == "docx":
            docx = Path(root) / o["path"]
    return rc, out, docx


# ----------------------------------------------------- the spike 1 pair (CA)

#: how the spike 1 pair's rows are decided, found by the row's quoted text
#: (row numbers shift when the engine changes; the clauses do not)
CA_BY_QUOTE = {
    "Merlion Robotics Pte. Ltd.": V_("client_name"),
    "71 Ayer Rajah Crescent, #05-12, Singapore 139951": V_("client_address"),
    "legal@merlionrobotics.example": V_("client_email"),
    "Priya Raman": V_("consultant_name"),
    "22 Jalan Kembangan, Singapore 419127": V_("consultant_address"),
    "priya@ramanadvisory.example": V_("consultant_email"),
    "3.1 Site survey": V_("milestones", "list"),
    "3.1": V_("milestones.number"),
    "48,000": V_("total_fee"),
    "4.1 Bank Transfer Details": (
        "{action: accept, class: option, name: include_bank_details, "
        f"wording: {{'true': '', 'false': ''}}, {QA}}}"
    ),
    "5. INTELLECTUAL PROPERTY": (
        "{action: accept, class: option, name: include_ip_clause, "
        f"wording: {{'true': '', 'false': ''}}, {QA}}}"
    ),
    "Singapore": V_("governing_law"),
    "Singapore International Arbitration Centre": V_("arbitration_body"),
}
CA_BY_PREFIX = {
    "Design and delivery of a warehouse": V_("services_description"),
    "40% on signing": V_("payment_terms"),
}


def ca_decisions(root, pack="ca") -> dict[str, str]:
    tbl = json.loads((root / f"authoring/{pack}/proposal.json").read_text("utf-8"))
    out = {}
    for r in tbl["rows"]:
        q = r.get("quote") or ""
        d = CA_BY_QUOTE.get(q)
        if d is None:
            d = next((v for k, v in CA_BY_PREFIX.items() if q.startswith(k)), None)
        if q == "Site survey" and r["where"].get("span") == [4, 15]:
            d = V_("milestones.title")
        if d is not None and r.get("proposed_by") != "author":
            out[r["id"]] = d
    return out


def _ca_add(due_type: str = "date") -> str:
    spans = [
        ("0002", 59, 74, "12 January 2026", "agreement_date", "date"),
        (
            "0020",
            16,
            68,
            "On-site assessment of the Tuas and Jurong warehouses",
            "milestones.description",
            "text",
        ),
        ("0021", 13, 28, "30 January 2026", "milestones.due_date", due_type),
        ("0037", 11, 23, "DBS Bank Ltd", "bank_name", "text"),
        ("0038", 14, 28, "Raman Advisory", "bank_account_name", "text"),
        ("0039", 16, 28, "003-918274-5", "bank_account_number", "text"),
        ("0040", 11, 19, "DBSSSGSG", "bank_swift", "text"),
        ("0053", 51, 66, "12 January 2026", "client_signature_date", "date"),
        ("0055", 55, 70, "13 January 2026", "consultant_signature_date", "date"),
    ]
    out = "add:\n"
    for p, a, b, text, name, typ in spans:
        out += (
            f'  - {{where: {{paragraph: src1/body/{p}, span: [{a}, {b}]}}, text: "{text}", '
            f"class: variable, name: {name}, type: {typ}, {QA}}}\n"
        )
    return out


CA_OVERLAY = (
    "turn: 5\noverlay:\n  coquill: 3\n"
    "  meta: {display_name: Consulting Agreement, category: legal, locale: en-SG}\n"
    "  fields:\n    agreement_date: {label: Agreement date}\n"
    "    client_name: {label: Client}\n    milestones: {label: Milestones}\n"
    "accept_defaults: []\nby: Vera Verifier\n!end\n"
)

CA_ANS_SRC1 = """  agreement_date: 12 January 2026
  client_name: Merlion Robotics Pte. Ltd.
  client_address: "71 Ayer Rajah Crescent, #05-12, Singapore 139951"
  client_email: legal@merlionrobotics.example
  consultant_name: Priya Raman
  consultant_address: 22 Jalan Kembangan, Singapore 419127
  consultant_email: priya@ramanadvisory.example
  services_description: "Design and delivery of a warehouse automation feasibility study, including site surveys, vendor shortlisting and a final written report"
  milestones:
    - {number: "3.1", title: Site survey, description: On-site assessment of the Tuas and Jurong warehouses, due_date: 30 January 2026}
    - {number: "3.2", title: Vendor shortlist, description: Comparison of at least four automation vendors with pricing, due_date: 27 February 2026}
    - {number: "3.3", title: Final report, description: Written feasibility report and board presentation, due_date: 31 March 2026}
  total_fee: "48,000"
  payment_terms: "40% on signing, 30% on delivery of the vendor shortlist, 30% on acceptance of the final report"
  include_bank_details: 'yes'
  bank_name: DBS Bank Ltd
  bank_account_name: Raman Advisory
  bank_account_number: 003-918274-5
  bank_swift: DBSSSGSG
  include_ip_clause: 'yes'
  governing_law: Singapore
  arbitration_body: Singapore International Arbitration Centre
  client_signature_date: 12 January 2026
  consultant_signature_date: 13 January 2026
"""
CA_ANS_SRC2 = """  agreement_date: 3 August 2026
  client_name: Northwind Hospitality Group LLC
  client_address: "400 Harbor Street, Suite 210, Portland, OR 97204, United States"
  client_email: ops@northwindhospitality.example
  consultant_name: Daniel Okafor
  consultant_address: "18 Alder Lane, Seattle, WA 98101, United States"
  consultant_email: daniel@okaforconsulting.example
  services_description: Review of guest loyalty programme terms and preparation of a revised pricing model
  milestones:
    - {number: "3.1", title: Pricing model, description: Delivery of the revised pricing model spreadsheet and summary memo, due_date: 15 September 2026}
  total_fee: "12,500"
  payment_terms: Payable in full within 30 days of invoice
  include_bank_details: 'no'
  include_ip_clause: 'no'
  governing_law: the State of Oregon
  arbitration_body: American Arbitration Association
  client_signature_date: 3 August 2026
  consultant_signature_date: 4 August 2026
"""


def ca_answers(turn=6, edits=()):
    s1, s2 = CA_ANS_SRC1, CA_ANS_SRC2
    for old, new in edits:
        assert old in s1 + s2, old
        s1, s2 = s1.replace(old, new, 1), s2.replace(old, new, 1)
    return f"turn: {turn}\nsrc1:\n{s1}src2:\n{s2}!end\n"


def spike1_to_s4(base: Path, name="ca", due_type: str = "date"):
    """The two spike 1 drafts after Gate 1 and `author tag`."""
    drafts = sorted(SPIKE1.glob("*.docx"))
    root, cli = intake(
        base,
        name,
        drafts,
        pack="ca",
        origin="executed consulting agreement, fictitious",
        basis="engagement_terms",
        scope="private",
    )
    rc, out = decide_all(
        root, cli, "ca", ca_decisions(root), "reject", add=_ca_add(due_type)
    )
    assert rc == 0, out[:800]
    rc, out = stage(cli, "ca", "tag")
    assert rc == 0, out[:800]
    return root, cli


# ------------------------------------------------- the executed NDA (spike 2 P1)

MNDA_SPANS = [
    ("0027", 12, 33, "discloser_name", "text"),
    ("0031", 16, 28, "discloser_signatory_name", "text"),
    ("0031", 30, 53, "discloser_signatory_title", "text"),
    ("0033", 6, 19, "discloser_signature_date", "date"),
    ("0034", 12, 36, "recipient_name", "text"),
    ("0038", 16, 28, "recipient_signatory_name", "text"),
    ("0038", 30, 46, "recipient_signatory_title", "text"),
    ("0040", 6, 19, "recipient_signature_date", "date"),
]
MNDA_ANSWERS = """turn: 6
src1:
  discloser_name: Helios Grid Pte. Ltd.
  discloser_signatory_name: Tan Wei Ling
  discloser_signatory_title: Chief Executive Officer
  discloser_signature_date: 14 April 2026
  recipient_name: Baker & Finch Energy LLP
  recipient_signatory_name: Marcus Finch
  recipient_signatory_title: Managing Partner
  recipient_signature_date: 15 April 2026
  purpose: Evaluating a potential joint venture for the distribution of solar inverters in Southeast Asia
  effective_date: 14 April 2026
  nda_term: 2 years
  governing_law: GOVLAW
!end
"""


def mnda_to_s4(base: Path, name="mnda"):
    root, cli = intake(
        base,
        name,
        [SPIKE2_P1],
        pack="mnda",
        origin="executed NDA, fictitious parties",
        basis="engagement_terms",
        scope="private",
    )
    rows = "".join(
        f"  - {{where: {{paragraph: src1/body/{p}, span: [{a}, {b}]}}, class: variable, "
        f"name: {n}, type: {t}}}\n"
        for p, a, b, n, t in MNDA_SPANS
    )
    rc, out = cli(
        "author", "propose", "author/mnda", body=f"turn: 2\nrows:\n{rows}!end\n"
    )
    assert rc == 0, out[:500]
    tbl = json.loads((root / "authoring/mnda/proposal.json").read_text("utf-8"))
    lines = [
        (
            f"  {r['id']}: {{action: accept, {QA}}}"
            if r.get("proposed_by") == "model"
            else f"  {r['id']}: reject"
        )
        for r in tbl["rows"]
    ]
    add = (
        "add:\n"
        f'  - {{where: {{paragraph: src1/body/0007}}, text: "Evaluating a potential joint venture for the distribution of solar inverters in Southeast Asia", class: variable, name: purpose, type: text, {QA}}}\n'
        f"  - {{where: {{paragraph: src1/body/0009}}, text: 14 April 2026, class: variable, name: effective_date, type: date, {QA}}}\n"
        f"  - {{where: {{paragraph: src1/body/0011, span: [0, 7]}}, text: 2 years, class: variable, name: nda_term, type: text, {QA}}}\n"
        f"  - {{where: {{paragraph: src1/body/0015, span: [0, 9]}}, text: Singapore, class: variable, name: governing_law, type: text, {QA}}}\n"
    )
    body = (
        "turn: 3\nby: Vera Verifier\ndecisions:\n"
        + "\n".join(lines)
        + "\n"
        + add
        + "!end\n"
    )
    rc, out = cli("author", "decide", "author/mnda", "--check", body=body)
    assert rc == 0, out[:800]
    rc, out = cli("author", "tag", "author/mnda")
    assert rc == 0, out[:800]
    return root, cli


def mnda_run(cli, overlay, gov="Singapore", extra_ans=""):
    done = {}
    ans = MNDA_ANSWERS.replace("GOVLAW", gov).replace("!end\n", extra_ans + "!end\n")
    for s, body in (("enrich", overlay), ("prove", ans), ("freeze", FREEZE)):
        rc, out = stage(cli, "mnda", s, body, version=(s == "freeze"))
        done[s] = (rc, out)
        if rc:
            break
    return done


MNDA_HEAD = (
    "turn: 5\noverlay:\n  coquill: 3\n  meta: {display_name: Mutual NDA, category: legal}\n"
    "  fields:\n"
)


# ---------------------------------- two documents, one clause in only one (AO2)

CANCEL = (
    "The Buyer may cancel this order by written notice at any time before dispatch."
)


def _order(buyer: str, with_clause: bool) -> list[str]:
    paras_ = [
        "PURCHASE ORDER",
        f"Buyer: {buyer}",
        "The Seller shall deliver the goods to the Buyer's warehouse.",
        "Payment is due thirty days after delivery.",
    ]
    if with_clause:
        paras_.append(CANCEL)
    paras_.append("This order is governed by the laws of Singapore.")
    return paras_


def one_clause_pair(base: Path, name: str, *, base_has_clause: bool, decision: str):
    """Two orders that differ by one clause; `decision` is its row's decision
    ("reject" or "one_off")."""
    from oracle_cli import make_docx

    d = Path(base) / name
    d.mkdir(parents=True)
    with_c = make_docx(d / "with.docx", _order("Alder Tooling Pte. Ltd.", True))
    without = make_docx(d / "without.docx", _order("Birch Marine LLP", False))
    first, second = (with_c, without) if base_has_clause else (without, with_c)
    root, cli = intake(
        d,
        "ws",
        [first, second],
        pack="ord",
        origin="executed orders, fictitious",
        basis="engagement_terms",
        scope="private",
    )
    tbl = json.loads((root / "authoring/ord/proposal.json").read_text("utf-8"))
    buyer = "Alder Tooling Pte. Ltd." if base_has_clause else "Birch Marine LLP"
    special = {}
    for r in tbl["rows"]:
        q = r.get("quote") or ""
        if q == buyer:
            special[r["id"]] = V_("buyer_name")
        elif q.startswith("The Buyer may cancel"):
            special[r["id"]] = (
                "reject"
                if decision == "reject"
                else "{action: accept, class: one_off, answers: {Q1: negotiated, Q2: nothing}}"
            )
    rc, out = decide_all(root, cli, "ord", special, "reject")
    assert rc == 0, out[:800]
    rc, out = stage(cli, "ord", "tag")
    assert rc == 0, out[:800]
    return (
        root,
        cli,
        special,
        (
            ("Alder Tooling Pte. Ltd.", "Birch Marine LLP")
            if base_has_clause
            else ("Birch Marine LLP", "Alder Tooling Pte. Ltd.")
        ),
    )
