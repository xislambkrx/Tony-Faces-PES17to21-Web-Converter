"""Barycentric triangle rasterization for depth-tested views and UV baking."""
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from PIL import Image
from .package import model_at
from .texture import read_texture


@dataclass
class Part:
    pos: np.ndarray
    uv: np.ndarray
    tri: np.ndarray
    tex: Path
    skin: bool
    hair: bool
    shell: bool


def surfaces(directory):
    parts = []
    for name in ("face_high.fmdl","hair_high.fmdl","oral.fmdl"):
        from .native import archive
        package = (directory/"#Win/face.fpk").read_bytes()
        if name not in archive(package,".fpk").entries:
            continue
        model = model_at(directory,name)
        for mesh,pos,uv,tri in zip(model.meshes,model.positions,model.uvs,model.faces):
            mat = mesh.materialInstance
            rel = next((r for m,role,_,r in model.local_textures()
                        if m==mat and role=="Base_Tex_SRGB"),None)
            if rel is None and mat.shader == "pes_3ddf_basic_color" and len(tri):
                from .texture import solid_preview
                color = dict(mat.parameters).get("SelfColor")
                if color:
                    parts.append(Part(pos,uv,tri,solid_preview(color),False,False,False))
            if rel and len(tri) and "occlusion" not in mat.name.lower():
                skin = "skin" in mat.shader.lower() or (
                    "skin" in mat.name.lower() and rel.name.lower().startswith("face_bsm"))
                hair = name=="hair_high.fmdl" and not skin
                parts.append(Part(pos,uv,tri,directory/rel,skin,hair,"shell" in mat.name.lower()))
    if not any(s.skin for s in parts):
        raise ValueError("No supported local skin base-colour material in this template")
    from .shared import preview_parts
    parts.extend(preview_parts(directory))
    return parts


def fragments(screen, faces, width, height):
    for indices in faces:
        a,b,c = screen[indices,:2]
        lo = np.maximum(np.ceil(np.minimum(np.minimum(a,b),c)).astype(int),0)
        hi = np.minimum(np.floor(np.maximum(np.maximum(a,b),c)).astype(int),(width-1,height-1))
        if np.any(lo>hi):
            continue
        u,v = b-a,c-a
        det = u[0]*v[1]-v[0]*u[1]
        if abs(det)<1e-7:
            continue
        x = np.arange(lo[0],hi[0]+1)-a[0]
        y = np.arange(lo[1],hi[1]+1)[:,None]-a[1]
        j = (x*v[1]-y*v[0])/det
        k = (u[0]*y-u[1]*x)/det
        iy,ix = np.nonzero((j>=-1e-5)&(k>=-1e-5)&(j+k<=1.00001))
        if len(ix):
            w = np.column_stack((1-j[iy,ix]-k[iy,ix],j[iy,ix],k[iy,ix]))
            yield indices, iy+lo[1], ix+lo[0], w


def camera(parts, size):
    skin = max((s for s in parts if s.skin),key=lambda s:len(s.pos)).pos
    lo,hi = skin.min(0),skin.max(0)
    scale = size/(max(hi[1]-lo[1],hi[0]-lo[0])*1.48)
    return (lo+hi)*.5, scale


def render(parts,size=512, yaw=0.,pitch=0.,zoom=1.,sample=None):
    centre,scale = camera(parts,size)
    a,b = np.radians([yaw,pitch])
    ry = np.array([[np.cos(a),0,np.sin(a)],[0,1,0],[-np.sin(a),0,np.cos(a)]])
    rx = np.array([[1,0,0],[0,np.cos(b),-np.sin(b)],[0,np.sin(b),np.cos(b)]])
    colour = np.full((size,size,3),47,np.uint8)
    depth = np.full((size,size),-np.inf,np.float32)
    xyz = np.zeros((size,size,3),np.float32)
    hair = np.zeros((size,size),np.uint8)
    cache = {}
    for part in parts:
        if part.tex not in cache:
            cache[part.tex] = np.asarray(read_texture(part.tex))
        texture = cache[part.tex]
        h,w = texture.shape[:2]
        view = (part.pos-centre)@(rx@ry).T
        xy = view[:,:2]*[scale*zoom,-scale*zoom]+size*.5
        for tri,y,x,weights in fragments(xy,part.tri,size,size):
            z = weights@view[tri,2]
            uv = weights@part.uv[tri]
            pixels = texture[np.clip((uv[:,1]*h).astype(int),0,h-1),np.clip((uv[:,0]*w).astype(int),0,w-1)]
            keep = z>depth[y,x]
            if part.hair:
                keep &= pixels[:,3]>88
            y,x,z = y[keep],x[keep],z[keep]
            depth[y,x] = z
            xyz[y,x] = weights[keep]@part.pos[tri]
            colour[y,x] = pixels[keep,:3]
            hair[y,x] = int(part.hair and (not part.shell or part.tex.name.startswith("hair_shell_")))
            if sample is not None:
                sample(part.tex,y,x,uv[keep])
    return colour,xyz,hair


def scene_file(parts,path):
    import json
    record = [dict(pos=p.pos.tolist(),uv=p.uv.tolist(),tri=p.tri.tolist(),
                   tex=str(p.tex.resolve()),skin=p.skin,hair=p.hair,shell=p.shell) for p in parts]
    path.write_text(json.dumps(record,separators=(",",":")),encoding="utf8")

