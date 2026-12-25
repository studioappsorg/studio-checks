#!/usr/bin/env python3
"""Keeps every Studio Apps address in step with addresses.json, the one list of them.

    check.py repo PATH KEY   check a repository's files (KEY: mail, ledger, astro, pages, bookings, forms, contact, members, groups, shop, hub, edge)
    check.py live            check what's published: install addresses, releases, catalog, images
    check.py htaccess        print the redirects for getstudioapps.com's .htaccess

Each app's CI runs `repo` on every push; this repository runs `live` every day. Both exit 1
and say what's wrong, file and line, when something is out of step. Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LIST_URL = "https://raw.githubusercontent.com/studioappsorg/studio-checks/main/addresses.json"
ZERO_DIGEST = "0" * 64


def load_addresses() -> dict[str, Any]:
    """The list next to this script, or the published one when the script was downloaded alone."""
    local = HERE / "addresses.json"
    if local.is_file():
        data: dict[str, Any] = json.loads(local.read_text())
        return data
    with urllib.request.urlopen(LIST_URL, timeout=30) as response:
        data = json.loads(response.read())
        return data


A = load_addresses()
ORG = A["org"]
APPS: dict[str, dict[str, Any]] = A["apps"]
TOOLS: dict[str, dict[str, Any]] = A["tools"]
REPOS = {a["repo"] for a in APPS.values()} | {t["repo"] for t in TOOLS.values()}
IMAGES = {a["image"] for a in APPS.values()}
OLD_IMAGES = {i for a in APPS.values() for i in a.get("old_images", [])}
"""Images an app was published as before a rename: still pushed, so installs that pull them
keep updating, and still named in its code for that reason."""
INSTALLS = {a["install"] for a in APPS.values() if "install" in a}
"""Apps without an install address (Demo) are installed only from StudioHub's catalog."""


def release_url(repo: str, name: str) -> str:
    return f"https://github.com/{ORG}/{repo}/releases/latest/download/{name}"


def raw_url(repo: str, ref: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{ORG}/{repo}/{ref}/{path}"


def target(app: dict[str, Any], name: str = "install.sh") -> str:
    """Where an app's install address should send people."""
    if app.get("served_from") == "raw":
        # From the repository itself: "ref" is main, or a release tag once there is one.
        return raw_url(app["repo"], app.get("ref", "main"), app["installer"])
    return release_url(app["repo"], name)


# ---------------------------------------------------------------------------- a repository


def tracked_text_files(root: Path) -> list[Path]:
    names = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True
    ).stdout.split(b"\0")
    files = []
    for name in names:
        if not name:
            continue
        path = root / name.decode()
        if not path.is_file() or path.suffix in (".png", ".jpg", ".gif", ".pdf", ".ico", ".woff", ".woff2", ".zip"):
            continue
        if path.name in ("package-lock.json",) or path.name.endswith(".lock"):
            continue
        try:
            path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        files.append(path)
    return files


def allowed(rule: dict[str, Any], repo: str, rel: str, line: str) -> bool:
    for entry in rule.get("allow", []):
        parts = entry.split(":", 2)
        if parts[0] != repo:
            continue
        if not rel.startswith(parts[1]):
            continue
        if len(parts) == 2 or parts[2] in line:
            return True
    return False


INSTALL_COMMAND = re.compile(r"curl\s+-[a-zA-Z]*\s+(https?://[^\s|'\"`)]+)")
OUR_IMAGE = re.compile(r"ghcr\.io/" + re.escape(ORG) + r"/([a-z0-9_-]+)")
OUR_REPO = re.compile(r"(?:github\.com|raw\.githubusercontent\.com)/" + re.escape(ORG) + r"/([A-Za-z0-9_.-]+?)(?:\.git)?(?=[/\s\"'`)#,]|$)")


def check_repo(root: Path, key: str) -> list[str]:
    if key in APPS:
        me = APPS[key]
    elif key in TOOLS:
        me = TOOLS[key]
    else:
        return [f"{key!r} isn't in addresses.json (apps: {', '.join(APPS)}; tools: {', '.join(TOOLS)})"]
    repo = me["repo"]
    problems: list[str] = []
    rules = [(re.compile(r["pattern"]), r) for r in A["retired"]]
    site = A["site"].removeprefix("https://")
    for path in tracked_text_files(root):
        rel = path.relative_to(root).as_posix()
        if path.name in A.get("never_checked", []):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "copyright" in line.lower():
                continue
            where = f"{rel}:{number}"
            retired = excepted = False
            for pattern, rule in rules:
                if pattern.search(line):
                    if allowed(rule, repo, rel, line):
                        excepted = True  # a known exception, e.g. history naming an old address
                    else:
                        problems.append(f"{where}: retired address ({pattern.pattern}); use {rule['use']}")
                        retired = True
            if retired or excepted:
                continue  # one message per line is enough; an allowed line isn't checked further
            for url in INSTALL_COMMAND.findall(line):
                url = url.rstrip(".,;:")
                if site not in url or "/edge/" in url or "catalog.json" in url or "/_hub/" in url:
                    continue  # not an install command for one of ours
                if url not in INSTALLS:
                    problems.append(f"{where}: {url} isn't an install address; they are {', '.join(sorted(INSTALLS))}")
                elif key in APPS and rel == me.get("installer") and url != me["install"]:
                    problems.append(f"{where}: this app's installer should say {me['install']}, not {url}")
            for image in OUR_IMAGE.findall(line):
                if image not in IMAGES | OLD_IMAGES and image != "OWNER":
                    problems.append(f"{where}: ghcr.io/{ORG}/{image} isn't one of our images ({', '.join(sorted(IMAGES))})")
            for name in OUR_REPO.findall(line):
                if name not in REPOS:
                    problems.append(f"{where}: {ORG}/{name} isn't one of our repositories ({', '.join(sorted(REPOS))})")
    if key in APPS and "install" not in me:  # installed only from StudioHub's catalog
        workflow = root / ".github/workflows/release.yml"
        image = re.search(r"^\s*IMAGE:\s*(.+?)\s*$", workflow.read_text(encoding="utf-8"), re.M) if workflow.is_file() else None
        if image and not image.group(1).endswith(f"/{me['image']}"):
            problems.append(f".github/workflows/release.yml: IMAGE is {image.group(1)}; should end /{me['image']}")
    elif key in APPS:
        installer = root / me["installer"]
        text = installer.read_text(encoding="utf-8") if installer.is_file() else ""
        if not text:
            problems.append(f"{me['installer']}: missing (addresses.json says the installer is here)")
        if me["install"] not in text and text:
            problems.append(f"{me['installer']}: doesn't mention its own install address, {me['install']}")
        found = re.search(r'^DEFAULT_IMAGE="([^"]+)"', text, re.M)
        if found and not found.group(1).startswith(f"ghcr.io/{ORG}/{me['image']}:"):
            problems.append(f"{me['installer']}: DEFAULT_IMAGE is {found.group(1)}; should be ghcr.io/{ORG}/{me['image']}:…")
        readme = root / "README.md"
        if readme.is_file() and me["install"] not in readme.read_text(encoding="utf-8"):
            problems.append(f"README.md: doesn't give the install address, {me['install']}")
        workflow = root / ".github/workflows/release.yml"
        if workflow.is_file():
            image = re.search(r"^\s*IMAGE:\s*(.+?)\s*$", workflow.read_text(encoding="utf-8"), re.M)
            if image and not image.group(1).endswith(f"/{me['image']}"):
                problems.append(f".github/workflows/release.yml: IMAGE is {image.group(1)}; should end /{me['image']}")
    return problems


# ---------------------------------------------------------------------------- what's live


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_plain = urllib.request.build_opener(_NoRedirect)


def first_answer(url: str) -> tuple[int, str]:
    """The status and Location of the first answer, without following it."""
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "studio-checks"})
    try:
        with _plain.open(request, timeout=30) as response:
            return response.status, response.headers.get("Location", "")
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Location", "")
    except (urllib.error.URLError, OSError) as error:
        return 0, f"(couldn't connect: {getattr(error, 'reason', error)})"


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "studio-checks"})
    with urllib.request.urlopen(request, timeout=60) as response:
        body: bytes = response.read()
        return body


def image_digest(image: str, reference: str) -> tuple[str | None, str | None]:
    """(digest, None) when anyone can pull image:reference (a tag or sha256:…), else (None, why not)."""
    name = image.removeprefix("ghcr.io/")
    try:
        token = json.loads(fetch(f"https://ghcr.io/token?scope=repository:{name}:pull"))["token"]
        request = urllib.request.Request(
            f"https://ghcr.io/v2/{name}/manifests/{reference}",
            method="HEAD",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json,"
                " application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.headers.get("Docker-Content-Digest", ""), None
    except urllib.error.HTTPError as error:
        return None, f"GHCR answered {error.code} (private, or no such version)"
    except Exception as error:  # noqa: BLE001 - reported, not raised
        return None, f"couldn't ask GHCR: {error}"


def image_is_public(image: str, reference: str) -> str | None:
    """None when anyone can pull it, else why not."""
    return image_digest(image, reference)[1]


def check_edge(problems: list[str], label: str, text: str) -> None:
    version = re.search(r'^EDGE_VERSION="([^"]+)"', text, re.M)
    digest = re.search(r'^EDGE_SHA256="([0-9a-f]{64})"', text, re.M)
    url = re.search(r'^EDGE_URL="([^"]+)"', text, re.M)
    if not (version and digest and url):
        return
    address = url.group(1).replace("${EDGE_VERSION}", version.group(1)).replace("$EDGE_VERSION", version.group(1))
    allowed_starts = (TOOLS["edge"]["address"], f"https://github.com/{ORG}/{TOOLS['edge']['repo']}/releases/download/")
    if not address.startswith(allowed_starts):
        problems.append(f"{label}: downloads the shared Caddy script from {address}, which isn't ours")
        return
    try:
        body = fetch(address)
    except Exception as error:  # noqa: BLE001
        problems.append(f"{label}: the shared Caddy script {address} can't be downloaded ({error})")
        return
    if hashlib.sha256(body).hexdigest() != digest.group(1):
        problems.append(f"{label}: {address} doesn't match the SHA-256 it pins (uploaded with changed line endings?)")


def check_pin(app: dict[str, Any], script: str) -> list[str]:
    """An installer served from its repository (StudioHub's bootstrap.sh) pins its image by digest:
    it must be a released image anyone can pull, and the newest release's, i.e. :latest."""
    name, image = app["name"], f"ghcr.io/{ORG}/{app['image']}"
    pinned = re.search(re.escape(app["image"]) + r"@(sha256:[0-9a-f]{64})", script)
    if not pinned or pinned.group(1) == f"sha256:{ZERO_DIGEST}":
        return [f"{name}: {app['installer']} doesn't pin a released image yet (digest is zeros)"]
    why = image_is_public(image, pinned.group(1))
    if why:
        return [f"{name}: {app['installer']} pins {image}@{pinned.group(1)}, which can't be pulled by everyone: {why}"]
    latest, why = image_digest(image, "latest")
    if why:
        return [f"{name}: can't find {image}:latest to compare {app['installer']}'s pin with: {why}"]
    if latest != pinned.group(1):
        return [
            f"{name}: {app['installer']} pins an older image than the newest release; new installs get the old one."
            f" Pin {image}@{latest} (it's in the latest release's notes)"
        ]
    return []


def check_live() -> list[str]:
    problems: list[str] = []
    notes: list[str] = []
    for key, app in APPS.items():
        if "install" not in app:
            continue  # installed only from StudioHub's catalog (checked with the catalog below)
        name = app["name"]
        expected = target(app)
        status, location = first_answer(app["install"])
        if status not in (301, 302, 303, 307, 308):
            problems.append(f"{name}: {app['install']} answers {status}, not a redirect to {expected}")
        elif location != expected:
            problems.append(f"{name}: {app['install']} sends people to {location or '(nowhere)'}, not {expected}")
        for alias in app.get("aliases", []):
            status, location = first_answer(alias)
            if status not in (301, 302, 303, 307, 308) or location not in (expected, app["install"]):
                problems.append(f"{name}: the old address {alias} should redirect to {app['install']} (answers {status} {location})")
        try:
            script = fetch(expected).decode("utf-8")
        except Exception as error:  # noqa: BLE001
            problems.append(f"{name}: {expected} can't be downloaded ({error})")
            continue
        if "\r" in script:
            problems.append(f"{name}: {expected} has Windows line endings")
        if app.get("served_from") != "raw":
            try:
                listed = fetch(release_url(app["repo"], "install.sh.sha256")).decode().split()[0]
                if listed != hashlib.sha256(script.encode()).hexdigest():
                    problems.append(f"{name}: the latest release's install.sh.sha256 doesn't match its install.sh")
            except Exception as error:  # noqa: BLE001
                problems.append(f"{name}: the latest release has no install.sh.sha256 ({error})")
            status, location = first_answer(f"{app['install']}/install.sh.sha256")
            if location != release_url(app["repo"], "install.sh.sha256"):
                problems.append(f"{name}: {app['install']}/install.sh.sha256 should redirect to the release's checksum")
            image = re.search(r'^DEFAULT_IMAGE="([^"]+)"', script, re.M)
            if not image:
                problems.append(f"{name}: the released installer has no DEFAULT_IMAGE")
            elif not image.group(1).startswith(f"ghcr.io/{ORG}/{app['image']}:"):
                problems.append(f"{name}: the released installer installs {image.group(1)}; make a new release")
            else:
                why = image_is_public(f"ghcr.io/{ORG}/{app['image']}", image.group(1).rsplit(":", 1)[1])
                if why:
                    problems.append(f"{name}: {image.group(1)} can't be pulled by everyone: {why}")
            if app["install"] not in script:
                problems.append(f"{name}: the released installer still tells people another install address")
        else:
            problems += check_pin(app, script)
        check_edge(problems, f"{name}'s installer", script)

    try:
        catalog = json.loads(fetch(A["catalog"]))
    except Exception as error:  # noqa: BLE001
        problems.append(f"Catalog: {A['catalog']} can't be read ({error})")
        catalog = []
    if not isinstance(catalog, list):
        problems.append("Catalog: it isn't a list of apps")
        catalog = []
    by_slug = {key: app for key, app in APPS.items()}
    for entry in catalog:
        slug = entry.get("slug", "?")
        # StudioHub's own entry (its updates) is "_hub", of kind "hub".
        app = APPS["hub"] if slug == "_hub" and entry.get("kind") == "hub" else by_slug.get(slug)
        if app is None:
            problems.append(f"Catalog: {slug!r} isn't one of our apps")
            continue
        image = str(entry.get("image", ""))
        digest = re.fullmatch(rf"ghcr\.io/{re.escape(ORG)}/{re.escape(app['image'])}@(sha256:[0-9a-f]{{64}})", image)
        if not digest:
            problems.append(f"Catalog: {app['name']}'s image is {image}; StudioHub only offers ghcr.io/{ORG}/{app['image']}@sha256:…")
            continue
        why = image_is_public(f"ghcr.io/{ORG}/{app['image']}", digest.group(1))
        if why:
            problems.append(f"Catalog: {app['name']} {entry.get('version')} can't be pulled by everyone: {why}")
    for key, app in APPS.items():
        if key != "hub" and not any(e.get("slug") == key for e in catalog) and key != "astro":
            notes.append(f"Catalog: {app['name']} isn't offered in StudioHub yet")
    for note in notes:
        print(f"  note: {note}")
    return problems


# ---------------------------------------------------------------------------- the website


def htaccess() -> str:
    site = A["site"]
    lines = [
        "# BEGIN StudioApps",
        "# Written by studio-checks (check.py htaccess) from addresses.json. Keep above # BEGIN WordPress.",
        "<IfModule mod_rewrite.c>",
        "RewriteEngine On",
    ]
    for app in APPS.values():
        if "install" not in app:
            continue
        path = app["install"].removeprefix(site + "/")
        lines.append(f"RewriteRule ^{re.escape(path)}/?$ {target(app)} [R=302,L]")
        if app.get("served_from") != "raw":
            lines.append(f"RewriteRule ^{re.escape(path)}/install\\.sh$ {target(app)} [R=302,L]")
            lines.append(
                f"RewriteRule ^{re.escape(path)}/install\\.sh\\.sha256$ {release_url(app['repo'], 'install.sh.sha256')} [R=302,L]"
            )
    lines.append(f"RewriteRule ^catalog\\.json$ {raw_url('studio_hub', 'main', 'catalog/catalog.json')} [R=302,L]")
    edge = TOOLS["edge"]["repo"]
    lines.append(f"RewriteRule ^edge/edge-([0-9.]+)\\.sh$ https://github.com/{ORG}/{edge}/releases/download/v$1/edge-$1.sh [R=302,L]")
    lines += ["</IfModule>", "# END StudioApps"]
    for app in APPS.values():
        for alias in app.get("aliases", []):
            host = alias.removeprefix("https://")
            lines += [
                "",
                f"# {host}: in that subdomain's own folder, as its whole .htaccess.",
                "RewriteEngine On",
                "RewriteCond %{HTTPS} !=on",
                "RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [L,R=301]",
                f"RewriteRule ^(install\\.sh)?$ {app['install']} [R=301,L]",
                f"RewriteRule ^install\\.sh\\.sha256$ {app['install']}/install.sh.sha256 [R=301,L]",
                "RewriteRule ^ - [R=404,L]",
            ]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[0] == "repo":
        problems = check_repo(Path(argv[1]).resolve(), argv[2])
        what = f"{argv[2]} ({Path(argv[1]).resolve().name})"
    elif argv[:1] == ["live"]:
        problems = check_live()
        what = "what's published"
    elif argv[:1] == ["htaccess"]:
        sys.stdout.write(htaccess())
        return 0
    else:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    for problem in problems:
        print(f"  ✗ {problem}")
    if problems:
        print(f"{len(problems)} problem{'s' if len(problems) != 1 else ''} in {what}. The addresses are in addresses.json (studioappsorg/studio-checks).")
        return 1
    print(f"✓ {what}: every address matches addresses.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
