from pypdf import PdfReader,PdfWriter
from pypdf.generic import ContentStream
from pathlib import Path
import shutil,sys
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
d=Path(__file__).parent
fonts=d/'fonts'
fonts.mkdir(exist_ok=True)
for weight,style in [(700,'Bold'),(400,'Regular')]:
    f=TTFont(d/'JosefinSans.ttf')
    sf=instantiateVariableFont(f,{'wght':weight},updateFontNames=True)
    sf.save(fonts/('JosefinSans-'+style+'.ttf'))
    src=Path('mobile/node_modules/@expo-google-fonts/inter')
    shutil.copy(src/f'{weight}{style}'/f'Inter_{weight}{style}.ttf',fonts/f'Inter-{style}.ttf')
pdf=PdfReader('/Users/adityalanka/Downloads/Cerbyl_Presentation.pdf')
out=PdfWriter()
for i in (1,4,10,11,15):
    page=out.add_page(pdf.pages[i-1])
    stream=ContentStream(page.get_contents(),out)
    stream.operations=[(o,k) for o,k in stream.operations if k not in (b'TJ',b'Tj')]
    page.replace_contents(stream)
    page.pop('/Annots',None)
out.write(d/'artwork.pdf')

