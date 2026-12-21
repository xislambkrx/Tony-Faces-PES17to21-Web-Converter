"""Face-tone controls shared by the live preview and the native texture bake."""
from dataclasses import asdict, dataclass
import re

import numpy as np


@dataclass(frozen=True)
class FaceColour:
    match: int = 0
    softness: int = 0
    brightness: int = 0
    warmth: int = 0
    target: str | None = None

    @classmethod
    def from_dict(cls, values):
        settings = cls(**(values or {}))
        for key,lo,hi in (("match",0,100),("softness",0,100),("brightness",-40,40),("warmth",-30,30)):
            value = getattr(settings,key)
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError(f"Face colour {key} must be between {lo} and {hi}.")
        if settings.target is not None and (not isinstance(settings.target,str)
                                            or not re.fullmatch(r"#[a-fA-F0-9]{6}",settings.target)):
            raise ValueError("Choose a valid RGB skin tone.")
        return settings

    def values(self):
        return asdict(self)


def blend_skin(native, photo, alpha, edge, donor, desired, settings):
    """Composite RGB only. The caller owns the native material/alpha channel."""
    match = settings.match/100
    target = donor
    if settings.target is not None:
        target = np.frombuffer(bytes.fromhex(settings.target[1:]),dtype=np.uint8).astype(np.float32)
    automatic = .78*np.clip(desired-donor,-38,38)
    # At full match, the surrounding native skin is the fixed colour reference.
    tint = (1-match)*automatic
    distance = np.linalg.norm((native.astype(np.float32)-donor)/[100,80,75],axis=-1)
    base = np.uint8(np.clip(native+np.exp(-distance**2)[...,None]*tint,0,255))
    adjustment = settings.brightness + np.array([.75,0,-.75])*settings.warmth
    colour = np.clip(photo + match*(target-desired) + adjustment,0,255)
    opacity = (alpha * (1-settings.softness/100*(1-edge)))[...,None]
    return np.uint8(np.clip(base*(1-opacity)+colour*opacity,0,255))


class PreviewLayers:
    """Record which baked skin texel is visible at each pixel of the fitted head."""
    def __init__(self, parts, size=400):
        from .surface import render
        self.ids = {tex:i for i,tex in enumerate(sorted({p.tex for p in parts if p.skin}))}
        self.surface = np.full((size,size),-1,np.int32)
        self.uv = np.zeros((size,size,2),np.float32)
        def sample(tex,y,x,uv):
            self.surface[y,x] = self.ids.get(tex,-1)
            self.uv[y,x] = uv
        self.native,_,_ = render(parts,size=size,yaw=12,sample=sample)
        self.photo = np.zeros((size,size,3),np.float32)
        self.alpha = np.zeros((size,size),np.float32)
        self.edge = np.zeros_like(self.alpha)
        self.donor = np.zeros_like(self.photo)
        self.desired = np.zeros_like(self.photo)

    def add_strip(self,texture,size,low,native,photo,alpha,edge,donor,desired):
        y,x = np.nonzero(self.surface==self.ids[texture])
        px,py = np.clip((self.uv[y,x]*size).astype(int),0,np.array(size)-1).T
        here = (py>=low)&(py<low+len(native))
        y,x,py,px = y[here],x[here],py[here]-low,px[here]
        self.native[y,x] = native[py,px]
        self.photo[y,x] = photo[py,px]
        self.alpha[y,x] = alpha[py,px]
        self.edge[y,x] = edge[py,px]
        self.donor[y,x] = donor
        self.desired[y,x] = desired

    def save(self,path):
        skin = self.surface>=0
        np.savez_compressed(path,background=self.native,skin=skin,native=self.native[skin],
                            photo=self.photo[skin],alpha=self.alpha[skin],edge=self.edge[skin],
                            donor=self.donor[skin],desired=self.desired[skin])


def preview_image(layers,settings):
    result = layers["background"].copy()
    result[layers["skin"]] = blend_skin(layers["native"],layers["photo"],layers["alpha"],
                                        layers["edge"],layers["donor"],layers["desired"],settings)
    return result
