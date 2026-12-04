"""The thesaurus as a structured XML database (data/tesauro.xml + data/tesauro.xsd).

Pure module (lxml + markupsafe, no Flask) so the website, the local editor
(transform/tesauro_editor.py) and the check scripts share one loader,
validator, renderer and writer.

    thes = load(path)                   # cached; reloads when the file changes
    problems = validate(path)           # [(level, message)]; level 'error' | 'warning'
    page = render_page(thes, concept_id, lang, resolve_source)
    write_tree(tree, path)              # stable, diff-friendly formatting
"""
import os
import re
import unicodedata
from collections import OrderedDict

from lxml import etree
from markupsafe import Markup, escape

XML_NS = '{http://www.w3.org/XML/1998/namespace}'
LANG = XML_NS + 'lang'

# The categories in use are defined in tesauro.xml itself (<categoryDefs>);
# this list only seeds a new file (migration) - edit the XML / editor to add more.
CATEGORIES = OrderedDict([
    ('geo', ('Término geográfico', 'Geographic term')),
    ('pol', ('Término político', 'Political term')),
    ('mil', ('Término militar', 'Military term')),
    ('rel', ('Término religioso', 'Religious term')),
    ('eco', ('Término económico', 'Economic term')),
    ('soc', ('Término social', 'Social term')),
    ('bio', ('Término biológico', 'Biological term')),
    ('dbc', ('Concepto de la base de datos', 'Database concept')),
    ('oth', ('Otro término', 'Other term')),
])
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.\-]*$')


def category_defs_element(defs=None):
    """<categoryDefs> element from {code: (es, en)}."""
    el = etree.Element('categoryDefs')
    for code, (es, en) in (defs or CATEGORIES).items():
        d = etree.SubElement(el, 'categoryDef', code=code)
        for lang, text in (('es', es), ('en', en)):
            if text:
                lab = etree.SubElement(d, 'label')
                lab.set(LANG, lang)
                lab.text = text
    return el

SECTION_TITLES = {
    'encyclopedic': ('Artículo', 'Article'),
    'database': ('En la base de datos', 'In the database'),
}

MAX_DIV_DEPTH = 3
REF_TARGETS = ('concept', 'territory', 'place', 'source', 'url', 'missing')

ENC = '/apps/enciclopedia'


def data_paths(app_root):
    d = os.path.join(app_root, 'data')
    return os.path.join(d, 'tesauro.xml'), os.path.join(d, 'tesauro.xsd')


# --------------------------------------------------------------------------
# model
# --------------------------------------------------------------------------
class Concept:
    def __init__(self, el):
        self.el = el
        self.id = el.get('id')
        self.status = el.get('status', 'published')
        self.labels = OrderedDict()
        for lab in el.findall('label'):
            self.labels.setdefault(lab.get(LANG), (lab.text or '').strip())
        self.alt_labels = [((a.text or '').strip(), a.get(LANG)) for a in el.findall('altLabel')]
        self.categories = [c.get('ref') for c in el.findall('categories/category')]
        self.broader = [b.get('ref') for b in el.findall('relations/broader')]
        self.sibling = [b.get('ref') for b in el.findall('relations/sibling')]
        self.related = [b.get('ref') for b in el.findall('relations/related')]
        self.sections = OrderedDict()
        for s in el.findall('section'):
            self.sections[(s.get('type'), s.get(LANG))] = s
        self.bibls = el.findall('bibliography/bibl')

    def label(self, lang='es'):
        return self.labels.get(lang) or self.labels.get('es') or next(iter(self.labels.values()), self.id)

    def has_text(self):
        return any(len(s) for s in self.sections.values())


class Thesaurus:
    def __init__(self, tree):
        self.tree = tree
        self.categories = OrderedDict()
        for d in tree.getroot().findall('categoryDefs/categoryDef'):
            labels = {l.get(LANG): (l.text or '').strip() for l in d.findall('label')}
            self.categories[d.get('code')] = (labels.get('es') or d.get('code'),
                                              labels.get('en') or labels.get('es') or d.get('code'))
        self.concepts = OrderedDict()
        for el in tree.getroot().findall('concept'):
            c = Concept(el)
            self.concepts[c.id] = c
        self.children_of = {}
        for c in self.concepts.values():
            for b in c.broader:
                self.children_of.setdefault(b, []).append(c.id)

    def get(self, cid):
        return self.concepts.get(cid)

    def lookup(self, slug):
        """Concept for a URL slug: exact id, case-insensitive id, or a label."""
        if slug in self.concepts:
            return self.concepts[slug]
        low = slug.lower()
        if low in self.concepts:
            return self.concepts[low]
        key = _fold(slug.replace('_', ' '))
        for c in self.concepts.values():
            if any(_fold(l) == key for l in c.labels.values()):
                return c
        return None

    def children(self, cid):
        return self.children_of.get(cid, [])

    def siblings(self, cid):
        c = self.concepts[cid]
        out = []
        for b in c.broader:
            out += [x for x in self.children(b) if x != cid]
        out += [s for s in c.sibling if s != cid]
        # also those that name me as their explicit sibling
        out += [x.id for x in self.concepts.values() if cid in x.sibling and x.id != cid]
        return _uniq(out)

    def related(self, cid):
        c = self.concepts[cid]
        out = list(c.related)
        out += [x.id for x in self.concepts.values() if cid in x.related and x.id != cid]
        return _uniq(out)

    def published(self):
        return [c for c in self.concepts.values() if c.status != 'draft']


_cache = {}


def load(path):
    """Parse (and cache by mtime) the thesaurus XML."""
    mtime = os.path.getmtime(path)
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    thes = Thesaurus(parse(path))
    _cache[path] = (mtime, thes)
    return thes


def parse(path):
    parser = etree.XMLParser(remove_blank_text=False, remove_comments=False)
    return etree.parse(path, parser)


# --------------------------------------------------------------------------
# validation
# --------------------------------------------------------------------------
_schemas = {}


def _schema(xsd_path):
    if xsd_path not in _schemas:
        _schemas[xsd_path] = etree.XMLSchema(etree.parse(xsd_path))
    return _schemas[xsd_path]


def validate(tree_or_path, xsd_path, source_exists=None):
    """Schema validation plus the rules XSD cannot express.
    Returns [(level, message)] with level 'error' or 'warning'.
    source_exists: optional callable(id) -> bool to check source references."""
    if isinstance(tree_or_path, str):
        try:
            tree = parse(tree_or_path)
        except etree.XMLSyntaxError as e:
            return [('error', 'XML syntax: %s' % e)]
    else:
        tree = tree_or_path
    out = []
    schema = _schema(xsd_path)
    if not schema.validate(tree):
        for e in schema.error_log:
            out.append(('error', 'line %s: %s' % (e.line, e.message)))
    root = tree.getroot()
    ids = {c.get('id') for c in root.findall('concept')}
    for c in root.findall('concept'):
        cid = c.get('id')
        where = 'concept %s' % cid
        langs = [l.get(LANG) for l in c.findall('label')]
        if 'es' not in langs:
            out.append(('error', '%s: no Spanish label' % where))
        if len(langs) != len(set(langs)):
            out.append(('error', '%s: two labels in the same language' % where))
        keys = [(s.get('type'), s.get(LANG)) for s in c.findall('section')]
        if len(keys) != len(set(keys)):
            out.append(('error', '%s: duplicate section %s' % (where, keys)))
        for rel in ('broader', 'sibling', 'related'):
            for r in c.findall('relations/' + rel):
                if r.get('ref') == cid:
                    out.append(('error', '%s: %s points to itself' % (where, rel)))
        for div in c.iter('div'):
            depth = len([a for a in div.iterancestors('div')]) + 1
            if depth > MAX_DIV_DEPTH:
                out.append(('error', '%s: heading nested %d levels deep (max %d): %s'
                            % (where, depth, MAX_DIV_DEPTH, _text(div.find('head'))[:60])))
        for r in c.iter('ref'):
            targets = [a for a in REF_TARGETS if r.get(a)]
            if len(targets) != 1:
                out.append(('error', '%s: link "%s" needs exactly one target, has %s'
                            % (where, _text(r)[:40], targets or 'none')))
            elif targets == ['missing']:
                out.append(('warning', '%s: unresolved link "%s" -> %s'
                            % (where, _text(r)[:40], r.get('missing'))))
            elif r.get('concept') and r.get('concept') not in ids:
                out.append(('error', '%s: link to unknown concept %s' % (where, r.get('concept'))))
        for b in c.findall('bibliography/bibl'):
            if not b.get('source') and not _text(b).strip():
                out.append(('error', '%s: empty bibliography entry' % where))
        if source_exists:
            for el in list(c.iter('bibl')) + list(c.iter('note')) + list(c.iter('ref')):
                sid = el.get('source')
                if sid and not source_exists(sid):
                    out.append(('error', '%s: unknown source id %s' % (where, sid)))
    # cycles in broader
    broader = {c.get('id'): [b.get('ref') for b in c.findall('relations/broader')]
               for c in root.findall('concept')}
    for start in broader:
        seen, stack = set(), list(broader[start])
        while stack:
            n = stack.pop()
            if n == start:
                out.append(('error', 'concept %s: broader relations form a cycle' % start))
                break
            if n in seen:
                continue
            seen.add(n)
            stack += broader.get(n, [])
    return out


# --------------------------------------------------------------------------
# rendering (XML -> HTML for the website)
# --------------------------------------------------------------------------
def slugify(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-') or 'h'


def _fold(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', s).strip().lower()


def _text(el):
    return '' if el is None else ''.join(el.itertext())


def _uniq(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


class _Ctx:
    def __init__(self, thes, lang, resolve_source):
        self.thes = thes
        self.lang = lang
        self.resolve_source = resolve_source
        self.notes = []          # rendered footnote bodies, in order
        self.used_ids = set()

    def heading_id(self, text):
        base = slugify(text)
        hid, n = base, 2
        while hid in self.used_ids:
            hid = '%s-%d' % (base, n)
            n += 1
        self.used_ids.add(hid)
        return hid


_HI = {'b': 'strong', 'i': 'em', 'u': 'u', 'mark': 'mark', 'sup': 'sup', 'sub': 'sub', 'code': 'code'}


def _media_url(url):
    if re.match(r'^(https?:)?//', url) or url.startswith('/'):
        return url
    return '%s/data/tesauro/%s' % (ENC, url)


def _href(el, ctx):
    if el.get('concept'):
        cid = el.get('concept')
        c = ctx.thes.get(cid)
        if c is None or c.status == 'draft':
            return None
        anchor = el.get('anchor')
        return '%s/tesauro/%s%s' % (ENC, cid, ('#' + slugify(anchor)) if anchor else '')
    if el.get('territory'):
        return '%s/territory/%s' % (ENC, el.get('territory'))
    if el.get('place'):
        return '%s/place/%s' % (ENC, el.get('place'))
    if el.get('source'):
        return '%s/fuentes/%s' % (ENC, el.get('source'))
    if el.get('url'):
        return el.get('url')
    return None


def _inline(el, ctx):
    """Render the content (text + children + tails) of an inline-bearing element."""
    parts = [escape(el.text or '')]
    for ch in el:
        if not isinstance(ch.tag, str):          # comment / PI
            parts.append(escape(ch.tail or ''))
            continue
        parts.append(_inline_el(ch, ctx))
        parts.append(escape(ch.tail or ''))
    return Markup('').join(parts)


def _inline_el(ch, ctx):
    tag = ch.tag
    if tag == 'hi':
        t = _HI.get(ch.get('rend'), 'span')
        return Markup('<%s>%s</%s>') % (Markup(t), _inline(ch, ctx), Markup(t))
    if tag == 'ref':
        inner = _inline(ch, ctx)
        href = _href(ch, ctx)
        if ch.get('missing'):
            return Markup('<span class="ref-missing">%s</span>') % inner
        if not href:
            return inner
        ext = ' class="external-link" rel="noopener"' if ch.get('url') else ''
        return Markup('<a href="%s"%s>%s</a>') % (href, Markup(ext), inner)
    if tag == 'note':
        body = _inline(ch, ctx)
        if ch.get('source'):
            body = body + _note_source(ch, ctx)
        ctx.notes.append(body)
        n = len(ctx.notes)
        return Markup('<sup class="footnote-ref"><a href="#fn-%d" id="fnref-%d">%d</a></sup>') % (n, n, n)
    if tag == 'q':
        return Markup('&ldquo;%s&rdquo;') % _inline(ch, ctx)
    if tag == 'lb':
        return Markup('<br>')
    if tag == 'graphic':
        w = (' width="%s"' % int(ch.get('width'))) if ch.get('width') else ''
        return Markup('<img src="%s" alt="%s" loading="lazy"%s>') % (
            _media_url(ch.get('url')), ch.get('alt') or '', Markup(w))
    return _inline(ch, ctx)


def _note_source(el, ctx):
    sid = el.get('source')
    label = sid
    if ctx.resolve_source:
        res = ctx.resolve_source(sid)
        if res:
            label = res.get('short') or sid
    loc = el.get('loc')
    sep = Markup(' ') if _text(el).strip() else Markup('')
    return sep + Markup('<a href="%s/fuentes/%s">%s</a>%s') % (
        ENC, sid, label, (', ' + loc) if loc else '')


def _blocks(parent, ctx, depth, base_level):
    out = []
    for ch in parent:
        if not isinstance(ch.tag, str):
            continue
        tag = ch.tag
        if tag == 'p':
            out.append(Markup('<p>%s</p>') % _inline(ch, ctx))
        elif tag == 'list':
            out.append(_list(ch, ctx))
        elif tag == 'table':
            rows = []
            for row in ch.findall('row'):
                cells = []
                for cell in row.findall('cell'):
                    t = 'th' if cell.get('role') == 'head' else 'td'
                    span = ''
                    if cell.get('cols'):
                        span += ' colspan="%d"' % int(cell.get('cols'))
                    if cell.get('rows'):
                        span += ' rowspan="%d"' % int(cell.get('rows'))
                    cells.append(Markup('<%s%s>%s</%s>') % (Markup(t), Markup(span),
                                                             _inline(cell, ctx), Markup(t)))
                rows.append(Markup('<tr>%s</tr>') % Markup('').join(cells))
            out.append(Markup('<div class="table-wrapper"><table>%s</table></div>')
                       % Markup('').join(rows))
        elif tag == 'quote':
            out.append(Markup('<blockquote>%s</blockquote>') % _blocks(ch, ctx, depth, base_level))
        elif tag == 'box':
            out.append(Markup('<aside class="tesauro-box">%s</aside>') % _blocks(ch, ctx, depth, base_level))
        elif tag == 'div':
            head = ch.find('head')
            level = min(base_level + depth, 6)
            hid = ctx.heading_id(_text(head))
            out.append(Markup('<section class="tesauro-div"><h%d id="%s">%s</h%d>%s</section>') % (
                level, hid, _inline(head, ctx) if head is not None else '', level,
                _blocks(ch, ctx, depth + 1, base_level)))
        elif tag == 'head':
            continue
    return Markup('').join(out)


def _list(el, ctx):
    tag = Markup('ol' if el.get('type') == 'ordered' else 'ul')
    items = []
    for it in el.findall('item'):
        items.append(Markup('<li>%s</li>') % _inline_with_lists(it, ctx))
    return Markup('<%s>%s</%s>') % (tag, Markup('').join(items), tag)


def _inline_with_lists(el, ctx):
    parts = [escape(el.text or '')]
    for ch in el:
        if not isinstance(ch.tag, str):
            parts.append(escape(ch.tail or ''))
            continue
        parts.append(_list(ch, ctx) if ch.tag == 'list' else _inline_el(ch, ctx))
        parts.append(escape(ch.tail or ''))
    return Markup('').join(parts)


def render_page(thes, cid, lang, resolve_source=None):
    """Everything a concept page needs, as plain data + safe HTML.

    resolve_source(id) -> {'html': Markup full citation, 'short': str} or None.
    """
    c = thes.get(cid)
    ctx = _Ctx(thes, lang, resolve_source)

    def link(x):
        cc = thes.get(x)
        if cc is None or cc.status == 'draft':
            return None
        return {'id': x, 'label': cc.label(lang), 'url': '%s/tesauro/%s' % (ENC, x)}

    def links(ids):
        return [l for l in (link(x) for x in ids) if l]

    sections, fallback = [], False
    for stype in ('encyclopedic', 'database'):
        el = c.sections.get((stype, lang))
        if el is None and lang != 'es':
            el = c.sections.get((stype, 'es'))
            fallback = fallback or el is not None
        if el is None or not len(el):
            continue
        # The encyclopedic text carries no section heading: its top-level
        # headings are h2. The database section gets an h2 title, its
        # headings start at h3.
        base = 1 if stype == 'encyclopedic' else 2
        sections.append({
            'type': stype,
            'title': SECTION_TITLES[stype][0 if lang == 'es' else 1] if stype != 'encyclopedic' else '',
            'html': _blocks(el, ctx, 1, base),
        })

    bibliography = []
    for b in c.bibls:
        sid = b.get('source')
        if sid:
            res = resolve_source(sid) if resolve_source else None
            html = res['html'] if res else Markup('<span class="ref-missing">%s</span>') % sid
            if b.get('loc'):
                html = html + Markup(', %s') % b.get('loc')
            bibliography.append({'html': html, 'source': sid if res else None,
                                 'url': '%s/fuentes/%s' % (ENC, sid) if res else None})
        else:
            bibliography.append({'html': _inline(b, ctx), 'source': None, 'url': None})

    return {
        'id': c.id,
        'label': c.label(lang),
        'label_es': c.label('es'),
        'alt_labels': [a for a, l in c.alt_labels if l in (lang, 'es')],
        'status': c.status,
        'categories': [{'code': k, 'label': thes.categories[k][0 if lang == 'es' else 1]}
                       for k in c.categories if k in thes.categories],
        'broader': links(c.broader),
        'children': links(sorted(thes.children(cid), key=lambda x: _fold(thes.get(x).label(lang)))),
        'siblings': links(sorted(thes.siblings(cid), key=lambda x: _fold(thes.get(x).label(lang)))),
        'related': links(thes.related(cid)),
        'sections': sections,
        'spanish_fallback': fallback,
        'footnotes': ctx.notes,
        'bibliography': bibliography,
    }


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------
# Elements whose children are structural (never mixed text): safe to indent.
STRUCTURAL = {'thesaurus', 'categoryDefs', 'categoryDef', 'concept', 'categories', 'relations', 'section', 'div',
              'list', 'table', 'row', 'quote', 'box', 'bibliography'}


def _indent(el, level=0):
    if el.tag not in STRUCTURAL or not len(el):
        return
    pad = '\n' + '  ' * (level + 1)
    if el.text is None or not el.text.strip():
        el.text = pad
    for ch in el:
        _indent(ch, level + 1)
        if ch.tail is None or not ch.tail.strip():
            ch.tail = pad
    last = el[-1]
    if last.tail is None or not last.tail.strip():
        last.tail = '\n' + '  ' * level


def write_tree(tree, path):
    root = tree.getroot()
    root.text = '\n'
    for c in root:
        c.tail = '\n\n'
        _indent(c, 0)
    if len(root):
        root[-1].tail = '\n'
    data = etree.tostring(tree, xml_declaration=True, encoding='UTF-8')
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
        if not data.endswith(b'\n'):
            f.write(b'\n')
    os.replace(tmp, path)
    _cache.pop(path, None)
