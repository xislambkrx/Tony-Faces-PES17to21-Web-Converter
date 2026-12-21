"""Exercise editing an older export, then editing the result again from the preview."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.environ.get("PES_TEST_SAVED_FACE"),"Set PES_TEST_SAVED_FACE to a generated export")
class HairSwapFlow(unittest.TestCase):
    def test_saved_export_then_repeat_and_install(self):
        from PySide6 import QtCore as C, QtTest as T, QtWidgets as W
        from faceapp.hair_swap import saved_face
        from faceapp.library import items
        from faceapp.native import REAL, archive, validate
        from faceapp.package import model_at
        from faceapp.runtime import sha
        from faceapp.ui import Window, HairDialog

        source = Path(os.environ["PES_TEST_SAVED_FACE"])
        meta,original = saved_face(source)
        rows = items()
        edit = next((r for r in rows if r["source"].endswith("::lg_af_bk_NW_acc")),None)
        player = next((r for r in rows if r["player"]=="100117" and r["source"].endswith(".cpk")),None)
        if not edit or not player:
            self.skipTest("Import the Edit Mode and real-player fixture hairstyles")
        app = W.QApplication.instance() or W.QApplication([])
        window = Window(first_launch=False)
        before = {f.relative_to(original):sha(f) for f in original.rglob("*") if f.is_file()}
        main = Path("#Win/face.fpk")
        entries = archive((original/main).read_bytes(),".fpk").entries
        real_exec = HairDialog.exec
        dialogs = []

        def choose(dialog):
            dialogs.append(dialog.face_export)
            def select():
                dialog.search.setText("lg_af_bk_NW_acc" if len(dialogs)==1 else "Player 100117")
                item = dialog.list.item(0)
                if item is None:
                    dialog.reject()
                    return
                dialog.list.setCurrentItem(item)
                dialog.install.setChecked(len(dialogs)==2)
                save = next(b for b in dialog.findChildren(W.QPushButton) if b.text()=="Save new export")
                save.click()
            C.QTimer.singleShot(0,select)
            return real_exec(dialog)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"sider.ini").write_text("[sider]\nlivecpk.enabled = 1\n")
            window.config = dict(ready=True,sider=str(root),export=str(root/"exports"))
            current = source
            with patch.object(W.QFileDialog,"getExistingDirectory",return_value=str(source)) as pick, \
                 patch.object(HairDialog,"exec",choose):
                for donor,installed in ((edit,False),(player,True)):
                    window.swap_button.click()
                    end = time.monotonic()+120
                    while window.proc and time.monotonic()<end:
                        T.QTest.qWait(100)
                    self.assertIsNone(window.proc)
                    result = window.last
                    self.assertTrue(result,window.logs.toPlainText())
                    self.assertEqual(dialogs[-1],current)
                    self.assertEqual(result["hairstyle"],donor["key"])
                    self.assertEqual(result["player"],meta["player"])
                    self.assertEqual(result["installed"],installed)
                    self.assertTrue(result["face_preserved"])
                    current = Path(result["output"])
                    dest = Path(result["package"])
                    next_entries = archive((dest/main).read_bytes(),".fpk").entries
                    self.assertNotEqual(bytes(entries["hair_high.fmdl"]),bytes(next_entries["hair_high.fmdl"]))
                    for name,data in entries.items():
                        if name!="hair_high.fmdl":
                            self.assertEqual(bytes(data),bytes(next_entries[name]))
                    for _,_,_,rel in model_at(original,"face_high.fmdl").local_textures():
                        self.assertEqual(before[rel],sha(dest/rel))
                    self.assertEqual(len(list((dest/"sourceimages").glob("ai_hair*"))),1)
                pick.assert_called_once()
            self.assertFalse(window.paths)
            validate(root/"livecpk/AI-Faces"/REAL/original.name)
            self.assertEqual(before,{f.relative_to(original):sha(f) for f in original.rglob("*") if f.is_file()})
            self.assertEqual(len(list((root/"exports").iterdir())),2)
            window.close()
