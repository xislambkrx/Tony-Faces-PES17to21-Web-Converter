import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import contextmanager
import numpy as np
from PIL import Image
from .runtime import DATA, sha
from pes_file_tools.cpk import CpkReader
from .native import REAL, validate, safe_rel
from .package import model_at
from .surface import surfaces
from .registration import anchors
from .vision import descriptor
from .blender import thumbnail
from .styles import classify

LIB = DATA/"library"
CPK_PATH = re.compile(r"(?:^|/)Asset/model/character/face/real/([1-9]\d*)/(.+)$",re.I)


@contextmanager
def database():
    LIB.mkdir(parents=True,exist_ok=True)
    db = sqlite3.connect(LIB/"catalog.sqlite",timeout=60)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS templates (
      key TEXT PRIMARY KEY, player TEXT, source TEXT, hair_id TEXT, style TEXT, length TEXT,
      color TEXT, volume REAL, hairline REAL, texture REAL, compatible TEXT, descriptor BLOB)""")
    if "clip" not in {r[1] for r in db.execute("PRAGMA table_info(templates)")}:
        db.execute("ALTER TABLE templates ADD COLUMN clip BLOB")
    try:
        with db:
            yield db
    finally:
        db.close()


def items():
    with database() as db:
        return [dict(row) for row in db.execute("SELECT * FROM templates ORDER BY player,key")]


def location(item):
    return LIB/item["key"]/item["player"]


def hair_label(row):
    variant = row["source"].partition("::")[2]
    if variant.startswith("real/"):
        return "Game model " + variant[5:]
    return "Edit Mode " + variant if variant else "Player " + row["player"]


def publish_record(stage, dest):
    for attempt in range(7):
        if dest.is_dir():
            return
        try:
            os.rename(stage,dest)
            return
        except FileExistsError:
            if dest.is_dir():
                return
            raise
        except PermissionError:
            if attempt == 6:
                raise
            time.sleep(.08 * 2**attempt)


def template_key(source, variant=None):
    fingerprint = hashlib.sha256()
    if variant:
        fingerprint.update(variant.encode())
    for p in sorted(source.rglob("*")):
        if p.is_file():
            fingerprint.update(p.relative_to(source).as_posix().encode())
            fingerprint.update(sha(p).encode())
    return fingerprint.hexdigest()[:24]


def import_one(source,log,origin=None,edit_reference=None):
    source = Path(source)
    variant = str(origin).partition("::")[2] if edit_reference else None
    key = template_key(source, variant)
    with database() as db:
        if db.execute("SELECT 1 FROM templates WHERE key=? AND clip IS NOT NULL",(key,)).fetchone():
            return False
        validate(source)
        parts = surfaces(source)
        if edit_reference:
            from .surface import render
            with np.load(edit_reference/"anchors.npz") as anchors_file:
                image_pts, xyz = anchors_file["points"], anchors_file["xyz"]
            portrait, _, mask = render(parts, size=256)
            # Cached landmarks use the same orthographic camera at 512 pixels.
            feature_points = image_pts * .5
        else:
            image_pts,xyz,portrait,mask = anchors(parts)
            feature_points = image_pts
        feature = descriptor(portrait,mask,feature_points)
        lo = feature_points[:468,:2].min(0)
        span = np.ptp(feature_points[:468,:2],axis=0)
        yy,xx = np.nonzero(mask)
        volume = len(yy)/max(1,span.prod())
        drop = (np.percentile(yy,94)-lo[1])/span[1] if len(yy) else 0.
        length = "Bald" if volume<.022 else "Long" if drop>.95 else "Medium" if drop>.48 else "Short"
        light = np.asarray(portrait,dtype=float).mean(2)
        grain = float(np.std(np.diff(light,axis=1)[mask[:,1:].astype(bool)])) if len(yy)>2 else 0.
        style,clip = classify(portrait,mask,feature_points)
        if edit_reference:
            length = {"sh":"Short", "vs":"Short", "st":"Short", "md":"Medium", "lg":"Long"}.get(
                variant.split("_")[0], length)
        line = float((np.median(yy)-lo[1])/span[1]) if len(yy) else 0.
        color = "#"+"".join(f"{int(c*255):02x}" for c in feature[-3:])
        # Distinct heads may share an identical hairstyle; group them in the browser.
        hair_path = source/"#Win/face.fpk"
        from .native import archive
        a = archive(hair_path.read_bytes(),".fpk")
        hairhash = hashlib.sha256()
        if "hair_high.fmdl" in a.entries:
            hair_model = model_at(source,"hair_high.fmdl")
            hairhash.update(hair_model.edited("1"))
            for _,_,_,rel in sorted(hair_model.local_textures(),key=lambda x:str(x[-1])):
                if "hair" in rel.name:
                    hairhash.update(sha(source/rel).encode())
        with tempfile.TemporaryDirectory(dir=LIB) as tmp:
            stage = Path(tmp)/"record"
            stage.mkdir()
            if edit_reference:
                from .edithair import link_copy
                shutil.copytree(source,stage/source.name,copy_function=link_copy)
                hairhash.update(variant.encode())
            else:
                shutil.copytree(source,stage/source.name)
            np.savez_compressed(stage/"anchors.npz",points=image_pts,xyz=xyz)
            thumbnail(parts,stage/"thumbnail.png",log)
            Image.fromarray(portrait).save(stage/"front.png")
            dest = LIB/key
            publish_record(stage,dest)
        db.execute("INSERT OR REPLACE INTO templates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (key,source.name,str(origin or source),hairhash.hexdigest(),style,length,
                    color,volume,line,grain,"PES 2021 / local FTEX",feature.tobytes(),clip.tobytes()))
    return key


def scan(source,log=print,limit=None):
    source = Path(source)
    if not source.exists():
        raise ValueError("Selected template source does not exist")
    if source.name.lower() == "dt32_g4.cpk":
        from .edithair import scan_archive
        return scan_archive(source,log,limit)
    imported = 0
    def add(path,origin=None):
        nonlocal imported
        log("Reading native template "+path.name)
        try:
            if import_one(path,log,origin):
                imported += 1
        except InterruptedError:
            raise
        except Exception as e:
            log(f"Skipped {path.name}: {e}")
    if source.suffix.lower()==".cpk":
        reader = CpkReader()
        try:
            reader.open(source)
            groups = {}
            for e in reader.files:
                match = CPK_PATH.search(e.name)
                if match:
                    groups.setdefault(match[1],[]).append((match[2],e))
            existing = {r["player"] for r in items() if r["source"]==str(source) and r["clip"]}
            ready = [p for p,entries in groups.items() if p not in existing and
                     any(n.lower()=="#win/face.fpk" for n,_ in entries) and
                     any(n.lower().endswith(".ftex") for n,_ in entries)]
            log(f"{len(ready)} additional self-contained archive candidates")
            ordered = sorted(ready,key=int)
            # Include a native scalp-only candidate in the first import batch.
            plain = next((pid for pid in ordered if not any("/hair" in n.lower() and
                         n.lower().endswith(".ftex") for n,_ in groups[pid])),None)
            if plain and not any(r["length"]=="Bald" for r in items()):
                ordered.remove(plain)
                ordered.insert(0,plain)
            for pid in ordered:
                if limit and imported>=limit:
                    break
                with tempfile.TemporaryDirectory(dir=LIB) as tmp:
                    root = Path(tmp)/pid
                    for name,entry in groups[pid]:
                        p = root/safe_rel(name)
                        p.parent.mkdir(parents=True,exist_ok=True)
                        p.write_bytes(reader.readFile(entry))
                    add(root,source)
        finally:
            reader.close()
    else:
        if source.is_file():
            source = source.parent.parent if source.name.lower()=="face.fpk" else source.parent
        dirs = [source] if (source/"#Win/face.fpk").exists() else (
            file.parent.parent for file in source.rglob("face.fpk") if file.parent.name.lower()=="#win")
        for directory in dirs:
            if directory.name.isdigit():
                add(directory)
                if limit and imported>=limit:
                    break
    return imported


def rank(feature,rows,clip=None,style="Unknown"):
    def distance(row):
        ref = np.frombuffer(row["descriptor"],np.float32)
        semantic = (1-float(np.frombuffer(row["clip"],np.float32)@clip)
                    if clip is not None and row["clip"] else .5)
        return (semantic+.12*(style!=row["style"])+1-float(ref[:-67]@feature[:-67])+.9*np.mean(abs(ref[-67:-3]-feature[-67:-3]))
                +.10*np.mean(abs(ref[-3:]-feature[-3:])))
    return sorted(((float(distance(row)),row) for row in rows),key=lambda pair:pair[0])

