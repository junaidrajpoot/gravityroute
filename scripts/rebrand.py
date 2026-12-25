"""Rename this fork's public brand in one pass.

Usage (from the repository root, inside a clean git checkout):

    python3 scripts/rebrand.py --name "Acme Code" --slug acme-code --owner your-github-user

It rewrites the display name, the distribution/repository slug and the GitHub
owner everywhere they appear in tracked text files, renames files carrying the
slug, regenerates the wordmarks and refreshes the upstream attribution block in
README.md. The current brand is recorded in branding.toml, so running it again
with new values renames from whatever is current.

Not touched: the Python package ``gravityroute``, the ``ar-*`` commands, the
``AR_*`` environment variables and LICENSE (the AGPL text and upstream
copyright stay verbatim).
"""

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRANDING = ROOT / "branding.toml"
UPSTREAM = {
    "name": "Free Claude Code",
    "slug": "free-claude-code",
    "owner": "Alishahryar1",
}
UPSTREAM_URL = "https://github.com/Alishahryar1/free-claude-code"
SKIPPED = {"LICENSE", "branding.toml", "scripts/rebrand.py"}
ATTRIBUTION_START = "<!-- rebrand:attribution:start -->"
ATTRIBUTION_END = "<!-- rebrand:attribution:end -->"


def current_brand() -> dict[str, str]:
    if not BRANDING.exists():
        return dict(UPSTREAM)
    data: dict[str, object] = tomllib.loads(BRANDING.read_text("utf-8"))
    return {key: str(data[key]) for key in UPSTREAM}


def tracked_files() -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    ).stdout.decode("utf-8")
    return [ROOT / name for name in output.split("\0") if name]


def wheel_stem(slug: str) -> str:
    return re.sub(r"[-_.]+", "_", slug).lower()


def replacements(old: dict[str, str], new: dict[str, str]) -> list[tuple[str, str]]:
    pairs = [
        (f"{old['owner']}/{old['slug']}", f"{new['owner']}/{new['slug']}"),
        (
            f"io.github.{old['owner'].lower()}.{old['slug']}",
            f"io.github.{new['owner'].lower()}.{new['slug']}",
        ),
        (f"github.com/{old['owner']}", f"github.com/{new['owner']}"),
        (f"@{old['owner']}", f"@{new['owner']}"),
        (old["name"], new["name"]),
        (old["slug"], new["slug"]),
    ]
    return [(a, b) for a, b in pairs if a != b]


def protect_attribution(text: str) -> tuple[str, str | None]:
    start, end = text.find(ATTRIBUTION_START), text.find(ATTRIBUTION_END)
    if start == -1 or end == -1:
        return text, None
    end += len(ATTRIBUTION_END)
    return text[:start] + "\0ATTRIBUTION\0" + text[end:], text[start:end]


def attribution(new: dict[str, str]) -> str:
    return (
        f"{ATTRIBUTION_START}\n"
        f"> **{new['name']}** is a fork of "
        "[AnyRoute CC](https://github.com/junaidrajpoot/anyroute), which is itself a "
        f"fork of [free-claude-code]({UPSTREAM_URL}) by Ali Khokhar and contributors. "
        f"All are licensed under the GNU AGPL v3. {new['name']} connects Google "
        "Antigravity instead of Claude Code. See [LICENSE](LICENSE); the source of "
        "every release is available in this repository.\n"
        f"{ATTRIBUTION_END}"
    )


def wordmark(name: str, color: str) -> str:
    width = max(600, 170 + len(name) * 42)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="160" '
        f'viewBox="0 0 {width} 160" role="img" aria-labelledby="title">\n'
        f'  <title id="title">{name}</title>\n'
        f'  <path d="M101 45A44 44 0 1 0 112 80H68" fill="none" stroke="{color}" '
        'stroke-width="10" stroke-linecap="round" stroke-linejoin="round"/>\n'
        '  <circle cx="68" cy="80" r="19" fill="#d9621f"/>\n'
        '  <circle cx="101" cy="45" r="10" fill="#d9621f"/>\n'
        '  <text x="146" y="104" font-family="\'Avenir Next\',\'Segoe UI Variable '
        'Display\',system-ui,sans-serif" font-size="70" font-weight="600" '
        f'fill="{color}">{name}</text>\n'
        "</svg>\n"
    )


class _Arguments(argparse.Namespace):
    name: str
    slug: str
    owner: str


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help='Display name, e.g. "Acme Code"')
    parser.add_argument(
        "--slug", required=True, help="Repo/package name, e.g. acme-code"
    )
    parser.add_argument("--owner", required=True, help="GitHub user or organization")
    args = parser.parse_args(namespace=_Arguments())
    new = {
        "name": args.name.strip(),
        "slug": args.slug.strip(),
        "owner": args.owner.strip(),
    }
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", new["slug"]):
        parser.error("--slug must be lowercase letters, digits and single hyphens")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", new["owner"]):
        parser.error("--owner must be a GitHub user or organization name")
    if "claude" in new["name"].lower() or "claude" in new["slug"]:
        print(
            "warning: 'Claude' is an Anthropic trademark; a name without it is safer.",
            file=sys.stderr,
        )

    old = current_brand()
    pairs = replacements(old, new)
    # Wheel/sdist file names (<stem>-<version>...); the import package
    # gravityroute is never followed by "-<version>".
    stem_pattern = re.compile(
        rf"(?<![A-Za-z0-9_]){re.escape(wheel_stem(old['slug']))}(?=-[0-9{{$])"
    )
    changed = 0
    for path in tracked_files():
        relative = path.relative_to(ROOT).as_posix()
        if relative in SKIPPED or not path.is_file():
            continue
        try:
            with path.open(encoding="utf-8", newline="") as source:
                text = source.read()
        except UnicodeDecodeError:
            continue
        updated, kept = protect_attribution(text)
        for before, after in pairs:
            updated = updated.replace(before, after)
        updated = updated.replace(
            f'GR_WHEEL_STEM="{wheel_stem(old["slug"])}"',
            f'GR_WHEEL_STEM="{wheel_stem(new["slug"])}"',
        )
        updated = stem_pattern.sub(wheel_stem(new["slug"]), updated)
        if kept is not None:
            updated = updated.replace("\0ATTRIBUTION\0", kept)
        if updated != text:
            with path.open("w", encoding="utf-8", newline="") as target:
                target.write(updated)
            changed += 1

    for path in tracked_files():
        if old["slug"] in path.name and old["slug"] != new["slug"]:
            target = path.with_name(path.name.replace(old["slug"], new["slug"]))
            subprocess.run(["git", "mv", str(path), str(target)], cwd=ROOT, check=True)

    assets = ROOT / "assets"
    (assets / f"{new['slug']}-wordmark-dark.svg").write_text(
        wordmark(new["name"], "#f8fafc"), "utf-8"
    )
    (assets / f"{new['slug']}-wordmark-light.svg").write_text(
        wordmark(new["name"], "#0f172a"), "utf-8"
    )

    readme = ROOT / "README.md"
    text = readme.read_text("utf-8")
    block = attribution(new)
    start, end = text.find(ATTRIBUTION_START), text.find(ATTRIBUTION_END)
    if start != -1 and end != -1:
        text = text[:start] + block + text[end + len(ATTRIBUTION_END) :]
    else:
        marker = "## Features"
        text = text.replace(marker, f"{block}\n\n{marker}", 1)
    readme.write_text(text, "utf-8")

    BRANDING.write_text(
        "# Current public brand; scripts/rebrand.py reads and updates this file.\n"
        + "".join(f'{key} = "{new[key]}"\n' for key in UPSTREAM),
        "utf-8",
    )
    print(f"Rebranded {changed} files: {old['name']} -> {new['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
