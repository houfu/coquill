import os, sys
from docx import Document
base = sys.argv[1]
def save(name, build):
    d = os.path.join(base, name); os.makedirs(d, exist_ok=True)
    doc = Document(); build(doc); doc.save(os.path.join(d, name + ".docx"))

def split_runs(doc):
    p = doc.add_paragraph()
    for t in ["This agreement is between {", "{ party", "_name }", "} and ", "{{ counterparty_name }}", "."]:
        p.add_run(t)
    p2 = doc.add_paragraph()
    r = p2.add_run("{% if include_"); r.bold = True
    p2.add_run("warranty %}")
    doc.add_paragraph("Warranty: {{ warranty_terms }}")
    doc.add_paragraph("{% endif %}")
save("d1_split_runs", split_runs)

def p_tags(doc):
    doc.add_paragraph("{%p if jurisdiction_type == 'siac' %}")
    doc.add_paragraph("Arbitration seated in {{ seat_city }}.")
    doc.add_paragraph("{%p endif %}")
    doc.add_paragraph("{%p for party in parties_list %}")
    doc.add_paragraph("{{ party.name }}, incorporated in {{ party.place_of_incorporation }}")
    doc.add_paragraph("{%p endfor %}")
    doc.add_paragraph("Signed by {{ signatory_name }}")
save("d2_p_tags", p_tags)

def tr_tags(doc):
    t = doc.add_table(rows=3, cols=2)
    t.cell(0,0).text = "{%tr for item in line_items %}"
    t.cell(1,0).text = "{{ item.description }}"; t.cell(1,1).text = "{{ item.amount }}"
    t.cell(2,0).text = "{%tr endfor %}"
    doc.add_paragraph("Total {{ total_amount }}")
save("d3_tr_tags", tr_tags)

def smart(doc):
    doc.add_paragraph("{% if jurisdiction_type == “siac” %}")
    doc.add_paragraph("SIAC seat {{ seat_city }}")
    doc.add_paragraph("{% endif %}")
save("d4_smart_quotes", smart)

def header(doc):
    doc.sections[0].header.paragraphs[0].text = "Ref {{ matter_ref }}"
    doc.sections[0].footer.paragraphs[0].text = "Page footer {{ firm_name }}"
    doc.add_paragraph("Body {{ client_name }}")
save("d5_header_footer", header)

def nested_table(doc):
    outer = doc.add_table(rows=1, cols=1)
    inner = outer.cell(0,0).add_table(rows=1, cols=1)
    inner.cell(0,0).text = "{{ nested_cell_var }}"
    doc.add_paragraph("{{ body_var }}")
save("d6_nested_table", nested_table)
