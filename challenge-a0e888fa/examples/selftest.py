"""Local synthetic checks. No platform cases or official scores."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"scripts"))
from audit import emit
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
