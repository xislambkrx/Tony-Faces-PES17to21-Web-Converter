import json
from pathlib import Path
import subprocess
import tempfile
from PIL import Image
from .runtime import ASSETS, BLENDER
from .surface import camera
from .texture import read_texture


def thumbnail(parts,dest,log=print):
    centre,scale = camera(parts,320)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        textures = {}
        meshes = []
        for part in parts:
            if part.tex not in textures:
                target = tmp/(str(len(textures))+".png")
                image = read_texture(part.tex)
                image.thumbnail((512,512))
                image.save(target)
                textures[part.tex] = str(target)
            meshes.append(dict(pos=part.pos.tolist(),tri=part.tri.tolist(),uv=part.uv.tolist(),
                               texture=textures[part.tex],alpha=part.hair))
        scene = tmp/"scene.json"
        scene.write_text(json.dumps(dict(meshes=meshes,centre=centre.tolist(),span=320/scale,
                                         output=str(dest.resolve()))))
        args = [BLENDER,"-b","--factory-startup","--python-exit-code","1","--python",
                ASSETS/"scripts/blender_thumbnail.py","--",scene]
        proc = subprocess.run(args,capture_output=True,text=True,errors="replace",timeout=180)
        if proc.returncode or not dest.exists():
            raise RuntimeError("Blender thumbnail failed. "+(proc.stdout+proc.stderr)[-1200:])
        for line in proc.stdout.splitlines():
            if line.startswith("Renderer "):
                log(line)

