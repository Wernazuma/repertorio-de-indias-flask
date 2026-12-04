"""Conversion between the thesaurus XML and the editor's HTML, and building a
<concept> element from the editor's JSON. Used by transform/tesauro_editor.py.

Editor HTML vocabulary (what the contenteditable panes contain):
  blocks : p, h2/h3/h4 (heading levels 1-3), ul/ol/li, table/tr/th/td,
           blockquote (quote), aside.box (box)
  inline : b, i, u, mark, sup, sub, code, q, br,
           a[data-kind][data-target][data-anchor]   (ref; kind = concept|territory|place|source|url|missing)
           span.fn[data-source][data-loc]           (footnote, written in place)
           img[data-url][width][alt]                (graphic)

xml_to_editor() and editor_to_xml() are inverse: an unedited concept
round-trips unchanged (checked by `py -3.9 transform/tesauro_editor_convert.py`).
"""
import os
import re
import sys

import lxml.html
from lxml import etree
from markupsafe import escape

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(APP, 'enciclopedia'))
import tesauro_xml as tx  # noqa: E402

LANG = tx.LANG
HI_TAGS = {'b': 'b', 'i': 'i', 'u': 'u', 'mark': 'mark', 'sup': 'sup', 'sub': 'sub', 'code': 'code'}
HTML_TO_HI = {'b': 'b', 'strong': 'b', 'i': 'i', 'em': 'i', 'u': 'u', 'mark': 'mark',
              'sup': 'sup', 'sub': 'sub', 'code': 'code', 'tt': 'code'}
SECTION_ORDER = [('encyclopedic', 'es'), ('database', 'es'), ('encyclopedic', 'en'), ('database', 'en')]


# --------------------------------------------------------------------------
# XML -> editor HTML
# --------------------------------------------------------------------------
def _e(s):
    return str(escape(s or ''))


def _attr(s):
    return str(escape(s or ''))


def inline_html(el):
    out = [_e(el.text)]
    for ch in el:
        if isinstance(ch.tag, str):
            out.append(_inline_el(ch))
        out.append(_e(ch.tail))
    return ''.join(out)


def _inline_el(ch):
    t = ch.tag
    if t == 'hi':
        tag = HI_TAGS.get(ch.get('rend'), 'span')
        return '<%s>%s</%s>' % (tag, inline_html(ch), tag)
    if t == 'ref':
        kind = next((k for k in tx.REF_TARGETS if ch.get(k)), 'missing')
        anchor = ' data-anchor="%s"' % _attr(ch.get('anchor')) if ch.get('anchor') else ''
        return '<a data-kind="%s" data-target="%s"%s>%s</a>' % (kind, _attr(ch.get(kind)), anchor, inline_html(ch))
    if t == 'note':
        attrs = ''
        if ch.get('source'):
            attrs += ' data-source="%s"' % _attr(ch.get('source'))
        if ch.get('loc') is not None:
            attrs += ' data-loc="%s"' % _attr(ch.get('loc'))
        return '<span class="fn"%s>%s</span>' % (attrs, inline_html(ch))
    if t == 'q':
        return '<q>%s</q>' % inline_html(ch)
    if t == 'lb':
        return '<br>'
    if t == 'graphic':
        attrs = ' data-url="%s" src="%s"' % (_attr(ch.get('url')), _attr(tx._media_url(ch.get('url'))))
        if ch.get('width'):
            attrs += ' width="%s"' % _attr(ch.get('width'))
        if ch.get('alt') is not None:
            attrs += ' alt="%s"' % _attr(ch.get('alt'))
        return '<img%s>' % attrs
    return inline_html(ch)


def blocks_html(parent, depth=1):
    out = []
    for ch in parent:
        if not isinstance(ch.tag, str):
            continue
        t = ch.tag
        if t == 'p':
            out.append('<p>%s</p>' % inline_html(ch))
        elif t == 'list':
            out.append(_list_html(ch))
        elif t == 'table':
            rows = []
            for row in ch.findall('row'):
                cells = []
                for c in row.findall('cell'):
                    tag = 'th' if c.get('role') == 'head' else 'td'
                    span = ''
                    if c.get('cols'):
                        span += ' colspan="%s"' % c.get('cols')
                    if c.get('rows'):
                        span += ' rowspan="%s"' % c.get('rows')
                    cells.append('<%s%s>%s</%s>' % (tag, span, inline_html(c), tag))
                rows.append('<tr>%s</tr>' % ''.join(cells))
            out.append('<table>%s</table>' % ''.join(rows))
        elif t == 'quote':
            out.append('<blockquote>%s</blockquote>' % blocks_html(ch, depth))
        elif t == 'box':
            out.append('<aside class="box">%s</aside>' % blocks_html(ch, depth))
        elif t == 'div':
            level = min(depth, tx.MAX_DIV_DEPTH) + 1
            head = ch.find('head')
            out.append('<h%d>%s</h%d>' % (level, inline_html(head) if head is not None else '', level))
            out.append(blocks_html(ch, depth + 1))
    return ''.join(out)


def _list_html(el):
    tag = 'ol' if el.get('type') == 'ordered' else 'ul'
    items = []
    for it in el.findall('item'):
        parts = [_e(it.text)]
        for ch in it:
            if isinstance(ch.tag, str):
                parts.append(_list_html(ch) if ch.tag == 'list' else _inline_el(ch))
            parts.append(_e(ch.tail))
        items.append('<li>%s</li>' % ''.join(parts))
    return '<%s>%s</%s>' % (tag, ''.join(items), tag)


def concept_to_json(thes, cid):
    c = thes.get(cid)
    el = c.el
    data = {
        'id': c.id,
        'status': c.status,
        'labels': {l.get(LANG): (l.text or '') for l in el.findall('label')},
        'alt_labels': [{'text': a.text or '', 'lang': a.get(LANG)} for a in el.findall('altLabel')],
        'categories': list(c.categories),
        'broader': list(c.broader),
        'sibling': list(c.sibling),
        'related': list(c.related),
        'derived_children': thes.children(cid),
        'derived_siblings': [s for s in thes.siblings(cid) if s not in c.sibling],
        'referenced_by': referrers(thes.tree, cid),
        'sections': {},
        'bibliography': [],
    }
    for (stype, lang), s in c.sections.items():
        data['sections']['%s:%s' % (stype, lang)] = blocks_html(s)
    for b in c.bibls:
        if b.get('source'):
            data['bibliography'].append({'source': b.get('source'), 'loc': b.get('loc') or '',
                                         'html': inline_html(b)})
        else:
            data['bibliography'].append({'source': '', 'loc': '', 'html': inline_html(b)})
    return data


def referrers(tree, cid):
    out = set()
    for c in tree.getroot().findall('concept'):
        if c.get('id') == cid:
            continue
        if any(r.get('ref') == cid for r in c.find('relations') if isinstance(r.tag, str)) \
                if c.find('relations') is not None else False:
            out.add(c.get('id'))
        if any(r.get('concept') == cid for r in c.iter('ref')):
            out.add(c.get('id'))
    return sorted(out)


# --------------------------------------------------------------------------
# editor HTML -> XML
# --------------------------------------------------------------------------
class ConvertError(ValueError):
    pass


def _norm_ws(s):
    return re.sub(r'[ \t\r\n\xa0]+', ' ', s) if s else s


def _append_text(el, text):
    if not text:
        return
    if len(el):
        el[-1].tail = (el[-1].tail or '') + text
    else:
        el.text = (el.text or '') + text


def _strip(el):
    """Collapse whitespace (HTML semantics) and trim the edges of a mixed-content element."""
    for d in el.iter():
        d.text = _norm_ws(d.text)
        if d is not el:
            d.tail = _norm_ws(d.tail)
    if el.text:
        el.text = el.text.lstrip()
    if len(el):
        if el[-1].tail:
            el[-1].tail = el[-1].tail.rstrip()
        # a trailing <lb/> (left over by contenteditable) carries no meaning
        while len(el) and el[-1].tag == 'lb' and not (el[-1].tail or '').strip():
            el.remove(el[-1])
            if len(el) and el[-1].tail:
                el[-1].tail = el[-1].tail.rstrip()
            elif not len(el) and el.text:
                el.text = el.text.rstrip()
    elif el.text:
        el.text = el.text.rstrip()
    if el.text == '':
        el.text = None


def _empty(el):
    return not len(el) and not (el.text or '').strip()


def _ref_attrs(a):
    kind = a.get('data-kind')
    target = (a.get('data-target') or '').strip()
    if kind in tx.REF_TARGETS and target:
        attrs = {kind: target}
        if kind == 'concept' and a.get('data-anchor'):
            attrs['anchor'] = a.get('data-anchor')
        return attrs
    href = (a.get('href') or '').strip()
    m = re.match(r'^(?:https?://[^/]+)?/apps/enciclopedia/(tesauro|territory|place|fuentes)/([^#?]+)(?:#(.*))?$', href)
    if m:
        kind = {'tesauro': 'concept', 'fuentes': 'source'}.get(m.group(1), m.group(1))
        attrs = {kind: m.group(2)}
        if kind == 'concept' and m.group(3):
            attrs['anchor'] = m.group(3)
        return attrs
    if re.match(r'^(https?:|mailto:)', href):
        return {'url': href}
    return None


def inline_into(target, html_el, in_note=False):
    _append_text(target, html_el.text)
    for ch in html_el:
        if isinstance(ch.tag, str):
            _inline_el_into(target, ch, in_note)
        _append_text(target, ch.tail)


def _inline_el_into(target, ch, in_note):
    t = ch.tag
    cls = (ch.get('class') or '').split()
    if t == 'span' and 'fn' in cls:
        if in_note:                                  # a note inside a note: keep its text
            inline_into(target, ch, in_note)
            return
        n = etree.SubElement(target, 'note')
        if ch.get('data-source'):
            n.set('source', ch.get('data-source'))
        if ch.get('data-loc'):
            n.set('loc', ch.get('data-loc'))
        inline_into(n, ch, True)
        _strip(n)
        if _empty(n) and not n.get('source'):
            target.remove(n)
        return
    if t in HTML_TO_HI:
        hi = etree.SubElement(target, 'hi', rend=HTML_TO_HI[t])
        inline_into(hi, ch, in_note)
        if _empty(hi):
            _drop_keep_tail(hi)
        return
    if t == 'a':
        attrs = _ref_attrs(ch)
        if attrs is None:
            inline_into(target, ch, in_note)
            return
        r = etree.SubElement(target, 'ref', **attrs)
        inline_into(r, ch, in_note)
        return
    if t == 'q':
        q = etree.SubElement(target, 'q')
        inline_into(q, ch, in_note)
        return
    if t == 'br':
        etree.SubElement(target, 'lb')
        return
    if t == 'img':
        url = ch.get('data-url') or ch.get('src') or ''
        if not url:
            return
        g = etree.SubElement(target, 'graphic', url=url)
        if (ch.get('width') or '').isdigit():
            g.set('width', ch.get('width'))
        if ch.get('alt') is not None:
            g.set('alt', ch.get('alt'))
        return
    # span, font, div, p, ... inside inline text: unwrap, keep the text
    if t in ('p', 'div', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6') and (target.text or len(target)):
        _append_text(target, ' ')
    inline_into(target, ch, in_note)


def _drop_keep_tail(el):
    parent = el.getparent()
    prev = el.getprevious()
    tail = el.tail
    parent.remove(el)
    if tail:
        if prev is not None:
            prev.tail = (prev.tail or '') + tail
        else:
            parent.text = (parent.text or '') + tail


BLOCK_TAGS = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'table', 'blockquote',
              'aside', 'section', 'article', 'pre', 'hr'}


def blocks_into(target, nodes, allow_headings=True):
    """Convert editor HTML nodes into XML blocks. Headings (h2-h4) open nested <div>s
    when allow_headings; otherwise they become bold paragraphs."""
    stack = [(1, target)]          # (heading level of the container, container); 1 = section
    pending = [None]

    def cur():
        return stack[-1][1]

    def flush():
        p = pending[0]
        if p is not None:
            _strip(p)
            if not _empty(p):
                cur().append(p)
            pending[0] = None

    def stray():
        if pending[0] is None:
            pending[0] = etree.Element('p')
        return pending[0]

    for node in nodes:
        if isinstance(node, str):
            if node.strip():
                _append_text(stray(), node)
            continue
        if not isinstance(node.tag, str):
            continue
        t = node.tag
        if t not in BLOCK_TAGS:
            if t == 'br':
                flush()
            else:
                _inline_el_into(stray(), node, False)
            _append_text(stray(), node.tail) if node.tail and node.tail.strip() else None
            continue
        flush()
        if t in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            if not allow_headings:
                p = etree.SubElement(cur(), 'p')
                hi = etree.SubElement(p, 'hi', rend='b')
                inline_into(hi, node)
                _strip(p)
                if _empty(p):
                    cur().remove(p)
            else:
                level = max(2, min(int(t[1]), tx.MAX_DIV_DEPTH + 1))     # h2..h4
                while stack[-1][0] >= level:
                    stack.pop()
                div = etree.SubElement(cur(), 'div')
                head = etree.SubElement(div, 'head')
                inline_into(head, node)
                _strip(head)
                stack.append((level, div))
        elif t in ('p', 'div', 'section', 'article', 'pre'):
            if t == 'div' and any(isinstance(c.tag, str) and c.tag in BLOCK_TAGS for c in node):
                blocks_into(cur(), _children(node), allow_headings=False)
            else:
                p = etree.SubElement(cur(), 'p')
                inline_into(p, node)
                _strip(p)
                if _empty(p):
                    cur().remove(p)
        elif t in ('ul', 'ol'):
            lst = _list_el(node)
            if len(lst):
                cur().append(lst)
        elif t == 'table':
            tbl = _table_el(node)
            if len(tbl):
                cur().append(tbl)
        elif t in ('blockquote', 'aside'):
            el = etree.SubElement(cur(), 'quote' if t == 'blockquote' else 'box')
            blocks_into(el, _children(node), allow_headings=False)
            if not len(el):
                cur().remove(el)
        elif t == 'hr':
            pass
        if node.tail and node.tail.strip():
            _append_text(stray(), node.tail)
    flush()


def _children(node):
    out = []
    if node.text and node.text.strip():
        out.append(node.text)
    out.extend(node)
    return out


def _list_el(node):
    lst = etree.Element('list', type='ordered' if node.tag == 'ol' else 'bulleted')
    for li in node:
        if not isinstance(li.tag, str):
            continue
        it = etree.SubElement(lst, 'item')
        _append_text(it, li.text)
        for ch in li:
            if isinstance(ch.tag, str):
                if ch.tag in ('ul', 'ol'):
                    sub = _list_el(ch)
                    if len(sub):
                        it.append(sub)
                else:
                    _inline_el_into(it, ch, False)
            _append_text(it, ch.tail)
        _strip(it)
        if _empty(it):
            lst.remove(it)
    return lst


def _table_el(node):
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
                v = cell.get(a) or ''
                if v.isdigit() and v != '1':
                    c.set(b, v)
            inline_into(c, cell)
            _strip(c)
        if not len(row):
            tbl.remove(row)
    return tbl


def parse_editor_html(html):
    frag = lxml.html.fragment_fromstring('<div>%s</div>' % (html or ''))
    return frag


def section_from_html(stype, lang, html):
    sec = etree.Element('section', type=stype)
    sec.set(LANG, lang)
    blocks_into(sec, _children(parse_editor_html(html)))
    return sec


def inline_from_html(tag, html):
    el = etree.Element(tag)
    inline_into(el, parse_editor_html(html))
    _strip(el)
    return el


def concept_from_json(d):
    cid = (d.get('id') or '').strip()
    if not tx.ID_RE.match(cid):
        raise ConvertError('ID "%s": use letters, digits, _ . - only (no spaces)' % cid)
    c = etree.Element('concept', id=cid)
    if d.get('status') == 'draft':
        c.set('status', 'draft')
    labels = d.get('labels') or {}
    for lang in ('es', 'en'):
        v = (labels.get(lang) or '').strip()
        if v:
            l = etree.SubElement(c, 'label')
            l.set(LANG, lang)
            l.text = v
    for a in d.get('alt_labels') or []:
        v = (a.get('text') or '').strip()
        if v:
            l = etree.SubElement(c, 'altLabel')
            l.set(LANG, a.get('lang') if a.get('lang') in ('es', 'en') else 'es')
            l.text = v
    cats = []
    for x in d.get('categories') or []:
        if re.match(r'^[a-z]{2,8}$', x) and x not in cats:
            cats.append(x)
    if cats:
        ce = etree.SubElement(c, 'categories')
        for x in cats:
            etree.SubElement(ce, 'category', ref=x)
    rels = [(k, r.strip()) for k in ('broader', 'sibling', 'related') for r in d.get(k) or [] if r.strip()]
    if rels:
        re_el = etree.SubElement(c, 'relations')
        seen = set()
        for k, r in rels:
            if (k, r) not in seen:
                seen.add((k, r))
                etree.SubElement(re_el, k, ref=r)
    sections = d.get('sections') or {}
    for stype, lang in SECTION_ORDER:
        html = sections.get('%s:%s' % (stype, lang))
        if html and html.strip():
            sec = section_from_html(stype, lang, html)
            if len(sec):
                c.append(sec)
    bib_items = []
    for b in d.get('bibliography') or []:
        src = (b.get('source') or '').strip()
        if src:
            el = etree.Element('bibl', source=src)
            if (b.get('loc') or '').strip():
                el.set('loc', b['loc'].strip())
            bib_items.append(el)
        else:
            el = inline_from_html('bibl', b.get('html') or '')
            # bibl allows hi/ref/q only
            for x in list(el.iter('note', 'lb', 'graphic')):
                if x.tag == 'lb':
                    x.tail = ' ' + (x.tail or '')
                _unwrap(x)
            if not _empty(el):
                bib_items.append(el)
    if bib_items:
        bib = etree.SubElement(c, 'bibliography')
        bib.extend(bib_items)
    return c


def _unwrap(el):
    parent = el.getparent()
    idx = parent.index(el)
    text = el.text or ''
    children = list(el)
    tail = el.tail or ''
    prev = el.getprevious()
    parent.remove(el)
    if prev is not None:
        prev.tail = (prev.tail or '') + text
    else:
        parent.text = (parent.text or '') + text
    for i, ch in enumerate(children):
        parent.insert(idx + i, ch)
    last = children[-1] if children else (parent[idx - 1] if idx > 0 else None)
    if last is not None:
        last.tail = (last.tail or '') + tail
    else:
        parent.text = (parent.text or '') + tail


# --------------------------------------------------------------------------
# self test: every concept survives XML -> editor -> XML unchanged
# --------------------------------------------------------------------------
def _canon(el):
    # (utf-8, not the default ASCII+charrefs: libxml2 2.9.12 truncates some long text nodes then)
    el = etree.fromstring(etree.tostring(el, encoding='utf-8'))
    for d in el.iter():
        if isinstance(d.tag, str) and d.tag in tx.STRUCTURAL:
            d.text = None if not (d.text or '').strip() else d.text
            for ch in d:
                if not (ch.tail or '').strip():
                    ch.tail = None
    for com in el.xpath('//comment()'):
        com.getparent().remove(com)
    return etree.tostring(el, encoding='unicode')


def roundtrip_check(xml_path):
    thes = tx.load(xml_path)
    bad = []
    for cid in thes.concepts:
        d = concept_to_json(thes, cid)
        new = concept_from_json(d)
        a, b = _canon(thes.get(cid).el), _canon(new)
        if a != b:
            i = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), min(len(a), len(b)))
            bad.append((cid, a[max(0, i - 80):i + 80], b[max(0, i - 80):i + 80]))
    return len(thes.concepts), bad


if __name__ == '__main__':
    xml_path, _ = tx.data_paths(APP)
    n, bad = roundtrip_check(xml_path)
    for cid, a, b in bad:
        print('DIFF', cid)
        print('  xml   :', a.encode('ascii', 'backslashreplace').decode())
        print('  editor:', b.encode('ascii', 'backslashreplace').decode())
    print('%d concepts, %d round-trip differences' % (n, len(bad)))
    sys.exit(1 if bad else 0)
