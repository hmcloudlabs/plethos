import pytest

from roles import Role, is_teaching_role, role_at_least


class TestIsTeachingRole:
    @pytest.mark.parametrize(
        ("role", "teaching"),
        [(Role.SUSPENDED, False), (Role.DEFAULT, False), (Role.LECTURER, True), (Role.ADMIN, True)],
    )
    def test_only_lecturers_and_admins_teach(self, role, teaching):
        assert is_teaching_role(role) is teaching


class TestRoleAtLeast:
    def test_follows_the_declaration_order(self):
        assert role_at_least(Role.ADMIN, Role.LECTURER)
        assert role_at_least(Role.DEFAULT, Role.DEFAULT)
        assert not role_at_least(Role.SUSPENDED, Role.DEFAULT)
