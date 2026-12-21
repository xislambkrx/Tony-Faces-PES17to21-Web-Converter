import numpy as np
from PySide6 import QtCore as C, QtWidgets as W
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from OpenGL import GL as gl


class OrbitView(QOpenGLWidget):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.textures = {}
        self.yaw = self.pitch = 0.
        self.zoom = 1.
        self.anchor = None
        self.centre = np.zeros(3)
        self.span = .28
        self.setMinimumSize(260,300)
        self.setToolTip("Drag to rotate. Scroll to zoom. Double-click to reset.")

    def load(self,path):
        from .surface import camera, surfaces
        from .texture import read_texture
        parts = surfaces(path)
        self.centre,scale = camera(parts,1)
        self.span = 1/scale
        self.parts = [(p,np.ascontiguousarray(p.pos[p.tri].reshape(-1,3),dtype=np.float32),
                       np.ascontiguousarray(p.uv[p.tri].reshape(-1,2),dtype=np.float32)) for p in parts]
        self.images = {p.tex:np.ascontiguousarray(read_texture(p.tex)) for p in parts}
        self.makeCurrent()
        if self.textures:
            gl.glDeleteTextures(list(self.textures.values()))
        self.textures = {}
        self.doneCurrent()
        self.yaw = self.pitch = 0.
        self.zoom = 1.
        self.update()

    def initializeGL(self):
        gl.glClearColor(.095,.114,.13,1)
        gl.glEnable(gl.GL_DEPTH_TEST)
        gl.glEnable(gl.GL_TEXTURE_2D)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT,1)

    def paintGL(self):
        gl.glColorMask(True,True,True,True)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT|gl.GL_DEPTH_BUFFER_BIT)
        if not self.parts:
            return
        # Keep the Qt composition surface opaque. Native skin alpha stores material data.
        gl.glColorMask(True,True,True,False)
        gl.glDisable(gl.GL_BLEND)
        gl.glMatrixMode(gl.GL_PROJECTION)
        gl.glLoadIdentity()
        aspect = self.width()/max(self.height(),1)
        half = self.span*.53/self.zoom
        gl.glOrtho(-half*max(aspect,1),half*max(aspect,1),-half/min(aspect,1),half/min(aspect,1),-3,3)
        gl.glMatrixMode(gl.GL_MODELVIEW)
        gl.glLoadIdentity()
        gl.glRotatef(self.pitch,1,0,0)
        gl.glRotatef(self.yaw,0,1,0)
        gl.glTranslatef(*(-self.centre))
        gl.glEnableClientState(gl.GL_VERTEX_ARRAY)
        gl.glEnableClientState(gl.GL_TEXTURE_COORD_ARRAY)
        for p,pos,uv in self.parts:
            if p.tex not in self.textures:
                tex = int(gl.glGenTextures(1))
                self.textures[p.tex] = tex
                gl.glBindTexture(gl.GL_TEXTURE_2D,tex)
                pixels = self.images[p.tex]
                gl.glTexImage2D(gl.GL_TEXTURE_2D,0,gl.GL_RGBA,pixels.shape[1],pixels.shape[0],0,
                                gl.GL_RGBA,gl.GL_UNSIGNED_BYTE,pixels)
                for setting in (gl.GL_TEXTURE_MIN_FILTER,gl.GL_TEXTURE_MAG_FILTER):
                    gl.glTexParameteri(gl.GL_TEXTURE_2D,setting,gl.GL_LINEAR)
            gl.glBindTexture(gl.GL_TEXTURE_2D,self.textures[p.tex])
            if p.hair:
                gl.glEnable(gl.GL_ALPHA_TEST)
                gl.glAlphaFunc(gl.GL_GREATER,.35)
            else:
                gl.glDisable(gl.GL_ALPHA_TEST)
            gl.glVertexPointer(3,gl.GL_FLOAT,0,pos)
            gl.glTexCoordPointer(2,gl.GL_FLOAT,0,uv)
            gl.glDrawArrays(gl.GL_TRIANGLES,0,len(pos))
        gl.glDisable(gl.GL_ALPHA_TEST)
        gl.glColorMask(True,True,True,True)

    def mousePressEvent(self,event):
        self.anchor = event.position()

    def mouseMoveEvent(self,event):
        if self.anchor is not None:
            delta = event.position()-self.anchor
            self.yaw += delta.x()*.55
            self.pitch = np.clip(self.pitch+delta.y()*.45,-80,80)
            self.anchor = event.position()
            self.update()

    def mouseReleaseEvent(self,event):
        self.anchor = None

    def wheelEvent(self,event):
        self.zoom = np.clip(self.zoom*1.15**(event.angleDelta().y()/120),.5,3.)
        self.update()

    def mouseDoubleClickEvent(self,event):
        self.pitch = self.yaw = 0
        self.zoom = 1
        self.update()

