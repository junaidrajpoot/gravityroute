"""Construct the macOS application around the installed managed Python runtime."""

import os
import platform
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from importlib.metadata import metadata
from importlib.resources import files
from pathlib import Path

from packaging.specifiers import SpecifierSet

from gravityroute.cli.desktop_assets import export_app_icon

BUNDLE_ID = "io.github.junaidrajpoot.gravityroute"
OWNER_FILE = ".gravityroute-owner"
# Whose install a copy in the shared folder is: Macs can have several users.
HOME_FILE = ".gravityroute-home"
APP_NAME = "GravityRoute.app"
SYSTEM_APPLICATIONS = Path("/Applications")


def runtime_settings() -> tuple[dict[str, str], str]:
    """Keep the venv executable while locating the standalone runtime's library."""
    if (
        platform.python_implementation() != "CPython"
        or sysconfig.get_config_var("Py_GIL_DISABLED")
        or sysconfig.get_config_var("Py_DEBUG")
    ):
        raise ValueError(
            "The desktop app requires a GIL-enabled CPython release build."
        )
    version = platform.python_version()
    requirement = metadata("gravityroute")["Requires-Python"]
    if not requirement or version not in SpecifierSet(requirement):
        raise ValueError("The installed Python version does not match GravityRoute.")
    architecture = platform.machine()
    if architecture not in {"arm64", "x86_64"}:
        raise ValueError(f"Unsupported macOS Python architecture: {architecture}")
    # Do not resolve this symlink: CPython needs its venv path for pyvenv.cfg.
    executable = Path(sys.executable).absolute()
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise ValueError("The installed Python executable is missing or inaccessible.")
    library_name: object = sysconfig.get_config_var("LDLIBRARY")
    if not isinstance(library_name, str) or Path(library_name).name != library_name:
        raise ValueError("The managed Python shared library is unavailable.")
    library = Path(sys.base_prefix) / "lib" / library_name
    if not library.is_file():
        raise ValueError(f"The managed Python shared library is missing: {library}")
    return {
        "PythonExecutable": str(executable),
        "PythonLibrary": str(library.absolute()),
        "PythonVersion": version,
    }, architecture


def is_owned(app: Path) -> bool:
    if app.is_symlink() or not app.is_dir():
        return False
    # Existing shell bundles used Contents directly. Signed bundles use Resources.
    for directory in (app / "Contents/Resources", app / "Contents"):
        marker = directory / OWNER_FILE
        if marker.is_file() and marker.read_text(encoding="utf-8").strip() == BUNDLE_ID:
            return True
    return False


def belongs_to(app: Path, home: Path) -> bool:
    """Whether this user installed the copy in the shared Applications folder."""
    marker = app / "Contents/Resources" / HOME_FILE
    return (
        is_owned(app)
        and marker.is_file()
        and marker.read_text(encoding="utf-8").strip() == str(home)
    )


def login_home() -> Path | None:
    """The account's real home; a different HOME means an isolated install."""
    if sys.platform == "win32":
        return None
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def _can_use_system_folder(home: Path) -> bool:
    app = SYSTEM_APPLICATIONS / APP_NAME
    return (
        home == login_home()
        and os.access(SYSTEM_APPLICATIONS, os.W_OK | os.X_OK)
        and (not (app.exists() or app.is_symlink()) or belongs_to(app, home))
    )


def install() -> Path:
    """Install where people look: Applications, else the user's own Applications."""
    if sys.platform != "darwin":
        raise ValueError("Application installation is supported only on macOS.")
    home = Path.home()
    personal = home / "Applications" / APP_NAME
    app = personal
    if _can_use_system_folder(home):
        try:
            app = _publish(SYSTEM_APPLICATIONS / APP_NAME, home)
        except PermissionError as error:
            print(f"Using {personal.parent} instead: {error}", file=sys.stderr)
    if app == personal:
        _publish(personal, home)
    elif is_owned(personal):
        # Earlier versions installed here; one copy avoids opening a stale app.
        shutil.rmtree(personal, ignore_errors=True)
    _link_on_desktop(home, app, personal)
    return app


def _publish(app: Path, home: Path) -> Path:
    """Sign a complete sibling bundle before replacing a GravityRoute-owned application."""
    if (app.exists() or app.is_symlink()) and not is_owned(app):
        raise ValueError(f"An app not managed by GravityRoute already exists at {app}.")
    settings, architecture = runtime_settings()
    template = (
        files("gravityroute")
        .joinpath("assets", "macos", f"gr-desktop-{architecture}")
        .read_bytes()
    )
    app.parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix=".gravityroute-app-", dir=app.parent))
    backup = root / "previous.app"
    published = False
    try:
        staged = root / app.name
        contents = staged / "Contents"
        resources = contents / "Resources"
        resources.mkdir(parents=True)
        (contents / "MacOS").mkdir()
        executable = contents / "MacOS/gr-desktop"
        executable.write_bytes(template)
        executable.chmod(0o755)
        export_app_icon(resources / "AppIcon.icns")
        (resources / OWNER_FILE).write_text(BUNDLE_ID + "\n", encoding="utf-8")
        (resources / HOME_FILE).write_text(f"{home}\n", encoding="utf-8")
        with (resources / "runtime.plist").open("wb") as stream:
            plistlib.dump(settings, stream)
        with (contents / "Info.plist").open("wb") as stream:
            plistlib.dump(
                {
                    "CFBundleDisplayName": "GravityRoute",
                    "CFBundleExecutable": "gr-desktop",
                    "CFBundleIdentifier": BUNDLE_ID,
                    "CFBundleIconFile": "AppIcon",
                    "CFBundleName": "GravityRoute",
                    "CFBundlePackageType": "APPL",
                    "LSMultipleInstancesProhibited": True,
                    "LSUIElement": True,
                },
                stream,
            )
        subprocess.run(
            ["/usr/bin/codesign", "--force", "--sign", "-", str(staged)], check=True
        )
        subprocess.run(
            ["/usr/bin/codesign", "--verify", "--strict", str(staged)], check=True
        )
        if app.exists():
            app.rename(backup)
        try:
            staged.rename(app)
        except OSError:
            if backup.exists():
                backup.rename(app)
            raise
        published = True
    finally:
        if published or not backup.exists():
            shutil.rmtree(root)
        else:
            print(
                f"The previous application is preserved at {backup}.", file=sys.stderr
            )
    return app


def _link_on_desktop(home: Path, app: Path, personal: Path) -> None:
    desktop = home / "Desktop" / APP_NAME
    desktop.parent.mkdir(parents=True, exist_ok=True)
    if desktop.is_symlink():
        target = desktop.readlink()
        if target == app:
            return
        if target == personal:
            desktop.unlink()
    if desktop.exists() or desktop.is_symlink():
        print(
            f"A non-GravityRoute item already exists at {desktop}; leaving it unchanged."
        )
    else:
        desktop.symlink_to(app, target_is_directory=True)
