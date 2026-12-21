"""Local models are opened one at a time. Photo cache is keyed by content."""
from pathlib import Path
import hashlib
import os
import tempfile
import numpy as np
import cv2
from PIL import Image, ImageOps
import mediapipe as mp
from .runtime import DATA, MODELS, sha
from .styles import classify

V = mp.tasks.vision


def base(name):
    return mp.tasks.BaseOptions(model_asset_path=str(MODELS/name))


def rgb_image(pixels):
    return mp.Image(image_format=mp.ImageFormat.SRGB,data=np.ascontiguousarray(pixels))


def landmarks(rgb):
    options = V.FaceLandmarkerOptions(base_options=base("face_landmarker.task"),num_faces=2,
        min_face_detection_confidence=.45,output_facial_transformation_matrixes=True)
    with V.FaceLandmarker.create_from_options(options) as detector:
        r = detector.detect(rgb_image(rgb))
    if len(r.face_landmarks)!=1:
        raise ValueError("Use a photograph with one clearly visible face. Include a frontal view.")
    h,w = rgb.shape[:2]
    pts = np.array([[p.x*w,p.y*h,p.z*w] for p in r.face_landmarks[0]])
    return pts, np.array(r.facial_transformation_matrixes[0])[:3,:3]


def categories(rgb):
    opts = V.ImageSegmenterOptions(base_options=base("selfie.tflite"),output_category_mask=True,
                                   output_confidence_masks=False)
    with V.ImageSegmenter.create_from_options(opts) as seg:
        result = seg.segment(rgb_image(rgb))
        return result.category_mask.numpy_view().reshape(rgb.shape[:2]).copy()


def descriptor(rgb,mask,land):
    h,w = mask.shape
    low,high = land[:468,:2].min(0),land[:468,:2].max(0)
    span = np.maximum(high-low,1)
    a = np.maximum((low-span*[.55,.85]).astype(int),0)
    b = np.minimum((high+span*[.55,.65]).astype(int),[w,h])
    crop = rgb[a[1]:b[1],a[0]:b[0]].copy()
    selected = mask[a[1]:b[1],a[0]:b[0]].astype(bool)
    crop[~selected] = 127
    silhouette = cv2.resize(selected.astype(np.float32),(8,8),interpolation=cv2.INTER_AREA).ravel()
    color = np.median(crop[selected],axis=0) if selected.any() else np.array([45,35,28])
    opts = V.ImageEmbedderOptions(base_options=base("hair_embedder.tflite"),l2_normalize=True)
    with V.ImageEmbedder.create_from_options(opts) as embedder:
        embedding = embedder.embed(rgb_image(crop)).embeddings[0].embedding.copy().ravel()
    return np.r_[embedding,silhouette,color/255].astype(np.float32)


def analyze(path,restore=False):
    cache = DATA/"photo-cache"/(sha(path)+f"-v5-{int(restore)}.npz")
    if cache.exists():
        with np.load(cache,allow_pickle=False) as data:
            return dict(data)
    with Image.open(path) as raw:
        img = ImageOps.exif_transpose(raw).convert("RGB")
        scout = img.copy()
        scout.thumbnail((1500,1500),Image.Resampling.LANCZOS)
        detected,_ = landmarks(np.asarray(scout))
        coordinates = detected[:468,:2]*[img.width/scout.width,img.height/scout.height]
        lo,hi = coordinates.min(0),coordinates.max(0)
        span = hi-lo
        lo = np.maximum(lo-span*[.65,.95],0).astype(int)
        hi = np.minimum(hi+span*[.65,.7],img.size).astype(int)
        crop = img.crop((*lo,*hi))
        crop.thumbnail((1800,1800),Image.Resampling.LANCZOS)
        rgb = np.asarray(crop)
        if restore and min(crop.size)<500:
            denoised = cv2.bilateralFilter(rgb,5,16,5)
            up = cv2.resize(denoised,None,fx=1.5,fy=1.5,interpolation=cv2.INTER_CUBIC)
            rgb = cv2.addWeighted(up,1.30,cv2.GaussianBlur(up,(0,0),.9),-.30,0)
    pts,rotation = landmarks(rgb)
    width = np.ptp(pts[:468,0])
    if width < 48:
        raise ValueError(f"{Path(path).name}: face is too small ({width:.0f} pixels).")
    try:
        mask = categories(rgb)
    except (ValueError,RuntimeError,OSError):
        mask = np.zeros(rgb.shape[:2],np.uint8)
        cv2.fillConvexPoly(mask,cv2.convexHull(np.int32(pts[:468,:2])),3)
        segmentation_ok = False
    else:
        segmentation_ok = True
    try:
        if not segmentation_ok:
            raise ValueError("Hair segmentation unavailable")
        hair = descriptor(rgb,mask==1,pts)
        style,clip = classify(rgb,mask==1,pts)
    except (ValueError,RuntimeError,OSError):
        hair,clip,style = np.array([]),np.array([]),"Unknown"
    # Correct mild colour casts while retaining the photographed skin colour.
    skin = mask==3
    if skin.sum() < 120:
        raise ValueError("The face is obscured or too small for texture projection")
    neutrals = rgb[np.ptp(rgb.astype(float),axis=2)<22]
    if len(neutrals)>100:
        avg = np.mean(neutrals,axis=0)
        rgb = np.uint8(np.clip(rgb*np.clip(avg.mean()/np.maximum(avg,1),.94,1.06),0,255))
    # Remove a fraction of broad illumination gradients without erasing facial hair or fine detail.
    support = skin.astype(np.float32)
    lum = cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY).astype(np.float32)
    sigma = max(3,width*.12)
    smooth = cv2.GaussianBlur(lum*support,(0,0),sigma)/np.maximum(.01,cv2.GaussianBlur(support,(0,0),sigma))
    gain = np.clip((np.median(lum[skin])+1)/(smooth+1),.82,1.22)**.4
    rgb = np.uint8(np.clip(rgb*np.where(skin,gain,1)[:,:,None],0,255))
    result = dict(rgb=rgb,points=pts,rotation=rotation,mask=mask,hair=hair,style=style,clip=clip,
                  quality=np.array(min(width/250,1)*max(.12,abs(rotation[2,2]))))
    cache.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache.parent,delete=False) as stream:
        np.savez_compressed(stream,**result)
    os.replace(stream.name,cache)
    return result

