from pathlib import Path
import os
import tempfile
import unittest
import numpy as np
from faceapp.native import REAL, archive, dds, player_id, safe_rel, validate
from faceapp.package import build, model_at
from faceapp.runtime import discover
from faceapp.sider import install, restore
from faceapp.texture import read_texture, write_texture


class InputChecks(unittest.TestCase):
    def test_player(self):
        for value in ("../3","0","-5","1.5","4294967296","CON"):
            with self.assertRaises(ValueError):
                player_id(value)

    def test_member(self):
        for value in ("../bad","a/../../b","a:b","/bad","con.txt","x\\..\\bad"):
            with self.assertRaises(ValueError):
                safe_rel(value)


class NativeRoundTrip(unittest.TestCase):
    def test_real_packages(self):
        _, siders = discover()
        roots = [Path(os.environ["PES_FACE_FIXTURES"])] if "PES_FACE_FIXTURES" in os.environ else [
            s/"livecpk/Faces"/REAL for s in siders]
        pairs = [(p.parent.parent,q.parent.parent) for root in roots if root.is_dir()
                 for p in root.glob("[0-9]*/#Win/face.fpk") for q in root.glob("[0-9]*/#Win/face.fpk")
                 if q!=p and p.parent.parent.name.isdigit() and q.parent.parent.name.isdigit()]
        if not pairs:
            self.skipTest("Provide two local native faces in PES_FACE_FIXTURES")
        src, donor = pairs[0]
        pid = "987654321"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = model_at(src,"face_high.fmdl")
            self.assertEqual(original.raw,original.edited(src.name))
            def deform(p):
                out = p.copy()
                out[:,2] += .00035*np.exp(-((p[:,1]-1.65)/.03)**2)
                return out
            path = root/pid
            stats = build(src,path,pid,donor,deform)
            after = model_at(path,"face_high.fmdl")
            for old,new in zip(original.positions,after.positions):
                np.testing.assert_allclose(deform(old),new,atol=1e-6)
            for old,new in zip(original.faces,after.faces):
                np.testing.assert_array_equal(old,new)
            h = model_at(path,"hair_high.fmdl")
            self.assertEqual([len(p) for p in h.positions], [len(p) for p in model_at(donor,"hair_high.fmdl").positions])
            texture = next(path/rel for _,role,_,rel in after.local_textures() if role=="Base_Tex_SRGB")
            img = read_texture(texture)
            img.paste((115,60,50,255),(0,0,32,32))
            write_texture(texture,img)
            self.assertTrue(stats["local_textures"] > 0)
            (root/"sider.ini").write_bytes(b'[sider]\r\ncpk.root = ".\\livecpk\\existing"\r\n')
            install(path,root,pid)
            install(path,root,pid)
            self.assertEqual((root/"sider.ini").read_text().count("AI-Faces"),1)
            restore(root,pid)
            installed = root/"livecpk/AI-Faces"/REAL/pid
            validate(installed)
            restore(root,pid)
            self.assertFalse(installed.exists())
            texture.write_bytes(texture.read_bytes()[:70])
            with self.assertRaises(Exception):
                install(path,root,pid)
            self.assertFalse(installed.exists())

