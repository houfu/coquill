"""S2/S3 proposal table and Gate 1 (AUT-4, AUT-14). Owner: WP-H.

Code candidates + model proposals (YAML body) -> ProposalTable; every row
starts ``unknown``; no bulk accept: each decision line names one row.
Gate 1 passes only when no row is unknown, every row has a decision, names
are valid/unique/lint-clean (NAM errors none), every option has wording for
every branch with its origin, no row lacks evidence, and each row's
``questions`` were answered. Passing writes plan.json.
"""

from __future__ import annotations

from coquill_engine.errors import not_implemented


def build_candidates(ws):
    """S2 code part: signals + alignment -> candidates.json."""
    raise not_implemented("authoring.proposal.build_candidates")


def record_proposals(ws, body: dict, *, now: str):
    """S2 model part: rows from the model's YAML; proposed_by=model."""
    raise not_implemented("authoring.proposal.record_proposals")


def record_decisions(ws, body: dict, *, by: str, now: str):
    """S3: one decision per row id; marks changed rows."""
    raise not_implemented("authoring.proposal.record_decisions")


def gate1(ws):
    """-> (passed: bool, findings); on pass writes plan.json (TagPlan)."""
    raise not_implemented("authoring.proposal.gate1")


def render_markdown(table) -> str:
    """proposal.md: clause with label inline, grouped by clause then class."""
    raise not_implemented("authoring.proposal.render_markdown")
