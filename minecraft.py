#!/usr/bin/env nix-shell
#! nix-shell -i python3 -p "python3.withPackages (p: [ p.pyside6 ])"
"""Check and update the Minecraft servers' mods from Modrinth.

Usage: minecraft.py [check|restore <server>|--selftest]
"""
import datetime, hashlib, html, json, re, shlex, sys, tempfile, time, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import modcheck as mc
from modcheck import Problem

SERVERS_DIR = f"{mc.CRAFTY}/servers"
# install=False: a modpack, whose mods are only reported, never changed one by one.
SERVERS = {key: {"name": s["name"], "id": s["id"], "install": s["kind"] == "mods"}
           for key, s in mc.SETUP["servers"].items() if key != "hytale"}


def folder_of(server):
    return f"{SERVERS_DIR}/{SERVERS[server]['id']}"


SCAN = r"""
cd {dir} || exit 1
level=$(sed -n 's/^level-name=//p' server.properties | tr -d '\r')
lock="${{level:-world}}/session.lock"
# A running world holds a lock on this file.
if [ ! -r /proc/locks ] || [ ! -e "$lock" ]; then run=unknown
elif grep -q ":$(stat -c %i "$lock") " /proc/locks; then run=yes; else run=no; fi
printf '@@RUNNING\t%s\n@@STARTED\t%s\n' "$run" "$(stat -c %Y "$lock" 2>/dev/null)"
[ -w mods ] && printf '@@WRITABLE\t1\n'
game=$(sed -n 's/.*Loading Minecraft \([^ ]*\) with .*/\1/p' logs/latest.log | head -1)
# The log rolls over at midnight and loses that line.
printf '@@GAME\t%s\n' "${{game:-$(ls -t versions | head -1)}}"
grep -q 'Done (' logs/latest.log && printf '@@BOOTED\t1\n'
# Only Homestead has this: its title screen config names the pack release.
printf '@@PACK\t%s\n' "$(sed -n 's/.*Pack Version Release \([0-9.]*\).*/\1/p' config/fancymenu/customization/title_screen_layout.txt 2>/dev/null | head -1)"
printf '@@README\t%s\n' "$(head -1 README.txt 2>/dev/null | tr -d '\r')"
grep -E ']: [A-Za-z0-9_]{{1,16}} (joined|left) the game' logs/latest.log | sed 's/^/@@PLAYER\t/'
sha1sum mods/*.jar | sed 's/^\([0-9a-f]*\)  mods\//@@JAR\t\1\t/'
"""


def players_online(lines):
    online = set()
    for line in lines:
        if m := re.search(r"\]: (\w{1,16}) (joined|left) the game", line):
            (online.add if m[2] == "joined" else online.discard)(m[1])
    return online


def scan(server):
    out = mc.ssh(SCAN.format(dir=shlex.quote(folder_of(server)))).decode(errors="replace")
    state = {"running": "unknown", "started": "", "writable": False, "booted": False, "game": "",
             "readme": "", "pack": "", "jars": {}}
    players = []
    for line in out.splitlines():
        tag, _, value = line.partition("\t")
        if tag == "@@JAR":
            sha, name = value.split("\t", 1)
            state["jars"][name] = sha
        elif tag == "@@PLAYER":
            players.append(value)
        elif tag in ("@@WRITABLE", "@@BOOTED"):
            state[tag[2:].lower()] = True
        elif tag.startswith("@@"):
            state[tag[2:].lower()] = value
    state["players"] = players_online(players) if state["running"] == "yes" else set()
    if not state["game"]:
        raise Problem(f"Could not tell which Minecraft version {SERVERS[server]['name']} runs.")
    return state


def live(server):
    """Running state and player count only, without hashing the mods."""
    script = SCAN.split("[ -w mods ]")[0] + (
        "grep -E ']: [A-Za-z0-9_]{{1,16}} (joined|left) the game' logs/latest.log\ntrue\n")
    out = mc.ssh(script.format(dir=shlex.quote(folder_of(server))), timeout=30).decode(errors="replace").splitlines()
    running = out[0].partition("\t")[2]
    return running, len(players_online(out[2:])) if running == "yes" else 0


def modrinth(path, body=None):
    headers = {**mc.AGENT, "Content-Type": "application/json"}
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(f"https://api.modrinth.com/v2/{path}", data, headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def pack_note(state):
    query = urllib.parse.urlencode({"query": "homestead", "facets": '[["project_type:modpack"]]'})
    hit = next((h for h in modrinth(f"search?{query}")["hits"]
                if h["title"] == "Homestead" and h["author"] == "Tokimi"), None)
    if not hit:
        return "Could not find the Homestead pack on Modrinth."
    newest = max(modrinth(f"project/{hit['project_id']}/version"), key=lambda v: v["date_published"])
    return (f"Newest Homestead pack: {newest['version_number']} ({newest['date_published'][:10]}), "
            f"https://modrinth.com/modpack/{hit['slug']}\nInstalled on the server: {state['pack'] or 'unknown'}.")


def check(server):
    state = scan(server)
    return state, compare(state), pack_note(state) if server == "homestead" else ""


def compare(state):
    """One row per jar in state["jars"], against Modrinth for state["game"]."""
    hashes = list(state["jars"].values())
    found = modrinth("version_files", {"hashes": hashes, "algorithm": "sha1"})
    latest = modrinth("version_files/update", {
        "hashes": list(found), "algorithm": "sha1", "loaders": ["fabric"],
        "game_versions": [state["game"]], "version_types": ["release"]})
    newer = {h: v for h, v in latest.items()
             if v["id"] != found[h]["id"] and v["date_published"] > found[h]["date_published"]}
    have = {v["project_id"] for v in found.values()}
    wanted = {h: [d["project_id"] for d in v["dependencies"]
                  if d["dependency_type"] == "required" and d["project_id"] and d["project_id"] not in have]
              for h, v in newer.items()}
    ids = sorted(have | {p for needs in wanted.values() for p in needs})
    projects = {}
    for i in range(0, len(ids), 100):
        for p in modrinth("projects?ids=" + urllib.parse.quote(json.dumps(ids[i:i + 100]))):
            projects[p["id"]] = p
    rows = []
    for file, sha in state["jars"].items():
        row = {"file": file, "sha1": sha, "name": file, "version": "", "online": "", "page": "", "new": None,
               "result": "Not on Modrinth"}
        if sha in found:
            old = found[sha]
            project = projects.get(old["project_id"], {})
            url = f"https://modrinth.com/mod/{project.get('slug', old['project_id'])}"
            row["icon"] = project.get("icon_url") or ""
            row.update(name=project.get("title", file), version=old["version_number"],
                       online=old["version_number"], page=url, result="Current")
            if sha in newer:
                v = newer[sha]
                jar = next((f for f in v["files"] if f["primary"]), v["files"][0])
                row.update(online=v["version_number"], page=f"{url}/version/{v['id']}", result="Update",
                           new={"file": jar["filename"], "url": jar["url"], "sha1": jar["hashes"]["sha1"],
                                "players": project.get("client_side") != "unsupported"})
                if wanted[sha]:
                    names = ", ".join(projects.get(p, {}).get("title", p) for p in wanted[sha])
                    row["result"] = f"Needs also: {names}"
        rows.append(row)
    rows.sort(key=lambda r: (r["result"] == "Current", r["name"].lower()))
    return rows


def control(server, action, say=print):
    """'stop' or 'start' a Minecraft server through Crafty and wait until it has happened."""
    crafty = mc.Crafty(SERVERS[server]["id"])
    before = scan(server)["started"]
    try:
        crafty.call("POST", f"action/{action}_server")
    except Problem as e:
        raise Problem(f"{e} Give the key's Crafty role COMMANDS on {SERVERS[server]['name']}, "
                      f"or {action} it in Crafty yourself.")
    say(f"Asked Crafty to {action} {SERVERS[server]['name']}, waiting...")
    for _ in range(120):
        time.sleep(5)
        state = scan(server)
        if action == "stop" and state["running"] == "no":
            return
        if action == "start" and state["running"] == "yes" and state["booted"] and state["started"] != before:
            return
    raise Problem(f"The server did not {action} within 10 minutes; check Crafty.")


def stop_for_writing(server, say):
    """Make sure the mod files may be changed. Returns True if this stopped the server."""
    state = scan(server)
    if not state["writable"]:
        raise Problem("Your account cannot write to this server's mods folder yet. "
                      + mc.access_hint(f"{folder_of(server)}/mods"))
    if state["running"] == "no":
        return False
    if state["running"] == "unknown":
        raise Problem("Cannot tell whether the server is running; nothing was changed.")
    if state["players"]:
        raise Problem(f"{len(state['players'])} player(s) online; nothing was changed.")
    control(server, "stop", say)
    return True


def install(server, rows, confirm, say=print):
    if not SERVERS[server]["install"]:
        raise Problem("This server's mods are only reported, not changed.")
    directory = folder_of(server)
    state = scan(server)
    with tempfile.TemporaryDirectory() as tmp:
        ready = []
        for row in rows:
            new, name = row["new"], Path(row["new"]["file"]).name
            if state["jars"].get(row["file"]) != row["sha1"]:
                raise Problem(f"{row['file']} changed on the server since the check; press Check again.")
            others = (set(state["jars"]) - {row["file"]}) | {Path(c["new"]["file"]).name for c, _ in ready}
            if name.startswith(".") or not name.endswith(".jar") or name in others:
                raise Problem(f"Cannot use the file name {name!r}; nothing was changed.")
            data = urllib.request.urlopen(urllib.request.Request(new["url"], headers=mc.AGENT), timeout=600).read()
            if hashlib.sha1(data).hexdigest() != new["sha1"]:
                raise Problem(f"{name}: the download is damaged; nothing was changed.")
            path = Path(tmp) / name
            path.write_bytes(data)
            ready.append((row, path))
        stopped = stop_for_writing(server, say)
        folder = mc.backup(say, directory)
        changes = []
        try:
            for row, path in ready:
                changes.append({"old": row["file"], "new": path.name})
                (folder / "changes.json").write_text(json.dumps({"dir": directory, "files": changes}, indent=1))
                mc.upload(path, path.name, directory)
                if path.name != row["file"]:
                    mc.remove(row["file"], directory)
                say(f"Installed {row['name']} {row['version']} -> {row['online']}")
        except Exception:
            say("Install failed part way. Press 'Undo last install' to put the old files back.")
            raise
    players_list(server, [row for row, _ in ready if row["new"]["players"]], say)
    if not stopped:
        say("Start the server in Crafty and make sure it comes up.")
        return
    try:
        control(server, "start", say)
        say("Server started.")
    except Problem as e:
        if confirm(f"{e} Put the old files back?"):
            mc.put_back(folder, say, directory)
            control(server, "start", say)
        else:
            say(str(e))


def players_list(server, rows, say):
    if not rows:
        return
    mc.DATA.mkdir(parents=True, exist_ok=True)
    path = mc.DATA / f"players-{server}.html"
    items = "".join(f'<li><a href="{html.escape(r["page"])}">{html.escape(r["name"])} {html.escape(r["online"])}</a>'
                    for r in rows)
    path.write_text(f"<!DOCTYPE html><meta charset=utf-8><h1>{html.escape(SERVERS[server]['name'])}: players also "
                    f"need these</h1><p>{datetime.datetime.now():%Y-%m-%d}</p><ul>{items}</ul>")
    say("Players may also need: " + ", ".join(f"{r['name']} {r['online']}" for r in rows))
    say(f"List with links: {path}")


def restore(server, say=print):
    directory = folder_of(server)
    saved = mc.backups_of(directory)
    if not saved:
        raise Problem("No backup to restore for this server.")
    stopped = stop_for_writing(server, say)
    mc.put_back(saved[-1].parent, say, directory)
    if stopped:
        control(server, "start", say)


def selftest():
    lines = ["[1] [Server thread/INFO]: Ann joined the game", "[2] [Server thread/INFO]: <Bob> x joined the game",
             "[3] [Server thread/INFO]: Cy joined the game", "[4] [Server thread/INFO]: Ann left the game"]
    assert players_online(lines) == {"Cy"}
    print("self-test passed")


def main(argv):
    command = argv[0] if argv else "check"
    if command == "--selftest":
        selftest()
    elif command == "check":
        for server, info in SERVERS.items():
            state, rows, note = check(server)
            print(f"\n== {info['name']}: Minecraft {state['game']}, running: {state['running']}")
            for r in rows:
                if r["result"] != "Current":
                    print(f"{r['name']}: {r['version']} -> {r['online']} [{r['result']}]")
            print(note)
    elif command == "restore" and len(argv) == 2 and argv[1] in SERVERS:
        if input("Put the old mod files back? [y/N] ").lower() == "y":
            restore(argv[1])
    else:
        print(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (Problem, OSError) as e:
        sys.exit(f"Problem: {e}")
