"""Run recorder. Scripts sit beside the case driver in the replay package."""
import importlib.metadata
import platform
import re
import shutil
import sqlite3
import time
from pathlib import Path
import cleaning
import measures
import figures
from sources import dump, save, table, load, sha, encode, profile, read_table, schema, select

VERSION = "1.0.0"


def token(s):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", s):
        raise ValueError("use a short file stem with letters, digits, dash, underscore or period")
    return s


def fmt(x):
    return "—" if x is None else f"{x:.6g}" if isinstance(x, float) else str(x)


def mdtable(rows, columns):
    def cell(v):
        text = encode(v) if isinstance(v, (list, dict)) else fmt(v)
        return text.replace("|", "&#124;").replace("\n", " ")
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines.extend("| " + " | ".join(cell(r[k]) for k in columns) + " |" for r in rows)
    return "\n".join(lines)


class Run:
    """One fresh destination per run. Inputs are read only. Record errors even on early exit."""

    def __init__(self, root, out, driver):
        self.root, self.out = Path(root).resolve(), Path(out).resolve()
        if self.root == self.out or self.root in self.out.parents or self.out in self.root.parents:
            raise ValueError("input and output directories must be disjoint")
        if not self.root.is_dir():
            raise FileNotFoundError(self.root)
        self.audit = self.out / "audit"
        if (self.audit / "run.json").exists() or (self.out / "result.json").exists():
            raise FileExistsError("preserve previous results, run into a new directory")
        self.script = Path(driver).resolve()
        self.start = time.monotonic()
        self.log = dict(version=VERSION, execution="working", python=platform.python_version(),
                        sqlite=sqlite3.sqlite_version, packages={}, inputs={}, steps=[], data={}, queries={},
                        summaries={}, comparisons={}, plots={}, links=[], checks=[], issues=[])
        self.case = {}
        self.done = False
        self.used = set()

    def __enter__(self):
        self.audit.mkdir(parents=True, exist_ok=True)
        for pkg in ("numpy", "pandas", "scipy", "matplotlib", "jsonschema", "openpyxl", "xlrd", "scikit-learn", "statsmodels"):
            try:
                self.log["packages"][pkg] = importlib.metadata.version(pkg)
            except importlib.metadata.PackageNotFoundError:
                pass
        replay = self.out / "reproduce"
        replay.mkdir(exist_ok=True)
        for name in ("sources.py", "cleaning.py", "measures.py", "figures.py", "lab.py", "audit.py"):
            shutil.copyfile(Path(__file__).with_name(name), replay / name)
        shutil.copyfile(self.script, replay / "run_case.py")
        save(replay / "RUN.md", "Use the original input directory whose hashes are in ../audit/run.json.\n\n"
             "Run from this directory with Python 3.10+ and the listed packages used by the driver.\n\n"
             "    python run_case.py INPUT_DIR NEW_EMPTY_DIR\n"
             "    python audit.py INPUT_DIR/case.json NEW_EMPTY_DIR\n")
        if (self.root / "case.json").is_file():
            self.case = load(self.source("case.json"))
        if (self.root / "task.md").is_file():
            self.source("task.md")
        self.log["case_id"] = self.case.get("case_id")
        self.step("opened")
        return self

    def __exit__(self, typ, exc, tb):
        if exc is not None:
            self.issue("execution_failed", f"{typ.__name__}: {exc}")
        if not self.done:
            self.log["execution"] = "failed" if exc else "partial"
            draft = self.out / "result.json"
            if draft.exists():
                draft.replace(self.audit / "unverified_result.json")
            dump(draft, dict(case_id=self.case.get("case_id"), status="partial",
                 sources=list(self.log["inputs"]), uncertainty="Interrupted before finalization. See audit/run.json.",
                 issues=self.log["issues"]))
            self.step("stopped")
        return False

    def step(self, event, **detail):
        self.log["steps"].append(dict(step=event, elapsed_s=round(time.monotonic()-self.start, 5), **detail))
        dump(self.audit / "run.json", self.log)

    def issue(self, kind, detail):
        self.log["issues"].append({"kind": kind, "detail": str(detail)})
        self.step("issue", kind=kind)

    def source(self, relative):
        p = (self.root / relative).resolve()
        if self.root not in p.parents or not p.is_file():
            raise FileNotFoundError(str(relative))
        rel = p.relative_to(self.root).as_posix()
        info = dict(bytes=p.stat().st_size, sha256=sha(p))
        if self.log["inputs"].setdefault(rel, info) != info:
            raise ValueError(f"input changed: {rel}")
        return p

    def reserve(self, kind, tag):
        key = (kind, token(tag))
        if key in self.used:
            raise ValueError(f"duplicate {key}, use a distinct tag for a retry")
        self.used.add(key)

    def ingest(self, tag, records, source, positions=None, meta=None):
        self.reserve("data", tag)
        records = list(records)
        if not records:
            raise ValueError(f"{source} empty")
        if any("_rid" in row for row in records):
            raise ValueError("rename source _rid before ingestion")
        positions = list(range(1, len(records)+1)) if positions is None else list(positions)
        if len(positions) != len(records):
            raise ValueError("one source position per row required")
        rows = [dict(_rid=f"{tag}:{i}", **r) for i, r in enumerate(records, 1)]
        dump(self.audit / f"{tag}.raw.json", rows)
        table(self.audit / f"{tag}.locations.csv",
              [dict(rid=r["_rid"], source=source, position=p) for r, p in zip(rows, positions)])
        dump(self.audit / f"{tag}.profile.json", profile(records))
        self.log["data"][tag] = dict(source=source, n=len(rows), reader=meta)
        self.step("ingest", tag=tag, n=len(rows))
        return rows

    def read(self, tag, path, **opts):
        rows, pos, meta = read_table(self.source(path), **opts)
        return self.ingest(tag, rows, str(path), pos, meta)

    def query(self, name, path, sql, params=()):
        self.reserve("query", name)
        dest = self.out / "sql"
        q = self.log["queries"][name] = dict(database=str(path), params=params, sql=sql, status="started")
        save(dest / f"{name}.sql", sql.strip()+"\n")
        try:
            db = self.source(path)
            dump(dest / f"{name}.schema.json", schema(db))
            results, fields = select(db, sql, params)
            table(dest / f"{name}.csv", results, fields)
            dump(dest / f"{name}.json", results)
            q.update(status="ok" if results else "empty", n=len(results), columns=fields)
            self.step("sql", name=name, n=len(results))
            return results
        except Exception as exc:
            q.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            self.issue("query_failed", f"{name}: {q['error']}")
            raise

    def reconcile(self, name, left, right, pairs, numbers=()):
        self.reserve("match", name)
        info = cleaning.match(left, right, pairs, numbers)
        dump(self.audit / f"{name}.match.json", info)
        self.log["comparisons"][name] = {k: v for k, v in info.items() if k != "differences"}
        if not info["equal"]:
            self.issue("source_disagreement", f"inspect audit/{name}.match.json")
        self.step("reconcile", name=name, equal=info["equal"])
        return info

    def stage(self, tag, rows, reason, previous=None):
        self.reserve("stage", tag)
        ids = [r["_rid"] for r in rows]
        if len(set(ids)) != len(ids):
            raise ValueError("ambiguous row identity")
        before = set(r["_rid"] for r in previous) if previous is not None else set(ids)
        if set(ids) - before:
            raise ValueError("new rows: provide explicit new lineage mapping")
        dump(self.audit / f"{tag}.rows.json", rows)
        dump(self.audit / f"{tag}.stage.json", dict(reason=reason, before=len(before), after=len(rows),
             removed=sorted(before-set(ids)), profile=profile(rows)))
        if rows:
            table(self.out / f"{tag}.csv", rows)
        self.step("population", tag=tag, n=len(rows), reason=reason)
        if not rows:
            raise ValueError(f"no usable records after {tag}")
        return rows

    def clean(self, raw, rules, *, tag="cleaned", **opts):
        token(tag)
        data, qa, changes = cleaning.clean(raw, rules, **opts)
        src = raw[0]["_rid"].split(":")[0]
        if src in self.log["data"] and raw == load(self.audit/f"{src}.raw.json"):
            qa["raw_tag"] = src
        dump(self.audit / f"{tag}.quality.json", qa)
        dump(self.audit / f"{tag}.changes.json", changes)
        table(self.audit / f"{tag}.changes.csv", changes, ["rid","field","rule","raw","after","action"])
        self.step("clean", tag=tag, before=len(raw), after=len(data), events=qa["event_counts"])
        return self.stage(tag, data, "typed projection and explicit exclusions", raw), qa

    def summarize(self, name, rows, field, by=(), *, unit="", ci=False, population="cleaned"):
        self.reserve("summary", name)
        if rows != load(self.audit / f"{token(population)}.rows.json"):
            raise ValueError("stage this exact population first and pass population=its_tag")
        result = measures.summary(rows, field, by, unit, ci)
        dump(self.out / f"{name}.json", result)
        table(self.out / f"{name}.csv", [{k:v for k,v in r.items() if k != "rids"} for r in result])
        table(self.audit / f"{name}.members.csv", [dict(group=r["group"], field=field, rid=i)
                                                  for r in result for i in r["rids"]], ["group","field","rid"])
        self.log["summaries"][name] = dict(population=population, field=field, by=by, unit=unit, ci=ci)
        self.step("summary", name=name, n=sum(r["n"] for r in result), groups=len(result))
        return result

    def plot(self, name, stats, rows, **kwargs):
        self.reserve("plot", name)
        tag = next((k for k in self.log["summaries"] if load(self.out/f"{k}.json")==stats), None)
        if not tag:
            raise ValueError("plot the unchanged result of summarize()")
        path = figures.dotplot(self.out, name, stats, rows, **kwargs)
        self.log["plots"][name] = dict(summary=tag, path=path)
        self.step("figure", path=path)
        return path

    def correlate(self, name, rows, x, y, method="pearson", *, design, population="cleaned"):
        self.reserve("correlation", name)
        if rows != load(self.audit / f"{token(population)}.rows.json"):
            raise ValueError("stage this population first")
        result = measures.association(rows, x, y, method, design=design)
        dump(self.out/f"{name}.json", result)
        self.log.setdefault("correlations", {})[name] = dict(population=population,x=x,y=y,method=method)
        self.step("correlation", name=name, n=result["n"])
        return result

    def scatter(self, name, rows, x, y, *, population="cleaned", **opts):
        self.reserve("plot", name)
        if rows != load(self.audit / f"{token(population)}.rows.json"):
            raise ValueError("stage this population first")
        path = figures.scatter(self.out, name, rows, x, y, **opts)
        self.log.setdefault("scatters", {})[name] = dict(population=population,x=x,y=y,group=opts.get("group"))
        self.step("scatter", path=path)
        return path

    def report(self, template, name="report"):
        from audit import render
        self.reserve("report", name)
        save(self.audit / f"{name}.template.md", template)
        save(self.out / f"{name}.md", render(template, self.out))
        self.log.setdefault("reports", []).append(name)
        self.step("report", name=name)
        return name+".md"

    def check(self, label, condition, detail):
        self.log["checks"].append(dict(label=label, passed=bool(condition), detail=detail))
        self.step("check", label=label, passed=bool(condition))
        if not condition:
            raise ValueError(f"{label}: {detail}")

    def bind(self, result_pointer, file, source_pointer):
        """Record RFC 6901 pointers to a typed result and its JSON evidence."""
        self.log["links"].append(dict(target=result_pointer, file=file, source=source_pointer))

    def finish(self, result):
        from audit import verify
        if self.done:
            raise ValueError("already finalized")
        for p in self.log["inputs"]:
            self.source(p)
        dump(self.out / "result.json", result)
        self.log["execution"] = "completed"
        self.step("finish", result_status=result.get("status"))
        dump(self.audit / "manifest.json", {p.relative_to(self.out).as_posix(): sha(p)
             for p in sorted(self.out.rglob("*")) if p.is_file() and p != self.audit / "manifest.json"
             and "__pycache__" not in p.parts})
        errors, notes = verify(self.case, self.out, self.root)
        if errors:
            self.log["execution"] = "verification_failed"
            self.issue("verification_failed", errors)
            raise ValueError(errors)
        self.done = True
        print(encode({"verified": True, "notes": notes, "files": len(load(self.audit/"manifest.json"))}))
