import os
from pathlib import Path

import pytest

from gravityroute.core.version import package_version
from smoke.lib.child_process import cmd_gr_version, run_captured_text
from smoke.lib.config import SmokeConfig

pytestmark = [pytest.mark.live, pytest.mark.smoke_target("cli")]


def test_entrypoint_version_e2e(smoke_config: SmokeConfig, tmp_path: Path) -> None:
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["USERPROFILE"] = str(tmp_path)

    result = run_captured_text(
        cmd_gr_version(),
        cwd=smoke_config.root,
        env=env,
        timeout=smoke_config.timeout_s,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout == f"gravityroute {package_version()}\n"
    assert result.stderr == ""
    assert not (tmp_path / ".gravityroute" / ".env").exists()
