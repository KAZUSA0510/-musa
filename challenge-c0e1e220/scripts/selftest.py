"""Offline acceptance tests. Operates on synthetic measurements in temporary folders only."""
import contextlib
import csv
import io
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
import numpy as np
from scipy import stats
from audit import clean, read, load, save
from compose import build
from contract import required, verify
from inference import holm,groups,regression,association,rank_eta
from study import run

S=Path(__file__).resolve().parent
OPT=dict(alpha=.05,seed=741,draws=500)


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d=Path(self.tmp.name)
        self.out=self.d/"out"
        self.ev=self.out/"evidence"
        self.plan=dict(case_id="demo",source={"file":"x.csv"},numeric={"y":"mm"},
                       dictionary="simulated",draws=300,jobs=[dict(id="j",kind="groups",group="g",
                       y="y",plot=False,levels=["A","B"])])
        self.lines="id,g,y\n01,A,3\n02,A,1\n03,A,2\n04,B,4\n05,B,6\n06,B,8\n"

    def execute(self,code=0):
        (self.d/"x.csv").write_text(self.lines,encoding="utf8")
        save(self.d/"plan.json",self.plan)
        with contextlib.redirect_stdout(io.StringIO()):
            got=run(self.d,self.d/"plan.json",self.ev)
        a=load(self.ev/"analysis.json")
        self.assertEqual(got,code,str(a.get("issues")))
        return a

    def test_minimal_full_precision_gold(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0,run(S.parent/"examples",S.parent/"examples/plan.json",self.ev))
        a=load(self.ev/"analysis.json")
        z=a["jobs"]["mass"]
        self.assertEqual([a["quality"]["raw_n"],a["quality"]["kept_n"],z["flow"]["used_rows"]],[13,12,11])
        self.assertEqual(z["perturbations"]["omit_IQR_flags"]["omitted_rows"],[13])
        with (self.ev/"clean.csv").open(encoding="utf8",newline="") as f:
            row=next(csv.DictReader(f))
            self.assertEqual((row["mass"],row["unit"],row["_audit_raw_unit"]),("1.0","g","mg"))
        self.assertAlmostEqual(z["primary"]["estimate"],-16/3)
        ref=stats.ttest_ind([1,2,3,4,5],[2,3,4,5,6,30],equal_var=False)
        self.assertAlmostEqual(z["primary"]["p"],ref.pvalue,places=12)
        np.testing.assert_allclose(z["primary"]["ci"],[-16.549497244229265,5.882830577562599],rtol=1e-9)
        self.assertTrue((self.ev/"jobs/mass/figure.png").read_bytes().startswith(b"\x89PNG"))

    def test_same_input_unchecked_vs_dictionary(self):
        with (S.parent/"examples/demo.csv").open(encoding="utf8",newline="") as f:
            raw=list(csv.DictReader(f))
        untreated=[[float(r["mass"]) for r in raw if r["arm"]==k] for k in ("A","B")]
        naive=stats.ttest_ind(*untreated,equal_var=False)
        self.assertAlmostEqual(naive.pvalue,.980786675049117)
        self.assertEqual(sum(map(len,untreated)),13)
        from recheck import crosscheck
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0,run(S.parent/"examples",S.parent/"examples/plan.json",self.ev))
            self.assertEqual(crosscheck(self.ev),[])
        j=load(self.ev/"analysis.json")["jobs"]["mass"]
        self.assertEqual(j["flow"]["analysis_n"],11)
        self.assertAlmostEqual(j["primary"]["p"],.2798326337560965)
        self.assertEqual(j["perturbations"]["omit_IQR_flags"]["primary"]["estimate"],-1)

    def test_numeric_group_levels(self):
        self.lines=self.lines.replace(",A,",",1,").replace(",B,",",2,")
        self.plan["numeric"]["g"]="category label"
        self.plan["jobs"][0]["levels"]=[2,1]
        j=self.execute()["jobs"]["j"]
        self.assertEqual(j["levels"],["2.0","1.0"])
        self.assertAlmostEqual(j["primary"]["estimate"],4)

    def test_database_as_primary(self):
        with contextlib.closing(sqlite3.connect(self.d/"raw.db")) as db,db:
            db.execute("create table obs(g TEXT,y REAL)")
            db.executemany("insert into obs values(?,?)",[(g,v) for g in "AB" for v in [1,2,3]])
        self.plan.update(source={"file":"raw.db","sql":"SELECT g,y FROM obs WHERE y>=? ORDER BY rowid","params":[1]})
        a=self.execute()
        self.assertEqual(a["source"]["row_count"],6)
        self.assertEqual(a["jobs"]["j"]["primary"]["p"],1)

    def test_holm_and_direction(self):
        np.testing.assert_allclose(holm([.03,.2,.01,.04]),[.09,.2,.04,.09])
        p=self.execute()["jobs"]["j"]["primary"]
        self.assertAlmostEqual(p["estimate"],-4)
        self.assertAlmostEqual(p["df"],50/17)
        self.assertAlmostEqual(p["statistic"],-4/np.sqrt(5/3))

    def test_pair_by_id_not_order(self):
        self.lines="id,g,y\n01,B,1\n02,A,9\n02,B,4\n03,A,5\n01,A,2\n03,B,2\n04,B,5\n"
        self.plan["jobs"][0].update(kind="paired",pair_id="id")
        z=self.execute()["jobs"]["j"]
        self.assertEqual(z["flow"]["analysis_n"],3)
        self.assertEqual(z["flow"]["excluded_from_retained"],{"unpaired":1})
        self.assertAlmostEqual(z["primary"]["estimate"],3)
        self.assertAlmostEqual(z["primary"]["statistic"],3*np.sqrt(3)/2)

    def test_pair_conflicting_measurement(self):
        self.lines+="01,A,9\n01,B,5\n"
        self.plan["jobs"][0].update(kind="paired",pair_id="id")
        z=self.execute(2)["jobs"]["j"]
        self.assertIn("multiple valid",z["error"])

    def test_id_duplicates_missing_high_loss_and_date(self):
        self.plan.update(key=["id"],deduplicate="key",dates={"dt":"%Y-%m-%d"},
                         numeric={"y":{"unit":"mm","sentinels":[-999]}})
        self.lines="id,g,y,dt\n01,A,1,2023-02-29\n01,A,1,2023-02-29\n02,A, -999.00 ,2024-02-29\n03,A,,2024-03-01\n04,B,2,2024-03-02\n05,B,1,2024-03-03\n"
        a=self.execute(2)
        self.assertEqual(a["quality"]["excluded_n"],1)
        self.assertEqual(a["quality"]["fields"]["dt"]["changes"]["invalid_date"],2)
        self.assertEqual(a["quality"]["fields"]["y"]["null_retained"],2)
        self.assertTrue(a["jobs"]["j"]["blocked"])
        self.assertNotIn("primary",a["jobs"]["j"])

    def test_missing_unit_vs_zero(self):
        self.plan.update(numeric={"y":{"unit":"mm","unit_field":"u","factors":{"mm":1,"cm":10}}})
        self.lines="id,g,y,u\n01,A,0,mm\n02,A,4,cm\n03,A,1,inch\n04,B,2,mm\n05,B,3,mm\n"
        z=self.execute(2)
        self.assertEqual(z["quality"]["fields"]["y"]["changes"]["unmapped_unit"],1)
        self.assertEqual(z["jobs"]["j"]["summary"]["A"]["mean"],20)

    def test_key_conflict_never_arbitrarily_select(self):
        self.lines+="01,A,55\n"
        self.plan.update(key=["id"],deduplicate="key")
        q=self.execute(2)["quality"]
        self.assertEqual(q["conflicting_keys"],[[1,7]])
        self.assertEqual(q["excluded_n"],2)

    def test_keep_same_values_distinct_subjects(self):
        self.plan.update(key=["id"],duplicate_fields=["g","y"])
        self.lines+="07,A,3\n"
        a=self.execute()
        self.assertEqual(a["quality"]["kept_n"],7)
        self.assertEqual(a["jobs"]["j"]["perturbations"]["one_per_equal_tuple"]["omitted_rows"],[7])

    def test_zero_variance(self):
        self.lines=self.lines.replace("A,3","A,1").replace("A,2","A,1")
        z=self.execute(2)["jobs"]["j"]
        self.assertEqual(z["summary"]["A"]["sd"],0)
        self.assertNotIn("primary",z)

    def test_database_mismatch_despite_equal_counts_and_mean(self):
        with contextlib.closing(sqlite3.connect(self.d/"copy.db")) as db, db:
            db.execute("create table t(z REAL)")
            db.executemany("insert into t values(?)",[(2,),(2,),(2,),(4,),(6,),(8,)])
        self.plan.update(database=dict(file="copy.db",table="t",map={"y":"z"}))
        db=self.execute(2)["database"]
        self.assertEqual([db["status"],db["source_only"],db["db_only"]],["mismatch",2,2])

    def test_missing_database(self):
        self.plan.update(database={"file":"unknown.db","table":"t"})
        self.assertEqual(self.execute(2)["database"]["status"],"missing")
        self.assertFalse((self.d/"unknown.db").exists())

    def test_failed_query_readonly(self):
        path=self.d/"copy.db"
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.execute("create table t(z REAL)")
        self.plan.update(database={"file":"copy.db","sql":"SELECT not_a_field FROM t"})
        self.assertEqual(self.execute(2)["database"]["status"],"query_failed")
        with self.assertRaises(sqlite3.OperationalError):
            read(self.d,{"file":"copy.db","sql":"DELETE FROM t"})

    def test_three_groups_unequal_variance_and_ties(self):
        xs=list(map(np.array,[[1,1,3,4,5],[2,5,6,7,8,9],[3,5,7,9,11]]))
        g=groups(xs,["a","b","c"],"welch",OPT)
        self.assertEqual(len(g["pairwise"]),3)
        self.assertAlmostEqual(g["sensitivity"]["estimate"],rank_eta(*xs))
        self.assertAlmostEqual(g["primary"]["p"],stats.f.sf(g["primary"]["statistic"],*g["primary"]["df"]))
        self.assertTrue(all(p["p"]<=p["p_holm"] for p in g["pairwise"]))

    def test_rank_and_rho_reproducible(self):
        x,y=np.array([1,5,2,3,4]),np.array([3,5,4,7,6])
        z=groups([x,y],["a","b"],"rank",OPT)
        self.assertAlmostEqual(z["primary"]["estimate"],np.sign(x[:,None]-y).mean())
        self.assertEqual(association(x,y,"spearman",OPT),association(x,y,"spearman",OPT))

    def test_hc3_and_singular(self):
        x=np.arange(10.)
        y=3*x+np.sin(x)
        z=regression(x[:,None],y,["x"],"hc3",OPT)
        self.assertAlmostEqual(z["primary"]["estimate"],stats.linregress(x,y).slope)
        with self.assertRaises(ValueError):
            regression(np.column_stack((x,x)),y,["x","xx"],"hc3",OPT)

    def test_contract_tampering(self):
        save(self.d/"case.json",dict(case_id="demo",output_contract={
            "properties":{"n":{"type":"integer"}},"required_fields":["n","p"],"required_files":["evidence/clean.csv"]}))
        self.execute()
        template=self.d/"template.json"
        save(template,dict(n={"$stat":"jobs.j.flow.analysis_n"},p={"$stat":"jobs.j.primary.p"}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build(template,self.ev,self.out,self.d),0)
            correct=load(self.out/"result.json")
            save(self.out/"result.json",dict(correct,p=.01))
            self.assertEqual(verify(self.d,self.out,self.ev),2)
            save(self.out/"result.json",correct)
            (self.ev/"clean.csv").write_text("truncated",encoding="utf8")
            self.assertEqual(verify(self.d,self.out,self.ev),2)
        self.assertEqual(required({"properties":{"optional":{}},"required_fields":["n"]}),["n"])


if __name__=="__main__":
    unittest.main(verbosity=2)
