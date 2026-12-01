"""WP-B overlay test helpers: a hand-built CompiledTemplate (no compiler)."""

from __future__ import annotations

from coquill_engine.schema.common import FieldType, SourceLocation, Story
from coquill_engine.schema.compiled import (
    ChoiceSpec,
    CompiledTemplate,
    FieldSpec,
    Occurrence,
    OverlayInfo,
    TemplateInfo,
)

TEMPLATE_SHA = "a" * 64


def body(par: int) -> SourceLocation:
    return SourceLocation(part="word/document.xml", story=Story.BODY, paragraph=par)


def spec(name, ftype=FieldType.TEXT, source="template", par=0, **kw) -> FieldSpec:
    label = name.replace("_", " ").capitalize()
    return FieldSpec(
        name=name,
        type=ftype,
        type_source=source,
        label=label,
        ask=f"What is the {label.lower()}?",
        occurrences=[Occurrence(kind="output", location=body(par))],
        **kw,
    )


def compiled_with(*specs: FieldSpec) -> CompiledTemplate:
    fields = {s.name: s for s in specs}
    for i, s in enumerate(specs):
        s.order = i
    return CompiledTemplate(
        schema="coquill.compiled/6",
        engine_version="test",
        cache_key="k",
        pack="consulting_agreement",
        template=TemplateInfo(file="t.docx", sha256=TEMPLATE_SHA, size=1),
        overlay=OverlayInfo(
            file="coquill.yaml", sha256=None, schema=3, display_name=""
        ),
        fields=fields,
        order=[s.name for s in specs],
    )


def consulting() -> CompiledTemplate:
    """The shape of the removed v3 consulting example (git e7d46f6^):
    ``payment_method`` tested against bank_transfer and check, with an else."""
    pm = spec(
        "payment_method",
        FieldType.CHOICE,
        par=20,
        open_choice=True,
        choices=[
            ChoiceSpec("bank_transfer", "Bank transfer", tested_at=[body(20)]),
            ChoiceSpec("check", "Check", tested_at=[body(25)]),
        ],
    )
    ms = spec("milestones", FieldType.LIST, par=10, loop_var="milestone")
    ms.ask = "Add a milestones?"
    ms.item_fields = {
        "due_date": spec("due_date", FieldType.DATE, source="name_suffix", par=11),
        "title": spec("title", par=11),
    }
    return compiled_with(
        spec("client_name", par=1),
        spec("effective_date", FieldType.DATE, source="name_suffix", par=2),
        spec("fee", FieldType.NUMBER, par=3),
        spec("include_bank_details", FieldType.BOOLEAN, par=4),
        spec("consultant_signature_date", FieldType.DATE, source="name_suffix", par=40),
        ms,
        pm,
    )
