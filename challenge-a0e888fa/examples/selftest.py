"""Local synthetic checks. No platform cases or official scores."""
import csv
import json
import shutil
import subprocess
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

    def test_missing_lexemes_keep_their_meaning(self):
        rows=self.run_case("rid,table,arm,day,measure,reading,unit\n"
              "1,T,A,1,load,-999,mg/L\n2,T,A,1,load,−999.00,mg/L\n"
              "3,T,A,2,load,ND,mg/L\n4,T,A,2,load, ND ,mg/L\n"
              "5,T,A,3,load,ND,mg/L\n6,T,A,3,load,-999,mg/L\n"
              "7,T,A,4,load, ND ,X\n8,T,A,4,load,ND,X\n")
        self.assertEqual([r["disposition"] for r in rows],["keep","superseded"]*2+["hold"]*4)
        self.assertFalse(any(r["clean_value"] for r in rows))
        self.assertEqual(rows[1]["raw_value"],"−999.00")

    def test_reversible_bytes_without_imputation(self):
        text=("rid,table,arm,day,measure,reading,unit\n"
              "01,T,A,1,load,250,Âµg/L\n02,T,A,2,load,âˆ’999.0,mg/L\n"
              "03,T,A,3,load,250,Âµg/mL\n04,T,A,4,load,−999.0,mg/L\n"
              "05,T,A,5,load,1e999999999999999999999,mg/L\n"
              "06,T,A,6,load,1.5×10^{−2},mg/L\n")
        plain=self.run_case(text,out="strict")
        self.assertEqual([r["state"] for r in plain],["review","invalid","review","missing","invalid","valid"])
        self.m["repair_encoding"]=["cp1252"]
        rows=self.run_case(text)
        self.assertEqual([r["state"] for r in rows],["valid","missing","review","missing","invalid","valid"])
        self.assertEqual([r["clean_value"] for r in rows],["0.250","","","","","0.015"])
        self.assertIn("decode_unit_cp1252",rows[0]["actions"])
        self.assertIn("decode_value_cp1252",rows[1]["actions"])
        self.assertNotIn("decode_unit",rows[2]["actions"])
        self.assertEqual((rows[1]["raw_value"],rows[1]["reason"]),("âˆ’999.0","sentinel"))

    def test_combined_contract_and_required_files(self):
        case,res=self.root/"case.json",self.root/"result.json"
        form=dict(properties={"n":{"type":"integer"},"x":{"type":"array","uniqueItems":True}},
                  required_fields=["n","x"],required_files=["export.csv"])
        case.write_text(json.dumps(dict(case_id="A",output_contract=form)),encoding="utf8")
        for obj,issue in [({"x":[]},"missing"),({"x":[0,0],"n":0},"duplicate"),({"x":[0,False],"n":0},"absent")]:
            res.write_text(json.dumps(dict(case_id="A",**obj)),encoding="utf8")
            with self.assertRaisesRegex(ValueError,issue):
                contract(case,res)
        (self.root/"export.csv").write_bytes(b"rid,v\n1,0\n")
        self.assertEqual(contract(case,res)["manual_review"],[])
        case.write_text(json.dumps(dict(case_id="A",output_contract=[
            {"name":"n","type":"integer"},{"name":"note","required":False}])),encoding="utf8")
        self.assertEqual(contract(case,res)["omitted_optional"],["$/note"])

    def test_final_denominators(self):
        from delivery import table_rates
        rows=[dict(m="A",state="missing"),dict(m="A",state="valid"),dict(m="B",state="valid")]
        tests={"/percent":{"of":{"m":"A"},"where":{"state":"missing"},"scale":100},
               "/empty":{"of":{"m":"C"},"where":{"state":"missing"}}}
        res=dict(percent=50,empty=None)
        self.assertEqual(table_rates(rows,["m","state"],res,tests)["/percent"]["denominator"],2)
        for bad in [dict(res,percent=33.33),dict(res,empty=0)]:
            with self.assertRaises(ValueError):
                table_rates(rows,["m","state"],bad,tests)

    def test_print_locations_and_winners(self):
        source=("rid,table,arm,day,measure,reading,unit,page\n"
                "01,T,A,0,load,0,mg/L,p1:A2\n02,T,A,0,load,0.00,µg/L,p1:A3\n"
                "03,T,B,1,load,11,mg/L,p1:B1\n")
        self.run_case(source)
        case,res,plan=[self.root/name for name in ("case.json","result.json","checks.json")]
        case.write_text('{"case_id":"demo","output_contract":["n"]}',encoding="utf-8")
        res.write_text('{"case_id":"demo","n":3}',encoding="utf-8")
        plan.write_text(json.dumps(dict(tables=[dict(file="final.csv",key=["id"],
            exact_columns=["id","ref","selected","warn"],counts={"/n":{}},
            match=dict(source="ledger.csv",map=dict(id="source_id",ref="src.page",selected="chosen_id",warn="warn")))])),encoding="utf8")
        data="id,ref,selected,warn\n01,p1:A2,01,0\n02,p1:A3,01,0\n03,p1:B1,03,1\n"
        def check(s):
            (self.root/"final.csv").write_text(s,encoding="utf8")
            return contract(case,res,plan,self.root/"audit")
        self.assertEqual(check(data)["artifacts"]["tables"]["final.csv"]["unchecked_columns"],[])
        for bad in (data.replace("A2","tmp").replace("A3","A2").replace("tmp","A3"),
                    data.replace("A3,01","A3,02"),data.replace("03,1\n","03,0\n"),
                    data.replace("id,ref","ref,id")):
            with self.assertRaises(ValueError):
                check(bad)

    def test_storage_pairs(self):
        from encoding_check import experiment
        result=experiment(3)
        self.assertEqual((result["rows"],result["protected"]),(42,21))
        self.assertEqual(result["strict"]["mismatches"],21)
        self.assertEqual(result["strict"]["protected_errors"],0)
        self.assertEqual(result["recovery"]["mismatches"],0)

    def test_quarantine_damaged_cell_without_reconstructing_it(self):
        raw=("rid,table,arm,day,measure,reading,unit\n"
             "01,T,A,1,load,1.5,mg/L\n02,T,B,1,load,8\ufffd7,mg/L\n"
             "03,T,C,1,load,0,mg/L\n04,T,D,1,load,4,\ufffdg/L\n")
        profile=inspect(raw.encode(),"utf8",",")
        self.assertEqual(profile["columns"][5]["inspect"][0][-1],["replacement_character"])
        with self.assertRaisesRegex(ValueError,"U\\+FFFD"):
            self.run_case(raw)
        self.cfg["quarantine_replacement"]=True
        rows=self.run_case(raw)
        self.assertEqual([r["clean_value"] for r in rows],["1.5","","0",""])
        self.assertEqual([r["state"] for r in rows],["valid","review","valid","review"])
        self.assertEqual(rows[1]["raw_value"],"8\ufffd7")
        self.assertEqual((self.root/"audit"/"source.csv").read_bytes(),raw.encode())
        with self.assertRaisesRegex(ValueError,"identity or context"):
            self.run_case(raw.replace(",T,B,",",T,B\ufffd,"),out="bad_key")
        with self.assertRaises(UnicodeDecodeError):
            inspect(raw.encode()+b"\xff","utf8",",")

    def test_full_portable_delivery(self):
        project=self.root/"job"
        src=self.root/"input files"
        out=self.root/"output"
        src.mkdir()
        for name in ("case.json","dictionary.csv","units.csv","table.csv"):
            shutil.copyfile(HERE/name,src/name)
        def execute(*cmd,ok=True):
            r=subprocess.run([sys.executable,"-B","-X","utf8",*map(str,cmd)],cwd=self.root,
                             capture_output=True,encoding="utf8")
            self.assertEqual(r.returncode==0,ok,r.stderr)
            return r
        execute(HERE.parent/"scripts/pipeline.py","init",src,project)
        shutil.copyfile(HERE/"adapter.py",project/"rerun.py")
        execute(project/"rerun.py",src,out)
        res=json.loads((out/"result.json").read_bytes())
        self.assertEqual((res["retained"],res["usable"],res["missing_rate"]),(12,5,0.25))
        meta=json.loads((out/"evidence/run.json").read_bytes())
        self.assertEqual(meta["validation"]["manual_review"],[])
        self.assertEqual(meta["validation"]["artifacts"]["tables"]["selected.csv"]["matched"],12)
        isolated=self.root/"new driver"
        shutil.copytree(out/"scripts",isolated/"scripts")
        shutil.copyfile(out/"rerun.py",isolated/"rerun.py")
        replay=self.root/"again"
        execute(isolated/"rerun.py",src,replay)
        def snapshot(root):
            return {p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}
        self.assertEqual(snapshot(out),snapshot(replay))
        original=snapshot(out)
        execute(isolated/"rerun.py",src,out,ok=False)
        self.assertEqual(original,snapshot(out))
        raw=src/"table.csv"
        raw.write_bytes(raw.read_bytes().replace(b"1.25",b"1.75"))
        execute(isolated/"rerun.py",src,self.root/"changed")
        changed=read(self.root/"changed"/"selected.csv")
        self.assertEqual(next(r["reading"] for r in changed if r["id"]=="03"),"1.75")
        u=src/"units.csv"
        u.write_bytes(u.read_bytes()+b"load,mg/L,mg/L,10,0,,10\n")
        execute(isolated/"rerun.py",src,self.root/"ambiguous",ok=False)
        self.assertFalse(any((self.root/"ambiguous").iterdir()))


if __name__=="__main__":
    unittest.main(verbosity=2)
