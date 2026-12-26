"""Offline tests for exact dependency approval policy evaluation."""

import builtins
import copy
import os
from pathlib import Path
import socket
import subprocess

import pytest

from services.dependency_manifest import validate_requirements_text
from services.dependency_policy import (
    DependencyApprovalRecord,
    DependencyDenyRule,
    DependencyPolicyValidationError,
    evaluate_dependency_policy,
)


HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64
PROJECT = "trusted-project-1"
POLICY = "policy-2026-01"
TAG = "py3-none-any"


def manifest(*entries):
    text = "\n".join(
        f"{name}=={version} " + " ".join(f"--hash=sha256:{value}" for value in hashes)
        for name, version, hashes in entries
    )
    return validate_requirements_text(text)


def approval(
    *,
    schema_version=1,
    approval_id="approval-1",
    project_id=PROJECT,
    name="demo-package",
    version="1.2.0",
    digest=HASH_A,
    tags=(TAG,),
    status="approved",
    policy_version=POLICY,
    reviewer="reviewer-1",
):
    return DependencyApprovalRecord(
        schema_version=schema_version,
        approval_id=approval_id,
        project_id=project_id,
        canonical_package_name=name,
        exact_version=version,
        artifact_sha256=digest,
        supported_target_tags=tags,
        status=status,
        policy_version=policy_version,
        reviewer_identity=reviewer,
    )


def evaluate(reqs=None, records=None, rules=(), **kwargs):
    return evaluate_dependency_policy(
        reqs or manifest(("demo-package", "1.2", (HASH_A,))),
        kwargs.pop("project_id", PROJECT),
        [approval()] if records is None else records,
        rules,
        kwargs.pop("policy_version", POLICY),
        **kwargs,
    )


def test_exact_project_name_version_hash_approval_allows_requirement():
    result = evaluate(target_tags=(TAG,))

    assert result.allowed is True
    assert result.decisions[0].allowed is True
    assert result.decisions[0].matched_approval_id == "approval-1"
    assert result.decisions[0].matched_artifact_sha256 == HASH_A
    assert result.decisions[0].reason_code == "approved"
    assert result.decisions[0].target_compatibility == "compatible"


@pytest.mark.parametrize(
    ("project_id", "records", "reqs", "reason"),
    [
        ("another-project", None, None, "no_approval"),
        (PROJECT, [approval(version="1.3")], None, "no_approval"),
        (PROJECT, [approval(digest=HASH_B)], None, "artifact_hash_unapproved"),
        (PROJECT, [], None, "no_approval"),
    ],
)
def test_exact_scope_mismatches_and_unknown_package_are_denied(
    project_id, records, reqs, reason
):
    if reason == "no_approval" and project_id == PROJECT and records == []:
        reqs = manifest(("unknown-package", "1.2", (HASH_A,)))
    result = evaluate(project_id=project_id, records=records, reqs=reqs)
    assert result.allowed is False
    assert result.decisions[0].reason_code == reason


@pytest.mark.parametrize("status,reason", [("pending", "approval_pending"), ("revoked", "approval_revoked")])
def test_pending_and_revoked_records_never_authorize(status, reason):
    result = evaluate(records=[approval(status=status)])
    assert not result.allowed
    assert result.decisions[0].reason_code == reason


def test_revocation_overrides_a_matching_approved_record():
    result = evaluate(records=[approval(), approval(approval_id="approval-revoked", status="revoked")])
    assert not result.allowed
    assert result.decisions[0].reason_code == "approval_revoked"


def test_revocation_for_different_project_does_not_revoke_candidate():
    result = evaluate(
        records=[approval(), approval(approval_id="other-project-revoked", project_id="other", status="revoked")]
    )
    assert result.allowed
    assert result.decisions[0].matched_approval_id == "approval-1"


def test_revocation_for_different_artifact_hash_does_not_revoke_candidate():
    result = evaluate(
        records=[approval(), approval(approval_id="other-hash-revoked", digest=HASH_B, status="revoked")]
    )
    assert result.allowed
    assert result.decisions[0].matched_artifact_sha256 == HASH_A


def test_older_policy_revocation_overrides_current_approval_for_same_artifact():
    result = evaluate(
        records=[approval(), approval(approval_id="old-revocation", status="revoked", policy_version="old-policy")]
    )
    assert not result.allowed
    assert result.decisions[0].reason_code == "approval_revoked"


def test_deny_rule_overrides_approved_record():
    rule = DependencyDenyRule("deny-demo", "demo_package", "blocked by policy")
    result = evaluate(rules=(rule,))
    decision = result.decisions[0]
    assert not result.allowed
    assert decision.reason_code == "denied_by_rule"
    assert decision.matched_deny_rule_id == "deny-demo"


def test_overlapping_deny_rules_select_lexically_smallest_rule_id():
    global_rule = DependencyDenyRule("z-global", "demo-package", "global block")
    scoped_rule = DependencyDenyRule(
        "a-project-version", "demo-package", "project version block",
        exact_version="1.2", project_id=PROJECT,
    )
    result = evaluate(rules=(global_rule, scoped_rule))
    decision = result.decisions[0]
    assert decision.reason_code == "denied_by_rule"
    assert decision.matched_deny_rule_id == "a-project-version"


def test_deny_rule_leaves_target_compatibility_not_evaluated():
    rule = DependencyDenyRule("deny-demo", "demo-package", "blocked")
    result = evaluate(rules=(rule,), target_tags=(TAG,))
    assert result.decisions[0].reason_code == "denied_by_rule"
    assert result.decisions[0].target_compatibility == "not_evaluated"


def test_project_scoped_and_version_specific_deny_rules():
    scoped = DependencyDenyRule("deny-other", "demo-package", "other project", project_id="other")
    allowed = evaluate(rules=(scoped,))
    assert allowed.allowed

    versioned = DependencyDenyRule(
        "deny-version", "demo-package", "this version blocked", exact_version="1.2.0", project_id=PROJECT
    )
    denied = evaluate(rules=(versioned,))
    assert denied.decisions[0].reason_code == "denied_by_rule"


def test_package_names_and_uppercase_hashes_are_normalized():
    record = approval(name="Demo_Package", digest=HASH_A.upper())
    result = evaluate(
        reqs=manifest(("DEMO-PACKAGE", "1.2.0", (HASH_A.upper(),))),
        records=[record],
    )
    assert record.canonical_package_name == "demo-package"
    assert record.artifact_sha256 == HASH_A
    assert result.decisions[0].matched_artifact_sha256 == HASH_A


def test_one_of_multiple_untrusted_hash_candidates_may_match_trusted_approval():
    result = evaluate(reqs=manifest(("demo-package", "1.2", (HASH_B, HASH_A))))
    assert result.allowed
    assert result.decisions[0].matched_artifact_sha256 == HASH_A


def test_multiple_matching_hash_approvals_without_target_are_ambiguous():
    records = [approval(), approval(approval_id="approval-2", digest=HASH_B)]
    result = evaluate(reqs=manifest(("demo-package", "1.2", (HASH_A, HASH_B))), records=records)
    assert not result.allowed
    assert result.decisions[0].reason_code == "ambiguous_approval"


def test_target_selects_compatible_approved_artifact():
    records = [
        approval(approval_id="universal", digest=HASH_A, tags=("py3-none-any",)),
        approval(approval_id="linux", digest=HASH_B, tags=("cp312-cp312-manylinux_2_28_x86_64",)),
    ]
    result = evaluate(
        reqs=manifest(("demo-package", "1.2", (HASH_A, HASH_B))),
        records=records,
        target_tags=("cp312-cp312-manylinux_2_28_x86_64",),
    )
    assert result.allowed
    assert result.decisions[0].matched_approval_id == "linux"
    assert result.decisions[0].target_compatibility == "compatible"


def test_incompatible_or_missing_approval_target_tags_fail_closed():
    incompatible = evaluate(target_tags=("cp312-cp312-win_amd64",))
    assert not incompatible.allowed
    assert incompatible.decisions[0].reason_code == "target_incompatible"

    with pytest.raises(DependencyPolicyValidationError, match="target_tags must not be empty"):
        evaluate(target_tags=())


def test_pending_approval_with_nonmatching_target_reports_incompatible():
    pending = approval(status="pending", tags=("cp312-cp312-win_amd64",))
    result = evaluate(records=[pending], target_tags=("cp312-cp312-manylinux_2_28_x86_64",))
    decision = result.decisions[0]
    assert not decision.allowed
    assert decision.reason_code == "target_incompatible"
    assert decision.target_compatibility == "incompatible"


def test_no_target_explicitly_reports_compatibility_not_evaluated():
    result = evaluate()
    assert result.allowed
    assert result.decisions[0].target_compatibility == "not_evaluated"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"schema_version": 2},
        {"approval_id": ""},
        {"project_id": ""},
        {"name": "*"},
        {"version": "latest"},
        {"version": "1.2+local"},
        {"version": "1.*"},
        {"digest": "g" * 64},
        {"digest": "a" * 63},
        {"tags": ()},
        {"tags": ("not-a-wheel-tag",)},
        {"status": "unknown"},
        {"policy_version": ""},
        {"reviewer": ""},
    ],
)
def test_malformed_approval_records_are_rejected(kwargs):
    with pytest.raises(DependencyPolicyValidationError):
        approval(**kwargs)


def test_duplicate_approval_ids_and_duplicate_or_conflicting_records_are_rejected():
    with pytest.raises(DependencyPolicyValidationError, match="duplicate approval_id"):
        evaluate(records=[approval(), approval()])

    with pytest.raises(DependencyPolicyValidationError, match="duplicate approval record"):
        evaluate(records=[approval(), approval(approval_id="approval-2")])

    with pytest.raises(DependencyPolicyValidationError, match="conflicting approval records"):
        evaluate(
            records=[
                approval(tags=(TAG,)),
                approval(approval_id="approval-2", tags=("cp312-cp312-win_amd64",)),
            ]
        )


def test_stale_policy_approval_does_not_authorize():
    result = evaluate(records=[approval(policy_version="old-policy")])
    assert not result.allowed
    assert result.decisions[0].reason_code == "policy_version_mismatch"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"rule_id": ""},
        {"name": "bad name"},
        {"reason": ""},
        {"version": "1.*"},
        {"project_id": " "},
    ],
)
def test_malformed_deny_rules_are_rejected(kwargs):
    values = {"rule_id": "deny-1", "name": "demo-package", "reason": "blocked"}
    values.update(kwargs)
    with pytest.raises(DependencyPolicyValidationError):
        DependencyDenyRule(
            rule_id=values["rule_id"],
            canonical_package_name=values["name"],
            reason=values["reason"],
            exact_version=values.get("version"),
            project_id=values.get("project_id"),
        )


def test_duplicate_and_conflicting_deny_rules_are_rejected():
    first = DependencyDenyRule("deny-1", "demo-package", "reason one")
    same_scope = DependencyDenyRule("deny-2", "demo_package", "reason two")
    with pytest.raises(DependencyPolicyValidationError, match="duplicate or conflicting"):
        evaluate(rules=(first, same_scope))
    with pytest.raises(DependencyPolicyValidationError, match="duplicate deny rule_id"):
        evaluate(rules=(first, DependencyDenyRule("deny-1", "other", "reason")))


def test_decisions_are_sorted_and_reproducible():
    reqs = manifest(
        ("z-package", "1", (HASH_B,)),
        ("a-package", "2", (HASH_A,)),
    )
    records = [
        approval(name="z-package", version="1", digest=HASH_B, approval_id="z"),
        approval(name="a-package", version="2", digest=HASH_A, approval_id="a"),
    ]
    first = evaluate(reqs=reqs, records=records)
    second = evaluate(reqs=reqs, records=list(reversed(records)))
    assert [item.canonical_package_name for item in first.decisions] == ["a-package", "z-package"]
    assert first == second


def test_evaluation_does_not_mutate_caller_owned_inputs():
    tags = [TAG]
    record = approval(tags=tags)
    records = [record]
    requirements = manifest(("demo-package", "1.2", (HASH_A,)))
    before = copy.deepcopy((tags, records, requirements))

    evaluate(requirements, records=records, target_tags=[TAG])

    assert (tags, records, requirements) == before
    assert isinstance(record.supported_target_tags, tuple)


def test_evaluator_does_not_access_filesystem_network_subprocess_or_environment(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("policy evaluator attempted a forbidden side effect")

    class ForbiddenEnvironment:
        def __getitem__(self, key):
            return forbidden(key)

        def get(self, key, default=None):
            return forbidden(key, default)

        def __contains__(self, key):
            return forbidden(key)

        def __iter__(self):
            return forbidden()

    with monkeypatch.context() as scoped:
        scoped.setattr(builtins, "open", forbidden)
        scoped.setattr(Path, "open", forbidden)
        scoped.setattr(Path, "exists", forbidden)
        scoped.setattr(os, "open", forbidden)
        scoped.setattr(subprocess, "run", forbidden)
        scoped.setattr(subprocess, "Popen", forbidden)
        scoped.setattr(socket, "create_connection", forbidden)
        scoped.setattr(socket.socket, "connect", forbidden)
        scoped.setattr(os, "getenv", forbidden)
        scoped.setattr(os, "environ", ForbiddenEnvironment())
        result = evaluate(target_tags=(TAG,))
    assert result.allowed
