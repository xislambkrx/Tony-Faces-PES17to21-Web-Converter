"""Verified local components. Only setup performs network access."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
if not getattr(sys, "frozen", False):
    ROOT = ROOT.parent
elif ROOT.parent.name=="dist" and (ROOT.parent.parent/"components.json").exists():
    ROOT = ROOT.parent.parent
DATA = Path(os.environ.get("PES_FACE_HOME", ROOT / ".local"))
TOOLS = DATA / "tools"
MODELS = DATA / "models"
BLENDER = TOOLS / "blender-4.5.3-windows-x64" / "blender.exe"
TEXCONV = TOOLS / "texconv.exe"
ASSETS = Path(getattr(sys, "_MEIPASS", ROOT))
LOCK = ASSETS / "components.json"
sys.path.insert(0, str(TOOLS / "python"))


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as f:
        json.dump(obj, f, indent=2)
    os.replace(f.name, path)


def setup(log=print):
    for item in json.loads(LOCK.read_text()):
        dest = DATA / item["path"]
        if dest.name == "blender.zip" and BLENDER.exists():
            continue
        if not dest.exists() or sha(dest) != item["sha256"]:
            log("Downloading " + dest.name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                part = Path(f.name)
            try:
                with urllib.request.urlopen(item["url"], timeout=120) as response, part.open("wb") as f:
                    shutil.copyfileobj(response, f)
                if sha(part) != item["sha256"]:
                    raise ValueError(f"Download checksum mismatch for {dest.name}. Run setup again.")
                os.replace(part, dest)
            finally:
                part.unlink(missing_ok=True)
        if dest.name == "blender.zip":
            log("Installing portable Blender")
            with tempfile.TemporaryDirectory(dir=TOOLS) as temp, zipfile.ZipFile(dest) as z:
                z.extractall(temp)
                os.replace(Path(temp) / BLENDER.parent.name, BLENDER.parent)
    version = subprocess.check_output([BLENDER, "--version"], text=True).splitlines()[0]
    log(version)


def hardware():
    try:
        return subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                                        "--format=csv,noheader"], text=True, timeout=8).strip()
    except (OSError, subprocess.SubprocessError):
        return "CPU mode • NVIDIA adapter unavailable"


def discover():
    paths = []
    for c in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        paths.extend([Path(f"{c}:/SteamLibrary"), Path(f"{c}:/Program Files (x86)/Steam")])
    for base in list(paths):
        vdf = base / "steamapps/libraryfolders.vdf"
        if vdf.exists():
            import re
            paths.extend(Path(p.replace("\\\\", "\\")) for p in re.findall(
                r'"path"\s+"([^"]+)"', vdf.read_text(errors="replace")))
    for base in paths:
        game = base / "steamapps/common/eFootball PES 2021"
        if (game / "PES2021.exe").is_file():
            candidates = [p.parent for p in game.glob("*/sider.ini")]
            if (game / "sider.ini").exists():
                candidates.append(game)
            candidates.sort(key=lambda p: ((p / "sider.log").stat().st_mtime
                                           if (p / "sider.log").exists() else 0, p.name), reverse=True)
            return game, candidates
    return None, []

