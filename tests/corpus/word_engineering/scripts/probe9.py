import os,sys,re
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import render,part,OUT,SECT
R=lambda t:f'<w:r><w:t xml:space="preserve">{t}</w:t></w:r>'
# author comments on a clause starting mid-tag: range starts inside the split tag, ends outside
para='<w:p>'+R('{{ par')+'<w:commentRangeStart w:id="0"/><w:bookmarkStart w:id="5" w:name="ClauseA"/>'+R('ty }} shall pay')+'<w:commentRangeEnd w:id="0"/><w:r><w:commentReference w:id="0"/></w:r><w:bookmarkEnd w:id="5"/></w:p>'
cm='<w:comment w:id="0" w:author="Jane Partner" w:initials="JP">'+p("Check")+'</w:comment>'
src=os.path.join(OUT,'p9_src.docx'); build(src,para+SECT,comments=cm)
out,err=render(src,{'party':'Acme'},'p9_out.docx'); d=part(out,'word/document.xml')
print('err',err,'commentRangeStart',d.count('commentRangeStart'),'commentRangeEnd',d.count('commentRangeEnd'),'bookmarkStart',d.count('bookmarkStart'),'bookmarkEnd',d.count('bookmarkEnd'))
