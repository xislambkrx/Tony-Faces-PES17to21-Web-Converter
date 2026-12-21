"""Multi-camera projection into existing native UVs, retaining unobserved template texels."""
import numpy as np
import cv2
from PIL import Image
from .surface import fragments
from .texture import read_texture, write_texture
from .face_colour import FaceColour, blend_skin


def prepare_view(parts,reg,view):
    project,axis = reg.projection(view)
    points = view["points"]
    origin = points[:468,:2].min(0)-15
    scale = 254/max(np.ptp(points[:468,:2],axis=0)+30)
    zmap = np.full((256,256),-np.inf,np.float32)
    projections = []
    for part in parts:
        xy,z = project(part.pos)
        projections.append((xy,z))
        for tri,y,x,weights in fragments((xy-origin)*scale,part.tri,256,256):
            zmap[y,x] = np.maximum(zmap[y,x],weights@z[tri])
    mask = np.uint8(view["mask"]==3)*255
    for contour in ([33,160,158,133,153,144],[362,385,387,263,373,380],[78,81,13,311,308,402,14,178]):
        cv2.fillPoly(mask,[np.int32(points[contour,:2])],0)
    edge = cv2.distanceTransform(mask,cv2.DIST_L2,3)/max(2,np.ptp(points[:468,0])*.045)
    return projections,axis,zmap,origin,scale,edge


def bake(parts,reg,views,resolution,log,check=lambda:None,*,colour=FaceColour(),preview=None):
    skins = [p for p in parts if p.skin]
    prepared = [prepare_view(skins,reg,v) for v in views]
    directions = []
    for part in skins:
        _, weld = np.unique(np.round(part.pos,6),axis=0,return_inverse=True)
        normals = np.zeros((int(weld.max())+1,3))
        tris = part.pos[part.tri]
        area = np.cross(tris[:,1]-tris[:,0],tris[:,2]-tris[:,0])
        for corner in part.tri.T:
            np.add.at(normals,weld[corner],area)
        normals /= np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-12)
        directions.append(normals[weld])
    changed = 0
    for texture in sorted({p.tex for p in skins}):
        log("Baking "+texture.name)
        native = read_texture(texture)
        size = (resolution,max(1,round(resolution*native.height/native.width)))
        # The fourth PES channel is a material mask. Zero-alpha pixels still carry skin RGB.
        template = np.stack([np.asarray(band.resize(size,Image.Resampling.LANCZOS))
                             for band in native.split()],axis=-1)
        # Sample homologous cheek points to tint uncovered scalp, ears, and neck.
        from scipy.spatial import cKDTree
        samples = [p for p in skins if p.tex==texture]
        vertices = np.vstack([p.pos for p in samples])
        uv_samples = np.vstack([p.uv for p in samples])
        cheek = [50,101,118,205,280,330,347,425]
        nn = cKDTree(vertices).query(reg.fitted[cheek])[1]
        pixels = np.clip((uv_samples[nn]*size).astype(int),0,np.array(size)-1)
        donor = np.median(template[pixels[:,1],pixels[:,0],:3],axis=0)
        desired = []
        for v in views:
            coords = np.clip(np.int32(v["points"][cheek,:2]),0,np.array(v["rgb"].shape[1::-1])-1)
            desired.extend(v["rgb"][coords[:,1],coords[:,0]])
        desired = np.median(desired,axis=0)
        # Process in horizontal strips to keep the 4096 mode bounded on 8 GB cards.
        for low in range(0,size[1],256):
            check()
            rows = min(256,size[1]-low)
            sums = np.zeros((rows,size[0],3),np.float32)
            weights = np.zeros((rows,size[0]),np.float32)
            soft_edge = np.zeros_like(weights)
            strip = template[low:low+rows,:,:3]
            for i,part in enumerate(skins):
                if part.tex!=texture:
                    continue
                uv = part.uv*np.array(size)-[.5,low+.5]
                for tri,y,x,bary in fragments(uv,part.tri,size[0],rows):
                    for v,(proj,axis,depth,origin,scale,edge) in zip(views,prepared):
                        xy,z = proj[i]
                        photo = bary@xy[tri]
                        where = np.int32(np.rint((photo-origin)*scale)).clip(0,255)
                        visible = (bary@z[tri]) >= depth[where[:,1],where[:,0]]-.002
                        h,w = edge.shape
                        valid = visible & (photo[:,0]>=0)&(photo[:,0]<w-1)&(photo[:,1]>=0)&(photo[:,1]<h-1)
                        if not valid.any():
                            continue
                        ix,iy = photo[valid].T
                        px,py = ix.astype(int),iy.astype(int)
                        angle = np.abs(bary[valid]@(directions[i][tri]@axis))
                        height = bary[valid]@part.pos[tri,1]
                        forehead = np.clip((reg.fitted[10,1]+.007-height)/.032,0,1)
                        jaw = np.clip((height-reg.fitted[152,1]+.017)/.033,0,1)
                        boundary = edge[py,px]
                        facing = np.clip(angle/.58,0,1)
                        factor = np.minimum(boundary,1)*facing**2*float(v["quality"])*forehead*jaw
                        keep = factor>.015
                        if not keep.any():
                            continue
                        dx,dy = (ix-px)[:,None],(iy-py)[:,None]
                        pic = v["rgb"]
                        rgb = (1-dy)*((1-dx)*pic[py,px]+dx*pic[py,px+1])+dy*((1-dx)*pic[py+1,px]+dx*pic[py+1,px+1])
                        yy,xx = y[valid][keep],x[valid][keep]
                        sums[yy,xx] += rgb[keep]*factor[keep,None]
                        weights[yy,xx] += factor[keep]
                        if preview is not None or colour.softness:
                            # Widen the transition in photo/mesh space, independent of UV seams
                            # and of how many photographs cover a texel.
                            fade = np.minimum.reduce((boundary/3, facing,
                                (reg.fitted[10,1]+.007-height)/.065,
                                (height-reg.fitted[152,1]+.017)/.070)).clip(0,1)[keep]
                            soft_edge[yy,xx] = np.maximum(soft_edge[yy,xx],fade*fade*(3-2*fade))
            valid = weights>.015
            changed += int(valid.sum())
            sums[valid] /= weights[valid,None]
            alpha = np.where(valid,.94*np.clip(weights/.25,0,1),0)
            if preview is None:
                strip[:] = blend_skin(strip,sums,alpha,soft_edge,donor,desired,colour)
            else:
                preview.add_strip(texture,size,low,strip,sums,alpha,soft_edge,donor,desired)
        if preview is None:
            write_texture(texture,Image.fromarray(template))
    if changed<resolution*resolution*.009:
        raise ValueError("Insufficient visible skin coverage for a reliable UV bake")
    return changed

