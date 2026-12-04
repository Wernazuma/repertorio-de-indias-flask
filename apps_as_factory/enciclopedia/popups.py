"""Content of the "More" popups on place and territory pages.

Each popup shows, in this order:
  1. the label and ID of the record,
  2. the value(s) of the item in question (e.g. categoria AND categoria_esp),
  3. its chronology as  START, START_ex; END_, END_ex  (the _ex qualifiers link
     to the thesaurus page on chronology),
  4. its source, linked to the source page when it resolves to one.

`more_popup(kind, row, **ctx)` returns a JSON-ready dict rendered by
showRawRow() in enc_base.html: {"rows": [{"k": label, "parts": [{"t": text,
"href": url?}, ...]}, ...]}. Labels follow the viewer's language.
"""
from flask import url_for

from i18n import resolve_locale

# field / row key -> (es, en)
_LABELS = {
    'label': ('Nombre', 'Label'), 'id': ('ID', 'ID'),
    'place': ('Lugar', 'Place'), 'territory': ('Territorio', 'Territory'),
    'nombre': ('Nombre atestiguado', 'Attested name'), 'santo': ('Santo', 'Saint'),
    'categoria': ('Categoría', 'Category'), 'categoria_esp': ('Categoría específica', 'Specific category'),
    'parcialidad': ('Parcialidad', 'Parcialidad'),
    'iglesia_cat': ('Categoría eclesiástica', 'Church category'),
    'servido_por': ('Servido por', 'Served by'), 'curato_generico': ('Curato genérico', 'Generic parish'),
    'tipo': ('Tipo', 'Type'), 'Nivel': ('Nivel', 'Level'),
    'Tipo': ('Tipo', 'Type'), 'Cardinalidad': ('Cardinalidad', 'Cardinality'), 'Rango': ('Rango', 'Rank'),
    'Orden': ('Orden', 'Order'), 'Nota': ('Nota', 'Note'),
    'chrono': ('Cronología', 'Chronology'), 'fuente': ('Fuente', 'Source'),
}

# kind -> (value fields, (start, start_ex, end, end_ex), source field)
_SPECS = {
    'name':        (['nombre', 'santo'], ('start', 'start_ex', 'end_', 'end_ex'), 'fuente_ID'),
    'category':    (['categoria', 'categoria_esp', 'parcialidad'],
                    ('start', 'start_ex', 'end_', 'end_ex'), 'fuente_ID'),
    'church':      (['iglesia_cat', 'servido_por', 'curato_generico'],
                    ('start', 'start_ex', 'end_', 'end_ex'), 'fuente_ID'),
    'dependent':   (['categoria', 'categoria_especial'],
                    ('start', 'start_ex', 'end_', 'end_ex'), 'fuente_ID'),
    # Cabeceras-Entidades: the capital function uses the C_ chronology.
    'capital':     (['tipo', 'Nivel'], ('C_START', 'C_Start_ex', 'C_END_', 'C_END_ex'), 'fuente_ID'),
    'institution': (['Tipo', 'Cardinalidad', 'Rango', 'Orden', 'Nota'],
                    ('START_', 'START_ex', 'END_', 'END_ex'), 'Fuente'),
    'instance':    (['tipo'], ('START', 'START_ex', 'END', 'END_ex'), 'Fuente'),
    'partof':      (['polygon_tipo', 'Nivel'], ('overlap_start', None, 'overlap_end', None), None),
}
_LABELS['categoria_especial'] = _LABELS['categoria_esp']
_LABELS['polygon_tipo'] = _LABELS['tipo']

_EMPTY = {'', '[-]', 's.d.', 'desconocida', 'none', 'null'}
# Flags whose "No" carries no information in a popup.
_SKIP_NO = {'parcialidad'}


def _lbl(key, lang):
    es, en = _LABELS.get(key, (key, key))
    return en if lang == 'en' else es


def _val(row, key):
    v = row.get(key) if key else None
    v = '' if v is None else str(v).strip()
    return '' if v.lower() in _EMPTY else v


def _source_part(ref):
    """Link the source to its page when it resolves in the source table."""
    from .routes import _find_source          # lazy: routes imports this module
    src, _dup = _find_source(ref)
    if src is None:
        return {'t': ref}
    return {'t': ref, 'href': url_for('enciclopedia.source_detail', source_id=ref)}


def _chrono_parts(row, keys):
    start, start_ex, end, end_ex = keys
    chrono = url_for('enciclopedia.tesauro_detail', term='cronologia')
    parts = []
    for i, (y, ex) in enumerate(((start, start_ex), (end, end_ex))):
        if i:
            parts.append({'t': '; '})
        parts.append({'t': _val(row, y) or '?'})
        exv = _val(row, ex)
        if exv:
            parts.append({'t': ', '})
            parts.append({'t': exv, 'href': chrono})
    return parts


def more_popup(kind, row, label=None, ident=None, label_key='label', extra=None):
    """Popup content for one row. `label` / `ident` override the record's own
    label and ID; `extra` is a list of (label_key, text, href) rows shown after
    the ID (e.g. the related territory of a capital)."""
    lang = resolve_locale()
    values, chrono, source = _SPECS[kind]
    rows = []
    if label:
        rows.append({'k': _lbl(label_key, lang), 'parts': [{'t': label}]})
    if ident:
        rows.append({'k': _lbl('id', lang), 'parts': [{'t': ident}]})
    for key, text, href in (extra or []):
        if text:
            rows.append({'k': _lbl(key, lang), 'parts': [dict({'t': text}, **({'href': href} if href else {}))]})
    for key in values:
        v = _val(row, key)
        if v and not (key in _SKIP_NO and v.lower() == 'no'):
            rows.append({'k': _lbl(key, lang), 'parts': [{'t': v}]})
    rows.append({'k': _lbl('chrono', lang), 'parts': _chrono_parts(row, chrono)})
    ref = _val(row, source)
    if ref:
        rows.append({'k': _lbl('fuente', lang), 'parts': [_source_part(ref)]})
    return {'rows': rows}
