import json
import os
from pathlib import Path
import sys
import time
import uuid
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from . import runtime
from .preview import OrbitView
from .face_colour import FaceColour, preview_image

CONFIG = runtime.DATA/"settings.json"
EXT = {".jpg",".jpeg",".png",".webp"}
STYLE = """
QWidget {background:#11161b;color:#e6edf1;font:10pt 'Segoe UI';}
QMainWindow,QDialog {background:#11161b;}
QLabel#title {font-size:23pt;font-weight:650;}
QLabel#heading {font-size:13pt;font-weight:600;}
QLabel#muted {color:#9fadb7;}
QFrame#panel {background:#1b2229;border:1px solid #35404a;border-radius:9px;}
QFrame#panel QLabel {background:transparent;}
QPushButton,QToolButton {background:#29333c;border:1px solid #3e4a54;border-radius:5px;padding:7px 13px;}
QPushButton:hover,QToolButton:hover {background:#35434e;}
QPushButton#primary {color:#071d18;background:#73ddbd;font-weight:700;border:0;padding:10px 16px;}
QPushButton:disabled {color:#7c8992;background:#242b32;}
QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QPlainTextEdit,QListWidget {background:#10161a;border:1px solid #3b4650;border-radius:5px;padding:5px;}
QListWidget::item:selected {background:#34544e;}
QProgressBar {background:#27323a;border:0;border-radius:3px;height:6px;}
QProgressBar::chunk {background:#73ddbd;border-radius:3px;}
QSplitter::handle {background:#11161b;}
QGroupBox {font-weight:600;border:1px solid #35404a;margin-top:9px;padding-top:8px;}
"""


def label(text,style=None):
    obj = W.QLabel(text)
    if style:
        obj.setObjectName(style)
    return obj


def button(text,slot,primary=False):
    obj = W.QPushButton(text.replace("&","&&"))
    obj.clicked.connect(slot)
    if primary:
        obj.setObjectName("primary")
    return obj


def panel():
    frame = W.QFrame()
    frame.setObjectName("panel")
    layout = W.QVBoxLayout(frame)
    layout.setContentsMargins(16,14,16,16)
    layout.setSpacing(9)
    return frame,layout


class Photos(W.QListWidget):
    dropped = C.Signal(list)
    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setViewMode(W.QListView.ViewMode.IconMode)
        self.setIconSize(C.QSize(84,68))
        self.setGridSize(C.QSize(110,98))
        self.setResizeMode(W.QListView.ResizeMode.Adjust)
        self.setMinimumHeight(108)
        self.setMaximumHeight(138)
        self.setToolTip("Drop a frontal photo and optional additional angles here")
        self.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection)

    def dragEnterEvent(self,e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
    dragMoveEvent = dragEnterEvent

    def dropEvent(self,e):
        self.dropped.emit([u.toLocalFile() for u in e.mimeData().urls()])
        e.acceptProposedAction()


class SetupDialog(W.QDialog):
    def __init__(self,parent,config):
        super().__init__(parent)
        self.setWindowTitle("Set up Face Generator")
        self.resize(650,375)
        root = W.QVBoxLayout(self)
        root.addWidget(label("Local setup","title"))
        root.addWidget(label(runtime.hardware(),"muted"))
        form = W.QFormLayout()
        root.addLayout(form)
        self.fields = {}
        for key,title in [("game","PES 2021"),("sider","Sider 7"),("source","Extra template source"),("export","Export folder")]:
            field = W.QLineEdit(config.get(key,""))
            row = W.QHBoxLayout()
            row.addWidget(field)
            row.addWidget(button("Folder…",lambda _,f=field:self.choose(f)))
            if key=="source":
                row.addWidget(button("Archive…",lambda _,f=field:self.choose(f,True)))
                field.setPlaceholderText("Use detected LiveCPK roots and game archive")
            form.addRow(title,row)
            self.fields[key] = field
        self.limit = W.QSpinBox()
        self.limit.setRange(1,10000)
        self.limit.setValue(8)
        form.addRow("Templates per source",self.limit)
        msg = label("Setup downloads verified tools and models once, imports native heads and renders hairstyle thumbnails. Generated faces use your local library.","muted")
        msg.setWordWrap(True)
        root.addWidget(msg)
        root.addStretch()
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Cancel)
        buttons.addButton("Run setup",W.QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def choose(self,field,archive=False):
        if archive:
            path = W.QFileDialog.getOpenFileName(self,"Select native package",field.text(),"PES assets (*.cpk *.fpk)")[0]
        else:
            path = W.QFileDialog.getExistingDirectory(self,"Select folder",field.text())
        if path:
            field.setText(path)

    def values(self):
        return {k:v.text().strip() for k,v in self.fields.items()} | {"limit":self.limit.value()}


class HairItem(W.QListWidgetItem):
    def __init__(self,title,image_path,cache):
        super().__init__(title)
        self.image_path = image_path
        self.cache = cache

    def data(self,role):
        if role == C.Qt.ItemDataRole.DecorationRole:
            if self.image_path not in self.cache:
                self.cache[self.image_path] = G.QIcon(str(self.image_path))
            return self.cache[self.image_path]
        return super().data(role)


class HairDialog(W.QDialog):
    def __init__(self,parent,current,face_export=None,can_install=False):
        super().__init__(parent)
        from .library import items, LIB, hair_label
        self.face_export = face_export
        self.setWindowTitle("Change hair only" if face_export else "Hairstyle library")
        self.resize(700,520)
        root = W.QVBoxLayout(self)
        root.addWidget(label(self.windowTitle(),"title"))
        if face_export:
            source_row = W.QHBoxLayout()
            self.source_label = label("")
            source_row.addWidget(self.source_label,1)
            source_row.addWidget(button("Choose another export…",self.browse_export))
            root.addLayout(source_row)
            self.set_export(face_export)
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Search by Edit Mode code, player ID, style or colour")
        self.length = W.QComboBox()
        self.length.addItems(["All lengths","Bald","Short","Medium","Long"])
        self.style = W.QComboBox()
        self.rows = items()
        self.style.addItems(["All types"]+sorted({r["style"] for r in self.rows}))
        self.collection = W.QComboBox()
        self.collection.addItems(["All collections","Edit Mode","Player models"])
        line = W.QHBoxLayout()
        for w in (self.search,self.collection,self.length,self.style):
            line.addWidget(w)
        root.addLayout(line)
        self.list = W.QListWidget()
        self.list.setViewMode(W.QListView.ViewMode.IconMode)
        self.list.setResizeMode(W.QListView.ResizeMode.Adjust)
        self.list.setUniformItemSizes(True)
        self.list.setLayoutMode(W.QListView.LayoutMode.Batched)
        self.list.setIconSize(C.QSize(114,114))
        self.list.setGridSize(C.QSize(150,156))
        root.addWidget(self.list)
        self.count = label("","muted")
        icons = {}
        def refresh():
            self.list.clear()
            seen = set()
            for r in self.rows:
                variant = r["source"].partition("::")[2]
                edit_mode = bool(variant) and not variant.startswith("real/")
                if self.collection.currentIndex() == 1 and not edit_mode:
                    continue
                if self.collection.currentIndex() == 2 and edit_mode:
                    continue
                title = f"{r['length']} · {r['style']}\n{hair_label(r)}"
                if self.search.text().lower() not in (title+" "+r["color"]).lower():
                    continue
                if self.length.currentIndex() and self.length.currentText()!=r["length"]:
                    continue
                if self.style.currentIndex() and self.style.currentText()!=r["style"]:
                    continue
                if r["hair_id"] in seen:
                    continue
                seen.add(r["hair_id"])
                item = HairItem(title,LIB/r["key"]/"thumbnail.png",icons)
                item.setToolTip(title)
                item.setData(C.Qt.ItemDataRole.UserRole,r["key"])
                self.list.addItem(item)
                if r["key"]==current:
                    self.list.setCurrentItem(item)
            self.count.setText(f"{self.list.count():,} hairstyles")
        self.search.textChanged.connect(refresh)
        self.collection.currentIndexChanged.connect(refresh)
        self.style.currentIndexChanged.connect(refresh)
        self.length.currentIndexChanged.connect(refresh)
        refresh()
        row = W.QHBoxLayout()
        row.addWidget(self.count)
        if face_export:
            self.install = W.QCheckBox("Install in Sider")
            self.install.setEnabled(can_install)
            if not can_install:
                self.install.setToolTip("Select a Sider directory in Setup to enable installation.")
            row.addWidget(self.install)
        else:
            row.addWidget(button("Automatic matching",self.automatic))
        row.addStretch()
        row.addWidget(button("Cancel",self.reject))
        submit = button("Save new export" if face_export else "Use selected hair",self.choose,True)
        row.addWidget(submit)
        submit.setEnabled(self.list.currentItem() is not None)
        self.list.currentItemChanged.connect(lambda item,_: submit.setEnabled(item is not None))
        root.addLayout(row)
        self.list.itemDoubleClicked.connect(self.choose)

    def set_export(self,folder):
        from .hair_swap import saved_face
        meta,package = saved_face(folder)
        self.face_export = Path(folder)
        name = meta.get("name") or self.face_export.name
        self.source_label.setText(f"Player {package.name} · {name}")
        self.source_label.setToolTip(str(self.face_export))

    def browse_export(self):
        folder = W.QFileDialog.getExistingDirectory(self,"Choose a generated face export",str(self.face_export.parent))
        if folder:
            try:
                self.set_export(folder)
            except (ValueError,KeyError,OSError) as e:
                W.QMessageBox.warning(self,"Cannot open export",str(e))

    def automatic(self):
        self.key = None
        self.accept()

    def choose(self,*args):
        if self.list.currentItem():
            self.key = self.list.currentItem().data(C.Qt.ItemDataRole.UserRole)
            self.accept()


class SkinPreview(W.QLabel):
    picked = C.Signal(int,int)

    def mousePressEvent(self,event):
        if event.button()==C.Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            self.picked.emit(point.x(),point.y())
        super().mousePressEvent(event)


class FaceColourDialog(W.QDialog):
    def __init__(self,parent,path,settings):
        super().__init__(parent)
        import numpy as np
        with np.load(path,allow_pickle=False) as layers:
            self.layers = dict(layers)
        self.setWindowTitle("Face colour and blending")
        self.target = settings.target
        layout = W.QVBoxLayout(self)
        body = W.QHBoxLayout()
        layout.addLayout(body)
        self.image = SkinPreview()
        height,width = self.layers["skin"].shape
        self.image.setFixedSize(width,height)
        self.image.picked.connect(self.sample_target)
        body.addWidget(self.image)
        settings_panel = W.QVBoxLayout()
        body.addLayout(settings_panel)
        form = W.QFormLayout()
        settings_panel.addLayout(form)
        self.target_button = button("",self.pick_target)
        self.template_button = button("Use template",self.use_template)
        target_row = W.QHBoxLayout()
        target_row.addWidget(self.target_button)
        target_row.addWidget(self.template_button)
        form.addRow("Target skin tone",target_row)
        self.sample_button = W.QPushButton("Pick from template…")
        self.sample_button.setCheckable(True)
        self.sample_button.setToolTip("Sample skin directly from the template's neck or ear.")
        form.addRow("",self.sample_button)
        self.sliders = {}
        for key,title,lo,hi in (("match","Match skin tone",0,100),("softness","Edge softness",0,100),
                                ("brightness","Brightness",-40,40),("warmth","Warmth",-30,30)):
            slider = W.QSlider(C.Qt.Orientation.Horizontal)
            slider.setRange(lo,hi)
            slider.setMinimumWidth(130)
            slider.setValue(getattr(settings,key))
            value = W.QLabel()
            value.setMinimumWidth(38)
            def show_value(n,field=value,percent=(lo==0)):
                field.setText(f"{n}%" if percent else f"{n:+d}")
            show_value(slider.value())
            slider.valueChanged.connect(show_value)
            slider.valueChanged.connect(self.refresh)
            row = W.QHBoxLayout()
            row.addWidget(slider)
            row.addWidget(value)
            form.addRow(title,row)
            self.sliders[key] = slider
        self.original = W.QCheckBox("Show original blend")
        self.original.toggled.connect(self.refresh)
        settings_panel.addWidget(self.original)
        self.sample_hint = label("Click the neck or ear in the preview.","muted")
        settings_panel.addWidget(self.sample_hint)
        self.sample_hint.hide()
        self.sample_button.toggled.connect(self.picking)
        settings_panel.addStretch()
        actions = W.QHBoxLayout()
        layout.addLayout(actions)
        actions.addWidget(button("Reset",self.reset))
        actions.addStretch()
        actions.addWidget(button("Cancel",self.reject))
        actions.addWidget(button("Apply",self.accept,True))
        sampled = self.layers["donor"][self.layers["alpha"]>.1]
        rgb = np.median(sampled,axis=0) if len(sampled) else [128,128,128]
        self.native_colour = G.QColor(*(int(v) for v in rgb))
        self.refresh_target()
        self.refresh()

    def values(self):
        return FaceColour(target=self.target,**{k:s.value() for k,s in self.sliders.items()})

    def refresh_target(self):
        col = G.QColor(self.target) if self.target else self.native_colour
        swatch = G.QPixmap(18,18)
        swatch.fill(col)
        self.target_button.setIcon(G.QIcon(swatch))
        self.target_button.setText(self.target or "Template skin…")
        self.template_button.setVisible(self.target is not None)

    def pick_target(self):
        initial = G.QColor(self.target) if self.target else self.native_colour
        color = W.QColorDialog.getColor(initial,self,"Choose target skin tone")
        if color.isValid():
            self.set_target(color)

    def picking(self,active):
        self.sample_hint.setVisible(active)
        self.image.setCursor(C.Qt.CursorShape.CrossCursor if active else C.Qt.CursorShape.ArrowCursor)
        self.refresh()

    def sample_target(self,x,y):
        skin = self.layers["skin"]
        if self.sample_button.isChecked() and 0<=y<skin.shape[0] and 0<=x<skin.shape[1] and skin[y,x]:
            self.set_target(G.QColor(*(int(v) for v in self.layers["background"][y,x])))

    def set_target(self,color):
        self.target = color.name()
        self.sample_button.setChecked(False)
        self.original.setChecked(False)
        self.refresh_target()
        if self.sliders["match"].value()==0:
            self.sliders["match"].setValue(100)
        self.refresh()

    def use_template(self):
        self.sample_button.setChecked(False)
        self.target = None
        self.refresh_target()
        self.refresh()

    def reset(self):
        for slider in self.sliders.values():
            slider.setValue(0)
        self.original.setChecked(False)
        self.use_template()

    def refresh(self,*args):
        settings = FaceColour() if self.original.isChecked() else self.values()
        rgb = self.layers["background"] if self.sample_button.isChecked() else preview_image(self.layers,settings)
        h,w = rgb.shape[:2]
        image = G.QImage(rgb.data,w,h,rgb.strides[0],G.QImage.Format.Format_RGB888)
        self.image.setPixmap(G.QPixmap.fromImage(image))


class Window(W.QMainWindow):
    def __init__(self,first_launch=True):
        super().__init__()
        self.setWindowTitle("PES 2021 AI Face Generator")
        self.resize(1150,830)
        self.config = {}
        if CONFIG.exists():
            self.config = json.loads(CONFIG.read_text(encoding="utf8"))
        else:
            game,siders = runtime.discover()
            self.config = dict(game=str(game or ""),sider=str(siders[0]) if siders else "",
                               export=str(runtime.ROOT/"exports"))
        self.proc = self.job = self.last = self.hair = self.color = None
        self.paths = []
        self.face_colour = FaceColour()
        self.colour_dialog = None
        content = W.QWidget()
        self.setCentralWidget(content)
        root = W.QVBoxLayout(content)
        root.setContentsMargins(22,16,22,16)
        root.setSpacing(12)
        header = W.QHBoxLayout()
        header.addWidget(label("PES 2021 Face Generator","title"))
        header.addStretch()
        self.setup_button = button("Setup & library",self.setup)
        header.addWidget(self.setup_button)
        root.addLayout(header)
        columns = W.QSplitter()
        root.addWidget(columns,1)
        self.form,form = panel()
        columns.addWidget(self.form)
        form.addWidget(label("Source photographs","heading"))
        photo_tools = W.QHBoxLayout()
        photo_tools.addWidget(button("Add photos…",self.pick))
        photo_tools.addWidget(button("Remove",self.remove))
        photo_tools.addStretch()
        form.addLayout(photo_tools)
        self.photos = Photos()
        self.photos.dropped.connect(self.add)
        form.addWidget(self.photos)
        form.addWidget(label("Drop a frontal photo here. Add side views for more coverage.","muted"))
        form.addSpacing(4)
        fields = W.QFormLayout()
        self.pid = W.QLineEdit()
        self.pid.setPlaceholderText("PES player ID")
        self.pid.setValidator(G.QRegularExpressionValidator(C.QRegularExpression("[1-9][0-9]{0,9}")))
        self.name = W.QLineEdit()
        self.name.setPlaceholderText("Optional")
        fields.addRow("Player ID",self.pid)
        fields.addRow("Player name",self.name)
        self.hair_button = button("Automatic matching · Change…",self.choose_hair)
        fields.addRow("Hairstyle",self.hair_button)
        self.face_colour_button = button("Adjust face colour…",self.edit_face_colour)
        self.face_colour_button.setEnabled(False)
        fields.addRow("Skin",self.face_colour_button)
        self.res = W.QComboBox()
        self.res.addItems(["1024","2048","4096"])
        self.res.setCurrentText("2048")
        fields.addRow("Texture size",self.res)
        form.addLayout(fields)
        self.toggle = W.QCheckBox("Advanced settings")
        form.addWidget(self.toggle)
        self.advanced = W.QWidget()
        opts = W.QFormLayout(self.advanced)
        opts.setContentsMargins(0,0,0,0)
        self.hairscale = W.QDoubleSpinBox()
        self.hairscale.setRange(.92,1.08)
        self.hairscale.setValue(1)
        self.hairscale.setSingleStep(.01)
        self.height = W.QSpinBox()
        self.height.setRange(-8,8)
        self.height.setSuffix(" mm")
        self.tint = button("From photographs",self.pick_color)
        opts.addRow("Hair scale",self.hairscale)
        opts.addRow("Hairline height",self.height)
        opts.addRow("Hair colour",self.tint)
        self.restore_photo = W.QCheckBox("Denoise and sharpen small portraits")
        opts.addRow(self.restore_photo)
        manage = W.QHBoxLayout()
        manage.addWidget(button("Restore previous face",self.restore))
        manage.addWidget(button("Uninstall face",lambda:self.restore(all_versions=True)))
        opts.addRow(manage)
        form.addWidget(self.advanced)
        self.advanced.hide()
        self.toggle.toggled.connect(self.advanced.setVisible)
        form.addStretch()
        actions = W.QHBoxLayout()
        self.gen = button("Generate Face",lambda:self.start_generation(False))
        self.geninstall = button("Generate & Install Face",lambda:self.start_generation(True),True)
        actions.addWidget(self.gen)
        actions.addWidget(self.geninstall)
        form.addLayout(actions)
        self.swap_button = button("Change hair only…",self.change_hair_only)
        self.swap_button.setToolTip("Choose a hairstyle for a previously generated face.")
        form.addWidget(self.swap_button)
        preview,pr = panel()
        columns.addWidget(preview)
        columns.setSizes([490,590])
        row = W.QHBoxLayout()
        row.addWidget(label("Face preview","heading"))
        row.addStretch()
        self.compare = W.QCheckBox("View source")
        row.addWidget(self.compare)
        pr.addLayout(row)
        self.stack = W.QStackedWidget()
        self.empty = label("Generate a face to inspect the native model.","muted")
        self.empty.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.source_img = W.QLabel()
        self.source_img.setAlignment(C.Qt.AlignmentFlag.AlignCenter)
        self.orbit = OrbitView()
        for w in (self.empty,self.source_img,self.orbit):
            self.stack.addWidget(w)
        pr.addWidget(self.stack,1)
        self.compare.toggled.connect(self.update_preview)
        self.photos.currentItemChanged.connect(self.update_preview)
        self.hint = label("Drag to rotate  ·  Scroll to zoom","muted")
        pr.addWidget(self.hint)
        self.status = label("Ready" if self.config.get("ready") else "Run setup to prepare local models and templates.")
        self.status.setWordWrap(True)
        row = W.QHBoxLayout()
        row.addWidget(self.status,1)
        self.cancel = button("Cancel",self.cancel_job)
        self.cancel.hide()
        row.addWidget(self.cancel)
        self.open = button("Open export folder",self.open_export)
        row.addWidget(self.open)
        root.addLayout(row)
        self.bar = W.QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0,100)
        self.bar.setValue(0)
        root.addWidget(self.bar)
        self.logs = W.QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setMaximumHeight(105)
        self.logs.setPlaceholderText("Processing log")
        root.addWidget(self.logs)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.poll)
        if first_launch and not self.config.get("ready"):
            C.QTimer.singleShot(150,self.setup)

    def pick(self):
        self.add(W.QFileDialog.getOpenFileNames(self,"Add photographs","","Photographs (*.png *.jpg *.jpeg *.webp)")[0])

    def add(self,paths):
        for name in paths:
            p = Path(name)
            if p.is_file() and p.suffix.lower() in EXT and str(p) not in self.paths:
                self.paths.append(str(p))
                item = W.QListWidgetItem(G.QIcon(str(p)),p.name)
                item.setData(C.Qt.ItemDataRole.UserRole,str(p))
                self.photos.addItem(item)
                self.photos.setCurrentItem(item)
        self.face_colour_button.setEnabled(bool(self.paths))
        self.update_preview()

    def remove(self):
        for item in self.photos.selectedItems():
            self.paths.remove(item.data(C.Qt.ItemDataRole.UserRole))
            self.photos.takeItem(self.photos.row(item))
        self.face_colour_button.setEnabled(bool(self.paths))
        if not self.paths:
            self.face_colour = FaceColour()
            self.face_colour_button.setText("Adjust face colour…")
        self.update_preview()

    def update_preview(self,*args):
        if self.compare.isChecked() and self.paths:
            p = self.photos.currentItem()
            path = p.data(C.Qt.ItemDataRole.UserRole) if p else self.paths[0]
            self.source_img.setPixmap(G.QPixmap(path).scaled(max(250,self.stack.width()-12),max(250,self.stack.height()-12),
                C.Qt.AspectRatioMode.KeepAspectRatio,C.Qt.TransformationMode.SmoothTransformation))
            self.stack.setCurrentWidget(self.source_img)
        else:
            self.stack.setCurrentWidget(self.orbit if self.last else self.empty)

    def open_export(self):
        path = Path(self.last["output"]) if self.last else Path(self.config.get("export",runtime.ROOT/"exports"))
        if path.is_dir():
            G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(path)))
        else:
            self.status.setText("Export folder: "+str(path))

    def setup(self):
        dlg = SetupDialog(self,self.config)
        if dlg.exec()==W.QDialog.DialogCode.Accepted:
            self.pending_config = dlg.values()
            self.launch(self.pending_config|{"action":"setup"})

    def choose_hair(self):
        if not self.config.get("ready"):
            self.setup()
            return
        dlg = HairDialog(self,self.hair)
        if dlg.exec()==W.QDialog.DialogCode.Accepted:
            self.hair = dlg.key
            if self.hair:
                from .library import hair_label
                chosen = next(r for r in dlg.rows if r["key"] == self.hair)
                self.hair_button.setText(hair_label(chosen)+" · Change…")
            else:
                self.hair_button.setText("Automatic matching · Change…")

    def pick_color(self):
        color = W.QColorDialog.getColor(parent=self)
        if color.isValid():
            self.color = color.name()
            self.tint.setText(self.color)

    def change_hair_only(self):
        if not self.config.get("ready"):
            self.setup()
            return
        folder = Path(self.last["output"]) if self.last else None
        if not folder or not (folder/"validation.json").is_file():
            choice = W.QFileDialog.getExistingDirectory(self,"Choose a generated face export",self.config["export"])
            if not choice:
                return
            folder = Path(choice)
        sider = self.config.get("sider") or ""
        try:
            dlg = HairDialog(self,None,folder,bool(sider) and (Path(sider)/"sider.ini").is_file())
        except (ValueError,KeyError,OSError) as e:
            self.status.setText(str(e))
            return
        if dlg.exec()==W.QDialog.DialogCode.Accepted:
            self.launch(dict(action="change_hair",source=str(dlg.face_export),hair=dlg.key,
                             export=self.config["export"],install=dlg.install.isChecked(),sider=sider))

    def photo_settings(self):
        return dict(photos=self.paths,hair=self.hair,resolution=int(self.res.currentText()),
                    restore_photo=self.restore_photo.isChecked(),face_colour=self.face_colour.values(),
                    hair_options=dict(height=self.height.value()/1000,scale=self.hairscale.value(),color=self.color))

    def edit_face_colour(self):
        if not self.config.get("ready"):
            self.setup()
            return
        if self.paths:
            self.launch(dict(action="preview_face_colour",**self.photo_settings()))

    def open_face_colour(self,path):
        try:
            dlg = FaceColourDialog(self,path,self.face_colour)
        except (OSError,ValueError,KeyError) as e:
            self.status.setText("Could not open the face colour preview: "+str(e))
            return
        self.colour_dialog = dlg
        dlg.setAttribute(C.Qt.WidgetAttribute.WA_DeleteOnClose)
        def closed(result):
            if result==W.QDialog.DialogCode.Accepted:
                self.face_colour = dlg.values()
                text = "Edit adjusted colour…" if self.face_colour!=FaceColour() else "Adjust face colour…"
                self.face_colour_button.setText(text)
                self.status.setText("Face colour applied to the next generation.")
            else:
                self.status.setText("Ready")
            self.colour_dialog = None
        dlg.finished.connect(closed)
        dlg.open()

    def start_generation(self,install):
        if not self.config.get("ready"):
            self.setup()
            return
        if not self.pid.hasAcceptableInput() or not self.paths:
            self.status.setText("Add a photograph and enter the PES player ID.")
            return
        if install and not (Path(self.config.get("sider",""))/"sider.ini").is_file():
            self.status.setText("Select the active Sider directory in Setup before installing.")
            return
        self.launch(dict(action="generate",player=self.pid.text(),name=self.name.text(),install=install,
                         sider=self.config.get("sider"),export=self.config["export"],**self.photo_settings()))

    def restore(self,checked=False,all_versions=False):
        if not self.pid.hasAcceptableInput():
            self.status.setText("Enter the player ID to restore.")
            return
        self.launch(dict(action="uninstall" if all_versions else "restore",sider=self.config["sider"],player=self.pid.text()))

    def launch(self,req):
        if self.proc:
            return
        self.job = runtime.DATA/"runs"/uuid.uuid4().hex
        self.job.mkdir(parents=True)
        runtime.atomic_json(self.job/"request.json",req)
        self.action = req["action"]
        self.offset = 0
        self.terminal_event = False
        self.logs.clear()
        self.status.setText("Starting local worker…")
        self.bar.setValue(0)
        self.form.setEnabled(False)
        self.setup_button.setEnabled(False)
        self.cancel.show()
        self.proc = C.QProcess(self)
        self.proc.setStandardErrorFile(str(self.job/"worker.log"))
        self.proc.setStandardOutputFile(str(self.job/"worker.stdout"))
        self.proc.finished.connect(self.finished)
        self.proc.errorOccurred.connect(self.process_error)
        args = ["--worker",str(self.job/"request.json")]
        if not getattr(sys,"frozen",False):
            args.insert(0,str(runtime.ROOT/"app.py"))
        self.proc.start(sys.executable,args)
        self.timer.start(180)

    def process_error(self,err):
        if err==C.QProcess.ProcessError.FailedToStart:
            self.status.setText("Could not start worker: "+self.proc.errorString())
            self.terminal_event = True
            self.finished()

    def poll(self):
        if not self.job:
            return
        events = self.job/"events.jsonl"
        if not events.is_file():
            return
        with events.open("rb") as f:
            f.seek(self.offset)
            for line in f:
                if not line.endswith(b"\n"):
                    break
                self.offset += len(line)
                kind,value = json.loads(line)
                if kind=="progress":
                    self.bar.setValue(value)
                elif kind=="log":
                    self.status.setText(value)
                    self.logs.appendPlainText(value)
                elif kind in ("trace","error","cancelled"):
                    self.logs.appendPlainText(value)
                    if kind!="trace":
                        self.terminal_event = True
                        self.status.setText(value)
                elif kind=="done":
                    self.terminal_event = True
                    self.complete(value)

    def complete(self,value):
        if self.action=="setup":
            self.config.update(self.pending_config)
            self.config["ready"] = True
            runtime.atomic_json(CONFIG,self.config)
            self.status.setText(f"Ready · {value['count']} local templates")
        elif self.action=="preview_face_colour":
            self.status.setText("Face colour preview ready.")
            self.open_face_colour(value["preview_file"])
        elif self.action in ("restore","uninstall"):
            self.status.setText("Previous face restored for player "+value["restored"])
        else:
            self.last = value
            if self.action=="change_hair":
                self.pid.setText(value["player"])
                self.name.setText(value.get("name",""))
            self.compare.setEnabled(self.action!="change_hair")
            self.compare.setChecked(False)
            self.stack.setCurrentWidget(self.orbit)
            try:
                self.orbit.load(Path(value["package"]))
            except Exception as e:
                self.logs.appendPlainText("3D preview unavailable: "+str(e))
                self.empty.setPixmap(G.QPixmap(str(Path(value["output"])/"preview.png")))
                self.stack.setCurrentWidget(self.empty)
            prefix = "Installed in Sider" if value["installed"] else "Exported"
            self.status.setText(f"{prefix} · Player {value['player']} · Native files validated")
            self.logs.appendPlainText(value["output"])

    def finished(self,*args):
        self.poll()
        self.timer.stop()
        if not self.terminal_event:
            self.status.setText("Worker stopped unexpectedly. See "+str(self.job/"worker.log"))
        self.form.setEnabled(True)
        self.setup_button.setEnabled(True)
        self.cancel.hide()
        if self.proc:
            self.proc.deleteLater()
        self.proc = None

    def cancel_job(self):
        if self.job:
            (self.job/"cancel").touch()
            self.status.setText("Cancelling at the next safe point…")

    def closeEvent(self,event):
        if self.proc:
            self.cancel_job()
            event.ignore()
        else:
            event.accept()


def main():
    fmt = G.QSurfaceFormat()
    fmt.setVersion(2,1)
    fmt.setProfile(G.QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
    fmt.setDepthBufferSize(24)
    G.QSurfaceFormat.setDefaultFormat(fmt)
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    return app.exec()

