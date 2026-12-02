import os,sys,re
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import render,part,OUT,SECT
bm='<w:p w14:paraId="1A2B3C4D" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"><w:bookmarkStart w:id="7" w:name="_Ref123456"/><w:r><w:t xml:space="preserve">Milestone {{ m.n }}</w:t></w:r><w:bookmarkEnd w:id="7"/></w:p>'
body=p("{%p for m in ms %}")+bm+p("{%p endfor %}")+SECT
src=os.path.join(OUT,'p8_src.docx'); build(src,body)
out,err=render(src,{'ms':[{'n':1},{'n':2},{'n':3}]},'p8_out.docx'); d=part(out,'word/document.xml')
print('err',err,'bookmark names',re.findall(r'w:name="([^"]+)"',d),'ids',re.findall(r'bookmarkStart w:id="(\d+)"',d),'paraIds',re.findall(r'paraId="([^"]+)"',d))
