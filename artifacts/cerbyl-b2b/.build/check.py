from pathlib import Path
import json, zipfile, hashlib, shutil
from lxml import etree as E
import pdfplumber
d=Path(__file__).parent
name="Cerbyl-B2B"
dest=d.parent/'presentation'
src=dest/(name+'.pptx')
expected=[json.loads(l) for l in (d/'notes.jsonl').read_text().splitlines()]
qa=json.loads((d/(name+'.validation.json')).read_text())
assert qa['finalSha256']==hashlib.sha256(src.read_bytes()).hexdigest()
assert qa['presentationLayout']['finding_count']==qa['packageIntegrity']['finding_count']==0
pdf=d/(name+'.pdf')
a='{http://schemas.openxmlformats.org/drawingml/2006/main}'
ns={'p':'http://schemas.openxmlformats.org/presentationml/2006/main','a':a[1:-1]}
with zipfile.ZipFile(src) as z,pdfplumber.open(pdf) as pages:
 assert len(pages.pages)==len(expected)==13
 assert len([k for k in z.namelist() if k.endswith('fntdata')])==4
 for i,item in enumerate(expected,1):
    nt=E.fromstring(z.read(f'ppt/notesSlides/notesSlide{i}.xml'))
    pars=nt.xpath('//p:sp[p:nvSpPr/p:nvPr/p:ph[@type="body"]]/p:txBody/a:p',namespaces=ns)
    vals=[''.join(el.itertext()) for el in pars]
    should=['Notes',*item['cues'],'','','Sources',*item['sources']]
    assert vals==should,(i,vals,should)
    for value,par in zip(vals,pars):
        if value in ('Notes','Sources'):assert par.find('.//'+a+'rPr').get('b')=='1'
        elif value:assert par.find('.//'+a+'buChar') is not None
    slide=E.fromstring(z.read(f'ppt/slides/slide{i}.xml'))
    title=slide.find('.//'+a+'t').text
    pp=pages.pages[i-1]
    norm=lambda s:''.join(s.split()).lower()
    content=norm(pp.extract_text())
    assert norm(title) in content,(i,title)
    print(i,title,'notes',len(pars),'table',len(slide.findall('.//'+a+'tbl')),'connectors',len(slide.findall('.//{'+ns['p']+'}cxnSp')))
    assert all(-1<=c['x0'] and c['x1']<=pp.width+1 and -1<=c['top'] and c['bottom']<=pp.height+1 for c in pp.chars)
shutil.copyfile(pdf,dest/(name+'.pdf'))
print([(f.name,f.stat().st_size) for f in dest.iterdir()])
