from pathlib import Path
import zipfile,hashlib,json,shutil
from lxml import etree as E
d=Path(__file__).parent
dest=d.parent/'presentation'
nm='Cerbyl-B2B-Expanded-Hierarchy'
source=dest/'Cerbyl-B2B.pptx'
file=dest/(nm+'.pptx')
sha=lambda name:hashlib.sha256(name.read_bytes()).hexdigest()
assert sha(file)==json.loads((d/(nm+'.validation.json')).read_text())['finalSha256']
with zipfile.ZipFile(source) as orig,zipfile.ZipFile(file) as z:
 diff=[k for k in orig.namelist() if orig.read(k)!=z.read(k)]
 print('Parts changed',diff)
 assert sorted(diff)==['ppt/notesSlides/notesSlide2.xml','ppt/slides/slide2.xml']
 assert not [k for k in z.namelist() if k not in orig.namelist() and not k.endswith('/')]
 n={'p':'http://schemas.openxmlformats.org/presentationml/2006/main','a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
 slide=E.fromstring(z.read('ppt/slides/slide2.xml'))
 ids=slide.xpath('//p:cNvPr/@id',namespaces=n)
 assert len(ids)==len(set(ids))
 for k in ('stCxn','endCxn'):
    refs=slide.xpath('//a:'+k+'/@id',namespaces=n)
    print(k,len(refs),all(i in ids for i in refs))
    assert len(refs)==22 and all(i in ids for i in refs)
 exp=[json.loads(l) for l in (d/'notes.jsonl').read_text().splitlines()]
 exp[1]=json.loads((d/'tree-notes.json').read_text())
 for i,it in enumerate(exp,1):
    xml=E.fromstring(z.read(f'ppt/notesSlides/notesSlide{i}.xml'))
    pars=xml.xpath('//p:sp[p:nvSpPr/p:nvPr/p:ph[@type="body"]]/p:txBody/a:p',namespaces=n)
    vals=[''.join(el.itertext()) for el in pars]
    assert vals==['Notes',*it['cues'],'','','Sources',*it['sources']]
    for val,par in zip(vals,pars):
        if val in ('Notes','Sources'):assert par.xpath('.//a:rPr[@b="1"]',namespaces=n)
        elif val: assert par.xpath('.//a:buChar',namespaces=n)
 print('All slide notes match')
 diff=[i for i in range(1,14) if sha(d/f'verify-{i:02d}.png')!=sha(d/f'final-{i:02d}.png')]
 print('Slides with changed render',diff)
 assert diff==[2]
shutil.copyfile(d/(nm+'.pdf'),dest/(nm+'.pdf'))
shutil.copyfile(d/'Hierarchy.png',dest/'School-hierarchy.png')
print('Files verified')
