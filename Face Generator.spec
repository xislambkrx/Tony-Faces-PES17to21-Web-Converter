# Build with the pinned Windows x64 interpreter and requirements.lock.
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata
from pathlib import Path

datas = [('components.json','.'), ('hairstyle-prompts.json','.'), ('scripts/blender_thumbnail.py','scripts')]
for name in ('mediapipe','PyOpenGL','numpy','scipy','pillow','PySide6_Essentials',
             'PySide6_Addons','shiboken6','opencv-contrib-python','certifi'):
    datas += copy_metadata(name)
datas += collect_data_files('mediapipe', excludes=['**/testdata/**','**/*_test.py'])
a = Analysis(['app.py'], pathex=[], binaries=collect_dynamic_libs('mediapipe'), datas=datas,
             hiddenimports=['OpenGL.platform.win32','OpenGL.arrays.numpymodule','OpenGL.arrays.ctypesarrays',
                            'OpenGL.arrays.ctypesparameters','OpenGL.arrays.numbers','OpenGL.arrays.lists',
                            'OpenGL.arrays.strings','OpenGL.arrays.vbo','scipy.special'],
             excludes=['tkinter','IPython','PySide6.QtWebEngineCore','PySide6.QtWebEngineWidgets',
                       'PySide6.QtWebEngineQuick','pytest'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,[],exclude_binaries=True,name='Face Generator',debug=False,
          strip=False,upx=False,console=False)
coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Face Generator')

