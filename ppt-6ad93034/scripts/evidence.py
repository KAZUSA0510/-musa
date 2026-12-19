"""Prepare a checked plan and compare rendered claims with their stated sources."""
from decimal import Decimal, ROUND_HALF_UP
import csv, io, operator, argparse, re
from review import readpages,norm
from deck import *
from checks import source_context,compatible,check_comparison,bind_positions,positions,outline,actual_objects

def source_pages(src):
    ext=src.suffix.lower()
    if ext=='.pdf':return readpages(src)
    if ext in ('.pptx','.potx'):return [z['text'] for z in inventory(package(src))['slides']]
    if ext=='.docx':
        return ['\n'.join(''.join(t.text or '' for t in p.iter() if t.tag.endswith('}t')) for p in parse(package(src)['word/document.xml']).iter() if p.tag.endswith('}p'))]
    if ext=='.xlsx':
        import openpyxl
        book=openpyxl.load_workbook(src,read_only=True,data_only=True)
        # Rows and columns must keep their Excel coordinates, including blank rows.
        try:
            sheets=[]
            for sheet in book.worksheets:
                buf=io.StringIO(newline='')
                csv.writer(buf,delimiter='\t').writerows(sheet.values)
                sheets.append(buf.getvalue())
            return sheets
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
    values={};log={};hashes={}
    for name,rule in plan.get('bindings',{}).items():
        grid=None
        if not re.fullmatch(r'[A-Za-z_]\w*',name):raise ValueError('binding key '+name)
        if 'op' in rule:
            a,b=[Decimal(values[k]) for k in rule['args']]
            op=rule['op']
            if not (a.is_finite() and b.is_finite()):raise ValueError('non-finite operand '+name)
            if op in ('+','-','pct_change'):
                x,y=[log[k] for k in rule['args']]
                compatible(x,y)
                unit='%' if op=='pct_change' else (x.get('unit') or y.get('unit'))
                if unit and rule.get('unit',unit)!=unit:raise ValueError('derived unit mismatch '+name)
                if unit:rule=dict(rule,unit=unit)
            if (op=='/' and b==0) or (op=='pct_change' and a==0):raise ValueError('zero denominator '+name)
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
                ext=Path(rule['source']).suffix.lower()
                sep='\t' if ext=='.xlsx' else rule.get('delimiter','\t' if ext=='.tsv' else ',')
                grid=list(csv.reader(io.StringIO(raw),delimiter=sep))
                if row>len(grid) or col>len(grid[row-1]):raise ValueError('cell out of range '+name)
                val=grid[row-1][col-1].strip()
                if not val:raise ValueError('empty cell '+name)
                if 'value' in rule and val!=str(rule['value']):raise ValueError('cell mismatch '+name)
            else:
                quote=rule['quote'];val=str(rule['value'])
                if not quote or not exact_phrase(quote,raw) or not exact_phrase(val,quote):
                    raise ValueError('unverified literal '+name+' at '+rule['locator'])
        values[name]=val
        log[name]=dict(rule,resolved=val)
        if 'source' in rule:
            log[name]['context']=source_context(name,rule,val,grid)
            path=Path(rule['source'])
            if path not in hashes:hashes[path]=sha(path.read_bytes())
            log[name]['sha256']=hashes[path]
    def expand(x):
        if isinstance(x,str):return re.sub(r'\{\{([A-Za-z_]\w*)\}\}',lambda m:values[m[1]],x)
        if isinstance(x,list):return [expand(v) for v in x]
        if isinstance(x,dict):return {k:expand(v) for k,v in x.items()}
        return x
    if plan.get('edits'):plan['edits']=expand(plan['edits'])
    for p in plan['pages']:
        if 'binding_targets' in p:
            raise ValueError('use the unexpanded input plan, not the evidence export')
        direct=list(dict.fromkeys(re.findall(r'\{\{([A-Za-z_]\w*)\}\}',json.dumps(p,ensure_ascii=False))))
        expanded=expand(p)
        targets=bind_positions(p,expanded)
        p.update(expanded)
        if targets:p['binding_targets']=targets
        for name in check_comparison(p,log) or []:
            if name not in direct:direct.append(name)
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
    records=[];flags=[];total=0;hashes={}
    if plan.get('expected_count',len(plan['pages']))!=len(plan['pages']):flags.append('planned slide count')
    if slides is not None and len(slides)!=len(plan['pages']):flags.append('actual slide count')
    for i,p in enumerate(plan['pages'],1):
        issues=positions(p);supported=set();details=[]
        for op in plan.get('edits',[]):
            if op['page']!=i or op.get('part','slide')!='slide':continue
            if not (nums(op['old']) or nums(op['new'])):continue
            expected=[item for item in p.get('items',[]) if 'id' in item and
                      str(item['id'])==str(op.get('id')) and ('text' in item or 'table' in item)]
            if len(expected)!=1:
                issues.append('numeric edit needs object id and expected text or table in items: '+str(op.get('id')))
        for k in ['claim','notes','evidence','seconds']:
            if not p.get(k):issues.append('missing '+k)
        total+=p.get('seconds',0)
        for e in p.get('evidence',[]):
            entry=dict(e);details.append(entry)
            if not e.get('locator'):issues.append('missing locator')
            try:
                raw=reference(e,cache)
                path=Path(e['source'])
                if path not in hashes:hashes[path]=sha(path.read_bytes())
                entry['sha256']=hashes[path]
                if e.get('quote'):
                    entry['quote_found']=exact_phrase(e['quote'],raw)
                    if not entry['quote_found']:issues.append('quote mismatch '+str(e.get('locator')))
                    else:supported.update(nums(e['quote']))
                elif 'cell' not in e:
                    entry['manual_check']='inspect cited region, units and panel'
            except Exception as ex:issues.append('source '+str(ex))
        for key,ref in p.get('bound_values',{}).items():
            if 'source' in ref and hashes.get(Path(ref['source']))!=ref.get('sha256'):
                issues.append('source changed after binding '+key)
            else:
                supported.update(nums(ref['resolved']))
                if ref.get('unit')=='%':supported.update(nums(str(ref['resolved']).rstrip('%')+'%'))
        if slides is not None and i<=len(slides):
            issues.extend(actual_objects(p,slides[i-1]))
            s=slides[i-1];visible='\n'.join(x['text'] for x in s['shapes'] if x.get('type') not in ('sldNum','dt','ftr'))
        else:
            visible='\n'.join(str(x.get('text',''))+'\n'+'\n'.join(str(v) for row in x.get('table',[]) for v in row) for x in p.get('items',[]) if x.get('role') not in ('folio','footer'))
        seen=nums(visible+'\n'+p.get('claim','')+'\n'+p.get('notes',''))
        unmatched=sorted(seen-supported)
        if unmatched:issues.append('trace or explain numbers '+', '.join(unmatched))
        records.append(dict(page=i,role=p.get('role'),claim=p.get('claim'),seconds=p.get('seconds'),evidence=details,
                       bindings=p.get('bound_values',{}),numeric_tokens=sorted(seen),unmatched=unmatched,flags=issues))
    if total>plan.get('seconds',total):flags.append('overtime')
    return dict(flags=flags,pages=records,seconds=total,outline=outline(plan),requires_human_judgment='Check meaning, figure labels, units, sign, population, conditions, precision and uncertainty.')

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
