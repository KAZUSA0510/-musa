"""Render, re-open and compare delivered files. Flags are review requests, never scores."""
from deck import *
import argparse,subprocess as sp,shutil,platform,time,tempfile
from collections import defaultdict
try:
    import pymupdf as pdf
except ImportError:
    try: import fitz as pdf
    except ImportError: pdf=None

def norm(s): return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(s))).casefold()
def cmd(args,timeout=25):
    return sp.run([str(x) for x in args],stdout=sp.PIPE,stderr=sp.PIPE,encoding='utf8',errors='replace',timeout=timeout,check=True).stdout.strip()
def render(ppt):
    office=shutil.which('libreoffice') or shutil.which('soffice')
    if not office: raise RuntimeError('Office renderer unavailable. Supply independently exported PDF via --pdf.')
    with tempfile.TemporaryDirectory() as prof:
        folder=Path(prof).resolve()
        log=cmd([office,'-env:UserInstallation='+(folder/'profile').as_uri(),'--headless','--convert-to','pdf:impress_pdf_Export','--outdir',folder,ppt],150)
        temp=folder/(ppt.stem+'.pdf')
        if not temp.exists(): raise RuntimeError('PDF export missing: '+log)
        shutil.copyfile(temp,ppt.with_suffix('.pdf'))
    return dict(engine=cmd([office,'--version']),log=log)
def readpages(path):
    if pdf:
        with pdf.open(path) as d: return [p.get_text() for p in d]
    raw=sp.run(['pdftotext','-layout',str(path),'-'],stdout=sp.PIPE,stderr=sp.PIPE,check=True,timeout=90)
    pages=raw.stdout.decode('utf8',errors='replace').split('\f')
    if pages and not pages[-1].strip():pages.pop()
    return pages
def extract(path,dest):
    dest.mkdir(exist_ok=True,parents=True)
    for i,body in enumerate(readpages(path),1):
        (dest/f'p{i:03}.txt').write_text(body,encoding='utf8')
        print(i,len(body),body[:60].replace('\n',' '),'OCR?' if len(body.strip())<70 else '')
def crop(path,page,coords,out):
    if not pdf: raise RuntimeError('use pdftoppm -singlefile -f N -l N -r 216 -x X -y Y -W W -H H -png instead')
    with pdf.open(path) as d:
        p=d[page-1]; box=pdf.Rect(*coords)
        if page<1 or box.is_empty or not p.rect.contains(box): raise ValueError(str(p.rect))
        words=p.get_text("words")
        cut=[w[4] for w in words if box.intersects(pdf.Rect(w[:4])) and not box.contains(pdf.Rect(w[:4]))]
        if cut: print("WARNING: clipped words",cut[:30])
        for t in ("left","right","above","below"):
            if t=="left": strip=pdf.Rect(box.x0-22,box.y0,box.x0,box.y1)
            if t=="right": strip=pdf.Rect(box.x1,box.y0,box.x1+22,box.y1)
            if t=="above": strip=pdf.Rect(box.x0,box.y0-12,box.x1,box.y0)
            if t=="below": strip=pdf.Rect(box.x0,box.y1,box.x1,box.y1+12)
            near=[w[4] for w in words if strip.intersects(pdf.Rect(w[:4]))]
            if near:print("Review outside",t,near[:25])
        p.get_pixmap(clip=box,matrix=pdf.Matrix(3,3),alpha=False).save(str(out))
        print(dict(source=str(path),page=page,clip=coords,sha256=sha(out.read_bytes())))
def inspect_pdf(f,folder):
    if not pdf:
        pages=readpages(f)
        n=int(re.search(r'Pages:\s+(\d+)',cmd(['pdfinfo',f])).group(1))
        cmd(['pdftoppm','-scale-to','1440','-png',f,folder/'page'],160)
        rows=[dict(text=pages[i] if i<len(pages) else '',fonts='see pdffonts',visual_check='manual') for i in range(n)]
        try:
            boxes=parse(cmd(['pdftotext','-bbox',f,'-'],90))
            for r,page in zip(rows,boxes.findall('.//{*}page')):
                r['size_pt']=[float(page.get(k)) for k in ('width','height')]
                r['words']=[[float(w.get(k)) for k in ('xMin','yMin','xMax','yMax')]+[w.text or ''] for w in page.findall('.//{*}word')]
        except Exception as e:
            for r in rows:r['coordinate_error']=str(e)
        return rows
    out=[]
    with pdf.open(f) as doc:
        for i,p in enumerate(doc,1):
            scale=1440/p.rect.width
            pic=p.get_pixmap(matrix=pdf.Matrix(scale,scale),alpha=False)
            pic.save(str(folder/f'page-{i:03}.png'))
            data=p.get_text('dict',flags=0)
            spans=[s for b in data['blocks'] for line in b.get('lines',[]) for s in line['spans'] if s['text'].strip()]
            rec=dict(text=p.get_text(),fonts=sorted(set(s['font'] for s in spans)),size_pt=list(p.rect)[2:],
                     min_pt=round(min((s['size'] for s in spans),default=0),1),
                     images=[list(img['bbox']) for img in p.get_image_info()],
                     edges=[s['text'][:60] for s in spans if not (p.rect+(-2,-2,2,2)).contains(pdf.Rect(s['bbox']))])
            rec['words']=[w[:5] for w in p.get_text('words')]
            out.append(rec)
    return out

def check_pdf_cells(tree,preview,issues):
    """Measure cell contents in the real PDF using the actual slide grid in points."""
    from checks import clean
    tables=[]
    for frame in tree.findall('p:cSld/p:spTree/p:graphicFrame',NS):
        table=frame.find('.//a:tbl',NS)
        if table is None:continue
        oid=frame.find('p:nvGraphicFramePr/p:cNvPr',NS).get('id')
        boxes=rect(frame)
        if not boxes or 'words' not in preview or any(k.get('gridSpan') or k.get('rowSpan') for k in table.iter(q('a:tc'))):
            issues.append('manually verify merged or unmeasured table '+oid);continue
        x0,y,w,h=[v/12700 for v in boxes]
        grid=[int(col.get('w'))/12700 for col in table.findall('a:tblGrid/a:gridCol',NS)]
        for ri,row in enumerate(table.findall('a:tr',NS),1):
            height=int(row.get('h'))/12700
            x=x0
            cells=row.findall('a:tc',NS)
            if len(cells)!=len(grid):issues.append('malformed table '+oid)
            for ci,(cell,width) in enumerate(zip(cells,grid),1):
                want=text(cell)
                got=' '.join(word for l,t,r,b,word in preview['words'] if x<=(l+r)/2<x+width and y<=(t+b)/2<y+height)
                same=clean(want)==clean(got)
                tables.append(dict(id=oid,row=ri,col=ci,expected=want,observed=got,match=same))
                if not same:issues.append(f'PDF table {oid} R{ri}C{ci} expected {want!r}, extracted {got!r}')
                x+=width
            y+=height
    return tables

def audit(ppt,plan,doc,report):
    from evidence import assess,source_pages,exact_phrase
    package_data=package(ppt); info=inventory(package_data); template=Path(plan.get('template') or plan['start']); orig=package(template)
    report.update(pptx_sha256=sha(ppt.read_bytes()),template_sha256=sha(template.read_bytes()),
                  pages=[],source_files={},flags=[],masters=info['masters'],n=len(info['slides']))
    flags=report['flags']
    from verify import verify
    structural=verify(package_data,plan,info)
    report['package']=structural
    flags.extend(structural['flags'])
    for f,b in orig.items():
        if f.startswith(('ppt/slideMasters/','ppt/slideLayouts/','ppt/theme/')) and package_data.get(f)!=b: flags.append('changed template part '+f)
    if info['size_emu']!=inventory(orig)['size_emu']: flags.append('canvas size changed')
    if len(plan['pages'])!=report['n'] or plan.get('expected_count',report['n'])!=report['n']: flags.append('page count')
    total=sum(p.get('seconds',0) for p in plan['pages']);report['talk_seconds']=total
    if 'seconds' in plan and (not total or total>plan['seconds']): flags.append('timing')
    if doc is not None and len(doc)!=report['n']: flags.append('export page count')
    checks=defaultdict(set); cache={}
    numeric=assess(plan,info['slides'],cache)
    report['evidence_check']=numeric
    flags.extend(numeric['flags'])
    match={}
    layoutfile=ppt.with_suffix('.layout.json')
    layouts=load(layoutfile) if layoutfile.exists() else {}
    if layouts and layouts['pptx_sha256']!=report['pptx_sha256']: flags.append('stale layout report');layouts={}
    if shutil.which('fc-match'):
        for style in list(plan.get('styles',{}).values())+[s for p in plan['pages'] for s in p.get('items',[])]:
            for k in ('latin','ea'):
                if style.get(k): match[style[k]]=cmd(['fc-match','-f','%{family}',style[k]])
        report['font_matches']=match
        for name,actual in match.items():
            if norm(name) not in norm(actual): flags.append('font fallback '+name+' => '+actual)
    for i,(s,p) in enumerate(zip(info['slides'],plan['pages']),1):
        issues=list(numeric['pages'][i-1]['flags']);rel=s['links'];layout=next((f for f in rel.values() if '/slideLayouts/' in f),None)
        if i<=len(structural['pages']):issues.extend(structural['pages'][i-1]['flags'])
        if s.get('hidden'):issues.append('hidden slide')
        rec=dict(page=i,layout=layout,flags=issues,claim=p.get('claim'),evidence=[],uncertainty=p.get('uncertainty'))
        report['pages'].append(rec)
        expected=info['layouts'].get(str(p.get('layout'))) if 'layout' in p else next((v for v in info['layouts'].values() if v['path']==layout),None)
        if not layout or not expected or expected['path']!=layout: issues.append('layout mismatch')
        else:
            rec['master']=expected['master']
            if rec['master'] not in relations(package_data,layout).values():issues.append('master mismatch')
        if layouts: issues.extend(layouts['pages'][i-1]['flags'])
        if not s['notes'] or not p.get('notes') or norm(p['notes']) not in norm(s['notes'][0]): issues.append('speaker notes')
        if not p.get('claim') or not p.get('evidence'): issues.append('missing claim or evidence')
        for e in p.get('evidence',[]):
            record=dict(e);rec['evidence'].append(record)
            src=Path(e['source'])
            if not src.is_file(): issues.append('missing source '+str(src)); continue
            if str(src) not in report['source_files']: report['source_files'][str(src)]=sha(src.read_bytes())
            if not e.get('locator'): issues.append('no locator')
            if not e.get('quote'):record['quote_check']='manual (figure/data)';continue
            try:
                if src not in cache:
                    cache[src]=source_pages(src)
                number=int(e.get('page',1))
                if number<1: raise ValueError('page is 1-based')
                hit=exact_phrase(e['quote'],cache[src][number-1]);record['quote_check']=hit
                if not hit: issues.append('verify quote '+e['locator'])
            except Exception as ex:
                record['quote_check']='unknown';issues.append('source read '+str(ex))
        preview=doc[i-1] if doc is not None and i<=len(doc) else None
        if preview:
            rec['export']={k:v for k,v in preview.items() if k not in ('text','words')}
            rec['export']['cells']=check_pdf_cells(parse(package_data[s['path']]),preview,issues)
            if preview.get('edges'): issues.append('text outside PDF')
            if '\ufffd' in preview['text']: issues.append('replacement glyph')
            if 'size_pt' in preview and any(abs(b/12700-a)>1.5 for a,b in zip(preview['size_pt'],info['size_emu'])): issues.append('PDF size')
        media=[sha(package_data[t]) for t in rel.values() if '/media/' in t]
        if not p.get('items') and preview:
            for fragment in s['text'].splitlines():
                if norm(fragment) not in norm(preview['text']):issues.append('PDF text '+fragment[:50])
        for k,raw in enumerate(p.get('items',[])):
            item={**plan.get('styles',{}).get(raw['role'],{}),**raw}
            role=item['role']
            if item.get('idx') is not None and not any(sh.get('idx')==item['idx'] for sh in s['shapes']):issues.append('lost slot '+role)
            if 'image' in item:
                if sha(Path(item['image']).read_bytes()) not in media:issues.append('media mismatch '+role)
                if preview and 'images' in preview and layouts:
                    box=layouts['pages'][i-1]['items'][k]['emu']
                    x,y,w,h=[v/12700 for v in box]
                    if not any(max(abs(a-b) for a,b in zip(r,[x,y,x+w,y+h]))<4 for r in preview['images']): issues.append('verify exported image '+role)
            values=[str(c) for row in item.get('table',[]) for c in row]+[item.get('text','')]
            for val in values:
                if norm(val) not in norm(s['text']): issues.append('PPT text '+val[:50])
                if preview and norm(val) not in norm(preview['text']): issues.append('PDF text '+val[:50])
            if role in ('title','folio','footer','subtitle') and layouts:
                a=layouts['pages'][i-1]['items'][k];checks[layout+' '+role].add(str((a['box'],a['pt'],item.get('color'),item.get('ea'),item.get('latin'))))
    for key,v in checks.items():
        if len(v)>1:flags.append('style/position drift '+key)
    report['styles_by_layout']={k:sorted(v) for k,v in checks.items()}
    report['status']='partial' if doc is None else 'review' if flags or any(r['flags'] for r in report['pages']) else 'automated_checks_passed'

def run(args):
    ppt=Path(args.deck).resolve()
    folder=ppt.parent/(ppt.stem+'-preview');folder.mkdir(exist_ok=True)
    report={'status':'partial','python':platform.python_version(),'requires_visual_and_scientific_review':True}
    path=ppt.with_suffix('.review.json'); doc=None;start=time.monotonic()
    try:
        if not args.pdf: report['renderer']=render(ppt)
        else:report['renderer']={'provided_pdf':str(args.pdf)}
        f=Path(args.pdf) if args.pdf else ppt.with_suffix('.pdf')
        report['pdf_path']=str(f)
        report['preview_files']=[]
        report['pdf_sha256']=sha(f.read_bytes())
        with tempfile.TemporaryDirectory(dir=folder.parent) as td:
            doc=inspect_pdf(f,Path(td))
            images=sorted(Path(td).glob('page-*.png'),key=lambda v:int(v.stem.split('-')[-1]))
            if not images or len(images)!=len(doc):raise ValueError('incomplete PNG export')
            for i,pic in enumerate(images,1):
                dst=folder/f'page-{i:03}.png'
                pic.replace(dst)
                report['preview_files'].append({'file':str(dst.relative_to(ppt.parent)),'sha256':sha(dst.read_bytes())})
        if f.stat().st_mtime+1<ppt.stat().st_mtime:report['stale_pdf_possible']=True
        if shutil.which('pdffonts'):
            try:report['pdffonts']=cmd(['pdffonts',f])
            except Exception as err:report['font_error']=str(err)
    except Exception as e: report['render_error']=repr(e);doc=None
    try: audit(ppt,load(args.plan or ppt.with_suffix('.evidence.json')),doc,report)
    except Exception as e:report['audit_error']=repr(e);raise
    finally:
        if report.get('stale_pdf_possible'):
            report.setdefault('flags',[]).append('PDF older than deck')
            report['status']='partial' if doc is None else 'review'
        report['review_seconds']=round(time.monotonic()-start,3); save(path,report)
        print(path,report['status'],report.get('render_error',''),report.get('flags'),[(p['page'],p['flags']) for p in report.get('pages',[]) if p['flags']])
    if report['status']=='partial':sys.exit(2)
if __name__=='__main__':
    if sys.argv[1]=='extract':extract(Path(sys.argv[2]),Path(sys.argv[3]))
    elif sys.argv[1]=='crop':crop(Path(sys.argv[2]),int(sys.argv[3]),list(map(float,sys.argv[4:8])),Path(sys.argv[8]))
    else:
        a=argparse.ArgumentParser();a.add_argument('deck');a.add_argument('--pdf');a.add_argument('--plan');run(a.parse_args())


