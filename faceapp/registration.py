import numpy as np
from scipy.interpolate import RBFInterpolator
from scipy.spatial import cKDTree
from .surface import render
from .vision import landmarks


def anchors(parts):
    portrait,_,hair = render(parts)
    image_points,_ = landmarks(portrait)
    _,xyz,_ = render([s for s in parts if s.skin])
    y,x = np.nonzero(np.any(xyz!=0,axis=2))
    tree = cKDTree(np.column_stack((x,y)))
    _,nearest = tree.query(image_points[:468,:2])
    return image_points[:468], xyz[y[nearest],x[nearest]], portrait, hair


def similarity(a,b):
    ca,cb = a.mean(0),b.mean(0)
    u,sv,vt = np.linalg.svd((a-ca).T@(b-cb))
    sign = np.ones(3)
    sign[-1] = np.sign(np.linalg.det(u@vt))
    rot = (u*sign)@vt
    scale = np.sum(sv*sign)/np.sum((a-ca)**2)
    return scale*rot, cb-ca@(scale*rot)


def control_indices(xyz):
    indices = [1,4,33,263,152,10,61,291,234,454,168,17,13,14,98,327,172,397,70,300]
    dist = np.min(np.linalg.norm(xyz[:,None]-xyz[indices],axis=2),axis=1)
    while len(indices)<105 and dist.max()>.002:
        i = int(dist.argmax())
        indices.append(i)
        dist = np.minimum(dist,np.linalg.norm(xyz-xyz[i],axis=1))
    _,keep = np.unique(np.round(xyz[indices],5),axis=0,return_index=True)
    return np.array(indices)[np.sort(keep)]


class Registration:
    def __init__(self, image_points, xyz, views):
        self.xyz = np.asarray(xyz,dtype=float)
        self.indices = ids = control_indices(self.xyz)
        stable = [33,263,133,362,168,6,197,234,454,127,356,10,152]
        face_width = np.ptp(self.xyz[:,0])
        px_scale = face_width/np.ptp(image_points[:,0])
        deltas,weights = [],[]
        for v in views:
            observed = v["points"][:468]
            rot,shift = similarity(observed[stable],image_points[stable])
            delta = (observed@rot+shift-image_points)*px_scale*[1,-1,-.65]
            deltas.append(delta)
            weights.append(float(v["quality"]))
        delta = np.average(deltas,axis=0,weights=weights)
        # Keep rigged eyelids, lip seal, and the neck socket close to their native pivots.
        delta = np.clip(delta,-.012,.012)
        self.protected = self.xyz[[33,133,263,362,13,14,61,291]]
        self.origin = self.xyz.mean(0)
        self.scale = face_width
        self.chin = self.xyz[152,1]
        self.rbf = RBFInterpolator((self.xyz[ids]-self.origin)/face_width,delta[ids],
                                   smoothing=.006,kernel="thin_plate_spline")
        self.surface = cKDTree(self.xyz)
        self.pivots = cKDTree(self.protected)
        self.strength = 1.
        self.fitted = self.warp(self.xyz)

    def warp(self,p):
        p = np.asarray(p)
        distance = self.surface.query(p)[0]
        pivot = self.pivots.query(p)[0]
        gate = np.exp(-(distance/.045)**2)*np.clip((p[:,1]-self.chin+.025)/.028,0,1)
        gate *= np.clip(pivot/.020,.02,1)
        delta = self.rbf((p-self.origin)/self.scale)
        return p+self.strength*np.clip(delta,-.012,.012)*gate[:,None]

    def constrain(self,parts):
        """Choose a shared deformation strength so adjacent native meshes stay connected."""
        metrics = []
        for part in parts:
            delta = self.warp(part.pos)-part.pos
            t = part.pos[part.tri]
            normal = np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0])
            valid = np.linalg.norm(normal,axis=1)>1e-8
            metrics.append((t[valid],delta[part.tri][valid],normal[valid]))
        for strength in (1.,.75,.5,.35,.2,.1):
            good = True
            for t,delta,norm in metrics:
                new = t+strength*delta
                normal = np.cross(new[:,1]-new[:,0],new[:,2]-new[:,0])
                if np.any(np.sum(norm*normal,axis=1)<.08*np.sum(norm*norm,axis=1)):
                    good = False
                    break
            if good:
                self.strength = strength
                self.fitted = self.warp(self.xyz)
                return strength
        raise ValueError("Registration would fold native triangles. Use a clearer frontal photograph.")

    def projection(self,view):
        """Fit the view camera then correct small local reprojection residuals."""
        _,ids = np.unique(np.round(self.fitted,5),axis=0,return_index=True)
        xyz = self.fitted[ids]
        observed = view["points"][ids,:2]
        centre = xyz.mean(0)
        x = np.column_stack(((xyz-centre)/self.scale,np.ones(len(xyz))))
        matrix = np.linalg.lstsq(x,observed,rcond=None)[0]
        residual = observed-x@matrix
        rbf = RBFInterpolator(x[:,:3],residual,smoothing=.002,kernel="thin_plate_spline")
        axis = -np.cross(matrix[:3,0],matrix[:3,1])
        axis /= np.linalg.norm(axis)
        def project(pos):
            a = (pos-centre)/self.scale
            return a@matrix[:3]+matrix[3]+rbf(a), pos@axis
        return project,axis

