import json
import re
from itertools import product
import pytest

from conftest import default_rules_json
from kube.vclusterclaim_model import AccessType
from permissions import (
    ALWAYS_ALLOWED_FOR_ADMIN,
    Action,
    InvalidRulesError,
    Permissions,
    Reason,
    Rule,
    load_rules,
    parse_rules,
)
from roles import Role
from shared.vclusterclaim import Member

EVERYONE = frozenset(Role)
USERS = frozenset({Role.DEFAULT, Role.LECTURER, Role.ADMIN})
NOBODY: frozenset[Role] = frozenset()
ONLY_SUSPENDED = frozenset({Role.SUSPENDED})

OWNER, MEMBER, NONE = "owner", "member", "none"

# Who may do what with the default rules, written out by hand so that a change to the chart's
# permission-rules.json shows up here.
EXPECTED_ON_CLUSTER: dict[Action, dict[tuple[str, bool], frozenset[Role]]] = {
    Action.VIEW: {
        (OWNER, False): USERS,
        (OWNER, True): ONLY_SUSPENDED,
        (MEMBER, False): EVERYONE,
        (MEMBER, True): EVERYONE,
    },
    Action.CONNECT: {(OWNER, False): USERS, (MEMBER, False): USERS},
    Action.DOWNLOAD_DATA: {(OWNER, False): USERS, (MEMBER, False): USERS},
    Action.SLEEP: {(OWNER, False): USERS, (MEMBER, False): USERS},
    Action.WAKE: {(OWNER, False): USERS, (MEMBER, False): USERS},
    Action.RENEW: {(OWNER, False): USERS, (MEMBER, False): USERS},
    Action.DELETE: {(OWNER, False): USERS},
    Action.VIEW_MEMBERS: {(OWNER, False): USERS, (OWNER, True): ONLY_SUSPENDED},
    Action.MANAGE_MEMBERS: {(OWNER, False): USERS},
}

EXPECTED_WITHOUT_CLUSTER: dict[Action, frozenset[Role]] = {
    Action.CREATE_CLUSTER: USERS,
    Action.JOIN_CLUSTER: USERS,
    Action.VIEW_TEACHING_OVERVIEW: frozenset({Role.LECTURER, Role.ADMIN}),
    Action.VIEW_ALL: frozenset({Role.ADMIN}),
    Action.OPERATE_ANY_CLUSTER: frozenset({Role.ADMIN}),
    Action.MANAGE_SETTINGS: frozenset({Role.ADMIN}),
    Action.MANAGE_ROLES: frozenset({Role.ADMIN}),
    Action.EXPORT_PORTAL_DATA: frozenset({Role.ADMIN}),
}

# Whether the role alone is enough for an action, before looking at a cluster
EXPECTED_ROLE_ALLOWS: dict[Action, frozenset[Role]] = {
    Action.VIEW: EVERYONE,
    Action.VIEW_MEMBERS: EVERYONE,
    **{
        action: USERS
        for action in (
            Action.CONNECT,
            Action.DOWNLOAD_DATA,
            Action.SLEEP,
            Action.WAKE,
            Action.RENEW,
            Action.DELETE,
            Action.MANAGE_MEMBERS,
        )
    },
    **EXPECTED_WITHOUT_CLUSTER,
}

OWNER_SUB, OWNER_EMAIL = "owner-sub", "owner@example.com"
MEMBER_EMAIL = "member@example.com"


def _permissions(
    role: Role, relation: str = NONE, frozen: bool = False, rules_json: str | None = None
) -> Permissions:
    sub, email = {
        OWNER: (OWNER_SUB, OWNER_EMAIL),
        MEMBER: ("member-sub", MEMBER_EMAIL),
        NONE: ("stranger-sub", "stranger@example.com"),
    }[relation]
    owner_role = Role.SUSPENDED if frozen else Role.DEFAULT

    return Permissions(
        sub=sub,
        email=email,
        role=role,
        rules=load_rules(rules_json if rules_json is not None else default_rules_json()),
        owner_role=lambda _email: owner_role,
    )


def _rules_with(**overrides: object) -> str:
    rules = json.loads(default_rules_json())
    rules.update(overrides)
    return json.dumps(rules)


def _rules_without(action: str) -> str:
    rules = json.loads(default_rules_json())
    del rules[action]
    return json.dumps(rules)


def _cluster_cases():
    for action, role, relation, frozen in product(
        EXPECTED_ON_CLUSTER, Role, (OWNER, MEMBER, NONE), (False, True)
    ):
        # The owner relation is frozen exactly when the caller is the suspended owner
        if relation == OWNER and frozen != (role == Role.SUSPENDED):
            continue
        yield action, role, relation, frozen


@pytest.fixture
def claim(make_vcluster_claim):
    return make_vcluster_claim(
        owner_subject=OWNER_SUB, owner_email=OWNER_EMAIL, members=[Member(email=MEMBER_EMAIL)]
    )


class TestDefaultRules:
    def test_parses(self):
        assert set(parse_rules(default_rules_json())) == set(Action)

    def test_the_expected_tables_cover_every_action(self):
        assert set(EXPECTED_ON_CLUSTER) | set(EXPECTED_WITHOUT_CLUSTER) == set(Action)

    @pytest.mark.parametrize(("action", "role", "relation", "frozen"), list(_cluster_cases()))
    def test_actions_on_a_cluster(self, claim, action, role, relation, frozen):
        expected = role in EXPECTED_ON_CLUSTER[action].get((relation, frozen), NOBODY)

        assert _permissions(role, relation, frozen).can(action, claim) is expected

    @pytest.mark.parametrize(("action", "role"), list(product(EXPECTED_WITHOUT_CLUSTER, Role)))
    def test_actions_without_a_cluster(self, action, role):
        expected = role in EXPECTED_WITHOUT_CLUSTER[action]

        assert _permissions(role).can(action) is expected

    def test_a_cluster_action_needs_the_claim(self):
        with pytest.raises(ValueError):
            _permissions(Role.DEFAULT).can(Action.DELETE)


class TestRoleAllows:
    def test_the_expected_table_covers_every_action(self):
        assert set(EXPECTED_ROLE_ALLOWS) == set(Action)

    @pytest.mark.parametrize(("action", "role"), list(product(Action, Role)))
    def test_default_rules(self, action, role):
        assert _permissions(role).role_allows(action) is (role in EXPECTED_ROLE_ALLOWS[action])

    def test_does_not_need_a_claim_for_a_cluster_action(self):
        assert _permissions(Role.DEFAULT).role_allows(Action.DELETE)

    def test_without_rules_only_the_admin_rights_remain(self):
        assert _permissions(Role.ADMIN, rules_json="").role_allows(Action.VIEW_ALL)
        assert not _permissions(Role.ADMIN, rules_json="").role_allows(Action.DELETE)

    def test_hard_limit_for_suspended_users(self):
        rules = _rules_with(
            sleep={"min_role": "suspended", "relations": ["owner", "member"], "when_frozen": True}
        )

        assert not _permissions(Role.SUSPENDED, rules_json=rules).role_allows(Action.SLEEP)


class TestWhyNot:
    def test_allowed_has_no_reason(self, claim):
        assert _permissions(Role.DEFAULT, OWNER).why_not(Action.DELETE, claim) is None

    def test_role(self):
        assert _permissions(Role.DEFAULT).why_not(Action.VIEW_ALL) is Reason.ROLE

    def test_relation(self, claim):
        assert _permissions(Role.DEFAULT, MEMBER).why_not(Action.DELETE, claim) is Reason.RELATION

    def test_frozen(self, claim):
        perms = _permissions(Role.DEFAULT, MEMBER, frozen=True)

        assert perms.why_not(Action.SLEEP, claim) is Reason.FROZEN

    def test_rules_unavailable(self):
        perms = _permissions(Role.DEFAULT, rules_json="")

        assert perms.why_not(Action.CREATE_CLUSTER) is Reason.RULES_UNAVAILABLE


class TestHardLimits:
    """Limits that the rules table can't lift."""

    def test_suspended_users_never_get_a_changing_action(self, claim):
        rules = _rules_with(
            sleep={"min_role": "suspended", "relations": ["owner", "member"], "when_frozen": True},
            create_cluster={"min_role": "suspended"},
        )

        assert not _permissions(Role.SUSPENDED, MEMBER, rules_json=rules).can(Action.SLEEP, claim)
        assert not _permissions(Role.SUSPENDED, rules_json=rules).can(Action.CREATE_CLUSTER)

    def test_frozen_clusters_never_allow_a_changing_action(self, claim):
        rules = _rules_with(
            delete={"min_role": "default", "relations": ["owner", "member"], "when_frozen": True}
        )

        perms = _permissions(Role.DEFAULT, MEMBER, frozen=True, rules_json=rules)
        assert perms.why_not(Action.DELETE, claim) is Reason.FROZEN

    def test_the_table_can_still_restrict_read_only_actions(self, claim):
        rules = _rules_with(
            view={"min_role": "suspended", "relations": ["owner", "member"], "when_frozen": False}
        )

        perms = _permissions(Role.DEFAULT, MEMBER, frozen=True, rules_json=rules)
        assert not perms.can(Action.VIEW, claim)

    @pytest.mark.parametrize("action", sorted(ALWAYS_ALLOWED_FOR_ADMIN))
    def test_admins_keep_the_admin_panel_and_roles_without_a_table(self, action):
        assert _permissions(Role.ADMIN, rules_json="").can(action)
        assert not _permissions(Role.LECTURER, rules_json="").can(action)

    def test_without_rules_admins_keep_only_those_two(self):
        perms = _permissions(Role.ADMIN, rules_json="not json")

        assert perms.can(Action.VIEW_ALL)
        assert perms.can(Action.MANAGE_ROLES)
        assert not perms.can(Action.MANAGE_SETTINGS)
        assert not perms.can(Action.CREATE_CLUSTER)


class TestParseRules:
    @pytest.mark.parametrize(
        ("raw", "message"),
        [
            ("not json", "not valid JSON"),
            ("[]", "expected a JSON object"),
            (_rules_with(fly={"min_role": "default"}), "unknown action 'fly'"),
            (_rules_with(delete="owner"), "delete: expected an object"),
            (_rules_with(delete={"relations": ["owner"]}), "delete: min_role is missing"),
            (_rules_with(delete={"min_role": "root"}), "delete: unknown role 'root'"),
            (_rules_with(delete={"min_role": "default", "relations": []}), "relations must be"),
            (
                _rules_with(delete={"min_role": "default", "relations": ["friend"]}),
                "unknown relation",
            ),
            (
                _rules_with(
                    delete={"min_role": "default", "relations": ["owner"], "when_frozen": "no"}
                ),
                "when_frozen must be true or false",
            ),
            (_rules_with(view_all={"min_role": "admin", "when_frozen": True}), "only applies"),
            (
                _rules_with(delete={"min_role": "default", "relation": ["owner"]}),
                "unknown field(s) relation",
            ),
        ],
    )
    def test_rejects_invalid_rules(self, raw, message):
        with pytest.raises(InvalidRulesError, match=re.escape(message)):
            parse_rules(raw)

    def test_rejects_a_missing_action(self):
        with pytest.raises(InvalidRulesError, match="no rule for manage_roles"):
            parse_rules(_rules_without("manage_roles"))

    def test_reads_a_rule(self):
        rules = parse_rules(default_rules_json())

        assert rules[Action.DELETE] == Rule(
            min_role=Role.DEFAULT, relations=frozenset({AccessType.OWNER}), when_frozen=False
        )
        assert rules[Action.CREATE_CLUSTER] == Rule(min_role=Role.DEFAULT)

    def test_load_rules_returns_none_and_logs_instead_of_raising(self, caplog):
        assert load_rules('{"view": {}}') is None
        assert "Invalid permission rules, denying every action" in caplog.text

    def test_load_rules_without_config(self, caplog):
        assert load_rules(None) is None
        assert "No permission rules configured" in caplog.text
