"""Replace the hair in a new copy of an exported player package."""
import json
from pathlib import Path
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET

import numpy as np
from scipy.spatial import cKDTree

from .library import items, location, hair_label
from .native import REAL, ID_PATH, Model, archive, player_id, validate, wesys
from .pipeline import publish_export, finish_export
from .runtime import sha


MAIN = Path("#Win/face.fpk")
HAIR = "hair_high.fmdl"
MIRROR = Path("#Win/face_fpk")/HAIR


def saved_face(folder):
    folder = Path(folder).resolve()
    report = folder/"validation.json"
    if not report.is_file():
        raise ValueError("Choose a generated export folder containing validation.json.")
    meta = json.loads(report.read_text(encoding="utf8"))
    if not isinstance(meta,dict) or "player" not in meta:
        raise ValueError("The selected folder has no generated player ID.")
    pid = player_id(meta["player"])
    package = folder/REAL/pid
    if not (package/MAIN).is_file():
        raise ValueError(f"The export is missing the face package for player {pid}.")
    return meta, package


def skin_material(model):
    candidates = [mesh for mesh in model.meshes if "skin" in mesh.materialInstance.shader.lower()
                  or ("skin" in mesh.materialInstance.name.lower() and any(
                      role == "Base_Tex_SRGB" and tex.filename.lower().startswith("face_bsm")
                      for role,tex in mesh.materialInstance.textures))]
    if candidates:
        return max(candidates,key=lambda m:len(m.vertices)).materialInstance


def skin_surface(model):
    mat = skin_material(model)
    if mat is None:
        raise ValueError("This head has no supported facial skin surface for fitting the hair.")
    indices = [i for i,mesh in enumerate(model.meshes) if mesh.materialInstance == mat]
    return np.vstack([model.positions[i] for i in indices]), np.vstack([model.uvs[i] for i in indices])


def fit_hair(donor_face, target_face, hair):
    # Use the UVs of the immutable face as landmarks. A second swap therefore fits to
    # the same head, independently of the hairstyle used in the first swap.
    old, old_uv = skin_surface(donor_face)
    new, new_uv = skin_surface(target_face)
    k = min(8,len(new))
    uv_dist,indices = cKDTree(new_uv).query(old_uv,k=list(range(1,k+1)))
    distances = np.linalg.norm(new[indices]-old[:,None],axis=2)
    distances[uv_dist > uv_dist[:,:1]+.00002] = np.inf
    nearest = indices[np.arange(len(old)),distances.argmin(axis=1)]
    offsets = new[nearest]-old
    usable = (uv_dist[:,0] < .003) & (np.linalg.norm(offsets,axis=1) < .055)
    if usable.sum() < 30 or usable.mean() < .65:
        raise ValueError("This hairstyle uses an incompatible head layout. Choose another hairstyle.")
    points, inverse = np.unique(old[usable].round(6),axis=0,return_inverse=True)
    if len(points)<12:
        raise ValueError("This head has too few distinct facial landmarks to fit the selected hair.")
    shifts = np.zeros_like(points)
    np.add.at(shifts,inverse,offsets[usable])
    shifts /= np.bincount(inverse)[:,None]
    tree = cKDTree(points)
    result = []
    for pos in hair.positions:
        dist,idx = tree.query(pos,k=12)
        weights = 1/np.maximum(dist,1e-7)**2
        weights /= weights.sum(axis=1,keepdims=True)
        result.append(pos+(shifts[idx]*weights[:,:,None]).sum(axis=1))
    return result


def skin_textures(model):
    mat = skin_material(model)
    return {role:rel for m,role,_,rel in model.local_textures() if m == mat}


def other_texture_paths(source):
    for pack_path in source.rglob("*"):
        if pack_path.suffix.lower() not in (".fpk",".fpkd") or not pack_path.is_file():
            continue
        pack = archive(pack_path.read_bytes(),pack_path.suffix)
        for name,data in pack.entries.items():
            if name.endswith(".fmdl") and (pack_path != source/MAIN or name != HAIR):
                yield from (rel for _,_,_,rel in Model(data).local_textures())


def hair_folder(source, old_hair, meta):
    # Reuse only a directory created by an earlier swap whose files belong exclusively
    # to the previous hair. Other package assets, including optional heads, stay intact.
    parent = source/"sourceimages"
    previous = meta.get("hair_asset_dir","")
    if old_hair and isinstance(previous,str) and re.fullmatch(r"ai_hair(?:_\d+)?",previous):
        folder = parent/previous
        files = {f.relative_to(source) for f in folder.rglob("*") if f.is_file()}
        hair_refs = {rel for _,_,_,rel in old_hair.local_textures()}
        if folder.is_dir() and files <= hair_refs and files.isdisjoint(other_texture_paths(source)):
            return folder, True
    name = "ai_hair"
    i = 0
    while (parent/name).exists():
        i += 1
        name = f"ai_hair_{i}"
    return parent/name, False


def swap_package(source, donor, dest, meta):
    pid = source.name
    validate(source,pid)
    original = (source/MAIN).read_bytes()
    pack = archive(original,".fpk")
    original_had_hair = HAIR in pack.entries
    old_hair = Model(pack.entries[HAIR]) if original_had_hair else None
    face = Model(pack.entries["face_high.fmdl"])
    donor_pack = archive((donor/MAIN).read_bytes(),".fpk")
    if HAIR not in donor_pack.entries:
        raise ValueError("This library entry has no separate hair model. Choose another hairstyle.")
    hair = Model(donor_pack.entries[HAIR])
    donor_face = Model(donor_pack.entries["face_high.fmdl"])
    positions = fit_hair(donor_face,face,hair)
    folder,reuse = hair_folder(source,old_hair,meta)
    def skip_previous(parent,names):
        return [folder.name] if reuse and Path(parent)==folder.parent else []
    shutil.copytree(source,dest,ignore=skip_previous)

    # Scalp and shell can share the face atlas even when the two players use different
    # file names. All donor bindings go into their own namespace to avoid collisions.
    source_skin = skin_textures(face)
    target_scalp = skin_textures(old_hair) if old_hair else {}
    replacements = {}
    for donor_skin, target_skin in ((skin_textures(donor_face),source_skin),
                                    (skin_textures(hair),source_skin | target_scalp)):
        for role,rel in donor_skin.items():
            if role in target_skin:
                replacements[rel] = source/target_skin[role]
            elif role == "Base_Tex_SRGB":
                raise ValueError("The selected scalp cannot use this face's skin texture.")
    dirs = {}
    for mat in hair.materials:
        for _,tex in mat.textures:
            match = ID_PATH.search(tex.directory)
            if match and tex.directory not in dirs:
                local = folder.relative_to(source).as_posix()
                dirs[tex.directory] = f"{tex.directory[:match.start(2)]}{pid}/{local}/{len(dirs)}/"
    fitted = hair.edited(pid,positions,directories=dirs)
    fitted_model = Model(fitted)
    copied = set()
    for old, new in zip(hair.local_textures(),fitted_model.local_textures(),strict=True):
        path = dest/new[3]
        if path not in copied:
            path.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(replacements.get(old[3],donor/old[3]),path)
            copied.add(path)
    pack.entries[HAIR] = fitted
    output = pack.write(False)
    (dest/MAIN).write_bytes(wesys.compress(output) if wesys.isCompressed(original) else output)
    if (dest/MIRROR).is_file() or (not original_had_hair and (dest/MIRROR.parent).is_dir()):
        (dest/MIRROR).write_bytes(fitted)
    manifest = MAIN.with_suffix(".fpk.xml")
    update_manifest = not original_had_hair and (dest/manifest).is_file()
    if update_manifest:
        xml = ET.parse(dest/manifest)
        entries = xml.find(".//Entries")
        if entries is None:
            raise ValueError("The face package has an unsupported XML manifest.")
        ET.SubElement(entries,"Entry",FilePath=HAIR)
        xml.write(dest/manifest,encoding="utf-8",xml_declaration=True)

    info = validate(dest,pid)
    after = archive((dest/MAIN).read_bytes(),".fpk")
    before = archive(original,".fpk")
    if set(after.entries) != set(before.entries) | {HAIR} or any(
            bytes(value)!=bytes(after.entries[name]) for name,value in before.entries.items() if name!=HAIR):
        raise ValueError("The original packed face did not pass the preservation check.")
    for f in source.rglob("*"):
        if not f.is_file() or (reuse and folder in f.parents):
            continue
        rel = f.relative_to(source)
        if rel in (MAIN,MIRROR) or (update_manifest and rel==manifest):
            continue
        if sha(f) != sha(dest/rel):
            raise ValueError(f"The original face asset changed during the swap: {rel}")
    info.update(face_preserved=True,hair_asset_dir=folder.name)
    return info


def change_hair(req,log,progress,check):
    def stage(n,message):
        check()
        progress(n)
        log(message)
    stage(5,"Opening the saved face")
    base_export = Path(req["source"]).resolve()
    meta,source = saved_face(base_export)
    pid = source.name
    chosen = next((r for r in items() if r["key"]==req.get("hair")),None)
    if chosen is None:
        raise ValueError("Select a hairstyle from the library.")
    export = Path(req["export"]).resolve()
    if export == base_export or base_export in export.parents:
        raise ValueError("Choose an output folder outside the saved face export.")
    export.mkdir(parents=True,exist_ok=True)
    stage(25,f"Fitting {hair_label(chosen)} to player {pid}")
    with tempfile.TemporaryDirectory(dir=export) as tmp:
        bundle = Path(tmp)/"result"
        info = swap_package(source,location(chosen),bundle/REAL/pid,meta)
        stage(80,"Original face verified. Rendering the new hairstyle.")
        for key in ("name","template","views","resolution","face_colour"):
            if key in meta:
                info[key] = meta[key]
        info.update(hairstyle=chosen["key"],hairstyle_name=hair_label(chosen),
                    source_export=str(base_export),in_game_tested=False)
        out = publish_export(bundle,export,pid,info,stage)
    return finish_export(out,pid,info,req,stage,log,progress)
