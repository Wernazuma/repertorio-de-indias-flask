"""Check the thesaurus end to end.

    py -3.9 transform/tesauro_check.py           (run from apps_as_factory)
    py -3.9 transform/tesauro_check.py --fast    (skip requesting territory/place pages)

1. data/tesauro.xml validates against data/tesauro.xsd, plus the extra rules
   (one target per link, heading depth, no self/cyclic broader, known concept
   ids, and every source id resolves in data/fuentes.csv).
2. The index and every concept page render (HTTP 200) in Spanish and English,
   through the real Flask app (test client, no server needed).
3. Every link on those pages to a thesaurus concept, territory, place or
   source resolves (the target page answers 200).

Unresolved old links (<ref missing>) are listed as warnings, not errors.
Exit code 1 if anything is broken.
"""
import argparse
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
os.chdir(APP)                       # routes.py reads 'data/...' relative to the cwd
sys.path.insert(0, APP)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fast', action='store_true', help='do not request territory/place/source pages')
    args = ap.parse_args()

    from app import create_app
    from enciclopedia import tesauro_xml as tx
    from enciclopedia.routes import _find_source

    app = create_app()
    app.config['TESTING'] = True
    xml_path, xsd_path = tx.data_paths(app.root_path)
    errors, warnings = [], []

    # 1. validation
    for level, msg in tx.validate(xml_path, xsd_path,
                                  source_exists=lambda sid: _find_source(sid)[0] is not None):
        (errors if level == 'error' else warnings).append('XML: ' + msg)
    thes = tx.load(xml_path)
    print('validated %s: %d concepts' % (os.path.relpath(xml_path, APP), len(thes.concepts)))

    # 2. pages
    client = app.test_client()
    targets = defaultdict(set)          # url -> pages linking to it
    href_re = re.compile(r'href="(/apps/enciclopedia/(?:(?:tesauro|territory|place|fuentes)/[^"#?/]+'
                         r'|tesauro/[^"#?/]+/suggest/[a-z_]+))["#?]')
    pages = [('/apps/enciclopedia/tesauro', 'index')]
    pages += [('/apps/enciclopedia/tesauro/%s' % c.id, c.id) for c in thes.published()]
    n = 0
    for lang in ('es', 'en'):
        client.set_cookie('arca_lang', lang) if _new_cookie_api(client) else \
            client.set_cookie('localhost', 'arca_lang', lang)
        for url, name in pages:
            r = client.get(url)
            n += 1
            if r.status_code != 200:
                errors.append('page %s [%s]: HTTP %s' % (url, lang, r.status_code))
                continue
            html = r.get_data(as_text=True)
            if name != 'index':
                label = thes.get(name).label(lang)
                if _esc(label) not in html:
                    errors.append('page %s [%s]: label "%s" not on the page' % (url, lang, label))
                nf = html.count('class="footnote-ref"')
                if nf != html.count('<li id="fn-'):
                    errors.append('page %s [%s]: %d footnote markers but %d footnote texts'
                                  % (url, lang, nf, html.count('<li id="fn-')))
            for m in href_re.finditer(html):
                targets[m.group(1)].add(name)
    print('rendered %d pages (es + en)' % n)

    # 3. link targets
    checked = 0
    for url, froms in sorted(targets.items()):
        kind = url.split('/')[3]
        if '/suggest/' in url:                 # suggestion form of a term
            r = client.get(url)
            if r.status_code != 200:
                errors.append('suggestion form %s -> HTTP %s' % (url, r.status_code))
            continue
        if kind == 'tesauro':
            cid = url.rsplit('/', 1)[1]
            if thes.get(cid) is None:
                errors.append('link to unknown concept %s (from %s)' % (cid, ', '.join(sorted(froms))))
            continue
        if args.fast:
            continue
        r = client.get(url)
        checked += 1
        if r.status_code != 200:
            errors.append('link %s -> HTTP %s (from %s)' % (url, r.status_code, ', '.join(sorted(froms))))
    print('checked %d territory/place/source links and %d suggestion forms' % (checked, len([u for u in targets if '/suggest/' in u])))

    for w in warnings:
        print('WARNING', w)
    for e in errors:
        print('ERROR  ', e)
    print('\n%d errors, %d warnings' % (len(errors), len(warnings)))
    return 1 if errors else 0


def _esc(s):
    from markupsafe import escape
    return str(escape(s))


def _new_cookie_api(client):
    import inspect
    try:
        params = list(inspect.signature(client.set_cookie).parameters)
    except (TypeError, ValueError):
        return False
    return params and params[0] == 'key'


if __name__ == '__main__':
    sys.exit(main())
