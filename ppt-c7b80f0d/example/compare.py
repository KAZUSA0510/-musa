"""Paired fault-injection test. Run each engine in a separate Python process."""
import argparse, json, os, sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
ap=argparse.ArgumentParser()
ap.add_argument('--engine',type=Path,default=HERE.parent,help='Skill root containing scripts/evidence.py')
ap.add_argument('--report',type=Path)
args=ap.parse_args()
sys.path.insert(0,str(args.engine.resolve()/'scripts'))
from evidence import bindings, assess, load
from deck import sha

def probe(change):
    plan=load('plan.json')
    if change=='swap references':
        table=plan['pages'][1]['items'][1]['table']
        table[1][1],table[2][1]=table[2][1],table[1][1]
    if change=='wrong excerpt value':plan['bindings']['prior']['value']='24'
    if change=='reverse calculation':plan['bindings']['saving']['args'].reverse()
    if change=='change unit in source':plan['bindings']['current']['unit']='ms'
    if change=='valid reordered rows':plan['pages'][1]['items'][1]['table'][1:]=plan['pages'][1]['items'][1]['table'][1:][::-1]
    bindings(plan,{})
    p=plan['pages'][1];t=p['items'][1]['table']
    if change=='swap values':t[1][1],t[2][1]=t[2][1],t[1][1]
    if change=='swap labels':t[1][0],t[2][0]=t[2][0],t[1][0]
    if change=='wrong unit':t[0][1]='Time (ms)'
    if change=='unsupported number':t[2][1]='42'
    if change=='swap spoken values':p['notes']=p['notes'].replace('30 seconds','XX seconds').replace('24 seconds','30 seconds').replace('XX seconds','24 seconds')
    if change=='wrong slide claim':p['claim']=p['claim'].replace('6 s','24 s')
    if change=='slide count':plan['expected_count']=3
    if change=='too long':p['seconds']=90
    r=assess(plan)
    return r['flags']+[f for page in r['pages'] for f in page['flags']]

cases=['valid','valid reordered rows','swap references','wrong excerpt value','reverse calculation','change unit in source',
       'swap values','swap labels','wrong unit','unsupported number','swap spoken values','wrong slide claim','slide count','too long']
cwd=Path.cwd()
os.chdir(HERE)
try:
    results=[]
    for case in cases:
        try:flags=probe(case)
        except ValueError as ex:flags=[str(ex)]
        expected=not case.startswith('valid')
        results.append(dict(test=case,should_flag=expected,flagged=bool(flags),correct=bool(flags)==expected,details=flags))
    summary=dict(input_sha256=sha(Path('plan.json').read_bytes()),tests=results,
                 detected=sum(r['flagged'] for r in results if r['should_flag']),faults=sum(r['should_flag'] for r in results),
                 false_alarms=sum(r['flagged'] for r in results if not r['should_flag']),controls=sum(not r['should_flag'] for r in results))
finally:os.chdir(cwd)
print({k:v for k,v in summary.items() if k!='tests'})
print('unexpected:',[r['test'] for r in results if not r['correct']])
if args.report:args.report.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
if any(not r['correct'] for r in results):sys.exit(1)
