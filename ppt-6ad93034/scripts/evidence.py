"""Prepare a checked plan and compare rendered claims with their stated sources."""
from decimal import Decimal, ROUND_HALF_UP
import csv, operator, argparse, re
from review import readpages,norm
from deck import *

def source_pages(src):
    ext=src.suffix.lower()
    if ext=='.pdf':return readpages(src)
    if ext in ('.pptx','.potx'):return [z['text'] for z in inventory(package(src))['slides']]
    if ext=='.docx':
        return ['\n'.join(''.join(t.text or '' for t in p.iter() if t.tag.endswith('}t')) for p in parse(package(src)['word/document.xml']).iter() if p.tag.endswith('}p'))]
    if ext=='.xlsx':
        import openpyxl
        book=openpyxl.load_workbook(src,read_only=True,data_only=True)
        try:return [s.title+'\n'+'\n'.join('\t'.join('' if v is None else str(v) for v in row) for row in s.values) for s in book.worksheets]
        finally:book.close()
    return [src.read_text(encoding='utf-8-sig')]

def reference(e,cache):
    src=Path(e['source'])
    if src not in cache:cache[src]=source_pages(src)
    n=e.get('page',1)
    if not isinstance(n,int) or not 1<=n<=len(cache[src]):raise ValueError('page out of range '+str(n))
    if src.suffix.lower() in ('.pdf','.pptx','.potx','.xlsx') and 'page' not in e:raise ValueError('physical page or sheet number required')
    return cache[src][n-1]

# Match claimed tokens as individual numbers. Keep precision, sign and percentages.
def nums(text):
    s=unicodedata.normalize('NFKC',str(text)).replace('−','-').replace('–','~')
    s=re.sub(r'(?<=\d),(?=\d{3}\b)','',s)
    pat=r'(?<![\d.])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?(?:[ \t]*%)?'
    return {re.sub(r'\s+','',v) for v in re.findall(pat,s)}

def exact_phrase(fragment,body):
    a=unicodedata.normalize('NFKC',str(fragment)).casefold().strip()
    b=unicodedata.normalize('NFKC',str(body)).casefold()
    if not a:return False
    if not nums(a):return norm(a) in norm(b)
    if not nums(a)<=nums(b):return False
    if a[0].isdigit() or a[-1].isdigit():
        compact=re.sub(r'\s+',' ',b)
        part=re.escape(re.sub(r'\s+',' ',a))
        if a[0].isdigit():part=r'(?<![\d.−+-])'+part
        if a[-1].isdigit():part+=r'(?!\d|\.\d)'
        return bool(re.search(part,compact))
    return norm(a) in norm(b)

def bindings(plan,cache):
    """Link repeated values to a checked quote or table cell. No expression evaluation."""
    values={};log={}
    for name,rule in plan.get('bindings',{}).items():
        if not re.fullmatch(r'[A-Za-z_]\w*',name):raise ValueError('binding key '+name)
        if 'op' in rule:
            a,b=[Decimal(values[k]) for k in rule['args']]
            op=rule['op']
            if op=='pct_change':v=(b-a)*100/a
            else:v={'+':operator.add,'-':operator.sub,'*':operator.mul,'/':operator.truediv}[op](a,b)
            if 'places' in rule:v=v.quantize(Decimal(1).scaleb(-rule['places']),rounding=ROUND_HALF_UP)
            val=format(v,'f')
        else:
            raw=reference(rule,cache)
            if not rule.get('locator'):raise ValueError('provide locator for '+name)
            if 'cell' in rule:
                row,col=rule['cell']
                if min(row,col)<1:raise ValueError('one-based cell')
                grid=list(csv.reader(raw.splitlines(),delimiter=rule.get('delimiter',',')))
                val=grid[row-1][col-1].strip()
                if not val:raise ValueError('empty cell '+name)
                if 'value' in rule and val!=str(rule['value']):raise ValueError('cell mismatch '+name)
            else:
                quote=rule['quote'];val=str(rule['value'])
                if not quote or not exact_phrase(quote,raw) or not exact_phrase(val,quote):
                    raise ValueError('unverified literal '+name+' at '+rule['locator'])
        values[name]=val
        log[name]=dict(rule,resolved=val)
        if 'source' in rule:log[name]['sha256']=sha(Path(rule['source']).read_bytes())
    def expand(x):
        if isinstance(x,str):return re.sub(r'\{\{([A-Za-z_]\w*)\}\}',lambda m:values[m[1]],x)
        if isinstance(x,list):return [expand(v) for v in x]
        if isinstance(x,dict):return {k:expand(v) for k,v in x.items()}
        return x
    for p in plan['pages']:
        direct=list(dict.fromkeys(re.findall(r'\{\{([A-Za-z_]\w*)\}\}',json.dumps(p,ensure_ascii=False))))
        p.update(expand(p))
        for key in direct:
            for arg in log[key].get('args',[]):
                if arg not in direct:direct.append(arg)
        if direct:p['bound_values']={k:log[k] for k in direct}
        for key in direct:
            if 'source' in log[key] and not any(e.get('source')==log[key]['source'] and e.get('locator')==log[key]['locator'] and e.get('page')==log[key].get('page') for e in p.setdefault('evidence',[])):
                p['evidence'].append(log[key])
    return log

def assess(plan,slides=None,cache=None):
    if cache is None:cache={}
    records=[];flags=[];total=0
    if plan.get('expected_count',len(plan['pages']))!=len(plan['pages']):flags.append('planned slide count')
    if slides is not None and len(slides)!=len(plan['pages']):flags.append('actual slide count')
    for i,p in enumerate(plan['pages'],1):
        issues=[];supported=set();details=[]
        for k in ['claim','notes','evidence','seconds']:
            if not p.get(k):issues.append('missing '+k)
        total+=p.get('seconds',0)
        for e in p.get('evidence',[]):
            entry=dict(e);details.append(entry)
            if not e.get('locator'):issues.append('missing locator')
            try:
                raw=reference(e,cache)
                entry['sha256']=sha(Path(e['source']).read_bytes())
                if e.get('quote'):
                    entry['quote_found']=exact_phrase(e['quote'],raw)
                    if not entry['quote_found']:issues.append('quote mismatch '+str(e.get('locator')))
                    else:supported.update(nums(e['quote']))
                elif 'cell' not in e:
                    entry['manual_check']='inspect cited region, units and panel'
            except Exception as ex:issues.append('source '+str(ex))
        for key,ref in p.get('bound_values',{}).items():
            if 'source' in ref and (not Path(ref['source']).is_file() or sha(Path(ref['source']).read_bytes())!=ref.get('sha256')):
                issues.append('source changed after binding '+key)
            else:supported.update(nums(ref['resolved']))
        if slides is not None and i<=len(slides):
            s=slides[i-1];visible='\n'.join(x['text'] for x in s['shapes'] if x.get('type') not in ('sldNum','dt','ftr'))
        else:
            visible='\n'.join(str(x.get('text',''))+'\n'+'\n'.join(str(v) for row in x.get('table',[]) for v in row) for x in p.get('items',[]) if x.get('role') not in ('folio','footer'))
        seen=nums(visible+'\n'+p.get('claim','')+'\n'+p.get('notes',''))
        unmatched=sorted(seen-supported)
        if unmatched:issues.append('trace or explain numbers '+', '.join(unmatched))
        records.append(dict(page=i,role=p.get('role'),claim=p.get('claim'),seconds=p.get('seconds'),evidence=details,
                       bindings=p.get('bound_values',{}),numeric_tokens=sorted(seen),unmatched=unmatched,flags=issues))
    if total>plan.get('seconds',total):flags.append('overtime')
    return dict(flags=flags,pages=records,seconds=total,requires_human_judgment='Check meaning, figure labels, units, sign, population, conditions, precision and uncertainty.')

def prepare(plan,out):
    cache={};bindings(plan,cache)
    report=assess(plan,cache=cache)
    save(out,plan);save(out.with_suffix('.check.json'),report)
    print('total seconds',report['seconds'],'flags',report['flags'],[(r['page'],r['flags']) for r in report['pages'] if r['flags']])
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('input',type=Path);ap.add_argument('output',type=Path)
    a=ap.parse_args()
    if a.input.resolve()==a.output.resolve():raise ValueError('retain the unexpanded plan')
    prepare(load(a.input),a.output)
