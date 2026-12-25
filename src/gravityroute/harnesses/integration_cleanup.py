"""Disconnect Antigravity before removing GravityRoute's installed commands."""

from gravityroute.config.paths import antigravity_connection_path

from . import antigravity_integration


class IntegrationCleanupError(RuntimeError):
    """The connection cannot safely be removed before uninstalling."""


def disconnect_integrations() -> None:
    """Restore Antigravity's config without starting a server.

    A failure leaves the installed tool and its record in place, so uninstall
    can be retried.
    """
    record = antigravity_connection_path()
    try:
        if record.exists():
            antigravity_integration.disconnect(
                antigravity_integration.config_path(), record
            )
    except OSError, ValueError:
        raise IntegrationCleanupError(
            "Could not disconnect Antigravity. Check ~/.gemini/config/config.json "
            "and its permissions, quit Antigravity, then retry. GravityRoute and its "
            "record of your earlier settings were not removed."
        ) from None
