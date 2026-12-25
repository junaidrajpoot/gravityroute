"""Shared filesystem paths for GravityRoute configuration."""

from pathlib import Path

GR_CONFIG_DIRNAME = ".gravityroute"
GR_ENV_FILENAME = ".env"
LEGACY_REPO_DIRNAME = "gravityroute"
LEGACY_XDG_CONFIG_DIRNAME = ".config"
GR_LOGS_DIRNAME = "logs"
SERVER_LOG_FILENAME = "server.log"
SERVER_STARTUP_LOG_FILENAME = "startup.log"
AUTH_DIRNAME = "auth"
OPENAI_AUTH_FILENAME = "openai.json"
OPENAI_AUTH_LOCK_FILENAME = "openai.lock"
CONFIG_LOCK_FILENAME = "config.lock"
SERVER_STARTUP_LOCK_FILENAME = "server.startup.lock"
SERVER_OWNER_LOCK_FILENAME = "server.owner.lock"
GR_TEMP_DIRNAME = "tmp"
LAUNCHER_TEMP_DIRNAME = "launchers"


def config_dir_path() -> Path:
    """Return the default user config directory."""

    return Path.home() / GR_CONFIG_DIRNAME


def managed_env_path() -> Path:
    """Return the default user-managed env file path."""

    return config_dir_path() / GR_ENV_FILENAME


def config_lock_path() -> Path:
    """Return the cross-process managed-config migration lock path."""

    return config_dir_path() / CONFIG_LOCK_FILENAME


def server_startup_lock_path() -> Path:
    """Return the lock launchers hold while starting one shared gr-server."""

    return config_dir_path() / SERVER_STARTUP_LOCK_FILENAME


def server_owner_lock_path() -> Path:
    """Return the lock held by one server through all configuration restarts."""

    return config_dir_path() / SERVER_OWNER_LOCK_FILENAME


def launcher_temp_dir_path() -> Path:
    """Return the base directory for private native launcher configuration."""

    return config_dir_path() / GR_TEMP_DIRNAME / LAUNCHER_TEMP_DIRNAME


def legacy_env_paths() -> tuple[Path, ...]:
    """Return legacy user env paths that can be migrated to ~/.gravityroute/.env."""

    home = Path.home()
    return (
        home / LEGACY_REPO_DIRNAME / GR_ENV_FILENAME,
        home / LEGACY_XDG_CONFIG_DIRNAME / LEGACY_REPO_DIRNAME / GR_ENV_FILENAME,
    )


def server_log_path() -> Path:
    """Return the canonical server log path."""

    return config_dir_path() / GR_LOGS_DIRNAME / SERVER_LOG_FILENAME


def server_startup_log_path() -> Path:
    """Return the latest automatic owner's output before runtime logging starts."""

    return config_dir_path() / GR_LOGS_DIRNAME / SERVER_STARTUP_LOG_FILENAME


def antigravity_connection_path() -> Path:
    """Return the record of what Antigravity's config held before connecting."""

    return config_dir_path() / "antigravity-connection.json"


def openai_auth_path() -> Path:
    """Return GravityRoute's private ChatGPT credential file path."""

    return config_dir_path() / AUTH_DIRNAME / OPENAI_AUTH_FILENAME


def openai_auth_lock_path() -> Path:
    """Return the cross-process lock path for ChatGPT credentials."""

    return config_dir_path() / AUTH_DIRNAME / OPENAI_AUTH_LOCK_FILENAME


def github_copilot_auth_path() -> Path:
    """Return GravityRoute connection state; native Copilot retains credentials."""
    return config_dir_path() / AUTH_DIRNAME / "github_copilot.json"
