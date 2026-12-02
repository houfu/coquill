import os,sys,zipfile,shutil
sys.path.insert(0,os.path.dirname(__file__))
from mk import build,p
from probes import OUT,SECT
from docxtpl import DocxTemplate
src=os.path.join(OUT,'p10.docx'); build(src,p("Hi {{ x }}")+SECT)
for kind,ct in [('dotx','application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml'),('docm','application/vnd.ms-word.document.macroEnabled.main+xml')]:
    dst=os.path.join(OUT,f'p10.{kind}')
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst,'w') as zo:
        for i in zi.infolist():
            b=zi.read(i.filename)
            if i.filename=='[Content_Types].xml': b=b.replace(b'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml',ct.encode())
            zo.writestr(i,b)
    try:
        t=DocxTemplate(dst); t.render({'x':'a'}); t.save(dst+'.out.docx')
        ctout=zipfile.ZipFile(dst+'.out.docx').read('[Content_Types].xml').decode()
        print(kind,'rendered; output main content type still', 'template' if 'template.main' in ctout else 'macroEnabled' if 'macroEnabled' in ctout else 'document')
    except Exception as e: print(kind,'ERR',type(e).__name__,str(e)[:150])
