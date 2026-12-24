"""Versioned exchange types for the two hosts. Parsing grants no authority."""
from dataclasses import dataclass
from enum import StrEnum


class Action(StrEnum):
    CREATE = "project.create"
    OPEN = "project.open"
    START = "workflow.start"
    REGISTER = "source.register"
    REFRESH = "source.refresh"
    PLAN = "plan.build"
    RUN = "task.run"
    PREVIEW = "change.preview"
    APPLY = "change.apply"
    DECIDE = "decision.record"
    APPROVE = "approval.record"
    PRODUCE = "artifact.create"
    ATTACH = "artifact.attach"
    EDIT = "artifact.preview"
    SAVE = "artifact.apply"
    MERGE = "artifact.confirm_merge"
    REVIEW = "review.run"
    PACKAGE = "package.prepare"
    STATUS = "project.status"
    RESUME = "project.resume"


# One alternative per tuple item. A trailing ? denotes an optional field.
INPUTS = {
    Action.CREATE: ("question owner mode initial_policy",),
    Action.OPEN: ("requested_mode?",),
    Action.START: ("audience required_outputs deadline budget",),
    Action.REGISTER: ("source_key source_version source_policy_ref",),
    Action.REFRESH: ("source_ref locators?",),
    Action.PLAN: ("goal stage_names capability_requirements outputs constraints",),
    Action.RUN: ("task_ref input_refs budget_request",),
    Action.PREVIEW: ("target_ref candidate", "changes"),
    Action.APPLY: ("change_id intent_digest approval_refs",),
    Action.DECIDE: ("question choice_ref basis_refs reason revisit_if",),
    Action.APPROVE: ("challenge_id response",),
    Action.PRODUCE: ("production_spec new_destination operation_id approval_refs",),
    Action.ATTACH: ("resource_key current_version proposed_bindings",),
    Action.EDIT: ("artifact_ref bindings expected_version baseline_ref?",),
    Action.SAVE: ("edit_plan_ref expected_version intent_digest approval_refs",),
    Action.MERGE: ("edit_plan_ref base_ref merged_version keep decisions approval_refs",),
    Action.REVIEW: ("target_refs checks min_independence",),
    Action.PACKAGE: ("audience required_files artifact_refs review_refs approval_refs",),
    Action.STATUS: ("workflow_id?",),
    Action.RESUME: ("workflow_id task_ref?",),
}
VERSION = "1.0"
REF = r"^[A-Z]+-[0-9]{3,}@[1-9][0-9]*$"
ID = r"^[A-Z]+-[0-9]{3,}$"
DECIMAL = r"^-?[0-9]+(?:\.[0-9]+)?$"


@dataclass(frozen=True)
class Envelope:
    schema_version: str
    operation_id: str
    action: Action
    customer_id: str
    project_id: str
    purpose: str

    @classmethod
    def from_validated(cls, data):
        if data["schema_version"] != VERSION:
            raise ValueError("unsupported exchange version")
        return cls(data["schema_version"], data["operation_id"], Action(data["action"]),
                   data["customer_id"], data["project_id"], data["purpose"])
