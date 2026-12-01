"""ENG-18: metadata scrub from a declared list (word.scrub), OUT010
verification, and the faithful-write discipline of word.ox it relies on."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest

from coquill_engine.word import ox
from coquill_engine.word.scrub import scrub, verify_scrubbed
from coquill_engine.word.structure import check_output

CORPUS = Path(__file__).resolve().parents[2] / "corpus"
META = CORPUS / "word_engineering" / "metadata"
PLANTED = (b"Jane Partner", b"Helios Grid")
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


@pytest.mark.req("ENG-18")
@pytest.mark.parametrize("name", ["p7_src.docx", "p7_out.docx"])
def test_planted_client_identifiers_are_gone(tmp_path, name):
    # p7_src stands for the pack (freeze), p7_out for an output never authored.
    src = tmp_path / name
    shutil.copy(META / name, src)
    out = tmp_path / "scrubbed.docx"
    result = scrub(src, out)
    for part, data in parts(out).items():
        for planted in PLANTED:
            assert planted not in data, (part, planted)
    assert verify_scrubbed(out, result) == []
    for item in ("core:creator", "core:lastModifiedBy", "app:Company", "app:Template"):
        assert item in result.removed
    assert "settings:attachedTemplate" in result.removed
    assert "settings:rsids" in result.removed
    # Custom properties (a DMS reference, a client matter number) are removed
    # by default (coordinator ruling on PRD §5.3).
    assert {"custom:DocID", "custom:ClientMatter"} <= set(result.removed)
    custom = parts(out).get("docProps/custom.xml", b"")
    assert b"HEL-0042" not in custom and b"ACTIVE/123456.1" not in custom
    # The input is never written; untouched parts are byte-identical.
    assert (META / name).read_bytes() == src.read_bytes()
    before, after = parts(src), parts(out)
    assert before["word/document.xml"] == after["word/document.xml"]
    assert list(after)[0] == "[Content_Types].xml"


@pytest.mark.req("ENG-18")
def test_verify_reports_out010_on_unscrubbed_file(tmp_path):
    out = tmp_path / "s.docx"
    result = scrub(META / "p7_src.docx", out)
    findings = verify_scrubbed(META / "p7_src.docx", result)
    assert {f.code for f in findings} == {"OUT010"}
    items = {f.data["item"]: f.data["value"] for f in findings}
    assert items["core:creator"] == "Jane Partner"
    assert items["app:Company"] == "Helios Grid Pte Ltd"


@pytest.mark.req("ENG-18")
def test_tagged_properties_and_keep_are_kept(tmp_path):
    out = tmp_path / "s.docx"
    # A tagged title (docxtpl name) and author (alias of core:creator) hold
    # rendered values; keep protects app:Company.
    result = scrub(
        META / "p7_out.docx",
        out,
        keep=["app:Company"],
        tagged_properties=["core:title", "core:author"],
    )
    data = parts(out)
    assert b"NDA - Helios Grid (signed)" in data["docProps/core.xml"]
    assert b"<dc:creator>Jane Partner</dc:creator>" in data["docProps/core.xml"]
    assert b"lastModifiedBy" not in data["docProps/core.xml"]
    assert b"Helios Grid Pte Ltd" in data["docProps/app.xml"]
    assert set(result.kept) == {"core:title", "core:creator", "app:Company"}
    # Kept items are not OUT010.
    # Kept on purpose: reported as DOC021 notes, never silent; no OUT010.
    kept = verify_scrubbed(out, result)
    assert {f.code for f in kept} == {"DOC021"}
    assert {f.data["item"] for f in kept} == {
        "core:title",
        "core:creator",
        "app:Company",
    }
    # Without the result's memory, they would be OUT010.
    from coquill_engine.word.scrub import ScrubResult

    assert {f.data["item"] for f in verify_scrubbed(out, ScrubResult())} == {
        "core:title",
        "core:creator",
        "app:Company",
    }


@pytest.mark.req("ENG-18")
def test_remove_custom_except_docproperty(tmp_path):
    src = tmp_path / "c.docx"
    with zipfile.ZipFile(META / "p7_src.docx") as zin, zipfile.ZipFile(src, "w") as z:
        for n in zin.namelist():
            data = zin.read(n)
            if n == "word/document.xml":
                data = data.replace(
                    b"</w:p>",
                    b'<w:fldSimple w:instr=" DOCPROPERTY DocID "><w:r><w:t>x</w:t>'
                    b"</w:r></w:fldSimple></w:p>",
                    1,
                )
            z.writestr(n, data)
    out = tmp_path / "s.docx"
    result = scrub(src, out, remove=["custom:*"])
    custom = parts(out)["docProps/custom.xml"]
    assert b"DocID" in custom and b"ClientMatter" not in custom
    assert "custom:ClientMatter" in result.removed
    assert "DOCPROPERTY" in result.reported["custom:DocID"]


def _rich_package(path: Path) -> Path:
    rels_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    rt = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    files = {
        "[Content_Types].xml": '<?xml version="1.0"?><Types xmlns="http://schemas.'
        'openxmlformats.org/package/2006/content-types"><Default Extension="xml" '
        'ContentType="application/xml"/><Override PartName="/word/comments.xml" '
        'ContentType="c"/><Override PartName="/word/people.xml" ContentType="p"/>'
        '<Override PartName="/customXml/itemProps1.xml" ContentType="ip"/></Types>',
        "word/document.xml": '<?xml version="1.0"?><w:document xmlns:w="%s" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
        'mc:Ignorable="w14"><w:body><w:p><w:commentRangeStart w:id="0"/><w:r>'
        '<w:t>Body</w:t></w:r><w:commentRangeEnd w:id="0"/><w:r><w:commentReference '
        'w:id="0"/></w:r></w:p><w:sectPr/></w:body></w:document>' % W,
        "word/_rels/document.xml.rels": '<?xml version="1.0"?><Relationships xmlns='
        '"%s"><Relationship Id="rC" Type="%scomments" Target="comments.xml"/>'
        '<Relationship Id="rP" Type="%speople" Target="people.xml"/>'
        '<Relationship Id="rS" Type="%ssettings" Target="settings.xml"/>'
        '<Relationship Id="rX" Type="%scustomXml" Target="../customXml/item1.xml"/>'
        '<Relationship Id="rH" Type="%shyperlink" Target="https://x.example/" '
        'TargetMode="External"/><Relationship Id="rF" Type="%ssubDocument" '
        'Target="file://server/share/doc.docx" TargetMode="External"/>'
        "</Relationships>" % (rels_ns, rt, rt, rt, rt, rt, rt),
        "word/comments.xml": '<?xml version="1.0"?><w:comments xmlns:w="%s"><w:comment '
        'w:id="0" w:author="Jane Partner"><w:p/></w:comment></w:comments>' % W,
        "word/people.xml": '<?xml version="1.0"?><x>Jane Partner</x>',
        "word/settings.xml": '<?xml version="1.0"?><w:settings xmlns:w="%s" xmlns:r='
        '"http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<w:attachedTemplate r:id="rT"/></w:settings>' % W,
        "word/_rels/settings.xml.rels": '<?xml version="1.0"?><Relationships xmlns='
        '"%s"><Relationship Id="rT" Type="%sattachedTemplate" Target='
        '"https://evil.example/Helios Grid.dotm" TargetMode="External"/>'
        "</Relationships>" % (rels_ns, rt),
        "customXml/item1.xml": "<client>Helios Grid</client>",
        "customXml/_rels/item1.xml.rels": '<?xml version="1.0"?><Relationships xmlns='
        '"%s"><Relationship Id="r1" Type="%scustomXmlProps" Target="itemProps1.xml"/>'
        "</Relationships>" % (rels_ns, rt),
        "customXml/itemProps1.xml": '<?xml version="1.0"?><ds:datastoreItem ds:itemID='
        '"{ABC}" xmlns:ds="http://schemas.openxmlformats.org/officeDocument/2006/'
        'customXml"/>',
        "word/webSettings.xml": '<?xml version="1.0"?><w:webSettings xmlns:w="%s"/>'
        % W,
    }
    with zipfile.ZipFile(path, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return path


@pytest.mark.req("ENG-18")
def test_parts_rels_and_external_template(tmp_path):
    src = _rich_package(tmp_path / "rich.docx")
    out = tmp_path / "s.docx"
    result = scrub(src, out)
    assert result.refused == ["https://evil.example/Helios Grid.dotm"]
    for item in (
        "part:comments",
        "part:people.xml",
        "part:customXml-unbound",
        "part:webSettings.xml",
        "rels:external-non-hyperlink",
        "settings:attachedTemplate",
    ):
        assert item in result.removed, item
    data = parts(out)
    for name in (
        "word/comments.xml",
        "word/people.xml",
        "customXml/item1.xml",
        "customXml/itemProps1.xml",
        "word/webSettings.xml",
        "word/_rels/settings.xml.rels",
    ):
        if name == "word/_rels/settings.xml.rels":
            assert b"evil" not in data.get(name, b"")
        else:
            assert name not in data, name
    for part, blob in data.items():
        for planted in PLANTED:
            assert planted not in blob, (part, planted)
    rels = data["word/_rels/document.xml.rels"]
    assert b"https://x.example/" in rels  # hyperlinks stay
    assert b"subDocument" not in rels and b"comments" not in rels
    assert b"/word/comments.xml" not in data["[Content_Types].xml"]
    # Comment anchors removed with the part: no orphan ranges created.
    assert check_output(out) == []
    # lxml kept the prefixes and mc:Ignorable.
    doc = data["word/document.xml"]
    assert b'mc:Ignorable="w14"' in doc and b"<w:body>" in doc
    assert verify_scrubbed(out, result) == []


@pytest.mark.req("ENG-18")
def test_ox_save_is_faithful_and_deterministic(tmp_path):
    src = META / "p7_src.docx"
    pkg = ox.open_package(src)
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    pkg.save(a)
    ox.open_package(src).save(b)
    assert a.read_bytes() == b.read_bytes()
    assert parts(a) == parts(src)
    with zipfile.ZipFile(src) as z1, zipfile.ZipFile(a) as z2:
        assert [i.date_time for i in z1.infolist()] == [
            i.date_time for i in z2.infolist()
        ]
    pkg = ox.open_package(src)
    assert pkg.main_part() == "word/document.xml"
    root = pkg.xml("word/document.xml")
    pkg.set_xml("word/document.xml", root)
    pkg.save(a)
    assert parts(a)["word/document.xml"].startswith(
        b"<?xml version='1.0' encoding='UTF-8' standalone='yes'?>"
    )
    assert b"<w:body>" in parts(a)["word/document.xml"]


@pytest.mark.req("ENG-18")
def test_custom_properties_scrubbed_by_default_unless_kept(tmp_path):
    """Verifier finding 8: a never-authored template's DMS reference and
    client matter number reached the output with `scrub ok`."""
    out = tmp_path / "out.docx"
    result = scrub(META / "p7_out.docx", out)
    assert verify_scrubbed(out, result) == []
    # The unscrubbed render reports both as OUT010.
    left = verify_scrubbed(META / "p7_out.docx", result)
    items = {f.data["item"] for f in left if f.code == "OUT010"}
    assert {"custom:DocID", "custom:ClientMatter"} <= items
    # Overlay keep names one: kept, and reported as DOC021.
    kept_out = tmp_path / "kept.docx"
    kept = scrub(META / "p7_out.docx", kept_out, keep=["custom:DocID"])
    assert b"ACTIVE/123456.1" in parts(kept_out)["docProps/custom.xml"]
    assert b"HEL-0042" not in parts(kept_out)["docProps/custom.xml"]
    notes = verify_scrubbed(kept_out, kept)
    assert [(f.code, f.data["item"]) for f in notes] == [("DOC021", "custom:DocID")]
