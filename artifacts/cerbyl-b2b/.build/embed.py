from pathlib import Path
import zipfile, struct, json, sys
from lxml import etree as E
from fontTools.ttLib import TTFont
d=Path(__file__).parent
# PowerPoint stores editable TrueType faces as uncompressed Embedded OpenType streams.
def fontpart(path):
    tt=TTFont(path)
    os=tt['OS/2']
    assert os.fsType==0
    t=path.read_bytes()
    pan=bytes(vars(os.panose).values())
    assert len(pan)==10
    tail=bytearray()
    for i in (1,2,5,4):
        v=tt['name'].getDebugName(i).encode('utf-16le')
        tail+=struct.pack('<HH',0,len(v))+v
    tail+=bytes(4)
    head=struct.pack('<4I10sBBIHH7I16x',80+len(tail)+len(t),len(t),0x20001,0,pan,1,0,os.usWeightClass,os.fsType,0x504C,*[getattr(os,'ulUnicodeRange'+str(i)) for i in range(1,5)],os.ulCodePageRange1,os.ulCodePageRange2,tt['head'].checkSumAdjustment)
    assert len(head)==80
    return struct.pack('<I',len(head)+len(tail)+len(t))+head[4:]+tail+t
P='{http://schemas.openxmlformats.org/presentationml/2006/main}'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
xml=lambda node:E.tostring(node,xml_declaration=True,encoding='UTF-8',standalone=True)
with zipfile.ZipFile(d/'native.pptx') as z:
    f={n:z.read(n) for n in z.namelist()}
f['docProps/core.xml']=f['docProps/core.xml'].replace(b'Walnut Exporter',b'Cerbyl').replace(b'>Presentation<',b'>Cerbyl for schools and centres<')
pres='ppt/presentation.xml'
rels='ppt/_rels/presentation.xml.rels'
types='[Content_Types].xml'
root=E.fromstring(f[pres])
r=E.fromstring(f[rels])
c=E.fromstring(f[types])
c.insert(0,E.Element('{'+c.nsmap[None]+'}Default',Extension='fntdata',ContentType='application/x-fontdata'))
root.set('embedTrueTypeFonts','1')
root.set('saveSubsetFonts','0')
lst=E.SubElement(root,P+'embeddedFontLst',nsmap={'r':R})
num=0
for family in ['Inter','Josefin Sans']:
    item=E.SubElement(lst,P+'embeddedFont')
    E.SubElement(item,P+'font',typeface=family,charset='0')
    for style in ['Regular','Bold']:
        num+=1
        fname='fonts/font%d.fntdata'%num
        rid='FontFace%d'%num
        f['ppt/'+fname]=fontpart(d/'fonts'/(family.replace(' ','')+'-'+style+'.ttf'))
        E.SubElement(r,'{'+r.nsmap[None]+'}Relationship',Id=rid,Type=R+'/font',Target=fname)
        E.SubElement(item,P+style.lower(),{'{'+R+'}id':rid})
f[pres],f[rels],f[types]=xml(root),xml(r),xml(c)
with zipfile.ZipFile(d/'candidate.pptx','w',zipfile.ZIP_DEFLATED) as z:
    for name,blob in f.items():z.writestr(name,blob)
print('Embedded four font faces in candidate.pptx')

