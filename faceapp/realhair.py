"""Resolve the named texture banks used by native game head packages."""
import io
from pathlib import Path
from .edithair import link_copy
from .native import FmdlContainer, FmdlFile, ID_PATH, Model, archive, safe_rel, wesys


def texture_folder(directory, ref):
    tail = directory[ref.end():].strip("/\\")
    return safe_rel(tail) if tail else Path()


def alternate_complete(source):
    path = source/"#Win/face_edithair.fpk"
    if not path.is_file():
        return True
    for name, raw in archive(path.read_bytes(), ".fpk").entries.items():
        if not name.endswith(".fmdl"):
            continue
        container = FmdlContainer()
        container.readStream(io.BytesIO(raw))
        strings, _ = FmdlFile.parseStrings(container)
        for mat in FmdlFile.parseMaterialInstances(container, strings):
            for _, tex in mat.textures:
                ref = ID_PATH.search(tex.directory)
                if ref:
                    tail = texture_folder(tex.directory, ref)
                    filename = safe_rel(Path(tex.filename).with_suffix(".ftex").name)
                    if not (source.parent/safe_rel(ref[2])/tail/"#windx11"/filename).is_file():
                        return False
    return True


def assemble(source, dest):
    source, dest = Path(source), Path(dest)
    files = [f for f in source.rglob("*") if f.is_file()]
    if not alternate_complete(source):
        # The separate Edit Mode alternate is optional for a real-player custom face.
        # Keep the complete original in the extraction; export the main native head and hair.
        files = [f for f in files if not (f.relative_to(source).parts[0].lower() == "#win" and
                 f.relative_to(source).parts[1].lower().startswith(("face_edithair.", "face_edithair_")))]
    for file in files:
        relative = file.relative_to(source)
        out = dest/relative
        if file.suffix.lower() in {".fpk", ".fpkd", ".fmdl"}:
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        link_copy(file, out)
    for file in files:
        if file.suffix.lower() not in {".fpk", ".fpkd"}:
            continue
        raw = file.read_bytes()
        pack = archive(raw, file.suffix)
        out = dest/file.relative_to(source)
        out.parent.mkdir(parents=True, exist_ok=True)
        for name, raw_model in pack.entries.items():
            if not name.endswith(".fmdl"):
                continue
            model = Model(raw_model)
            dirs = {}
            for mat in model.materials:
                for _, tex in mat.textures:
                    ref = ID_PATH.search(tex.directory)
                    if not ref:
                        continue
                    alias = safe_rel(ref[2])
                    tail = texture_folder(tex.directory, ref)
                    filename = safe_rel(Path(tex.filename).with_suffix(".ftex").name)
                    original = source.parent/alias/tail/"#windx11"/filename
                    local = tail if tail.parts else Path("sourceimages")
                    if alias.name.casefold() != source.name.casefold():
                        local = local/alias
                    resolved = dest/local/"#windx11"/filename
                    if not original.is_file():
                        raise ValueError(f"Missing game texture {alias}/{tail}/{filename}")
                    if not resolved.is_file():
                        resolved.parent.mkdir(parents=True, exist_ok=True)
                        link_copy(original, resolved)
                    dirs[tex.directory] = tex.directory[:ref.start(2)] + dest.name + "/" + local.as_posix() + "/"
            data = model.edited(dest.name, directories=dirs)
            pack.entries[name] = data
            mirror = out.with_name(out.stem + "_" + out.suffix[1:])/safe_rel(name)
            if (source/mirror.relative_to(dest)).is_file():
                mirror.parent.mkdir(parents=True,exist_ok=True)
                mirror.write_bytes(data)
        output = pack.write(file.suffix.lower()==".fpkd")
        out.write_bytes(wesys.compress(output) if wesys.isCompressed(raw) else output)
