"""Local editor for the thesaurus (data/tesauro.xml).

    py -3.9 transform/tesauro_editor.py        (or double-click tesauro_editor.bat)
    -> opens http://127.0.0.1:5001

Runs only on this computer (127.0.0.1). It edits data/tesauro.xml in the repo;
every save is validated against data/tesauro.xsd first and refused if invalid.
Commit the changed tesauro.xml with GitHub Desktop as usual.
"""
import csv
import os
import re
import sys
import threading
import webbrowser

from flask import Flask, jsonify, request, send_from_directory
from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(APP, 'enciclopedia'))
sys.path.insert(0, HERE)
import tesauro_xml as tx  # noqa: E402
import tesauro_editor_convert as conv  # noqa: E402
from citation import format_citation  # noqa: E402

XML_PATH, XSD_PATH = tx.data_paths(APP)
DATA = os.path.join(APP, 'data')
UI = os.path.join(HERE, 'tesauro_editor_ui')
PORT = 5001
SITE = 'http://127.0.0.1:5000'

app = Flask(__name__, static_folder=None)
lock = threading.Lock()


# --------------------------------------------------------------------------
# reference data (sources, territories, places) for pickers and preview
# --------------------------------------------------------------------------
def _read_csv(name):
    path = os.path.join(DATA, name)
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f, delimiter=';'))


_ref = {}


def ref_data():
    if not _ref:
        fuentes = _read_csv('fuentes.csv')
        idx = {}
        for s in fuentes:
            num = (s.get('fuenteID') or '').strip().lower()
            if num:
                idx.setdefault(num, s)
        for s in fuentes:
            slug = (s.get('FuenteID') or '').strip().lower()
            if slug:
                idx[slug] = s
        _ref['fuentes'] = fuentes
        _ref['fuentes_idx'] = idx
        _ref['territories'] = [{'id': r['Entidad'], 'label': '%s (%s, %s)' % (r.get('Nombre'), r.get('tipo'), r.get('Region'))}
                               for r in _read_csv('entidades.csv') if r.get('Entidad')]
        _ref['places'] = [{'id': r['gz_id'], 'label': '%s (%s, %s)' % (r.get('label') or r.get('nombre'), r.get('categoria'),
                                                                  r.get('provincia_generica') or r.get('region'))}
                          for r in _read_csv('gz_entidades.csv') if r.get('gz_id')]
    return _ref


def find_source(sid):
    idx = ref_data()['fuentes_idx']
    s = idx.get((sid or '').strip().lower())
    if s is None:
        return None
    dup = idx.get((s.get('duplicate_of') or '').strip().lower())
    return dup if dup is not None else s


def source_id(row):
    return (row.get('FuenteID') or '').strip() or (row.get('fuenteID') or '').strip()


def resolve_source(sid):
    row = find_source(sid)
    if row is None:
        return None
    author = (row.get('author') or row.get('editor') or '').split(';')[0].strip()
    short = ' '.join(x for x in (author.split(',')[0] if author else '', (row.get('year') or '').strip()) if x)
    return {'html': format_citation(row, 'es'), 'short': short or sid}


def _fold(s):
    return tx._fold(s)


# --------------------------------------------------------------------------
# file access
# --------------------------------------------------------------------------
def version():
    return str(os.path.getmtime(XML_PATH))


def load():
    return tx.load(XML_PATH)


def save_tree(tree):
    """Validate, write, and re-read to make sure what is on disk is what we meant."""
    problems = tx.validate(tree, XSD_PATH, source_exists=lambda s: find_source(s) is not None)
    errors = [m for l, m in problems if l == 'error']
    if errors:
        return False, errors, [m for l, m in problems if l == 'warning']
    expected = conv._canon(tree.getroot())
    tx.write_tree(tree, XML_PATH)
    if conv._canon(tx.parse(XML_PATH).getroot()) != expected:
        return False, ['internal error: the file on disk differs from what was saved - please report'], []
    return True, [], [m for l, m in problems if l == 'warning']


def _copy_tree():
    return etree.ElementTree(etree.fromstring(etree.tostring(load().tree, encoding='utf-8')))


def _stale(client_version):
    return client_version and client_version != version()


STALE_MSG = ('tesauro.xml changed on disk since you opened this concept (another editor window, '
             'a git pull, ...). Reload the concept; your unsaved changes are still in this window.')


# --------------------------------------------------------------------------
# routes
# --------------------------------------------------------------------------
@app.route('/')
def index():
    return send_from_directory(UI, 'editor.html')


@app.route('/ui/<path:name>')
def ui(name):
    return send_from_directory(UI, name)


@app.route('/media/<path:name>')
def media(name):
    return send_from_directory(os.path.join(DATA, 'tesauro'), name)


@app.route('/api/concepts')
def api_concepts():
    thes = load()
    items = [{'id': c.id, 'es': c.label('es'), 'en': c.labels.get('en', ''), 'status': c.status,
              'has_text': c.has_text(), 'categories': c.categories} for c in thes.concepts.values()]
    items.sort(key=lambda x: _fold(x['es']))
    return jsonify({'concepts': items, 'version': version(), 'categories': [
        {'code': k, 'es': v[0], 'en': v[1]} for k, v in thes.categories.items()], 'site': SITE})


@app.route('/api/category', methods=['POST'])
def api_category():
    """Add a main category (or change the labels of an existing one)."""
    d = request.get_json()
    code = (d.get('code') or '').strip().lower()
    es, en = (d.get('es') or '').strip(), (d.get('en') or '').strip()
    if not re.match(r'^[a-z]{2,8}$', code):
        return jsonify({'ok': False, 'errors': ['code: 2-8 lower-case letters, e.g. "jur"']}), 400
    if not es:
        return jsonify({'ok': False, 'errors': ['Spanish label missing']}), 400
    with lock:
        if _stale(d.get('version')):
            return jsonify({'ok': False, 'errors': [STALE_MSG]}), 409
        tree = _copy_tree()
        defs = tree.getroot().find('categoryDefs')
        old = defs.find('categoryDef[@code="%s"]' % code)
        new = tx.category_defs_element({code: (es, en)})[0]
        if old is not None:
            defs.replace(old, new)
        else:
            defs.append(new)
        ok, errors, _w = save_tree(tree)
        return jsonify({'ok': ok, 'errors': errors, 'version': version()}), (200 if ok else 400)


@app.route('/api/concept/<cid>')
def api_concept(cid):
    thes = load()
    if thes.get(cid) is None:
        return jsonify({'error': 'unknown concept %s' % cid}), 404
    d = conv.concept_to_json(thes, cid)
    for b in d['bibliography']:
        if b['source']:
            r = resolve_source(b['source'])
            b['citation'] = str(r['html']) if r else ''
    for k, v in d['sections'].items():
        d['sections'][k] = v.replace('src="/apps/enciclopedia/data/tesauro/', 'src="/media/')
    d['version'] = version()
    return jsonify(d)


def _concept_from_request(d):
    try:
        return conv.concept_from_json(d), None
    except conv.ConvertError as e:
        return None, str(e)


@app.route('/api/concept/<cid>', methods=['POST'])
def api_save(cid):
    d = request.get_json()
    with lock:
        if _stale(d.get('version')):
            return jsonify({'ok': False, 'errors': [STALE_MSG], 'stale': True}), 409
        new_el, err = _concept_from_request(d)
        if err:
            return jsonify({'ok': False, 'errors': [err]}), 400
        tree = _copy_tree()
        root = tree.getroot()
        old = root.find('concept[@id="%s"]' % cid) if cid != '_new' else None
        new_id = new_el.get('id')
        if new_id != cid and root.find('concept[@id="%s"]' % new_id) is not None:
            return jsonify({'ok': False, 'errors': ['ID %s already exists' % new_id]}), 400
        if old is None and cid != '_new':
            return jsonify({'ok': False, 'errors': ['concept %s no longer exists' % cid]}), 404
        if old is None:                                   # new concept: alphabetical position
            pos = len(root)
            key = _fold(new_el.findtext('label') or new_id)
            for i, c in enumerate(root.findall('concept')):
                if _fold(c.findtext('label') or '') > key:
                    pos = root.index(c)
                    break
            root.insert(pos, new_el)
        else:
            root.replace(old, new_el)
            new_el.tail = old.tail
        renamed = 0
        if old is not None and new_id != cid:              # rename: update every reference
            for el in root.iter('broader', 'sibling', 'related'):
                if el.get('ref') == cid:
                    el.set('ref', new_id)
                    renamed += 1
            for el in root.iter('ref'):
                if el.get('concept') == cid:
                    el.set('concept', new_id)
                    renamed += 1
        ok, errors, warnings = save_tree(tree)
        if not ok:
            return jsonify({'ok': False, 'errors': errors}), 400
        return jsonify({'ok': True, 'id': new_id, 'version': version(), 'renamed_refs': renamed,
                        'warnings': [w for w in warnings if w.startswith('concept %s:' % new_id)]})


@app.route('/api/concept/<cid>', methods=['DELETE'])
def api_delete(cid):
    with lock:
        if _stale(request.args.get('version')):
            return jsonify({'ok': False, 'errors': [STALE_MSG]}), 409
        tree = _copy_tree()
        el = tree.getroot().find('concept[@id="%s"]' % cid)
        if el is None:
            return jsonify({'ok': False, 'errors': ['unknown concept']}), 404
        refs = conv.referrers(tree, cid)
        if refs:
            return jsonify({'ok': False, 'errors': ['still referenced by: ' + ', '.join(refs)]}), 400
        tree.getroot().remove(el)
        ok, errors, _w = save_tree(tree)
        return jsonify({'ok': ok, 'errors': errors, 'version': version()}), (200 if ok else 400)


@app.route('/api/preview', methods=['POST'])
def api_preview():
    d = request.get_json()
    new_el, err = _concept_from_request(d)
    if err:
        return jsonify({'html': '<p style="color:#b00">%s</p>' % err})
    tree = _copy_tree()
    root = tree.getroot()
    old = root.find('concept[@id="%s"]' % d.get('orig_id'))
    if old is not None:
        root.replace(old, new_el)
    else:
        root.append(new_el)
    thes = tx.Thesaurus(tree)
    problems = tx.validate(tree, XSD_PATH, source_exists=lambda s: find_source(s) is not None)
    mine = [(l, m) for l, m in problems if new_el.get('id') in m or l == 'error' and 'line' in m]
    page = tx.render_page(thes, new_el.get('id'), d.get('lang') or 'es', resolve_source)
    return jsonify({'html': render_preview(page), 'problems': mine})


def render_preview(page):
    from markupsafe import escape
    out = ['<h1>%s</h1>' % escape(page['label']),
           '<p class="meta">ID: %s%s</p>' % (escape(page['id']), ''.join(' · ' + str(escape(a)) for a in page['alt_labels']))]
    meta = []
    if page['categories']:
        meta.append(('Categorías', ', '.join(str(escape(c['label'])) for c in page['categories'])))
    for key, title in (('broader', 'Término genérico'), ('children', 'Términos específicos'),
                       ('siblings', 'Términos hermanos'), ('related', 'Términos relacionados')):
        if page[key]:
            meta.append((title, ', '.join('<a href="#" data-goto="%s">%s</a>' % (escape(x['id']), escape(x['label']))
                                         for x in page[key])))
    if meta:
        out.append('<dl class="meta">%s</dl>' % ''.join('<dt>%s</dt><dd>%s</dd>' % m for m in meta))
    for s in page['sections']:
        if s['title']:
            out.append('<h2 class="sec">%s</h2>' % escape(s['title']))
        out.append(str(s['html']))
    if page['footnotes']:
        out.append('<h2>Notas</h2><ol class="notes">%s</ol>' % ''.join(
            '<li id="fn-%d">%s</li>' % (i + 1, n) for i, n in enumerate(page['footnotes'])))
    if page['bibliography']:
        out.append('<h2>Bibliografía</h2><ul class="biblio">%s</ul>' % ''.join(
            '<li>%s</li>' % b['html'] for b in page['bibliography']))
    html = '\n'.join(out)
    return html.replace('src="/apps/enciclopedia/data/tesauro/', 'src="/media/')


@app.route('/api/raw/<cid>')
def api_raw(cid):
    el = load().tree.getroot().find('concept[@id="%s"]' % cid)
    if el is None:
        return jsonify({'error': 'unknown concept'}), 404
    el = etree.fromstring(etree.tostring(el, encoding='utf-8'))
    el.tail = None
    tx._indent(el, 0)
    return jsonify({'xml': etree.tostring(el, encoding='unicode'), 'version': version()})


@app.route('/api/raw/<cid>', methods=['POST'])
def api_raw_save(cid):
    d = request.get_json()
    with lock:
        if _stale(d.get('version')):
            return jsonify({'ok': False, 'errors': [STALE_MSG]}), 409
        try:
            new_el = etree.fromstring(d.get('xml', '').encode('utf-8'))
        except etree.XMLSyntaxError as e:
            return jsonify({'ok': False, 'errors': ['XML syntax: %s' % e]}), 400
        if new_el.tag != 'concept':
            return jsonify({'ok': False, 'errors': ['the root element must be <concept>']}), 400
        if new_el.get('id') != cid:
            return jsonify({'ok': False, 'errors': ['to rename, use the ID field in the form (it updates all references)']}), 400
        tree = _copy_tree()
        old = tree.getroot().find('concept[@id="%s"]' % cid)
        tree.getroot().replace(old, new_el)
        new_el.tail = old.tail
        ok, errors, _w = save_tree(tree)
        return jsonify({'ok': ok, 'errors': errors, 'version': version()}), (200 if ok else 400)


@app.route('/api/search/<kind>')
def api_search(kind):
    q = _fold(request.args.get('q', ''))
    words = q.split()
    out = []
    if kind == 'source':
        for r in ref_data()['fuentes']:
            if (r.get('duplicate_of') or '').strip():
                continue
            hay = _fold(' '.join(r.get(k) or '' for k in ('FuenteID', 'fuenteID', 'author', 'editor', 'title',
                                                            'short_title', 'year', 'container_title')))
            if all(w in hay for w in words):
                sid = source_id(r)
                out.append({'id': sid, 'label': re.sub(r'<[^>]+>', '', str(format_citation(r, 'es')))
                            or (r.get('title') or sid), 'html': str(format_citation(r, 'es'))})
                if len(out) >= 40:
                    break
    elif kind in ('territory', 'place'):
        for r in ref_data()['territories' if kind == 'territory' else 'places']:
            if all(w in _fold(r['id'] + ' ' + r['label']) for w in words):
                out.append(r)
                if len(out) >= 40:
                    break
    return jsonify(out)


@app.route('/api/validate')
def api_validate():
    problems = tx.validate(XML_PATH, XSD_PATH, source_exists=lambda s: find_source(s) is not None)
    return jsonify([{'level': l, 'msg': m} for l, m in problems])


if __name__ == '__main__':
    if not os.path.exists(XML_PATH):
        sys.exit('%s not found - run transform/tesauro_html_to_xml.py first' % XML_PATH)
    url = 'http://127.0.0.1:%d' % PORT
    print('\n  Thesaurus editor: %s   (Ctrl+C to stop)\n  editing %s\n' % (url, XML_PATH))
    if '--no-browser' not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host='127.0.0.1', port=PORT, debug=False)
