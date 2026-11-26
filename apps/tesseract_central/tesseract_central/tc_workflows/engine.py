"""Workflow definition validation and lookup. No transition rule is hard-coded here:
states, transitions, actors, guards and effects are all data on a versioned TC Workflow."""
from __future__ import annotations

from dataclasses import dataclass

import frappe

from tesseract_central.utils.common import TCValidationError, throw

ACTOR_KINDS = {"Requester", "Accountable Owner", "Assignee", "Reviewer", "Approver", "Ticket Manager"}
EFFECTS = {"", "Assign Owner", "Accept Assignment", "Decline Assignment", "Request Review", "Record Approval", "Record Rework"}


@dataclass(frozen=True)
class State:
    key: str
    label: str
    group: str
    is_initial: bool
    is_terminal: bool
    counts_as_delivery: bool


@dataclass(frozen=True)
class Transition:
    action_key: str
    label: str
    from_state: str
    to_state: str
    allowed_actors: frozenset
    requires_reason: bool
    requires_evidence: bool
    requires_owner: bool
    separation_of_duties: bool
    requires_children_done: bool
    requires_blockers_clear: bool
    starts_new_segment: bool
    stamp_field: str
    effect: str


@dataclass(frozen=True)
class WorkflowDef:
    name: str
    states: dict
    transitions: tuple

    @property
    def initial(self) -> State:
        return next(s for s in self.states.values() if s.is_initial)

    def find(self, action_key: str, from_state: str) -> Transition | None:
        for t in self.transitions:
            if t.action_key == action_key and t.from_state == from_state:
                return t
        return None

    def from_state(self, state_key: str) -> list[Transition]:
        return [t for t in self.transitions if t.from_state == state_key]


def parse_actors(raw: str | None) -> frozenset:
    return frozenset(a.strip() for a in (raw or "").split(",") if a.strip())


def validate_definition(doc):
    keys = [s.state_key for s in doc.states]
    if len(keys) != len(set(keys)):
        throw(TCValidationError, "State keys must be unique.", field="states")
    initial = [s for s in doc.states if s.is_initial]
    if len(initial) != 1:
        throw(TCValidationError, "Exactly one initial state is required.", field="states")
    seen = set()
    for t in doc.transitions:
        if t.from_state not in keys or t.to_state not in keys:
            throw(TCValidationError, f"Transition '{t.action_key}' refers to an unknown state.", field="transitions")
        actors = parse_actors(t.allowed_actors)
        if not actors or not actors <= ACTOR_KINDS:
            throw(TCValidationError, f"Transition '{t.action_key}' has invalid actors. Allowed: {', '.join(sorted(ACTOR_KINDS))}.", field="transitions")
        if (t.effect or "") not in EFFECTS:
            throw(TCValidationError, f"Transition '{t.action_key}' has an unknown effect.", field="transitions")
        pair = (t.action_key, t.from_state)
        if pair in seen:
            throw(TCValidationError, f"Duplicate transition '{t.action_key}' from '{t.from_state}'.", field="transitions")
        seen.add(pair)
    # every state must be reachable from the initial state
    graph: dict = {}
    for t in doc.transitions:
        graph.setdefault(t.from_state, set()).add(t.to_state)
    reach, stack = set(), [initial[0].state_key]
    while stack:
        n = stack.pop()
        if n in reach:
            continue
        reach.add(n)
        stack.extend(graph.get(n, ()))
    unreachable = set(keys) - reach
    if unreachable:
        throw(TCValidationError, f"Unreachable states: {', '.join(sorted(unreachable))}.", field="states")


_CACHE: dict = {}


def load(workflow_name: str) -> WorkflowDef:
    """Published workflow versions are immutable, so definitions are safely memoised per process."""
    hit = _CACHE.get(workflow_name)
    if hit:
        return hit
    doc = frappe.get_doc("TC Workflow", workflow_name)
    wf = WorkflowDef(
        name=doc.name,
        states={
            s.state_key: State(s.state_key, s.label, s.state_group, bool(s.is_initial), bool(s.is_terminal), bool(s.counts_as_delivery))
            for s in doc.states
        },
        transitions=tuple(
            Transition(
                t.action_key, t.label, t.from_state, t.to_state, parse_actors(t.allowed_actors),
                bool(t.requires_reason), bool(t.requires_evidence), bool(t.requires_owner), bool(t.separation_of_duties),
                bool(t.requires_children_done), bool(t.requires_blockers_clear), bool(t.starts_new_segment),
                t.stamp_field or "", t.effect or "",
            )
            for t in doc.transitions
        ),
    )
    if doc.status == "Published":
        _CACHE[workflow_name] = wf
    return wf


def clear_cache():
    _CACHE.clear()
