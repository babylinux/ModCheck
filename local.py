#!/usr/bin/env nix-shell
#! nix-shell -i python3 -p python3
"""Check and update the mods of the Prism Launcher instances on this computer.

Usage: local.py [check|--selftest]
"""
import datetime, hashlib, json, os, re, shutil, sys, tempfile, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import minecraft
import modcheck as mc
from modcheck import Problem



def prism_roots():
    """Instance folders of a normal and a Flatpak Prism Launcher, including a moved one."""
    if "MODCHECK_INSTANCES" in os.environ:
        return [Path(os.environ["MODCHECK_INSTANCES"])]
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    roots = []
    for base in (data / "PrismLauncher", Path.home() / ".var/app/org.prismlauncher.PrismLauncher/data/PrismLauncher"):
        try:
            found = re.search(r"^InstanceDir=(.+)$", (base / "prismlauncher.cfg").read_text(), re.M)
        except OSError:
            found = None
        roots.append(base / (found[1].strip() if found else "instances"))
    return roots


def short_name(name):
    """Drop the version Prism adds ("Homestead Homestead 2.0.1"): the page shows it anyway."""
    return re.sub(r"^(.+) \1$", r"\1", re.sub(r"\s+(\[[^]]*\]|\d+(\.\d+)+)$", "", name))


def read_instance(folder):
    game = next((folder / d for d in ("minecraft", ".minecraft") if (folder / d / "mods").is_dir()), None)
    if not game:
        return None
    cfg = dict(line.split("=", 1) for line in (folder / "instance.cfg").read_text().splitlines() if "=" in line)
    parts = json.loads((folder / "mmc-pack.json").read_text())["components"]
    version = {c["uid"]: c.get("version", "") for c in parts}
    return {"name": short_name(cfg.get("name", folder.name)), "dir": game, "game": version.get("net.minecraft", ""),
            "fabric": "net.fabricmc.fabric-loader" in version,
            "pack": cfg.get("ManagedPackVersionName", "") if cfg.get("ManagedPack") == "true" else ""}


def instances():
    found = {}
    for root in prism_roots():
        for folder in sorted(root.glob("*/")):
            try:
                info = read_instance(folder)
            except (OSError, ValueError, KeyError):
                continue  # one broken instance must not stop the app from opening
            if info:
                key = f"local:{folder.name}"
                found[key if key not in found else f"local:{folder}"] = info
    return found


INSTANCES = instances()


def server_of(info):
    """The server this instance plays on, matched by name."""
    return next((k for k, s in minecraft.SERVERS.items() if info["name"].startswith(s["name"])), None)


def running(info):
    """Minecraft runs with the instance's game folder as its working directory."""
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if os.path.samefile(process / "cwd", info["dir"]):
                return True
        except OSError:
            pass
    return False


def live(key):
    return "yes" if running(INSTANCES[key]) else "no", 0


def check(key):
    info = INSTANCES[key]
    if not info["fabric"]:
        raise Problem("Only Fabric instances can be checked.")
    jars = {p.name: hashlib.sha1(p.read_bytes()).hexdigest() for p in (info["dir"] / "mods").glob("*.jar")}
    state = {"jars": jars, "game": info["game"], "running": live(key)[0], "pack": "", "note": ""}
    match = re.search(r"\d+(\.\d+)+", info["pack"])
    server = server_of(info)
    if match:
        state["pack"] = match[0]
        state["note"] = f"This instance is the {info['pack']} modpack."
        if server:
            try:
                theirs = minecraft.scan(server)["pack"]
                state["note"] += (" It matches the server." if theirs == state["pack"] else
                                  f" The server is on {theirs or 'an unknown release'}: change the pack version "
                                  "in Prism to match it.")
            except (Problem, OSError):
                state["note"] += " Could not ask the server for its version."
    return state, minecraft.compare(state), state["note"]


def closed(info):
    if running(info):
        raise Problem("Close Minecraft first; nothing was changed.")


def install(key, rows, confirm=None, say=print):
    info = INSTANCES[key]
    mods = info["dir"] / "mods"
    closed(info)
    with tempfile.TemporaryDirectory() as tmp:
        ready, names = [], {p.name for p in mods.iterdir()}
        for row in rows:
            new, name = row["new"], Path(row["new"]["file"]).name
            old = mods / row["file"]
            if not old.is_file() or hashlib.sha1(old.read_bytes()).hexdigest() != row["sha1"]:
                raise Problem(f"{row['file']} changed since the check; press Check again.")
            others = (names - {row["file"]}) | {n for _, n in ready}
            if name.startswith(".") or not name.endswith(".jar") or name in others:
                raise Problem(f"Cannot use the file name {name!r}; nothing was changed.")
            data = urllib.request.urlopen(urllib.request.Request(new["url"], headers=mc.AGENT), timeout=600).read()
            if hashlib.sha1(data).hexdigest() != new["sha1"]:
                raise Problem(f"{name}: the download is damaged; nothing was changed.")
            (Path(tmp) / name).write_bytes(data)
            ready.append((row, name))
        closed(info)
        folder = mc.BACKUPS / f"local-{datetime.datetime.now():%Y-%m-%d_%H%M%S_%f}"
        folder.mkdir(parents=True)
        changes = [{"old": row["file"], "new": name} for row, name in ready]
        for c in changes:
            shutil.copy2(mods / c["old"], folder / c["old"])
        (folder / "changes.json").write_text(json.dumps({"dir": str(mods), "files": changes}, indent=1))
        for row, name in ready:
            (mods / row["file"]).unlink()
            shutil.move(Path(tmp) / name, mods / name)
            say(f"Installed {row['name']} {row['version']} -> {row['online']}")
    say(f"The old files are in {folder}")


def restore(key, say=print):
    info = INSTANCES[key]
    mods = info["dir"] / "mods"
    closed(info)
    saved = mc.backups_of(str(mods))
    if not saved:
        raise Problem("No backup to restore for this instance.")
    folder = saved[-1].parent
    for c in json.loads(saved[-1].read_text())["files"]:
        (mods / c["new"]).unlink(missing_ok=True)
        shutil.copy2(folder / c["old"], mods / c["old"])
        say(f"Restored {c['old']}")
    saved[-1].rename(folder / "undone.json")  # the next Undo goes one install further back


def selftest():
    real = minecraft.SERVERS
    minecraft.SERVERS = {"homestead": {"name": "Homestead"}, "moddedserver": {"name": "Modded Server"}}
    assert server_of({"name": "Homestead Homestead 2.0.1"}) == "homestead"
    assert server_of({"name": "Modded Server [26.2]"}) == "moddedserver" and server_of({"name": "1.20.1"}) is None
    assert short_name("Homestead Homestead 2.0.1") == "Homestead" and short_name("1.20.1") == "1.20.1"
    assert short_name("Modded Server [26.2]") == "Modded Server"
    minecraft.SERVERS = real
    print("self-test passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
    else:
        for key, info in INSTANCES.items():
            state, rows, note = check(key)
            print(f"{info['name']}: {len(rows)} mods, {sum(r['result'] == 'Update' for r in rows)} updates. {note}")
