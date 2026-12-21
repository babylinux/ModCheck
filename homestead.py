#!/usr/bin/env nix-shell
#! nix-shell -i python3 -p python3
"""Update the Homestead server to the newest official server pack.

Usage: homestead.py [plan|update|undo|--selftest]
Follows https://cozystudios.org/homestead/how-to-update-server/ and keeps mods you added.
"""
import datetime, hashlib, io, json, os, re, shlex, sys, tarfile, urllib.request, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import minecraft
import modcheck as mc
from modcheck import Problem

PAGE = "https://cozystudios.org/homestead/server-pack/"
REAL_DIR = minecraft.folder_of("homestead") if "homestead" in minecraft.SERVERS else ""
# A different folder is for testing: the real server is then never stopped or started.
SERVER_DIR = os.environ.get("MODCHECK_HOMESTEAD_DIR", REAL_DIR)
TESTING = SERVER_DIR != REAL_DIR
CACHE = Path.home() / ".cache/modcheck"
REPLACED = ("mods", "config", "kubejs", "scripts", "patchouli_books")  # the official guide's list
BACKED_UP = REPLACED + ("world",)


def newest_pack(page):
    """(version, Google Drive file id) of the newest pack listed on the download page."""
    found = re.findall(r'href="https://drive\.google\.com/file/d/([\w-]+)[^"]*"[^>]*>(?:\s|<[^>]+>)*'
                       r'(?:Download )?Homestead Server Pack (\d+(?:\.\d+)+)', page)
    if not found:
        raise Problem(f"Could not find a server pack link on {PAGE}")
    file_id, version = max(found, key=lambda f: mc.vkey(f[1]))
    return version, file_id


def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=mc.AGENT), timeout=900)


def pack_zip(say):
    version, file_id = newest_pack(fetch(PAGE).read().decode())
    path = CACHE / f"homestead-{version}.zip"
    if not path.exists():
        say(f"Downloading Homestead {version}, about 700 MB...")
        CACHE.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        with fetch(f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t") as r, \
                part.open("wb") as out:
            while chunk := r.read(1 << 20):
                out.write(chunk)
        with zipfile.ZipFile(part) as z:  # Drive answers with a web page when it refuses
            if z.testzip():
                raise Problem("The download is damaged.")
        part.rename(path)
    return version, path


def mod_id(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as jar:
            return json.loads(jar.read("fabric.mod.json"), strict=False)["id"]
    except (KeyError, ValueError, zipfile.BadZipFile):
        return None


def extra_mods(installed, new_jars, official):
    """Names of jars you added: not part of the installed release, and not in the new pack either.
    installed and new_jars are {name: bytes}; official is the installed release's sha1 set."""
    in_new = {mod_id(d) for d in new_jars.values()} - {None}
    return sorted(n for n, d in installed.items()
                  if n not in new_jars and hashlib.sha1(d).hexdigest() not in official and mod_id(d) not in in_new)


def releases():
    """The pack's Modrinth releases; used only to know which files each release shipped."""
    hit = next(h for h in minecraft.modrinth("search?query=homestead&facets=%5B%5B%22project_type:modpack%22%5D%5D")["hits"]
               if h["title"] == "Homestead" and h["author"] == "Tokimi")
    return sorted(minecraft.modrinth(f"project/{hit['project_id']}/version"),
                  key=lambda v: v["date_published"], reverse=True)


def installed_release(hashes):
    """(version, mrpack) of the release whose mods match the server best."""
    best = None
    for v in releases()[:5]:
        data = fetch(next(f for f in v["files"] if f["primary"])["url"]).read()
        pack = zipfile.ZipFile(io.BytesIO(data))
        files = json.loads(pack.read("modrinth.index.json"))["files"]
        official = {f["hashes"]["sha1"] for f in files
                    if f["path"].startswith("mods/") and f.get("env", {}).get("server") != "unsupported"}
        score = len(official & hashes) / len(official)
        if not best or score > best[0]:
            best = score, v["version_number"], pack, official
        if score == 1:
            break
    if not best or best[0] < 0.8:
        raise Problem("Could not tell which Homestead release is installed; nothing was changed.")
    return best[1:]


def check_access():
    """Everything that gets replaced must be writable, or the update would stop half way."""
    if not SERVER_DIR:  # an empty folder name would aim the deletes at the wrong place
        raise Problem("No Homestead server is set up.")
    d = shlex.quote(SERVER_DIR)
    bad = mc.ssh(f"cd {d} && find {' '.join(BACKED_UP)} \\( -type d ! -writable -o ! -readable \\) -print; "
                 "for f in fabric-server-*.jar; do [ -w \"$f\" ] || echo \"$f\"; done").decode().split("\n")
    if any(bad):
        raise Problem(f"Your account cannot read or write {len([b for b in bad if b])} folder(s)/file(s) here. "
                      + mc.access_hint(SERVER_DIR, "-R "))


def share():
    """Crafty runs as the folder's owner but without the users group, so files we create need an ACL."""
    d = shlex.quote(SERVER_DIR)
    mc.ssh(f'cd {d} && o=$(stat -c %U .) && find . -user "$(id -un)" -exec setfacl -m "u:$o:rwX" {{}} + && '
           'find . -user "$(id -un)" -type d -exec setfacl -d -m "u:$o:rwX" {} +')


def pack_tar(files):
    """A tar of {path: bytes}, group-writable so the server's own user can still change the files."""
    out, folders = io.BytesIO(), set()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for path, data in sorted(files.items()):
            parts = path.split("/")
            for i in range(2, len(parts)):  # the top folders stay
                folder = "/".join(parts[:i])
                if folder not in folders:
                    folders.add(folder)
                    info = tarfile.TarInfo(folder)
                    info.type, info.mode = tarfile.DIRTYPE, 0o775
                    tar.addfile(info)
            info = tarfile.TarInfo(path)
            info.size, info.mode = len(data), 0o664
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def unpack(folders, archive):
    """Empty these folders on the server, then fill them from the tar."""
    d = shlex.quote(SERVER_DIR)
    # -m and the two --no- flags: the folders themselves belong to someone else.
    mc.ssh(f"cd {d} && find {' '.join(folders)} -mindepth 1 -delete && umask 002 && "
           "tar xf - -m --no-same-permissions --no-overwrite-dir", archive, timeout=3600)
    share()


def backup(say):
    folder = mc.BACKUPS / f"homestead-{datetime.datetime.now():%Y-%m-%d_%H%M%S}"
    folder.mkdir(parents=True)
    d = shlex.quote(SERVER_DIR)
    data = mc.ssh(f"cd {d} && tar czf - {' '.join(BACKED_UP)} fabric-server-*.jar", timeout=3600)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.getmembers()  # raises if the copy is cut short
    (folder / "server.tar.gz").write_bytes(data)
    (folder / "dir").write_text(SERVER_DIR)
    say(f"Backed up mods, config, scripts and the world to {folder}")
    return folder


def put_back(folder, say):
    data = (folder / "server.tar.gz").read_bytes()
    d = shlex.quote(SERVER_DIR)
    mc.ssh(f"cd {d} && find {' '.join(BACKED_UP)} -mindepth 1 -delete && umask 002 && "
           "tar xzf - -m --no-same-permissions --no-overwrite-dir", data, timeout=3600)
    share()
    say("Put the old mods, config, scripts and world back.")


def stop(say):
    check_access()
    return False if TESTING else minecraft.stop_for_writing("homestead", say)


def update(confirm, say=print, dry=False):
    if not SERVER_DIR:
        raise Problem("No Homestead server is set up.")
    version, path = pack_zip(say)
    d = shlex.quote(SERVER_DIR)
    hashes = {line.split()[0] for line in mc.ssh(f"cd {d} && sha1sum mods/*.jar").decode().splitlines()}
    say("Checking which release is installed, this takes a minute or two...")
    old_version, old_pack, official = installed_release(hashes)
    if old_version == version:
        say(f"Already on Homestead {version}.")
        return
    say(f"Homestead {old_version} -> {version}")
    with zipfile.ZipFile(path) as z:
        new = {n: z.read(n) for n in z.namelist() if n.split("/")[0] in REPLACED and not n.endswith("/")}
        launcher = next(z.read(n) for n in z.namelist() if re.fullmatch(r"fabric-server-[^/]*\.jar", n))
    if any(n.startswith("/") or ".." in n.split("/") for n in new) or not any(n.startswith("mods/") for n in new):
        raise Problem("The server pack does not look right; nothing was changed.")
    stopped = False if dry else stop(say)
    changed = False
    try:
        if dry:
            old_files = mc.ssh(f"cd {d} && tar cf - mods config", timeout=3600)
        else:
            folder = backup(say)
            old_files = (folder / "server.tar.gz").read_bytes()
        with tarfile.open(fileobj=io.BytesIO(old_files)) as tar:
            old = {m.name: tar.extractfile(m).read() for m in tar.getmembers()
                   if m.isfile() and m.name.startswith(("mods/", "config/"))}
        jars = lambda files: {n[5:]: v for n, v in files.items() if n.startswith("mods/") and n.endswith(".jar")
                              and n.count("/") == 1}
        extras = extra_mods(jars(old), jars(new), official)
        new.update({f"mods/{n}": old[f"mods/{n}"] for n in extras})
        shipped = {n.split("/", 1)[1]: old_pack.read(n) for n in old_pack.namelist()
                   if n.startswith(("overrides/config/", "server-overrides/config/")) and not n.endswith("/")}
        edited = sorted(n for n, v in shipped.items() if n in old and old[n] != v)
        say(f"Keeping {len(extras)} mod(s) you added: {', '.join(extras) or 'none'}")
        say(f"{len(edited)} config file(s) differ from the {old_version} pack (by you or by the mods themselves).")
        if dry:
            return
        (folder / "changed-configs.txt").write_text("\n".join(edited) + "\n")
        say(f"They are listed in {folder}/changed-configs.txt; the old copies are in the backup.")
        changed = True
        unpack(REPLACED, pack_tar(new))
        # Same file name as before, so Crafty's start command still works.
        mc.ssh(f"cd {d} && set -- fabric-server-*.jar && [ $# = 1 ] && cat > \"$1\"", launcher)
        say(f"Installed Homestead {version}. Players need {version} too.")
    except BaseException:
        if changed:
            put_back(folder, say)
        if stopped:
            minecraft.control("homestead", "start", say)
        raise
    if not stopped:
        say("Start the server in Crafty and make sure it comes up.")
        return
    try:
        minecraft.control("homestead", "start", say)
        say("Server started.")
    except Problem as e:
        if confirm(f"{e} Put the old pack and world back?"):
            minecraft.control("homestead", "stop", say)
            put_back(folder, say)
            minecraft.control("homestead", "start", say)
        else:
            say(str(e))


def undo(say=print):
    saved = sorted(f for f in mc.BACKUPS.glob("homestead-*") if (f / "dir").read_text() == SERVER_DIR)
    if not saved:
        raise Problem("No pack update to undo.")
    stopped = stop(say)
    put_back(saved[-1], say)
    if stopped:
        minecraft.control("homestead", "start", say)


def selftest():
    def jar(mid, extra=""):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("fabric.mod.json", json.dumps({"id": mid, "x": extra}))
        return out.getvalue()
    old_a, dropped, mine, newer_mine = jar("a"), jar("gone"), jar("mine"), jar("b", "1")
    installed = {"a-1.jar": old_a, "gone.jar": dropped, "mine.jar": mine, "b-1.jar": newer_mine}
    official = {hashlib.sha1(d).hexdigest() for d in (old_a, dropped)}
    assert extra_mods(installed, {"a-2.jar": jar("a", "2"), "b-2.jar": jar("b", "2")}, official) == ["mine.jar"]
    page = '<a href="https://drive.google.com/file/d/AA/view">Homestead Server Pack 2.0.1</a>' \
           '<a href="https://drive.google.com/file/d/B-b/view?usp=sharing"><b>Homestead Server Pack 2.0.2</b></a>'
    assert newest_pack(page) == ("2.0.2", "B-b")
    with tarfile.open(fileobj=io.BytesIO(pack_tar({"config/x/y.json": b"1"}))) as tar:
        assert [(m.name, m.mode) for m in tar] == [("config/x", 0o775), ("config/x/y.json", 0o664)]
    print("self-test passed")


def main(argv):
    command = argv[0] if argv else "plan"
    yes = lambda q: input(f"{q} [y/N] ").strip().lower() == "y"
    if command == "--selftest":
        selftest()
    elif command == "plan":
        update(yes, dry=True)
    elif command == "update":
        if yes(f"Update {SERVER_DIR}?"):
            update(yes)
    elif command == "undo":
        if yes("Put the old pack AND world back? Anything built since is lost."):
            undo()
    else:
        print(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (Problem, OSError) as e:
        sys.exit(f"Problem: {e}")
