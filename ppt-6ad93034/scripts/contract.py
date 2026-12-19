"""Inventory inputs and check result keys, types and actual deliverables without guessing answers."""
import sys,json,hashlib,platform,shutil,importlib.util
from pathlib import Path
from zipfile import ZipFile

def digest(p):
    with p.open('rb') as f:
        h=hashlib.sha256()
        for block in iter(lambda:f.read(1048576),b''):h.update(block)
    return h.hexdigest()
def required(spec):
    if isinstance(spec,dict):
        for k in ['required','required_fields','fields','required_keys','keys']:
            if k in spec and isinstance(spec[k],(dict,list)):return required(spec[k])
        if 'properties' in spec:return list(spec['properties'])
        return list(spec)
    if isinstance(spec,list):return [s if isinstance(s,str) else (s.get('name') or s.get('key') or s.get('field')) for s in spec if isinstance(s,(str,dict))]
    return []
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def field_schema(spec):
    """Handle a list of field names or field descriptors without treating prose as a schema."""
    if isinstance(spec,dict):
        if 'properties' in spec:return spec
        fields=spec.get('fields',spec.get('keys'))
        if fields is None:
            fields=next((spec[k] for k in ('required','required_fields','required_keys')
                         if isinstance(spec.get(k),(dict,list))),None)
    else:fields=spec
    if isinstance(fields,dict):
        fields=[dict(v if isinstance(v,dict) else {},name=k) for k,v in fields.items()]
    if not isinstance(fields,list):return spec
    props={};mandatory=[]
    for entry in fields:
        desc={'name':entry} if isinstance(entry,str) else entry
        if not isinstance(desc,dict):continue
        name=desc.get('name') or desc.get('key') or desc.get('field')
        if not isinstance(name,str) or not name:continue
        props[name]=desc
        if desc.get('required') is not False and not desc.get('optional'):mandatory.append(name)
    if isinstance(spec,dict) and any(isinstance(spec.get(k),(list,dict)) for k in ('required','required_fields','required_keys')):
        mandatory=required(spec)
    return dict(type='object',properties=props,required=mandatory)

def check(obj,spec,key,errors):
    spec=field_schema(spec)
    if not isinstance(spec,dict):return
    types={'array':list,'object':dict,'integer':int,'number':(int,float),'boolean':bool,'string':str,'null':type(None)}
    t=spec.get('type')
    if isinstance(t,str) and t in types and (not isinstance(obj,types[t]) or (t in ('integer','number') and type(obj) is bool)):
        errors.append(key+' expected '+t);return
    if 'enum' in spec and obj not in spec['enum']:errors.append(key+' outside enum')
    if isinstance(obj,dict):
        for k in required(spec) if any(isinstance(spec.get(k),(list,dict)) for k in ('required','required_fields','required_keys')) else []:
            if k and k not in obj:errors.append(key+' missing '+k)
        for k,v in obj.items():check(v,spec.get('properties',{}).get(k),key+'.'+k,errors)
    if isinstance(obj,list):
        if len(obj)<spec.get('minItems',0) or len(obj)>spec.get('maxItems',len(obj)):errors.append(key+' array length')
        for i,v in enumerate(obj):check(v,spec.get('items'),f'{key}[{i}]',errors)

def main():
    path=Path(sys.argv[1] if len(sys.argv)>1 else '/input/case.json')
    case=read(path);spec=case.get('output_contract');fields=required(spec)
    if len(sys.argv)<3:
        data=dict(case_id=case.get('case_id'),output_contract=spec,candidate_fields=fields,
                  python=platform.python_version(),tools={k:shutil.which(k) for k in 'libreoffice soffice pdftotext pdfinfo pdftoppm pdffonts tesseract fc-match'.split()},
                  modules={k:bool(importlib.util.find_spec(k)) for k in ('pymupdf','fitz','pptx','openpyxl','jsonschema')},
                  files=[dict(file=str(f),bytes=f.stat().st_size,sha256=digest(f)) for f in sorted(path.parent.rglob('*')) if f.is_file() and not f.is_symlink()])
        print(json.dumps(data,indent=2,ensure_ascii=False));return
    file=Path(sys.argv[2]);result=read(file);errors=[]
    if not isinstance(result,dict):raise SystemExit('result should be an object')
    if 'case_id' not in case or 'case_id' not in result or type(result['case_id'])!=type(case['case_id']) or result['case_id']!=case['case_id']:errors.append('check exact case_id')
    if not fields:print('Cannot infer keys. Read raw contract manually.')
    missing=[s for s in fields if s and s not in result]
    print('Candidate fields absent, inspect wrappers and optional fields:',missing)
    check(result,spec,'result',errors)
    if isinstance(spec,dict) and 'properties' in spec and '"$ref"' not in json.dumps(spec):
        try:
            import jsonschema
            jsonschema.validate(result,spec)
        except ImportError:print('Basic schema checking only')
        except Exception as e:errors.append('schema: '+str(e)[:500])
    for f in sorted(file.parent.rglob('*')):
        if not f.is_file():continue
        if f.stat().st_size==0:errors.append('empty '+str(f))
        if f.suffix.lower()=='.pptx':
            with ZipFile(f) as z:
                if z.testzip() or 'ppt/presentation.xml' not in z.namelist():errors.append('broken '+str(f))
        if f.suffix.lower() in ('.pptx','.pdf'):
            print(f.relative_to(file.parent),f.stat().st_size,digest(f))
    print('Errors:',errors,'Verify field semantics, actual artifact paths and previews separately.')
    if errors:sys.exit(1)
if __name__=='__main__':main()
