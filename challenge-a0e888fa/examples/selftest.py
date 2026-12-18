"""Local synthetic checks. No platform cases or official scores."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"scripts"))
from audit import emit, inspect
from rules import evaluate
from verify import verify, contract


def read(p):
    with p.open(encoding="utf-8",newline="") as f:
        return list(csv.DictReader(f))


class TestTables(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.cfg=json.loads((HERE/"rules.json").read_text(encoding="utf-8"))
        self.m=self.cfg["metrics"]["load"]

    def run_case(self,text,conf=None,enc="utf-8",out="audit"):
        src,settings=self.root/"table",self.root/"c.json"
        src.write_bytes(text.encode(enc))
        settings.write_text(json.dumps(conf or self.cfg),encoding="utf-8")
        emit(src,settings,self.root/out)
        return read(self.root/out/"ledger.csv")

    def test_example_and_ablation(self):
        full=emit(HERE/"table.csv",HERE/"rules.json",self.root/"full")
        self.assertEqual((full["cells"],full["usable"],full["clean_rows"],full["attention"]),(17,5,12,11))
        records=read(self.root/"full"/"ledger.csv")
        self.assertEqual([r["source_id"] for r in records if r["usable"]=="1"],["01","03","11","13","16"])
        self.assertEqual([r["clean_value"] for r in records if r["usable"]=="1"],["0","1.25","15","3.1000","3.10"])
        self.assertEqual([r["source_id"] for r in records if r["disposition"]=="hold"],["09","10","12"])
        self.assertEqual(full["states"],{"valid":10,"missing":3,"invalid":2,"censored":1,"review":1})
        # Identical input and all parameters except the arm normalization rule.
        self.cfg.pop("normalize")
        base=self.run_case((HERE/"table.csv").read_text(encoding="utf-8"),out="without-fold")
        self.assertEqual(sum(int(r["usable"]) for r in base),6)
        self.assertEqual(len(read(self.root/"without-fold"/"groups.csv")),2)
        self.assertEqual(len(read(self.root/"full"/"groups.csv")),3)
        self.assertEqual([r["source_id"] for r in base if r["usable"]=="1" and r["clean_value"].startswith("0")],["01","02"])

    def test_semantics(self):
        for val,unit,state,reason in [
            ("0","mg/L","valid","pass"),("−999","mg/L","missing","sentinel"),
            ("-999.0","mg/L","missing","sentinel"),("ND","mg/L","missing","not_detected"),
            ("  ","mg/L","missing","blank"),("≤0.1","mg/L","censored","≤0.1"),
            ("1","MG/L","review","unknown_unit"),("1","","review","absent_unit"),
            ("NaN","mg/L","invalid","not_numeric"),("2±0.1","mg/L","invalid","not_numeric"),
            ("-1","mg/L","invalid","hard_qc"),("11","mg/L","valid","soft_qc_keep")]:
            row=evaluate(val,unit,self.m,self.cfg)
            self.assertEqual((row["state"],row["reason"]),(state,reason),val)
        self.assertEqual(evaluate("7.500e-5","µg/L",self.m,self.cfg)["candidate"],"0.00000007500")
        m=self.cfg["metrics"]["share"]
        self.assertEqual(evaluate("3%","fraction",m,self.cfg)["reason"],"unit_disagreement")
        self.assertEqual(evaluate("１００％","%",m,self.cfg)["state"],"valid")

    def test_formats(self):
        m={"unit":"C","units":{"K":["1","-273.15"]},"decimal":",","thousands":".","min":"-10"}
        self.assertEqual(evaluate("273,150","K",m,{})["candidate"],"0.000")
        self.assertEqual(evaluate("1.234,10","C",m,{})["candidate"],"1234.10")
        self.assertEqual(evaluate("1.23,2","C",m,{})["state"],"invalid")
        m={"kind":"date","formats":["%d/%m/%Y","%m/%d/%Y"],"unit":"","units":{"":"1"}}
        self.assertEqual(evaluate("01/02/2020","",m,{})["reason"],"ambiguous_date")
        self.assertEqual(evaluate("29/02/2020","",m,{})["candidate"],"2020-02-29")
        self.assertEqual(evaluate("29/02/2023","",m,{})["state"],"invalid")
        m={"unit":"n","integer":True,"gt":"0","lt":"10","recode":{"1٠":"10"}}
        self.assertEqual([evaluate(s,"n",m,{})["state"] for s in ["1","1.2","0","1٠"]],["valid","invalid","invalid","invalid"])

    def test_wide_and_encoding(self):
        cfg=dict(basis="synthetic",key=["id"],encoding="gb18030",delimiter="\t",
                 cells=[dict(value="值",metric="A",unit="mg/L"),dict(value="类",metric="B",unit="")],
                 metrics={"A":self.m,"B":{"kind":"category","values":{"甲":"A"},"unit":"","units":{"":"1"}}})
        rows=self.run_case("id\t值\t类\n001\t\t甲\n002\t\t乙\n",cfg,"gb18030")
        self.assertEqual([r["state"] for r in rows],["missing","valid","missing","review"])
        self.assertEqual(read(self.root/"audit"/"clean.csv")[0]["key.id"],"001")
        self.assertEqual(verify(self.root/"audit")["cells"],4)

    def test_atomic_rows(self):
        cfg=dict(basis="synthetic",key=["group"],delimiter=",",selection="row",normalize={"group":"upper"},
                 priority={"field":"ver","order":["V2","V1"]},
                 cells=[dict(value="a",metric="A",unit="mg/L"),dict(value="b",metric="B",unit="mg/L")],
                 metrics={"A":self.m,"B":self.m})
        rows=self.run_case("group,ver,a,b\nx,V1,1,4\n X,V1,1,3\ny,V1,9,8\ny,V2,9,\n",cfg)
        self.assertEqual([r["disposition"] for r in rows],["hold"]*4+["superseded"]*2+["keep"]*2)
        self.assertEqual([r["clean_value"] for r in rows],[""]*6+["9",""])
        self.assertEqual(read(self.root/"audit"/"row_groups.csv")[0]["different_fields"],'["b"]')
        self.assertEqual(read(self.root/"audit"/"wide.csv")[0]["value.b"],"")
        self.assertEqual(verify(self.root/"audit")["clean"],2)

    def test_resolution(self):
        src="rid,table,arm,day,measure,reading,unit\n01,A,b,1,load,ND,mg/L\n02,A,b,1,load,2,mg/L\n"
        self.assertEqual([r["disposition"] for r in self.run_case(src)],["hold","hold"])
        self.cfg["resolve"]="unique_valid"
        rows=self.run_case(src,out="unique")
        self.assertEqual([r["clean_value"] for r in rows],["","2"])
        self.cfg["priority"]={"field":"rid","order":["01","02"]}
        rows=self.run_case(src,out="priority")
        self.assertEqual([r["disposition"] for r in rows],["keep","superseded"])
        self.assertEqual(verify(self.root/"priority")["status"],"review")

    def test_input_errors(self):
        for bad in ["","a,b\n","a,a\n1,2\n","a,b\n1\n","a,b\n1,\ufffd\n","a,b\n\"x,y\n","a,b\n1,2\n"]:
            with self.assertRaises((ValueError,csv.Error)):
                self.run_case(bad)
            self.assertFalse((self.root/"audit").exists())
        self.m["mx"]="0"
        with self.assertRaises(ValueError):
            self.run_case((HERE/"table.csv").read_text(encoding="utf-8"))

    def test_replay_and_tamper(self):
        a,b=self.root/"audit",self.root/"replay"
        emit(HERE/"table.csv",HERE/"rules.json",a)
        with self.assertRaises(ValueError):
            emit(HERE/"table.csv",HERE/"rules.json",a)
        emit(a/"source.csv",a/"rules.json",b)
        for name in ("clean.csv","ledger.csv","groups.csv","quality.json","report.md","issues.csv"):
            self.assertEqual((a/name).read_bytes(),(b/name).read_bytes())
        f=a/"clean.csv"
        f.write_bytes(f.read_bytes().replace(b"1.25",b"12.5"))
        with self.assertRaisesRegex(ValueError,"digest"):
            verify(a)
        # A corrupted output with a refreshed file checksum must still fail semantic reconciliation.
        import hashlib
        meta=json.loads((a/"manifest.json").read_text(encoding="utf-8"))
        meta["sha256"]["clean.csv"]=hashlib.sha256(f.read_bytes()).hexdigest()
        (a/"manifest.json").write_text(json.dumps(meta),encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"clean value"):
            verify(a)

    def test_censored_and_non_identity_units(self):
        text=("rid,table,arm,day,measure,reading,unit\n"
              "1,A,xx,01,load,≤50,µg/L\n2,A,XX,01,load,<=0.05,mg/L\n"
              "3,A,yy,01,load,<50,ppm\n4,A,xx,02,load,0,mg/L\n")
        rows=self.run_case(text)
        self.assertEqual([r["disposition"] for r in rows],["keep","superseded","keep","keep"])
        self.assertEqual(rows[0]["bound"],"0.050")
        self.assertEqual(rows[0]["reason"],"≤0.050")
        self.assertEqual(rows[2]["reason"],"limit_unit_unresolved")
        self.assertFalse(any(r["clean_value"] or r["candidate"] for r in rows[:3]))
        self.assertEqual([r["source_id"] for r in read(self.root/"audit"/"clean.csv")],["1","3","4"])
        neg=evaluate(">=3","a",{"unit":"b","units":{"a":["-2","7"]}},{})
        self.assertEqual((neg["comparator"],neg["bound"]),("<=","1"))

    def test_inventory_and_explicit_repairs(self):
        raw="field,u\n1,mg/L\n2,mg/L\n3,mg/L\n4,mg/L\n5,mg/L\n2\u200b5,μg/L\n"
        p=self.root/"inventory.csv"
        summary=inspect(raw.encode(),"utf-8",",",p)
        self.assertEqual(summary["columns"][0]["signals"],1)
        bad=next(r for r in read(p) if "invisible" in r["signals"])
        self.assertEqual(bad["first_record"],"6")
        self.assertEqual(evaluate("2\u200b5","mg/L",self.m,{})["state"],"invalid")
        self.m["strip_format"]=["U+200B"]
        self.assertEqual(evaluate("2\u200b5","μg/\u200bL",self.m,{})["candidate"],"0.025")
        self.assertEqual(evaluate("2\u20605","mg/L",self.m,{})["state"],"invalid")
        self.m["recode"]={"-999.00":"4.0"}
        self.assertEqual(evaluate("-999.00","mg/L",self.m,{})["state"],"missing")
        self.assertEqual(evaluate("%","%",self.cfg["metrics"]["share"],{})["state"],"invalid")
        limited=dict(self.cfg["metrics"]["share"],embedded=["%"])
        self.assertEqual(evaluate("75%","%",limited,{})["state"],"valid")
        self.assertEqual(evaluate("0.75fraction","fraction",limited,{})["reason"],"unapproved_suffix")
        self.assertEqual(evaluate("0.75","fraction",limited,{})["candidate"],"75.00")

    def test_missing_id_and_zero_denominator(self):
        self.cfg["missing_keys"]=["NA"]
        rows=self.run_case("rid,table,arm,day,measure,reading,unit\n1,A,na,01,load,2,mg/L\n2,A,NA,01,load,2,mg/L\n")
        self.assertTrue(all(r["decision"]=="incomplete_key" for r in rows))
        q=json.loads((self.root/"audit"/"quality.json").read_text(encoding="utf-8"))
        self.assertIsNone(q["all_cells"]["clean_missing_rate"])
        self.assertEqual(q["change_records"],2)
        self.assertEqual([json.loads(r["after"]) for r in read(self.root/"audit"/"changes.csv")],[None,None])
        self.cfg["missing_keys"]={"arm":["NA"]}
        rows=self.run_case("rid,table,arm,day,measure,reading,unit\n1,NA,x,01,load,2,mg/L\n2,A,na,01,load,2,mg/L\n",out="scoped")
        self.assertEqual([r["disposition"] for r in rows],["keep","hold"])

    def test_delivery_files_and_totals(self):
        root=self.root/"audit"
        emit(HERE/"table.csv",HERE/"rules.json",root)
        case=self.root/"case.json"
        res=root/"result.json"
        checks=HERE/"checks.json"
        keys=["retained","usable","missing"]
        schema={"type":"object","required":["case_id","files","stats"],"additionalProperties":False,
                "properties":{"case_id":{"type":"string"},"files":{"type":"array","minItems":1,"items":{"type":"string"}},
                "stats":{"type":"object","required":keys,"properties":{k:{"type":"integer","minimum":0} for k in keys}}}}
        case.write_text(json.dumps(dict(case_id="table",output_contract=schema)),encoding="utf8")
        counts=dict(retained=12,usable=5,missing=3)
        def run(stats=counts,file="clean.csv"):
            res.write_text(json.dumps(dict(case_id="table",files=[file],stats=stats)),encoding="utf8")
            return contract(case,res,checks)
        self.assertEqual(run()["artifacts"]["tables"]["clean.csv"]["records"],12)
        for stats in [{},dict(counts,usable=True),dict(counts,usable=10),dict(counts,usable=-1)]:
            with self.assertRaises(ValueError):
                run(stats)
        for file in ["../case.json","absent.csv",10]:
            with self.assertRaises(ValueError):
                run(file=file)
        p=root/"clean.csv"
        p.write_bytes(p.read_bytes()+p.read_bytes().splitlines()[1]+b"\n")
        with self.assertRaisesRegex(ValueError,"duplicate key"):
            run()

    def test_source_replay(self):
        from hashlib import sha256
        r=self.root/"audit"
        self.run_case("rid,table,arm,day,measure,reading,unit\n1,A,x,1,load,500,μg/L\n")
        mf=r/"manifest.json"
        manifest=json.loads(mf.read_bytes())
        for file in ("ledger.csv","clean.csv","changes.csv"):
            p=r/file
            p.write_bytes(p.read_bytes().replace(b"0.500",b"5.00").replace(b"0.001",b"0.01"))
            manifest["sha256"][file]=sha256(p.read_bytes()).hexdigest()
        mf.write_text(json.dumps(manifest),encoding="utf8")
        with self.assertRaisesRegex(ValueError,"source replay"):
            verify(r)

    def test_projected_table_by_identity(self):
        """Counts and the key set alone do not catch this swap."""
        source=self.root/"audit"
        emit(HERE/"table.csv",HERE/"rules.json",source)
        selected=[r for r in read(source/"clean.csv") if r["usable"]=="1"]
        case,res,plan=[self.root/n for n in ("case.json","result.json","checks.json")]
        case.write_text('{"case_id":"projection","output_contract":["n"]}',encoding="utf8")
        res.write_text(json.dumps({"case_id":"projection","n":len(selected)}),encoding="utf8")
        rule={"file":"final.csv","key":["ID","metric"],"counts":{"/n":{}},
              "match":{"source":"clean.csv","where":{"usable":"1"},
                       "map":{"ID":"source_id","metric":"metric","reading":"value","u":"unit"},
                       "decimal":["reading"]}}
        def compare(items,use_audit=True):
            plan.write_text(json.dumps({"tables":[rule]}),encoding="utf8")
            with (self.root/"final.csv").open("w",newline="",encoding="utf-8") as f:
                writer=csv.writer(f)
                writer.writerow(["ID","metric","reading","u"])
                writer.writerows(items)
            return contract(case,res,plan,source if use_audit else None)
        rows=[[r["source_id"],r["metric"],r["value"],r["unit"]] for r in selected]
        rows[0][2]="0.00"
        self.assertEqual(compare(rows[::-1])["artifacts"]["tables"]["final.csv"]["matched"],len(rows))
        with self.assertRaisesRegex(ValueError,"audit"):
            compare(rows,False)
        rows[0][2],rows[1][2]=rows[1][2],rows[0][2]
        with self.assertRaisesRegex(ValueError,"reading"):
            compare(rows)
        rows[0][2],rows[1][2]=rows[1][2],rows[0][2]
        rows[0][0]="1"
        with self.assertRaisesRegex(ValueError,"identity"):
            compare(rows)
        rows[0][0]="01"
        rows[0][3]="ppm"
        with self.assertRaisesRegex(ValueError,"column u"):
            compare(rows)

    def test_numeric_unit_does_not_consume_digits(self):
        m={"unit":"1","embedded":True}
        self.assertEqual(evaluate("21","1",m,{})["candidate"],"21")
        self.assertEqual(evaluate("1","1",m,{})["candidate"],"1")
        self.assertEqual(evaluate("<0.01","1",m,{})["bound"],"0.01")
        self.assertEqual(evaluate("2e-1","1",m,{})["candidate"],"0.2")
        self.assertEqual(evaluate("1.5%","%",dict(unit="%",embedded=["%"]),{})["candidate"],"1.5")

    def test_evidence_index_and_column_coverage(self):
        src=("rid,table,arm,day,measure,reading,unit,note\n"
             "a,T1,A,01,load,ND,mg/L,\n"
             "b,T1,A,02,load,25000,μg/L,check\n"
             "c,T1,A,03,load,,mg/L,  \n")
        self.run_case(src)
        q=json.loads((self.root/"audit"/"quality.json").read_bytes())
        self.assertEqual(q["source_columns"]["note"]["first_blank_records"],[1,3])
        self.assertEqual(q["source_columns"]["note"]["roles"],["context"])
        self.assertEqual(q["source_columns"]["reading"]["blank"],1)
        self.assertEqual(q["all_cells"]["clean_missing"],2)
        warn=next(e for e in q["decision_index"] if e["event"]=="warn_max")
        self.assertEqual(warn["examples"],[{"ref":"r2:reading","source_id":"b"}])
        self.assertEqual((warn["cells"],warn["kept"],warn["usable"]),(1,1,1))
        self.assertTrue(any("convert μg/L" in e["event"] for e in q["decision_index"]))

    def test_missing_unit_change_is_audited(self):
        rows=self.run_case("rid,table,arm,day,measure,reading,unit\n01,T,a,1,load,,μg/L\n02,T,b,1,load,ND,mg/L\n")
        self.assertEqual([r["state"] for r in rows],["missing","missing"])
        changes=read(self.root/"audit"/"changes.csv")
        self.assertEqual([r["source_id"] for r in changes],["01","02"])
        self.assertEqual(json.loads(changes[0]["after"])["unit"],"mg/L")
        self.assertEqual(json.loads(changes[0]["after"])["value"],"")
        self.assertNotIn("convert",json.loads(changes[0]["steps"]))

    def test_contract_guard(self):
        case,res=self.root/"case.json",self.root/"result.json"
        case.write_text('{"case_id":"test","output_contract":{"required_fields":["n"]}}', encoding="utf-8")
        for s in ['{"case_id":"test"}','{"case_id":"other","n":0}','{"case_id":"test","n":NaN}']:
            res.write_text(s,encoding="utf-8")
            with self.assertRaises(ValueError):
                contract(case,res)
        res.write_text('{"case_id":"test","n":0}',encoding="utf-8")
        self.assertEqual(contract(case,res)["empty_or_null"],[])


if __name__=="__main__":
    unittest.main(verbosity=2)
