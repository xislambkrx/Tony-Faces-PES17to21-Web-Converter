import json
from pathlib import Path
import sys
import traceback
from . import runtime


def execute(request_file):
    request_file = Path(request_file)
    req = json.loads(request_file.read_text(encoding="utf8"))
    def emit(kind,value):
        with (request_file.parent/"events.jsonl").open("a",encoding="utf8") as stream:
            stream.write(json.dumps([kind,value])+"\n")
    def check():
        if (request_file.parent/"cancel").exists():
            message = "Cancelled. Completed checkpoints are available on the next run." if req["action"]=="generate" else "Cancelled."
            raise InterruptedError(message)
    def log(message):
        check()
        emit("log",str(message))
    try:
        if req["action"]=="setup":
            emit("progress",4)
            runtime.setup(log)
            from .library import items, scan
            from .native import REAL
            from .sider import configuration
            from .shared import prepare
            from .vision import base,V
            if req.get("sider"):
                configuration(Path(req["sider"]))
            emit("progress",25)
            if req.get("game"):
                prepare(req["game"],log)
            log("Testing local vision models")
            for factory,model in [(V.FaceLandmarker,"face_landmarker.task"),
                                  (V.ImageSegmenter,"selfie.tflite"),(V.ImageEmbedder,"hair_embedder.tflite")]:
                with factory.create_from_model_path(str(runtime.MODELS/model)):
                    pass
            sources = []
            if req.get("source"):
                sources.append(Path(req["source"]))
            elif req.get("sider"):
                _,_,roots = configuration(Path(req["sider"]))
                sources.extend(p/REAL for p in roots if (p/REAL).is_dir())
            for p in sources:
                scan(p,log,req.get("limit"))
            if req.get("game") and not req.get("source"):
                cpk = Path(req["game"])/"Data/dt36_g4.cpk"
                if cpk.exists() and len(items())<8:
                    scan(cpk,log,8-len(items()))
            if not items():
                raise ValueError("No compatible head was imported. Select a PES facepack folder or face CPK in Setup.")
            result = dict(count=len(items()),hardware=runtime.hardware())
        elif req["action"] in ("restore","uninstall"):
            from .sider import restore,uninstall
            (uninstall if req["action"]=="uninstall" else restore)(req["sider"],req["player"])
            result = dict(restored=req["player"])
        elif req["action"] in ("generate","preview_face_colour"):
            from .pipeline import generate
            preview = request_file.parent/"face-colour.npz" if req["action"]=="preview_face_colour" else None
            result = generate(req,log,lambda n:emit("progress",n),check,preview_path=preview)
        elif req["action"]=="change_hair":
            from .hair_swap import change_hair
            result = change_hair(req,log,lambda n:emit("progress",n),check)
        else:
            raise ValueError("Unknown operation")
        emit("progress",100)
        emit("done",result)
        return 0
    except InterruptedError as e:
        emit("cancelled",str(e))
        return 2
    except Exception as e:
        emit("trace",traceback.format_exc())
        emit("error",str(e) or type(e).__name__)
        return 1

