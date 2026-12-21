import codecs
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image
from faceapp.native import archive,dds
from faceapp.sider import configuration, recover, REAL
from faceapp.runtime import atomic_json


class PackageGuards(unittest.TestCase):
    def test_broken_fpk_length(self):
        from pes_file_tools.fpk import FpkFile
        f = FpkFile()
        f.entries["test.xml"] = b"<test/>"
        with self.assertRaises(ValueError):
            archive(f.write(False)[:-1],".fpk")

    def test_wrong_fpk_type(self):
        from pes_file_tools.fpk import FpkFile
        with self.assertRaises(ValueError):
            archive(FpkFile().write(False),".fpkd")

    def test_section_priority_and_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = ('; Préférences\r\n[sider]\r\nlivecpk.enabled = 0\r\n'
                   'cpk.root = ".\\existing"\r\ncpk.root = ".\\livecpk\\AI-Faces"\r\n'
                   '[custom]\r\nopt = keep\r\n').encode("utf-16")
            (root/"sider.ini").write_bytes(raw)
            before,after,roots = configuration(root)
            self.assertEqual(raw,before)
            self.assertTrue(after.startswith(codecs.BOM_UTF16_LE))
            text = after.decode("utf-16")
            self.assertIn("[sider]\r\ncpk.root",text)
            self.assertLess(text.index("AI-Faces"),text.index("existing"))
            self.assertEqual(1,text.count("AI-Faces"))
            self.assertIn("livecpk.enabled = 1",text)
            self.assertTrue(text.endswith("[custom]\r\nopt = keep\r\n"))
            self.assertEqual(roots,[(root/"existing").resolve()])

    def test_interrupted_install_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            history = root/".ai-faces-history"
            pid,uid = "10","a"*32
            record = history/pid/uid
            (record/"previous").mkdir(parents=True)
            (record/"previous"/"marker").write_text("original")
            dest = root/"livecpk/AI-Faces"/REAL/pid
            dest.mkdir(parents=True)
            (dest/"marker").write_text("new")
            (record/"sider.ini.before").write_bytes(b"[sider]\n")
            after = b"[sider]\ncpk.root = test\n"
            (root/"sider.ini").write_bytes(after)
            (record/"sider.ini.after").write_bytes(after)
            atomic_json(history/"pending.json",dict(op="install",player=pid,record=uid))
            recover(root,history)
            self.assertEqual((dest/"marker").read_text(),"original")
            self.assertEqual((record/"new/marker").read_text(),"new")
            self.assertEqual((root/"sider.ini").read_bytes(),b"[sider]\n")

    def test_alpha_is_material_data(self):
        from faceapp.library import items,location
        from faceapp.texture import read_texture,write_texture
        if not items():
            self.skipTest("Import a native template for FTEX encoding")
        original = next(location(items()[0]).rglob("face_bsm_alp.ftex"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/original.name
            path.write_bytes(original.read_bytes())
            pixels = np.full((256,256,4),[151,109,75,0],np.uint8)
            write_texture(path,Image.fromarray(pixels))
            output = np.array(read_texture(path))
            np.testing.assert_allclose(output[128,128,:3],pixels[128,128,:3],atol=7)
            self.assertEqual(output[128,128,3],0)

