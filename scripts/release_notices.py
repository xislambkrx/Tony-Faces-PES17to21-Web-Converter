"""Include notices from the actual installed Windows wheels in the onedir distribution."""
from importlib.metadata import distribution,PackageNotFoundError
from pathlib import Path
import shutil
import sys
import os
import zipfile

root = Path(__file__).resolve().parents[1]
target = root/"dist/Face Generator"
if not (target/"Face Generator.exe").is_file():
    raise SystemExit("Build the Windows distribution first")
guides = ["README.md","TROUBLESHOOTING.md","THIRD_PARTY.md","VALIDATION.md","RESEARCH.md"]
for name in guides:
    shutil.copy2(root/name,target/name)
licenses = target/"licenses"
licenses.mkdir(exist_ok=True)
for line in (root/"requirements.lock").read_text().splitlines():
    name = line.split("==")[0]
    pkg = distribution(name)
    for entry in pkg.files or []:
        p = Path(entry)
        if p.name.lower().startswith(("license","licence","copying","notice","thirdpartynotices")):
            source = Path(pkg.locate_file(entry))
            if source.is_file() and p.suffix.lower() not in (".py",".pyc"):
                dest = licenses/name/Path(*[part for part in p.parts if part not in (".","..")])
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(source,dest)
python_license = Path(sys.base_prefix)/"LICENSE.txt"
if python_license.is_file():
    shutil.copy2(python_license,licenses/"CPython-LICENSE.txt")
archive = target.parent/"PES-2021-Face-Generator-Windows-x64.zip"
stage = archive.with_suffix(".partial")
try:
    with zipfile.ZipFile(stage,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=2) as out:
        files = [target/name for name in ["Face Generator.exe",*guides]]
        for folder in (target/"_internal",licenses):
            files.extend(folder.rglob("*"))
        pending = target/"Face Generator.updated.exe"
        for path in sorted(files):
            if path.is_file():
                binary = pending if path == target/"Face Generator.exe" and pending.is_file() else path
                out.write(binary,path.relative_to(target.parent))
    with zipfile.ZipFile(stage) as out:
        failed = out.testzip()
        if failed:
            raise ValueError("Archive verification failed for "+failed)
    os.replace(stage,archive)
finally:
    stage.unlink(missing_ok=True)

