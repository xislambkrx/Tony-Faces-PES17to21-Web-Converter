"""Optional read-only game resources for the preview and dependency checks."""
import json
from pathlib import Path
import struct
import numpy as np
from .runtime import DATA, atomic_json
from .native import Model, archive, safe_rel
from pes_file_tools.cpk import CpkReader
from pes_file_tools.fpk import FpkFile

COMMON = DATA/"common"


def prepare(game,log):
    path = Path(game)/"Data/dt00_x64.cpk"
    if not path.is_file():
        return
    meta = COMMON/"index.json"
    stamp = [str(path),path.stat().st_size,path.stat().st_mtime_ns]
    if meta.exists() and json.loads(meta.read_text()).get("source")==stamp:
        return
    log("Reading shared eye and mouth assets from the game")
    reader = CpkReader()
    try:
        reader.open(path)
        entries = {e.name.lower():e for e in reader.files}
        key = "asset/model/character/#win/common_package.fpk"
        if key not in entries:
            return
        pack = FpkFile()
        pack.read(reader.readFile(entries[key]))
        COMMON.mkdir(parents=True,exist_ok=True)
        for name in ("eye_new.fmdl","mouth.fmdl"):
            data = pack.entries.get("/Assets/pes16/model/character/common/"+name)
            if data is None:
                continue
            model = Model(data)
            (COMMON/name).write_bytes(data)
            for mat in model.materials:
                for role,tex in mat.textures:
                    if role not in ("Base_Tex_SRGB","Base_Tex2_SRGB"):
                        continue
                    ref = Path(tex.filename).with_suffix(".ftex").name
                    k = "asset/model/character/common/sourceimages/#windx11/"+ref.lower()
                    if k in entries:
                        (COMMON/safe_rel(ref)).write_bytes(reader.readFile(entries[k]))
        atomic_json(meta,dict(source=stamp,files=[k for k in entries if "/character/common/" in k]))
    finally:
        reader.close()


def preview_parts(directory):
    from .surface import Part
    a = archive((directory/"#Win/face.fpk").read_bytes(),".fpk")
    diff = a.entries.get("face_diff.bin",b"")
    if len(diff)<364 or bytes(diff[:8])!=b"FACE\x05\0\0\0":
        return []
    parts = []
    for name in ("eye_new.fmdl","mouth.fmdl"):
        file = COMMON/name
        if not file.is_file() or (name=="mouth.fmdl" and "oral.fmdl" in a.entries):
            continue
        model = Model(file.read_bytes())
        for mesh,pos,uv,tri in zip(model.meshes,model.positions,model.uvs,model.faces):
            tex = next((COMMON/Path(t.filename).with_suffix(".ftex").name for r,t in mesh.materialInstance.textures
                        if r=="Base_Tex_SRGB"),None)
            if not tex or not tex.is_file():
                continue
            p = pos.copy()
            if name=="eye_new.fmdl":
                scale = np.array(struct.unpack_from("<3f",diff,8))
                for side,offset in ((-1,336),(1,352)):
                    mask = side*p[:,0]>0
                    if not mask.any():
                        continue
                    centre = (pos[mask].min(0)+pos[mask].max(0))*.5
                    dy,dz,dx = struct.unpack_from("<3f",diff,offset)
                    p[mask] = (pos[mask]-centre)*scale+centre+[-dx,dy,-dz]
            else:
                p += np.array(struct.unpack_from("<3f",diff,60))
            parts.append(Part(p,uv,tri,tex,False,False,False))
    return parts

