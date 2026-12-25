import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from gravityroute.core.json_types import JsonObject
from tests.wire_payload import object_payload, string_payload

PROJECT: JsonObject = tomllib.loads(
    (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
)
PYTHON_VERSION = string_payload(
    object_payload(PROJECT["project"])["requires-python"]
).removeprefix("==")
UV_TABLE = object_payload(object_payload(PROJECT["tool"])["uv"])
UV_MINIMUM = string_payload(UV_TABLE["required-version"]).removeprefix(">=")
UV_NEWER = ".".join(
    [*UV_MINIMUM.split(".")[:2], str(int(UV_MINIMUM.split(".")[2]) + 1)]
)
RELEASE_VERSION = "2.0.0"
METADATA_URL = f"https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v{RELEASE_VERSION}/pyproject.toml"

GR_COMMANDS = (
    "gr-desktop",
    "gr-server",
    "gr-claude",
    "gr-doctor",
    "gr-update",
    "gravityroute",
)

CODING_AGENTS = ("claude",)


type InstallerHarness = PosixHarness | PowerShellHarness


if os.name == "nt":

    @pytest.fixture
    def release_harness(powershell_harness: PowerShellHarness):
        return powershell_harness
else:

    @pytest.fixture
    def release_harness(posix_harness: PosixHarness):
        return posix_harness


@pytest.mark.parametrize(
    "text",
    [
        '[project]\nrequires-python = "==3.15.2"\n[tool.uv]\nrequired-version = ">=0.14.2"\n',
        " [project] # package\r\n requires-python = '==3.15.2' # runtime\r\n [tool.uv]\r\n required-version = '>=0.14.2' # minimum\r\n[tool.other]\r\nrequires-python = 'bad'\r\n",
    ],
)
def test_selected_release_toolchain_is_read_from_metadata(
    release_harness: InstallerHarness, text: str
):
    (release_harness.fixtures / "pyproject.toml").write_text(text, encoding="utf-8")
    windows = isinstance(release_harness, PowerShellHarness)
    body = (
        '$requirements = Get-ReleaseToolchain\nWrite-Output "selected:$($requirements.Python)|$($requirements.Uv)"'
        if windows
        else 'load_toolchain\nprintf "selected:%s|%s\\n" "$PYTHON_VERSION" "$MIN_UV_VERSION"'
    )
    result = release_harness.run_functions(body)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "selected:3.15.2|0.14.2" in result.stdout
    assert release_harness.calls() == [f"download:{METADATA_URL}"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        '[project]\nrequires-python = "==3.14.9"\n',
        '[project]\nrequires-python = ">=3.14.9"\n[tool.uv]\nrequired-version = ">=0.13.5"',
        '[project]\nrequires-python = "==03.14.9"\n[tool.uv]\nrequired-version = ">=0.13.5"',
        '[project]\nrequires-python = "==3.14.9"\n[tool.uv]\nrequired-version = ">=0.13.5,<1"',
        '[project]\nrequires-python = "==3.14.9"\nrequires-python = "==3.14.9"\n[tool.uv]\nrequired-version = ">=0.13.5"',
        '[project]\nrequires-python = "==3.14.9"\n[project]\n[tool.uv]\nrequired-version = ">=0.13.5"',
        '[project]\nrequires-python = "==3.14.9\'\n[tool.uv]\nrequired-version = ">=0.13.5"',
        '[project]\nrequires-python = ["==3.14.9"]\n[tool.uv]\nrequired-version = ">=0.13.5"',
        '[PROJECT]\nrequires-python = "==3.14.9"\n[tool.uv]\nrequired-version = ">=0.13.5"',
        '[project]\nrequires-python = "==3.14.9"\n[tool.uv]\nrequired-version = ">=0.13.5"\nrequired-version = ">=0.13.5"',
        '[project]\nrequires-python = "==3.14.9"\n[tool.uv]\nrequired-version = ">=0.13.5"\n[tool.uv]',
        '[project]\nrequires-python = """==3.14.9"""\n[tool.uv]\nrequired-version = ">=0.13.5"',
    ],
)
def test_invalid_toolchain_stops_before_installer_changes(
    release_harness: InstallerHarness, text: str
):
    (release_harness.fixtures / "pyproject.toml").write_text(text, encoding="utf-8")
    result = release_harness.run()
    assert result.returncode != 0
    assert release_harness.calls() == [f"download:{METADATA_URL}"]
    assert not (release_harness.root / "home/.gravityroute/logs").exists()


def test_missing_release_pin_rejects_handoff_before_download(
    release_harness: InstallerHarness,
):
    release_harness.env.pop("GR_INSTALL_VERSION")
    result = release_harness.run()
    assert result.returncode != 0
    assert "handoff" in result.stdout + result.stderr
    assert release_harness.calls() == []


def test_toolchain_download_failure_stops_before_changes(
    release_harness: InstallerHarness,
):
    result = release_harness.run(fail_step="toolchain-download")
    assert result.returncode != 0
    assert release_harness.calls() == [f"download:{METADATA_URL}"]
    assert not (release_harness.root / "home/.gravityroute/logs").exists()


def test_install_sh_pins_selected_gr_release(posix_harness: PosixHarness):
    posix_harness.env["GR_INSTALL_VERSION"] = "2.0.0"
    posix_harness.add_uv(UV_MINIMUM)
    result = posix_harness.run_functions(
        "validate_args\ninstall_gravityroute\ninstaller_path=''\nprint_installer_retry"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    spec = "/v2.0.0/gravityroute-2.0.0-py3-none-any.whl"
    assert any(call.endswith(spec) for call in posix_harness.calls())
    assert "/v2.0.0/scripts/install.sh" in result.stdout
    assert "GR_INSTALL_VERSION=" in result.stdout


def test_install_ps1_pins_selected_gr_release(powershell_harness: PowerShellHarness):
    powershell_harness.env["GR_INSTALL_VERSION"] = "2.0.0"
    powershell_harness.add_uv(UV_MINIMUM)
    result = powershell_harness.run_functions(
        "Install-FreeClaudeCode\n$script:InstallerPath = ''\nWrite-Output (Get-InstallerRetryCommand)"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    spec = "/v2.0.0/gravityroute-2.0.0-py3-none-any.whl"
    assert any(call.endswith(spec) for call in powershell_harness.calls())
    assert "/v2.0.0/scripts/install.ps1" in result.stdout
    assert "$env:GR_INSTALL_VERSION = '2.0.0'" in result.stdout


GR_UPDATE_DECISIONS = [
    pytest.param(None, True, "", id="not-installed"),
    pytest.param(
        "1.2.2", True, "GravityRoute update available: 1.2.2 -> 1.2.3.", id="older"
    ),
    pytest.param(
        "1.2.3.dev4+gabc",
        True,
        "GravityRoute update available: 1.2.3.dev4+gabc -> 1.2.3.",
        id="dev-build",
    ),
    pytest.param(
        "1.2.3rc1",
        True,
        "GravityRoute update available: 1.2.3rc1 -> 1.2.3.",
        id="pre-release",
    ),
    pytest.param("not-a-version", True, "", id="unparseable"),
    pytest.param("1.2.3", False, "GravityRoute 1.2.3 is already up to date.", id="current"),
    pytest.param(
        "1.10.0",
        False,
        "GravityRoute 1.10.0 is newer than the published version 1.2.3. No update needed.",
        id="newer",
    ),
    pytest.param(
        "1.2.3+local",
        False,
        "GravityRoute 1.2.3+local is newer than the published version 1.2.3. No update needed.",
        id="local-build",
    ),
    pytest.param(
        "1.2.3.post1",
        False,
        "GravityRoute 1.2.3.post1 is newer than the published version 1.2.3. No update needed.",
        id="post-release",
    ),
]


def _assert_update_decision(
    result: subprocess.CompletedProcess[str], needed: bool, message: str
):
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert f"decision:{'install' if needed else 'skip'}" in result.stdout, output
    if message:
        assert message in result.stdout, output
    else:
        assert "GravityRoute " not in result.stdout, output
    assert "path-changed" not in result.stdout, output


@pytest.mark.parametrize(("installed", "needed", "message"), GR_UPDATE_DECISIONS)
def test_install_sh_update_compares_installed_gr_with_selected_release(
    posix_harness: PosixHarness, installed: str | None, needed: bool, message: str
):
    if installed is not None:
        # uv in its usual directory, which is not on PATH, is still found.
        uv_bin = Path(posix_harness.env["HOME"]) / ".local/bin"
        uv_bin.mkdir(parents=True)
        _write_executable(
            uv_bin / "uv",
            f"""#!/bin/sh
[ "$*" = "tool list" ] || exit 35
printf 'other-tool v9.9.9\\n- other\\ngravityroute v{installed}\\n- gr-server\\n'
""",
        )
    result = posix_harness.run_functions(
        "gr_install_version=1.2.3\nbefore=$PATH\n"
        "if gr_update_is_needed; then echo decision:install; else echo decision:skip; fi\n"
        '[ "$PATH" = "$before" ] || echo path-changed'
    )
    _assert_update_decision(result, needed, message)


@pytest.mark.parametrize(("installed", "needed", "message"), GR_UPDATE_DECISIONS)
def test_install_ps1_update_compares_installed_gr_with_selected_release(
    powershell_harness: PowerShellHarness,
    installed: str | None,
    needed: bool,
    message: str,
):
    if installed is not None:
        # uv in its usual directory, which is not on PATH, is still found.
        uv_bin = Path(powershell_harness.env["USERPROFILE"]) / ".local" / "bin"
        uv_bin.mkdir(parents=True)
        _write_executable(
            uv_bin / "uv.cmd",
            f"""@echo off
if not "%~1 %~2"=="tool list" exit /b 35
echo other-tool v9.9.9
echo gravityroute v{installed}
exit /b 0
""",
        )
    result = powershell_harness.run_functions(
        "$ArInstallVersion = '1.2.3'\n$before = $env:Path\n"
        "$decision = if (Test-ArUpdateNeeded) { 'install' } else { 'skip' }\n"
        'Write-Output "decision:$decision"\n'
        "if ($env:Path -ne $before) { Write-Output 'path-changed' }"
    )
    _assert_update_decision(result, needed, message)


@pytest.mark.parametrize(
    "version",
    [
        "2.0",
        "v2.0.0",
        "02.0.0",
        "2.0.0rc1",
        "2.0.0+local",
        "2.0.0\n3.0.0",
        "2.0.0/../main",
    ],
)
def test_install_sh_rejects_invalid_gr_release_before_changes(
    posix_harness: PosixHarness, version: str
):
    posix_harness.env["GR_INSTALL_VERSION"] = version
    result = posix_harness.run("--dry-run")
    assert result.returncode != 0
    assert "GR_INSTALL_VERSION" in result.stderr
    assert posix_harness.calls() == []
    assert not (Path(posix_harness.env["HOME"]) / ".gravityroute/logs").exists()


@pytest.mark.parametrize(
    "version",
    [
        "2.0",
        "v2.0.0",
        "02.0.0",
        "2.0.0rc1",
        "2.0.0+local",
        "2.0.0\n3.0.0",
        "2.0.0/../main",
    ],
)
def test_install_ps1_rejects_invalid_gr_release_before_changes(
    powershell_harness: PowerShellHarness, version: str
):
    powershell_harness.env["GR_INSTALL_VERSION"] = version
    result = powershell_harness.run("-DryRun")
    assert result.returncode != 0
    assert "GR_INSTALL_VERSION" in result.stderr
    assert powershell_harness.calls() == []
    assert not (Path(powershell_harness.env["USERPROFILE"]) / ".gravityroute/logs").exists()


def test_install_ps1_bundle_dry_run_includes_headroom(
    powershell_harness: PowerShellHarness,
):
    result = powershell_harness.run("-RtkHeadroom", "-DryRun")
    assert result.returncode == 0, result.stderr
    assert "headroom-ai[mcp]==0.40.0" in result.stdout
    assert "mcp install --agent claude" in result.stdout
    assert "_gr-configure-headroom" not in result.stdout
    assert not any("headroom-ai" in call for call in powershell_harness.calls())


def test_install_sh_bundle_dry_run_includes_headroom(posix_harness: PosixHarness):
    result = posix_harness.run("--rtk-headroom", "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "headroom-ai[mcp]==0.40.0" in result.stdout
    assert "mcp install --agent claude" in result.stdout
    assert "_gr-configure-headroom" not in result.stdout
    assert not any("headroom-ai" in call for call in posix_harness.calls())


def _assert_headroom_bundle_workflow(
    harness: InstallerHarness, failure: str, reuse: bool
):
    windows = isinstance(harness, PowerShellHarness)
    for agent in CODING_AGENTS:
        harness.add_client(agent)
    harness.add_uv(UV_MINIMUM)
    harness.add_rtk()
    if reuse:
        harness.add_client("headroom")
    flag = "-RtkHeadroom" if windows else "--rtk-headroom"
    result = harness.run(flag, fail_step=failure)
    calls = harness.calls()
    package = [call for call in calls if "headroom-ai[mcp]" in call]
    setup = [call for call in calls if call.startswith("headroom:mcp install --agent")]
    rtk = [call for call in calls if call.startswith("rtk:init")]
    assert bool(package) is (not reuse)
    if failure:
        assert result.returncode != 0, result.stdout + result.stderr
        stage = (
            "Headroom configuration"
            if failure == "headroom-configure"
            else "Headroom verification"
        )
        assert f"Failed: {stage}" in result.stdout
        assert flag in result.stdout.split("Retry:", 1)[1]
        if failure in {"headroom-install", "headroom-check"}:
            assert not rtk and not setup
        else:
            assert rtk and setup == ["headroom:mcp install --agent claude"]
        offset = len(calls)
        result = harness.run(flag)
        assert result.returncode == 0, result.stdout + result.stderr
        calls = harness.calls()[offset:]
        setup = [
            call for call in calls if call.startswith("headroom:mcp install --agent")
        ]
        rtk = [call for call in calls if call.startswith("rtk:init")]
    assert result.returncode == 0, result.stdout + result.stderr
    assert setup == ["headroom:mcp install --agent claude"]
    assert (
        calls.index("headroom:--version") < calls.index(rtk[0]) < calls.index(setup[0])
    )
    assert not any("_gr-configure-headroom" in call for call in calls)


@pytest.mark.parametrize(
    ("failure", "reuse"),
    [
        ("", False),
        ("", True),
        ("headroom-install", False),
        ("headroom-check", False),
        ("headroom-configure", False),
    ],
)
def test_install_ps1_headroom_bundle_workflow(
    powershell_harness: PowerShellHarness, failure: str, reuse: bool
):
    _assert_headroom_bundle_workflow(powershell_harness, failure, reuse)


@pytest.mark.parametrize(
    ("failure", "reuse"),
    [
        ("", False),
        ("", True),
        ("headroom-install", False),
        ("headroom-check", False),
        ("headroom-configure", False),
    ],
)
def test_install_sh_headroom_bundle_workflow(
    posix_harness: PosixHarness, failure: str, reuse: bool
):
    _assert_headroom_bundle_workflow(posix_harness, failure, reuse)


@pytest.mark.parametrize("claude_selected", [True, False])
def test_install_sh_headroom_registers_only_claude(
    posix_harness: PosixHarness, claude_selected: bool
):
    posix_harness.add_client("headroom")
    result = posix_harness.run_functions(
        f"install_claude={int(claude_selected)}"
        + "\nheadroom_path=$(command -v headroom)\nconfigure_headroom_for_claude"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert posix_harness.calls() == (
        ["headroom:mcp install --agent claude"] if claude_selected else []
    )
    if not claude_selected:
        assert "skip" in result.stdout.lower()


@pytest.mark.parametrize("claude_selected", [True, False])
def test_install_ps1_headroom_registers_only_claude(
    powershell_harness: PowerShellHarness, claude_selected: bool
):
    powershell_harness.add_client("headroom")
    flag = "$true" if claude_selected else "$false"
    result = powershell_harness.run_functions(
        f"$script:InstallClaudeCode = {flag}"
        + '\n$script:HeadroomPath = (Get-ApplicationCommand "headroom").Source\nConfigure-HeadroomForClaude'
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert powershell_harness.calls() == (
        ["headroom:mcp install --agent claude"] if claude_selected else []
    )
    if not claude_selected:
        assert "skip" in result.stdout.lower()


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _assert_uv_ready_without_gr_install(calls: list[str]) -> None:
    assert "uv:--version" in calls
    assert not any("--refresh-package gravityroute" in call for call in calls)


def _write_executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _braced_body(text: str, declaration: str) -> str:
    start = text.index(declaration)
    brace_start = text.index("{", start)
    depth = 0
    for index, char in enumerate(text[brace_start:], start=brace_start):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[brace_start + 1 : index]
    raise AssertionError(f"Unclosed function body for {declaration}")


def _posix_command(name: str, *, version_output: str | None = None) -> str:
    if version_output is None:
        version_output = f"{name} 1.0.0"
    return f"""#!/bin/sh
echo "{name}:$*" >> "$CALL_LOG"
if [ "{name}" = "headroom" ]; then
    [ "$FAIL_STEP" != "headroom-check" ] || exit 79
    if [ "$FAIL_STEP" = "headroom-configure" ] && [ "${{4:-}}" = "claude" ]; then exit 80; fi
fi
if [ "$FAIL_STEP" = "{name}-verify" ]; then
    exit 31
fi
if [ "${{1:-}}" = "--version" ]; then
    echo "{version_output}"
fi
"""


def _posix_uv_command(version: str) -> str:
    return f"""#!/bin/sh
echo "uv:$*" >> "$CALL_LOG"
tool_bin=${{UV_TOOL_BIN_DIR:-$FAKE_TOOL_BIN}}
if [ "${{1:-}}" = "--version" ]; then
    if [ "${{GR_RUNNING_PHASE:-}}" = "late" ]; then
        : > "$GR_PROCESS_MARKER"
    fi
    if [ "$FAIL_STEP" = "uv-verify" ]; then
        exit 32
    fi
    echo "uv {version}"
    exit 0
fi
if [ "${{1:-}}" = "python" ] && [ "${{2:-}}" = "find" ]; then
    [ "${{FAKE_MANAGED_GIL_PYTHON:-}}" = "installed" ]
    exit $?
fi
if [ "${{1:-}}" = "python" ] && [ "${{2:-}}" = "install" ]; then
    [ "$FAIL_STEP" != "python-install" ] || exit 36
    exit 0
fi
if [ "${{1:-}}" = "tool" ] && [ "${{2:-}}" = "install" ]; then
    case " $* " in
        *" headroom-ai[mcp]==0.40.0 "*)
            [ "$FAIL_STEP" = "headroom-install" ] && exit 78
            mkdir -p "$tool_bin"
            cp "$FAKE_FIXTURES/headroom-command.sh" "$tool_bin/headroom"
            chmod +x "$tool_bin/headroom"
            exit 0
            ;;
    esac
    if [ "$FAIL_STEP" = "gr-install" ]; then
        exit 33
    fi
    mkdir -p "$tool_bin"
    cp "$FAKE_FIXTURES/gr-command.sh" "$tool_bin/gr-server"
    cp "$FAKE_FIXTURES/gr-command.sh" "$tool_bin/gr-desktop"
    cp "$FAKE_FIXTURES/gr-command.sh" "$tool_bin/gr-doctor"
    cp "$FAKE_FIXTURES/gr-command.sh" "$tool_bin/gr-update"
    if [ "$FAIL_STEP" != "gr-missing" ]; then
        cp "$FAKE_FIXTURES/gr-command.sh" "$tool_bin/gr-claude"
    fi
    chmod +x "$tool_bin"/ar-*
    exit 0
fi
if [ "${{1:-}}" = "tool" ] && [ "${{2:-}}" = "update-shell" ]; then
    if [ "$FAIL_STEP" = "path-update" ]; then
        exit 34
    fi
    exit 0
fi
if [ "${{1:-}}" = "tool" ] && [ "${{2:-}}" = "dir" ] && [ "${{3:-}}" = "--bin" ]; then
    printf '%s\n' "$tool_bin"
    exit 0
fi
exit 35
"""


def _posix_rtk_command() -> str:
    return """#!/bin/sh
echo "rtk:$*:telemetry=${RTK_TELEMETRY_DISABLED:-}" >> "$CALL_LOG"
if [ "$*" = "init --global --auto-patch" ]; then
    claude_config_directory=${CLAUDE_CONFIG_DIR:-$HOME/.claude}
    [ -d "$claude_config_directory" ] || exit 77
fi
case "${1:-}:$FAIL_STEP" in
    --version:rtk-verify|gain:rtk-verify) exit 72 ;;
esac
case "$*:$FAIL_STEP" in
    "init --global --auto-patch:rtk-init-claude") exit 73 ;;
esac
if [ "${1:-}" = "--version" ]; then
    echo "rtk 0.44.2"
fi
exit 0
"""


@dataclass
class PosixHarness:
    root: Path
    bin_dir: Path
    fixtures: Path
    tool_bin: Path
    log: Path
    env: dict[str, str]

    def add_client(self, name: str) -> None:
        _write_executable(self.bin_dir / name, _posix_command(name))

    def add_uv(self, version: str) -> None:
        _write_executable(self.bin_dir / "uv", _posix_uv_command(version))

    def add_rtk(self) -> None:
        _write_executable(self.bin_dir / "rtk", _posix_rtk_command())

    def add_unrelated_rtk(self) -> None:
        _write_executable(
            self.bin_dir / "rtk",
            """#!/bin/sh
echo "unrelated-rtk:$*" >> "$CALL_LOG"
[ "${1:-}" = "--version" ] && echo "rtk 1.0.0" && exit 0
exit 76
""",
        )

    def use_process_list_fallback(self, process_line: str) -> None:
        fallback_bin = self.root / "fallback-bin"
        fallback_bin.mkdir()
        _write_executable(
            fallback_bin / "ps",
            """#!/bin/sh
printf '%s\n' "$GR_PS_OUTPUT"
""",
        )
        awk = shutil.which("awk", path=self.env["PATH"])
        if awk is None:
            pytest.skip("awk is required for the POSIX process fallback scenario")
        # macOS kills copied system binaries whose code signature path changed.
        (fallback_bin / "awk").symlink_to(awk)
        self.env["GR_PS_OUTPUT"] = process_line
        self.env["PATH"] = str(fallback_bin)

    def run(self, *args: str, fail_step: str = "") -> subprocess.CompletedProcess[str]:
        env = self.env | {"FAIL_STEP": fail_step}
        return subprocess.run(
            ["/bin/sh", str(_repo_root() / "scripts" / "install.sh"), *args],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )

    def run_interactive(
        self,
        answers: str,
        *args: str,
        fail_step: str = "",
    ) -> subprocess.CompletedProcess[str]:
        source = (_repo_root() / "scripts/install.sh").read_text(encoding="utf-8")
        source = source.replace(
            '    step "Choosing installer options"',
            '    selection_path_before=$PATH\n    step "Choosing installer options"',
        ).replace(
            "    choose_installer_options /dev/tty /dev/tty",
            "    choose_installer_options /dev/tty /dev/tty\n"
            '    [ "$PATH" = "$selection_path_before" ] || fail "Selection changed PATH"',
        )
        installer = self.root / "interactive-installer.sh"
        installer.write_text(source, encoding="utf-8")
        env = self.env | {
            "FAIL_STEP": fail_step,
            "GR_INSTALLER": str(installer),
        }
        command = [
            "/bin/sh",
            "-c",
            'cat "$GR_INSTALLER" | /bin/sh -s -- "$@"',
            "gr-installer",
            *args,
        ]
        return subprocess.run(
            [
                sys.executable,
                "-W",
                "error",
                str(Path(__file__).with_name("_pty_runner.py")),
                *command,
            ],
            input=answers,
            check=False,
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    def function_scenario(self, body: str) -> Path:
        source = (_repo_root() / "scripts/install.sh").read_text(encoding="utf-8")
        scenario = self.root / "function-scenario.sh"
        scenario.write_text(
            source.split('\nparse_args "$@"\n', 1)[0]
            + f"\nPYTHON_VERSION='{PYTHON_VERSION}'\nMIN_UV_VERSION='{UV_MINIMUM}'\n"
            + body
            + "\n",
            encoding="utf-8",
        )
        return scenario

    def run_functions(self, body: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", str(self.function_scenario(body))],
            check=False,
            capture_output=True,
            text=True,
            env=self.env,
            timeout=20,
        )

    def calls(self) -> list[str]:
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def posix_harness(tmp_path: Path) -> PosixHarness:
    if os.name == "nt":
        pytest.skip("POSIX installer scenarios run on POSIX hosts")

    bin_dir = tmp_path / "bin"
    fixtures = tmp_path / "fixtures"
    tool_bin = tmp_path / "tool-bin"
    home = tmp_path / "home"
    log = tmp_path / "calls.log"
    for path in (bin_dir, fixtures, tool_bin, home):
        path.mkdir(parents=True)
    (fixtures / "pyproject.toml").write_text(
        (_repo_root() / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    _write_executable(
        bin_dir / "pgrep",
        """#!/bin/sh
[ -n "${GR_RUNNING_COMMAND:-}" ] || exit 1
if [ "${GR_RUNNING_PHASE:-early}" != "early" ] && [ ! -e "$GR_PROCESS_MARKER" ]; then
    exit 1
fi
case "$*" in
    "-x $GR_RUNNING_COMMAND"|"-f (^|/)$GR_RUNNING_COMMAND([[:space:]]|$)") printf '4242\n'; exit 0 ;;
    *) exit 1 ;;
esac
""",
    )
    _write_executable(
        bin_dir / "getent",
        """#!/bin/sh
[ "${1:-}" = "passwd" ] || exit 61
printf 'gr-test:x:1000:1000::%s:/bin/sh\n' "$FAKE_INFERRED_HOME"
""",
    )
    _write_executable(
        bin_dir / "curl",
        """#!/bin/sh
url=""
output=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        -o)
            shift
            output=$1
            ;;
        http*)
            url=$1
            ;;
    esac
    shift
done
echo "download:$url" >> "$CALL_LOG"
if [ "$url" = "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v${GR_INSTALL_VERSION}/pyproject.toml" ]; then
    [ "$FAIL_STEP" != "toolchain-download" ] || exit 41
    cat "$FAKE_FIXTURES/pyproject.toml"
    exit 0
fi
case "$url:$FAIL_STEP" in
    *claude.ai*:claude-download|*rtk-ai*:rtk-download|*astral.sh*:uv-download)
        exit 41
        ;;
esac
case "$url" in
    *claude.ai*) source="$FAKE_FIXTURES/claude-installer.sh" ;;
    *rtk-ai*)
        if [ "$FAIL_STEP" = "rtk-install" ]; then
            printf 'invalid archive\n' > "$output"
            exit 0
        fi
        source="$FAKE_FIXTURES/rtk-x86_64-unknown-linux-musl.tar.gz"
        ;;
    *astral.sh*) source="$FAKE_FIXTURES/uv-installer.sh" ;;
    *) exit 42 ;;
esac
cp "$source" "$output"
""",
    )
    _write_executable(
        fixtures / "claude-installer.sh",
        """#!/bin/sh
echo "claude-install" >> "$CALL_LOG"
[ "$FAIL_STEP" = "claude-install" ] && exit 21
mkdir -p "$HOME/.local/bin"
cp "$FAKE_FIXTURES/claude-command.sh" "$HOME/.local/bin/claude"
chmod +x "$HOME/.local/bin/claude"
""",
    )
    _write_executable(
        fixtures / "uv-installer.sh",
        """#!/bin/sh
echo "uv-install" >> "$CALL_LOG"
[ "$FAIL_STEP" = "uv-install" ] && exit 23
inferred_home=${HOME:-}
if [ -z "$inferred_home" ]; then
    if [ -n "${USER:-}" ]; then
        inferred_home=$(getent passwd "$USER" | cut -d: -f6)
    else
        inferred_home=$(getent passwd "$(id -un)" | cut -d: -f6)
    fi
fi
force_install_dir=""
if [ -n "${UV_INSTALL_DIR:-}" ]; then
    force_install_dir=$UV_INSTALL_DIR
elif [ -n "${UV_UNMANAGED_INSTALL:-}" ]; then
    force_install_dir=$UV_UNMANAGED_INSTALL
fi
if [ -n "$force_install_dir" ]; then
    uv_bin=$force_install_dir
    if [ "$force_install_dir" = "${CARGO_HOME:-$inferred_home/.cargo}" ]; then
        uv_bin=$force_install_dir/bin
    fi
elif [ -n "${XDG_BIN_HOME:-}" ]; then
    uv_bin=$XDG_BIN_HOME
elif [ -n "${XDG_DATA_HOME:-}" ]; then
    uv_bin=$XDG_DATA_HOME/../bin
else
    uv_bin=$inferred_home/.local/bin
fi
mkdir -p "$uv_bin"
cp "$FAKE_FIXTURES/uv-command.sh" "$uv_bin/uv"
chmod +x "$uv_bin/uv"
""",
    )
    _write_executable(fixtures / "claude-command.sh", _posix_command("claude"))
    rtk_command = _posix_rtk_command().encode()
    with tarfile.open(
        fixtures / "rtk-x86_64-unknown-linux-musl.tar.gz", "w:gz"
    ) as archive:
        metadata = tarfile.TarInfo("rtk")
        metadata.mode = 0o755
        metadata.size = len(rtk_command)
        archive.addfile(metadata, io.BytesIO(rtk_command))
    _write_executable(fixtures / "uv-command.sh", _posix_uv_command(UV_MINIMUM))
    _write_executable(fixtures / "headroom-command.sh", _posix_command("headroom"))
    _write_executable(
        fixtures / "gr-command.sh",
        """#!/bin/sh
name=${0##*/}
echo "$name:$*" >> "$CALL_LOG"
if [ "$FAIL_STEP" = "gr-verify" ]; then
    exit 36
fi
if [ "$name" = "gr-desktop" ] && [ "${1:-}" = "--install-macos-app" ]; then
    [ "$FAIL_STEP" = "macos-app-setup" ] && exit 37
fi
if [ "$name" = "gr-server" ] && [ "${1:-}" = "--version" ]; then
    echo "gravityroute 3.5.18"
fi
""",
    )
    _write_executable(
        bin_dir / "uname",
        """#!/bin/sh
case "${1:-}" in
    -m) printf '%s\n' "${FAKE_UNAME_MACHINE:-x86_64}" ;;
    *) printf '%s\n' "${FAKE_UNAME:-Linux}" ;;
esac
""",
    )
    _write_executable(
        bin_dir / "sha256sum",
        """#!/bin/sh
echo "sha256sum:$*" >> "$CALL_LOG"
case "$1" in
    */rtk.ts) exec /usr/bin/shasum -a 256 "$1" ;;
esac
if [ "$FAIL_STEP" = "rtk-checksum" ]; then
    checksum="0000000000000000000000000000000000000000000000000000000000000000"
else
    checksum="d94cc2a3e57fa534892b5235a726e7eeb7523f205a5f8f48f853bfcae7be7e33"
fi
printf '%s  %s\n' "$checksum" "$1"
""",
    )

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(home),
            "CALL_LOG": str(log),
            "FAKE_FIXTURES": str(fixtures),
            "GR_INSTALL_VERSION": RELEASE_VERSION,
            "_GR_INSTALLER_RELEASE": RELEASE_VERSION,
            "FAKE_TOOL_BIN": str(tool_bin),
            "FAKE_INFERRED_HOME": str(home),
            "GR_PROCESS_MARKER": str(tmp_path / "gr-process-ready"),
            "GR_RUNNING_COMMAND": "",
            "GR_RUNNING_PHASE": "early",
            "FAKE_UNAME": "Linux",
            "USER": "gr-test",
            "CLAUDE_CONFIG_DIR": "",
            "FAIL_STEP": "",
        }
    )
    env.pop("XDG_BIN_HOME", None)
    env.pop("XDG_DATA_HOME", None)
    env.pop("UV_INSTALL_DIR", None)
    env.pop("UV_UNMANAGED_INSTALL", None)
    env.pop("UV_TOOL_BIN_DIR", None)
    env.pop("CARGO_HOME", None)
    return PosixHarness(tmp_path, bin_dir, fixtures, tool_bin, log, env)


def test_install_sh_interactive_dry_run_does_not_execute_probes(
    posix_harness: PosixHarness,
) -> None:
    for command in CODING_AGENTS:
        posix_harness.add_client(command)

    result = posix_harness.run_interactive("n\n", "--dry-run")

    assert result.returncode == 0, result.stdout
    assert "for ar-" not in result.stdout
    assert posix_harness.calls() == []


def test_install_sh_fresh_install_is_verified(posix_harness: PosixHarness) -> None:
    result = posix_harness.run()

    assert result.returncode == 0, result.stderr
    assert "GravityRoute is installed and verified." in result.stdout
    assert "Run Claude Code with: gr-claude" in result.stdout
    calls = posix_harness.calls()
    assert calls.index("uv-install") < calls.index("uv:--version")
    assert calls.index("uv:--version") < calls.index("claude-install")
    assert calls.index("claude-install") < calls.index("claude:--version")
    assert any(
        call.startswith(
            "uv:tool install --refresh-package gravityroute "
            f"--python {PYTHON_VERSION} gravityroute @ "
        )
        for call in calls
    )
    assert not any(call.startswith("git:") for call in calls)
    assert calls[-3:] == [
        "uv:tool update-shell",
        "uv:tool dir --bin",
        "gr-server:--version",
    ]


@pytest.mark.parametrize(
    ("answers", "installs_claude"), [("\nn\n", True), ("n\nn\n", False)]
)
def test_install_sh_asks_whether_to_install_missing_claude(
    posix_harness: PosixHarness, answers: str, installs_claude: bool
) -> None:
    result = posix_harness.run_interactive(answers)

    assert result.returncode == 0, result.stdout
    assert "Install Claude Code for gr-claude? [Y/n]" in result.stdout
    assert "Enable RTK + Headroom token optimization for Claude Code?" in result.stdout
    calls = posix_harness.calls()
    assert ("claude-install" in calls) is installs_claude
    assert ("Run Claude Code with: gr-claude" in result.stdout) is installs_claude
    if not installs_claude:
        assert "Skipping Claude Code" in result.stdout
    assert "gr-server:--version" in calls


@pytest.mark.parametrize("rtk", (False, True, None))
def test_install_sh_verifies_installed_claude_without_asking(
    posix_harness: PosixHarness, rtk: bool | None
) -> None:
    if rtk is not None:
        posix_harness.add_rtk()
    posix_harness.add_client("claude")

    result = posix_harness.run_interactive(
        "" if rtk else "\n", *(("--rtk-headroom",) if rtk else ())
    )

    assert result.returncode == 0, result.stdout
    assert "Claude Code already installed; will verify." in result.stdout
    assert "Install Claude Code for gr-claude?" not in result.stdout
    assert ("Enable RTK + Headroom token optimization" in result.stdout) is (
        rtk is not True
    )
    calls = posix_harness.calls()
    assert "claude:--version" in calls
    assert "claude-install" not in calls
    assert ("rtk:init --global --auto-patch:telemetry=1" in calls) is (rtk is True)


def test_install_sh_prepares_custom_claude_config_directory_for_rtk(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.add_rtk()
    custom_config = posix_harness.root / "custom-claude"
    posix_harness.env["CLAUDE_CONFIG_DIR"] = str(custom_config)

    result = posix_harness.run("--rtk-headroom")

    assert result.returncode == 0, result.stderr
    assert custom_config.is_dir()
    assert not (Path(posix_harness.env["HOME"]) / ".claude").exists()


@pytest.mark.parametrize(
    ("system", "machine", "asset"),
    [
        ("Linux", "x86_64", "rtk-x86_64-unknown-linux-musl.tar.gz"),
        ("Linux", "aarch64", "rtk-aarch64-unknown-linux-gnu.tar.gz"),
        ("Darwin", "x86_64", "rtk-x86_64-apple-darwin.tar.gz"),
        ("Darwin", "arm64", "rtk-aarch64-apple-darwin.tar.gz"),
    ],
)
def test_install_sh_selects_pinned_rtk_release_for_platform(
    posix_harness: PosixHarness,
    system: str,
    machine: str,
    asset: str,
) -> None:
    posix_harness.env["FAKE_UNAME"] = system
    posix_harness.env["FAKE_UNAME_MACHINE"] = machine

    result = posix_harness.run("--rtk-headroom", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert f"rtk-ai/rtk/releases/download/v0.44.2/{asset}" in result.stdout
    assert "raw.githubusercontent.com/rtk-ai/rtk" not in result.stdout


def test_install_sh_rejects_unsupported_rtk_platform(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.env["FAKE_UNAME"] = "FreeBSD"
    posix_harness.env["FAKE_UNAME_MACHINE"] = "riscv64"

    result = posix_harness.run("--rtk-headroom", "--dry-run")

    assert result.returncode != 0
    assert "does not provide a release for FreeBSD riscv64" in result.stderr


def test_install_sh_rejects_conflicting_rtk_command(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.add_unrelated_rtk()

    result = posix_harness.run("--rtk-headroom")

    assert result.returncode != 0
    assert "not a compatible Rust Token Killer installation" in result.stderr
    assert not any("rtk-ai/rtk" in call for call in posix_harness.calls())
    assert "gr-server:--version" in posix_harness.calls()
    assert re.search(r"failed.*RTK configuration", result.stdout, re.IGNORECASE)


@pytest.mark.parametrize(
    "failure",
    [
        "rtk-download",
        "rtk-checksum",
        "rtk-install",
        "rtk-verify",
        "rtk-init-claude",
    ],
)
def test_install_sh_stops_when_rtk_setup_fails(
    posix_harness: PosixHarness,
    failure: str,
) -> None:
    result = posix_harness.run("--rtk-headroom", fail_step=failure)

    assert result.returncode != 0
    assert "GravityRoute is installed and verified." in result.stdout
    assert "gr-server:--version" in posix_harness.calls()
    assert re.search(r"failed.*RTK configuration", result.stdout, re.IGNORECASE)


def test_install_sh_delegates_macos_bundle_to_installed_helper(
    posix_harness: PosixHarness,
):
    posix_harness.env["FAKE_UNAME"] = "Darwin"
    posix_harness.env["FAKE_TOOL_BIN"] = str(posix_harness.root / "tool's bin")
    result = posix_harness.run()
    assert result.returncode == 0, result.stderr
    calls = posix_harness.calls()
    assert calls.count("gr-desktop:--install-macos-app") == 1
    assert calls.index("gr-server:--version") < calls.index(
        "gr-desktop:--install-macos-app"
    )
    install = next(call for call in calls if "--refresh-package gravityroute" in call)
    assert "--managed-python" in install and "+gil" in install


@pytest.mark.parametrize(
    "system,preference,installed",
    [("Darwin", "unset", False), ("Darwin", "unset", True), ("Linux", "system", False)],
)
def test_install_sh_macos_python_selection_overrides_only_its_preference(
    posix_harness: PosixHarness, system: str, preference: str, installed: bool
):
    posix_harness.env["FAKE_UNAME"] = system
    posix_harness.env["UV_PYTHON_PREFERENCE"] = "system"
    if installed:
        posix_harness.env.update(
            FAKE_MANAGED_GIL_PYTHON="installed", FAIL_STEP="python-install"
        )
    _write_executable(
        posix_harness.bin_dir / "uv",
        _posix_uv_command(UV_MINIMUM).replace(
            "#!/bin/sh\n",
            f'#!/bin/sh\n[ "${{UV_PYTHON_PREFERENCE-unset}}" = "{preference}" ] || exit 83\n',
            1,
        ),
    )
    result = posix_harness.run_functions("install_gravityroute")
    assert result.returncode == 0, result.stderr
    calls = posix_harness.calls()
    install = next(call for call in calls if "--refresh-package gravityroute" in call)
    expected = []
    if system == "Darwin":
        expected.append(
            "uv:python find --project / --system --managed-python --no-python-downloads "
            f"{PYTHON_VERSION}+gil"
        )
        if not installed:
            expected.append(f"uv:python install --project / --no-bin {PYTHON_VERSION}")
    assert [call for call in calls if call.startswith("uv:")] == [*expected, install]
    assert ("--managed-python" in install) == (system == "Darwin")
    assert ("+gil" in install) == (system == "Darwin")


def test_install_sh_stops_before_gr_when_macos_python_install_fails(
    posix_harness: PosixHarness,
):
    posix_harness.env.update(FAKE_UNAME="Darwin", FAIL_STEP="python-install")
    posix_harness.add_uv(UV_MINIMUM)
    result = posix_harness.run_functions("install_gravityroute")
    assert result.returncode != 0
    assert not any(call.startswith("uv:tool install") for call in posix_harness.calls())


@pytest.mark.parametrize("system,dry_run", [("Darwin", True), ("Linux", False)])
def test_install_sh_macos_helper_dry_run_and_platform_scope(
    posix_harness: PosixHarness, system: str, dry_run: bool
):
    posix_harness.env["FAKE_UNAME"] = system
    result = posix_harness.run_functions(
        f"dry_run={int(dry_run)}\ninstall_macos_desktop_app"
    )
    assert result.returncode == 0, result.stderr
    assert not any(call.startswith("gr-desktop:") for call in posix_harness.calls())
    assert ("--install-macos-app" in result.stdout) == dry_run
    assert not (posix_harness.root / "home/Applications").exists()


def test_install_sh_stops_if_macos_bundle_setup_fails(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.env["FAKE_UNAME"] = "Darwin"

    result = posix_harness.run(fail_step="macos-app-setup")

    assert result.returncode != 0
    assert "Command failed with exit code 37" in result.stderr
    assert "GravityRoute is installed and verified." in result.stdout
    assert "Start the proxy with: gr-server" in result.stdout
    assert "press Cmd+Space" not in result.stdout
    assert not (posix_harness.root / "home" / "Desktop" / "GravityRoute.app").exists()


@pytest.mark.parametrize("uv_version", (UV_MINIMUM, f"{UV_MINIMUM}+build.1", UV_NEWER))
def test_install_sh_preserves_compatible_uv(
    posix_harness: PosixHarness, uv_version: str
) -> None:
    posix_harness.add_uv(uv_version)
    executable = posix_harness.bin_dir / "uv"
    original = executable.read_bytes()

    result = posix_harness.run_functions("ensure_uv")

    assert result.returncode == 0, result.stderr
    assert not any(call.startswith("download:") for call in posix_harness.calls())
    assert "uv-install" not in posix_harness.calls()
    assert executable.read_bytes() == original
    assert "leaving it unchanged" in result.stdout


@pytest.mark.parametrize(
    "uv_version",
    ("0.5.9", "0.11.16", "0.12.9", "0.12.12", "0.12.13", "0.13.3", "0.13.4"),
)
def test_install_sh_replaces_obsolete_uv(
    posix_harness: PosixHarness,
    uv_version: str,
) -> None:
    posix_harness.add_client("claude")
    posix_harness.add_uv(uv_version)

    result = posix_harness.run()

    assert result.returncode == 0, result.stderr
    assert "uv-install" in posix_harness.calls()
    assert f"uv {uv_version} does not satisfy stable >={UV_MINIMUM}" in result.stdout


def test_install_sh_prioritizes_replacement_uv_over_obsolete_cargo_uv(
    posix_harness: PosixHarness,
) -> None:
    home = Path(posix_harness.env["HOME"])
    cargo_bin = home / ".cargo" / "bin"
    local_bin = home / ".local" / "bin"
    _write_executable(cargo_bin / "uv", _posix_uv_command("0.5.9"))
    local_bin.mkdir(parents=True)
    posix_harness.env["PATH"] = f"{cargo_bin}:{local_bin}:{posix_harness.env['PATH']}"

    result = posix_harness.run()

    assert result.returncode == 0, result.stderr
    assert f"Verified uv {UV_MINIMUM}." in result.stdout
    assert "uv-install" in posix_harness.calls()


@pytest.mark.parametrize("install_variable", ("UV_INSTALL_DIR", "UV_UNMANAGED_INSTALL"))
def test_install_sh_prioritizes_forced_cargo_home_uv_install_layout(
    posix_harness: PosixHarness,
    install_variable: str,
) -> None:
    home = Path(posix_harness.env["HOME"])
    cargo_home = home / ".cargo"
    cargo_bin = cargo_home / "bin"
    posix_harness.env["CARGO_HOME"] = str(cargo_home)
    posix_harness.env[install_variable] = str(cargo_home)
    posix_harness.env["PATH"] = f"{posix_harness.env['PATH']}:{cargo_bin}"
    posix_harness.add_uv("0.5.9")

    result = posix_harness.run()

    assert result.returncode == 0, result.stderr
    assert f"Verified uv {UV_MINIMUM}." in result.stdout
    assert "uv-install" in posix_harness.calls()


def test_install_sh_uv_install_dir_takes_precedence_over_unmanaged_install(
    posix_harness: PosixHarness,
) -> None:
    install_bin = posix_harness.root / "uv-install-bin"
    unmanaged_bin = posix_harness.root / "unmanaged-uv-bin"
    posix_harness.env["UV_INSTALL_DIR"] = str(install_bin)
    posix_harness.env["UV_UNMANAGED_INSTALL"] = str(unmanaged_bin)
    posix_harness.add_uv("0.5.9")

    result = posix_harness.run()

    assert result.returncode == 0, result.stderr
    assert (install_bin / "uv").is_file()
    assert not (unmanaged_bin / "uv").exists()


def test_install_sh_prioritizes_replacement_uv_from_unmanaged_install_directory(
    posix_harness: PosixHarness,
) -> None:
    unmanaged_bin = posix_harness.root / "unmanaged-uv-bin"
    posix_harness.env["UV_UNMANAGED_INSTALL"] = str(unmanaged_bin)
    posix_harness.add_uv("0.5.9")

    result = posix_harness.run()

    assert result.returncode == 0, result.stderr
    assert f"Verified uv {UV_MINIMUM}." in result.stdout
    assert "uv-install" in posix_harness.calls()


@pytest.mark.parametrize("cargo_layout", (False, True), ids=("default", "cargo-home"))
def test_install_sh_infers_home_for_replacement_uv(
    posix_harness: PosixHarness,
    cargo_layout: bool,
) -> None:
    inferred_home = Path(posix_harness.env["FAKE_INFERRED_HOME"])
    posix_harness.env.pop("HOME")
    if cargo_layout:
        posix_harness.env["UV_INSTALL_DIR"] = str(inferred_home / ".cargo")

    result = posix_harness.run_interactive("n\nn\n")

    assert result.returncode == 0, result.stderr
    relative_uv = Path(".cargo/bin/uv") if cargo_layout else Path(".local/bin/uv")
    assert (inferred_home / relative_uv).is_file()
    assert f"Verified uv {UV_MINIMUM}." in result.stdout


@pytest.mark.parametrize("version", (f"{UV_MINIMUM}-alpha.1", f"{UV_NEWER}-rc.1"))
def test_install_sh_replaces_prerelease_uv(
    posix_harness: PosixHarness,
    version: str,
) -> None:
    posix_harness.add_client("claude")
    posix_harness.add_uv(version)

    result = posix_harness.run()

    assert result.returncode == 0, result.stderr
    assert f"uv {version} does not satisfy stable >={UV_MINIMUM}" in result.stdout
    assert "uv-install" in posix_harness.calls()


@pytest.mark.parametrize(
    "failure",
    [
        "claude-download",
        "claude-install",
        "claude-verify",
        "uv-download",
        "uv-install",
        "uv-verify",
        "gr-install",
        "path-update",
        "gr-missing",
        "gr-verify",
    ],
)
def test_install_sh_stops_without_success_on_each_failure(
    posix_harness: PosixHarness,
    failure: str,
) -> None:
    result = posix_harness.run(fail_step=failure)

    assert result.returncode != 0
    assert "GravityRoute is installed and verified." not in result.stdout
    calls = posix_harness.calls()
    if failure == "path-update":
        failure_index = calls.index("uv:tool update-shell")
        assert "uv:tool dir --bin" not in calls[failure_index + 1 :]

    forbidden = {
        "claude-download": "claude-install",
        "claude-install": "claude:--version",
        "claude-verify": "uv:tool install",
        "uv-download": "uv-install",
        "uv-install": "uv:--version",
        "uv-verify": "uv:tool install",
        "gr-install": "uv:tool update-shell",
        "gr-missing": "gr-server:--version",
    }.get(failure)
    if forbidden is not None:
        assert not any(forbidden in call for call in calls)


def test_install_sh_dry_run_never_executes_commands(
    posix_harness: PosixHarness,
) -> None:
    result = posix_harness.run("--dry-run")

    assert result.returncode == 0, result.stderr
    assert posix_harness.calls() == []
    assert "Dry run complete. No changes were made." in result.stdout
    assert "GravityRoute is installed and verified." not in result.stdout


def test_install_sh_rejects_broken_existing_client_without_replacing_it(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.add_client("claude")

    result = posix_harness.run(fail_step="claude-verify")

    assert result.returncode != 0
    calls = posix_harness.calls()
    _assert_uv_ready_without_gr_install(calls)
    assert not any("claude.ai" in call for call in calls)


def test_install_sh_rejects_unparseable_existing_uv(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.add_client("claude")
    posix_harness.add_uv("not-a-version")

    result = posix_harness.run()

    assert result.returncode != 0
    assert not any("astral.sh" in call for call in posix_harness.calls())


def test_install_sh_rejects_invalid_options_before_mutation(
    posix_harness: PosixHarness,
) -> None:
    result = posix_harness.run("--voice-local")

    assert result.returncode != 0
    assert posix_harness.calls() == []


@pytest.mark.parametrize("command_name", GR_COMMANDS)
def test_install_sh_rejects_running_gr_before_mutation(
    posix_harness: PosixHarness,
    command_name: str,
) -> None:
    posix_harness.env["GR_RUNNING_COMMAND"] = command_name

    result = posix_harness.run()

    assert result.returncode != 0
    assert posix_harness.calls() == [f"download:{METADATA_URL}"]
    assert f"{command_name} (PID 4242)" in result.stderr


def test_install_sh_rechecks_for_gr_process_before_tool_replacement(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.add_client("claude")
    posix_harness.add_uv(UV_MINIMUM)
    posix_harness.env["GR_RUNNING_COMMAND"] = "gr-server"
    posix_harness.env["GR_RUNNING_PHASE"] = "late"

    result = posix_harness.run()

    assert result.returncode != 0
    assert "gr-server (PID 4242)" in result.stderr
    assert not any(
        "--refresh-package gravityroute" in call for call in posix_harness.calls()
    )


def test_install_sh_ignores_similarly_named_process(
    posix_harness: PosixHarness,
) -> None:
    posix_harness.env["GR_RUNNING_COMMAND"] = "gr-server-helper"

    result = posix_harness.run()

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("command_name", "process_args"),
    (
        ("gravityroute", "/home/user/.local/bin/gravityroute"),
        ("gr-server", "/usr/bin/python3 /home/user/.local/bin/gr-server"),
    ),
)
def test_install_sh_process_fallback_reads_full_command_line(
    posix_harness: PosixHarness,
    command_name: str,
    process_args: str,
) -> None:
    posix_harness.use_process_list_fallback(f"4242 {process_args}")

    result = posix_harness.run_functions("assert_no_gr_processes_running")

    assert result.returncode != 0
    assert posix_harness.calls() == []
    assert f"{command_name} (PID 4242)" in result.stderr


def _powershells() -> tuple[str, ...]:
    candidates = (shutil.which("pwsh"), shutil.which("powershell"))
    return tuple(dict.fromkeys(path for path in candidates if path is not None))


def test_install_ps1_gui_icon_export_completes_before_returning(
    powershell_harness: PowerShellHarness,
) -> None:
    desktop_command = powershell_harness.root / "icon-exporter.exe"
    shutil.copy2(Path(sys.executable).with_name("gr-desktop.exe"), desktop_command)
    destination = (
        powershell_harness.root / "profile with spaces" / ".gravityroute" / "app-icon.ico"
    )
    powershell_harness.env.update(
        GR_TEST_DESKTOP_COMMAND=str(desktop_command),
        GR_TEST_ICON_PATH=str(destination),
    )
    completed = powershell_harness.run_functions(
        "Export-ArDesktopIcon -DesktopCommand $env:GR_TEST_DESKTOP_COMMAND "
        "-IconPath $env:GR_TEST_ICON_PATH"
    )
    assert completed.returncode == 0, completed.stderr
    assert (
        destination.read_bytes()
        == (_repo_root() / "src/gravityroute/assets/app-icon.ico").read_bytes()
    )


def _create_windows_shortcut(
    powershell: str,
    shortcut_path: Path,
    target_path: Path,
) -> None:
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ | {
        "GR_TEST_SHORTCUT": str(shortcut_path),
        "GR_TEST_TARGET": str(target_path),
    }
    subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-Command",
            (
                "$shell = New-Object -ComObject WScript.Shell; "
                "$shortcut = $shell.CreateShortcut($env:GR_TEST_SHORTCUT); "
                "$shortcut.TargetPath = $env:GR_TEST_TARGET; "
                "$shortcut.Save()"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


def _windows_shortcut_icon(
    powershell: str,
    shortcut_path: Path,
    env: dict[str, str],
) -> str:
    process_env = env | {"GR_TEST_SHORTCUT": str(shortcut_path)}
    completed = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-Command",
            (
                "$shell = New-Object -ComObject WScript.Shell; "
                "$shortcut = $shell.CreateShortcut($env:GR_TEST_SHORTCUT); "
                "[Console]::Out.Write($shortcut.IconLocation)"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
        env=process_env,
    )
    return completed.stdout


def _batch_client(name: str, *, version_output: str | None = None) -> str:
    if version_output is None:
        version_output = f"{name} 1.0.0"
    return f"""@echo off
echo {name}:%*>>"%CALL_LOG%"
if "{name}"=="headroom" if "%FAIL_STEP%"=="headroom-check" exit /b 79
if "{name}"=="headroom" if "%FAIL_STEP%"=="headroom-configure" if "%4"=="claude" exit /b 80
if "%FAIL_STEP%"=="{name}-verify" exit /b 51
if "%1"=="--version" echo {version_output}
exit /b 0
"""


def _batch_uv(version: str) -> str:
    return rf"""@echo off
set "UV_BIN_DIR=%FAKE_TOOL_BIN%"
if defined UV_TOOL_BIN_DIR set "UV_BIN_DIR=%UV_TOOL_BIN_DIR%"
echo uv:%*>>"%CALL_LOG%"
if "%1"=="--version" goto version
if "%1"=="tool" if "%2"=="install" goto install
if "%1"=="tool" if "%2"=="update-shell" goto update_shell
if "%1"=="tool" if "%2"=="dir" if "%3"=="--bin" goto tool_bin
exit /b 59
:version
if "%GR_RUNNING_PHASE%"=="late" type nul > "%GR_PROCESS_MARKER%"
if "%FAIL_STEP%"=="uv-verify" exit /b 52
echo uv {version}
exit /b 0
:install
if "%5"=="headroom-ai[mcp]==0.40.0" goto install_headroom
if "%5"=="headroom-ai[mcp]" goto install_headroom
if "%FAIL_STEP%"=="gr-install" exit /b 53
if not exist "%UV_BIN_DIR%" mkdir "%UV_BIN_DIR%"
copy /y "%FAKE_FIXTURES%\gr-command.cmd" "%UV_BIN_DIR%\gr-server.cmd" >nul
copy /y "%FAKE_FIXTURES%\gr-command.cmd" "%UV_BIN_DIR%\gr-desktop.cmd" >nul
copy /y "%FAKE_FIXTURES%\gr-command.cmd" "%UV_BIN_DIR%\gr-doctor.cmd" >nul
copy /y "%FAKE_FIXTURES%\gr-command.cmd" "%UV_BIN_DIR%\gr-update.cmd" >nul
if not "%FAIL_STEP%"=="gr-missing" copy /y "%FAKE_FIXTURES%\gr-command.cmd" "%UV_BIN_DIR%\gr-claude.cmd" >nul
exit /b 0
:install_headroom
if "%FAIL_STEP%"=="headroom-install" exit /b 78
if not exist "%UV_BIN_DIR%" mkdir "%UV_BIN_DIR%"
copy /y "%FAKE_FIXTURES%\headroom-command.cmd" "%UV_BIN_DIR%\headroom.cmd" >nul
exit /b 0
:update_shell
if "%FAIL_STEP%"=="path-update" exit /b 54
exit /b 0
:tool_bin
echo %UV_BIN_DIR%
exit /b 0
"""


def _batch_rtk() -> str:
    return r"""@echo off
>>"%CALL_LOG%" echo rtk:%*:telemetry=%RTK_TELEMETRY_DISABLED%
if "%*"=="init --global --auto-patch" if defined CLAUDE_CONFIG_DIR if not exist "%CLAUDE_CONFIG_DIR%" exit /b 77
if "%*"=="init --global --auto-patch" if not defined CLAUDE_CONFIG_DIR if not exist "%USERPROFILE%\.claude" exit /b 77
if "%FAIL_STEP%"=="rtk-verify" if "%1"=="--version" exit /b 72
if "%FAIL_STEP%"=="rtk-verify" if "%1"=="gain" exit /b 72
if "%FAIL_STEP%"=="rtk-init-claude" if "%*"=="init --global --auto-patch" exit /b 73
if "%1"=="--version" echo rtk 0.44.2
exit /b 0
"""


@dataclass
class PowerShellHarness:
    root: Path
    bin_dir: Path
    fixtures: Path
    tool_bin: Path
    log: Path
    env: dict[str, str]
    powershell: str
    wrapper: Path

    def add_client(self, name: str) -> None:
        _write_executable(self.bin_dir / f"{name}.cmd", _batch_client(name))

    def add_installed_clients(self, *, except_for: tuple[str, ...] = ()) -> None:
        for name in CODING_AGENTS:
            if name not in except_for:
                self.add_client(name)

    def add_uv(self, version: str) -> None:
        _write_executable(self.bin_dir / "uv.cmd", _batch_uv(version))

    def add_rtk(self) -> None:
        _write_executable(self.bin_dir / "rtk.cmd", _batch_rtk())

    def add_unrelated_rtk(self) -> None:
        _write_executable(
            self.bin_dir / "rtk.cmd",
            r"""@echo off
echo unrelated-rtk:%*>>"%CALL_LOG%"
if "%1"=="--version" (
    echo rtk 1.0.0
    exit /b 0
)
exit /b 76
""",
        )

    def run(self, *args: str, fail_step: str = "") -> subprocess.CompletedProcess[str]:
        env = self.env | {"FAIL_STEP": fail_step}
        return subprocess.run(
            [
                self.powershell,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(self.wrapper),
                *args,
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )

    def run_functions(
        self, body: str, *args: str, fail_step: str = ""
    ) -> subprocess.CompletedProcess[str]:
        """Exercise real installer functions without running the full workflow."""
        scenario = self.root / "scenario.ps1"
        scenario.write_text(
            f'$PythonRequest = "cpython-{PYTHON_VERSION}-windows-x86_64-none"\n'
            f'$MinUvVersion = "{UV_MINIMUM}"\n'
            + body
            + '\nWrite-Output "Installer scenario completed."\n',
            encoding="utf-8",
        )
        self.env["GR_INSTALLER_SCENARIO"] = str(scenario)
        try:
            return self.run(*args, fail_step=fail_step)
        finally:
            self.env["GR_INSTALLER_SCENARIO"] = ""

    def run_interactive(
        self, answers: list[str], *args: str, fail_step: str = ""
    ) -> subprocess.CompletedProcess[str]:
        self.env["GR_INSTALLER_ANSWERS"] = json.dumps({"answers": answers})
        return self.run(*args, fail_step=fail_step)

    def calls(self) -> list[str]:
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()


def _powershell_id(path: str | None) -> str:
    return Path(path).name if path is not None else "unavailable"


@pytest.fixture(
    params=_powershells() or (None,),
    ids=_powershell_id,
)
def powershell_harness(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    powershell_module_paths: dict[str, str],
) -> PowerShellHarness:
    powershell: object = getattr(request, "param", None)
    if not isinstance(powershell, str):
        pytest.skip("PowerShell is unavailable")
    if os.name != "nt":
        pytest.skip("PowerShell installer scenarios run on Windows hosts")

    bin_dir = tmp_path / "bin"
    fixtures = tmp_path / "fixtures"
    tool_bin = tmp_path / "tool-bin"
    home = tmp_path / "home"
    local_app_data = tmp_path / "local-app-data"
    app_data = tmp_path / "app-data"
    log = tmp_path / "calls.log"
    for path in (bin_dir, fixtures, tool_bin, home, local_app_data, app_data):
        path.mkdir(parents=True)
    (fixtures / "pyproject.toml").write_text(
        (_repo_root() / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    (fixtures / "claude-command.cmd").write_text(
        _batch_client("claude"), encoding="utf-8"
    )
    (fixtures / "rtk-command.cmd").write_text(_batch_rtk(), encoding="utf-8")
    (fixtures / "uv-command.cmd").write_text(_batch_uv(UV_MINIMUM), encoding="utf-8")
    (fixtures / "headroom-command.cmd").write_text(
        _batch_client("headroom"), encoding="utf-8"
    )
    (fixtures / "gr-command.cmd").write_text(
        """@echo off
for %%I in ("%~f0") do set "GR_NAME=%%~nI"
echo %GR_NAME%:%*>>"%CALL_LOG%"
if "%FAIL_STEP%"=="gr-verify" exit /b 55
if "%GR_NAME%"=="gr-desktop" if "%1"=="--export-icon" if "%FAIL_STEP%"=="desktop-icon-export" exit /b 56
if "%GR_NAME%"=="gr-desktop" if "%1"=="--export-icon" (
    if not exist "%~dp2" mkdir "%~dp2"
    echo fake icon>"%~2"
)
if "%GR_NAME%"=="gr-server" if "%1"=="--version" echo gravityroute 3.5.18
exit /b 0
""",
        encoding="utf-8",
    )
    (fixtures / "claude-installer.ps1").write_text(
        r"""if ($env:FAIL_STEP -eq "claude-install") { exit 61 }
$bin = Join-Path $env:USERPROFILE ".local\bin"
New-Item -ItemType Directory -Force -Path $bin | Out-Null
Copy-Item (Join-Path $env:FAKE_FIXTURES "claude-command.cmd") (Join-Path $bin "claude.cmd") -Force
Add-Content -LiteralPath $env:CALL_LOG -Value "claude-install"
""",
        encoding="utf-8",
    )
    (fixtures / "uv-installer.ps1").write_text(
        r"""if ($env:FAIL_STEP -eq "uv-install") { exit 63 }
$forceInstallDir = if ($env:UV_INSTALL_DIR) {
    $env:UV_INSTALL_DIR
}
elseif ($env:UV_UNMANAGED_INSTALL) {
    $env:UV_UNMANAGED_INSTALL
}
else {
    $null
}
$bin = if ($forceInstallDir) {
    if ($forceInstallDir -eq $(if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE ".cargo" })) {
        Join-Path $forceInstallDir "bin"
    }
    else {
        $forceInstallDir
    }
}
elseif ($env:XDG_BIN_HOME) {
    $env:XDG_BIN_HOME
}
elseif ($env:XDG_DATA_HOME) {
    Join-Path $env:XDG_DATA_HOME "..\bin"
}
else {
    Join-Path $env:USERPROFILE ".local\bin"
}
if ($env:GR_FAKE_LOG_LAUNCH) {
    Add-Content -LiteralPath $env:CALL_LOG -Value "launched:$([Environment]::CommandLine)"
}
New-Item -ItemType Directory -Force -Path $bin | Out-Null
Copy-Item (Join-Path $env:FAKE_FIXTURES "uv-command.cmd") (Join-Path $bin "uv.cmd") -Force
Add-Content -LiteralPath $env:CALL_LOG -Value "uv-install"
""",
        encoding="utf-8",
    )
    (fixtures / "child-irm.ps1").write_text(
        r"""function Invoke-FakeVendorDownload {
    [CmdletBinding()]
    param([Parameter(Position = 0)] [string] $Uri)
    Add-Content -LiteralPath $env:CALL_LOG -Value "download:$Uri"
    $installers = [ordered] @{
        "claude.ai" = "claude"
        "astral.sh" = "uv"
    }
    foreach ($installer in $installers.GetEnumerator()) {
        if ($Uri.Contains($installer.Key)) {
            if ($env:FAIL_STEP -eq "$($installer.Value)-download") {
                # Fail like irm does: the statement errors, the script continues.
                $PSCmdlet.ThrowTerminatingError([Management.Automation.ErrorRecord]::new(
                    [Exception]::new("simulated download failure"), "SimulatedDownloadFailure", "ConnectionError", $Uri
                ))
            }
            return [IO.File]::ReadAllText((Join-Path $env:FAKE_FIXTURES "$($installer.Value)-installer.ps1"))
        }
    }
    throw "unexpected installer URL: $Uri"
}
""",
        encoding="utf-8",
    )
    rtk_archive = fixtures / "rtk-x86_64-pc-windows-msvc.zip"
    with zipfile.ZipFile(rtk_archive, "w") as archive:
        archive.writestr("rtk.exe", b"fake RTK executable")
    wrapper = tmp_path / "run-installer.ps1"
    wrapper.write_text(
        """Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
function Invoke-RestMethod {
    [CmdletBinding()]
    param([string] $Uri, [string] $OutFile, [int] $TimeoutSec, [int] $MaximumRedirection)
    Add-Content -LiteralPath $env:CALL_LOG -Value "download:$Uri"
    if ($Uri -eq "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v$env:GR_INSTALL_VERSION/pyproject.toml") {
        if ($env:FAIL_STEP -eq "toolchain-download") { throw "simulated metadata failure" }
        return [IO.File]::ReadAllText((Join-Path $env:FAKE_FIXTURES "pyproject.toml"))
    }
    if ($env:FAIL_STEP -eq "rtk-download" -and $Uri.Contains("rtk-ai/rtk")) {
        throw "simulated download failure"
    }
    if ($Uri.EndsWith("rtk-x86_64-pc-windows-msvc.zip")) {
        $source = Join-Path $env:FAKE_FIXTURES "rtk-x86_64-pc-windows-msvc.zip"
    }
    else {
        throw "unexpected installer URL: $Uri"
    }
    Copy-Item -LiteralPath $source -Destination $OutFile -Force
}
function Get-Process {
    [CmdletBinding()]
    param([string[]] $Name)

    if ([string]::IsNullOrWhiteSpace($env:GR_RUNNING_COMMAND)) {
        return
    }
    if (
        $env:GR_RUNNING_PHASE -ne "early" -and
        -not (Test-Path -LiteralPath $env:GR_PROCESS_MARKER)
    ) {
        return
    }
    foreach ($requestedName in $Name) {
        if ($requestedName -eq $env:GR_RUNNING_COMMAND) {
            [pscustomobject] @{ Id = 4242; ProcessName = $requestedName }
        }
    }
}
$installerSource = [IO.File]::ReadAllText($env:GR_INSTALLER)
if ($env:GR_INSTALLER_ANSWERS) {
    $script:InstallerAnswers = (ConvertFrom-Json $env:GR_INSTALLER_ANSWERS).answers
    $script:InstallerAnswerIndex = 0
    function Read-Host {
        param([string] $Prompt)
        Write-Host $Prompt
        if ($script:InstallerAnswerIndex -ge $script:InstallerAnswers.Count) {
            throw "Unexpected extra installer question: $Prompt"
        }
        $answer = $script:InstallerAnswers[$script:InstallerAnswerIndex]
        $script:InstallerAnswerIndex += 1
        return $answer
    }
    $installerSource = $installerSource.Replace(
        'return (-not [Console]::IsInputRedirected) -and (-not [Console]::IsOutputRedirected)',
        'return $true'
    )
    $installerSource = $installerSource.Replace(
        '    Write-Step "Choosing installer options"',
        @'
    $selectionPathBefore = $env:Path
    Write-Step "Choosing installer options"
'@
    ).Replace(
        '    Select-InstallerOptions',
        @'
    Select-InstallerOptions
    if ($env:Path -cne $selectionPathBefore) { throw "Selection changed PATH" }
'@
    )
}
if ($env:GR_INSTALLER_SCENARIO) {
    $tokens = $null
    $parseErrors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput(
        $installerSource, [ref] $tokens, [ref] $parseErrors
    )
    if ($parseErrors.Count) { throw "Invalid installer source: $parseErrors" }
    $definitions = @($ast.EndBlock.Statements | Where-Object {
        $_ -is [System.Management.Automation.Language.FunctionDefinitionAst]
    })
    if (-not $definitions.Count) { throw "Installer function definitions missing" }
    $installerSource = $installerSource.Substring(0, $definitions[-1].Extent.EndOffset) +
        [Environment]::NewLine + [IO.File]::ReadAllText($env:GR_INSTALLER_SCENARIO)
}
# The child calls a command only the fake defines: if the fake fails to load, nothing is downloaded.
$vendorDownload = 'irm $(Format-Argument $Url)'
$vendorChild = '"-Command", $command)'
foreach ($seam in $vendorDownload, $vendorChild) {
    if ([regex]::Matches($installerSource, [regex]::Escape($seam)).Count -ne 1) { throw "Vendor installer seam not found once: $seam" }
}
$installerSource = $installerSource.Replace(
    $vendorDownload, 'Invoke-FakeVendorDownload $(Format-Argument $Url)'
).Replace(
    $vendorChild,
    '"-Command", (". ([scriptblock]::Create([IO.File]::ReadAllText((Join-Path `$env:FAKE_FIXTURES ''child-irm.ps1'')))); " + $command))'
)
$installer = [scriptblock]::Create($installerSource)
& $installer @args
""",
        encoding="utf-8",
    )

    system_root = os.environ["SYSTEMROOT"]
    env = os.environ.copy()
    env.update(
        {
            "PATH": os.pathsep.join(
                [str(bin_dir), str(Path(system_root) / "System32"), system_root]
            ),
            "PATHEXT": ".COM;.EXE;.BAT;.CMD",
            "PSMODULEPATH": powershell_module_paths[powershell],
            "USERPROFILE": str(home),
            "LOCALAPPDATA": str(local_app_data),
            "APPDATA": str(app_data),
            "CALL_LOG": str(log),
            "CLAUDE_CONFIG_DIR": "",
            "FAKE_FIXTURES": str(fixtures),
            "GR_INSTALL_VERSION": RELEASE_VERSION,
            "_GR_INSTALLER_RELEASE": RELEASE_VERSION,
            "FAKE_TOOL_BIN": str(tool_bin),
            "GR_INSTALLER": str(_repo_root() / "scripts" / "install.ps1"),
            "GR_PROCESS_MARKER": str(tmp_path / "gr-process-ready"),
            "GR_RUNNING_COMMAND": "",
            "GR_RUNNING_PHASE": "early",
            "PROCESSOR_ARCHITECTURE": "AMD64",
            "PROCESSOR_ARCHITEW6432": "",
            "FAIL_STEP": "",
            "GR_INSTALLER_ANSWERS": "",
            "GR_INSTALLER_SCENARIO": "",
        }
    )
    env.pop("XDG_BIN_HOME", None)
    env.pop("XDG_DATA_HOME", None)
    env.pop("UV_INSTALL_DIR", None)
    env.pop("UV_UNMANAGED_INSTALL", None)
    env.pop("UV_TOOL_BIN_DIR", None)
    env.pop("CARGO_HOME", None)
    return PowerShellHarness(
        tmp_path, bin_dir, fixtures, tool_bin, log, env, powershell, wrapper
    )


class TestPowerShellModuleIsolation:
    @pytest.fixture(autouse=True)
    def unrelated_host_module(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        modules = tmp_path / "host-modules"
        module = modules / "ArUnrelated"
        module.mkdir(parents=True)
        (module / "ArUnrelated.psd1").write_text(
            "@{RootModule='ArUnrelated.psm1'; ModuleVersion='1.0.0'; "
            "FunctionsToExport=@('Get-ArUnrelatedProbe')}",
            encoding="utf-8",
        )
        (module / "ArUnrelated.psm1").write_text(
            "Add-Content -LiteralPath $env:CALL_LOG -Value 'unrelated-module-import'\n"
            "function Get-ArUnrelatedProbe { 'unrelated' }\n"
            "Export-ModuleMember -Function Get-ArUnrelatedProbe\n",
            encoding="utf-8",
        )
        monkeypatch.setenv(
            "PSMODULEPATH",
            str(modules) + os.pathsep + os.environ.get("PSMODULEPATH", ""),
        )

    def test_missing_commands_do_not_load_host_modules(
        self, powershell_harness: PowerShellHarness
    ):
        result = powershell_harness.run_functions(
            """$null = Get-ApplicationCommand 'ArUnrelatedProbe'
$child = Get-PowerShellExecutable
& $child -NoProfile -Command 'Get-Command ArUnrelatedProbe -CommandType Application -ErrorAction SilentlyContinue; Get-Item -LiteralPath $env:FAKE_FIXTURES | Out-Null; exit 0'
if ($LASTEXITCODE -ne 0) { throw 'Child command lookup failed' }
"""
        )
        assert result.returncode == 0, result.stderr
        assert "unrelated-module-import" not in powershell_harness.calls()


def test_install_ps1_vendor_installers_load_windows_powershell_modules_under_pwsh(
    powershell_harness: PowerShellHarness,
) -> None:
    # gr-update.cmd starts Windows PowerShell, which inherits pwsh's module path
    # when run from a PowerShell 7 terminal.
    if Path(powershell_harness.powershell).stem.lower() != "powershell":
        pytest.skip("Only Windows PowerShell inherits pwsh module paths")
    pwsh = shutil.which("pwsh")
    if pwsh is None:
        pytest.skip("PowerShell 7 is unavailable")
    pshome = subprocess.run(
        [pwsh, "-NoProfile", "-NonInteractive", "-Command", "$PSHOME"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()
    powershell_harness.env["PSMODULEPATH"] = os.pathsep.join(
        [str(Path(pshome) / "Modules"), powershell_harness.env["PSMODULEPATH"]]
    )
    (powershell_harness.fixtures / "claude-installer.ps1").write_text(
        "$ErrorActionPreference = 'Stop'\n"
        "$null = Get-ExecutionPolicy\n"
        "$null = Get-FileHash -LiteralPath $env:CALL_LOG -Algorithm SHA256\n"
        "Add-Content -LiteralPath $env:CALL_LOG -Value 'claude-install:modules'\n",
        encoding="utf-8",
    )

    result = powershell_harness.run_functions(
        "Invoke-DownloadedPowerShellInstaller -Url $ClaudeInstallUrl -Name 'Claude Code'"
    )

    assert result.returncode == 0, result.stderr
    assert "claude-install:modules" in powershell_harness.calls()


def test_install_ps1_verifies_new_gr_after_custom_tool_discovery(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_uv(UV_MINIMUM)
    powershell_harness.env["UV_TOOL_BIN_DIR"] = str(powershell_harness.tool_bin)
    _write_executable(
        powershell_harness.bin_dir / "gr-server.cmd", _batch_client("stale-ar")
    )

    result = powershell_harness.run_interactive(["n", "n"])

    assert result.returncode == 0, result.stdout + result.stderr
    calls = powershell_harness.calls()
    assert "gr-server:--version" in calls
    assert not any(call.startswith("stale-ar:") for call in calls)


def test_install_ps1_interactive_dry_run_does_not_execute_probes(
    powershell_harness: PowerShellHarness,
) -> None:
    for command in CODING_AGENTS:
        powershell_harness.add_client(command)

    result = powershell_harness.run_interactive(["n"], "-DryRun")

    assert result.returncode == 0, result.stderr
    assert "for ar-" not in result.stdout
    assert powershell_harness.calls() == []


def test_install_ps1_fresh_install_is_verified(
    powershell_harness: PowerShellHarness,
) -> None:
    result = powershell_harness.run()

    assert result.returncode == 0, result.stderr
    assert "GravityRoute is installed and verified." in result.stdout
    assert "Run Claude Code with: gr-claude" in result.stdout
    calls = powershell_harness.calls()
    assert calls.index("uv-install") < calls.index("uv:--version")
    assert calls.index("uv:--version") < calls.index("claude-install")
    assert calls.index("claude-install") < calls.index("claude:--version")
    assert any(
        call.startswith(
            "uv:tool install --refresh-package gravityroute "
            f"--python cpython-{PYTHON_VERSION}-windows-x86_64-none "
            "gravityroute"
        )
        for call in calls
    )
    assert not any(call.startswith("git:") for call in calls)
    assert calls[-4:-1] == [
        "uv:tool update-shell",
        "uv:tool dir --bin",
        "gr-server:--version",
    ]
    home = Path(powershell_harness.env["USERPROFILE"])
    app_data = Path(powershell_harness.env["APPDATA"])
    icon = home / ".gravityroute" / "app-icon.ico"
    assert icon.read_text(encoding="utf-8").strip() == "fake icon"
    assert calls[-1] == f'gr-desktop:--export-icon "{icon}"'
    desktop_shortcut = home / "Desktop" / "GravityRoute.lnk"
    assert desktop_shortcut.is_file()
    assert (
        _windows_shortcut_icon(
            powershell_harness.powershell,
            desktop_shortcut,
            powershell_harness.env,
        )
        == f"{icon},0"
    )
    assert (
        app_data
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "GravityRoute.lnk"
    ).is_file()


@pytest.mark.parametrize(
    ("answers", "installs_claude"), [(["", "n"], True), (["n", "n"], False)]
)
def test_install_ps1_asks_whether_to_install_missing_claude(
    powershell_harness: PowerShellHarness, answers: list[str], installs_claude: bool
) -> None:
    result = powershell_harness.run_interactive(answers)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Install Claude Code for gr-claude? [Y/n]" in result.stdout
    assert "Enable RTK + Headroom token optimization for Claude Code?" in result.stdout
    calls = powershell_harness.calls()
    assert ("claude-install" in calls) is installs_claude
    assert ("Run Claude Code with: gr-claude" in result.stdout) is installs_claude
    if not installs_claude:
        assert "Skipping Claude Code" in result.stdout
    assert "gr-server:--version" in calls


@pytest.mark.parametrize("rtk", (False, True, None))
def test_install_ps1_verifies_installed_claude_without_asking(
    powershell_harness: PowerShellHarness, rtk: bool | None
) -> None:
    if rtk is not None:
        powershell_harness.add_rtk()
    powershell_harness.add_client("claude")
    powershell_harness.add_uv(UV_MINIMUM)

    result = powershell_harness.run_interactive(
        [] if rtk else ["n"], *(("-RtkHeadroom",) if rtk else ())
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Claude Code already installed; will verify." in result.stdout
    assert "Install Claude Code for gr-claude?" not in result.stdout
    calls = powershell_harness.calls()
    assert "claude:--version" in calls
    assert "claude-install" not in calls
    assert ("rtk:init --global --auto-patch:telemetry=1" in calls) is (rtk is True)


def test_install_ps1_prepares_custom_claude_config_directory_for_rtk(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_uv(UV_MINIMUM)
    powershell_harness.add_rtk()
    custom_config = powershell_harness.root / "custom-claude"
    powershell_harness.env["CLAUDE_CONFIG_DIR"] = str(custom_config)

    result = powershell_harness.run_functions(
        "Add-KnownBinDirectories\nEnsure-Uv\nEnsure-RtkClaudeConfigDirectory",
        "-RtkHeadroom",
    )

    assert result.returncode == 0, result.stderr
    assert custom_config.is_dir()
    assert not (Path(powershell_harness.env["USERPROFILE"]) / ".claude").exists()


def test_install_ps1_rejects_conflicting_rtk_command(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_uv(UV_MINIMUM)
    powershell_harness.add_unrelated_rtk()

    result = powershell_harness.run_functions(
        "Add-KnownBinDirectories\nEnsure-Uv\nEnsure-Rtk", "-RtkHeadroom"
    )

    assert result.returncode != 0
    assert "not a compatible Rust Token Killer installation" in result.stderr
    assert not any("rtk-ai/rtk" in call for call in powershell_harness.calls())
    _assert_uv_ready_without_gr_install(powershell_harness.calls())


def test_install_ps1_rtk_dry_run_prints_install_and_agent_setup(
    powershell_harness: PowerShellHarness,
) -> None:
    result = powershell_harness.run("-RtkHeadroom", "-DryRun")

    assert result.returncode == 0, result.stderr
    assert powershell_harness.calls() == []
    assert "releases/download/v0.44.2/rtk-x86_64-pc-windows-msvc.zip" in result.stdout
    assert "RTK_TELEMETRY_DISABLED=1 rtk init --global --auto-patch" in result.stdout
    assert "--codex" not in result.stdout


@pytest.mark.parametrize("valid_checksum", [True, False])
def test_install_ps1_installs_only_checksum_verified_rtk_archive(
    powershell_harness: PowerShellHarness,
    valid_checksum: bool,
) -> None:
    tmp_path = powershell_harness.root
    asset_name = "rtk-x86_64-pc-windows-msvc.zip"
    archive_path = tmp_path / asset_name
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("rtk.exe", b"verified RTK executable")
    checksum = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if not valid_checksum:
        checksum = "0" * 64

    script = f"""Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$DryRun = $false
$RtkReleaseBaseUrl = "https://example.test/releases/download/v0.44.2"
$RtkWindowsAssetName = "{asset_name}"
$RtkWindowsAssetSha256 = "{checksum}"
function Invoke-RestMethod {{
    [CmdletBinding()]
    param([string] $Uri, [string] $OutFile, [int] $TimeoutSec, [int] $MaximumRedirection)
    Copy-Item -LiteralPath $env:RTK_TEST_ARCHIVE -Destination $OutFile
}}
Install-Rtk
"""
    home = Path(powershell_harness.env["USERPROFILE"])
    powershell_harness.env["RTK_TEST_ARCHIVE"] = str(archive_path)
    result = powershell_harness.run_functions(script)

    installed = home / ".local" / "bin" / "rtk.exe"
    if valid_checksum:
        assert result.returncode == 0, result.stderr
        assert installed.read_bytes() == b"verified RTK executable"
    else:
        assert result.returncode != 0
        assert "checksum verification failed" in result.stderr
        assert not installed.exists()


def test_install_ps1_stops_if_windows_icon_export_fails(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_installed_clients()
    powershell_harness.add_uv(UV_MINIMUM)
    result = powershell_harness.run(fail_step="desktop-icon-export")

    assert result.returncode != 0
    assert "Command failed with exit code 56" in result.stderr
    assert "GravityRoute is installed and verified." in result.stdout
    assert "start the proxy with: gr-server" in result.stdout
    assert "Open the GravityRoute desktop shortcut" not in result.stdout
    home = Path(powershell_harness.env["USERPROFILE"])
    assert not (home / "Desktop" / "GravityRoute.lnk").exists()


def test_install_ps1_preserves_unowned_desktop_shortcut(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_uv(UV_MINIMUM)
    desktop_shortcut = (
        Path(powershell_harness.env["USERPROFILE"]) / "Desktop" / "GravityRoute.lnk"
    )
    unrelated_target = powershell_harness.root / "unrelated.cmd"
    unrelated_target.write_text("@echo off\n", encoding="utf-8")
    _create_windows_shortcut(
        powershell_harness.powershell,
        desktop_shortcut,
        unrelated_target,
    )
    original_shortcut = desktop_shortcut.read_bytes()

    result = powershell_harness.run_functions(
        "Add-KnownBinDirectories\nEnsure-Uv\nInstall-FreeClaudeCode\nConfigure-AndConfirmFreeClaudeCode\nShow-InstallerNextSteps"
    )

    assert result.returncode == 0, result.stderr
    assert "not managed by GravityRoute" in result.stdout
    assert desktop_shortcut.read_bytes() == original_shortcut
    assert "Open the GravityRoute desktop shortcut" not in result.stdout
    assert "start the proxy with: gr-server" in result.stdout


@pytest.mark.parametrize("uv_version", (UV_MINIMUM, f"{UV_MINIMUM}+build.1", UV_NEWER))
def test_install_ps1_preserves_valid_existing_tools(
    powershell_harness: PowerShellHarness,
    uv_version: str,
) -> None:
    powershell_harness.add_client("claude")
    powershell_harness.add_uv(uv_version)

    result = powershell_harness.run()

    assert result.returncode == 0, result.stderr
    download_calls = [
        call for call in powershell_harness.calls() if call.startswith("download:")
    ]
    assert download_calls == [f"download:{METADATA_URL}"]
    assert "leaving it unchanged" in result.stdout


@pytest.mark.parametrize(
    "uv_version",
    ("0.5.9", "0.11.16", "0.12.9", "0.12.12", "0.12.13", "0.13.3", "0.13.4"),
)
def test_install_ps1_replaces_obsolete_uv(
    powershell_harness: PowerShellHarness,
    uv_version: str,
) -> None:
    powershell_harness.add_client("claude")
    powershell_harness.add_uv(uv_version)

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode == 0, result.stderr
    assert powershell_harness.calls() == [
        "uv:--version",
        "download:https://astral.sh/uv/install.ps1",
        "uv-install",
        "uv:--version",
    ]
    assert f"uv {uv_version} does not satisfy stable >={UV_MINIMUM}" in result.stdout


def test_install_ps1_runs_uv_installer_with_policy_bypass(
    powershell_harness: PowerShellHarness,
) -> None:
    # Astral's installer refuses to run under a Restricted execution policy; only
    # this vendor gets a Bypass so a default Windows client can still upgrade uv.
    powershell_harness.env["GR_FAKE_LOG_LAUNCH"] = "1"
    powershell_harness.add_uv("0.12.12")

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode == 0, result.stderr
    launched = next(
        call for call in powershell_harness.calls() if call.startswith("launched:")
    )
    assert "-ExecutionPolicy Bypass" in launched


def test_install_ps1_prioritizes_replacement_uv_from_custom_install_directory(
    powershell_harness: PowerShellHarness,
) -> None:
    custom_install_dir = powershell_harness.root / "custom-uv-bin"
    powershell_harness.env["UV_INSTALL_DIR"] = str(custom_install_dir)
    powershell_harness.add_uv("0.5.9")

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode == 0, result.stderr
    assert f"Verified uv {UV_MINIMUM}." in result.stdout
    assert "uv-install" in powershell_harness.calls()


@pytest.mark.parametrize("install_variable", ("UV_INSTALL_DIR", "UV_UNMANAGED_INSTALL"))
def test_install_ps1_prioritizes_forced_cargo_home_uv_install_layout(
    powershell_harness: PowerShellHarness,
    install_variable: str,
) -> None:
    cargo_home = Path(powershell_harness.env["USERPROFILE"]) / ".cargo"
    cargo_bin = cargo_home / "bin"
    powershell_harness.env["CARGO_HOME"] = str(cargo_home)
    powershell_harness.env[install_variable] = str(cargo_home)
    powershell_harness.env["PATH"] = (
        f"{powershell_harness.env['PATH']}{os.pathsep}{cargo_bin}"
    )
    powershell_harness.add_uv("0.5.9")

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode == 0, result.stderr
    assert f"Verified uv {UV_MINIMUM}." in result.stdout
    assert "uv-install" in powershell_harness.calls()


def test_install_ps1_uv_install_dir_takes_precedence_over_unmanaged_install(
    powershell_harness: PowerShellHarness,
) -> None:
    install_bin = powershell_harness.root / "uv-install-bin"
    unmanaged_bin = powershell_harness.root / "unmanaged-uv-bin"
    powershell_harness.env["UV_INSTALL_DIR"] = str(install_bin)
    powershell_harness.env["UV_UNMANAGED_INSTALL"] = str(unmanaged_bin)
    powershell_harness.add_uv("0.5.9")

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode == 0, result.stderr
    assert (install_bin / "uv.cmd").is_file()
    assert not (unmanaged_bin / "uv.cmd").exists()


def test_install_ps1_prioritizes_replacement_uv_from_unmanaged_install_directory(
    powershell_harness: PowerShellHarness,
) -> None:
    unmanaged_bin = powershell_harness.root / "unmanaged-uv-bin"
    powershell_harness.env["UV_UNMANAGED_INSTALL"] = str(unmanaged_bin)
    powershell_harness.add_uv("0.5.9")

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode == 0, result.stderr
    assert f"Verified uv {UV_MINIMUM}." in result.stdout
    assert "uv-install" in powershell_harness.calls()


@pytest.mark.parametrize("version", (f"{UV_MINIMUM}-alpha.1", f"{UV_NEWER}-rc.1"))
def test_install_ps1_replaces_prerelease_uv(
    powershell_harness: PowerShellHarness,
    version: str,
) -> None:
    powershell_harness.add_client("claude")
    powershell_harness.add_uv(version)

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode == 0, result.stderr
    assert f"uv {version} does not satisfy stable >={UV_MINIMUM}" in result.stdout
    assert "uv-install" in powershell_harness.calls()


@pytest.mark.parametrize(
    "failure",
    [
        "claude-download",
        "claude-install",
        "claude-verify",
        "uv-download",
        "uv-install",
        "uv-verify",
        "gr-install",
        "path-update",
        "gr-missing",
        "gr-verify",
    ],
)
def test_install_ps1_stops_without_success_on_each_failure(
    powershell_harness: PowerShellHarness,
    failure: str,
) -> None:
    if failure in {"gr-install", "path-update", "gr-missing", "gr-verify"}:
        powershell_harness.add_installed_clients()
        powershell_harness.add_uv(UV_MINIMUM)
    # Full workflows cover each phase's abort; component cases cover its details.
    if failure in {
        "uv-install",
        "claude-verify",
        "gr-install",
        "path-update",
        "gr-missing",
        "gr-verify",
    }:
        result = powershell_harness.run(fail_step=failure)
    else:
        component = {
            "uv": "Ensure-Uv",
            "claude": "Ensure-ClaudeCode",
        }[failure.split("-", 1)[0]]
        setup = "Add-KnownBinDirectories\n"
        if component != "Ensure-Uv":
            powershell_harness.add_uv(UV_MINIMUM)
            setup += "Ensure-Uv\n"
        result = powershell_harness.run_functions(setup + component, fail_step=failure)
        assert "Installer scenario completed." not in result.stdout

    assert result.returncode != 0
    assert "GravityRoute is installed and verified." not in result.stdout
    calls = powershell_harness.calls()
    if failure == "path-update":
        failure_index = calls.index("uv:tool update-shell")
        assert "uv:tool dir --bin" not in calls[failure_index + 1 :]

    forbidden = {
        "claude-download": "claude-install",
        "claude-install": "claude:--version",
        "claude-verify": "uv:tool install",
        "uv-download": "uv-install",
        "uv-install": "uv:--version",
        "uv-verify": "uv:tool install",
        "gr-install": "uv:tool update-shell",
        "gr-missing": "gr-server:--version",
    }.get(failure)
    if forbidden is not None:
        assert not any(forbidden in call for call in calls)


def test_install_ps1_dry_run_never_executes_commands(
    powershell_harness: PowerShellHarness,
) -> None:
    result = powershell_harness.run("-DryRun")

    assert result.returncode == 0, result.stderr
    assert powershell_harness.calls() == []
    assert "Dry run complete. No changes were made." in result.stdout
    assert "GravityRoute is installed and verified." not in result.stdout


def test_install_ps1_rejects_broken_existing_client_without_replacing_it(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_uv(UV_MINIMUM)
    powershell_harness.add_client("claude")

    result = powershell_harness.run_functions(
        "Add-KnownBinDirectories\nEnsure-Uv\nEnsure-ClaudeCode",
        fail_step="claude-verify",
    )

    assert result.returncode != 0
    calls = powershell_harness.calls()
    _assert_uv_ready_without_gr_install(calls)
    assert not any("claude.ai" in call for call in calls)


def test_install_ps1_rejects_unparseable_existing_uv(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_client("claude")
    powershell_harness.add_uv("not-a-version")

    result = powershell_harness.run_functions("Add-KnownBinDirectories\nEnsure-Uv")

    assert result.returncode != 0
    assert not any("astral.sh" in call for call in powershell_harness.calls())


@pytest.mark.parametrize("command_name", GR_COMMANDS)
def test_install_ps1_rejects_running_gr_before_mutation(
    powershell_harness: PowerShellHarness,
    command_name: str,
) -> None:
    powershell_harness.env["GR_RUNNING_COMMAND"] = command_name

    # One full workflow checks placement before mutation; the other names test
    # the same guard's exact process matching without repeating startup.
    result = (
        powershell_harness.run()
        if command_name == "gr-server"
        else powershell_harness.run_functions("Assert-NoArProcessesRunning")
    )

    assert result.returncode != 0
    assert powershell_harness.calls() == (
        [f"download:{METADATA_URL}"] if command_name == "gr-server" else []
    )
    assert f"{command_name} (PID 4242)" in result.stderr


def test_install_ps1_rechecks_for_gr_process_before_tool_replacement(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_client("claude")
    powershell_harness.add_uv(UV_MINIMUM)
    powershell_harness.env["GR_RUNNING_COMMAND"] = "gr-server"
    powershell_harness.env["GR_RUNNING_PHASE"] = "late"

    result = powershell_harness.run()

    assert result.returncode != 0
    assert "gr-server (PID 4242)" in result.stderr
    assert not any(
        "--refresh-package gravityroute" in call for call in powershell_harness.calls()
    )


def test_install_ps1_ignores_similarly_named_process(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.env["GR_RUNNING_COMMAND"] = "gr-server-helper"

    result = powershell_harness.run_functions("Assert-NoArProcessesRunning")

    assert result.returncode == 0, result.stderr


def test_installers_use_native_clients_and_single_python_selection() -> None:
    shell = (_repo_root() / "scripts" / "install.sh").read_text(encoding="utf-8")
    powershell = (_repo_root() / "scripts" / "install.ps1").read_text(encoding="utf-8")

    for text in (shell, powershell):
        for command_name in GR_COMMANDS:
            assert command_name in text
        assert "@anthropic-ai/claude-code" not in text
        assert "git+" not in text
        assert "git --version" not in text
        assert (
            "https://github.com/junaidrajpoot/gravityroute/archive/refs/heads/main.zip"
            not in text
        )
        assert "--refresh-package" in text
        assert "tool update-shell" in text
        assert "--python" in text

    # macOS pre-installs the GIL build with `uv python install`; Windows never does.
    assert "python install" not in powershell
    assert "https://claude.ai/install.sh" in shell
    assert "https://claude.ai/install.ps1" in powershell
    for removed in ("codex", "opencode", "hermes", "muse", "aider", "voice", "torch"):
        assert f"install_{removed}" not in shell.lower()
        assert f"install{removed}" not in powershell.lower()


def test_install_ps1_uses_x64_python_for_windows_arm_compatibility() -> None:
    powershell = (_repo_root() / "scripts" / "install.ps1").read_text(encoding="utf-8")

    assert (
        '$PythonRequest = "cpython-$($requirements.Python)-windows-x86_64-none"'
        in powershell
    )


def test_install_ps1_rejects_invalid_download_before_execution(
    powershell_harness: PowerShellHarness,
) -> None:
    (powershell_harness.fixtures / "claude-installer.ps1").write_text(
        "<style>div#box {", encoding="utf-8"
    )
    result = powershell_harness.run_functions(
        "Invoke-DownloadedPowerShellInstaller -Url $ClaudeInstallUrl -Name 'Claude Code'"
    )
    assert result.returncode != 0
    assert "claude-install" not in powershell_harness.calls()


def test_install_ps1_runs_vendor_installer_from_memory_without_policy_bypass(
    powershell_harness: PowerShellHarness,
) -> None:
    temp = powershell_harness.root / "temp"
    temp.mkdir()
    (powershell_harness.fixtures / "claude-installer.ps1").write_text(
        "# vendor-script-marker\n"
        "$onDisk = @(Get-ChildItem -LiteralPath $env:TEMP -Recurse -File |\n"
        "    Select-String -SimpleMatch 'vendor-script-marker' -List).Count\n"
        'Add-Content -LiteralPath $env:CALL_LOG -Value "claude-install:${onDisk}"\n'
        'Add-Content -LiteralPath $env:CALL_LOG -Value "launched:$([Environment]::CommandLine)"\n',
        encoding="utf-8",
    )
    result = powershell_harness.run_functions(
        "$env:TEMP = $env:TMP = '" + str(temp).replace("'", "''") + "'\n"
        "Invoke-DownloadedPowerShellInstaller -Url $ClaudeInstallUrl -Name 'Claude Code'"
    )

    assert result.returncode == 0, result.stderr
    calls = powershell_harness.calls()
    assert "claude-install:0" in calls
    launched = next(call for call in calls if call.startswith("launched:"))
    assert "ExecutionPolicy" not in launched


def test_install_ps1_vendor_download_fake_fails_closed(
    powershell_harness: PowerShellHarness,
) -> None:
    (powershell_harness.fixtures / "child-irm.ps1").unlink()
    result = powershell_harness.run_functions(
        "Invoke-DownloadedPowerShellInstaller -Url 'http://127.0.0.1:9/never' -Name 'Probe'"
    )

    assert result.returncode != 0
    assert "Invoke-FakeVendorDownload" in result.stderr


def test_install_ps1_rejects_empty_vendor_download(
    powershell_harness: PowerShellHarness,
) -> None:
    (powershell_harness.fixtures / "claude-installer.ps1").write_text(
        "", encoding="utf-8"
    )
    result = powershell_harness.run_functions(
        "Invoke-DownloadedPowerShellInstaller -Url $ClaudeInstallUrl -Name 'Claude Code'"
    )

    assert result.returncode != 0
    assert "was empty" in result.stderr


@pytest.mark.parametrize("powershell", _powershells())
def test_install_ps1_falls_back_when_pshome_executable_is_unavailable(
    tmp_path: Path,
    powershell: str,
) -> None:
    text = (_repo_root() / "scripts" / "install.ps1").read_text(encoding="utf-8")
    body = _braced_body(text, "function Get-PowerShellExecutable")
    fallback = tmp_path / "fallback" / "powershell.exe"
    script = tmp_path / "test-powershell-resolution.ps1"
    script.write_text(
        f"""Set-StrictMode -Version Latest
function Get-ApplicationCommand {{
    param([string] $Name)
    return [pscustomobject] @{{ Source = {str(fallback)!r} }}
}}
function Get-PowerShellExecutable {{
{body}
}}
$resolved = Get-PowerShellExecutable -PowerShellHome {str(tmp_path / "missing")!r}
if ($resolved -ne {str(fallback)!r}) {{
    throw "Unexpected fallback: $resolved"
}}
""",
        encoding="utf-8",
    )

    result = subprocess.run(
        [powershell, "-NoProfile", "-File", str(script)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr


def _assert_installer_recovers_after_verification_failure(
    harness: PosixHarness | PowerShellHarness,
) -> None:
    windows = isinstance(harness, PowerShellHarness)
    for command in CODING_AGENTS:
        harness.add_client(command)
    harness.add_uv(UV_MINIMUM)
    harness.add_rtk()
    home = Path(harness.env["USERPROFILE" if windows else "HOME"])
    options = ("-RtkHeadroom",) if windows else ("--rtk-headroom",)

    failed = harness.run(*options, fail_step="gr-verify")

    assert failed.returncode != 0
    assert not any(call.startswith("rtk:init") for call in harness.calls())
    assert not (home / "Desktop" / "GravityRoute.lnk").exists()
    assert "GravityRoute is installed and verified." not in failed.stdout
    assert re.search(r"completed.*GravityRoute package", failed.stdout, re.IGNORECASE)
    assert re.search(r"failed.*GravityRoute verification", failed.stdout, re.IGNORECASE)
    assert re.search(r"not attempted.*RTK", failed.stdout, re.IGNORECASE)
    retry = next(
        line for line in failed.stdout.splitlines() if line.startswith("Retry:")
    )
    assert all(option in retry for option in options)
    logs = list((home / ".gravityroute" / "logs").glob("install-*.log"))
    assert len(logs) == 1
    first_log = logs[0].read_text(encoding="utf-8-sig")
    assert "gr-server" in first_log
    assert re.search(r"failed.*GravityRoute verification", first_log, re.IGNORECASE)
    calls_before_retry = len(harness.calls())

    recovered = harness.run(*options)

    assert recovered.returncode == 0, recovered.stderr
    assert "GravityRoute is installed and verified." in recovered.stdout
    retry_calls = harness.calls()[calls_before_retry:]
    assert "claude-install" not in retry_calls
    verification = retry_calls.index("gr-server:--version")
    assert all(
        index > verification
        for index, call in enumerate(retry_calls)
        if call.startswith("rtk:init")
    )
    assert len(list((home / ".gravityroute" / "logs").glob("install-*.log"))) == 2
    assert logs[0].read_text(encoding="utf-8-sig") == first_log


def test_install_sh_reports_and_recovers_after_verification_failure(
    posix_harness: PosixHarness,
) -> None:
    _assert_installer_recovers_after_verification_failure(posix_harness)


def test_install_ps1_reports_and_recovers_after_verification_failure(
    powershell_harness: PowerShellHarness,
) -> None:
    _assert_installer_recovers_after_verification_failure(powershell_harness)


def test_install_ps1_explains_child_policy_failure_without_doctor(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_installed_clients()
    powershell_harness.add_uv(UV_MINIMUM)
    fixture = powershell_harness.fixtures / "gr-command.cmd"
    fixture.write_text(
        "@echo off\n"
        'echo %~n0:%*>>"%CALL_LOG%"\n'
        'if "%~n0"=="gr-server" (\n'
        "    echo error: uv trampoline failed to spawn Python child process 1>&2\n"
        "    echo Caused by: uncategorized error ^(os error 4551^) 1>&2\n"
        "    exit /b 1\n"
        ")\n",
        encoding="utf-8",
    )

    result = powershell_harness.run()

    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "Windows" in output and "policy" in output.lower()
    assert "Get-WinEvent" in output
    assert "CodeIntegrity/Operational" in output
    assert "3077" in output
    assert not any(call.startswith("gr-doctor:") for call in powershell_harness.calls())
    home = Path(powershell_harness.env["USERPROFILE"])
    logs = list((home / ".gravityroute" / "logs").glob("install-*.log"))
    assert len(logs) == 1
    assert "os error 4551" in logs[0].read_text(encoding="utf-8-sig")


def test_install_ps1_log_failure_preserves_installation_failure(
    powershell_harness: PowerShellHarness,
) -> None:
    powershell_harness.add_installed_clients()
    powershell_harness.add_uv(UV_MINIMUM)
    home = Path(powershell_harness.env["USERPROFILE"])
    (home / ".gravityroute").mkdir()
    (home / ".gravityroute" / "logs").write_text("not a directory", encoding="utf-8")

    result = powershell_harness.run(fail_step="gr-install")

    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "53" in output
    assert re.search(r"failed.*GravityRoute package", output, re.IGNORECASE)
    assert (home / ".gravityroute" / "logs").read_text(
        encoding="utf-8"
    ) == "not a directory"


@pytest.mark.parametrize("code", [4551, 1260, 5])
@pytest.mark.parametrize(
    "invoker", ["Invoke-NativeCommand", "Invoke-Utf8NativeCapture"]
)
def test_install_ps1_identifies_native_policy_launch_errors(
    powershell_harness: PowerShellHarness, code: int, invoker: str
) -> None:
    result = powershell_harness.run_functions(
        f"""function blocked.exe {{
    throw [ComponentModel.Win32Exception]::new({code})
}}
{invoker} -FilePath 'blocked.exe'
"""
    )
    assert result.returncode != 0
    assert ("Get-WinEvent" in result.stdout + result.stderr) == (code != 5)
    assert "blocked.exe" in result.stdout + result.stderr


def test_install_sh_log_failure_preserves_installation_failure(
    posix_harness: PosixHarness,
) -> None:
    for command in CODING_AGENTS:
        posix_harness.add_client(command)
    posix_harness.add_uv(UV_MINIMUM)
    home = Path(posix_harness.env["HOME"])
    (home / ".gravityroute").mkdir()
    (home / ".gravityroute/logs").write_text("not a directory", encoding="utf-8")
    result = posix_harness.run(fail_step="gr-install")
    assert result.returncode != 0
    assert "33" in result.stdout + result.stderr
    assert re.search(r"failed.*GravityRoute package", result.stdout, re.IGNORECASE)
    assert (home / ".gravityroute/logs").read_text(encoding="utf-8") == "not a directory"


def test_install_ps1_retry_command_preserves_literal_options_and_path(
    powershell_harness: PowerShellHarness,
) -> None:
    script = powershell_harness.root / "install ' & café.ps1"
    output = powershell_harness.root / "retry-options.json"
    script.write_text(
        "param([switch] $RtkHeadroom)\n"
        "[IO.File]::WriteAllText($env:TEST_RETRY_OUTPUT, "
        "(ConvertTo-Json @($RtkHeadroom.IsPresent, $PSCommandPath)), [Text.Encoding]::UTF8)\n",
        encoding="utf-8-sig",
    )
    powershell_harness.env.update(
        TEST_RETRY_PATH=str(script), TEST_RETRY_OUTPUT=str(output)
    )
    result = powershell_harness.run_functions(
        "$script:InstallerPath = $env:TEST_RETRY_PATH\n"
        "& ([scriptblock]::Create((Get-InstallerRetryCommand)))",
        "-RtkHeadroom",
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text(encoding="utf-8-sig")) == [True, str(script)]


def test_install_sh_retry_command_preserves_literal_options_and_path(
    posix_harness: PosixHarness,
) -> None:
    script = posix_harness.root / "install ' & café.sh"
    output = posix_harness.root / "retry-options"
    script.write_text(
        'printf "%s\\n" "$0" "$@" >"$TEST_RETRY_OUTPUT"\n', encoding="utf-8"
    )
    posix_harness.env.update(
        TEST_RETRY_PATH=str(script),
        TEST_RETRY_OUTPUT=str(output),
    )
    result = posix_harness.run_functions(
        "installer_path=$TEST_RETRY_PATH\nenable_rtk_headroom=1\n"
        'retry=$(print_installer_retry)\neval "${retry#Retry: }"'
    )
    assert result.returncode == 0, result.stderr
    assert output.read_text(encoding="utf-8").splitlines() == [
        str(script),
        "--rtk-headroom",
    ]


@pytest.mark.parametrize("option", ["-Help", "-DryRun"])
def test_install_ps1_preview_creates_no_log_or_probe(
    powershell_harness: PowerShellHarness,
    option: str,
) -> None:
    powershell_harness.env.pop("GR_INSTALL_VERSION")
    result = powershell_harness.run(option)
    assert result.returncode == 0, result.stderr
    assert powershell_harness.calls() == []
    assert not (Path(powershell_harness.env["USERPROFILE"]) / ".gravityroute/logs").exists()
    if option == "-DryRun":
        assert "releases/download/v<selected-release>/gravityroute-" in result.stdout


@pytest.mark.parametrize("option", ["--help", "--dry-run"])
def test_install_sh_preview_creates_no_log_or_probe(
    posix_harness: PosixHarness,
    option: str,
) -> None:
    posix_harness.env.pop("GR_INSTALL_VERSION")
    result = posix_harness.run(option)
    assert result.returncode == 0, result.stderr
    assert posix_harness.calls() == []
    assert not (Path(posix_harness.env["HOME"]) / ".gravityroute/logs").exists()
    if option == "--dry-run":
        assert "releases/download/v<selected-release>/gravityroute-" in result.stdout


def test_install_sh_piped_failure_retries_downloaded_installer(
    posix_harness: PosixHarness,
) -> None:
    for command in CODING_AGENTS:
        posix_harness.add_client(command)
    posix_harness.add_uv(UV_MINIMUM)
    result = posix_harness.run_interactive("n\n", fail_step="gr-install")
    assert result.returncode != 0
    retry = next(
        line for line in result.stdout.splitlines() if line.startswith("Retry:")
    )
    assert (
        f"https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v{RELEASE_VERSION}/scripts/install.sh"
        in retry
    )
    assert f"| GR_INSTALL_VERSION='{RELEASE_VERSION}' sh -s --" in retry


def _assert_installer_shows_selected_plan_and_next_steps(
    harness: PosixHarness | PowerShellHarness,
) -> None:
    windows = isinstance(harness, PowerShellHarness)
    harness.add_client("claude")
    harness.add_uv(UV_MINIMUM)
    answers = ["n"]
    result = (
        harness.run_interactive(answers)
        if windows
        else harness.run_interactive("\n".join(answers) + "\n")
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Installation plan:" in result.stdout
    plan = result.stdout.split("Installation plan:", 1)[1].split("Press Ctrl+C", 1)[0]
    assert "Claude Code" in plan
    assert "Codex" not in plan
    assert "RTK" not in plan
    stages = [
        match.groups() for match in re.finditer(r"\[(\d+)/(\d+)\]", result.stdout)
    ]
    assert stages
    assert [int(number) for number, _ in stages] == list(range(1, len(stages) + 1))
    assert {int(total) for _, total in stages} == {len(stages)}
    assert re.findall(r"Run .* with: (ar-\S+)", result.stdout) == ["gr-claude"]
    assert "wrapper is ready after" not in result.stdout
    assert "Skipped:" not in result.stdout


def test_install_ps1_shows_selected_plan_and_next_steps(
    powershell_harness: PowerShellHarness,
) -> None:
    _assert_installer_shows_selected_plan_and_next_steps(powershell_harness)


def test_install_sh_shows_selected_plan_and_next_steps(
    posix_harness: PosixHarness,
) -> None:
    _assert_installer_shows_selected_plan_and_next_steps(posix_harness)


def _assert_installer_keeps_launch_instructions_after_rtk_failure(
    harness: PosixHarness | PowerShellHarness,
) -> None:
    windows = isinstance(harness, PowerShellHarness)
    for command in CODING_AGENTS:
        harness.add_client(command)
    harness.add_uv(UV_MINIMUM)
    harness.add_rtk()
    result = harness.run(
        "-RtkHeadroom" if windows else "--rtk-headroom", fail_step="rtk-init-claude"
    )
    assert result.returncode != 0
    assert "GravityRoute is installed and verified." in result.stdout
    assert "Run Claude Code with: gr-claude" in result.stdout
    assert "Failed: RTK configuration" in result.stdout
    assert "Retry:" in result.stdout


def test_install_ps1_keeps_launch_instructions_after_rtk_failure(
    powershell_harness: PowerShellHarness,
) -> None:
    _assert_installer_keeps_launch_instructions_after_rtk_failure(powershell_harness)


def test_install_sh_keeps_launch_instructions_after_rtk_failure(
    posix_harness: PosixHarness,
) -> None:
    _assert_installer_keeps_launch_instructions_after_rtk_failure(posix_harness)


def test_install_sh_keeps_package_output_attached_to_terminal(
    posix_harness: PosixHarness,
) -> None:
    for command in CODING_AGENTS:
        posix_harness.add_client(command)
    posix_harness.add_uv(UV_MINIMUM)
    uv = posix_harness.bin_dir / "uv"
    source = uv.read_text(encoding="utf-8")
    uv.write_text(
        source.replace(
            "#!/bin/sh\n",
            '#!/bin/sh\nif [ "$1" = tool ] && [ "$2" = install ]; then [ -t 1 ] || exit 99; fi\n',
            1,
        ),
        encoding="utf-8",
    )
    result = posix_harness.run_interactive("n\n")
    assert result.returncode == 0, result.stdout + result.stderr
