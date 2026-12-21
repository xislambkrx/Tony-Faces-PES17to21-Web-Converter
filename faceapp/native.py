"""Read native meshes with the upstream parser; edit only identified fields in place."""
import io
import os
import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
import numpy as np
from . import runtime
from FmdlFile import FmdlContainer, FmdlFile
from pes_file_tools import fpk, ftex
from pes_file_tools import zlib as wesys

REAL = Path("Asset/model/character/face/real")
ID_PATH = re.compile(r"(?i)([/\\]face[/\\]real[/\\])([^/\\\x00]+)(?=[/\\]|$)")


def player_id(value):
    value = str(value)
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value) or int(value) > 0xffffffff:
        raise ValueError("Enter a positive PES player ID of up to 32 bits.")
    return value


def safe_rel(name):
    parts = name.replace("\\", "/").split("/")
    if any(not p or p in (".", "..") or re.search(r'[<>:"|?*\x00-\x1f]', p)
           or p.endswith((" ", ".")) or os.path.isreserved(p) for p in parts):
        raise ValueError(f"Unsafe package path {name!r}")
    return Path(*parts)


def archive(data, suffix):
    raw = bytes(wesys.tryDecompress(data))
    magic = b"foxfpkdwin" if suffix.lower() == ".fpkd" else b"foxfpk\0win"
    if raw[:10] != magic or len(raw) < 48 or struct.unpack_from("<I", raw, 10)[0] != len(raw):
        raise ValueError("Invalid native FPK header or declared size")
    result = fpk.FpkFile()
    result.read(raw)
    for name in result.entries:
        safe_rel(name)
    return result


class Model:
    def __init__(self, raw):
        self.raw = bytes(raw)
        self.container = c = FmdlContainer()
        c.readStream(io.BytesIO(self.raw))
        self.strings, ext = FmdlFile.parseStrings(c)
        self.bounds = FmdlFile.parseBoundingBoxes(c)
        self.bones = FmdlFile.parseBones(c, self.strings, self.bounds)
        self.materials = FmdlFile.parseMaterialInstances(c, self.strings)
        self.meshes = FmdlFile.parseMeshes(c, self.bones, self.materials, ext)
        self.groups = FmdlFile.parseMeshGroups(c, self.strings, self.bounds, self.meshes, ext)
        lod = FmdlFile.parseLevelsOfDetail(c)
        ranges = FmdlFile.parseFaceIndices(c)
        face_buffer = FmdlFile.parseBufferOffsets(c)[2]
        for definition in c.segment0Blocks[3]:
            *_,count,first,_,entry = struct.unpack("<BB2xHHHH4xIIQ16x",definition)
            if not 1<=lod<=64 or entry+lod>len(ranges):
                raise ValueError("Invalid native level-of-detail table")
            for start,length in set(ranges[entry:entry+lod]):
                indices = np.frombuffer(c.segment1Blocks[2],"<u2",count=length,offset=face_buffer+2*(first+start))
                if length%3 or (length and indices.max()>=count):
                    raise ValueError("Invalid triangle indices in native level of detail")
        if not self.meshes:
            raise ValueError("Empty native model")
        self.positions, self.uvs, self.faces = [], [], []
        for mesh in self.meshes:
            indices = {v: i for i, v in enumerate(mesh.vertices)}
            pos = np.array([[v.position.x, v.position.y, v.position.z] for v in mesh.vertices])
            uv = np.array([[v.uv[0].u, v.uv[0].v] if v.uv else [0, 0] for v in mesh.vertices])
            tris = np.array([[indices[v] for v in face.vertices] for face in mesh.faces], dtype=np.int32).reshape(-1, 3)
            if not len(pos) or not np.isfinite(pos).all() or not np.isfinite(uv).all():
                raise ValueError("Invalid native vertex coordinates")
            if mesh.vertexFields.hasBoneMapping and any(abs(sum(v.boneMapping.values()) - 1) > .021
                                                         for v in mesh.vertices):
                raise ValueError("Unsupported or invalid native skin weights")
            self.positions.append(pos)
            self.uvs.append(uv)
            self.faces.append(tris)

    def edited(self, target, positions=None, directories=None):
        target = player_id(target)
        blob = bytearray(self.raw)
        desc, = struct.unpack_from("<Q", blob, 8)
        n0, n1, base0, _, base1, _ = struct.unpack_from("<6I", blob, 32)
        offsets = {}
        for i in range(n0):
            block, _, off = struct.unpack_from("<HHI", blob, desc + 8*i)
            offsets[block] = base0 + off
        spans = {}
        for i in range(n1):
            entry = desc + n0*8 + i*12
            block, off, size = struct.unpack_from("<III", blob, entry)
            spans[block] = (base1 + off, size, entry)
        if positions is not None:
            formats = FmdlFile.parseMeshFormatAssignments(self.container, FmdlFile.parseBufferOffsets(self.container))
            if len(positions) != len(self.meshes):
                raise ValueError("Mesh count changed")
            for i, (old, new) in enumerate(zip(self.positions, positions)):
                if new.shape != old.shape or not np.isfinite(new).all():
                    raise ValueError("Vertex count or position is invalid")
                fmt, = struct.unpack_from("<H", self.container.segment0Blocks[3][i], 8)
                offset, stride = next((o, s) for t, f, o, s in formats[fmt] if t == 0 and f == 1)
                view = np.ndarray(old.shape, dtype="<f4", buffer=blob, offset=spans[2][0]+offset,
                                  strides=(stride, 4))
                view[:] = new
                del view
                # Transport the native split normals and tangents through the local change of surface.
                # Preserve authored smoothing and tangent handedness at UV seams.
                tri = self.faces[i]
                if len(tri) and np.max(np.abs(new-old))>1e-8:
                    def directions(points):
                        faces = points[tri]
                        area = np.cross(faces[:,1]-faces[:,0],faces[:,2]-faces[:,0])
                        result = np.zeros_like(points,dtype=float)
                        for corner in tri.T:
                            np.add.at(result,corner,area)
                        return result/np.maximum(1e-12,np.linalg.norm(result,axis=1,keepdims=True))
                    a,b = directions(old),directions(new)
                    cross = np.cross(a,b)
                    denom = 1+np.sum(a*b,axis=1,keepdims=True)
                    for channel,encoding,off,inc in formats[fmt]:
                        if channel not in (2,14) or encoding!=6:
                            continue
                        field = np.ndarray((len(old),4),dtype="<f2",buffer=blob,
                                           offset=spans[2][0]+off,strides=(inc,2))
                        vector = field[:,:3].astype(float)
                        step = np.cross(cross,vector)
                        field[:,:3] = vector+step+np.cross(cross,step)/np.maximum(.01,denom)
                        del field
            for group in self.groups:
                if not group.meshes or group.boundingBox is None:
                    continue
                ix = self.bounds.index(group.boundingBox)
                pts = np.vstack([positions[self.meshes.index(m)] for m in group.meshes])
                box = np.frombuffer(blob, "<f4", 8, offsets[13]+ix*32)
                box[:3] = np.maximum(box[:3], pts.max(0))
                box[4:7] = np.minimum(box[4:7], pts.min(0))
                del box
        # Insert before the extension headers and adjust indexed string descriptors.
        changed = []
        for i, s in enumerate(self.strings):
            new = (directories or {}).get(s)
            if new is None:
                new = ID_PATH.sub(lambda m: m[1]+target, s)
            if new != s:
                changed.append((i, new.encode()))
        if changed:
            start, size, entry = spans[3]
            if any(x[0] > start for x in spans.values()):
                raise ValueError("Unsupported FMDL string block layout")
            defs = [struct.unpack("<HHI", x) for x in self.container.segment0Blocks[12]]
            insert = max(off+n+1 for block, n, off in defs if block == 3)
            new_strings = bytearray()
            for index, encoded in changed:
                struct.pack_into("<HHI", blob, offsets[12]+8*index, 3, len(encoded), insert+len(new_strings))
                new_strings.extend(encoded+b"\0")
            blob[start+insert:start+insert] = new_strings
            struct.pack_into("<I", blob, entry+8, len(blob)-start)
            struct.pack_into("<I", blob, 52, len(blob)-base1)
        return bytes(blob)

    def local_textures(self):
        for mat in self.materials:
            for role, tex in mat.textures:
                match = ID_PATH.search(tex.directory)
                if match:
                    tail = tex.directory[match.end():].strip("/\\")
                    name = PurePosixPath(tex.filename).with_suffix(".ftex").name
                    yield mat, role, match[2], safe_rel(tail + "/#windx11/" + name)


def dds(data):
    raw = bytes(wesys.tryDecompress(data))
    fmt, w, h, depth, mips = struct.unpack_from("<4HB", raw, 8)
    if not (0 < w <= 16384 and 0 < h <= 16384 and depth in (0, 1) and 0 < mips <= 16):
        raise ValueError("Invalid FTEX dimensions or mip chain")
    decoded = bytes(ftex.ftexToDdsBuffer(raw))
    length = sum(ftex.ddsMipmapSize(fmt, w, h, depth, i) for i in range(mips))
    if len(decoded) != (148 if decoded[84:88] == b"DX10" else 128) + length:
        raise ValueError("Truncated or unsupported FTEX payload")
    return decoded


def validate(directory, target=None):
    directory = Path(directory)
    target = player_id(target or directory.name)
    main = directory / "#Win/face.fpk"
    if not main.is_file():
        raise ValueError("The package needs #Win/face.fpk")
    models, refs, shared = 0, set(), set()
    index = runtime.DATA/"common/index.json"
    common = set(json.loads(index.read_text())["files"]) if index.is_file() else None
    for path in directory.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() == ".ftex":
            dds(path.read_bytes())
        if path.suffix.lower() not in (".fpk", ".fpkd"):
            continue
        a = archive(path.read_bytes(), path.suffix)
        manifest = path.with_name(path.name+".xml")
        if manifest.is_file():
            declared = {entry.attrib["FilePath"].replace("\\","/").lstrip("/")
                        for entry in ET.parse(manifest).iter("Entry") if "FilePath" in entry.attrib}
            if declared and declared != set(a.entries):
                raise ValueError(f"XML and packed entries disagree in {manifest.name}")
        if path == main and "face_high.fmdl" not in a.entries:
            raise ValueError("No face_high.fmdl in the face package")
        for name, data in a.entries.items():
            loose = path.with_name(path.stem+"_"+path.suffix[1:]) / safe_rel(name)
            if loose.exists() and loose.read_bytes() != bytes(data):
                raise ValueError(f"Loose and packed copies differ for {name}")
            if name == "face_diff.bin" and (len(data) < 188 or bytes(data[:4]) != b"FACE"):
                raise ValueError("Invalid native face_diff.bin")
            if name.lower().endswith(".fmdl"):
                m = Model(data)
                models += 1
                for mat in m.materials:
                    for role,tex in mat.textures:
                        folder = tex.directory.replace("\\","/").lower().rstrip("/")
                        if folder.startswith("/assets/pes16/model/character/common/"):
                            file = Path(tex.filename.lower()).with_suffix(".ftex").name
                            virtual = folder.replace("/assets/pes16/","asset/",1)+"/#windx11/"+file
                            if common is not None and virtual not in common:
                                raise ValueError(f"Missing shared texture {virtual} for {role}")
                            shared.add(virtual)
                for mat, role, ref_id, rel in m.local_textures():
                    if ref_id != target or not (directory/rel).is_file():
                        raise ValueError(f"Unresolved {mat.name} {role} reference for {ref_id}/{rel}")
                    refs.add(rel.as_posix())
    return {"player":target, "models":models, "local_textures":len(refs),
            "shared_textures":len(shared), "shared_index_checked":common is not None}

