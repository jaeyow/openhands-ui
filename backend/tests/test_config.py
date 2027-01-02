import pytest

from factory.config import ConfigError, load_settings

REQUIRED = {
    "FACTORY_PRODUCT_REPO": "o/r",
    "FACTORY_BUILD_COMMAND": "b",
    "FACTORY_TEST_COMMAND": "t",
    "FACTORY_RUN_COMMAND": "r",
    "FACTORY_AGENT_SERVER_URL": "http://a:1",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in list(__import__("os").environ):
        if k.startswith("FACTORY_"):
            monkeypatch.delenv(k)


def test_loads_from_environment(monkeypatch):
    for k, v in REQUIRED.items():
        monkeypatch.setenv(k, v)
    s = load_settings()
    assert s.product_repo == "o/r"
    assert s.max_failed_rounds_primary == 2


def test_missing_required_values_give_a_clear_message(monkeypatch):
    with pytest.raises(ConfigError) as e:
        load_settings()
    msg = str(e.value)
    assert "FACTORY_AGENT_SERVER_URL" in msg
    # the Product's repository and commands are chosen in the app now (ADR 0007), so they are no longer required
    assert "FACTORY_PRODUCT_REPO" not in msg and "FACTORY_BUILD_COMMAND" not in msg


def test_file_values_are_used_and_environment_wins(monkeypatch, tmp_path):
    f = tmp_path / "c.yml"
    f.write_text("product_repo: from/file\nbuild_command: b\ntest_command: t\nrun_command: r\nagent_server_url: http://a:1\n")
    monkeypatch.setenv("FACTORY_CONFIG_FILE", str(f))
    monkeypatch.setenv("FACTORY_PRODUCT_REPO", "from/env")
    assert load_settings().product_repo == "from/env"
    assert load_settings().build_command == "b"


def test_missing_config_file_is_reported(monkeypatch):
    monkeypatch.setenv("FACTORY_CONFIG_FILE", "/nope.yml")
    with pytest.raises(ConfigError, match="does not exist"):
        load_settings()
