import os,sys,re
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import render,part,OUT,SECT
NUM='<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="3"/></w:numPr></w:pPr>'
src=os.path.join(OUT,'p3c_src.docx'); build(src,p("The Client is {{ a }}.",NUM)+SECT)
for v in ("Acme\aLtd","Acme\fLtd","Acme\nLtd","Acme\x0bLtd","Acme\x0cLtd"):
    out,err=render(src,{'a':v},'p3c_out.docx')
    d=part(out,'word/document.xml') if not err else ''
    print(repr(v),'err=',err,'| paragraphs:',d.count('<w:p>')+d.count('<w:p '),'numbered paras:',d.count('<w:numPr>'),'page breaks:',d.count('w:type="page"'),'w:br:',d.count('<w:br/>'))
