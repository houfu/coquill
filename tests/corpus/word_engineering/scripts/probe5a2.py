import os,sys
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import render,part,OUT,SECT
def tbl(inner): return '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tblGrid><w:gridCol w:w="4000"/></w:tblGrid>'+inner+'</w:tbl>'
cell=tbl('<w:tr><w:tc>'+p("{%p if y %}")+p("Only text")+p("{%p endif %}")+'</w:tc></w:tr>')
src=os.path.join(OUT,'p5a2_src.docx'); build(src,cell+p("after")+SECT)
out,err=render(src,{'y':False},'p5a2_out.docx'); print('emptycell',err, '<w:tc/>' in part(out,'word/document.xml'))
rows=tbl('<w:tr><w:tc>'+p("Heading")+'</w:tc></w:tr>')
rowless=tbl(p("{%tr if y %}").replace('<w:p>','<w:tr><w:tc><w:p>').replace('</w:p>','</w:p></w:tc></w:tr>')+'<w:tr><w:tc>'+p("Row")+'</w:tc></w:tr>'+p("{%tr endif %}").replace('<w:p>','<w:tr><w:tc><w:p>').replace('</w:p>','</w:p></w:tc></w:tr>'))
src=os.path.join(OUT,'p5d_src.docx'); build(src,rowless+p("after")+SECT)
out,err=render(src,{'y':False},'p5d_out.docx'); d=part(out,'word/document.xml'); print('rowless',err,'w:tr count',d.count('<w:tr'))
