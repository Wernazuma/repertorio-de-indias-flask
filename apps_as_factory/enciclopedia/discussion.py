"""Public log of suggestions and free discussion for each Encyclopedia entry.

Every entity (place, territory, person, institution, indigenous people, thesaurus
term) can have one JSON file in the PRIVATE suggestions repo:

    discussion/<scope>/<entity id>.json
        {"entity": ..., "name": ..., "entries": [{...}, ...]}

The file holds only what the page may show: date, kind, public name, the
suggested values and the comment. The real name, the email and the IP address
are never written to it; they stay in the Issue that is opened for the same
submission (each entry carries that Issue's number).

To take an entry off the website, set  "hidden": true  on it in the file, or
delete the entry. The page follows within a few minutes.

Reading costs little: one listing of the whole folder is cached for a short
time, and a file is only fetched when it exists and has changed.
"""
import base64
import json
import re
import threading
import time
import urllib.error
import uuid
from datetime import datetime

from flask import abort, current_app, jsonify, render_template, request, url_for

from . import bp, github_sink
from i18n import resolve_locale, t

FOLDER = 'discussion'
SCOPES = ('place', 'territory', 'people', 'institution', 'pueblo', 'term')

_INDEX_TTL = 120        # seconds the folder listing is reused
_RETRY_AFTER = 30       # pause after a failed listing
_MAX_FILES = 500        # parsed files kept in memory
_lock = threading.Lock()
_index = {'at': 0.0, 'files': None, 'failed': 0.0}
_files = {}             # blob sha -> entries

_EMAIL_IN_TEXT = re.compile(r'[^\s@<>(),;:]+@[^\s@<>(),;:]+\.[^\s@<>(),;:]+')


class Unavailable(Exception):
    """The log cannot be read just now (not the same as an empty log)."""


# --- Storage -------------------------------------------------------------
def _path(scope, entity_id):
    return '{}/{}/{}.json'.format(FOLDER, scope, str(entity_id).replace('/', '_'))


def _fetch(path):
    """(document, sha) of a file; (None, None) if there is none. Raises Unavailable."""
    try:
        _status, data = github_sink._request(
            'GET', '/repos/%s/contents/%s' % (github_sink._repo(), github_sink._quote_path(path)))
        doc = json.loads(base64.b64decode(data.get('content') or '').decode('utf-8-sig'))
        if not isinstance(doc, dict) or not isinstance(doc.get('entries'), list):
            raise ValueError('unexpected content')
        return doc, data.get('sha')
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, None
        raise Unavailable(str(e))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Unavailable(str(e))


def _listing():
    """{path: blob sha} of all log files, cached."""
    now = time.time()
    with _lock:
        if _index['files'] is not None and now - _index['at'] < _INDEX_TTL:
            return dict(_index['files'])
        if now - _index['failed'] < _RETRY_AFTER:
            if _index['files'] is not None:
                return dict(_index['files'])
            raise Unavailable('recent failure')
    try:
        _status, data = github_sink._request(
            'GET', '/repos/%s/git/trees/HEAD:%s?recursive=1' % (github_sink._repo(), FOLDER))
        files = {'{}/{}'.format(FOLDER, e['path']): e['sha']
                 for e in data.get('tree', []) if e.get('type') == 'blob'}
    except urllib.error.HTTPError as e:
        # 404: no log written yet; 409: the repository has no files at all
        files = {} if e.code in (404, 409) else None
    except (urllib.error.URLError, OSError, ValueError):
        files = None
    with _lock:
        if files is None:
            _index['failed'] = now
            if _index['files'] is None:
                raise Unavailable('listing failed')
        else:
            _index.update(at=now, files=files)
        return dict(_index['files'])


def _remember(path, sha, entries):
    with _lock:
        if len(_files) >= _MAX_FILES:
            _files.clear()
        _files[sha] = entries
        if path and _index['files'] is not None:
            _index['files'][path] = sha


def entries_for(scope, entity_id):
    """All visible entries of an entity, newest first. Raises Unavailable."""
    if not github_sink.configured():
        raise Unavailable('not configured')
    path = _path(scope, entity_id)
    sha = _listing().get(path)
    if sha is None:
        return []
    with _lock:
        entries = _files.get(sha)
    if entries is None:
        doc, _sha = _fetch(path)
        entries = doc['entries'] if doc else []
        _remember(None, sha, entries)
    return [e for e in reversed(entries) if isinstance(e, dict) and not e.get('hidden')]


def _public(v):
    """Text as it may be shown: addresses typed into a text are masked."""
    return _EMAIL_IN_TEXT.sub('[…@…]', str(v or '').strip())


def add_entry(scope, entity_id, entity_name, kind, name, comment='', fields=None, issue=None):
    """Append one entry to the entity's log. Returns True on success."""
    if not github_sink.configured():
        return False
    entry = {'id': uuid.uuid4().hex[:8],
             'date': datetime.utcnow().strftime('%Y-%m-%d %H:%M'),
             'kind': kind, 'name': _public(name)}
    shown = {k: _public(v) for k, v in (fields or {}).items() if str(v or '').strip()}
    if shown:
        entry['fields'] = shown
    if comment:
        entry['comment'] = _public(comment)
    if issue:
        entry['issue'] = issue

    path = _path(scope, entity_id)
    for _attempt in range(3):
        try:
            doc, sha = _fetch(path)
            doc = doc or {'entity': entity_id, 'name': entity_name, 'entries': []}
            doc['entries'].append(entry)
            payload = {'message': 'discussion: {} {} ({})'.format(kind, entity_name, entity_id),
                       'content': base64.b64encode(json.dumps(
                           doc, ensure_ascii=False, indent=1).encode('utf-8')).decode('ascii')}
            if sha:
                payload['sha'] = sha
            _status, data = github_sink._request(
                'PUT', '/repos/%s/contents/%s' % (github_sink._repo(), github_sink._quote_path(path)),
                payload)
            _remember(path, data['content']['sha'], doc['entries'])
            return True
        except (Unavailable, urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as e:
            current_app.logger.warning('discussion log %s: %s', path, e)
            time.sleep(0.5)          # often a write at the same moment: read again
    return False


# --- Public name ---------------------------------------------------------
def public_name():
    """The name to display from the submitted form; '' if missing or unusable."""
    from . import suggestions as S
    v = ' '.join(S._clean(request.form.get('screen_name'), 'screen_name').split())
    if len(v) < 2 or '@' in v or S._BAD_TEXT.search(v):
        return ''
    return v


# --- Display -------------------------------------------------------------
def _labels(col):
    """(es, en) label of a suggested field."""
    from . import suggestions as S
    own = {'rows': ('Filas', 'Rows'), 'doc_type': ('Clase de recurso', 'Kind of resource')}
    if col in own:
        return own[col]
    for meta in (S.LT_FIELD_META, S.SRC_FIELD_META):
        if col in meta:
            return meta[col][:2]
    for f in S.OFFICE_FIELD_META + S.BIO_FIELD_META:
        if f[0] == col:
            return f[1], f[2]
    return col, col


def _value(col, val, pick):
    from . import suggestions as S
    if col == 'doc_type':
        menu = S.SOURCE_TYPE_MENU.get(S._src_type_key(val))
        return menu[pick] if menu else val
    if col == 'category':
        return next((c[1 + pick] for c in S.PL_CATEGORIES if c[0] == val), val)
    return val


def _view(entries, lang):
    from . import suggestions as S
    pick = 1 if lang == 'en' else 0
    out = []
    for e in entries:
        rows = []
        for col, val in (e.get('fields') or {}).items():
            rows.append({'label': _labels(col)[pick], 'value': _value(col, val, pick),
                         'link': bool(S._URL.match(str(val)))})
        out.append({'date': str(e.get('date') or '')[:10], 'kind': e.get('kind') or 'comment',
                    'name': e.get('name') or '', 'rows': rows, 'comment': e.get('comment') or ''})
    return out


def _entity_name(scope, entity_id):
    """Name of the entity, or None if there is no such entry in the Encyclopedia."""
    from . import routes as R, suggestions as S
    if scope in ('place', 'territory'):
        return S._src_entity(scope, entity_id)[1]
    if scope == 'people':
        row = next((o for o in R.oficiales_csv
                    if 'persIndias' + (o.get('OficialID') or '') == entity_id), None)
        return row and (row.get('NOM_entero') or entity_id)
    if scope == 'institution':
        row = next((i for i in R.institution_csv if i.get('InstID') == entity_id), None)
        return row and (row.get('Label') or entity_id)
    if scope == 'pueblo':
        row = next((p for p in R.pueblos_csv
                    if entity_id in (p.get('peopleID'), p.get('numID'))), None)
        return row and (row.get('nombre_pueblo') or entity_id)
    if scope == 'term':
        thes = R._tesauro()
        concept = thes.get(entity_id) if thes is not None else None
        return concept.label('es') if concept is not None and concept.status != 'draft' else None
    return None


def _fragment(scope, entity_id, name, sent=False):
    from . import suggestions as S
    try:
        entries, available = _view(entries_for(scope, entity_id), resolve_locale()), True
    except Unavailable as e:
        current_app.logger.warning('discussion log not readable: %s', e)
        entries, available = [], False
    return render_template('_discussion.html', scope=scope, entity_id=entity_id,
                           entity_name=name, entries=entries, available=available, sent=sent,
                           challenge=S.make_challenge(), turnstile_sitekey=S.turnstile_site_key())


@bp.route('/discussion/<scope>/<entity_id>', methods=['GET', 'POST'])
def discussion(scope, entity_id):
    """GET: contents of the discussion tab (loaded when it is opened).
    POST: add a comment; answers with JSON for the script in enc_base.html."""
    from . import suggestions as S
    name = _entity_name(scope, entity_id) if scope in SCOPES else None
    if not name:
        abort(404)
    if request.method == 'GET':
        resp = current_app.make_response(_fragment(scope, entity_id, name))
        resp.headers['X-Robots-Tag'] = 'noindex'
        resp.headers['Cache-Control'] = 'no-store'
        return resp

    def _fail(key):
        return jsonify(ok=False, message=t(key))

    form = request.form
    if (form.get('website') or '').strip() or not S._antibot_pass(form):
        return _fail('suggest_bot')
    if S._embargoed() or S._over_send_cap():
        return _fail('suggest_embargo')
    real = S._clean(form.get('submitter_name'), 'submitter_name')
    email = S._clean(form.get('submitter_email'), 'submitter_email')
    comment = S._clean(form.get('comment'), 'comment')
    shown = public_name()
    if (not real or not shown or not comment or not S._EMAIL.match(email)
            or S._BAD_TEXT.search(real) or S._BAD_TEXT.search(comment)):
        return _fail('disc_invalid')

    # The Issue first: it is the only record of who wrote the comment.
    body = S._issue_table({'Entity': '{} ({})'.format(name, entity_id), 'Page': request.host_url.rstrip('/')
                           + _page_url(scope, entity_id),
                           'Public name': shown, 'Comment': comment, 'IPAddress': S._client_ip(),
                           'User name': real, 'User email': email})
    body += ('\n\nShown on the website. To hide it, set `"hidden": true` on the entry in '
             '[{0}](https://github.com/{1}/blob/HEAD/{2}).\n').format(
                 _path(scope, entity_id), github_sink._repo(),
                 github_sink._quote_path(_path(scope, entity_id)))
    issue = github_sink.create_issue('[discussion] {} ({})'.format(name, entity_id), body,
                                     labels=['discussion', scope])
    if issue is None or not add_entry(scope, entity_id, name, 'comment', shown, comment, issue=issue):
        return _fail('disc_senderror')
    S._record_ip()
    S._record_send()
    return jsonify(ok=True, html=_fragment(scope, entity_id, name, sent=True))


def _page_url(scope, entity_id):
    if scope == 'people':
        return url_for('enciclopedia.people_detail', OficialID=entity_id[len('persIndias'):])
    endpoint, key = {'place': ('place_detail', 'place_id'),
                     'territory': ('territory_detail', 'territory_id'),
                     'institution': ('institucion_detail', 'InstID'),
                     'pueblo': ('pueblos_detail', 'pid'),
                     'term': ('tesauro_detail', 'term')}[scope]
    return url_for('enciclopedia.' + endpoint, **{key: entity_id})
