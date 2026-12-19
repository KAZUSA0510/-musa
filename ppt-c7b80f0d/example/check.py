"""Run isolated regression examples with python-pptx. No official data or results."""
from pathlib import Path
import os,sys,tempfile,shutil
from copy import deepcopy
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'scripts'))
from deck import build,load,inventory,package,parse,xml,NS
from verify import verify,structural,C
from edit import edit
from evidence import prepare,assess,bindings
from contract import check

def check_inputs():
    schema={'fields':[{'name':'deck','type':'string','required':True},
                      {'name':'evidence','type':'array','required':True,
                       'items':{'type':'object','required':['page']}},
                      {'name':'note','required':False}]}
    for spec in (['deck','evidence'],schema,{'required':['deck','evidence']}):
        errors=[]
        check({'deck':'example.pptx'},spec,'result',errors)
        assert errors==['result missing evidence'],errors
        errors=[]
        check({'deck':'example.pptx','evidence':[{'page':1}]},spec,'result',errors)
        assert not errors,errors
    errors=[]
    check({'deck':'x','evidence':[{}]},schema,'result',errors)
    assert errors==['result.evidence[0] missing page'],errors
    print('required and optional fields, nested evidence verified')
    try:from openpyxl import Workbook
    except ImportError:
        print('skipped XLSX checks (openpyxl unavailable)');return
    book=Workbook()
    book.active.append(['unused'])
    sheet=book.create_sheet('Measurements')
    sheet.append(['Run','Time (s)','Note'])
    sheet.append(['Old',30,'tab\tand\nnewline'])
    sheet.append(['New',24,'complete'])
    book.save('runs.xlsx')
    rule=dict(source='runs.xlsx',page=2,cell=[3,2],locator='Measurements!B3',
              header='Time (s)',group='New',unit='s')
    spec=dict(bindings={'result':rule},pages=[])
    assert bindings(spec,{})['result']['resolved']=='24'
    rule['cell']=[2,2]
    refuse('wrong workbook group',lambda:bindings(spec,{}),'group expected')
    print('worksheet, row, column and multiline cell verified')

def refuse(label,fn,fragment):
    try:fn()
    except (ValueError,KeyError,ZeroDivisionError) as ex:
        assert fragment in str(ex),(label,str(ex))
        print('correctly blocked',label)
    else:raise AssertionError('unexpected pass '+label)

def tests():
    check_inputs()
    for f in ['plan.json','source.txt']:shutil.copy(ROOT/f,f)
    p=Presentation();p.save('template.pptx')
    plan=load('plan.json');prepare(deepcopy(plan),Path('ready.json'));ready=load('ready.json')
    assert ready['pages'][1]['items'][1]['table'][-1][-1]=='24'
    assert '6 s' in ready['pages'][1]['claim']
    for wide in (False,True):
        if wide:p.slide_width=Inches(40/3);p.save('template.pptx')
        deck=Path('wide.pptx' if wide else 'standard.pptx')
        report=build(ready,deck)
        obj=Presentation(str(deck))
        assert len(obj.slides)==2 and obj.slides[1].shapes[1].table.cell(2,1).text=='24'
        assert 'difference of 6 seconds' in obj.slides[1].notes_slide.notes_text_frame.text
        assert not any(r['flags'] for r in report['pages'])
    print('two ratios, table, title and notes verified')
    data=package('standard.pptx')
    assert not structural(data)
    stale=deepcopy(ready)
    stale['pages'][1]['notes']=stale['pages'][1]['notes'].replace('24 seconds','31 seconds')
    assert 'speaker notes body differs from plan' in verify(data,stale)['pages'][1]['flags']
    print('stale speaker notes detected before export')
    partial=deepcopy(ready)
    partial['edits']=[dict(page=2,id=3,old='31',new='24')]
    partial['pages'][1].pop('items')
    assert any('numeric edit needs' in flag for flag in assess(partial)['pages'][1]['flags'])
    print('numeric patch without expected object flagged')
    f='ppt/slides/slide2.xml'
    root=parse(data[f]);cells=[v for v in root.findall('.//a:tbl//a:t',NS) if v.text in ('24','30')]
    assert len(cells)==2
    cells[0].text,cells[1].text=cells[1].text,cells[0].text
    data[f]=xml(root)
    flags=assess(ready,inventory(data)['slides'])['pages'][1]['flags']
    assert any('R2C2' in a for a in flags) and any('R3C2' in a for a in flags)
    root.find('.//a:graphicData',NS).set('uri',NS['a']+'/table')
    data[f]=xml(root)
    assert any('invalid table URI' in a for a in structural(data))
    print('table cell swap and invalid table type detected')
    corrupt=deepcopy(ready);corrupt['pages'][1]['items'][1]['table'][2][1]='42'
    assert assess(corrupt)['pages'][1]['unmatched']==['42']
    print('unsupported value 42 flagged')
    bad=deepcopy(plan);bad['bindings']['current']['value']='4'
    refuse('substring value',lambda:bindings(bad,{}),'unverified')
    bad['bindings']['current']['quote']='4'
    refuse('partial numeric quote',lambda:bindings(bad,{}),'unverified')
    bad=deepcopy(ready);bad['pages'][0]['items'][0]['idx']=333
    refuse('unknown placeholder',lambda:build(bad,Path('bad.pptx')),'unknown slot')
    bad=deepcopy(ready);bad['pages'][0]['items'][0]['box']=[95,10,10,10]
    refuse('out of canvas',lambda:build(bad,Path('bad.pptx')),'out of bounds')
    Path('runs.csv').write_text('Run,Time\nOld,30\nNew,24\n',encoding='utf8')
    csvplan=deepcopy(plan)
    for i,k in enumerate(['prior','current'],2):
        csvplan['bindings'][k]={'source':'runs.csv','cell':[i,2],'locator':f'row {i}'}
    assert bindings(csvplan,{})['saving']['resolved']=='6'
    print('CSV cell calculation verified')
    for old,new,reason in [('less','more','direction'),(' s less',' ms less','display unit')]:
        wrong=deepcopy(plan)
        title=wrong['pages'][1]['items'][0]
        title['text']=title['text'].replace(old,new)
        bindings(wrong,{})
        assert any(reason in f for f in assess(wrong)['pages'][1]['flags'])
    print('wrong title direction and unit detected')
    p=Presentation('wide.pptx')
    para=p.slides[0].shapes[0].text_frame.paragraphs[0]
    para.clear()
    para.add_run().text='A paired ti';r=para.add_run();r.font.bold=True;r.text='ming exercise'
    p.save('draft.pptx')
    edits=dict(start='draft.pptx',edits=[
        dict(page=1,old='paired timing',new='paired runtime',reason='specific title'),
        dict(page=2,old='Old',new='Prior',reason='terminology'),
        dict(page=2,part='notes',old='first run',new='prior run',reason='align notes')])
    edit(edits,Path('edited.pptx'))
    diff=load('edited.diff.json')
    assert len(diff['changed'])==3 and diff['operations'][0]['touched_runs']==2
    p=Presentation('edited.pptx')
    assert p.slides[0].shapes[0].text=='A paired runtime exercise'
    assert p.slides[1].shapes[1].table.cell(1,0).text=='Prior'
    assert 'prior run' in p.slides[1].notes_slide.notes_text_frame.text
    assert p.slides[0].shapes[0].text_frame.paragraphs[0].runs[1].font.bold
    bad=deepcopy(edits);bad['edits'][0]['old']='i'
    refuse('ambiguous edit',lambda:edit(bad,Path('bad.pptx')),'exact matches=')
    print('cross-run patch + table + notes verified')
    p=Presentation()
    slide=p.slides.add_slide(p.slide_layouts[6])
    data=CategoryChartData();data.categories=['Old','New'];data.add_series('Duration (s)',(30,24))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,*map(Inches,(1,1,4,3)),data)
    p.save('chart.pptx')
    chartplan=deepcopy(ready)
    chartplan['pages'][1]['items'][1]={'role':'chart','idx':1,'native':{'file':'chart.pptx','page':1,'frame':1}}
    report=build(chartplan,Path('grafted.pptx'))
    c=Presentation('grafted.pptx').slides[1].shapes[1].chart
    assert tuple(c.series[0].values)==(30.0,24.0)
    assert c.part.chart_workbook.xlsx_part.blob==Presentation('chart.pptx').slides[0].shapes[0].chart.part.chart_workbook.xlsx_part.blob
    print('native chart cache and embedded workbook verified')
    chartplan['pages'][1]['items'][1]['series']=[[['Old',30],['New',24]]]
    data=package('grafted.pptx')
    report=verify(data,chartplan)
    assert not report['flags'] and not report['pages'][1]['flags']
    part=report['pages'][1]['charts'][0]['part']
    root=parse(data[part]);a,b=root.findall('.//'+C+'numCache/'+C+'pt/'+C+'v')
    a.text,b.text=b.text,a.text
    data[part]=xml(root)
    flags=verify(data,chartplan)['pages'][1]['flags']
    assert any('series 1 point' in s for s in flags)
    print('wrong chart category/value pairing detected')

if __name__=='__main__':
    cwd=Path.cwd()
    with tempfile.TemporaryDirectory() as folder:
        try:
            os.chdir(folder)
            tests()
        finally:os.chdir(cwd)
