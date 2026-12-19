"""Run in a new version directory. Persist partial, auditable outputs between stages."""
from pathlib import Path
from deck import load,save,build,inventory,package,sha
from edit import edit
from evidence import prepare
from review import run as review
from verify import verify
from fidelity import compare as fidelity
import argparse,sys,time,datetime,platform

def digest(path):return sha(Path(path).read_bytes())
def page_diff(plan,out,version):
    current=inventory(package(out))['slides']
    base=plan.get('start')
    old=inventory(package(base))['slides'] if base else []
    mapped=set(); rows=[]; reverse={};warnings=[]
    def page_data(s):
        return {k:s[k] for k in ['path','text','notes','shapes','hidden']}
    for i,(p,s) in enumerate(zip(plan['pages'],current),1):
        ids=p.get('from_pages',[i] if plan.get('edits') else [])
        if any(n<1 or n>len(old) for n in ids):raise ValueError('invalid from_pages for slide '+str(i))
        mapped.update(ids)
        prior=[page_data(old[n-1]) for n in ids]
        for e in p.get('evidence',[]):
            loc=str(e.get('source'))+' | '+str(e.get('page',''))+' | '+str(e.get('locator'))
            reverse.setdefault(loc,[]).append(i)
        reason=p.get('change','')
        if not reason and plan.get('edits'):reason=[e['reason'] for e in plan['edits'] if e['page']==i]
        if base and not reason and (len(ids)!=1 or prior[0]!=page_data(s)):warnings.append('explain change on slide '+str(i))
        rows.append(dict(page=i,role=p.get('role'),from_pages=ids,change=reason,expected_claim=p.get('claim'),
                         before=prior,after=page_data(s),evidence=p.get('evidence',[]),uncertainty=p.get('uncertainty')))
    removed=[]
    for n in range(1,len(old)+1):
        if n not in mapped:
            reason=plan.get('removed',{}).get(str(n))
            if not reason:warnings.append('unmapped original slide '+str(n))
            removed.append(dict(original=n,reason=reason,before=page_data(old[n-1])))
    if len(plan['pages'])!=len(current):warnings.append('page count differs from plan')
    return dict(version=version,case_id=plan.get('case_id'),start=base,start_sha256=digest(base) if base else None,
                deck_sha256=digest(out),pages=rows,reverse_index=reverse,removed=removed,warnings=warnings)

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('plan',type=Path);cli.add_argument('deck',type=Path)
    cli.add_argument('--build-only',action='store_true',help='stop before rendering')
    cli.add_argument('--strict',action='store_true',help='stop before build on evidence warnings and return 3 for pending reviews')
    cli.add_argument('--pdf',type=Path,help='audit an already built deck against this independently exported PDF')
    args=cli.parse_args()
    out=args.deck.resolve()
    if out.suffix.lower()!='.pptx':cli.error('choose an output .pptx')
    out.parent.mkdir(parents=True,exist_ok=True)
    ev=out.with_suffix('.evidence.json')
    path=out.with_suffix('.run.json')
    if args.pdf:
        if not out.is_file() or not path.exists():cli.error('first run with --build-only')
        log=load(path)
        if any(log[k]!=digest(v) for k,v in [('pptx_sha256',out),('plan_sha256',args.plan),('evidence_sha256',ev)]):
            cli.error('files have changed since build, create a fresh version')
    else:
        if out.exists() or path.exists() or ev.exists():cli.error('preserve existing outputs, use a new directory/version')
        log=dict(version=out.stem,started_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 python=platform.python_version(),plan_sha256=digest(args.plan),
                 scripts={p.name:digest(p) for p in sorted(Path(__file__).parent.glob('*.py'))},stages=[])
    start=time.monotonic()
    def stage(name,**msg):
        log['stages'].append(dict(stage=name,seconds=round(time.monotonic()-start,3),**msg))
        save(path,log)
    try:
        log['status']='partial'
        stage('begin',args=sys.argv)
        if not args.pdf:
            prepare(load(args.plan),ev)
            plan=load(ev)
            check=load(ev.with_suffix('.check.json'))
            log['evidence_warnings']=check['flags']+[f"p{p['page']} {flag}" for p in check['pages'] for flag in p['flags']]
            stage('evidence',flags=log['evidence_warnings'],flagged_pages=[p['page'] for p in check['pages'] if p['flags']])
            for row in check['outline']['sequence']:
                print(row['page'],row['seconds'],'s',row['title'] or row['claim'],row['hints'])
            if args.strict and (check['flags'] or any(p['flags'] for p in check['pages'])):
                print('Stopped before build. Inspect flags in',ev.with_suffix('.check.json'))
                raise SystemExit(3)
            log['evidence_sha256']=digest(ev)
            if plan.get('edits'):
                edit(plan,out)
            else:
                layout=build(plan,out);save(out.with_suffix('.layout.json'),layout)
                for row in layout['pages']:
                    if row['hints']:print('layout hints',row['page'],row['hints'])
            log['pptx_sha256']=digest(out)
            stage('saved editable deck')
            data=package(out)
            integrity=verify(data,plan)
            from evidence import assess
            if not integrity['flags']:
                measured=assess(plan,inventory(data)['slides'])
                for row,test in zip(integrity['pages'],measured['pages']):
                    row['flags'].extend(test['flags'])
            save(out.with_suffix('.verify.json'),integrity)
            alerts=integrity['flags']+[f"p{r['page']} {v}" for r in integrity['pages'] for v in r['flags']]
            preservation=fidelity(plan,out,data)
            save(out.with_suffix('.fidelity.json'),preservation)
            alerts.extend(preservation['flags'])
            log['readback_warnings']=alerts
            if alerts:print('verify:',alerts)
            stage('read back',flags=alerts)
            delta=page_diff(plan,out,out.stem)
            save(out.with_suffix('.changes.json'),delta)
            log['mapping_warnings']=delta['warnings']
            stage('changes',warnings=delta['warnings'])
            if delta['warnings']:print('mapping:',delta['warnings'])
            if args.strict and (alerts or delta['warnings']):raise SystemExit(3)
        if args.build_only:
            stage('awaiting export');return
        try:review(argparse.Namespace(deck=out,pdf=args.pdf,plan=ev))
        finally:
            report_path=out.with_suffix('.review.json')
            if report_path.exists():
                report=load(report_path)
                if report.get('pptx_sha256')==log.get('pptx_sha256'):
                    log['status']=report['status']
                    if log['status']=='automated_checks_passed' and any(log.get(k) for k in ('evidence_warnings','readback_warnings','mapping_warnings')):
                        log['status']='review'
                    log['pdf_sha256']=report.get('pdf_sha256')
                    stage('render audit',report=report_path.name,flags=report.get('flags'),
                          flagged_pages=[p['page'] for p in report.get('pages',[]) if p['flags']])
        if args.strict and log['status']!='automated_checks_passed':raise SystemExit(3)
    except SystemExit as ex:
        log['status']='review' if ex.code==3 else 'partial'
        stage('stopped',reason=repr(ex));raise
    except BaseException as ex:
        log['status']='partial';stage('stopped',reason=repr(ex));raise
if __name__=='__main__':main()
