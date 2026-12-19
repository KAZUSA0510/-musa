"""Offline regression checks and a paired ablation, using only synthetic materials."""
import importlib.util
import math
import os
import random
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
from make_demo import build
from sources import read_table, select, load, dump, save, table, sha, encode
from cleaning import clean, match, flags
from measures import summary, holm, compare, association
from audit import verify, contract, csvrows
from lab import Run


def execute(script, root, out):
    with patch.object(sys, "argv", [str(script),str(root),str(out)]):
        runpy.run_path(str(script), run_name="__main__")


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.root = cls.base / "非英文 input"
        cls.out = cls.base / "demo"
        build(cls.root)
        cls.case = load(cls.root/"case.json")
        execute(HERE/"driver.py",cls.root,cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_sample_gold(self):
        s = load(self.out/"depth_by_station.json")
        self.assertEqual([r["group"]["station"] for r in s],["NA","B"])
        self.assertEqual([r["n"] for r in s],[4,4])
        self.assertAlmostEqual(s[0]["mean"],.4)
        self.assertAlmostEqual(s[0]["sd"],math.sqrt(.5/3))
        self.assertAlmostEqual(s[1]["mean"],.35)
        self.assertAlmostEqual(s[1]["sd"],math.sqrt(.21/3))
        self.assertEqual(s[1]["rids"][0],"survey:6")
        self.assertEqual(csvrows(self.out/"cleaned.csv")[0]["read_id"],"001")
        self.assertAlmostEqual(load(self.out/"sensitivity.json")[0]["mean"],.2)
        self.assertEqual(load(self.out/"audit/cleaned.quality.json")["iqr_flags"]["rids"],["survey:4"])
        self.assertEqual(len(ET.parse(self.out/"distribution.svg").findall(".//{*}circle")),8)
        self.assertEqual(verify(self.case,self.out,self.root)[0],[])

    def test_replay_only_from_output(self):
        again = self.base/"again"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH="", PYTHONUTF8="1")
        subprocess.run([sys.executable,"-S",str(self.out/"reproduce/run_case.py"),str(self.root),str(again)],
                       check=True,env=env,cwd=self.base,capture_output=True)
        for f in ("report.md","result.json","distribution.svg","depth_by_station.json","cleaned.csv"):
            self.assertEqual(sha(again/f),sha(self.out/f))

    def test_nonfinite_constraints_and_conflicts(self):
        raw = [{"_rid":str(j),"id":"01","x":x} for j,x in enumerate(["0","-5","inf","1","NA"])]
        data,qa,events=clean(raw,{"id":{},"x":{"kind":"number","min":0,"missing":["NA"]}},key=["id"])
        self.assertEqual([r["x"] for r in data],[0,-5,None,1,None])
        self.assertEqual(qa["repeated_keys"][0]["varying"],["x"])
        self.assertEqual(qa["event_counts"]["constraint"],1)
        self.assertEqual(qa["n_excluded"],0)
        self.assertEqual(flags(events,data,"invalid_numeric")["rids"],["2"])
        with self.assertRaises(KeyError):
            clean(raw,{"no_such_field":{}})

    def test_repeated_flag_counts(self):
        raw=[{"_rid":str(i),"x":v,"y":v} for i,v in enumerate([1,1,1,1,1,1,100])]
        _,qa,_=clean(raw,{k:{"kind":"number"} for k in ("x","y")},iqr=["x","y"])
        self.assertEqual(qa["iqr_flags"]["n_events"],2)
        self.assertEqual(qa["iqr_flags"]["n_in_population"],1)
        self.assertEqual(qa["iqr_flags"]["n_without"],6)

    def test_small_groups_and_holm(self):
        records=[{"_rid":"A","k":2,"x":None},{"_rid":"B","k":1,"x":0}]
        d=summary(records,"x","k")
        self.assertEqual([r["n"] for r in d],[1,0])
        self.assertEqual([r["sd"] for r in d],[None,None])
        self.assertIsNone(d[1]["mean"])
        self.assertEqual(holm([.04,.02,.03]),[.06,.06,.06])
        with self.assertRaises(ValueError):
            summary([],"x")

    def test_multiset(self):
        a=[{"x":v} for v in ["0","0","1"]]
        b=[{"z":v} for v in [1,0,1]]
        m=match(a,b,{"x":"z"},numbers=["x"])
        self.assertFalse(m["equal"])
        self.assertEqual((m["unmatched_left"],m["unmatched_right"]),(1,1))
        self.assertTrue(match(a,[{"z":v} for v in [1,0,0]],{"x":"z"},["x"])["equal"])

    def test_sql_readonly_and_failure(self):
        db=self.root/"archive.sqlite"
        before=sha(db)
        self.assertEqual(select(db,"SELECT * FROM readings WHERE value_mm=?",("not present",))[0],[])
        for sql in ("DELETE FROM readings","SELECT * FROM absent","ATTACH ':memory:' AS outside"):
            with self.assertRaises(sqlite3.Error):
                select(db,sql)
        self.assertEqual(sha(db),before)
        with self.assertRaises(FileNotFoundError):
            select(self.root/"absent.db","SELECT 1")
        self.assertFalse((self.root/"absent.db").exists())

    def test_interrupted_run(self):
        failed=self.base/"failed"
        with self.assertRaises(sqlite3.Error):
            with Run(self.root,failed,HERE/"driver.py") as r:
                r.query("oops","archive.sqlite","SELECT * FROM absent")
        self.assertEqual(load(failed/"result.json")["status"],"partial")
        self.assertEqual(load(failed/"audit/run.json")["queries"]["oops"]["status"],"failed")

    def test_input_diagnostics(self):
        p=self.base/"sample.csv"
        for text in ("","a,a\n1,2\n","a,b\n1\n"):
            save(p,text)
            with self.assertRaises(ValueError):
                read_table(p)
        p.write_bytes(b"name,y\n\xff,2\n")
        with self.assertRaises(UnicodeError):
            read_table(p)
        save(p,'1,"a\nb"\n2,c\n')
        rows,loc,_=read_table(p,names=["a","b"])
        self.assertEqual(loc,[2,3])
        self.assertEqual(rows[0]["a"],"1")

    def test_json_contract(self):
        bad=self.base/"invalid.json"
        for text in ('{"a":NaN}','{"a":0,"a":1}'):
            save(bad,text)
            with self.assertRaises(ValueError):
                load(bad)
        for contract_spec in (["main"],{"required_fields":[{"name":"main"}]},
                              {"fields":{"main":"number"}},{"type":"object","required":["main"]}):
            errors=[]
            contract({"case_id":"abc","output_contract":contract_spec},{"case_id":"xyz"},errors,[])
            self.assertEqual(len(errors),2)

    def test_scale_and_row_order(self):
        rng=random.Random(902)
        raw=[dict(_rid=str(i),g=str(i%5),x=i%29) for i in range(10007)]
        data,qa,_=clean(raw,{"g":{},"x":{"kind":"number"}},iqr=["x"],within=["g"])
        self.assertEqual(qa["n_kept"],len(raw))
        rng.shuffle(data)
        for d in summary(data,"x","g"):
            v=[a["x"] for a in raw if a["g"]==d["group"]["g"]]
            self.assertAlmostEqual(sum(v)/len(v),d["mean"])
            self.assertEqual(len(v),d["n"])

    def test_paired_ablation(self):
        """Identical outputs, original data and fresh hashes in both arms. Only the verifier varies."""
        detected=[0,0]
        faults=["clean_control","required","case_id","mean","n","membership","figure",
                "sql","report","result_value","cleaned"]
        for fault in faults:
            p=self.base/("trial_"+fault)
            shutil.copytree(self.out,p)
            result=load(p/"result.json")
            stats=load(p/"depth_by_station.json")
            if fault=="required":
                del result["uncertainty"]
            if fault=="case_id":
                result["case_id"]="other"
            if fault=="mean":
                stats[0]["mean"]+=.01
            if fault=="n":
                stats[0]["n"]+=1
            if fault=="membership":
                stats[0]["rids"][0]=stats[1]["rids"][0]
            if fault=="figure":
                a=csvrows(p/"distribution_points.csv")
                a[0]["value"]="900"
                table(p/"distribution_points.csv",a)
            if fault=="sql":
                d=load(p/"sql/extract.json")
                dump(p/"sql/extract.json",d[:-1])
            if fault=="report":
                save(p/"report.md",(p/"report.md").read_text(encoding="utf-8").replace("0.400","0.401"))
            if fault=="result_value":
                result["primary"][0]["median"]=.42
            if fault=="cleaned":
                d=csvrows(p/"cleaned.csv")
                d[0]["depth"]="13"
                table(p/"cleaned.csv",d)
            dump(p/"depth_by_station.json",stats)
            dump(p/"result.json",result)
            mf=p/"audit/manifest.json"
            dump(mf,{f:sha(p/f) for f in load(mf)})
            base_errors=[]
            contract(self.case,load(p/"result.json"),base_errors,[])
            full_errors,_=verify(self.case,p,self.root)
            self.assertEqual(bool(base_errors),fault in ("required","case_id"),fault)
            self.assertEqual(bool(full_errors),fault!="clean_control",fault)
            detected[0]+=bool(base_errors)
            detected[1]+=bool(full_errors)
            print(encode(dict(fault=fault,contract=base_errors,full=full_errors)))
        print(encode(dict(changed=len(faults)-1,controls=1,detected=detected)))

    @unittest.skipUnless(importlib.util.find_spec("scipy"),"optional scipy")
    def test_pairwise_analysis(self):
        folder=self.base/"correlation"
        inputs=self.base/"pairs"
        dump(inputs/"case.json",dict(case_id="pairwise",output_contract=["rho"],data=[dict(x=a,y=b) for a,b in
                [(0,6),(1,4),(2,4),(3,0),(None,1),(4,None)]]))
        with Run(inputs,folder,HERE/"driver.py") as r:
            raw=r.ingest("obs",r.case["data"],"case.json#/data")
            rows,_=r.clean(raw,{"x":{"kind":"number"},"y":{"kind":"number"}})
            corr=r.correlate("rho",rows,"x","y","spearman",design="synthetic pairs")
            self.assertEqual(corr["n"],4)
            self.assertAlmostEqual(corr["coefficient"],-math.sqrt(.9))
            r.correlate("pearson",rows,"x","y",design="synthetic pairs")
            r.bind("/rho","rho.json","")
            r.finish({"case_id":r.case["case_id"],"rho":corr})

    @unittest.skipUnless(importlib.util.find_spec("scipy"),"optional scipy")
    def test_inference(self):
        import scipy.stats as ss
        rng=random.Random(73)
        for i in range(30):
            xs=[[rng.gauss(j,1+j) for _ in range(4+j)] for j in range(2+i%4)]
            rows=[dict(_rid=f"{j}.{n}",k=j,x=v) for j,vs in enumerate(xs) for n,v in enumerate(vs)]
            result=compare(rows,"x","k",design="Independent synthetic draws")
            for q in result["pairs"]:
                expected=ss.ttest_ind(xs[q["a"]["k"]],xs[q["b"]["k"]],equal_var=False)
                self.assertAlmostEqual(q["p"],expected.pvalue)
            if "equal_var" in __import__("inspect").signature(ss.f_oneway).parameters:
                f=ss.f_oneway(*xs,equal_var=False)
                self.assertAlmostEqual(f.statistic,result["omnibus"]["F"])
                self.assertAlmostEqual(f.pvalue,result["omnibus"]["p"])
        with self.assertRaises(ValueError):
            association([dict(_rid=i,x=1,y=i) for i in range(5)],"x","y",design="constant")


if __name__ == "__main__":
    unittest.main(verbosity=2)
