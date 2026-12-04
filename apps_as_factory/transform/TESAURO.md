# Thesaurus (tesauro): XML database, editor, checks

All thesaurus content lives in **`data/tesauro.xml`** (one `<concept>` per term),
validated by **`data/tesauro.xsd`**. The website renders the concept pages from it
(`enciclopedia/tesauro_xml.py`, templates `tesauro_index.html` / `tesauro_detail.html`).
The old `data/tesauro/*.html` pages and `data/tesauro.csv` were only the migration's input.

## Day-to-day: edit texts

1. Double-click `apps_as_factory\tesauro_editor.bat` (or run `py -3.9 transform/tesauro_editor.py`).
   The editor opens at http://127.0.0.1:5001. It runs only on this computer.
2. Pick a concept on the left, edit, **Guardar** (Ctrl+S). The editor saves only if the
   whole file still validates. If it doesn't, it shows the error and nothing is written.
3. Commit `data/tesauro.xml` with GitHub Desktop (on `main`, as usual).

Editor notes:
- **T1/T2/T3** are heading levels (h2/h3/h4 on the site). **¹ Nota** inserts a footnote
  at the cursor (after the selection). Notes are numbered automatically, and you can cite
  a source from the source table inside a note (click into the note → *elegir fuente*).
- **→ Concepto / Territorio / Lugar / Fuente / URL** link the selected text. Click a link
  to change or remove it.
- Bibliography: *+ Fuente de la tabla* (rendered from `data/fuentes.csv` as a full
  citation) or *+ Cita como texto*.
- Parents, explicit siblings and related terms are entered as tags. Children and siblings
  that share a parent are **derived** automatically: set the parent on the child.
- Changing the ID renames the concept and updates every reference to it.
- **XML** opens the raw XML of one concept for special cases. It is validated too.
- **Vista previa** shows the page as the site renders it. **En el sitio** opens it on the
  local dev server (port 5000) if that is running.

## One-off migration (already done)

    py -3.9 transform/tesauro_html_to_xml.py --force      # rebuild tesauro.xml from the HTML pages
    py -3.9 transform/tesauro_html_to_xml.py --relations-only

`--force` overwrites everything, including edits made in the editor. Use it only
before editing has started. `--relations-only` re-imports categories and relations into
the existing XML and keeps all texts. New IDs in the CSV are not added that way; add
them in the editor.

Relations and categories are read from `data/tesauro.csv`, or from an optional
`data/tesauro_relaciones.csv` whose rows win. Columns are recognised by their header,
and a header may repeat:

    ID;termino-es;term-en;parents;parents;related to;;;;;;
    fuerte;Fuerte;Fort;localidad/poblacion;tipos_de_asentamientos;;;;geo;;mil;

- `parents`: several parents per cell separated by `/`, or spread over several columns.
- `related to`: same format. Store a relation on one side only, usually the narrower or
  more obscure term. The site shows related terms on both pages, children on the parent,
  and siblings (terms that share a parent) automatically.
- Columns with an empty header: one main-category code per cell.

**Main categories** are defined at the top of `tesauro.xml` (`<categoryDefs>`):
`geo` geographic, `pol` political, `mil` military, `rel` religious, `eco` economic,
`dbc` database concept, plus `soc`, `bio` and `oth`. Add a new code in the editor
(**+ categoría** next to the checkboxes) before you use it in the CSV. Unknown codes are
reported and ignored.

Reports: `transform/tesauro_migration_report.md` (everything not mapped 1:1, plus a
word-by-word loss check) and `transform/tesauro_review.md` (tables, quotes, boxes,
images, unresolved links in the old pages, with the heading they sit under).

## Checks

    py -3.9 transform/tesauro_validate.py         # schema + rules only (fast)
    py -3.9 transform/tesauro_check.py            # + every page renders (es/en) and every link resolves
    py -3.9 transform/tesauro_editor_convert.py   # editor round-trip: opening + saving changes nothing

Unresolved old wiki links are kept as `<ref missing="…">`. They render as plain text and
are listed as warnings, not errors.
