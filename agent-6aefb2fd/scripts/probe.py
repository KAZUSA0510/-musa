"""Inspect real inputs. Only writes to work, never to the supplied materials."""
import argparse
import importlib.util
from pathlib import Path
from sources import dump, encode, load, profile, read_table, schema, sha


def outline(obj, n=500):
    if isinstance(obj, dict):
        return {k: outline(v, n) for k, v in list(obj.items())[:60]}
    if isinstance(obj, list):
        if len(obj) > 6:
            return {"length": len(obj), "first": outline(obj[0], n)}
        return [outline(v, n) for v in obj]
    if isinstance(obj, str) and len(obj) > n:
        return obj[:n] + "…"
    return obj


def probe(root, work):
    root, work = Path(root).resolve(), Path(work).resolve()
    if not root.is_dir() or work == root or root in work.parents:
        raise ValueError("specify an input directory and separate work directory")
    report = {"packages": {m: bool(importlib.util.find_spec(m)) for m in
                           ("pandas", "numpy", "matplotlib", "scipy", "sklearn", "statsmodels", "jsonschema", "xlrd", "openpyxl")},
              "files": {}}
    print("Available", encode(report["packages"]))
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not p.is_file() or root not in p.resolve().parents:
            continue
        name = p.relative_to(root).as_posix()
        entry = report["files"][name] = {}
        try:
            entry.update(bytes=p.stat().st_size, sha256=sha(p))
            kind = p.suffix.lower()
            with p.open("rb") as f:
                start = f.read(16)
            note = ""
            if start.startswith(b"SQLite format 3") or kind in (".db", ".sqlite", ".sqlite3"):
                d = entry["schema"] = schema(p)
                note = encode({k: v.get("n", v.get("error")) for k, v in d.items()})
            elif kind in (".csv", ".tsv", ".data", ".xlsx", ".xls"):
                rows, _, meta = read_table(p)
                entry.update(meta=meta, n=len(rows), profile=profile(rows), preview=rows[:2])
                note = f"{len(rows)} records with provisional header {meta['columns']}"
                if len(meta["columns"]) < 2:
                    entry["warning"] = "single column: check delimiter"
            elif kind == ".json":
                obj = load(p)
                entry["outline"] = outline(obj)
                if isinstance(obj, dict):
                    note = "fields " + ", ".join(obj)
                    if "output_contract" in obj:
                        dump(work / "contract.json", obj["output_contract"])
                        print("output_contract", encode(obj["output_contract"])[:3000])
            elif kind in (".txt", ".md", ".sql", ".yaml", ".yml"):
                entry["preview"] = p.read_text(encoding="utf-8-sig")[:3000]
            print(name, entry["bytes"], note[:800])
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            print(name, entry["error"][:300])
    dump(work / "inventory.json", report)
    print("Inspect full inventory", work / "inventory.json")
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("input", nargs="?", default="/input")
    ap.add_argument("work", nargs="?", default="/app/work")
    args = ap.parse_args()
    probe(args.input, args.work)
