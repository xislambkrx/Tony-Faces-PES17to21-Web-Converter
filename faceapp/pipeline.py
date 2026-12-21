from contextlib import contextmanager
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import shutil
import tempfile
import time
import uuid
import cv2
import numpy as np
from PIL import Image
from . import runtime
from .bake import bake
from .face_colour import FaceColour, PreviewLayers
from .library import items, location, rank, LIB, hair_label
from .native import REAL, player_id, validate
from .package import build
from .registration import Registration
from .sider import install
from .surface import render, surfaces
from .texture import read_texture, write_texture
from .vision import analyze


def check_fit(before,after):
    from scipy.spatial import cKDTree
    skin0 = np.vstack([p.pos for p in before if p.skin])
    skin1 = np.vstack([p.pos for p in after if p.skin])
    if skin0.shape!=skin1.shape:
        raise ValueError("Native skin vertex count changed")
    neck = skin0[:,1]<np.percentile(skin0[:,1],2)
    neck_shift = np.linalg.norm(skin1[neck]-skin0[neck],axis=1).max()
    if neck_shift>.001:
        raise ValueError("Neck boundary moved more than one millimetre")
    h0 = [p.pos for p in before if p.hair and not p.shell]
    h1 = [p.pos for p in after if p.hair and not p.shell]
    error = 0.
    if h0:
        h0,h1 = np.vstack(h0),np.vstack(h1)
        d,nearest = cKDTree(skin0).query(h0)
        roots = d<.009
        if roots.any():
            gap = np.linalg.norm(h1[roots]-skin1[nearest[roots]],axis=1)-d[roots]
            error = float(np.percentile(np.abs(gap),98))
            if error>.008:
                raise ValueError("Hair roots moved too far from the native scalp. Reset the hair fit adjustments.")
    return {"neck_shift_mm":round(float(neck_shift)*1000,3),"hair_root_change_mm_p98":round(error*1000,3)}


@contextmanager
def job_lock(job):
    job.mkdir(parents=True,exist_ok=True)
    with (job/"lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as e:
            raise ValueError("This generation job is already running") from e
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def tint(parts, color, hair_rel):
    for texture in {part.tex for part in parts if part.hair and part.tex in hair_rel}:
        img = np.array(read_texture(texture))
        rgb = img[:,:,:3]
        visible = img[:,:,3]>128
        if np.count_nonzero(visible)<16:
            continue
        src = np.median(rgb[visible],axis=0)
        factor = np.clip((np.array(color)+12)/(src+12),.45,2)
        img[:,:,:3] = np.uint8(np.clip(rgb*(.35+.65*factor),0,255))
        write_texture(texture,Image.fromarray(img))


def apply_hair_colour(parts,options,feature):
    col = options.get("color")
    if col or feature is not None:
        color = [int(col[i:i+2],16) for i in (1,3,5)] if col else feature[-3:]*255
        textures = {s.tex for s in parts if s.hair} - {s.tex for s in parts if s.skin}
        tint(parts,color,textures)


def generate(req,log=print,progress=lambda n:None,check=lambda:None,*,preview_path=None):
    pid = player_id(req.get("player","")) if preview_path is None else None
    colour = FaceColour.from_dict(req.get("face_colour"))
    paths = [Path(p) for p in req["photos"]]
    if not paths or any(p.suffix.lower() not in {".jpg",".jpeg",".png",".webp"} for p in paths):
        raise ValueError("Add at least one JPG, PNG, or WebP photograph")
    resolution = int(req.get("resolution",2048))
    if resolution not in (1024,2048,4096):
        raise ValueError("Choose 1024, 2048 or 4096 pixels")
    options = req.get("hair_options",{})
    def stage(n,message):
        check()
        progress(n)
        log(message)
    stage(4,"Detecting face, pose and visible hair")
    views = []
    for path in paths:
        check()
        try:
            view = analyze(path,req.get("restore_photo",False))
            log(f"{path.name}: {np.ptp(view['points'][:468,0]):.0f} face pixels, view weight {view['quality']:.2f}")
            views.append(view)
        except ValueError as e:
            log(f"Skipped {path.name}: {e}")
    if not views or max(abs(v["rotation"][2,2]) for v in views)<.55:
        raise ValueError("Add a clear frontal or near-frontal view of the same person")
    stage(22,"Matching local hairstyles")
    rows = items()
    if not rows:
        raise ValueError("Import a native template in Setup first")
    hair_views = [v for v in views if v["hair"].size]
    if hair_views:
        feature = np.average([v["hair"] for v in hair_views],axis=0,weights=[float(v["quality"]) for v in hair_views])
        feature[:-67] /= max(1e-6,np.linalg.norm(feature[:-67]))
        clip = np.mean([v["clip"] for v in hair_views],axis=0)
        best = max(hair_views,key=lambda v:v["quality"])
        matches = rank(feature,rows,clip/max(1e-6,np.linalg.norm(clip)),str(best["style"]))
        log("Estimated hairstyle: "+str(best["style"]))
    else:
        feature = None
        matches = [(1.,r) for r in rows]
        log("Hair classification unavailable. Using a compatible native template.")
    chosen = matches[0][1]
    if req.get("hair"):
        chosen = next((r for r in rows if r["key"]==req["hair"]),None)
        if not chosen:
            raise ValueError("The selected hairstyle is no longer in the library")
    log("Selected hairstyle: "+hair_label(chosen))
    if matches[0][0]>.5 or (len(matches)>1 and matches[1][0]-matches[0][0]<.035):
        log("Low confidence hairstyle match. Alternatives: "+", ".join(hair_label(r) for _,r in matches[1:4]))
    template = location(chosen)
    stage(28,"Registering the photographed face to native PES vertices")
    with np.load(LIB/chosen["key"]/"anchors.npz") as a:
        reg = Registration(a["points"],a["xyz"],views)
    template_parts = surfaces(template)
    strength = reg.constrain(template_parts)
    log(f"Native triangle orientation check passed at {strength:.0%} fitting strength")
    if preview_path is not None:
        stage(40,"Preparing the fitted head for colour editing")
        with tempfile.TemporaryDirectory(dir=preview_path.parent) as tmp:
            head = Path(tmp)/chosen["player"]
            build(template,head,head.name,warp=reg.warp,hair_adjust=options)
            parts = surfaces(head)
            apply_hair_colour(parts,options,feature)
            layers = PreviewLayers(parts)
            stage(65,"Projecting the photos for the live colour preview")
            bake(parts,reg,views,512,log,check,preview=layers)
            check()
            layers.save(preview_path)
        return dict(preview_file=str(preview_path),hairstyle=chosen["key"])
    key = hashlib.sha256(json.dumps(["v10",pid,chosen["key"],req.get("restore_photo",False),[runtime.sha(p) for p in paths],
                                     resolution,options],sort_keys=True).encode()).hexdigest()
    job = runtime.DATA/"jobs"/key
    export = Path(req["export"]).resolve()
    export.mkdir(parents=True,exist_ok=True)
    with job_lock(job):
        geometry = job/"geometry"
        stage(35,"Fitting head and hair while retaining the native rig")
        if not geometry.is_dir():
            with tempfile.TemporaryDirectory(dir=job) as tmp:
                stage_path = Path(tmp)/pid
                build(template,stage_path,pid,warp=reg.warp,hair_adjust=options)
                os.replace(stage_path,geometry)
        stage(48,"Projecting visible skin into the native UV map")
        baked = job/"baked"
        if colour != FaceColour():
            colour_hash = hashlib.sha256(json.dumps(colour.values(),sort_keys=True).encode()).hexdigest()[:20]
            baked = job/("baked-face-colour-"+colour_hash)
        if not baked.exists():
            with tempfile.TemporaryDirectory(dir=job) as tmp:
                stage_path = Path(tmp)/pid
                shutil.copytree(geometry,stage_path)
                parts = surfaces(stage_path)
                def report(msg):
                    check()
                    log(msg)
                pixels = bake(parts,reg,views,resolution,report,check,colour=colour)
                log(f"Projected {pixels:,} visible UV texels")
                apply_hair_colour(parts,options,feature)
                validate(stage_path,pid)
                os.replace(stage_path,baked)
        else:
            log("Resumed verified texture checkpoint")
        stage(85,"Re-importing packed models and checking texture dependencies")
        info = validate(baked,pid)
        info.update(check_fit(template_parts,surfaces(baked)))
        with tempfile.TemporaryDirectory(dir=export) as tmp:
            bundle = Path(tmp)/"result"
            target = bundle/REAL/pid
            shutil.copytree(baked,target)
            info.update(name=req.get("name",""),template=chosen["player"],
                        hairstyle=chosen["key"],views=len(views),resolution=resolution,
                        in_game_tested=False,hairstyle_name=hair_label(chosen),face_colour=colour.values(),
                        alternatives=[hair_label(r) for _,r in matches[1:4]])
            out = publish_export(bundle,export,pid,info,stage)
    return finish_export(out,pid,info,req,stage,log,progress)


def publish_export(bundle,export,pid,info,stage):
    rgb,_,_ = render(surfaces(bundle/REAL/pid))
    Image.fromarray(rgb).save(bundle/"preview.png")
    runtime.atomic_json(bundle/"validation.json",info)
    stage(94,"Publishing validated native package")
    out = export/(pid+"-"+time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6])
    os.replace(bundle,out)
    return out


def finish_export(out,pid,info,req,stage,log,progress):
    package = out/REAL/pid
    if req.get("install"):
        stage(97,"Installing validated files into the selected Sider root")
        try:
            conflicts = install(package,req["sider"],pid)
        except Exception as exc:
            raise RuntimeError(f"Exported to {out}. Installation failed: {exc}") from exc
        for conflict in conflicts:
            log("Existing face overridden by AI-Faces priority: "+conflict)
    progress(100)
    return dict(output=str(out),package=str(package),installed=bool(req.get("install")),**info)

