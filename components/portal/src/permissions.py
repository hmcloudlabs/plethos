"""
Which role can do which action, on which cluster.

The rules are handled as data: a JSON table `action -> rule`, read from the
`plethos-portal-authz-rules` ConfigMap that the chart fills from `files/permission-rules.json`
and `portal.authz.permissionRules`. This module only evaluates that table, so routes, services
and templates ask `Permissions.can(action, claim)` instead of comparing roles themselves.

A rule has three fields:

- `min_role`: the lowest role (suspended < default < lecturer < admin) that may do the action.
- `relations`: for actions on a cluster, which relations to it are enough (`owner`, `member`).
  Rules of actions that aren't about one cluster (create a cluster, the admin panel, ...) leave
  it out.
- `when_frozen`: whether the action is also allowed on a frozen cluster (its owner is suspended).

A few limits are hard-coded and can't be lifted by the table. If the table is missing or
invalid, everything is denied except the admin rights in `ALWAYS_ALLOWED_FOR_ADMIN`.
"""

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from kube.vclusterclaim_model import AccessType, VClusterClaim
from roles import Role, role_at_least

logger = logging.getLogger(__name__)


class Action(StrEnum):
    # On a cluster
    VIEW = "view"
    CONNECT = "connect"
    DOWNLOAD_DATA = "download_data"
    SLEEP = "sleep"
    WAKE = "wake"
    RENEW = "renew"
    DELETE = "delete"
    VIEW_MEMBERS = "view_members"
    MANAGE_MEMBERS = "manage_members"
    # Not about one cluster
    CREATE_CLUSTER = "create_cluster"
    JOIN_CLUSTER = "join_cluster"
    VIEW_TEACHING_OVERVIEW = "view_teaching_overview"
    VIEW_ALL = "view_all"
    OPERATE_ANY_CLUSTER = "operate_any_cluster"
    MANAGE_SETTINGS = "manage_settings"
    MANAGE_ROLES = "manage_roles"
    EXPORT_PORTAL_DATA = "export_portal_data"


# Every other action changes something, so it's never allowed for a suspended user or on a frozen
# cluster, whatever the table says.
READ_ONLY_ACTIONS = frozenset({Action.VIEW, Action.VIEW_MEMBERS})

# Admins keep these even without a valid table, so they can't lock themselves out.
ALWAYS_ALLOWED_FOR_ADMIN = frozenset({Action.VIEW_ALL, Action.MANAGE_ROLES})


class Reason(StrEnum):
    """Why `Permissions.why_not` denied an action."""

    RULES_UNAVAILABLE = "rules_unavailable"
    ROLE = "role"
    RELATION = "relation"
    FROZEN = "frozen"


@dataclass(frozen=True)
class Rule:
    min_role: Role
    # None if the action isn't about one cluster
    relations: frozenset[AccessType] | None = None
    when_frozen: bool = False


Rules = Mapping[Action, Rule]


class InvalidRulesError(ValueError):
    """Raised when the permission rules JSON doesn't have the expected format."""


_RULE_FIELDS = {"min_role", "relations", "when_frozen"}


def parse_rules(raw: str) -> dict[Action, Rule]:
    """Parses the rules JSON, raising InvalidRulesError on anything unexpected or missing."""

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise InvalidRulesError(f"not valid JSON: {e}") from e

    if not isinstance(data, dict):
        raise InvalidRulesError("expected a JSON object of action -> rule")

    rules: dict[Action, Rule] = {}
    for key, value in data.items():
        try:
            action = Action(key)
        except ValueError:
            raise InvalidRulesError(f"unknown action {key!r}") from None
        rules[action] = _parse_rule(action, value)

    missing = [action.value for action in Action if action not in rules]
    if missing:
        raise InvalidRulesError(f"no rule for {', '.join(missing)}")

    return rules


def _parse_rule(action: Action, value: object) -> Rule:
    if not isinstance(value, dict):
        raise InvalidRulesError(f"{action}: expected an object")

    unknown = set(value) - _RULE_FIELDS
    if unknown:
        raise InvalidRulesError(f"{action}: unknown field(s) {', '.join(sorted(unknown))}")

    try:
        min_role = Role(value["min_role"])
    except KeyError:
        raise InvalidRulesError(f"{action}: min_role is missing") from None
    except ValueError:
        raise InvalidRulesError(f"{action}: unknown role {value['min_role']!r}") from None

    relations: frozenset[AccessType] | None = None
    if "relations" in value:
        raw_relations = value["relations"]
        if not isinstance(raw_relations, list) or not raw_relations:
            raise InvalidRulesError(f"{action}: relations must be a non-empty list")
        try:
            relations = frozenset(AccessType(r) for r in raw_relations)
        except ValueError:
            raise InvalidRulesError(f"{action}: unknown relation in {raw_relations!r}") from None

    when_frozen = value.get("when_frozen", False)
    if not isinstance(when_frozen, bool):
        raise InvalidRulesError(f"{action}: when_frozen must be true or false")
    if relations is None and "when_frozen" in value:
        raise InvalidRulesError(f"{action}: when_frozen only applies to rules with relations")

    return Rule(min_role=min_role, relations=relations, when_frozen=when_frozen)


def load_rules(raw: str | None) -> dict[Action, Rule] | None:
    """Parses the rules, or logs why it can't and returns None (which denies everything)."""

    if not raw:
        logger.error("No permission rules configured, denying every action")
        return None

    try:
        return parse_rules(raw)
    except InvalidRulesError as e:
        logger.error(f"Invalid permission rules, denying every action: {e}")
        return None


@dataclass(frozen=True)
class Permissions:
    """
    What one user can do. Built once per request;
    the role of a claim's owner (for the frozen check) is looked up when needed.
    """

    sub: str
    email: str
    role: Role
    rules: Rules | None
    owner_role: Callable[[str], Role]

    def can(self, action: Action, claim: VClusterClaim | None = None) -> bool:
        return self.why_not(action, claim) is None

    def role_allows(self, action: Action) -> bool:
        """
        Whether the role is enough for the action at all, without looking at a cluster. Routes use
        this to answer with 403 early, for an action on a cluster `can` still has the final say.
        """

        return self._why_not_for_role(action) is None

    def why_not(self, action: Action, claim: VClusterClaim | None = None) -> Reason | None:
        """The first reason the action is denied, or None if it's allowed."""

        reason = self._why_not_for_role(action)
        if reason is not None:
            return reason

        rule = self._rule(action)
        if rule is None or rule.relations is None:
            return None

        if claim is None:
            raise ValueError(f"{action} is about a cluster, pass the claim")
        if claim.access_for(self.sub, self.email) not in rule.relations:
            return Reason.RELATION
        if self.is_frozen(claim) and (not rule.when_frozen or action not in READ_ONLY_ACTIONS):
            return Reason.FROZEN

        return None

    def is_frozen(self, claim: VClusterClaim) -> bool:
        """Whether the claim's owner is suspended, which freezes the cluster for everyone."""

        return self.owner_role(claim.spec.owner_email) == Role.SUSPENDED

    def _rule(self, action: Action) -> Rule | None:
        return self.rules[action] if self.rules is not None else None

    def _why_not_for_role(self, action: Action) -> Reason | None:
        if self.role == Role.ADMIN and action in ALWAYS_ALLOWED_FOR_ADMIN:
            return None

        rule = self._rule(action)
        if rule is None:
            return Reason.RULES_UNAVAILABLE

        if not role_at_least(self.role, rule.min_role):
            return Reason.ROLE

        # Hard limit: suspended users never get an action that changes anything
        if self.role == Role.SUSPENDED and action not in READ_ONLY_ACTIONS:
            return Reason.ROLE

        return None
