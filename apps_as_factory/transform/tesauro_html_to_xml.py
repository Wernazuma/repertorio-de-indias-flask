"""One-off migration: data/tesauro/*.html + data/tesauro.csv
(+ optional data/tesauro_relaciones.csv)  ->  data/tesauro.xml

Run from apps_as_factory:

    py -3.9 transform/tesauro_html_to_xml.py            # refuses to overwrite an existing tesauro.xml
    py -3.9 transform/tesauro_html_to_xml.py --force    # overwrite (loses edits made in the editor!)
    py -3.9 transform/tesauro_html_to_xml.py --relations-only
        # only re-import categories + relations from the CSV into the existing
        # tesauro.xml; all texts (also those edited in the editor) are kept

Relations / categories come from extra columns in data/tesauro.csv itself
and/or from data/tesauro_relaciones.csv (';'-separated, utf-8; its rows win).
Columns are recognised by their header (case-insensitive) and may repeat:

    parents / parent / broader     -> parent(s)        several: a/b  or repeat the column
    related to / related           -> related term(s)
    sibling(s), children / hijos   -> optional (children become the child's parent)
    (empty header) / categoria     -> one main-category code per cell (geo, pol, mil, ...)

    ID;termino-es;term-en;parents;parents;related to;;;
    alcaldia_mayor;Alcaldía mayor;Alcaldia mayor;;entidades_administrativas;;geo;pol;

Several values in one cell are separated by '/' (also ',' or '|').
Category codes must be defined in <categoryDefs> (tesauro_xml.CATEGORIES seeds
a new file; add new codes in the editor). Old long names ("geográfico") are
mapped to the codes.

Everything that cannot be mapped 1:1 is written to
transform/tesauro_migration_report.md (and, where it concerns a place in the
text, as an XML comment <!-- MIGRATION: ... --> next to it). Nothing is dropped
without a report line.
"""
import argparse
import copy
import csv
import os
import re
import sys
import unicodedata
from collections import OrderedDict

import lxml.html
from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
DATA = os.path.join(APP, 'data')
sys.path.insert(0, os.path.join(APP, 'enciclopedia'))
import tesauro_xml as tx  # noqa: E402

XML_PATH, XSD_PATH = tx.data_paths(APP)
REPORT = os.path.join(HERE, 'tesauro_migration_report.md')
LANG = tx.LANG

CATEGORY_ALIASES = {
    'database': 'dbc', 'base de datos': 'dbc', 'db': 'dbc', 'bd': 'dbc',
    'geographic': 'geo', 'geografico': 'geo', 'political': 'pol', 'politico': 'pol',
    'military': 'mil', 'militar': 'mil', 'religious': 'rel', 'religioso': 'rel',
    'economic': 'eco', 'economico': 'eco', 'social': 'soc', 'biological': 'bio',
    'biologico': 'bio', 'other': 'oth', 'otro': 'oth',
}
COLUMN_KINDS = {
    'parents': 'broader', 'parent': 'broader', 'broader': 'broader', 'padre': 'broader', 'padres': 'broader',
    'related to': 'related', 'related': 'related', 'relacionados': 'related', 'relacionado': 'related',
    'sibling': 'sibling', 'siblings': 'sibling', 'hermanos': 'sibling',
    'children': 'children', 'child': 'children', 'hijos': 'children',
    '': 'categories', 'categoria': 'categories', 'categorias': 'categories', 'category': 'categories',
    'categories': 'categories', 'cat': 'categories',
}
LEMMA_COLUMNS = {'id', 'termino-es', 'term-en'}

BIBLIO_HEAD = re.compile(r'^\s*(bibliograf|referencias|literatura|fuentes y bibliograf)', re.I)
FOOTNOTE_BACKREF = 'footnote-backref'


def fold(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', s).strip().lower()


def read_csv(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f, delimiter=';'))


def split_multi(v):
    return [x.strip() for x in re.split(r'[/,|@]', v or '') if x.strip()]


def read_relation_table(path, report, idset=None):
    """{ID: {'broader': [...], 'related': [...], 'sibling': [...], 'children': [...],
    'categories': [...]}} read positionally, so repeated / empty headers work."""
    with open(path, encoding='utf-8-sig') as f:
        rows = list(csv.reader(f, delimiter=';'))
    if not rows:
        return {}
    header = [fold(h) for h in rows[0]]
    if 'id' not in header:
        report.general.append('%s: no ID column; ignored' % os.path.basename(path))
        return {}
    id_col = header.index('id')
    kinds = []
    for h in header:
        k = COLUMN_KINDS.get(h)
        if k is None and h not in LEMMA_COLUMNS:
            report.general.append('%s: column `%s` not recognised; ignored' % (os.path.basename(path), h))
        kinds.append(k)
    out = {}
    for row in rows[1:]:
        cid = row[id_col].strip() if len(row) > id_col else ''
        if not cid:
            continue
        if idset is not None and cid not in idset:
            report.general.append('%s: ID `%s` is not in tesauro.csv; row ignored'
                                  % (os.path.basename(path), cid))
            continue
        rec = {'broader': [], 'related': [], 'sibling': [], 'children': [], 'categories': []}
        for i, cell in enumerate(row):
            k = kinds[i] if i < len(kinds) else 'categories'    # cells beyond the header: categories
            if k:
                rec[k] += split_multi(cell)
        out[cid] = rec
    return out


class Report:
    def __init__(self):
        self.by_concept = OrderedDict()
        self.general = []

    def add(self, cid, msg):
        self.by_concept.setdefault(cid, []).append(msg)


# --------------------------------------------------------------------------
# HTML -> XML conversion
# --------------------------------------------------------------------------
class Converter:
    def __init__(self, cid, ids, report):
        self.cid = cid
        self.ids = ids
        self.lower_ids = {i.lower(): i for i in ids}
        self.report = report
        self.footnotes = {}
        self.used_notes = set()

    def warn(self, msg):
        self.report.add(self.cid, msg)

    # ---- links ----
    def link_attrs(self, href):
        href = (href or '').strip()
        if not href:
            return {}
        if re.match(r'^(https?:|mailto:)', href):
            return {'url': href}
        if href.startswith('//'):
            return {'url': 'https:' + href}
        if href.startswith('../'):
            m = re.match(r'^\.\./(territory|place|fuentes|tesauro)/([^?#]+)(#.*)?$', href)
            if m:
                kind, target = m.group(1), m.group(2)
                if kind == 'tesauro':
                    return self.link_attrs(target + (m.group(3) or ''))
                if kind == 'territory':
                    code = territory_code(target)
                    if code is None:
                        self.warn('territory link `%s` matches no territory; kept as `<ref missing>` '
                                  '(renders as plain text)' % target)
                        return {'missing': href}
                    else:
                        target = code
                return {{'fuentes': 'source'}.get(kind, kind): target}
            self.warn('link `%s` points to another part of the site; kept as url' % href)
            return {'url': '/apps/enciclopedia/' + href[3:]}
        if href.startswith('#'):
            return {'concept': self.cid, 'anchor': href[1:]}
        target, _, anchor = href.partition('#')
        cid = target if target in self.ids else self.lower_ids.get(target.lower())
        if cid:
            out = {'concept': cid}
            if anchor:
                out['anchor'] = anchor
            return out
        self.warn('unresolved link `%s` kept as `<ref missing>` (renders as plain text)' % href)
        return {'missing': href}

    # ---- inline ----
    def inline_into(self, target, html_el, allow_notes=True):
        """Append html_el's content (text + children + tails) into the XML element target."""
        append_text(target, html_el.text)
        for ch in html_el:
            if not isinstance(ch.tag, str):
                append_text(target, ch.tail)
                continue
            self.inline_el(target, ch, allow_notes)
            append_text(target, ch.tail)

    def inline_el(self, target, ch, allow_notes=True):
        tag = ch.tag
        cls = ch.get('class') or ''
        rend = {'strong': 'b', 'b': 'b', 'em': 'i', 'i': 'i', 'u': 'u', 'mark': 'mark',
                'sub': 'sub', 'code': 'code', 'tt': 'code'}.get(tag)
        if tag == 'sup' and 'footnote-ref' in cls:
            a = ch.find('.//a')
            fid = (a.get('href') or '').lstrip('#') if a is not None else ''
            body = self.footnotes.get(fid)
            if body is None:
                self.warn('footnote marker %s has no footnote text; marker dropped' % fid)
                return
            if not allow_notes:
                self.warn('footnote %s inside a footnote/heading/bibliography; text kept inline in brackets' % fid)
                append_text(target, ' [')
                self.inline_into(target, body, allow_notes=False)
                append_text(target, ']')
                self.used_notes.add(fid)
                return
            note = etree.SubElement(target, 'note')
            self.inline_into(note, body, allow_notes=False)
            strip_edges(note)
            self.used_notes.add(fid)
            return
        if tag == 'sup':
            rend = 'sup'
        if rend:
            hi = etree.SubElement(target, 'hi', rend=rend)
            self.inline_into(hi, ch, allow_notes)
            return
        if tag == 'a':
            if FOOTNOTE_BACKREF in cls:
                return
            attrs = self.link_attrs(ch.get('href'))
            if not attrs:
                self.inline_into(target, ch, allow_notes)
                return
            ref = etree.SubElement(target, 'ref', **attrs)
            self.inline_into(ref, ch, allow_notes)
            return
        if tag == 'img':
            g = etree.SubElement(target, 'graphic', url=ch.get('src') or '')
            if (ch.get('width') or '').isdigit():
                g.set('width', ch.get('width'))
            if ch.get('alt'):
                g.set('alt', ch.get('alt'))
            if not os.path.isfile(os.path.join(DATA, 'tesauro', ch.get('src') or '')):
                self.warn('image `%s` kept as <graphic>, but the file is missing' % ch.get('src'))
            return
        if tag == 'br':
            etree.SubElement(target, 'lb')
            return
        if tag in ('q',):
            q = etree.SubElement(target, 'q')
            self.inline_into(q, ch, allow_notes)
            return
        if tag in ('span', 'abbr', 'small', 'font', 'del', 'ins', 's', 'cite', 'dfn', 'var', 'kbd'):
            if tag != 'span':
                self.warn('inline <%s> unwrapped (text kept)' % tag)
            self.inline_into(target, ch, allow_notes)
            return
        if tag in ('p', 'div', 'ul', 'ol', 'li', 'blockquote', 'table', 'aside', 'section',
                   'h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            self.warn('block <%s> inside inline text flattened: "%s"' % (tag, short(ch)))
            if tag in ('ul', 'ol'):
                for li in ch.findall('li'):
                    etree.SubElement(target, 'lb')
                    append_text(target, '• ')
                    self.inline_into(target, li, allow_notes)
            else:
                append_text(target, ' ')
                self.inline_into(target, ch, allow_notes)
            return
        self.warn('unknown inline <%s> unwrapped (text kept): "%s"' % (tag, short(ch)))
        self.inline_into(target, ch, allow_notes)

    # ---- blocks ----
    def blocks_into(self, target, html_children, in_box=False):
        """Convert a sequence of HTML block nodes (no headings) into XML block elements."""
        pending = None   # paragraph collecting stray inline content

        def flush():
            nonlocal pending
            if pending is not None:
                strip_edges(pending)
                if len(pending) or (pending.text or '').strip():
                    target.append(pending)
                pending = None

        for node in html_children:
            if isinstance(node, str):                       # stray text
                if node.strip():
                    if pending is None:
                        pending = etree.Element('p')
                    append_text(pending, node)
                continue
            if not isinstance(node.tag, str):
                continue
            tag, cls = node.tag, node.get('class') or ''
            if tag in ('p', 'ul', 'ol', 'table', 'blockquote', 'aside', 'div', 'hr', 'pre',
                       'section', 'figure', 'dl'):
                flush()
            if tag == 'p':
                p = etree.SubElement(target, 'p')
                self.inline_into(p, node)
                strip_edges(p)
                if not len(p) and not (p.text or '').strip():
                    target.remove(p)
            elif tag in ('ul', 'ol'):
                target.append(self.list_el(node))
            elif tag == 'table':
                target.append(self.table_el(node))
            elif tag == 'blockquote':
                q = etree.SubElement(target, 'quote')
                self.blocks_into(q, children_with_text(node))
                if not len(q):
                    target.remove(q)
            elif tag == 'aside':
                if in_box:
                    self.warn('box inside a box flattened')
                    self.blocks_into(target, children_with_text(node), in_box=True)
                else:
                    box = etree.SubElement(target, 'box')
                    self.blocks_into(box, children_with_text(node), in_box=True)
                    if not len(box):
                        target.remove(box)
            elif tag in ('div', 'section', 'figure'):
                if 'table-wrapper' not in cls and tag != 'figure':
                    self.warn('<%s class="%s"> unwrapped' % (tag, cls))
                self.blocks_into(target, children_with_text(node), in_box)
            elif tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
                flush()
                p = etree.SubElement(target, 'p')
                hi = etree.SubElement(p, 'hi', rend='b')
                self.inline_into(hi, node)
                strip_edges(p)
                self.warn('heading "%s" inside a box/quote turned into a bold paragraph' % short(node))
            elif tag == 'hr':
                self.warn('horizontal rule <hr> dropped')
            elif tag == 'pre':
                p = etree.SubElement(target, 'p')
                hi = etree.SubElement(p, 'hi', rend='code')
                hi.text = node.text_content()
                self.warn('<pre> block turned into a code paragraph')
            elif tag == 'dl':
                self.warn('definition list <dl> turned into a bulleted list')
                lst = etree.SubElement(target, 'list', type='bulleted')
                for d in node:
                    if isinstance(d.tag, str) and d.tag in ('dt', 'dd'):
                        it = etree.SubElement(lst, 'item')
                        self.inline_into(it, d)
            else:                                           # inline element at block level
                if pending is None:
                    pending = etree.Element('p')
                self.inline_el(pending, node)
                append_text(pending, node.tail)
                continue
            # the tail text of a block node is stray text
            if node.tail and node.tail.strip():
                if pending is None:
                    pending = etree.Element('p')
                append_text(pending, node.tail)
        flush()

    def list_el(self, node):
        lst = etree.Element('list', type='ordered' if node.tag == 'ol' else 'bulleted')
        for li in node:
            if not isinstance(li.tag, str):
                continue
            if li.tag != 'li':
                self.warn('<%s> directly inside a list wrapped as item' % li.tag)
            it = etree.SubElement(lst, 'item')
            append_text(it, li.text)
            first_p = True
            for ch in li:
                if not isinstance(ch.tag, str):
                    append_text(it, ch.tail)
                    continue
                if ch.tag in ('ul', 'ol'):
                    it.append(self.list_el(ch))
                elif ch.tag == 'p':
                    if not first_p:
                        etree.SubElement(it, 'lb')
                    first_p = False
                    self.inline_into(it, ch)
                else:
                    self.inline_el(it, ch)
                append_text(it, ch.tail)
            strip_edges(it)
        return lst

    def table_el(self, node):
        tbl = etree.Element('table')
        for tr in node.iter('tr'):
            row = etree.SubElement(tbl, 'row')
            for cell in tr:
                if not isinstance(cell.tag, str) or cell.tag not in ('td', 'th'):
                    continue
                c = etree.SubElement(row, 'cell')
                if cell.tag == 'th':
                    c.set('role', 'head')
                for a, b in (('colspan', 'cols'), ('rowspan', 'rows')):
                    if (cell.get(a) or '1') != '1' and cell.get(a).isdigit():
                        c.set(b, cell.get(a))
                self.inline_into(c, cell)
                strip_edges(c)
            if not len(row):
                tbl.remove(row)
        caption = node.find('caption')
        if caption is not None:
            self.warn('table caption "%s" not kept inside the table' % short(caption))
        return tbl


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
_territories = None


def territory_code(slug):
    """Entidad code for an old wiki slug (entidades.csv WikiID) or a code in any case."""
    global _territories
    if _territories is None:
        _territories = {}
        for r in read_csv(os.path.join(DATA, 'entidades.csv')):
            code = (r.get('Entidad') or '').strip()
            if code:
                _territories.setdefault(code.lower(), code)
                if (r.get('WikiID') or '').strip():
                    _territories.setdefault(r['WikiID'].strip().lower(), code)
    return _territories.get(slug.strip().lower())


def append_text(el, text):
    if not text:
        return
    if len(el):
        el[-1].tail = (el[-1].tail or '') + text
    else:
        el.text = (el.text or '') + text


def strip_edges(el):
    """Trim leading/trailing whitespace and collapse runs of whitespace (HTML semantics)."""
    def norm(s):
        return re.sub(r'\s+', ' ', s) if s else s
    el.text = norm(el.text)
    for d in el.iter():
        if d is not el:
            d.text = norm(d.text)
        d.tail = norm(d.tail) if d is not el else d.tail
    if el.text:
        el.text = el.text.lstrip()
    if len(el):
        last = el[-1]
        if last.tail:
            last.tail = last.tail.rstrip()
    elif el.text:
        el.text = el.text.rstrip()


def remove_keep_tail(el):
    parent = el.getparent()
    if parent is None:
        return
    tail = el.tail
    prev = el.getprevious()
    parent.remove(el)
    if tail:
        if prev is not None:
            prev.tail = (prev.tail or '') + tail
        else:
            parent.text = (parent.text or '') + tail


def short(el, n=70):
    s = re.sub(r'\s+', ' ', el.text_content() if hasattr(el, 'text_content') else ''.join(el.itertext())).strip()
    return s[:n] + ('…' if len(s) > n else '')


def children_with_text(node):
    """Child nodes of an HTML element, with its leading text as a string item."""
    out = []
    if node.text and node.text.strip():
        out.append(node.text)
    out.extend(node)
    return out


def word_count(el, skip_html=False):
    from collections import Counter
    if skip_html:
        el = copy.deepcopy(el)
        for x in list(el.iter()):
            cls = x.get('class') or '' if isinstance(x.tag, str) else ''
            if FOOTNOTE_BACKREF in cls or (x.tag == 'sup' and 'footnote-ref' in cls):
                remove_keep_tail(x)
        first = next((c for c in el if isinstance(c.tag, str)), None)
        if first is not None and first.tag == 'h1':
            remove_keep_tail(first)
        text = ' '.join(el.itertext())
    else:
        text = ' '.join(t for x in el if isinstance(x.tag, str) and x.tag != 'label' for t in x.itertext())
    c = Counter(re.findall(r'\w+', text.lower()))
    if skip_html:
        for w in ('bibliografía', 'bibliografia'):
            c.pop(w, None)
    return c


def heading_level(tag):
    return int(tag[1]) if re.match(r'^h[1-6]$', tag or '') else None


# --------------------------------------------------------------------------
# page conversion
# --------------------------------------------------------------------------
def convert_page(path, concept, ids, report, label_es):
    cid = concept.get('id')
    with open(path, encoding='utf-8') as f:
        src = f.read()
    wrapper = lxml.html.fragment_fromstring(src, create_parent='div')
    article = wrapper.find('article')
    if article is None:
        article = wrapper
        report.add(cid, 'no <article> wrapper; whole file used')
    conv = Converter(cid, ids, report)
    html_words = word_count(article, skip_html=True)

    # 1. footnote texts
    for sec in list(article.iter('section')):
        if 'footnotes' in (sec.get('class') or ''):
            for li in sec.iter('li'):
                if li.get('id'):
                    conv.footnotes[li.get('id')] = li
            remove_keep_tail(sec)

    # 2. h1 -> compare with the label
    first = next((c for c in article if isinstance(c.tag, str)), None)
    for h1 in ([first] if first is not None and first.tag == 'h1' else []):  # later h1s are headings
        t = re.sub(r'\s+', ' ', h1.text_content()).strip()
        if fold(t) != fold(label_es):
            alt = etree.Element('altLabel')
            alt.set(LANG, 'es')
            alt.text = t
            concept.insert(insert_pos_after(concept, ('label', 'altLabel')), alt)
            report.add(cid, 'page title "%s" differs from the label "%s"; kept as altLabel' % (t, label_es))
        if h1.tail and h1.tail.strip():
            report.add(cid, 'text right after the title kept as a paragraph')
        remove_keep_tail(h1)

    # 3. flat list of top-level nodes; split at headings
    nodes = children_with_text(article)
    levels = sorted({heading_level(n.tag) for n in nodes
                     if not isinstance(n, str) and heading_level(getattr(n, 'tag', None))})
    section = etree.Element('section', type='encyclopedic')
    section.set(LANG, 'es')
    stack = [(0, section)]      # (html level, xml container)
    buf = []

    def flush_buf():
        if buf:
            conv.blocks_into(stack[-1][1], buf)
            del buf[:]

    for n in nodes:
        lvl = None if isinstance(n, str) else heading_level(n.tag)
        if not lvl:
            buf.append(n)
            continue
        flush_buf()
        while stack[-1][0] >= lvl:
            stack.pop()
        depth = len(stack)          # depth of the new div
        if depth > tx.MAX_DIV_DEPTH:
            report.add(cid, 'heading "%s" (h%d) is nested deeper than %d levels; placed at level %d'
                       % (short(n), lvl, tx.MAX_DIV_DEPTH, tx.MAX_DIV_DEPTH))
            while len(stack) > tx.MAX_DIV_DEPTH:
                stack.pop()
        div = etree.SubElement(stack[-1][1], 'div')
        head = etree.SubElement(div, 'head')
        conv.inline_into(head, n, allow_notes=True)
        strip_edges(head)
        stack.append((lvl, div))
        if n.tail and n.tail.strip():
            buf.append(n.tail)
    flush_buf()

    # 4. bibliography divs -> <bibliography>
    bibls = []
    for div in list(section.iter('div')):
        head = div.find('head')
        if head is None or not BIBLIO_HEAD.match(''.join(head.itertext())):
            continue
        for ch in div:
            if ch.tag == 'head':
                continue
            if ch.tag == 'list':
                for it in ch.findall('item'):
                    bibls.append(to_bibl(it, report, cid))
            elif ch.tag == 'p':
                bibls.append(to_bibl(ch, report, cid))
            elif ch.tag == 'div':
                report.add(cid, 'sub-heading "%s" inside the bibliography: its entries are kept, '
                           'the sub-heading is dropped' % ''.join(ch.find('head').itertext()))
                for x in ch.iter('item', 'p'):
                    if x.getparent().tag in ('list', 'div'):
                        bibls.append(to_bibl(x, report, cid))
            else:
                report.add(cid, 'bibliography: <%s> block kept as one free-text entry' % ch.tag)
                b = etree.Element('bibl')
                b.text = re.sub(r'\s+', ' ', ''.join(ch.itertext())).strip()
                bibls.append(b)
        div.getparent().remove(div)

    # 5. footnotes never referenced
    for fid, li in conv.footnotes.items():
        if fid not in conv.used_notes:
            p = etree.SubElement(section, 'p')
            append_text(p, '[Nota sin referencia en el texto: ')
            conv.inline_into(p, li, allow_notes=False)
            append_text(p, ']')
            strip_edges(p)
            report.add(cid, 'footnote %s was never referenced; appended as a paragraph at the end' % fid)

    # 6. flag boxes that talk about the database
    for box in section.iter('box'):
        t = ''.join(box.itertext())
        if re.search(r'base de datos|database', t, re.I):
            report.add(cid, 'CANDIDATE for the database section (box): "%s"' % short(box))

    if len(section):
        concept.append(section)
    if bibls:
        bib = etree.SubElement(concept, 'bibliography')
        for b in bibls:
            if len(b) or (b.text or '').strip():
                bib.append(b)
        if not len(bib):
            concept.remove(bib)

    # 7. loss check: every word of the HTML page must be somewhere in the concept
    missing = html_words - word_count(concept)
    if missing:
        report.add(cid, 'LOSS CHECK: words in the HTML not found in the XML: %s'
                   % ', '.join('%s×%d' % (w, n) for w, n in sorted(missing.items())))


def to_bibl(el, report, cid):
    b = etree.Element('bibl')
    b.text = el.text
    for ch in el:
        if ch.tag == 'note':
            report.add(cid, 'footnote inside a bibliography entry kept in brackets')
            append_text(b, ' [' + ''.join(ch.itertext()) + ']' + (ch.tail or ''))
            continue
        if ch.tag in ('lb', 'graphic', 'list'):
            append_text(b, ' ' + ''.join(ch.itertext()) + (ch.tail or ''))
            continue
        b.append(copy.deepcopy(ch))
    strip_edges(b)
    return b


def insert_pos_after(concept, tags):
    pos = 0
    for i, ch in enumerate(concept):
        if isinstance(ch.tag, str) and ch.tag in tags:
            pos = i + 1
    return pos


# --------------------------------------------------------------------------
def plan_relations(relations, idset, report, codes):
    """{cid: (categories, [(kind, ref)])} from read_relation_table() records."""
    plan = {}
    for cid, rel in relations.items():
        cats = []
        for v in rel['categories']:
            low = v.strip().lower()
            code = low if low in codes else CATEGORY_ALIASES.get(fold(v))
            if code in codes:
                if code not in cats:
                    cats.append(code)
            else:
                report.add(cid, 'unknown category code `%s` ignored (add it to the categories first)' % v)
        plan[cid] = (cats, [])
    for cid, rel in relations.items():
        rels = plan[cid][1]
        for kind in ('broader', 'sibling', 'related'):
            for v in rel[kind]:
                if v == cid:
                    report.add(cid, '%s points to itself; ignored' % kind)
                elif v not in idset:
                    report.add(cid, '%s `%s` is not a known ID; ignored' % (kind, v))
                elif (kind, v) not in rels:
                    rels.append((kind, v))
        # an optional children column is stored as <broader> on the child
        for v in rel['children']:
            if v not in idset or v == cid:
                report.add(cid, 'child `%s` is not a known ID; ignored' % v)
                continue
            child = plan.setdefault(v, ([], []))
            if ('broader', cid) not in child[1]:
                child[1].append(('broader', cid))
    return plan


def apply_relations(concept, cats, rels):
    """Replace <categories>/<relations> of a concept (placed right after the labels)."""
    for tag in ('categories', 'relations'):
        for old in concept.findall(tag):
            concept.remove(old)
    pos = insert_pos_after(concept, ('label', 'altLabel'))
    if rels:
        re_el = etree.Element('relations')
        for kind in ('broader', 'sibling', 'related'):
            for k, v in rels:
                if k == kind:
                    etree.SubElement(re_el, kind, ref=v)
        concept.insert(pos, re_el)
    if cats:
        ce = etree.Element('categories')
        for c in cats:
            etree.SubElement(ce, 'category', ref=c)
        concept.insert(pos, ce)


def relations_only(path, relations, idset, report):
    if not relations:
        sys.exit('no relation / category columns found: nothing to import')
    tree = tx.parse(path)
    root = tree.getroot()
    if root.find('categoryDefs') is None:                 # file from before the category registry
        root.insert(0, tx.category_defs_element())
    codes = {d.get('code') for d in root.findall('categoryDefs/categoryDef')}
    xml_ids = {c.get('id') for c in root.findall('concept')}
    for cid in sorted(idset - xml_ids):
        report.general.append('`%s` is in tesauro.csv but not in tesauro.xml: add it in the editor '
                              '(relations to and from it are ignored)' % cid)
    plan = plan_relations({k: v for k, v in relations.items() if k in xml_ids}, xml_ids, report, codes)
    n = 0
    for concept in tree.getroot().findall('concept'):
        cid = concept.get('id')
        if cid in plan:
            apply_relations(concept, *plan[cid])
            n += 1
    problems = tx.validate(tree, XSD_PATH)
    errors = [m for lvl, m in problems if lvl == 'error']
    if errors:
        for m in errors[:30]:
            print('  ERROR', m)
        sys.exit('not written: the result would not validate')
    tx.write_tree(tree, path)
    for cid, msgs in report.by_concept.items():
        for m in msgs:
            print('  %s: %s' % (cid, m))
    for m in report.general:
        print('  ' + m)
    print('relations/categories updated for %d concepts in %s' % (n, path))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true', help='overwrite an existing data/tesauro.xml')
    ap.add_argument('--out', default=XML_PATH)
    ap.add_argument('--relations-only', action='store_true',
                    help='only (re)import categories + relations from tesauro_relaciones.csv into the '
                         'existing tesauro.xml; texts edited in the editor are kept')
    args = ap.parse_args()
    if os.path.exists(args.out) and not args.force and not args.relations_only:
        sys.exit('%s exists. It may contain edits made in the editor; re-run with --force to '
                 'overwrite it.' % args.out)

    report = Report()
    lemmata = read_csv(os.path.join(DATA, 'tesauro.csv'))
    ids = [r['ID'].strip() for r in lemmata if (r.get('ID') or '').strip()]
    idset = set(ids)
    rel_path = os.path.join(DATA, 'tesauro_relaciones.csv')
    # relation / category columns may sit directly in tesauro.csv ...
    relations = read_relation_table(os.path.join(DATA, 'tesauro.csv'), report)
    # ... and/or in a separate tesauro_relaciones.csv (its rows win)
    if os.path.exists(rel_path):
        relations.update(read_relation_table(rel_path, report, idset))
    if not relations:
        report.general.append('no relation columns in tesauro.csv and no data/tesauro_relaciones.csv: '
                              'no relations or categories imported')

    if args.relations_only:
        return relations_only(args.out, relations, idset, report)
    plan = plan_relations(relations, idset, report, set(tx.CATEGORIES))

    html_dir = os.path.join(DATA, 'tesauro')
    html_files = {f[:-5] for f in os.listdir(html_dir) if f.endswith('.html')}
    for extra in sorted(html_files - idset):
        report.general.append('HTML page `%s.html` has no row in tesauro.csv: NOT migrated' % extra)

    root = etree.Element('thesaurus', version='1')
    root.append(tx.category_defs_element())
    seen = set()
    for r in lemmata:
        cid = (r.get('ID') or '').strip()
        if not cid:
            continue
        if cid in seen:
            report.general.append('duplicate ID `%s` in tesauro.csv: second row ignored' % cid)
            continue
        seen.add(cid)
        if not tx.ID_RE.match(cid):
            report.add(cid, 'ID does not match the id pattern [A-Za-z0-9_.-]')
        concept = etree.SubElement(root, 'concept', id=cid)
        es = (r.get('termino-es') or '').strip() or cid.replace('_', ' ')
        lab = etree.SubElement(concept, 'label')
        lab.set(LANG, 'es')
        lab.text = es
        en = (r.get('term-en') or '').strip()
        if en:
            lab = etree.SubElement(concept, 'label')
            lab.set(LANG, 'en')
            lab.text = en

        apply_relations(concept, *plan.get(cid, ([], [])))

        if cid in html_files:
            convert_page(os.path.join(html_dir, cid + '.html'), concept, idset, report, es)
        else:
            report.add(cid, 'no HTML page: label-only concept (stub)')

    tree = etree.ElementTree(root)
    problems = tx.validate(tree, XSD_PATH)
    errors = [m for lvl, m in problems if lvl == 'error']
    tx.write_tree(tree, args.out)
    write_report(report, problems, args.out)
    print('wrote %s (%d concepts); report %s' % (args.out, len(root.findall('concept')), REPORT))
    print('validation: %d errors, %d warnings' % (len(errors), len(problems) - len(errors)))
    for m in errors[:30]:
        print('  ERROR', m)
    return 1 if errors else 0


def write_report(report, problems, out):
    stubs = [c for c, msgs in report.by_concept.items() if any('stub' in m for m in msgs)]
    lines = ['# Thesaurus migration report', '',
             'Output: `%s`. Re-generate with `py -3.9 transform/tesauro_html_to_xml.py --force`.' % out,
             '', '## General', '']
    lines += ['- ' + m for m in report.general] or ['- (nothing)']
    lines += ['', '## Stubs (no text yet): %d' % len(stubs), '', ', '.join('`%s`' % s for s in stubs), '']
    lines += ['## Per concept', '']
    for cid, msgs in report.by_concept.items():
        msgs = [m for m in msgs if 'stub' not in m]
        if not msgs:
            continue
        lines.append('### %s' % cid)
        counts = OrderedDict()
        for m in msgs:
            counts[m] = counts.get(m, 0) + 1
        for m, n in counts.items():
            lines.append('- %s%s' % (m, ' (×%d)' % n if n > 1 else ''))
        lines.append('')
    lines += ['## Validation', '']
    lines += ['- %s: %s' % (lvl, m) for lvl, m in problems if lvl == 'error'] or ['- no schema errors']
    lines.append('- %d warnings (unresolved links, listed per concept above)'
                 % len([1 for lvl, _ in problems if lvl == 'warning']))
    with open(REPORT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    sys.exit(main())
