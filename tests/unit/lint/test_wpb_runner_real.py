"""WP-B with the real compiler (WP-A2), reader (WP-C1) and values (WP-A1).

Templates are built under tmp_path from the spike 1 template's package parts,
with a body written by the test (inline tags, one paragraph each).
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from coquill_engine.errors import DriftConflict
from coquill_engine.lint.runner import lint_library, lint_pack
from coquill_engine.schema.common import Severity, TemplateStatus

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
BASE = CORPUS / "spike1" / "pack" / "consulting_agreement.docx"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

PAYMENT = [
    "Client: {{ client_name }}",
    'Paid by {% if payment_method == "bank_transfer" %}transfer'
    '{% elif payment_method == "check" %}cheque{% else %}other{% endif %}.',
]


def make_docx(out: Path, paras: list[str]) -> None:
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>'
        for p in paras
    )
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W}"><w:body>{body}<w:sectPr/></w:body></w:document>'
    )
    with zipfile.ZipFile(BASE) as zin, zipfile.ZipFile(out, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "word/document.xml":
                data = doc.encode("utf-8")
            zout.writestr(info, data)


def make_pack(root: Path, name: str, paras, overlay: str | None = None) -> Path:
    d = root / name
    d.mkdir(parents=True)
    make_docx(d / f"{name}.docx", paras)
    if overlay is not None:
        (d / "coquill.yaml").write_text(overlay, encoding="utf-8")
    return d


def load(d: Path):
    from coquill_engine.template.pack import load_pack

    return load_pack(str(d), [d.parent])


def compile_(d: Path, **kw):
    from coquill_engine.template.compiler import compile_pack

    return compile_pack(load(d), **kw)


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setenv("COQUILL_NOW", "2026-12-01T09:00:00+08:00")


@pytest.mark.req("ENG-2")
def test_cheque_configured_check_tested_is_flagged(tmp_path):
    """PRD ENG-2 acceptance: the old consulting example (config offered
    `cheque`, template tested `check`; git e7d46f6^) is flagged."""
    d = make_pack(
        tmp_path,
        "consulting",
        PAYMENT,
        "coquill: 3\nfields:\n  client_name: {label: Client}\n  payment_method:\n"
        "    choices: {bank_transfer: {label: Bank transfer}, cheque: {label: Cheque},"
        " crypto: {}}\n",
    )
    report = lint_pack(d)
    tpl013 = [f for f in report.findings if f.code == "TPL013"]
    assert len(tpl013) == 1
    assert tpl013[0].severity is Severity.ERROR
    assert "'check'" in tpl013[0].message and "cheque" in tpl013[0].message
    assert report.findings[0].code == "TPL013"  # errors sort first


@pytest.mark.req("ENG-7")
def test_pack_with_no_overlay_works(tmp_path):
    d = make_pack(tmp_path, "nda", PAYMENT)
    compiled = compile_(d)  # no LintErrors raised
    assert compiled.overlay.status is TemplateStatus.DRAFT
    assert {"client_name", "payment_method"} <= set(compiled.fields)
    assert compiled.fields["client_name"].ask == "What is the client name?"
    report = lint_pack(d)
    assert report.errors == []
    assert not any(f.code.startswith("OVL") for f in report.findings)


@pytest.mark.req("ENG-7")
def test_edited_approved_template_drops_to_needs_review(tmp_path):
    d = make_pack(tmp_path, "nda", PAYMENT)
    sha = compile_(d).template.sha256
    (d / "coquill.yaml").write_text(
        "coquill: 3\nmeta:\n  status: ready\n"
        f"  approved: {{by: A. Reviewer, on: 2026-12-10, template_sha256: {sha}}}\n",
        encoding="utf-8",
    )
    assert compile_(d).overlay.status is TemplateStatus.READY
    make_docx(d / "nda.docx", PAYMENT + ["Signed on {{ signing_date }}."])
    compiled = compile_(d)  # generation proceeds: nothing raised
    assert compiled.overlay.status is TemplateStatus.NEEDS_REVIEW
    ovl005 = [f for f in compiled.findings if f.code == "OVL005"]
    assert len(ovl005) == 1 and ovl005[0].severity is Severity.WARNING
    # The new variable is still asked, with a warning.
    assert "signing_date" in compiled.fields
    assert any(
        f.code == "OVL002" and f.subject == "signing_date" for f in compiled.findings
    )


@pytest.mark.req("ENG-7")
def test_type_conflict_stops_the_job(tmp_path):
    d = make_pack(
        tmp_path,
        "nda",
        PAYMENT,
        "coquill: 3\nfields:\n  payment_method: {type: text}\n  client_name: {}\n",
    )
    with pytest.raises(DriftConflict):
        compile_(d)
    report = lint_pack(d)
    assert [f.code for f in report.errors] == ["OVL004"]


@pytest.mark.req("ENG-7")
def test_overlay_field_gone_from_template_is_ignored(tmp_path):
    d = make_pack(
        tmp_path,
        "nda",
        PAYMENT,
        "coquill: 3\nfields:\n  client_name: {}\n  payment_method: {}\n"
        "  retainer_amount: {type: money}\n",
    )
    compiled = compile_(d)
    assert "retainer_amount" not in compiled.fields
    (f,) = [f for f in compiled.findings if f.code == "OVL003"]
    assert f.subject == "retainer_amount" and f.location.line == 5


@pytest.mark.req("AUT-12", "AUT-14", "ENG-9")
def test_library_with_real_compiler(tmp_path):
    lib = tmp_path / "templates"
    make_pack(lib, "consulting", ["{{ client_name }} pays {{ fee }}."])
    make_pack(lib, "nda", ["{{ customer_name }} and {{ party1_name }}."])
    (lib / "invoice").mkdir()
    (lib / "invoice" / "invoice.html").write_text("<p>{{ total }}</p>")
    reports = {r.pack: r for r in lint_library(lib)}
    assert [f.code for f in reports["invoice"].findings] == ["PCK003"]
    nda = {(f.code, f.subject) for f in reports["nda"].findings}
    assert ("NAM001", "party1_name") in nda  # in-pack, from the compiler
    assert ("NAM002", "customer_name") in nda  # cross-library, from the runner
    assert ("NAM002", "client_name") in {
        (f.code, f.subject) for f in reports["consulting"].findings
    }


# ---- corpus packs (copied to tmp_path; the corpus is read-only) ---------------


OLD_CONSULTING_OVERLAY = """\
coquill: 3
meta: {display_name: Consulting Agreement}
fields:
  payment_method:
    ask: "How will the consultant be paid?"
    choices:
      bank_transfer: {label: Bank transfer}
      cheque: {label: Cheque}
      crypto: {label: Crypto}
    default: bank_transfer
  include_ip_assignment: {default: "false"}
  effective_date: {default: today}
"""

#: The coquill.yaml equivalent of tests/corpus/spike1/pack/config.yaml (v2):
#: wording and types only; its groups' `loop`/`condition` are structure.
SPIKE1_OVERLAY = """\
coquill: 3
meta:
  display_name: Consulting Agreement
  description: "Consulting agreement between a client and an individual consultant"
fields:
  agreement_date: {label: Agreement Date, ask: "What date is the agreement entered into?", type: date}
  client_name: {label: Client Name, ask: "What is the client's full legal name?"}
  client_address: {label: Client Address}
  client_email: {label: Client Email, type: email}
  consultant_name: {label: Consultant Name}
  consultant_address: {label: Consultant Address}
  consultant_email: {label: Consultant Email, type: email}
  services_description: {label: Scope of Services}
  milestones:
    label: Milestone
    min_items: 1
    fields:
      number: {label: Milestone Number}
      title: {label: Milestone Title}
      description: {label: Milestone Description}
      due_date: {label: Milestone Due Date, type: date}
  compensation_amount: {label: Total Compensation, type: number}
  payment_terms: {label: Payment Terms}
  include_bank_details: {label: Bank Transfer Details, default: "false"}
  bank_name: {label: Bank Name}
  bank_account_name: {label: Account Name}
  bank_account_number: {label: Account Number}
  bank_swift_code: {label: SWIFT/BIC}
  include_ip_clause: {label: Intellectual Property Clause, default: "true"}
  governing_law: {label: Governing Law}
  arbitration_institution: {label: Arbitration Institution}
  client_signature_date: {label: Client Signature Date, type: date}
  consultant_signature_date: {label: Consultant Signature Date, type: date}
groups:
  - {id: parties, title: "Agreement & Parties", fields: [agreement_date, client_name, client_address, client_email, consultant_name, consultant_address, consultant_email]}
  - {id: compensation, title: Compensation, fields: [compensation_amount, payment_terms, include_bank_details]}
"""


def copy_pack(src: Path, dst: Path, *, drop=("config.yaml", "manifest.yaml")) -> Path:
    shutil.copytree(src, dst)
    for name in drop:
        (dst / name).unlink(missing_ok=True)
    return dst


@pytest.mark.req("ENG-2")
def test_old_consulting_example_cheque_vs_check_is_flagged(tmp_path):
    """PRD ENG-2 acceptance on the recovered v3 example (corpus
    v3_packs/consulting_agreement_old, from git e7d46f6^)."""
    d = copy_pack(CORPUS / "v3_packs" / "consulting_agreement_old", tmp_path / "ca")
    (d / "coquill.yaml").write_text(OLD_CONSULTING_OVERLAY, encoding="utf-8")
    report = lint_pack(d)
    tpl013 = [f for f in report.findings if f.code == "TPL013"]
    assert [(f.subject, f.data["value"]) for f in tpl013] == [
        ("payment_method", "check")
    ]
    assert report.findings[0].code == "TPL013"
    assert [f.code for f in report.errors] == ["TPL013"]


@pytest.mark.req("ENG-7")
def test_old_consulting_example_without_overlay_has_no_errors(tmp_path):
    d = copy_pack(CORPUS / "v3_packs" / "consulting_agreement_old", tmp_path / "ca")
    assert lint_pack(d).errors == []


@pytest.mark.req("ENG-7")
def test_spike1_pack_without_overlay_works(tmp_path):
    d = copy_pack(CORPUS / "spike1" / "pack", tmp_path / "consulting", drop=())
    report = lint_pack(d)
    assert report.errors == []
    assert "PCK004" in {f.code for f in report.findings}  # config.yaml ignored, said so
    compiled = compile_(d)
    assert compiled.overlay.status is TemplateStatus.DRAFT


@pytest.mark.req("ENG-7", "ENG-11")
def test_spike1_with_equivalent_overlay(tmp_path):
    d = copy_pack(CORPUS / "spike1" / "pack", tmp_path / "consulting")
    (d / "coquill.yaml").write_text(SPIKE1_OVERLAY, encoding="utf-8")
    report = lint_pack(d)
    assert report.errors == []
    assert not {"OVL002", "OVL003", "OVL004"} & {f.code for f in report.findings}
    compiled = compile_(d)
    assert compiled.fields["compensation_amount"].type.value == "number"
    assert compiled.fields["include_bank_details"].default is False
    assert compiled.order[:2] == ["agreement_date", "client_name"]


@pytest.mark.req("ENG-7", "ENG-11")
def test_spike1_suffix_types_may_be_set_to_text(tmp_path):
    """migrate keeps v3 output by turning v2 dates/numbers into text: a
    name-suffix type is not a template type, so this is no conflict."""
    d = copy_pack(CORPUS / "spike1" / "pack", tmp_path / "consulting")
    (d / "coquill.yaml").write_text(
        "coquill: 3\nfields:\n  agreement_date: {type: text}\n"
        "  compensation_amount: {type: number}\n  client_email: {type: text}\n",
        encoding="utf-8",
    )
    report = lint_pack(d)
    assert "OVL004" not in {f.code for f in report.findings}
    assert compile_(d).fields["agreement_date"].type.value == "text"


@pytest.mark.req("ENG-7")
def test_spike1_overlay_restating_structure_is_flagged(tmp_path):
    d = copy_pack(CORPUS / "spike1" / "pack", tmp_path / "consulting")
    (d / "coquill.yaml").write_text(
        SPIKE1_OVERLAY
        + "  - {id: bank, title: Bank, condition: include_bank_details, fields: [bank_name]}\n"
        "  - {id: ms, title: Milestones, loop: milestones}\n",
        encoding="utf-8",
    )
    report = lint_pack(d)
    ovl006 = [f for f in report.findings if f.code == "OVL006"]
    assert sorted(f.data["key"] for f in ovl006) == [
        "groups[2].condition",
        "groups[3].loop",
    ]
    assert all(f.severity is Severity.ERROR for f in ovl006)
