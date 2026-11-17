import pytest

from utils import is_taken_over_cluster, is_valid_email


class TestIsValidEmail:
    def test_accepts_a_valid_email(self):
        assert is_valid_email("bob@example.com") is True

    def test_rejects_a_missing_at_symbol(self):
        assert is_valid_email("bob.example.com") is False

    def test_rejects_a_missing_domain_dot(self):
        assert is_valid_email("bob@example") is False

    def test_rejects_whitespace(self):
        assert is_valid_email("bob @example.com") is False

    def test_rejects_an_empty_string(self):
        assert is_valid_email("") is False


class TestIsTakenOverCluster:
    @pytest.mark.parametrize("version", ["0.11.1", "v0.11.1", "0.19.9"])
    def test_old_portal_versions_count_as_taken_over(self, version):
        assert is_taken_over_cluster(version) is True

    @pytest.mark.parametrize("version", ["0.35.0", "0.20.0", "1.2.0", "", "latest"])
    def test_plethos_versions_and_unknown_strings_do_not(self, version):
        assert is_taken_over_cluster(version) is False
