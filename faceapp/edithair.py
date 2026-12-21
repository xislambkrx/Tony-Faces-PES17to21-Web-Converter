"""Fit an extracted Edit Mode hair mesh to the stock 6259 scalp and bind its game textures."""
from functools import lru_cache
import io
import os
from pathlib import Path
import shutil
import struct
import tempfile

import numpy as np
from scipy.spatial import cKDTree

from .native import FmdlContainer, FmdlFile, Model, archive, safe_rel, wesys
from .package import model_at


def link_copy(source, target):
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


@lru_cache(maxsize=1)
def reference(root):
    return model_at(root, "hair_high.fmdl")


def aligned_positions(model, donor, base):
    def scalp_index(m):
        return next(i for i, mesh in enumerate(m.meshes) if "skin" in mesh.materialInstance.shader)
    si, di = scalp_index(model), scalp_index(donor)
    uv_error, ix = cKDTree(donor.uvs[di]).query(model.uvs[si])
    if uv_error.max() > .0001 or len(set(ix)) != len(donor.uvs[di]):
        raise ValueError("Edit scalp does not match the reference UV layout")
    scalp = model.positions[si]
    matched = donor.positions[di][ix]
    offset = matched - scalp
    if np.linalg.norm(offset, axis=1).max() > .025:
        # Special styles have an authored skull silhouette under the hair or headgear.
        # Align only the seam shared with the face and retain the shape away from it.
        head = model_at(base, "face_high.fmdl")
        skin = np.vstack([p for mesh,p in zip(head.meshes,head.positions)
                          if "skin" in mesh.materialInstance.shader])
        seam = cKDTree(skin).query(matched)[0] < .0001
        if seam.sum() < 32 or np.linalg.norm(offset[seam],axis=1).max() > .012:
            raise ValueError("Edit scalp seam does not fit the reference face")
        tree = cKDTree(scalp[seam])
        shift = offset[seam]
        result = []
        for pos in model.positions:
            dist,indices = tree.query(pos,k=6)
            weights = 1 / np.maximum(dist,1e-8)**2
            weights /= weights.sum(axis=1,keepdims=True)
            fade = np.exp(-(dist[:,0:1]/.025)**2)
            result.append(pos + fade*(shift[indices]*weights[:,:,None]).sum(axis=1))
        result[si][seam] = matched[seam]
        return result
    tree = cKDTree(scalp)
    result = []
    for i, pos in enumerate(model.positions):
        if i == si:
            result.append(matched)
            continue
        dist, indices = tree.query(pos, k=8)
        weights = 1 / np.maximum(dist, 1e-8)**2
        weights /= weights.sum(axis=1, keepdims=True)
        result.append(pos + (offset[indices] * weights[:, :, None]).sum(axis=1))
    return result


def texture_files(bank, variant, shell):
    codes = variant.split("_")
    special = codes[0] == "sp"
    width = next((code for code in codes if code in {"NM", "NW", "WD"}), "NM")
    # Width, hairline, strand atlas and parting are separately selectable in Edit Mode.
    # Choose a repeatable material preset for stand-alone real-player packages.
    family = "_".join(codes[:2]) if special else {
        "af": "af", "cr": "cr", "dd": "dd", "sg": "st2",
    }.get(codes[1], "st1")
    if shell:
        family = {"af": "cl2", "cr": "cl1", "dd": "wa3"}.get(family, family)
        prefix = "S_" + family
        base = prefix if special else (
            ("S_sh_" + family if codes[0] == "sh" else prefix) + "_M_" + width + "_pt01")
        folder = bank/"shell/#windx11"
    else:
        prefix = family
        base = family if special else family + "_sb0"
        folder = bank/"parts/#windx11"
    files = {suffix: folder/((base if suffix == "bsm_alp" else prefix) + "_" + suffix + ".ftex")
             for suffix in ("bsm_alp", "nrm", "srm", "trm")}
    for path in files.values():
        if not path.is_file():
            raise ValueError(f"Missing native hairstyle texture {path.name}")
    return files


def bind(model, fitted, donor, root, textures, bank, variant):
    container = FmdlContainer()
    container.readStream(io.BytesIO(model.edited(root.name, fitted)))
    block_count, = struct.unpack_from("<I", model.raw, 32)
    if block_count != len(container.segment0Blocks):
        raise ValueError("Unrecognised native mesh blocks")
    indices = {s: i for i, s in enumerate(model.strings)}
    # Extension headers follow the last indexed string in the same block.
    end = max(off+n+1 for block, n, off in map(lambda b: struct.unpack("<HHI", b),
              container.segment0Blocks[12]) if block == 3)
    tail = container.segment1Blocks[3][end:]
    del container.segment1Blocks[3][end:]
    skin = next(mat for mat in donor.materials if "skin" in mat.shader)
    hair = next(mat for mat in donor.materials if "hair" in mat.shader)
    for i, mat in enumerate(model.materials):
        if "skin" in mat.shader:
            slots = [(role, tex.filename, tex.directory) for role, tex in skin.textures]
        elif "hair" in mat.shader:
            shell = "shell" in mat.name
            files = texture_files(bank, variant, shell)
            prefix = "hair_shell_" if shell else "hair_parts_"
            for suffix, file in files.items():
                link_copy(file, textures/(prefix + suffix + ".ftex"))
            slots = []
            for role, tex in hair.textures:
                if role == "CubeMap_Tex_LIN":
                    slots.append((role, tex.filename, tex.directory))
                else:
                    suffix = {"Base_Tex_SRGB":"bsm_alp", "NormalMap_Tex_NRM":"nrm",
                              "SpecularMap_Tex_LIN":"srm", "Translucent_Tex_LIN":"trm",
                              "RoughnessMap_Tex_LIN":"srm"}[role]
                    slots.append((role, prefix + suffix + ".dds", tex.directory))
        elif mat.shader == "pes_3ddf_basic_color":
            continue  # Native accessory uses SelfColor.
        else:
            raise ValueError(f"Unknown Edit Mode material {mat.shader}")
        first = len(container.segment0Blocks[7])
        for role, filename, directory in slots:
            tex_id = FmdlFile.addTexture(container, indices, filename, directory)
            FmdlFile.addTextureMaterialParameterAssignment(container, indices, role, tex_id)
        entry = container.segment0Blocks[4][i]
        entry[6] = len(slots)
        struct.pack_into("<H", entry, 8, first)
    container.segment1Blocks[3] += tail
    stream = io.BytesIO()
    container.writeStream(stream)
    return stream.getvalue()


def assemble(bank, variant, base, dest):
    source = bank/"model"/variant/"#Win/face.fpk"
    model = Model(archive(source.read_bytes(), ".fpk").entries["hair_high.fmdl"])
    donor = reference(base)
    fitted = aligned_positions(model, donor, base)
    # Write the changed package to a fresh file. Only immutable shared inputs are linked.
    shutil.copytree(base, dest, copy_function=link_copy,
                    ignore=lambda _, names: [n for n in names if n in {"face.fpk", "hair_high.fmdl"}])
    raw = (base/"#Win/face.fpk").read_bytes()
    pack = archive(raw, ".fpk")
    hair = bind(model, fitted, donor, base, dest/"sourceimages/#windx11", bank, variant)
    pack.entries["hair_high.fmdl"] = hair
    packed = pack.write(False)
    (dest/"#Win/face.fpk").write_bytes(wesys.compress(packed) if wesys.isCompressed(raw) else packed)
    if (base/"#Win/face_fpk/hair_high.fmdl").is_file():
        (dest/"#Win/face_fpk/hair_high.fmdl").write_bytes(hair)


def scan_archive(source, log, limit):
    from pes_file_tools.cpk import CpkReader
    from .library import LIB, import_one, items, location, template_key
    rows = items()
    reference_archive = source.with_name("dt36_g4.cpk")
    base = next((location(r) for r in rows if r["player"]=="6259" and
                 r["source"]==str(reference_archive)), None)
    reader = CpkReader()
    try:
        reader.open(source)
        prefix = "asset/model/character/face/edithair/"
        entries = {e.name[len(prefix):]:e for e in reader.files if e.name.lower().startswith(prefix)}
        existing = {r["source"] for r in rows}
        models = {name.split("/")[1]:entry for name,entry in entries.items()
                  if name.lower().startswith("model/") and name.lower().endswith("/#win/face.fpk")
                  and name.count("/")==3}
        names = sorted(models)
        if not names:
            raise ValueError("No Edit Mode hair packages in the selected archive")
        pending = [n for n in names if str(source)+"::"+n not in existing]
        log(f"{len(pending)} of {len(names)} Edit Mode variants available to import")
        if not pending:
            return 0
        if base is None:
            if not reference_archive.is_file():
                raise ValueError("Select dt32_g4.cpk from the game Data folder alongside dt36_g4.cpk")
            base_reader = CpkReader()
            try:
                base_reader.open(reference_archive)
                with tempfile.TemporaryDirectory(dir=LIB) as temp:
                    root = Path(temp)/"6259"
                    ref = "asset/model/character/face/real/6259/"
                    for e in base_reader.files:
                        if e.name.lower().startswith(ref):
                            p = root/safe_rel(e.name[len(ref):])
                            p.parent.mkdir(parents=True,exist_ok=True)
                            p.write_bytes(base_reader.readFile(e))
                    import_one(root,log,reference_archive)
                    base = LIB/template_key(root)/root.name
            finally:
                base_reader.close()
        count = 0
        with tempfile.TemporaryDirectory(dir=LIB) as temp:
            bank = Path(temp)/"edithair"
            for name,e in entries.items():
                if name.lower().startswith(("parts/","shell/")) and name.lower().endswith(".ftex"):
                    path = bank/safe_rel(name)
                    path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_bytes(reader.readFile(e))
            for name in pending:
                log("Importing Edit Mode "+name)
                entry = models[name]
                path = bank/safe_rel("model/"+name+"/#Win/face.fpk")
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(reader.readFile(entry))
                with tempfile.TemporaryDirectory(dir=LIB) as stage:
                    dest = Path(stage)/base.name
                    assemble(bank,name,base,dest)
                    count += bool(import_one(dest,log,str(source)+"::"+name,base.parent))
                if limit and count>=limit:
                    break
        return count
    finally:
        reader.close()
