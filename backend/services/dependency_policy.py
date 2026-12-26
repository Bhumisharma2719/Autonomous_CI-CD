"""Pure, offline evaluation of trusted dependency approval records.

This module only compares an already validated manifest with explicitly supplied
in-memory policy inputs. It does not authenticate those inputs, verify downloaded
artifact bytes, resolve dependencies, or establish that approved package code is
benign. Repository-declared hashes are candidates only; a trusted approval must
match one of them before a requirement is allowed.
"""

from dataclasses import dataclass
import re

from packaging.tags import parse_tag
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from services.dependency_manifest import ValidatedRequirement, ValidatedRequirements


_SHA256_HEX = re.compile(r"^[0-9a-fA-F]{64}$")
_SUPPORTED_SCHEMA_VERSION = 1
_VALID_STATUSES = frozenset({"approved", "revoked", "pending"})


class DependencyPolicyValidationError(ValueError):
    """Raised when trusted policy input is malformed or ambiguous."""


def _identifier(value, field_name):
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or "\x00" in value
        or any(ord(character) < 32 for character in value)
    ):
        raise DependencyPolicyValidationError(f"{field_name} must be a non-empty identifier")
    return value


def _canonical_package_name(value, field_name):
    if not isinstance(value, str):
        raise DependencyPolicyValidationError(f"{field_name} must be a package name")
    try:
        name = canonicalize_name(value, validate=True)
    except (TypeError, ValueError) as exc:
        raise DependencyPolicyValidationError(f"{field_name} is malformed") from exc
    if not name or "*" in name:
        raise DependencyPolicyValidationError(f"{field_name} must be an exact package name")
    return name


def _canonical_public_version(value, field_name):
    if not isinstance(value, str) or not value or "*" in value:
        raise DependencyPolicyValidationError(f"{field_name} must be an exact public version")
    try:
        version = Version(value)
    except InvalidVersion as exc:
        raise DependencyPolicyValidationError(f"{field_name} is malformed") from exc
    if version.local is not None:
        raise DependencyPolicyValidationError(f"{field_name} cannot be a local version")
    return str(version)


def _canonical_hash(value, field_name):
    if not isinstance(value, str) or not _SHA256_HEX.fullmatch(value):
        raise DependencyPolicyValidationError(
            f"{field_name} must be exactly 64 hexadecimal SHA-256 characters"
        )
    return value.lower()


def _canonical_tags(values, field_name, *, required):
    if not isinstance(values, (tuple, list, set, frozenset)):
        raise DependencyPolicyValidationError(f"{field_name} must be a collection of wheel tags")
    if not values and required:
        raise DependencyPolicyValidationError(f"{field_name} must not be empty")
    normalized = set()
    try:
        for value in values:
            if not isinstance(value, str) or not value or "*" in value:
                raise DependencyPolicyValidationError(f"{field_name} contains an invalid wheel tag")
            tags = parse_tag(value)
            if not tags:
                raise DependencyPolicyValidationError(f"{field_name} contains an invalid wheel tag")
            normalized.update(str(tag) for tag in tags)
    except (TypeError, ValueError) as exc:
        if isinstance(exc, DependencyPolicyValidationError):
            raise
        raise DependencyPolicyValidationError(f"{field_name} contains an invalid wheel tag") from exc
    if not normalized and required:
        raise DependencyPolicyValidationError(f"{field_name} must not be empty")
    return tuple(sorted(normalized))


@dataclass(frozen=True)
class DependencyApprovalRecord:
    """Validated immutable approval for one project/package/version/artifact.

    The record is trusted input supplied by the caller. Construction validates
    shape and normalizes values; it does not authenticate the reviewer or record.
    Python's frozen dataclass behavior is not protection against malicious
    in-process mutation. Records must originate from trusted process state.
    """

    schema_version: int
    approval_id: str
    project_id: str
    canonical_package_name: str
    exact_version: str
    artifact_sha256: str
    supported_target_tags: tuple[str, ...]
    status: str
    policy_version: str
    reviewer_identity: str

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != _SUPPORTED_SCHEMA_VERSION:
            raise DependencyPolicyValidationError("unsupported approval schema_version")
        object.__setattr__(self, "approval_id", _identifier(self.approval_id, "approval_id"))
        object.__setattr__(self, "project_id", _identifier(self.project_id, "project_id"))
        object.__setattr__(
            self,
            "canonical_package_name",
            _canonical_package_name(self.canonical_package_name, "canonical_package_name"),
        )
        object.__setattr__(
            self, "exact_version", _canonical_public_version(self.exact_version, "exact_version")
        )
        object.__setattr__(
            self, "artifact_sha256", _canonical_hash(self.artifact_sha256, "artifact_sha256")
        )
        object.__setattr__(
            self,
            "supported_target_tags",
            _canonical_tags(self.supported_target_tags, "supported_target_tags", required=True),
        )
        if not isinstance(self.status, str) or self.status not in _VALID_STATUSES:
            raise DependencyPolicyValidationError("status must be approved, revoked, or pending")
        object.__setattr__(self, "policy_version", _identifier(self.policy_version, "policy_version"))
        object.__setattr__(
            self, "reviewer_identity", _identifier(self.reviewer_identity, "reviewer_identity")
        )


@dataclass(frozen=True)
class DependencyDenyRule:
    """Immutable exact package deny rule, optionally scoped to project/version."""

    rule_id: str
    canonical_package_name: str
    reason: str
    exact_version: str | None = None
    project_id: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "rule_id", _identifier(self.rule_id, "rule_id"))
        object.__setattr__(
            self,
            "canonical_package_name",
            _canonical_package_name(self.canonical_package_name, "canonical_package_name"),
        )
        object.__setattr__(self, "reason", _identifier(self.reason, "reason"))
        if self.exact_version is not None:
            object.__setattr__(
                self,
                "exact_version",
                _canonical_public_version(self.exact_version, "exact_version"),
            )
        if self.project_id is not None:
            object.__setattr__(self, "project_id", _identifier(self.project_id, "project_id"))


@dataclass(frozen=True)
class DependencyDecision:
    """Deterministic decision for one canonical top-level requirement."""

    canonical_package_name: str
    exact_version: str
    allowed: bool
    matched_approval_id: str | None
    matched_artifact_sha256: str | None
    matched_deny_rule_id: str | None
    reason_code: str
    explanation: str
    target_compatibility: str


@dataclass(frozen=True)
class DependencyPolicyResult:
    """Immutable aggregate policy result in deterministic package order."""

    allowed: bool
    decisions: tuple[DependencyDecision, ...]
    policy_version: str


def evaluate_dependency_policy(
    requirements,
    project_id,
    approval_records,
    deny_rules=(),
    policy_version="1",
    target_tags=None,
):
    """Evaluate validated requirements against explicit, in-memory policy data.

    ``target_tags`` must be the complete supported wheel-tag set for the intended
    target environment. A single platform label or incomplete tag list is
    insufficient: compatibility is the exact intersection of this set with an
    approval's supported wheel tags. When omitted, decisions can authorize policy
    scope but mark target compatibility as ``not_evaluated``. No host target is
    inferred.

    Raises :class:`DependencyPolicyValidationError` for malformed or ambiguous
    trusted policy input. Unapproved requirements return denied package decisions.
    """
    if not isinstance(requirements, ValidatedRequirements):
        raise DependencyPolicyValidationError("requirements must be ValidatedRequirements")
    project_id = _identifier(project_id, "project_id")
    policy_version = _identifier(policy_version, "policy_version")
    records = _record_sequence(approval_records, DependencyApprovalRecord, "approval_records")
    rules = _record_sequence(deny_rules, DependencyDenyRule, "deny_rules")
    target = None if target_tags is None else frozenset(
        _canonical_tags(target_tags, "target_tags", required=True)
    )

    _validate_approval_set(records)
    _validate_deny_set(rules)
    manifest_requirements = _validated_requirement_sequence(requirements)

    decisions = tuple(
        _decide_requirement(
            item,
            project_id,
            records,
            rules,
            policy_version,
            target,
        )
        for item in manifest_requirements
    )
    return DependencyPolicyResult(
        allowed=all(decision.allowed for decision in decisions),
        decisions=decisions,
        policy_version=policy_version,
    )


def _record_sequence(records, expected_type, field_name):
    if not isinstance(records, (tuple, list)):
        raise DependencyPolicyValidationError(f"{field_name} must be a tuple or list")
    if any(not isinstance(record, expected_type) for record in records):
        raise DependencyPolicyValidationError(f"{field_name} contains an invalid record type")
    return tuple(records)


def _validated_requirement_sequence(requirements):
    if not isinstance(requirements.requirements, tuple):
        raise DependencyPolicyValidationError("validated requirements must contain a tuple")
    items = requirements.requirements
    if any(not isinstance(item, ValidatedRequirement) for item in items):
        raise DependencyPolicyValidationError("validated requirements contain an invalid item")
    normalized = []
    seen = set()
    for item in items:
        name = _canonical_package_name(item.name, "requirement name")
        version = _canonical_public_version(item.version, "requirement version")
        if item.marker is not None:
            raise DependencyPolicyValidationError("validated requirements must not contain markers")
        if not isinstance(item.hashes, tuple) or not item.hashes:
            raise DependencyPolicyValidationError("requirement hash candidates are missing")
        hashes = tuple(sorted({_canonical_hash(value, "requirement hash") for value in item.hashes}))
        if name in seen:
            raise DependencyPolicyValidationError("validated requirements contain duplicate packages")
        seen.add(name)
        normalized.append((name, version, hashes))
    return tuple(sorted(normalized))


def _approval_scope(record):
    return (
        record.project_id,
        record.canonical_package_name,
        Version(record.exact_version),
        record.artifact_sha256,
        record.policy_version,
    )


def _validate_approval_set(records):
    ids = set()
    by_scope = {}
    semantic_duplicates = set()
    for record in records:
        if record.approval_id in ids:
            raise DependencyPolicyValidationError("duplicate approval_id")
        ids.add(record.approval_id)
        duplicate_key = (
            _approval_scope(record),
            record.supported_target_tags,
            record.status,
        )
        if duplicate_key in semantic_duplicates:
            raise DependencyPolicyValidationError("duplicate approval record")
        semantic_duplicates.add(duplicate_key)
        by_scope.setdefault(_approval_scope(record), []).append(record)

    for scoped_records in by_scope.values():
        statuses = {record.status for record in scoped_records}
        if "revoked" in statuses:
            continue  # Revocation has explicit precedence over every other status.
        if len(scoped_records) > 1:
            # Multiple records for one artifact scope are ambiguous even if their
            # platform-tag sets differ; represent supported tags in one record.
            raise DependencyPolicyValidationError("conflicting approval records for one artifact")


def _validate_deny_set(rules):
    ids = set()
    scopes = set()
    for rule in rules:
        if rule.rule_id in ids:
            raise DependencyPolicyValidationError("duplicate deny rule_id")
        ids.add(rule.rule_id)
        scope = (rule.project_id, rule.canonical_package_name, rule.exact_version)
        if scope in scopes:
            raise DependencyPolicyValidationError("duplicate or conflicting deny rules")
        scopes.add(scope)


def _decide_requirement(item, project_id, records, rules, policy_version, target):
    name, version, candidate_hashes = item
    deny_matches = [
        rule
        for rule in rules
        if rule.canonical_package_name == name
        and (rule.project_id is None or rule.project_id == project_id)
        and (rule.exact_version is None or Version(rule.exact_version) == Version(version))
    ]
    if deny_matches:
        rule = min(deny_matches, key=lambda entry: entry.rule_id)
        return DependencyDecision(
            name, version, False, None, None, rule.rule_id, "denied_by_rule",
            rule.reason, "not_evaluated",
        )

    name_version_records = [
        record
        for record in records
        if record.project_id == project_id
        and record.canonical_package_name == name
        and Version(record.exact_version) == Version(version)
    ]
    candidate_records = [
        record for record in name_version_records if record.artifact_sha256 in candidate_hashes
    ]

    revoked = [record for record in candidate_records if record.status == "revoked"]
    if revoked:
        record = min(revoked, key=lambda entry: entry.approval_id)
        return _denied(
            name, version, "approval_revoked", "A matching artifact approval is revoked.", target,
            approval_id=record.approval_id, artifact_sha256=record.artifact_sha256,
        )

    pending = [
        record for record in candidate_records
        if record.status == "pending" and record.policy_version == policy_version
        and (target is None or set(record.supported_target_tags).intersection(target))
    ]
    if pending:
        record = min(pending, key=lambda entry: entry.approval_id)
        return _denied(
            name, version, "approval_pending", "A matching artifact approval is pending.", target,
            approval_id=record.approval_id, artifact_sha256=record.artifact_sha256,
        )

    approved = [
        record for record in candidate_records
        if record.status == "approved" and record.policy_version == policy_version
    ]
    if not approved:
        if name_version_records and not candidate_records:
            reason = "artifact_hash_unapproved"
            explanation = "No trusted approval matches any repository-declared hash candidate."
        elif candidate_records and not any(
            record.policy_version == policy_version for record in candidate_records
        ):
            reason = "policy_version_mismatch"
            explanation = "Matching records do not use the active policy version."
        elif any(record.status == "pending" for record in candidate_records):
            pending_is_applicable = target is None or any(
                record.status == "pending"
                and record.policy_version == policy_version
                and set(record.supported_target_tags).intersection(target)
                for record in candidate_records
            )
            if pending_is_applicable:
                reason = "approval_pending"
                explanation = "A matching artifact approval is pending."
            else:
                reason = "target_incompatible"
                explanation = "No matching pending artifact record supports the supplied target tags."
        else:
            reason = "no_approval"
            explanation = "No exact project-scoped artifact approval exists."
        compatibility = (
            "incompatible"
            if reason == "target_incompatible" and target is not None
            else None
        )
        return _denied(
            name, version, reason, explanation, target, compatibility=compatibility
        )

    if target is None:
        if len(approved) != 1:
            return _denied(
                name, version, "ambiguous_approval", "Multiple approved artifact hashes match; target is unspecified.", target
            )
        record = approved[0]
        return DependencyDecision(
            name, version, True, record.approval_id, record.artifact_sha256, None,
            "approved", "An exact project-scoped artifact approval matched.", "not_evaluated",
        )

    compatible = [
        record for record in approved
        if set(record.supported_target_tags).intersection(target)
    ]
    if not compatible:
        record = min(approved, key=lambda entry: entry.approval_id)
        return _denied(
            name, version, "target_incompatible",
            "No matching approved artifact explicitly supports the supplied target tags.", target,
            compatibility="incompatible",
            approval_id=record.approval_id, artifact_sha256=record.artifact_sha256,
        )
    if len(compatible) != 1:
        return _denied(
            name, version, "ambiguous_approval",
            "Multiple approved artifacts match the supplied target tags.", target,
            compatibility="compatible",
        )
    record = compatible[0]
    return DependencyDecision(
        name, version, True, record.approval_id, record.artifact_sha256, None,
        "approved", "An exact project-scoped artifact approval matched the target.", "compatible",
    )


def _denied(
    name,
    version,
    reason_code,
    explanation,
    target,
    compatibility=None,
    approval_id=None,
    artifact_sha256=None,
):
    if compatibility is None:
        compatibility = "not_evaluated"
    return DependencyDecision(
        name, version, False, approval_id, artifact_sha256, None,
        reason_code, explanation, compatibility,
    )


__all__ = [
    "DependencyApprovalRecord",
    "DependencyDecision",
    "DependencyDenyRule",
    "DependencyPolicyResult",
    "DependencyPolicyValidationError",
    "evaluate_dependency_policy",
]
