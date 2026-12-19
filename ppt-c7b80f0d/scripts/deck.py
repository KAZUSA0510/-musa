"""Native OOXML template adapter. No external Python packages required."""
import json, sys, re, posixpath as pp, zipfile, hashlib, math, struct, unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET
from copy import deepcopy

NS = dict(p='http://schemas.openxmlformats.org/presentationml/2006/main',
          a='http://schemas.openxmlformats.org/drawingml/2006/main',
          r='http://schemas.openxmlformats.org/officeDocument/2006/relationships',
          rel='http://schemas.openxmlformats.org/package/2006/relationships',
          ct='http://schemas.openxmlformats.org/package/2006/content-types')
for k,v in NS.items(): ET.register_namespace(k,v)
P='ppt/presentation.xml'
CT='[Content_Types].xml'
def q(name):
    prefix,local=name.split(':')
    return '{'+NS[prefix]+'}'+local
def add(parent,tag,**attrs):
    return ET.SubElement(parent,q(tag),{k:str(v) for k,v in attrs.items()})
def root(name): return ET.Element(q(name))
def xml(n): return ET.tostring(n,encoding='utf-8',xml_declaration=True)
def parse(x): return ET.fromstring(x)
def save(path,obj):
    f=Path(path); temp=f.with_suffix(f.suffix+'.tmp')
    temp.write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf8')
    temp.replace(f)
def load(path): return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def sha(b): return hashlib.sha256(b).hexdigest()
def package(path):
    with zipfile.ZipFile(path) as z:
        return {f:z.read(f) for f in z.namelist() if not f.endswith('/')}
def rp(f): return pp.join(pp.dirname(f),'_rels',pp.basename(f)+'.rels')
def target(f,t): return pp.normpath(pp.join(pp.dirname(f),t)).lstrip('/')
def relations(d,f):
    return {r.get('Id'):target(f,r.get('Target')) for r in parse(d[rp(f)]) if r.get('TargetMode')!='External'} if rp(f) in d else {}
def link(rels,f,t,kind):
    used={e.get('Id') for e in rels}; n=1
    while 'rId'+str(n) in used: n+=1
    rid='rId'+str(n)
    add(rels,'rel:Relationship',Id=rid,Target=pp.relpath(t,pp.dirname(f)),Type=NS['r']+'/'+kind)
    return rid
def text(n):
    return '\n'.join(''.join(t.text or '' for t in p.iter(q('a:t'))) for p in n.iter(q('a:p'))).strip()
def rect(s):
    x=s.find('./p:spPr/a:xfrm',NS)
    if x is None: x=s.find('./p:xfrm',NS)
    if x is None: return None
    a,b=x.find(q('a:off')),x.find(q('a:ext'))
    if a is None or b is None: return None
    return [int(a.get('x')),int(a.get('y')),int(b.get('cx')),int(b.get('cy'))]
def inventory(d):
    pres=parse(d[P]); sz=pres.find(q('p:sldSz'))
    size=[int(sz.get(k)) for k in ('cx','cy')]
    def pct(box): return [round(100*v/u,3) for v,u in zip(box,size*2)] if box else None
    rr=relations(d,P)
    def listing(f):
        out=[]
        for s in parse(d[f]).findall('p:cSld/p:spTree/*',NS):
            nv=s.find('./*/p:cNvPr',NS)
            if nv is None: continue
            ph=s.find('./*/p:nvPr/p:ph',NS)
            item={'name':nv.get('name'),'id':nv.get('id'),'box':pct(rect(s)),'kind':s.tag.split('}')[-1]}
            if f.startswith(('ppt/slides/','ppt/notesSlides/')):
                item['text']=text(s)
                item['media']=[relations(d,f).get(k.get(q('r:embed'))) for k in s.iter(q('a:blip'))]
                item['rows']=[[text(c) for c in row.findall('a:tc',NS)] for row in s.findall('.//a:tbl/a:tr',NS)]
            if ph is not None: item.update(idx=int(ph.get('idx','0')),type=ph.get('type','obj'),ph=ph.attrib)
            elif 'text' not in item:item['text']=text(s)[:150]
            out.append(item)
        return out
    layouts={}; masters={}
    for e in pres.findall('p:sldMasterIdLst/p:sldMasterId',NS):
        m=rr[e.get(q('r:id'))]; master=parse(d[m]); shapes=listing(m)
        theme=next((t for t in relations(d,m).values() if '/theme/' in t),None)
        info={'theme':theme,'shapes':shapes,'styles':{}}
        for role in ('titleStyle','bodyStyle','otherStyle'):
            r=master.find(f'p:txStyles/p:{role}/a:lvl1pPr/a:defRPr',NS)
            if r is not None: info['styles'][role]={'pt':int(r.get('sz','0'))/100,'attributes':r.attrib}
        if theme in d:
            node=parse(d[theme])
            info['fonts']={k+':'+s.get('script',s.tag.split('}')[-1]):s.get('typeface') for k in ['majorFont','minorFont'] for s in node.findall('.//a:'+k+'/*',NS) if s.get('script','Hans') in ('Hans','Hant','Jpan','Hang')}
            info['palette']={c.tag.split('}')[-1]:list(c)[0].get('lastClr',list(c)[0].get('val')) for c in node.findall('.//a:clrScheme/*',NS) if len(c)}
        masters[m]=info
        for t in master.findall('p:sldLayoutIdLst/p:sldLayoutId',NS):
            f=relations(d,m)[t.get(q('r:id'))]; z=parse(d[f]); slots=listing(f)
            for s in slots:
                if 'idx' not in s or s['box']: continue
                typ={'ctrTitle':'title','obj':'body','subTitle':'body','pic':'body','tbl':'body'}.get(s['type'],s['type'])
                s['box']=next((a['box'] for a in shapes if a.get('type')==typ),None)
            layouts[re.search(r'(\d+)\.xml$',f).group(1) if re.search(r'\d+\.xml$',f) else f]={'path':f,'master':m,'name':z.find(q('p:cSld')).get('name'),'kind':z.get('type'),'slots':slots}
    slides=[]
    for e in pres.findall('p:sldIdLst/p:sldId',NS):
        f=rr[e.get(q('r:id'))]; rel=relations(d,f)
        slides.append(dict(path=f,text=text(parse(d[f])),shapes=listing(f),links=rel,
                           notes_shapes=[listing(t) for t in rel.values() if '/notesSlides/' in t],
                           hidden=parse(d[f]).get('show') in ('0','false'),
                           notes=[text(parse(d[t])) for t in rel.values() if '/notesSlides/' in t]))
    return dict(size_emu=size,masters=masters,layouts=layouts,slides=slides)

def tree(tag):
    page=root('p:'+tag); tr=add(add(page,'p:cSld'),'p:spTree')
    nv=add(tr,'p:nvGrpSpPr');add(nv,'p:cNvPr',id=1,name='');add(nv,'p:cNvGrpSpPr');add(nv,'p:nvPr')
    add(tr,'p:grpSpPr')
    return page,tr
def nonvisual(node,kind,i,name,ph):
    nv=add(node,'p:nv'+kind+'Pr');add(nv,'p:cNvPr',id=i,name=name)
    add(nv,'p:cNv'+kind+'Pr')
    v=add(nv,'p:nvPr')
    if ph is not None: add(v,'p:ph',**ph)
def transform(parent,box,frame=False):
    tr=add(parent,'p:xfrm' if frame else 'a:xfrm')
    add(tr,'a:off',x=box[0],y=box[1]);add(tr,'a:ext',cx=box[2],cy=box[3])
def color(node,c):
    fill=add(node,'a:solidFill')
    add(fill,'a:srgbClr' if c.startswith('#') else 'a:schemeClr',val=c.lstrip('#'))
def write_text(tx,value,style,field=False):
    body=add(tx,'a:bodyPr')
    if style.get('anchor'): body.set('anchor',style['anchor'])
    if 'pt' in style: add(body,'a:noAutofit')
    add(tx,'a:lstStyle')
    for line in str(value).split('\n'):
        p=add(tx,'a:p'); pr=add(p,'a:pPr')
        if 'align' in style: pr.set('algn',style['align'])
        if not style.get('bullet'):
            pr.set('marL','0');pr.set('indent','0');add(pr,'a:buNone')
        if field:
            import uuid
            r=add(p,'a:fld',id='{'+str(uuid.uuid5(uuid.NAMESPACE_DNS,'folio'+line)).upper()+'}',type='slidenum')
        else: r=add(p,'a:r')
        a=add(r,'a:rPr')
        if style.get('pt'): a.set('sz',str(round(style['pt']*100)))
        if 'bold' in style: a.set('b',str(int(style['bold'])))
        if style.get('color'): color(a,style['color'])
        for k in ['latin','ea']:
            if style.get(k): add(a,'a:'+k,typeface=style[k])
        add(r,'a:t').text=line
def shape(tr,i,name,ph,box,value,style):
    s=add(tr,'p:sp'); nonvisual(s,'Sp',i,name,ph)
    props=add(s,'p:spPr')
    if box:
        transform(props,box)
        add(add(props,'a:prstGeom',prst='rect'),'a:avLst')
        add(props,'a:noFill');add(add(props,'a:ln'),'a:noFill')
    if value is not None: write_text(add(s,'p:txBody'),value,style,style.get('role')=='folio')
def table(tr,i,name,ph,box,item):
    data=item['table']; cols=len(data[0])
    assert cols and all(len(row)==cols for row in data), 'nonrectangular table'
    s=add(tr,'p:graphicFrame');nonvisual(s,'GraphicFrame',i,name,ph);transform(s,box,True)
    uri='http://schemas.openxmlformats.org/drawingml/2006/table'
    tbl=add(add(add(s,'a:graphic'),'a:graphicData',uri=uri),'a:tbl')
    add(tbl,'a:tblPr',firstRow=1); grid=add(tbl,'a:tblGrid')
    weights=item.get('widths',[1]*cols); assert len(weights)==cols and min(weights)>0
    for w in weights: add(grid,'a:gridCol',w=round(box[2]*w/sum(weights)))
    for j,row in enumerate(data):
        rownode=add(tbl,'a:tr',h=round(box[3]/len(data)))
        for k,v in enumerate(row):
            cell=add(rownode,'a:tc')
            write_text(add(cell,'a:txBody'),v,dict(item,bold=(j==0),align='r' if k else 'l',color=item.get('head_text','lt1') if not j else 'dk1'))
            color(add(cell,'a:tcPr',anchor='ctr'),item.get('head_fill','dk2') if not j else ('lt2' if j%2 else 'lt1'))
def imgsize(data):
    if data[:8]==b'\x89PNG\r\n\x1a\n': return 'png',*struct.unpack('>II',data[16:24])
    if data[:2]==b'\xff\xd8':
        off=2
        while off+9<len(data) and data[off]==255:
            marker=data[off+1]; length=int.from_bytes(data[off+2:off+4],'big')
            if marker in (192,193,194,195,201,202): return 'jpeg',int.from_bytes(data[off+7:off+9],'big'),int.from_bytes(data[off+5:off+7],'big')
            if length<2: break
            off+=2+length
    raise ValueError('use intact PNG/JPEG; render vector at high resolution or preserve native object')
def picture(tr,i,name,ph,box,rid,alt):
    s=add(tr,'p:pic');nonvisual(s,'Pic',i,name,ph)
    s.find('p:nvPicPr/p:cNvPr',NS).set('descr',alt)
    b=add(s,'p:blipFill');add(b,'a:blip',**{q('r:embed'):rid})
    add(add(b,'a:stretch'),'a:fillRect')
    sp=add(s,'p:spPr');transform(sp,box);add(add(sp,'a:prstGeom',prst='rect'),'a:avLst')
def checks(item,box):
    if 'pt' not in item: return []
    def lines(s,w):
        return sum(max(1,math.ceil(sum(1 if unicodedata.east_asian_width(c) in 'WF' else .56 for c in line)*item['pt']/max(1,w-14))) for line in str(s).split('\n'))
    width,height=[x/12700 for x in box[2:]]
    if 'table' in item:
        data=item['table']; weights=item.get('widths',[1]*len(data[0]))
        count=max(lines(v,width*w/sum(weights)) for row in data for v,w in zip(row,weights))
        height/=len(data)
    else: count=lines(item.get('text',''),width)
    return ['check fit: estimated %d lines'%count] if count*item['pt']*1.25+7>height else []


def graft(item,d,ct,sr,f,tr,i,name,ph,b):
    """Copy selected native table/chart with its embedded data, never a full slide."""
    take=item['native']; source=package(take['file'])
    srcslide=inventory(source)['slides'][take['page']-1]['path']
    frames=parse(source[srcslide]).findall('p:cSld/p:spTree/p:graphicFrame',NS)
    node=deepcopy(frames[take['frame']-1])
    if node.find('.//a:tbl',NS) is None and not any(k.tag.endswith('}chart') for k in node.iter()):
        raise ValueError('native supports standard table/chart only')
    source_ct=parse(source[CT]);copied={}
    def transfer(old):
        if old in copied:return copied[old]
        if not old.startswith(('ppt/charts/','ppt/embeddings/','ppt/media/','ppt/theme/','ppt/drawings/')):
            raise ValueError('unsupported reference '+old)
        if old.lower().endswith(('.bin','.xlsm','.exe','.vba')): raise ValueError('active content unsupported')
        new=pp.join(pp.dirname(old),'import%d_%d_%d_'%(len(d),i,len(copied))+pp.basename(old))
        copied[old]=new;d[new]=source[old]
        typ=next((e.get('ContentType') for e in source_ct if e.get('PartName')=='/'+old),None)
        if not typ:typ=next(e.get('ContentType') for e in source_ct if e.get('Extension')==old.split('.')[-1])
        add(ct,'ct:Override',PartName='/'+new,ContentType=typ)
        if rp(old) in source:
            sub=parse(source[rp(old)])
            for edge in sub:
                if edge.get('TargetMode')=='External': raise ValueError('external workbook/link')
                edge.set('Target',pp.relpath(transfer(target(old,edge.get('Target'))),pp.dirname(new)))
            d[rp(new)]=xml(sub)
        return new
    for sub in node.iter():
        for key,val in list(sub.attrib.items()):
            if key.startswith('{'+NS['r']+'}'):
                edge=next(e for e in parse(source[rp(srcslide)]) if e.get('Id')==val)
                if edge.get('TargetMode')=='External':raise ValueError('external target')
                sub.set(key,link(sr,f,transfer(target(srcslide,edge.get('Target'))),edge.get('Type').split('/')[-1]))
    for part in list(node):
        if part.tag in (q('p:nvGraphicFramePr'),q('p:xfrm')):node.remove(part)
    frame=add(tr,'p:graphicFrame');nonvisual(frame,'GraphicFrame',i,name,ph);transform(frame,b,True)
    tbl=node.find('.//a:tbl',NS)
    if tbl is not None:
        for path,attr,span in [('a:tblGrid/a:gridCol','w',b[2]),('a:tr','h',b[3])]:
            parts=tbl.findall(path,NS); total=sum(int(z.get(attr)) for z in parts)
            for z in parts:z.set(attr,str(round(int(z.get(attr))*span/total)))
    frame.extend(list(node))
    return dict(mode='native',source=take,source_part=srcslide,dependencies=copied)


def speaker_notes(plan,page):
    cue=page.get('notes','')
    if plan.get('notes_sources',True):
        cue+='\n\n'+'\n'.join(Path(a['source']).name+(' p.'+str(a['page']) if a.get('page') else '')+' '+str(a['locator']) for a in page.get('evidence',[]))
    if page.get('uncertainty'):cue+='\n'+str(page['uncertainty'])
    return cue

def build(plan,out):
    src=Path(plan['template'])
    if out.resolve() in [Path(plan[k]).resolve() for k in ('template','start') if plan.get(k)]:
        raise ValueError('Output must be a new file, separate from all originals')
    d=package(src); inv=inventory(d); size=inv['size_emu']
    pres=parse(d[P]); rel=parse(d[rp(P)]); ct=parse(d[CT])
    report={'template':str(src),'sha256':sha(src.read_bytes()),'size_emu':size,'pages':[]}
    def content(f,suffix):
        typ='application/vnd.openxmlformats-officedocument.presentationml.'+suffix+'+xml'
        for x in ct:
            if x.get('PartName')=='/'+f:
                x.set('ContentType',typ);return
        add(ct,'ct:Override',PartName='/'+f,ContentType=typ)
    content(P,'presentation.main')
    old=pres.find(q('p:sldIdLst'))
    if old is not None: pres.remove(old)
    for x in list(pres):
        if x.tag in [q('p:custShowLst'),q('p:extLst')]: pres.remove(x)
    for r in list(rel):
        if r.get('Type').endswith(('/slide','/commentAuthors')): rel.remove(r)
    for f in list(d):
        if f.startswith(('ppt/slides/','ppt/notesSlides/','ppt/comments/','ppt/commentAuthors')): del d[f]
    # Drop stale thumbnail of the template's first example.
    pkgrel=parse(d['_rels/.rels'])
    for r in list(pkgrel):
        if r.get('Type').endswith('/thumbnail'): pkgrel.remove(r)
    d['_rels/.rels']=xml(pkgrel)
    nm=next((v for v in relations(d,P).values() if '/notesMasters/' in v),None)
    if not nm:
        nm='ppt/notesMasters/notesMaster1.xml'
        n,tr=tree('notesMaster')
        shape(tr,2,'Slide',dict(type='sldImg'),[600000,450000,5600000,3150000],None,{})
        shape(tr,3,'Notes',dict(type='body',idx='1'),[600000,3800000,5600000,4600000],None,{})
        add(n,'p:clrMap',bg1='lt1',bg2='lt2',tx1='dk1',tx2='dk2',**{k:k for k in ['accent1','accent2','accent3','accent4','accent5','accent6','hlink','folHlink']})
        add(n,'p:notesStyle')
        d[nm]=xml(n);nr=root('rel:Relationships')
        theme=next(iter(inv['masters'].values()))['theme']
        if theme: link(nr,nm,theme,'theme')
        d[rp(nm)]=xml(nr);content(nm,'notesMaster')
        nl=root('p:notesMasterIdLst');pres.insert(1,nl)
        add(nl,'p:notesMasterId',**{q('r:id'):link(rel,P,nm,'notesMaster')})
    ids=root('p:sldIdLst');pres.insert(list(pres).index(pres.find(q('p:sldSz'))),ids)
    assert plan['pages'], 'empty plan'
    for j,page in enumerate(plan['pages'],1):
        layout=inv['layouts'][str(page['layout'])]
        slots={s['idx']:s for s in layout['slots'] if 'idx' in s}
        f='ppt/slides/slide%d.xml'%j; nf='ppt/notesSlides/notesSlide%d.xml'%j
        add(ids,'p:sldId',id=255+j,**{q('r:id'):link(rel,P,f,'slide')})
        s,tr=tree('sld');sr=root('rel:Relationships')
        link(sr,f,layout['path'],'slideLayout');link(sr,f,nf,'notesSlide')
        rec={'page':j,'layout':layout['path'],'master':layout['master'],'items':[],'flags':[],'hints':[]}
        report['pages'].append(rec); seen=set()
        for i,raw in enumerate(page['items'],2):
            name=raw['role']; it={**plan.get('styles',{}).get(name,{}),**raw}
            idx=it.get('idx'); slot=slots.get(idx)
            if idx is not None and not slot: raise ValueError(f'page {j} unknown slot {idx}: {list(slots)}')
            if slot and idx in seen: raise ValueError(f'page {j} duplicate slot {idx}')
            if slot: seen.add(idx)
            ph=slot['ph'] if slot else None
            region=it.get('box') or (slot and slot['box'])
            if not region or len(region)!=4: raise ValueError(f'page {j} {name}: specify box in %')
            if slot and slot.get('type') in ('title','ctrTitle','subTitle','sldNum') and 'box' not in it:
                left=region[0];right=100-left-region[2]
                if (slot['type']=='sldNum' and right>20) or (slot['type']!='sldNum' and region[2]>=55 and abs(left-right)>18):
                    rec['hints'].append(f'{name} inherited margins L={left:.1f}% R={right:.1f}%, inspect layout aspect ratio or intentional asymmetry')
            b=[round(x*y/100) for x,y in zip(region,size*2)]
            if min(b[2:])<=0 or min(b[:2])<0 or any(b[k]+b[k+2]>size[k]+500 for k in (0,1)): raise ValueError(f'page {j} out of bounds {region}')
            meta=dict(id=i,role=name,idx=idx,box=region,pt=it.get('pt','inherit'),mode='override' if 'box' in it else 'inherit')
            if 'native' in it:
                meta.update(graft(it,d,ct,sr,f,tr,i,name,ph,b))
            elif 'image' in it:
                blob=Path(it['image']).read_bytes()
                ext,w,h=imgsize(blob); factor=min(b[2]/w,b[3]/h)
                W,H=round(w*factor),round(h*factor)
                b=[b[0]+(b[2]-W)//2,b[1]+(b[3]-H)//2,W,H]
                img='ppt/media/f'+sha(blob)[:20]+'.'+ext
                d[img]=blob
                if not any(x.get('Extension')==ext for x in ct): add(ct,'ct:Default',Extension=ext,ContentType='image/'+ext)
                picture(tr,i,name,ph,b,link(sr,f,img,'image'),it.get('alt',name))
                meta.update(sha256=sha(blob),px=[w,h],ppi=round(914400/factor),mode='contain')
                if meta['ppi']<120: rec['flags'].append(name+': low resolution')
            elif 'table' in it:
                table(tr,i,name,ph,b,it); meta['mode']='native_table'
            else:
                shape(tr,i,name,ph,b if 'box' in it else None,str(j) if name=='folio' else it['text'],it)
            meta['emu']=b
            if not it.get('allow_overlap'):
                for other in rec['items']:
                    a=other['emu']
                    if all(min(a[k]+a[k+2],b[k]+b[k+2])-max(a[k],b[k])>12700 for k in (0,1)):
                        rec['flags'].append(name+' overlaps '+other['role'])
            rec['flags'].extend(name+': '+v for v in checks(it,b))
            rec['items'].append(meta)
        d[f]=xml(s); d[rp(f)]=xml(sr);content(f,'slide')
        n,nt=tree('notes'); nr=root('rel:Relationships')
        link(nr,nf,nm,'notesMaster');link(nr,nf,f,'slide')
        shape(nt,2,'Slide Image',dict(type='sldImg'),None,None,{})
        cue=speaker_notes(plan,page)
        shape(nt,3,'Speaker Notes',dict(type='body',idx='1'),None,cue,{})
        d[nf]=xml(n);d[rp(nf)]=xml(nr);content(nf,'notesSlide')
    d[P]=xml(pres);d[rp(P)]=xml(rel)
    # Keep exactly the relationship closure, including theme media and embedded fonts.
    keep={CT,'_rels/.rels'}; todo=list(relations(d,'').values())
    while todo:
        f=todo.pop()
        if f in keep: continue
        if f not in d:
            from urllib.parse import unquote
            f=unquote(f)
            if f not in d: raise ValueError('missing package target '+f)
        keep.add(f)
        if rp(f) in d:
            keep.add(rp(f));todo+=list(relations(d,f).values())
    for e in list(ct):
        if e.get('PartName') and e.get('PartName').lstrip('/') not in keep:ct.remove(e)
    d[CT]=xml(ct)
    temp=out.with_suffix('.tmp')
    with zipfile.ZipFile(temp,'w',zipfile.ZIP_DEFLATED) as z:
        for f in sorted(keep): z.writestr(f,d[f])
    check=package(temp); after=inventory(check)
    assert len(after['slides'])==len(report['pages'])
    for pg,s in zip(report['pages'],after['slides']):
        assert pg['layout'] in s['links'].values() and pg['master'] in relations(check,pg['layout']).values()
        assert s['notes'] and plan['pages'][pg['page']-1]['notes'].strip() in s['notes'][0]
    assert all(check[k]==v for k,v in d.items() if k.startswith(('ppt/slideLayouts/','ppt/slideMasters/','ppt/theme/')) and k in keep)
    temp.replace(out); report['pptx_sha256']=sha(out.read_bytes())
    return report

if __name__=='__main__':
    if sys.argv[1]=='inspect':
        info=inventory(package(sys.argv[2]));save(sys.argv[3],info)
        print('size',info['size_emu'],'slides',len(info['slides']))
        for k,v in info['layouts'].items(): print(k,v['name'],[(s['idx'],s['type'],s['box']) for s in v['slots'] if 'idx' in s])
    elif sys.argv[1]=='build':
        plan=load(sys.argv[2]);out=Path(sys.argv[3]);out.parent.mkdir(parents=True,exist_ok=True)
        report=build(plan,out)
        save(out.with_suffix('.layout.json'),report)
        save(out.with_suffix('.evidence.json'),plan)
        print('saved',out,[(p['page'],p['flags']) for p in report['pages'] if p['flags']])
    else: raise SystemExit('inspect template.pptx inventory.json | build plan.json path/deck.pptx')


