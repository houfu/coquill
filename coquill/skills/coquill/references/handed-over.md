# A template or an earlier document the user hands over

Read this when the user gives you the document to work from: an attached file, a path, or text pasted into the conversation. Do not run `find` for it and do not ask for it to be put in `templates/`. `...` is the engine prefix from `SKILL.md`. Pasted text is saved to a file first (`.md` for Markdown, `.txt` otherwise), exactly as given.

Which route: text with `{{ }}` tags is a template. A completed earlier document (a signed letter, last year's agreement) is an earlier document. A blank form with brackets, or several precedents to turn into something reusable, is authoring: `references/authoring.md`.

## A template: `start <file>`

```
... start ./client_form.docx <<'COQUILL_END'
!from file:instructions.md
client_name: Baker & Finch Energy LLP
!end
COQUILL_END
```

A `.docx`, `.md` or `.txt` file with tags. The engine copies or converts it and never changes the user's file. From there it is an ordinary job (`set`, `finish`). Nobody approved the template, so the response warns (PCK007): tell the user. A template given as text also gets its document back as text (`outputs: md`). An error that the file has no tags means it is an earlier document.

## An earlier document: `adapt <file>`, then `start`

Say first: this is a draft made from their document, not from an approved template, and it stays a draft until someone signs it off.

Name exact text of the document and what becomes of it. You never retype the document, and the engine never takes one from you: every word of the result that is not a recorded answer is a word of the document.

```
... adapt ./demand_2025.docx <<'COQUILL_END'
name: demand_letter
replace:
  - {find: "Flax Cove Instruments Pte. Ltd.", field: creditor_name}
  - {find: "14 calendar days", field: payment_period}
remove:
  - "Our client will seek interest and costs."
optional:
  - {find: "Please quote the invoice number.", field: include_quote_line}
  - {find: "Less credit note", field: include_credit_row, row: true}
insert:
  - {after: "fell due on 12 July 2025.", field: reminder_sentence}
!end
COQUILL_END
```

- `find` and `after` are text copied from the document, inside one paragraph or table cell. Every occurrence is taken; `occurrence: 2` picks one. Keep each as short as the change needs: a name, a date, an amount; a whole sentence only when the user wants that sentence reworded.
- `replace` makes a field. `remove` deletes. `optional` makes a yes/no field that keeps or drops the text (`row: true`: the whole table row). `insert` makes an optional field for added text after `after`.
- Field names are roles in lower case (`creditor_name`, not `party1`). One field may replace several texts that will always hold the same answer.
- A `rejected:` line names an entry that is not in the document as written: fix it and send the whole body again. Nothing is written until every entry fits.

The response lists every change (`change:`) and ends with `start: <path>`. Check every `xN`: one field now stands at N places, which is wrong when two different facts only happened to match (a delivery date and an invoice date on the same day); split them with `occurrence` and send the body again. Relay the changes, then `start` that path with the values. Follow every rule in `SKILL.md`: a value the user gave is `!from user` or `!from file:<name>`; wording you composed is `!from suggested` and needs the user's yes. Outputs are named `_DRAFT` until `signoff`.

What it cannot do: add or reorder clauses, add table rows, or merge two earlier documents. For those, say so; the user edits the document first, or a template is authored.

To continue such a draft in another session, send the same `adapt` again, then `... resume <file> --template <path>` with the job file and that `start:` path.

## One turn, no questions

When the request rules out questions: `start` with what you were given, then `finish <job> --draft`. Values the user gave are `!from user` or `!from file:<name>`. Wording you composed is `!from suggested`: with nobody to say yes, it prints as `[PENDING: …]`, and that is the honest result. Never mark your own wording as the user's to make a gap disappear. An answers file for `fill <file> --answers F` holds only values the user gave, because `fill` records every line as given.

Report what was produced, each `[PENDING: …]` gap with the wording you would suggest for it, and anything you see that the document cannot settle.
