import io
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from PIL import Image
from .native import dds, ftex, wesys
from .runtime import DATA, TEXCONV


def solid_preview(color):
    rgba = tuple(round(min(1,max(0,v))*255) for v in color)
    path = DATA/"preview-materials"/(bytes(rgba).hex()+".png")
    if not path.exists():
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
            Image.new("RGBA",(2,2),rgba).save(stream,format="PNG")
        os.replace(stream.name,path)
    return path


def read_texture(path):
    if path.suffix.lower() == ".png":
        with Image.open(path) as image:
            return image.convert("RGBA")
    with Image.open(io.BytesIO(dds(path.read_bytes()))) as image:
        return image.convert("RGBA")


def write_texture(path, image):
    original = path.read_bytes()
    raw = bytes(wesys.tryDecompress(original))
    fmt, w, h, _, mips = struct.unpack_from("<4HB", raw, 8)
    names = {2:"BC1_UNORM", 3:"BC2_UNORM", 4:"BC3_UNORM", 11:"BC7_UNORM", 0:"B8G8R8A8_UNORM"}
    if fmt not in names:
        raise ValueError(f"Unsupported base colour format {fmt}")
    levels = max(1, min(max(image.size).bit_length(), mips + max(image.size).bit_length()-max(w,h).bit_length()))
    with tempfile.TemporaryDirectory() as tmp:
        input_file = Path(tmp)/"surface.png"
        image.save(input_file)
        proc = subprocess.run([TEXCONV,"-nologo","-y","-sepalpha","-f",names[fmt],"-m",str(levels),
                               "-o",tmp,input_file], capture_output=True, text=True, errors="replace")
        if proc.returncode:
            raise ValueError("DDS encoding failed: "+proc.stdout[-700:]+proc.stderr[-400:])
        converted = bytearray(ftex.ddsToFtexBuffer(input_file.with_suffix(".dds").read_bytes(),"SRGB"))
    # Keep template-specific texture type, flags, and metadata; sizes and mip descriptors come from the encoder.
    converted[17:64] = raw[17:64]
    dds(converted)
    path.write_bytes(wesys.compress(converted) if wesys.isCompressed(original) else converted)

