import json
import os
from pathlib import Path
import tempfile
import time
import unittest

import numpy as np

from faceapp.face_colour import FaceColour, blend_skin, preview_image


class SkinBlend(unittest.TestCase):
    def test_match_preserves_photo_detail_and_uncovered_skin(self):
        donor = np.array([130, 100, 80])
        desired = np.array([180, 130, 110])
        native = np.tile(donor, (3, 1))
        photo = desired + np.array([[-10, -10, -10], [10, 10, 10], [0, 0, 0]])
        alpha = np.array([1, 1, 0])
        result = blend_skin(native, photo, alpha, np.ones(3), donor, desired, FaceColour(match=100))
        np.testing.assert_array_equal(result, [donor - 10, donor + 10, donor])
        custom = FaceColour(match=100, brightness=4, warmth=8, target="#967864")
        result = blend_skin(native, photo, alpha, np.ones(3), donor, desired, custom)
        np.testing.assert_array_equal(result, [[150, 114, 88], [170, 134, 108], donor])

    def test_softness_feathers_only_the_transition(self):
        native = np.full((3, 3), 80)
        photo = np.full((3, 3), 180)
        reference = np.full(3, 80)
        edge = np.array([0, .5, 1])
        def result(softness):
            return blend_skin(native, photo, np.ones(3), edge, reference, reference, FaceColour(softness=softness))
        np.testing.assert_array_equal(result(0), photo)
        np.testing.assert_array_equal(result(100)[:, 0], [80, 130, 180])

    def test_rejects_invalid_controls(self):
        for values in ({"match": 101}, {"softness": -1}, {"brightness": True},
                       {"warmth": 31}, {"target": "bad"}, {"target": 0}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                FaceColour.from_dict(values)


@unittest.skipUnless(os.environ.get("PES_TEST_PHOTO"), "Set PES_TEST_PHOTO to a local test portrait")
class FaceColourDesktop(unittest.TestCase):
    def test_preview_sample_apply_and_export(self):
        from PySide6 import QtCore, QtGui, QtTest, QtWidgets
        from faceapp.library import items
        from faceapp.runtime import sha
        from faceapp.surface import render, surfaces
        from faceapp.ui import Window

        rows = items()
        if not rows:
            self.skipTest("Import a native head first")
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        window = Window(first_launch=False)
        self.addCleanup(window.close)
        window.hair = next((r for r in rows if r["player"] == "100094"), rows[0])["key"]
        source = Path(os.environ["PES_TEST_PHOTO"])
        source_hash = sha(source)

        def wait_worker():
            end = time.monotonic() + 240
            while window.proc and time.monotonic() < end:
                QtTest.QTest.qWait(100)
            self.assertIsNone(window.proc, window.logs.toPlainText())

        def export():
            window.gen.click()
            wait_worker()
            result = window.last
            self.assertTrue(result, window.logs.toPlainText())
            return Path(result["package"])

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "exports"
            window.config = dict(ready=True, sider="", export=str(destination))
            window.show()
            self.assertFalse(window.face_colour_button.isEnabled())
            window.photos.dropped.emit([str(source)])
            window.res.setCurrentText("1024")
            window.face_colour_button.click()
            wait_worker()
            dialog = getattr(window, "colour_dialog", None)
            self.assertIsNotNone(dialog, window.logs.toPlainText())
            self.assertFalse(destination.exists())
            self.assertFalse(window.pid.text())
            original = dialog.image.pixmap().toImage().copy()
            layers = dialog.layers
            ys, xs = np.nonzero(layers["skin"])
            exposed = np.flatnonzero(layers["alpha"] == 0)
            self.assertGreater(exposed.size, 0)
            point = exposed[np.argmax(ys[exposed])]
            y, x = int(ys[point]), int(xs[point])
            dialog.sample_button.click()
            QtTest.QTest.mouseClick(dialog.image, QtCore.Qt.MouseButton.LeftButton,
                                    pos=QtCore.QPoint(x, y))
            self.assertEqual(dialog.target, "#%02x%02x%02x" % tuple(layers["background"][y, x]))
            self.assertEqual(dialog.sliders["match"].value(), 100)
            dialog.sliders["softness"].setValue(80)
            dialog.sliders["brightness"].setValue(12)
            self.assertNotEqual(dialog.image.pixmap().toImage(), original)
            dialog.original.click()
            self.assertEqual(dialog.image.pixmap().toImage(), original)
            adjusted = dialog.values()
            dialog.reset()
            self.assertEqual(dialog.values(), FaceColour())
            self.assertEqual(dialog.image.pixmap().toImage(), original)
            dialog.reject()
            self.assertEqual(window.face_colour, FaceColour())
            window.pid.setText("4294901111")
            baseline = export()

            window.face_colour_button.click()
            wait_worker()
            dialog = window.colour_dialog
            dialog.set_target(QtGui.QColor(adjusted.target))
            dialog.sliders["softness"].setValue(adjusted.softness)
            dialog.sliders["brightness"].setValue(adjusted.brightness)
            dialog.accept()
            self.assertEqual(window.face_colour, adjusted)
            edited = export()
            self.assertNotEqual(edited, baseline)
            report = json.loads((Path(window.last["output"]) / "validation.json").read_text())
            self.assertEqual(report["face_colour"], adjusted.values())
            self.assertFalse(window.last["installed"])
            parts = surfaces(edited)
            skin = {p.tex.relative_to(edited) for p in parts if p.skin}
            def digests(path):
                return {f.relative_to(path): sha(f) for f in path.rglob("*") if f.is_file()}
            before, after = digests(baseline), digests(edited)
            self.assertEqual(before.keys(), after.keys())
            self.assertEqual({f for f in before if before[f] != after[f]}, skin)
            rendered = render(parts, size=layers["skin"].shape[0], yaw=12)[0]
            projected = ys[layers["alpha"] > .5], xs[layers["alpha"] > .5]
            expected = preview_image(layers, adjusted)
            difference = abs(rendered[projected].astype(float) - expected[projected])
            self.assertLess(np.mean(difference), 16)
            self.assertEqual(sha(source), source_hash)
