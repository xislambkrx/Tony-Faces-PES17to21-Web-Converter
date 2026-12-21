from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET
from .native import archive, Model, safe_rel, player_id, ID_PATH, wesys, validate


def model_at(directory, name):
    path = Path(directory)/"#Win/face.fpk"
    return Model(archive(path.read_bytes(), path.suffix).entries[name])


def build(source, dest, target, hair=None, warp=None, hair_warp=None, hair_adjust=None):
    """Build in an empty staging directory. Preserve auxiliary packages and loose mirrors."""
    source, dest = Path(source), Path(dest)
    target = player_id(target)
    if dest.exists():
        raise ValueError("Staging destination already exists")
    if source.resolve() in dest.resolve().parents:
        raise ValueError("Output must be outside the template directory")
    shutil.copytree(source, dest)
    if hair:
        hair = Path(hair)
        donor = model_at(hair, "hair_high.fmdl")
        head = model_at(source, "face_high.fmdl")
        shared = {rel for _, _, _, rel in head.local_textures()}
        for _, _, _, rel in donor.local_textures():
            if rel in shared:
                continue
            texture = hair / rel
            if not texture.is_file():
                raise ValueError(f"Hairstyle needs missing texture {rel}")
            (dest/rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(texture, dest/rel)
    for path in list(dest.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".fpk", ".fpkd"):
            continue
        original = path.read_bytes()
        pack = archive(original, path.suffix)
        for name in list(pack.entries):
            if name.endswith(".fmdl"):
                is_hair = hair and name == "hair_high.fmdl" and path.name == "face.fpk"
                model = donor if is_hair else Model(pack.entries[name])
                transform = hair_warp if is_hair and hair_warp else warp
                positions = [transform(p) for p in model.positions] if transform else None
                if hair_adjust and name == "hair_high.fmdl":
                    positions = positions or [p.copy() for p in model.positions]
                    for i,mesh in enumerate(model.meshes):
                        if "hair" in mesh.materialInstance.shader.lower() and "shell" not in mesh.materialInstance.name.lower():
                            scale = float(hair_adjust.get("scale",1))
                            offset = float(hair_adjust.get("height",0))
                            if not (.92 <= scale <= 1.08 and -.008 <= offset <= .008):
                                raise ValueError("Hair adjustment outside the fitting range")
                            centre = model.positions[i].mean(0)
                            positions[i] = (positions[i]-centre)*scale+centre+[0,offset,0]
                pack.entries[name] = model.edited(target, positions)
            else:
                if re.search(rb"[/\\]face[/\\]real[/\\]\d+[/\\]", bytes(pack.entries[name]), re.I):
                    raise ValueError(f"Unsupported embedded player reference in {name}")
            mirror = path.with_name(path.stem+"_"+path.suffix[1:]) / safe_rel(name)
            if mirror.is_file():
                mirror.write_bytes(pack.entries[name])
        output = pack.write(path.suffix.lower()==".fpkd")
        path.write_bytes(wesys.compress(output) if wesys.isCompressed(original) else output)
    for path in dest.rglob("*.xml"):
        text = path.read_bytes()
        if re.search(rb"[/\\]face[/\\]real[/\\]\d+[/\\]", text, re.I):
            path.write_bytes(re.sub(rb"(?i)([/\\]face[/\\]real[/\\])\d+(?=[/\\])",
                                    lambda m:m[1]+target.encode(), text))
        ET.parse(path)
    return validate(dest, target)

