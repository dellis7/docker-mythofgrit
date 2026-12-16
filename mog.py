"""Install the Myth of Grit server pack and replace this process with Java."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
import zipfile

API = "https://api.curseforge.com/v1/mods/1594629/files"
NEO = Path("libraries/net/neoforged/neoforge")
STAMP = Path(".installed_server_version")
MANAGED = ("mods", "libraries", "config", "defaultconfigs", "kubejs", "patchouli_books",
           "run.sh", "run.bat")
DEFAULTS = ("server.properties", "user_jvm_args.txt")


def log(message):
    print(f"[mog] {message}", flush=True)


def fetch(url, dest=None, key=None):
    request = Request(url.replace(" ", "%20"), headers={"User-Agent": "docker-mythofgrit/1"})
    if key:
        request.add_unredirected_header("x-api-key", key)
    for attempt in range(3):
        try:
            with urlopen(request, timeout=90) as response:
                if dest is None:
                    return json.load(response)
                with dest.open("wb") as out:
                    shutil.copyfileobj(response, out, 1024 * 1024)
                return
        except OSError as exc:
            if attempt == 2 or getattr(exc, "code", None) in (401, 403, 404):
                raise
            time.sleep(2 ** attempt)


def latest(api, channel):
    if channel not in ("stable", "beta"):
        raise ValueError("MOG_CHANNEL must be stable or beta")
    offset = 0
    files = {}
    while True:
        page = api(f"?pageSize=50&index={offset}")
        rows = page["data"]
        files.update((f["id"], f) for f in rows)
        offset += len(rows)
        if not rows or offset >= page.get("pagination", {}).get("totalCount", offset):
            break

    def eligible(f):
        return (f.get("isAvailable", True) and
                f["releaseType"] in ((1, 2) if channel == "beta" else (1,)))

    def date(f):
        return f["fileDate"], f["id"]

    candidates = [f for f in files.values() if eligible(f) and
                  (f.get("isServerPack") or re.match(
                      r"^(?:MoG|Myth of Grit)\s*\(?server\)?.*\.zip$", f["fileName"], re.I))]
    # Some API responses only list client releases with a linked server file.
    parents = [f for f in files.values() if eligible(f) and f.get("serverPackFileId")]
    for parent in sorted(parents, key=date, reverse=True):
        sid = parent["serverPackFileId"]
        server = files.get(sid) or api(f"/{sid}")["data"]
        if eligible(server):
            candidates.append(server)
            break
    if not candidates:
        raise ValueError(f"No {channel} server pack found for Myth of Grit")
    return max(candidates, key=date)


def verify(archive, pack):
    if archive.stat().st_size != pack["fileLength"]:
        raise ValueError("Incomplete server ZIP")
    for item in pack.get("hashes", []):
        if item["algo"] == 1:
            with archive.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha1").hexdigest()
            if digest != item["value"].lower():
                raise ValueError("Server ZIP SHA-1 mismatch")
            break


def unpack(archive, target):
    with zipfile.ZipFile(archive) as z:
        z.extractall(target)
    roots = [p.parent for p in target.rglob("mods") if p.is_dir() and list(p.glob("*.jar"))]
    if len(roots) != 1:
        raise ValueError("Expected one server folder containing mods/*.jar")
    return roots[0]


def loader(root):
    versions = []
    for name in ("run.sh", "startserver.sh", "variables.txt"):
        if (root / name).exists():
            match = re.search(r"""(?:neoforge/|(?:NEOFORGE_VERSION|MODLOADER_VERSION)\s*=\s*['"]?)(\d[\w.+-]*)""",
                              (root / name).read_text())
            if match:
                return match[1]
    versions.extend(p.parent.name for p in (root / NEO).glob("*/unix_args.txt"))
    versions.extend(p.name[9:-14] for p in root.glob("neoforge-*-installer.jar"))
    if len(set(versions)) != 1:
        raise ValueError("Cannot determine NeoForge version. Set NEOFORGE_VERSION")
    return versions[0]


def ready(root, nf):
    folder = root / NEO / nf
    args = folder / "unix_args.txt"
    if not (args.is_file() and args.stat().st_size > 0
            and (folder / f"neoforge-{nf}-server.jar").is_file()
            and any((root / "mods").glob("*.jar"))):
        return False
    jars = re.findall(r"libraries/[^:\s]+?\.jar", args.read_text())
    return all((root / jar).is_file() for jar in jars)


def prepare(root, override):
    nf = override or loader(root)
    if not re.fullmatch(r"\d[\w.+-]*", nf):
        raise ValueError("Invalid NeoForge version")
    if not ready(root, nf):
        log(f"Installing NeoForge {nf}")
        jar = f"neoforge-{nf}-installer.jar"
        if not (root / jar).is_file():
            fetch(f"https://maven.neoforged.net/releases/net/neoforged/neoforge/{nf}/{jar}", root / jar)
        subprocess.run(["java", "-jar", jar, "--installServer"], cwd=root, check=True)
        if not ready(root, nf):
            raise ValueError("NeoForge installation incomplete")
    return nf


def activate(root, backup, state):
    # Keep local config files that aren't supplied by the new pack.
    if Path("config").is_dir():
        merged = backup.parent / "merged"
        shutil.copytree("config", merged)
        if (root / "config").exists():
            shutil.copytree(root / "config", merged, dirs_exist_ok=True)
            shutil.rmtree(root / "config")
        merged.rename(root / "config")
    backup.mkdir()
    moved = []
    added = []
    try:
        for name in (*MANAGED, *DEFAULTS):
            path = Path(name)
            if path.exists():
                if name in DEFAULTS:
                    continue
                path.rename(backup / name)
                moved.append(path)
            if (root / name).exists():
                (root / name).rename(path)
                added.append(path)
        marker = backup.parent / "state.json"
        marker.write_text(json.dumps(state))
        marker.replace(STAMP)
    except BaseException:
        for path in reversed(added):
            path.rename(root / path)
        for path in reversed(moved):
            (backup / path).rename(path)
        raise


def install():
    state = {}
    if STAMP.exists():
        try:
            state = json.loads(STAMP.read_text())
        except json.JSONDecodeError:
            log("Replacing old filename-only install marker")
    override = os.getenv("NEOFORGE_VERSION", "")
    valid = state and ready(Path("."), state["nf"]) and override == state["override"]
    if os.getenv("AUTO_UPDATE", "true").lower() == "false" and valid:
        return state["nf"]
    key = os.environ.pop("CURSEFORGE_API_KEY", "")
    if not key:
        raise ValueError("Set CURSEFORGE_API_KEY for installation and updates")

    def api(path):
        return fetch(API + path, key=key)

    pack = latest(api, os.getenv("MOG_CHANNEL", "beta").lower())
    log(f"Selected {pack['fileName']} (file {pack['id']})")
    if valid and state["id"] == pack["id"]:
        return state["nf"]
    if state and pack["fileDate"] < state["date"]:
        raise ValueError("Refusing a downgrade. Restore a matching backup or check MOG_CHANNEL")
    url = pack.get("downloadUrl") or api(f"/{pack['id']}/download-url")["data"]
    if not url or not url.startswith("https://"):
        raise ValueError("CurseForge did not provide an HTTPS server download")
    with tempfile.TemporaryDirectory(dir=".", prefix=".mog-") as tmp:
        stage = Path(tmp)
        archive = stage / "pack.zip"
        log("Downloading and checking server pack")
        fetch(url, archive)
        verify(archive, pack)
        root = unpack(archive, stage / "unpacked")
        nf = prepare(root, override)
        activate(root, stage / "previous", dict(id=pack["id"], date=pack["fileDate"],
                                                nf=nf, override=override))
    return nf


def settings():
    Path("eula.txt").write_text("eula=true\n")
    path = Path("server.properties")
    props = path.read_text(encoding="latin1").splitlines() if path.exists() else []
    updates = {"server-port": "25565"}
    for key, env in (("motd", "MOTD"), ("white-list", "ENABLE_WHITELIST"),
                     ("allow-flight", "ALLOW_FLIGHT"), ("max-players", "MAX_PLAYERS"),
                     ("online-mode", "ONLINE_MODE")):
        if os.getenv(env):
            updates[key] = os.environ[env]
    lines = [line for line in props if line.partition("=")[0].strip() not in updates]
    lines.extend(f"{k}={v}" for k, v in updates.items())
    temp = Path(".mog-properties.tmp")
    temp.write_text("\n".join(lines) + "\n", encoding="latin1", errors="backslashreplace")
    temp.replace(path)
    Path("user_jvm_args.txt").touch()


def players(filename, names, **extra):
    path = Path(filename)
    entries = json.loads(path.read_text()) if path.exists() else []
    for name in map(str.strip, names.split(",")):
        if not name:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", name):
            log(f"Skipping invalid player name {name!r}")
            continue
        try:
            uuid = fetch(f"https://playerdb.co/api/player/minecraft/{quote(name)}")["data"]["player"]["id"]
        except (OSError, ValueError, KeyError, TypeError):
            log(f"Could not look up {name}")
            continue
        if uuid and not any(entry["uuid"] == uuid for entry in entries):
            entries.append(dict(uuid=uuid, name=name, **extra))
    if names:
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(entries, indent=2))
        temp.replace(path)


def main():
    if os.getenv("EULA", "").lower() != "true":
        sys.exit("Set EULA=true to accept https://aka.ms/MinecraftEULA")
    nf = install()
    os.environ.pop("CURSEFORGE_API_KEY", None)
    settings()
    players("whitelist.json", os.getenv("WHITELIST_USERS", ""))
    players("ops.json", os.getenv("OP_USERS", ""), level=4, bypassesPlayerLimit=False)
    opts = shlex.split(os.getenv("JVM_OPTS", "")) or ["@user_jvm_args.txt"]
    log(f"Starting Myth of Grit with NeoForge {nf}")
    os.execvp("java", ["java", *opts, f"@{NEO.as_posix()}/{nf}/unix_args.txt", "nogui"])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        sys.exit(f"[mog] ERROR: {error}")
