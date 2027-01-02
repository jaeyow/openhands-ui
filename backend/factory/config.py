"""Factory configuration.

Values come from environment variables prefixed FACTORY_, optionally layered over a
YAML file named by FACTORY_CONFIG_FILE. Environment wins over the file.
"""
import os
from pathlib import Path

import yaml
from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(Exception):
    """Raised with a human-readable message when configuration is invalid."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FACTORY_", extra="ignore")

    # Product the factory builds
    product_repo: str = ""  # only read once, to create the first Product on an older database (ADR 0007)
    product_branch: str = "main"
    product_clone_url: str = ""  # default: https://github.com/<product_repo>.git
    product_push_url: str = ""  # default: the clone URL
    pull_requests: str = "github"      # "github": open a draft PR. "none": only push the branch (a local trial, no GitHub)
    github_token: SecretStr = SecretStr("")  # held by the factory only, never given to agents
    build_command: str = ""
    test_command: str = ""
    run_command: str = ""
    install_command: str = ""  # installs the product's dependencies in a workspace, e.g. "npm install --no-audit --no-fund"

    # Agent engine and models
    agent_server_url: str
    qwen_endpoint: str = "http://host.docker.internal:8888/v1"
    orchestrator_profile: str = "claude-code"
    escalation_profile: str = "claude-code"
    qwen_model_label: str = "Qwen4"
    claude_model_label: str = "Claude Code (account default model)"
    claude_code_oauth_token: SecretStr = SecretStr("")
    engine_poll_seconds: float = 2.0
    gate_command_timeout_seconds: int = 600
    max_active_step_seconds: float = 60.0  # longest gap between passes that still counts as working time
    stall_resume_seconds: float = 60.0  # an idle or paused agent on an active feature is nudged after this long
    stall_silent_minutes: float = 15.0  # an agent that is "running" but silent this long is interrupted and resumed
    max_parallel_tickets: int = 4  # tickets worked at the same time across the whole factory (ADR 0007); the Owner can change it in the app
    max_context_restarts: int = 3  # fresh runs per ticket role after the agent runs out of context, before asking the Owner
    small_model_prompt_budget_tokens: int = 12000  # a Developer prompt bigger than this (about 4 characters a token) goes to the stronger agent
    pause_settle_seconds: float = 10.0  # a soft pause is settled once the agent has been quiet this long
    qwen_profiles: str = "omp,default"  # profiles whose tokens (not money) are capped
    verifier_profile: str = "claude-code"
    preview_port_start: int = 3800
    preview_port_count: int = 50
    preview_startup_timeout_seconds: int = 60
    # How the Owner reaches a preview, e.g. https://factory.example.ts.net:{port}; the sandbox itself uses localhost.
    preview_public_url_template: str = "http://localhost:{port}"
    reviewer_profile: str = "claude-code"

    # Storage and caps
    database_path: str = "/data/factory.db"
    workspaces_dir: str = "/workspaces"
    max_failed_rounds_primary: int = 2
    max_failed_rounds_escalated: int = 2
    ticket_time_cap_minutes: float = 45
    run_time_cap_minutes: float = 20
    ticket_token_cap_qwen: int = 2_000_000
    ticket_cost_cap_usd: float = 5.0
    feature_cost_cap_usd: float = 25.0

    # Access: the app lives on the Owner's tailnet (ADR 0005). Tailscale adds the caller's identity to each request.
    require_tailnet: bool = False          # on in the compose setup; off for local development
    tailnet_allowed_logins: str = ""       # optional: comma-separated tailnet logins allowed in; empty = any tailnet member
    allowed_origins: str = ""              # extra web origins allowed to make changes, comma-separated (normally none)
    enable_diagnostics: bool = False       # raw agent-engine endpoints (/api/engine/*); off: they can start any agent anywhere
    tailnet_name: str = ""                 # e.g. tail1234.ts.net
    tailscale_hostname: str = "factory"

    import_root: str = "/imports"  # the importer reads ticket files only from below this folder

    # Backup: another machine over SSH ("user@host:/path") or a local folder. Empty = no backup (the app says so).
    backup_target: str = ""
    backup_ssh_key: str = ""               # path to a private key file (mounted into the container)
    backup_ssh_port: int = 22
    backup_ssh_options: str = "-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/data/known_hosts"
    backup_time_utc: str = "02:30"         # nightly
    backup_keep_snapshots: int = 30
    backup_retry_minutes: int = 15         # after a failed backup
    log_retention_days: int = 90

    # Notifications to the Owner's phone or tablet (an ntfy-style URL: the factory POSTs a text message to it).
    notify_url: str = ""                   # empty = no notifications
    notify_token: SecretStr = SecretStr("")  # optional: sent as a Bearer token (for a protected ntfy topic)
    public_url: str = ""                   # how the Owner reaches this app, e.g. https://factory.example.ts.net (for links)
    notify_retry_seconds: float = 60.0     # after a failed send, wait this long before trying that message again


def _derive(settings: "Settings") -> "Settings":
    """With a tailnet name set and no explicit preview address, previews are served on the tailnet host."""
    if settings.tailnet_name and settings.preview_public_url_template == "http://localhost:{port}":
        settings.preview_public_url_template = f"https://{settings.tailscale_hostname}.{settings.tailnet_name}:{{port}}"
    return settings


def _file_values() -> dict:
    path = os.environ.get("FACTORY_CONFIG_FILE")
    if not path:
        return {}
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"FACTORY_CONFIG_FILE points to {path}, which does not exist")
    data = yaml.safe_load(p.read_text()) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a YAML mapping of setting names to values")
    return data


def load_settings() -> Settings:
    """Load settings, turning validation errors into one clear message."""
    file_values = _file_values()
    # Environment overrides the file: pass file values as init kwargs only where env is unset.
    kwargs = {k: v for k, v in file_values.items() if f"FACTORY_{k.upper()}" not in os.environ}
    try:
        return _derive(Settings(**kwargs))
    except ValidationError as exc:
        missing = [
            f"FACTORY_{'.'.join(str(p) for p in e['loc']).upper()}"
            for e in exc.errors()
            if e["type"] == "missing"
        ]
        other = [
            f"FACTORY_{'.'.join(str(p) for p in e['loc']).upper()}: {e['msg']}"
            for e in exc.errors()
            if e["type"] != "missing"
        ]
        parts = []
        if missing:
            parts.append("Missing required settings: " + ", ".join(missing))
        if other:
            parts.append("Invalid settings: " + "; ".join(other))
        raise ConfigError(". ".join(parts)) from exc
