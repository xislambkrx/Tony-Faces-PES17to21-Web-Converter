"""Reversible LiveCPK installs; transactions and backups stay on the destination volume."""
from contextlib import contextmanager
from pathlib import Path
import codecs
import json
import msvcrt
import os
import re
import shutil
import tempfile
import uuid
from .native import REAL, player_id, validate
from .runtime import atomic_json

ROOT = Path("livecpk/AI-Faces")
ENTRY = 'cpk.root = ".\\livecpk\\AI-Faces"'
ROOT_LINE = re.compile(r'^\s*cpk\.root\s*=\s*"([^"]+)"', re.I)


def configuration(sider):
    ini = sider/"sider.ini"
    raw = ini.read_bytes()
    encoding = "utf-8-sig" if raw.startswith(codecs.BOM_UTF8) else (
        "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "latin1")
    text = raw.decode(encoding)
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    start = next((i for i,l in enumerate(lines) if l.strip().lower()=="[sider]"), None)
    if start is None:
        raise ValueError("Selected sider.ini has no [sider] section")
    end = next((i for i in range(start+1,len(lines)) if lines[i].lstrip().startswith("[")),len(lines))
    body, roots = [], []
    for line in lines[start+1:end]:
        match = ROOT_LINE.match(line)
        if match:
            p = (sider/match[1]).resolve()
            if p == (sider/ROOT).resolve():
                continue
            roots.append(p)
        if re.match(r'^\s*livecpk\.enabled\s*=\s*0\b',line,re.I):
            line = re.sub(r'(=\s*)0',r'\g<1>1',line,count=1)
        body.append(line)
    lines[start] = lines[start].rstrip("\r\n")+newline
    if not any(re.match(r'^\s*livecpk\.enabled\s*=',l,re.I) for l in body):
        body.insert(0,"livecpk.enabled = 1"+newline)
    return raw, "".join(lines[:start+1]+[ENTRY+newline]+body+lines[end:]).encode(encoding), roots


@contextmanager
def locked(sider):
    if not (sider/"sider.ini").is_file():
        raise ValueError("Choose a Sider directory containing sider.ini")
    history = sider/".ai-faces-history"
    history.mkdir(exist_ok=True)
    with (history/"lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as e:
            raise ValueError("Another face installation is running") from e
        try:
            recover(sider,history)
            yield history
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def checked_dest(sider, pid):
    dest = sider/ROOT/REAL/player_id(pid)
    if not dest.resolve().is_relative_to(sider.resolve()) or any(
        p.is_junction() or p.is_symlink() for p in [dest,*dest.parents] if p.is_relative_to(sider)):
        raise ValueError("LiveCPK destination traverses a linked folder")
    return dest


def replace_bytes(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def recover(sider,history):
    journal = history/"pending.json"
    if not journal.exists():
        return
    tx = json.loads(journal.read_text())
    pid = player_id(tx["player"])
    if not re.fullmatch("[a-f0-9]{32}",tx["record"]):
        raise ValueError("Invalid pending Sider transaction")
    directory = history/pid
    record = directory/tx["record"]
    dest = checked_dest(sider,pid)
    index = directory/"installs.json"
    stack = json.loads(index.read_text()) if index.exists() else []
    old = record/"previous"
    if tx["op"]=="install" and record.name not in stack:
        stage = record/"new"
        if not stage.exists() and dest.exists():
            os.replace(dest,stage)
        if old.exists():
            os.replace(old,dest)
        before = (record/"sider.ini.before").read_bytes()
        after = (record/"sider.ini.after").read_bytes()
        if (sider/"sider.ini").read_bytes()==after:
            replace_bytes(sider/"sider.ini",before)
    elif tx["op"]=="restore" and record.name in stack:
        removed = record/"removed"
        if removed.exists():
            if dest.exists():
                os.replace(dest,old)
            os.replace(removed,dest)
    journal.unlink()


def install(package, sider, pid):
    sider = Path(sider).resolve()
    dest = checked_dest(sider,pid)
    validate(package,pid)
    with locked(sider) as history:
        raw, ini, roots = configuration(sider)
        if not any(json.loads(p.read_text()) for p in history.glob("*/installs.json")):
            replace_bytes(history/"sider.first.before",raw)
            replace_bytes(history/"sider.first.after",ini)
        conflicts = [str(p) for p in roots if (p/REAL/pid).is_dir()]
        record = history/pid/uuid.uuid4().hex
        record.mkdir(parents=True)
        (record/"sider.ini.before").write_bytes(raw)
        (record/"sider.ini.after").write_bytes(ini)
        stage = record/"new"
        shutil.copytree(package,stage)
        validate(stage,pid)
        dest.parent.mkdir(parents=True,exist_ok=True)
        old = record/"previous"
        index = history/pid/"installs.json"
        stack = json.loads(index.read_text()) if index.exists() else []
        journal = history/"pending.json"
        atomic_json(journal,dict(op="install",player=pid,record=record.name))
        try:
            if dest.exists():
                os.replace(dest,old)
            os.replace(stage,dest)
            if (sider/"sider.ini").read_bytes()!=raw:
                raise ValueError("sider.ini changed during installation. Retry to use the new configuration.")
            replace_bytes(sider/"sider.ini",ini)
            atomic_json(index,stack+[record.name])
        except BaseException:
            recover(sider,history)
            raise
        journal.unlink()
        return conflicts


def restore(sider,pid):
    sider = Path(sider).resolve()
    dest = checked_dest(sider,pid)
    with locked(sider) as history:
        index = history/pid/"installs.json"
        stack = json.loads(index.read_text()) if index.exists() else []
        if not stack:
            raise ValueError("No managed installation to restore for this player")
        record = history/pid/stack[-1]
        removed = record/"removed"
        old = record/"previous"
        journal = history/"pending.json"
        atomic_json(journal,dict(op="restore",player=pid,record=record.name))
        try:
            if dest.exists():
                os.replace(dest,removed)
            if old.exists():
                os.replace(old,dest)
            atomic_json(index,stack[:-1])
        except BaseException:
            recover(sider,history)
            raise
        journal.unlink()
        if not any(json.loads(p.read_text()) for p in history.glob("*/installs.json")):
            base = history/"sider.first.before"
            registered = history/"sider.first.after"
            if base.exists() and registered.exists() and (sider/"sider.ini").read_bytes()==registered.read_bytes():
                replace_bytes(sider/"sider.ini",base.read_bytes())


def uninstall(sider,pid):
    index = Path(sider)/".ai-faces-history"/player_id(pid)/"installs.json"
    restore(sider,pid)
    while index.is_file() and json.loads(index.read_text()):
        restore(sider,pid)

