"""Index the locally extracted PES hair banks. Safe to resume after interruption."""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@lru_cache(maxsize=1)
def reference_path():
    from faceapp.library import items, location
    return location(next(r for r in items() if r["player"] == "6259" and r["source"].endswith(".cpk")))


def index_variant(args):
    from faceapp.edithair import assemble
    from faceapp.library import LIB, import_one
    bank, variant, archive = args
    try:
        base = reference_path()
        with tempfile.TemporaryDirectory(dir=LIB) as tmp:
            root = Path(tmp)/base.name
            assemble(bank, variant, base, root)
            import_one(root, lambda _: None, str(archive)+"::"+variant, base.parent)
        return variant, None
    except Exception as exc:
        return variant, str(exc)


def index_player(args):
    from faceapp.library import LIB, import_one
    from faceapp.realhair import assemble
    bank, name, archive = args
    try:
        numbered = name.isdecimal() and int(name)>0
        origin = str(archive) if numbered else str(archive)+"::real/"+name
        with tempfile.TemporaryDirectory(dir=LIB) as tmp:
            dest = Path(tmp)/(name if numbered else "6259")
            assemble(bank/name, dest)
            import_one(dest, lambda _: None, origin)
        return name, None
    except Exception as exc:
        return name, str(exc)


def main():
    from faceapp.library import items
    from faceapp.runtime import DATA, discover
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--real", choices=("external", "all"))
    parser.add_argument("--names-file", type=Path, help="Optional JSON list of source directory names")
    parser.add_argument("--extraction", type=Path, default=DATA/"hair-extraction")
    parser.add_argument("--game", type=Path, default=discover()[0])
    args = parser.parse_args()
    kind, folder = ("dt36_g4", "real") if args.real else ("dt32_g4", "edithair")
    bank = args.extraction/kind/"Asset/model/character/face"/folder
    if not args.real:
        bank = bank/"model"
    names = sorted(p.parent.parent.name for p in bank.glob("*/#Win/face.fpk"))
    if not names:
        parser.error("No extracted Edit Mode hair packages were found")
    archive = args.game/"Data"/(kind+".cpk")
    rows = items()
    if args.real:
        existing = {r["player"] for r in rows if r["source"] == str(archive)}
        existing.update(r["source"].partition("::real/")[2] for r in rows if "::real/" in r["source"])
        if args.real == "external":
            names = [n for n in names if not n.isdecimal() or not (bank/n/"sourceimages").exists()]
    else:
        existing = {r["source"].partition("::")[2] for r in rows if r["source"].startswith(str(archive)+"::")}
        bank = bank.parent
    if args.names_file:
        selected = set(json.loads(args.names_file.read_text(encoding="utf8")))
        names = [n for n in names if n in selected]
    queue = [(bank, name, archive) for name in names if name not in existing]
    failures = 0
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        process = index_player if args.real else index_variant
        for i, (name, error) in enumerate(pool.map(process, queue), 1):
            print(f"{i}/{len(queue)} {name}" + (f" FAILED {error}" if error else ""), flush=True)
            failures += error is not None
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
