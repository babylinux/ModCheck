#!/usr/bin/env nix-shell
#! nix-shell -i python3 -p "python3.withPackages (p: [ p.pyside6 ])"
"""Check, update and restore the mods of the Hytale server.

Usage: modcheck.py [check|apply|restore [NAME]|clean|stop|start|auto|gui|--selftest]
"""
import datetime, hashlib, html, http.client, io, json, os, re, shlex, shutil
import ssl, subprocess, sys, tarfile, tempfile, time, urllib.request, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import settings

CONFIG = settings.CONFIG
DATA = settings.data_dir()


def downloads_dir():
    """The desktop's Downloads folder, which is not called that in every language."""
    try:
        found = re.search(r'^XDG_DOWNLOAD_DIR="(.+)"', (Path.home() / ".config/user-dirs.dirs").read_text(), re.M)
    except OSError:
        found = None
    return Path(found[1].replace("$HOME", str(Path.home()))) if found else Path.home() / "Downloads"


DOWNLOADS = downloads_dir()
UPDATES = "Hytale Mod Updates"  # your folder inside Downloads
BACKUPS = DATA / "backups"
SETUP = settings.load()
HOST, CRAFTY = SETUP["host"], SETUP["crafty_dir"]
SERVER_ID = SETUP["servers"].get("hytale", {}).get("id", "")
REAL_DIR = f"{CRAFTY}/servers/{SERVER_ID}" if SERVER_ID else ""
# A different folder is for testing: the real server is then never stopped or started.
SERVER_DIR = os.environ.get("MODCHECK_SERVER_DIR", REAL_DIR)
TESTING = SERVER_DIR != REAL_DIR
CRAFTY_JARS = ("nitrado-query.jar", "nitrado-webserver.jar")
AGENT = {"User-Agent": "modcheck"}


class Problem(Exception):
    pass


# ---------- versions ----------

def vkey(version):
    m = re.match(r"\D*(\d+(?:\.\d+)*)(.*)", version or "")
    if not m:
        return None
    nums = [int(n) for n in m[1].split(".")]
    rest = m[2].lower()
    pre = bool(re.match(r"-?(pre|alpha|beta|rc)", rest))
    build = re.match(r"-(\d+)$", rest)
    return (tuple(nums + [0] * (4 - len(nums))), 0 if pre else 1, int(build[1]) if build else 0)


def file_version(name):
    m = re.search(r"\d+(?:\.\d+)+(?:-(?:pre|alpha|beta|rc)[.\d]*|-\d{2,}(?![.\d]))?", name.rsplit(".", 1)[0])
    return m[0] if m else None


def newer(a, b):
    return bool(vkey(a) and vkey(b) and vkey(a) > vkey(b))


def allows(required, server):
    """Does a manifest's ServerVersion accept this server? Mirrors the server's own warnings."""
    required = (required or "").strip()
    if required in ("", "*") or re.match(r"\d{4}\.\d\d\.\d\d-", required):
        return True
    have = vkey(server)[0]
    for part in required.split():
        m = re.match(r"(>=|<=|>|<|\^|~|=)?(.+)", part)
        op, key = m[1] or "^", vkey(m[2])
        if not key:
            return False
        want = key[0]
        if op in ("^", "~", "="):  # a bare version means "this minor release or later"
            ok = have >= want and have[:2] == want[:2]
        else:
            ok = {">=": have >= want, "<=": have <= want, ">": have > want, "<": have < want}[op]
        if not ok:
            return False
    return True


# ---------- the server ----------

def ssh(script, data=None, timeout=300):
    """Run a shell script on the server host; returns its output as bytes."""
    if not HOST:
        raise Problem("No server is set up. Press Servers in the sidebar to add one.")
    args = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", HOST]
    args += [script] if data is not None else ["bash -s"]
    r = subprocess.run(args, input=data if data is not None else script.encode(),
                       capture_output=True, timeout=timeout)
    if r.returncode:
        raise Problem(f"SSH to {HOST} failed: {r.stderr.decode(errors='replace').strip()[-300:]}")
    return r.stdout


def parse_manifest(text):
    try:
        m = json.loads(text.lstrip("﻿"), strict=False)
    except ValueError:
        m = dict(re.findall(r'"(Group|Name|Version|ServerVersion)"\s*:\s*"([^"]*)"', text)[::-1])
    return {k: str(m.get(k, "")) for k in ("Group", "Name", "Version", "ServerVersion")}


SCAN = r"""
cd {dir} || exit 1
for f in mods/*.jar mods/*.zip; do
  [ -f "$f" ] || continue
  printf '@@MOD\t%s\t%s\t%s\n' "${{f#mods/}}" "$(stat -c %s "$f")" "$(sha1sum "$f" | cut -d' ' -f1)"
  unzip -p "$f" manifest.json 2>/dev/null; echo
  printf '@@ICON\t%s\n' "$(unzip -p "$f" icon.png 2>/dev/null | head -c 500000 | base64 -w0)"
done
printf '@@SERVER\t%s\n' "$(unzip -p {real}/Server/HytaleServer.jar META-INF/MANIFEST.MF | tr -d '\r' | sed -n 's/^Implementation-Version: //p')"
# If other users' processes are hidden we cannot tell whether the server runs.
if ! ps -eo user= | grep -qx root; then run=unknown
elif ps -eo args= | grep -q '[H]ytaleServer.jar'; then run=yes; else run=no; fi
printf '@@RUNNING\t%s\n' "$run"
[ -w mods ] && printf '@@WRITABLE\t1\n'
log=$(ls -t {real}/logs/*_server.log 2>/dev/null | head -1)
printf '@@LOG\t%s\n' "${{log##*/}}"
[ -n "$log" ] && grep -E "Universe\|P\] (Adding|Removing) player|Failed to (setup|load|start|enable)|Hytale Server Booted" "$log"
true
"""


def scan():
    out = ssh(SCAN.format(dir=shlex.quote(SERVER_DIR), real=REAL_DIR)).decode(errors="replace")
    state = {"mods": [], "server": "", "running": "unknown", "writable": False, "log": "", "loglines": []}
    mod, section = None, None
    for line in out.splitlines():
        tag, *rest = line.split("\t")
        if tag == "@@MOD":
            mod = {"file": rest[0], "size": int(rest[1]), "sha1": rest[2], "text": []}
            state["mods"].append(mod)
            section = "mod"
        elif tag == "@@ICON":
            mod["icon"] = rest[0] if rest else ""
        elif tag in ("@@SERVER", "@@RUNNING", "@@LOG"):
            state[tag[2:].lower()] = rest[0] if rest else ""
            section = "log" if tag == "@@LOG" else None
        elif tag == "@@WRITABLE":
            state["writable"] = True
        elif section == "mod":
            mod["text"].append(line)
        elif section == "log":
            state["loglines"].append(line)
    for m in state["mods"]:
        m.update(parse_manifest("\n".join(m.pop("text"))))
        m["key"] = f"{m['Group']}:{m['Name']}"
    if not vkey(state["server"]):
        raise Problem("Could not read the server's Hytale version.")
    return state


def players_online(loglines):
    online = set()
    for line in loglines:
        if m := re.search(r"\[Universe\|P\] Adding player '(.+?) \(", line):
            online.add(m[1])
        elif m := re.search(r"\[Universe\|P\] Removing player '(.+?)' \(", line):
            online.discard(m[1])
    return online


LIVE = r"""
if ! ps -eo user= | grep -qx root; then run=unknown
elif ps -eo args= | grep -q '[H]ytaleServer.jar'; then run=yes; else run=no; fi
printf '%s\n' "$run"
log=$(ls -t {real}/logs/*_server.log 2>/dev/null | head -1)
[ -n "$log" ] && grep -E "Universe\|P\] (Adding|Removing) player" "$log"
true
"""


def live():
    """Running state and player count only: cheap enough to ask every few seconds."""
    running, *lines = ssh(LIVE.format(real=REAL_DIR), timeout=30).decode(errors="replace").splitlines()
    return running, len(players_online(lines)) if running == "yes" else 0


def failed_mods(loglines):
    return {m[1] for line in loglines if (m := re.search(r"Failed to \w+ plugin (\S+)", line))}


# ---------- online listings ----------

def access_hint(directory, flags=""):
    """The command the folder's owner has to run so that this account may change it."""
    owner, me = ssh(f"stat -c %U {shlex.quote(directory)}; id -un").decode().split()
    default = f" -m d:u:{me}:rwX" if flags else ""
    return f"On {HOST}, as {owner}, run:\nsetfacl {flags}-m u:{me}:rwX{default} {directory}"


def secret(name):
    path = CONFIG / name
    return path.read_text().strip() if path.exists() else ""


def get_json(url, headers=None):
    req = urllib.request.Request(url, headers={**AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=40) as r:
        if r.status == 202:
            raise Problem("listing is still being fetched, try again in a minute")
        return json.load(r)


def listed_files(mod_id):
    """Newest first. CurseForge's official API with a key, the CFWidget copy without."""
    key = secret("curseforge-key")
    if key:
        data = get_json(f"https://api.curseforge.com/v1/mods/{mod_id}/files?pageSize=50", {"x-api-key": key})["data"]
        files = [{"id": f["id"], "name": f["fileName"], "size": f["fileLength"], "date": f["fileDate"],
                  "release": f["releaseType"] == 1, "games": f["gameVersions"], "url": f.get("downloadUrl"),
                  "sha1": next((h["value"] for h in f["hashes"] if h["algo"] == 1), None)} for f in data]
    else:
        data = get_json(f"https://api.cfwidget.com/{mod_id}")["files"]
        files = [{"id": f["id"], "name": f["name"], "size": f["filesize"], "date": f["uploaded_at"],
                  "release": f["type"] == "release", "games": f["versions"], "url": None, "sha1": None}
                 for f in data]
    return sorted(files, key=lambda f: f["date"], reverse=True)


def ahead(version, server):
    """Is this a later minor version of Hytale than the server's?"""
    return bool(vkey(version)) and vkey(version)[0][:2] > vkey(server)[0][:2]


def too_new(required, server):
    """Was the mod built for a later Hytale than the server runs?"""
    first = re.match(r"\s*(?:>=|>|\^|~|=)?\s*(\d+\.\d+[^\s]*)", required or "")
    return bool(first) and not re.match(r"\d{4}\.", first[1]) and ahead(first[1], server)


def only_ahead(f, server):
    tags = [g for g in f["games"] if vkey(g)]
    return bool(tags) and all(ahead(g, server) for g in tags)


def prerelease(files, server):
    """The newest file built only for a later Hytale, for information."""
    return next((f for f in files if only_ahead(f, server)), None)


def choose(files, server):
    """The newest release marked for this Hytale version, else the newest release, else the newest.
    Files built only for a later Hytale are never chosen."""
    minor = ".".join(server.split(".")[:2])
    files = [f for f in files if not only_ahead(f, server)]
    releases = [f for f in files if f["release"]] or files
    return next((f for f in releases if minor in f["games"]), releases[0] if releases else None)


def judge(mod, best):
    if not best:
        return "no files listed"
    if (best["sha1"] and best["sha1"] == mod["sha1"]) or (not best["sha1"] and best["size"] == mod["size"]):
        return "Current"
    online = file_version(best["name"])
    if online is None:
        return "Update"  # the version number is checked again on the downloaded file
    if newer(online, mod["Version"]):
        return "Update"
    return "Listing is behind" if newer(mod["Version"], online) else "Current"


def known_mods():
    """CurseForge pages by mod: the shipped list, plus your own additions."""
    known = json.loads((HERE / "mods.json").read_text())
    extra = CONFIG / "mods.json"
    return {**known, **json.loads(extra.read_text())} if extra.exists() else known


def check():
    state = scan()
    known = known_mods()
    rows = []
    for mod in state["mods"]:
        info = known.get(mod["key"], {})
        row = {**mod, "page": info.get("url", ""), "online": "", "games": "", "best": None, "pre": "",
               "server": state["server"]}
        if info.get("own"):
            row["result"] = "CrossroadsLogin"
        elif not info.get("id"):
            row["result"] = "No page: add it to mods.json"
        else:
            try:
                files = listed_files(info["id"])
                best, pre = choose(files, state["server"]), prerelease(files, state["server"])
                if pre:
                    tags = "/".join(g for g in pre["games"] if vkey(g))
                    row["pre"] = f"{file_version(pre['name']) or pre['date'][:10]} ({tags})"
                row["result"] = judge(mod, best)
                if best and too_new(mod["ServerVersion"], state["server"]):
                    row["result"] = "Wrong version"
                if best:
                    row["best"] = best
                    row["online"] = file_version(best["name"]) or f"file of {best['date'][:10]}"
                    row["games"] = "/".join(g for g in best["games"] if g[:1].isdigit()) or "/".join(best["games"])
                    if row["result"] in ("Update", "Wrong version"):
                        row["page"] += f"/files/{best['id']}"
            except (Problem, OSError, KeyError, ValueError) as e:
                row["result"] = f"Lookup failed: {e}"
        rows.append(row)
    mark_old_copies(rows)
    write_report(state, rows)
    return state, rows


def write_report(state, rows):
    DATA.mkdir(parents=True, exist_ok=True)
    cells = lambda r: [html.escape(str(x)) for x in (r["Name"], r["Version"], r["online"], r["games"], r["result"])]
    link = lambda r: f'<a href="{html.escape(r["page"])}">Download page</a>' if r["page"] else ""
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in cells(r) + [link(r)]) + "</tr>" for r in rows)
    source = "CurseForge" if secret("curseforge-key") else "CFWidget (a copy of CurseForge that can lag)"
    (DATA / "report.html").write_text(
        "<!DOCTYPE html><meta charset=utf-8><title>Hytale mods</title><style>body{font-family:sans-serif}"
        "table{border-collapse:collapse}td,th{border:1px solid #999;padding:4px 8px}</style>"
        f"<h1>Hytale {html.escape(state['server'])} mods</h1><p>Checked {datetime.datetime.now():%Y-%m-%d %H:%M}"
        f" against {source}.</p><table><tr><th>Mod<th>On server<th>Newest online<th>For Hytale<th>Result"
        f"<th>Download</tr>{body}</table>")


# ---------- where new files come from ----------

def read_jar(path):
    with zipfile.ZipFile(path) as z:
        return parse_manifest(z.read("manifest.json").decode(errors="replace"))


def downloaded(server):
    """Newest version of each mod in ~/Downloads or its updates folder, by the name inside the file."""
    found = {}
    for path in [p for d in (DOWNLOADS, DOWNLOADS / UPDATES) for p in [*d.glob("*.jar"), *d.glob("*.zip")]]:
        try:
            m = read_jar(path)
        except (OSError, KeyError, zipfile.BadZipFile):
            continue
        if too_new(m["ServerVersion"], server):
            continue
        key = f"{m['Group']}:{m['Name']}"
        if vkey(m["Version"]) and (key not in found or newer(m["Version"], found[key][1])):
            found[key] = (path, m["Version"])
    return found


def mark_old_copies(rows):
    """A second, older jar of an installed mod is leftover, not something to update."""
    for r in rows:
        if any(o["key"] == r["key"] and newer(o["Version"], r["Version"]) for o in rows):
            r["result"] = "Old duplicate"


def candidates(rows):
    local, out = downloaded(rows[0]["server"]) if rows else {}, []
    for r in rows:
        if r["result"] == "Old duplicate":
            continue
        path, version = local.get(r["key"], (None, None))
        wrong = r["result"] == "Wrong version"  # going back to an older number is the fix
        have = path is not None and (version != r["Version"] if wrong else newer(version, r["Version"]))
        best = r["best"]
        remote = r["result"] in ("Update", "Wrong version") and best and best["url"]
        # A download the user already made wins unless CurseForge clearly has something newer.
        if have and not (remote and newer(file_version(best["name"]), version)):
            out.append({"row": r, "path": path, "version": version, "release": None, "from": "Downloads"})
        elif remote:
            out.append({"row": r, "path": None, "version": r["online"], "release": best["release"],
                        "from": "CurseForge"})
    return out


def fetch(cand, tmp):
    """Get the file locally and confirm it really is a newer copy of that mod."""
    row = cand["row"]
    if cand["path"] is None:
        best = row["best"]
        req = urllib.request.Request(best["url"], headers=AGENT)
        data = urllib.request.urlopen(req, timeout=300).read()
        if best["sha1"] and hashlib.sha1(data).hexdigest() != best["sha1"]:
            raise Problem(f"{row['Name']}: download is damaged (checksum differs)")
        cand["path"] = tmp / Path(best["name"]).name
        cand["path"].write_bytes(data)
    name = cand["path"].name
    if name.startswith(".") or not name.lower().endswith((".jar", ".zip")):
        raise Problem(f"{row['Name']}: unexpected file name {name!r}")
    m = read_jar(cand["path"])
    if f"{m['Group']}:{m['Name']}" != row["key"]:
        raise Problem(f"{name} is not {row['key']}")
    if not newer(m["Version"], row["Version"]):
        raise Problem(f"{row['Name']}: the file is {m['Version']}, not newer than {row['Version']}")
    cand.update(name=name, version=m["Version"], required=m["ServerVersion"])
    return cand


def auto_blocker(cand, server):
    """Why an unattended run must not install this file, or None."""
    if not cand["release"]:
        return "not confirmed as a full release on CurseForge"
    if not allows(cand["required"], server):
        return f"made for Hytale {cand['required']}"
    if vkey(cand["version"])[0][0] != vkey(cand["row"]["Version"])[0][0]:
        return "big version jump"
    return None


# ---------- Crafty ----------

def address():
    """The host's network name: HOST may be an ssh alias or user@name."""
    out = subprocess.run(["ssh", "-G", HOST], capture_output=True, text=True, timeout=30).stdout
    return next((l.split()[1] for l in out.splitlines() if l.startswith("hostname ")), HOST)


class Crafty:
    def __init__(self, server_id=SERVER_ID):
        self.server_id = server_id
        self.token = secret("crafty-token")
        if not self.token or TESTING:
            raise Problem("No Crafty key: stop and start the server in Crafty yourself "
                          f"(to let this tool do it, save a key in {CONFIG}/crafty-token).")
        # The certificate is read over SSH, so the key is only ever sent to that exact server.
        pem = ssh(f"cat {shlex.quote(CRAFTY + '/config/web/certs/commander.cert.pem')}").decode()
        self.cert = ssl.PEM_cert_to_DER_cert(pem[pem.index("-----BEGIN"):].strip())

    def call(self, method, path):
        context = ssl.create_default_context()
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        conn = http.client.HTTPSConnection(address(), 8443, context=context, timeout=60)
        try:
            conn.connect()
            if conn.sock.getpeercert(True) != self.cert:
                raise Problem("Crafty's certificate does not match; nothing was sent.")
            conn.request(method, f"/api/v2/servers/{self.server_id}/{path}",
                         headers={**AGENT, "Authorization": f"Bearer {self.token}"})
            r = conn.getresponse()
            body = r.read()
            if r.status != 200:
                raise Problem(f"Crafty answered {r.status} to {path}: check the key's permissions.")
            return json.loads(body)
        finally:
            conn.close()


def control(action, say=print):
    """'stop' or 'start' the Hytale server and wait until it has happened."""
    crafty = Crafty()
    before = scan()["log"] if action == "start" else None
    crafty.call("POST", f"action/{action}_server")
    say(f"Asked Crafty to {action} the server, waiting...")
    for _ in range(60):
        time.sleep(5)
        state = scan()
        if action == "stop" and state["running"] == "no":
            return state
        if action == "start" and state["log"] != before and any("Booted" in x for x in state["loglines"]):
            time.sleep(10)  # plugins report failures just after booting
            return scan()
    raise Problem(f"The server did not {action} within 5 minutes; check Crafty.")


# ---------- install and restore ----------

def upload(path, name, directory=None):
    q = shlex.quote
    directory = directory or SERVER_DIR
    part, final = f"{directory}/mods/.{name}.part", f"{directory}/mods/{name}"
    data = path.read_bytes()
    out = ssh(f"cat > {q(part)} && chmod 664 {q(part)} && sha1sum {q(part)}", data=data).decode()
    if out.split()[:1] != [hashlib.sha1(data).hexdigest()]:
        ssh(f"rm -f {q(part)}")
        raise Problem(f"Upload of {name} was damaged; the old file is still there.")
    ssh(f"mv -f {q(part)} {q(final)}")


def remove(name, directory=None):
    ssh(f"rm -f {shlex.quote(f'{directory or SERVER_DIR}/mods/{name}')}")


def ready_to_write(state, say):
    """Make sure the mod files may be changed. Returns True if this stopped the server."""
    if not state["writable"]:
        raise Problem("Your account cannot write to the server's mods folder yet. "
                      + access_hint(f"{REAL_DIR}/mods"))
    if TESTING or state["running"] == "no":
        return False
    if state["running"] == "unknown":
        raise Problem("Cannot tell whether the server is running; nothing was changed.")
    control("stop", say)
    return True


def backup(say, directory=None):
    folder = BACKUPS / f"{datetime.datetime.now():%Y-%m-%d_%H%M%S}"
    folder.mkdir(parents=True)
    data = ssh(f"cd {shlex.quote(directory or SERVER_DIR)} && tar czf - mods", timeout=1800)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.getmembers()  # raises if the copy is cut short
    (folder / "mods.tar.gz").write_bytes(data)
    say(f"Backed up the mods folder to {folder}")
    return folder


def backups_of(directory):
    """changes.json of every backup taken from that server folder, oldest first."""
    return [p for p in sorted(BACKUPS.glob("*/changes.json")) if json.loads(p.read_text())["dir"] == directory]


def put_back(folder, say, directory=None):
    changes = json.loads((folder / "changes.json").read_text())["files"]
    with tarfile.open(folder / "mods.tar.gz") as tar, tempfile.TemporaryDirectory() as tmp:
        for c in changes:
            old = Path(tmp) / c["old"]
            old.write_bytes(tar.extractfile(f"mods/{c['old']}").read())
            upload(old, c["old"], directory)
            if c["new"] != c["old"]:
                remove(c["new"], directory)
            say(f"Restored {c['old']}")


def restore(name=None, say=print, start=False):
    saved = backups_of(SERVER_DIR)
    if name:
        saved = [p for p in saved if p.parent.name == name]
    if not saved:
        raise Problem("No backup to restore.")
    folder = saved[-1].parent
    state = scan()
    stopped = ready_to_write(state, say)
    put_back(folder, say)
    if stopped or start:
        control("start", say)


def server_name(key, name):
    """Crafty's server update rewrites these two under its own names; any other name
    leaves a second copy, and Hytale will not start with two."""
    fixed = key.lower().replace(":", "-") + ".jar"
    return fixed if fixed in CRAFTY_JARS else name


def install(cands, confirm, say=print, auto=False):
    """confirm(question) -> bool. With auto=True anything doubtful is skipped instead of asked."""
    with tempfile.TemporaryDirectory() as tmp:
        state = scan()
        ready = []
        for c in cands:
            try:
                fetch(c, Path(tmp))
            except (Problem, OSError, KeyError, zipfile.BadZipFile) as e:
                say(f"Skipped: {e}")
                continue
            why = auto_blocker(c, state["server"]) if auto else None
            if why:
                say(f"Skipped {c['row']['Name']} {c['version']}: {why}")
                continue
            if not auto and not allows(c["required"], state["server"]) and not confirm(
                    f"{c['row']['Name']} {c['version']} is marked for Hytale {c['required']}, "
                    f"the server is {state['server']}. Install anyway?"):
                continue
            c["name"] = server_name(c["row"]["key"], c["name"])
            others = {m["file"] for m in state["mods"]} - {c["row"]["file"]}
            if c["name"] in others:
                say(f"Skipped {c['name']}: another mod already uses that file name")
                continue
            ready.append(c)
        if not ready:
            say("Nothing to install.")
            return []
        broken_before = failed_mods(state["loglines"])
        stopped = ready_to_write(state, say)
        folder = backup(say)
        changes = []
        try:
            for c in ready:
                old = c["row"]["file"]
                changes.append({"old": old, "new": c["name"]})
                (folder / "changes.json").write_text(json.dumps({"dir": SERVER_DIR, "files": changes}, indent=1))
                upload(c["path"], c["name"])
                if c["name"] != old:
                    remove(old)
                say(f"Installed {c['row']['Name']} {c['row']['Version']} -> {c['version']}")
        except Exception:
            say(f"Install failed part way. To undo: {HERE}/modcheck.py restore {folder.name}")
            raise
    if stopped:
        try:
            broke = failed_mods(control("start", say)["loglines"]) - broken_before
            problem = broke and f"These mods now fail to start: {', '.join(broke)}."
        except Problem as e:
            problem = str(e)
        if problem and (auto or confirm(f"{problem} Put the old files back?")):
            restore(folder.name, say, start=True)
            say("Old files restored.")
        elif problem:
            say(problem)
        else:
            say("Server started; no new mod failures.")
    elif not TESTING:
        say("Start the server in Crafty, then run a check.")
    say(f"To undo: {HERE}/modcheck.py restore {folder.name}")
    return ready


def notify(text):
    print(text, flush=True)
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "Hytale mods", text], check=False)


def crafty_copies(rows):
    """Crafty's server update re-adds these two under fixed names; spare ones are those
    where another jar of the same mod is at least as new."""
    return [r["file"] for r in rows if r["file"] in CRAFTY_JARS and any(
        o["key"] == r["key"] and o["file"] not in CRAFTY_JARS and not newer(r["Version"], o["Version"])
        for o in rows)]


def clean(state, rows, say=print):
    spare = crafty_copies(rows)
    if not spare:
        return
    if state["running"] == "yes" and (players_online(state["loglines"]) or not secret("crafty-token")):
        say(f"Left {', '.join(spare)}: players are online or there is no Crafty key.")
        return
    stopped = ready_to_write(state, say)
    try:
        backup(say)  # no changes.json, so Undo still means the last mod update
        for name in spare:
            remove(name)
            say(f"Removed Crafty's spare copy {name}")
    finally:
        if stopped:
            control("start", say)


def auto():
    state, rows = check()
    if crafty_copies(rows):
        clean(state, rows)
        state, rows = check()
    cands = candidates(rows)
    updates = sum(r["result"] == "Update" for r in rows)
    reason = None
    if not secret("curseforge-key"):
        reason = "no CurseForge key yet"
    elif not state["writable"]:
        reason = "no write access to the server's mods folder"
    elif state["running"] == "unknown":
        reason = "cannot tell whether the server is running"
    elif state["running"] == "yes" and players_online(state["loglines"]):
        reason = "players are online"
    elif state["running"] == "yes" and not secret("crafty-token"):
        reason = "no Crafty key, so the server cannot be stopped"
    if reason:
        notify(f"{updates} mod update(s) listed, none installed: {reason}.")
        return
    lines = []
    done = install(cands, lambda q: False, lambda s: (lines.append(s), print(s, flush=True)), auto=True)
    notify(f"Installed {len(done)} of {updates} mod update(s).\n" + "\n".join(lines[-6:]))


# ---------- command line ----------

def table(rows):
    head = ("Mod", "On server", "Newest online", "For", "Result", "Download page")
    data = [head] + [(r["Name"], r["Version"], r["online"], r["games"], r["result"], r["page"]) for r in rows]
    width = [max(len(str(row[i])) for row in data) for i in range(len(head))]
    return "\n".join("  ".join(str(v).ljust(w) for v, w in zip(row, width)).rstrip() for row in data)


def selftest():
    assert newer("1.7.0", "1.5.1") and newer("8.0.0", "8.0.0-pre.1") and newer("1.10.0", "1.9.9")
    assert newer("2026.2.20-970", "2026.2.18-85412") and not newer("1.1.2", "1.1.2")
    assert file_version("nitrado-query-1.1.2-0.7.7.jar") == "1.1.2"
    assert file_version("Overstacked-2026.2.20-970.jar") == "2026.2.20-970"
    assert file_version("cali19's Traveling Mounts 1.1.2.zip") == "1.1.2"
    assert file_version("RepairBench.jar") is None
    assert allows("0.8.0", "0.8.1") and allows("^0.8.0", "0.8.1") and allows(">=0.6.5 <=0.9.0", "0.8.1")
    assert not allows("~0.7.7", "0.8.1") and not allows(">=0.7.0 <0.8.0", "0.8.1") and allows("*", "0.8.1")
    assert too_new(">=0.9.0-pre.1 <0.10.0", "0.8.2") and not too_new("0.8.0", "0.8.2")
    assert not too_new("~0.7.7", "0.8.2") and not too_new("2026.02.19-1a311a592", "0.8.2") and not too_new("*", "0.8.2")
    f = lambda v, game: {"name": f"m-{v}.jar", "games": [game], "release": True}
    assert choose([f("1.7.2", "0.9"), f("1.7.1", "0.8")], "0.8.2")["name"] == "m-1.7.1.jar"
    assert choose([f("1.7.2", "0.9")], "0.8.2") is None
    assert prerelease([f("1.7.2", "0.9"), f("1.7.1", "0.8")], "0.8.2")["name"] == "m-1.7.2.jar"
    assert players_online(["[Universe|P] Adding player 'A (x)", "[Universe|P] Adding player 'B (y)",
                           "[Universe|P] Removing player 'A' (x)"]) == {"B"}
    row = {"Version": "7.0.2"}
    ok = {"row": row, "release": True, "required": "^0.8.0", "version": "7.1.0"}
    assert auto_blocker(ok, "0.8.1") is None
    assert auto_blocker({**ok, "version": "8.0.3"}, "0.8.1") == "big version jump"
    assert auto_blocker({**ok, "release": None}, "0.8.1") and auto_blocker({**ok, "required": "~0.7.7"}, "0.8.1")
    j = lambda file, v: {"file": file, "key": "N:Q", "Version": v}
    assert crafty_copies([j("nitrado-query.jar", "1.1.1"), j("nitrado-query-1.1.2.jar", "1.1.2")]) == ["nitrado-query.jar"]
    assert crafty_copies([j("nitrado-query.jar", "1.2.0"), j("nitrado-query-1.1.2.jar", "1.1.2")]) == []
    assert crafty_copies([j("nitrado-query.jar", "1.1.1")]) == []
    assert server_name("Nitrado:WebServer", "nitrado-webserver-1.1.5.jar") == "nitrado-webserver.jar"
    assert server_name("N:Q", "q-1.jar") == "q-1.jar"
    print("self-test passed")


def main(argv):
    command = argv[0] if argv else "check"
    yes = lambda q: input(f"{q} [y/N] ").strip().lower() == "y"
    if command == "--selftest":
        selftest()
    elif command == "check":
        state, rows = check()
        print(f"Hytale server {state['server']}\n\n{table(rows)}\n\nSaved with links: {DATA}/report.html")
    elif command == "apply":
        cands = candidates(check()[1])
        if not cands:
            print(f"No newer files available. Put them in ~/Downloads/{UPDATES}, or add a CurseForge key.")
            return
        for i, c in enumerate(cands, 1):
            print(f"{i:3}. {c['row']['Name']}: {c['row']['Version']} -> {c['version']} (from {c['from']})")
        picked = input("Numbers to install (e.g. 1 3), 'all', or Enter to cancel: ").split()
        if picked != ["all"]:
            picked = [int(n) for n in picked if n.isdigit()]
            cands = [c for i, c in enumerate(cands, 1) if i in picked]
        if picked:
            install(cands, yes)
    elif command == "restore":
        if yes("Put the old mod files back?"):
            restore(argv[1] if len(argv) > 1 else None)
    elif command in ("stop", "start"):
        control(command)
    elif command == "clean":
        clean(*check())
    elif command == "auto":
        auto()
    elif command == "gui":
        sys.modules["modcheck"] = sys.modules[__name__]
        import gui
        gui.run()
    else:
        print(__doc__)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    try:
        main(sys.argv[1:])
    except (Problem, OSError, subprocess.TimeoutExpired) as e:
        if sys.argv[1:2] == ["auto"]:
            notify(f"Mod update stopped: {e}")
        sys.exit(f"Problem: {e}")
