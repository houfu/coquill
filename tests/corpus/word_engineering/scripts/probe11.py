import os,sys
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import render,part,text,OUT,SECT,SECT_LAND,strict_env
from docxtpl import DocxTemplate
import jinja2
# footer shared by two sections; payload value
FT='<w:pPr><w:sectPr><w:footerReference w:type="default" r:id="rFt"/><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/></w:sectPr></w:pPr>'
SECT2='<w:sectPr><w:footerReference w:type="default" r:id="rFt"/><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
src=os.path.join(OUT,'p11_src.docx'); build(src,p("Body",FT)+SECT2,footer=p("Ref {{ party }}"))
out,err=render(src,{'party':'Acme {{ 7*7 }} Ltd'},'p11_out.docx')
print('shared footer, 2 sections: err',err,'footer=',repr(text(part(out,'word/footer1.xml'))))
# endnote with a distinct variable name: does get_undeclared see it?
en='<w:endnote w:id="1">'+p("Endnote {{ en_only }}")+'</w:endnote>'
src2=os.path.join(OUT,'p11b_src.docx'); build(src2,p("Body {{ body_only }}")+SECT,endnotes=en)
print('undeclared with distinct endnote var:',DocxTemplate(src2).get_undeclared_template_variables(jinja2.Environment()))
