"""Opt-in integration test with an actual package, a photograph and a disposable Sider."""
import os
from pathlib import Path
import tempfile
import time
import unittest


@unittest.skipUnless(os.environ.get("PES_TEST_PHOTO"),"Set PES_TEST_PHOTO to a local test portrait")
class DesktopFlow(unittest.TestCase):
    def test_generate_install_compare_and_restore(self):
        from PySide6 import QtWidgets as W, QtTest as T
        from faceapp.ui import Window,STYLE
        from faceapp.native import REAL,validate
        from faceapp.library import items
        if not items():
            self.skipTest("Complete native template setup first")
        app = W.QApplication.instance() or W.QApplication([])
        app.setStyleSheet(STYLE)
        window = Window(first_launch=False)
        def wait():
            end = time.monotonic()+240
            while window.proc and time.monotonic()<end:
                T.QTest.qWait(150)
            self.assertIsNone(window.proc,"Desktop worker timeout")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"sider.ini").write_bytes(b"[sider]\r\nlivecpk.enabled = 1\r\n")
            window.config = dict(ready=True,game="",sider=temp,export=str(root/"exports"))
            window.show()
            T.QTest.qWait(300)
            window.photos.dropped.emit([os.environ["PES_TEST_PHOTO"]])
            T.QTest.keyClicks(window.pid,"987654325")
            window.res.setCurrentText("1024")
            window.geninstall.click()
            wait()
            self.assertTrue(window.last,window.logs.toPlainText())
            self.assertTrue(window.last["installed"])
            validate(root/"livecpk/AI-Faces"/REAL/"987654325")
            self.assertEqual(window.stack.currentWidget(),window.orbit,window.logs.toPlainText())
            window.compare.click()
            self.assertEqual(window.stack.currentWidget(),window.source_img)
            window.compare.click()
            if os.environ.get("PES_TEST_SCREENSHOT"):
                T.QTest.qWait(200)
                window.grab().save(os.environ["PES_TEST_SCREENSHOT"])
            self.assertTrue(window.orbit.parts)
            window.restore()
            wait()
            self.assertFalse((root/"livecpk/AI-Faces"/REAL/"987654325").exists())
            window.close()

