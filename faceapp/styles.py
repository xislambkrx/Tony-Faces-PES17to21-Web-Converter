"""Local CLIP text and image embeddings. Model weights stay in the setup cache."""
from functools import lru_cache
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps
import onnxruntime as ort
from .runtime import MODELS, ASSETS


def session(kind):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    providers = ["CPUExecutionProvider"]
    if "CUDAExecutionProvider" in ort.get_available_providers():
        providers.insert(0,("CUDAExecutionProvider",{"gpu_mem_limit":1024**3}))
    return ort.InferenceSession(str(MODELS/(kind+"_model_quantized.onnx")),opts,providers=providers)


@lru_cache(maxsize=1)
def labels():
    prompts = json.loads((ASSETS/"hairstyle-prompts.json").read_text())
    model = session("text")
    tokens = np.full((len(prompts),max(map(len,prompts.values()))),49407,dtype=np.int64)
    for i,ids in enumerate(prompts.values()):
        tokens[i,:len(ids)] = ids
    vectors = model.run(["text_embeds"],{"input_ids":tokens})[0]
    vectors /= np.linalg.norm(vectors,axis=1,keepdims=True)
    return list(prompts),vectors


@lru_cache(maxsize=1)
def vision_session():
    return session("vision")


def classify(rgb,mask,points):
    names,text = labels()
    # Preserve face/hair context for zero-shot labels, mute distracting background outside the head.
    lo,hi = points[:468,:2].min(0),points[:468,:2].max(0)
    span = hi-lo
    lo = (lo-span*[.42,.68]).astype(int)
    hi = (hi+span*[.42,.35]).astype(int)
    im = Image.fromarray(rgb).crop((*lo,*hi))
    im = ImageOps.pad(im,(224,224),method=Image.Resampling.BICUBIC,color=(127,127,127))
    pixels = np.asarray(im,np.float32)/255
    pixels -= np.array([.48145466,.4578275,.40821073],np.float32)
    pixels /= np.array([.26862954,.26130258,.27577711],np.float32)
    vec = vision_session().run(["image_embeds"],{"pixel_values":pixels.transpose(2,0,1)[None]})[0][0]
    vec /= max(np.linalg.norm(vec),1e-8)
    style = names[np.argmax(text@vec)]
    if np.count_nonzero(mask)<.012*np.prod(span):
        style = "Bald"
    return style,vec

