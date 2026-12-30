import pytest

from factory.redact import REDACTED, Redactor


@pytest.mark.parametrize("secret", [
    "sk-ant-oat01-abcdefghijklmnop", "ghp_abcdefghijklmnopqrstuvwxyz012345",
    "github_pat_11ABCDEFG0abcdefghijklmnop", "tskey-auth-kABCDEF123456", "AKIAABCDEFGHIJKLMNOP",
    "Bearer abcdefghijklmnopqrstuvwx",
])
def test_token_shapes_are_removed(secret):
    assert REDACTED in Redactor().redact(f"before {secret} after")
    assert secret.split()[-1] not in Redactor().redact(f"before {secret} after")


def test_key_value_assignments_keep_the_name_but_hide_the_value():
    out = Redactor().redact('password = "hunter2hunter2" and API_KEY=abcd1234efgh')
    assert "hunter2" not in out and "abcd1234" not in out
    assert "password" in out.lower() and "api_key" in out.lower()


def test_known_secret_values_are_removed_exactly():
    assert Redactor(["plain-secret-value"]).redact("x plain-secret-value y") == f"x {REDACTED} y"


def test_ordinary_text_is_untouched():
    text = "Add a dark mode toggle to the settings page, using tokens of 8 pixels"
    assert Redactor().redact(text) == text
