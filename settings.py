"""Which servers this computer manages (~/.config/modcheck/servers.json) and where its files go."""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = Path.home() / ".config/modcheck"
FILE = CONFIG / "servers.json"
KINDS = {"hytale": "Hytale", "mods": "Minecraft: update mods", "report": "Minecraft modpack: report only",
         "homestead": "Homestead modpack"}


def data_dir():
    """Backups and reports: beside the code where they already are, else in the user's data folder."""
    if not getattr(sys, "frozen", False) and (HERE / "backups").is_dir():
        return HERE
    return Path.home() / ".local/share/modcheck"


def key_of(name):
    return re.sub(r"[^a-z0-9]", "", name.lower()) or "server"


def clean(raw):
    """Drop anything unsafe: these values end up in ssh commands that delete and replace files."""
    host, folder = str(raw.get("host", "")).strip(), str(raw.get("crafty_dir", "")).strip().rstrip("/")
    ok = re.fullmatch(r"[\w.@][\w.@-]*", host) and folder.startswith("/")
    found = {"host": host if ok else "", "crafty_dir": folder or "/data/gameservers/crafty", "servers": {}}
    for entry in raw.get("servers", []) if ok else []:
        name, ident, kind = str(entry.get("name", "")).strip(), str(entry.get("id", "")), entry.get("kind")
        if not name or kind not in KINDS or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", ident):
            continue
        key = kind if kind in ("hytale", "homestead") else key_of(name)
        if key not in found["servers"] and (kind in ("hytale", "homestead") or key not in ("hytale", "homestead")):
            found["servers"][key] = {"name": name, "id": ident, "kind": kind}
    return found


def load():
    try:
        return clean(json.loads(FILE.read_text()))
    except (OSError, ValueError, AttributeError):
        return clean({})


def save(host, folder, servers, token=""):
    CONFIG.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"host": host, "crafty_dir": folder, "servers": servers}, indent=1) + "\n")
    if token:
        secret = CONFIG / "crafty-token"
        secret.touch(mode=0o600)
        secret.chmod(0o600)
        secret.write_text(token + "\n")


def selftest():
    one = lambda **e: clean({"host": "me@box", "crafty_dir": "/srv/crafty/", "servers": [e]})["servers"]
    assert list(one(name="Modded Server", id="ab-1", kind="mods")) == ["moddedserver"]
    assert not one(name="x", id="", kind="mods") and not one(name="x", id="../..", kind="homestead")
    assert clean({"host": "-oProxyCommand=x", "crafty_dir": "/a"})["host"] == ""
    assert clean({"host": "box", "crafty_dir": "relative"})["host"] == ""
    print("self-test passed")


if __name__ == "__main__":
    selftest()
