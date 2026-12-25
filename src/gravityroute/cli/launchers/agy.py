"""Start GravityRoute if needed, then run Antigravity's CLI through it."""

from collections.abc import Sequence

from gravityroute.harnesses.environment import client_environment
from gravityroute.harnesses.launch import PreparedLaunch
from gravityroute.harnesses.resources import LaunchResources

from .runner import HarnessSpec, LaunchContext, launch_harness


def _configure(
    ctx: LaunchContext, args: list[str], files: LaunchResources
) -> PreparedLaunch:
    # These override Antigravity's config file for this session only, so the
    # command works before Connect too; its model list then comes from the server.
    env = client_environment(
        ctx.base_env,
        proxy_root_url=ctx.proxy_root_url,
        remove_prefixes=("AGY_LLM_GATEWAY_",),
        updates={
            "AGY_LLM_GATEWAY_URL": ctx.proxy_root_url,
            "AGY_LLM_GATEWAY_API_KEY": ctx.auth_token,
            "AGY_LLM_GATEWAY_WIRE_PROTOCOL": "openai",
        },
    )
    return PreparedLaunch([ctx.binary_path, *args], env)


SPEC = HarnessSpec(
    binary_name="agy",
    display_name="Antigravity CLI",
    install_hint="Install the Antigravity CLI from https://antigravity.google/docs/install",
    configure=_configure,
)


def launch(argv: Sequence[str] | None = None) -> None:
    launch_harness(SPEC, argv)
