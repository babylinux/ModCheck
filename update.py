"""Updates for the packaged app, from the GitHub releases of REPO."""
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

VERSION = "1.0.1"  # raise for every release and tag it v<VERSION>
REPO = "babylinux/ModCheck"  # "account/name"; empty switches updates off
ASSET = "ModCheck-linux-x86_64.tar.gz"
INSTALLED = Path.home() / ".local/opt/modcheck/ModCheck"


def parts(version):
    """ "v1.10.0" -> (1, 10, 0); None when it is not a plain version number."""
    numbers = version.strip().removeprefix("v").split(".")
    return tuple(map(int, numbers)) if all(n.isdecimal() for n in numbers) else None


def pick(release):
    """The download in GitHub's description of a release, if it is newer than this app and can be verified."""
    tag = str(release.get("tag_name", ""))
    if not parts(tag) or parts(tag) <= parts(VERSION):
        return None
    for asset in release.get("assets", []):
        url, digest = asset.get("browser_download_url", ""), asset.get("digest") or ""
        if (asset.get("name") == ASSET and digest.startswith("sha256:")
                and url.startswith(f"https://github.com/{REPO}/releases/download/")):
            return {"version": tag.removeprefix("v"), "url": url, "sha256": digest[7:]}
    return None


def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "modcheck"}), timeout=600)


def check():
    """A newer release, or None. Only a copy put there by install.sh can replace itself."""
    if not (REPO and getattr(sys, "frozen", False) and Path(sys.executable) == INSTALLED):
        return None
    with fetch(f"https://api.github.com/repos/{REPO}/releases/latest") as reply:
        return pick(json.load(reply))


def install(found):
    with tempfile.TemporaryDirectory() as tmp:
        with fetch(found["url"]) as reply:
            data = reply.read()
        if hashlib.sha256(data).hexdigest() != found["sha256"]:
            raise ValueError("The download is damaged; nothing was changed.")
        archive = Path(tmp) / ASSET
        archive.write_bytes(data)
        with tarfile.open(archive) as tar:
            tar.extractall(tmp, filter="data")
        subprocess.run([f"{tmp}/ModCheck/install.sh"], check=True, capture_output=True, timeout=300)


def selftest():
    global REPO
    real, REPO = REPO, "a/b"
    good = {"name": ASSET, "digest": "sha256:ab", "browser_download_url": "https://github.com/a/b/releases/download/v9/x"}
    release = lambda tag="v9.0.0", **change: {"tag_name": tag, "assets": [{**good, **change}]}
    assert pick(release())["version"] == "9.0.0" and pick(release())["sha256"] == "ab"
    assert not pick(release(f"v{VERSION}")) and not pick(release("v0.9")) and not pick(release("nightly"))
    assert not pick(release(digest=None)) and not pick(release(browser_download_url="https://example.com/x"))
    assert parts("1.10.0") > parts("1.9.0")
    REPO = real
    print("self-test passed")


if __name__ == "__main__":
    selftest()
