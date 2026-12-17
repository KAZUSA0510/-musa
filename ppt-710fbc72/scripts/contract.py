"""Read-only inventory and final contract preflight. Never fills unknown answers."""
import sys,json,hashlib,platform,shutil
from pathlib import Path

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
def main():
    path=Path(sys.argv[1] if len(sys.argv)>1 else '/input/case.json')
    case=read(path); spec=case.get('output_contract'); fields=required(spec)
    if len(sys.argv)<3:
        data=dict(case_id=case.get('case_id'),output_contract=spec,candidate_fields=fields,
                  python=platform.python_version(),tools={k:shutil.which(k) for k in 'libreoffice soffice pdftotext pdfinfo pdftoppm pdffonts tesseract fc-match'.split()},
                  files=[dict(file=str(f),bytes=f.stat().st_size,sha256=digest(f)) for f in sorted(path.parent.rglob('*')) if f.is_file() and not f.is_symlink()])
        print(json.dumps(data,indent=2,ensure_ascii=False));return
    result=read(Path(sys.argv[2]));errors=[]
    if 'case_id' not in case or result.get('case_id')!=case['case_id']: errors.append('check exact case_id')
    if not fields:print('Cannot infer keys. Read raw contract manually.')
    print('Candidate keys not present (inspect wrappers/optional fields manually):',[s for s in fields if s and s not in result])
    if isinstance(spec,dict) and 'properties' in spec:
        for key in spec.get('required',[]):
            if key not in result: errors.append('required '+key)
        try:
            import jsonschema
            jsonschema.validate(result,spec)
        except ImportError: print('jsonschema unavailable, checking names only')
    for f in Path(sys.argv[2]).parent.rglob('*'):
        if f.is_file() and f.stat().st_size==0:errors.append('empty '+str(f))
    print('Errors:',errors,'Verify field semantics, types, paths and all previews separately.')
    if errors:sys.exit(1)
if __name__=='__main__':main()

