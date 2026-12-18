"""Guarded patching of existing native PPTX text. Keep unedited XML bytes intact."""
from deck import *
from xml.parsers import expat
from xml.sax.saxutils import escape
import argparse

def spans(blob):
    parser=expat.ParserCreate(namespace_separator='|')
    spans=[]
    def start(k,attrs):
        if k==NS['a']+'|t':
            a=blob.index(b'>',parser.CurrentByteIndex)+1
            spans.append([a,a if blob[a-2:a]==b'/>' else None])
    def end(k):
        if k==NS['a']+'|t' and spans[-1][1] is None:spans[-1][1]=parser.CurrentByteIndex
    parser.StartElementHandler=start
    parser.EndElementHandler=end
    parser.Parse(blob,True)
    return spans

def replace(blob,op):
    """Replace one exact phrase within a single paragraph, even across runs."""
    before,after=op['old'],op['new']
    if not before or before==after or any(c in before+after for c in '\r\n'):
        raise ValueError('use a nonempty exact fragment, one paragraph, changed text')
    if not op.get('reason'):raise ValueError('supply a reason for this edit')
    page=parse(blob)
    indices={node:i for i,node in enumerate(page.iter(q('a:t')))}
    candidates=[]
    for shape in page.findall('p:cSld/p:spTree/*',NS):
        nv=shape.find('./*/p:cNvPr',NS)
        if nv is None or ('id' in op and str(op['id'])!=nv.get('id')):continue
        for para in shape.iter(q('a:p')):
            # Exclude generated fields and never span line breaks.
            chunks=[[]]
            for run in para:
                if run.tag==q('a:r') and run.find(q('a:t')) is not None:chunks[-1].append(run.find(q('a:t')))
                elif run.tag in (q('a:br'),q('a:fld')):chunks.append([])
            for nodes in chunks:
                s=''.join(n.text or '' for n in nodes)
                for m in re.finditer('(?='+re.escape(before)+')',s):
                    candidates.append((nodes,m.start(),nv.get('id')))
    if len(candidates)!=1:raise ValueError(f'exact matches={len(candidates)} on page {op["page"]}, specify unique old text and shape id')
    nodes,first,ident=candidates[0];last=first+len(before)
    pos=0;edits=[];loc=spans(blob)
    if len(loc)!=len(indices):raise ValueError('unsupported XML encoding')
    for node in nodes:
        s=node.text or '';end=pos+len(s)
        if pos<last and end>first and s:
            val=s[:max(first-pos,0)]+(after if pos<=first else '')+s[max(0,last-pos):]
            a,b=loc[indices[node]]
            edits.append((a,b,escape(val).encode('utf8')))
        pos=end
    for a,b,val in reversed(edits):blob=blob[:a]+val+blob[b:]
    parse(blob)
    return blob,dict(op,shape_id=ident,touched_runs=len(edits))

def edit(plan,out):
    start=Path(plan['start']);d=package(start);info=inventory(d)
    if out.resolve()==start.resolve():raise ValueError('keep the original file')
    if plan.get('start_sha256',sha(start.read_bytes()))!=sha(start.read_bytes()):raise ValueError('wrong base version')
    if not plan.get('edits'):raise ValueError('empty edits')
    if any(f.startswith('_xmlsignatures/') for f in d):raise ValueError('signed deck, obtain an unsigned copy')
    original={f:sha(b) for f,b in d.items()}; log=[]; touched=set()
    for op in plan['edits']:
        n=op['page']
        if not 1<=n<=len(info['slides']):raise ValueError('unknown page')
        s=info['slides'][n-1]; part=s['path']
        if op.get('part','slide')=='notes':
            part=next((t for t in s['links'].values() if '/notesSlides/' in t),None)
            if not part:raise ValueError('no existing notes page')
        elif op.get('part','slide')!='slide':raise ValueError('part must be slide or notes')
        d[part],entry=replace(d[part],op);touched.add(part);log.append(dict(entry,xml=part))
    out.parent.mkdir(parents=True,exist_ok=True)
    temp=out.with_suffix('.tmp')
    with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
        for f,b in d.items():z.writestr(f,b)
    final=package(temp)
    assert set(final)==set(original)
    changed={f for f,b in final.items() if sha(b)!=original[f]}
    assert changed==touched,'some edits cancelled each other or an unrelated part changed'
    after=inventory(final);assert len(info['slides'])==len(after['slides'])
    temp.replace(out)
    report=dict(start=str(start),start_sha256=sha(start.read_bytes()),pptx_sha256=sha(out.read_bytes()),
                operations=log,changed=sorted(changed),unchanged_parts=len(d)-len(changed),
                pages=[dict(page=i,before=a['text'],after=b['text'],notes_before=a['notes'],notes_after=b['notes'],
                            edits=[op for op in log if op['page']==i]) for i,(a,b) in enumerate(zip(info['slides'],after['slides']),1)])
    save(out.with_suffix('.diff.json'),report)
    print('changed',report['changed'],'unchanged parts',report['unchanged_parts'])

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('changes');a.add_argument('output',type=Path)
    x=a.parse_args();edit(load(x.changes),x.output)
