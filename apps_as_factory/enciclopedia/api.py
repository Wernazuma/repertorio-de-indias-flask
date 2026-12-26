"""Read-only JSON API (v1) over the HGIS de las Indias gazetteer.

Exposes the same data the Encyclopedia detail pages and CSV downloads already
compute — places, territories, officials/administrators, and external IDs
(foreignkeys) — as a clean, capped JSON API. No login or key: results are
capped (see paginate) and a fair-use note is published on /data-access.

It reuses the data already loaded (and the query/join logic already written) in
``enciclopedia.routes`` — nothing is read from disk a second time.
"""
import re
from flask import Blueprint, jsonify, request, url_for

from .routes import (
    # loaded tables
    gz_info_csv, entidades_csv, infotable_csv, oficiales_csv, oficiales_entity_csv,
    oficiales_foreignkeys_csv, foreignkeys_csv,
    # shared query + helpers
    query_places, query_territories, normalize_string, _last_office,
)

api_bp = Blueprint('api', __name__)

# Result caps for the JSON API (the CSV downloads stay uncapped by default).
DEFAULT_LIMIT = 1000
MAX_LIMIT = 5000


# --------------------------------------------------------------------------
# small value coercers (JSON wants real types + dot decimals)
# --------------------------------------------------------------------------
def _i(v):
    try:
        return int(float(str(v)))
    except (ValueError, TypeError):
        return None


def _f(v):
    """Float from a dot- or comma-decimal string; None if not numeric."""
    try:
        return float(str(v).replace(',', '.'))
    except (ValueError, TypeError):
        return None


def _year4(v):
    """Leading 4-digit year from a plain year or a YYYYMMDD value; None if none."""
    digits = ''.join(ch for ch in str(v or '') if ch.isdigit())
    return int(digits[:4]) if len(digits) >= 4 else None


def _s(v):
    return (v or '').strip() if isinstance(v, str) else (v if v is not None else '')


# --------------------------------------------------------------------------
# pagination
# --------------------------------------------------------------------------
def paginate(rows, args, default=DEFAULT_LIMIT, maximum=MAX_LIMIT):
    """Slice rows by ?limit/?offset (clamped) and return (page, meta)."""
    limit = args.get('limit', type=int)
    if limit is None or limit < 0:
        limit = default
    limit = min(limit, maximum)
    offset = args.get('offset', type=int) or 0
    if offset < 0:
        offset = 0
    page = rows[offset:offset + limit]
    return page, {'total': len(rows), 'count': len(page),
                  'limit': limit, 'offset': offset}


def _ok(page, meta, **extra):
    out = {'meta': meta, 'results': page}
    out.update(extra)
    return jsonify(out)


def _err(status, message):
    resp = jsonify({'error': status, 'message': message})
    resp.status_code = status
    return resp


# --------------------------------------------------------------------------
# indices built once at import (reuse the already-loaded rows)
# --------------------------------------------------------------------------
_OFFICIAL_BY_ID = {}
for _o in oficiales_csv:
    _OFFICIAL_BY_ID.setdefault(_o.get('OficialID'), _o)

_OFFICES_BY_OFFICIAL = {}
_OFFICES_BY_ENTIDAD = {}
for _l in oficiales_entity_csv:
    _OFFICES_BY_OFFICIAL.setdefault(_l.get('OficialID'), []).append(_l)
    _OFFICES_BY_ENTIDAD.setdefault(_l.get('EntidadID'), []).append(_l)

_FK_BY_GZ = {}
for _r in foreignkeys_csv:
    _FK_BY_GZ.setdefault(_r.get('gz_id'), []).append(_r)

_FK_BY_OFFICIAL = {}
for _r in oficiales_foreignkeys_csv:
    _FK_BY_OFFICIAL.setdefault(_r.get('OficialID'), []).append(_r)

# Reverse index for /resolve: "site:foreignID" (and the raw foreignkey column,
# which is already stored as "site:id") -> gz_id. Places only.
_RESOLVE = {}
for _r in foreignkeys_csv:
    _gz = _r.get('gz_id')
    _fk = _s(_r.get('foreignkey')).lower()
    if _fk:
        _RESOLVE.setdefault(_fk, _gz)
    _site = _s(_r.get('foreignsite')).lower()
    _fid = _s(_r.get('foreignID'))
    if _site and _fid:
        _RESOLVE.setdefault('{}:{}'.format(_site, _fid).lower(), _gz)

# First gz_info row per place, for a quick label in /resolve.
_PLACE_ROW_BY_ID = {}
for _r in gz_info_csv:
    _PLACE_ROW_BY_ID.setdefault(_r.get('gz_id'), _r)

# infotable periods per territory, for the period-accurate label/type of the
# territory as it stood during a given office (tenure).
_INFOTABLE_BY_ENTIDAD = {}
for _r in infotable_csv:
    _INFOTABLE_BY_ENTIDAD.setdefault(_r.get('Entidad'), []).append(_r)


def _period_for(entidad_id, year):
    """The infotable period row for this territory covering `year` (its label/type
    at that time). Falls back to the single period when there is only one, else None."""
    rows = _INFOTABLE_BY_ENTIDAD.get(entidad_id, [])
    if not rows:
        return None
    if year is not None:
        for r in rows:
            s = _i(r.get('START'))
            e = _i(r.get('END'))
            s = s if s is not None else -9999
            e = e if e is not None else 9999
            if s <= year <= e:
                return r
    return rows[0] if len(rows) == 1 else None


# --------------------------------------------------------------------------
# serializers (stable snake_case keys)
# --------------------------------------------------------------------------
def _place_url(gz):
    return url_for('enciclopedia.place_detail', place_id=gz) if gz else None


def _territory_url(eid):
    return url_for('enciclopedia.territory_detail', territory_id=eid) if eid else None


def _official_url(oid):
    return url_for('enciclopedia.people_detail', OficialID=oid) if oid else None


def serialize_place(r):
    gz = r.get('gz_id')
    return {
        'type': 'place',
        'gz_id': _i(gz) if _i(gz) is not None else gz,
        'label': _s(r.get('label')),
        'name': _s(r.get('nombre')),
        'category': _s(r.get('categoria')),
        'subcategory': _s(r.get('categoria_especial')),
        'church_category': _s(r.get('iglesia_cat')),
        'served_by': _s(r.get('servido_por')),
        'start': _i(r.get('start')),
        'start_exact': _s(r.get('start_ex')),
        'end': _i(r.get('end_')),
        'end_exact': _s(r.get('end_ex')),
        'lat': _f(r.get('lat')),
        'lon': _f(r.get('lon')),
        'certainty': _s(r.get('cert')),
        'url': _place_url(gz),
    }


def serialize_territory(r):
    eid = r.get('Entidad_ID')
    return {
        'type': 'territory',
        'entidad_id': eid,
        'territory_type': _s(r.get('tipo')),
        'label': _s(r.get('Label')),
        'region': _s(r.get('REG')),
        'start': _i(r.get('START')),
        'end': _i(r.get('END_')),
        'level': _s(r.get('Nivel')),
        'url': _territory_url(eid),
    }


def serialize_office(l):
    oid = l.get('OficialID')
    eid = l.get('EntidadID')
    # Year the tenure sits in, used to pick the territory's period label/type.
    rep_year = (_i(l.get('Posesion_y')) or _i(l.get('Nombramiento_y'))
                or _i(l.get('Primera_Fecha_y')) or _i(l.get('Ultima_Fecha_y'))
                or _i(l.get('Fin_y')))
    period = _period_for(eid, rep_year)
    return {
        'official_id': oid,
        'official_name': _s(l.get('oficial_nombre')),
        'title': _s(l.get('Titulo')),
        'title_2': _s(l.get('Titulo 2')),
        'entidad_id': eid,
        # Generic (time-independent) territory name/type from the link table …
        'territory_name': _s(l.get('entidad_nombre')) or _s(l.get('Entidad_nombre_generico')),
        'territory_type': _s(l.get('Entidad_tipo_generico')),
        # … plus the territory as it stood during this tenure (from infotable).
        'territory_period_label': _s(period.get('Label')) if period else '',
        'territory_period_type': _s(period.get('tipo')) if period else '',
        'territory_period_start': _i(period.get('START')) if period else None,
        'territory_period_end': _i(period.get('END')) if period else None,
        'emanator': _s(l.get('Emanador')),
        'appointment_year': _i(l.get('Nombramiento_y')),
        'possession_year': _i(l.get('Posesion_y')),
        'end_year': _i(l.get('Fin_y')),
        'first_year': _i(l.get('Primera_Fecha_y')),
        'last_year': _i(l.get('Ultima_Fecha_y')),
        'source': _s(l.get('Fuente')),
        'comment': _s(l.get('Comentario')),
        'official_url': _official_url(oid),
        'territory_url': _territory_url(eid),
    }


def _offices_for_official(oid):
    return sorted(_OFFICES_BY_OFFICIAL.get(oid, []),
                  key=lambda x: _i(x.get('Ultima_Fecha_num')) or 0)


def serialize_official(o, include_offices=False):
    oid = o.get('OficialID')
    d = {
        'type': 'official',
        'official_id': oid,
        'name': _s(o.get('NOM_entero')),
        'given_names': _s(o.get('Nombres')),
        'surnames': _s(o.get('Apellidos')),
        'birth_year': _year4(o.get('Nacimiento_y') or o.get('Nacimiento_num')),
        'death_year': _year4(o.get('Fallecimiento_y') or o.get('Fallecimiento_num')),
        'birth_date': _s(o.get('N_date_t')),
        'death_date': _s(o.get('F_date_t')),
        'religious_order': _s(o.get('religious_order')),
        'nobility_title': _s(o.get('titulo_de_nobleza')),
        'birth_place': {
            'settlement': _s(o.get('PlaceOfBirth_Settlement')),
            'gz_id': _s(o.get('PlaceOfBirth_GZ_ID')),
            'province': _s(o.get('PlaceOfBirth_Province')),
            'country': _s(o.get('PlaceOfBirth_Country')),
        },
        'death_place': {
            'settlement': _s(o.get('PlaceOfDeath_Settlement')),
            'gz_id': _s(o.get('PlaceOfDeath_GZ_ID')),
            'province': _s(o.get('Fallecimiento_Province')),
            'country': _s(o.get('PlaceOfDeath_Country')),
        },
        'source': _s(o.get('Fuente')),
        'last_office': _last_office(oid),
        'url': _official_url(oid),
    }
    if include_offices:
        d['offices'] = [serialize_office(l) for l in _offices_for_official(oid)]
    return d


def serialize_place_fk(r):
    site = _s(r.get('foreignsite'))
    fid = _s(r.get('foreignID'))
    prefix = _s(r.get('foreignprefix'))
    return {
        'gz_id': r.get('gz_id'),
        'site': site,
        'foreign_id': fid,
        'key': _s(r.get('foreignkey')),
        'url': (prefix + fid) if (prefix and fid) else '',
    }


def serialize_official_fk(r):
    key = _s(r.get('foreignkey'))
    clean = key.strip('[]').strip()
    prefix = _s(r.get('prefixurl'))
    suffix = _s(r.get('suffixurl'))
    # Most official authorities here are wiki-style, where spaces are underscores.
    url = (prefix + clean.replace(' ', '_') + suffix) if prefix else ''
    return {
        'official_id': r.get('OficialID'),
        'authority': _s(r.get('prefix')),
        'key': key,
        'url': url,
    }


# --------------------------------------------------------------------------
# endpoints
# --------------------------------------------------------------------------
@api_bp.route('/')
def index():
    """Self-describing index of the API."""
    base = url_for('api.index')
    return jsonify({
        'name': 'HGIS de las Indias — data API',
        'version': 'v1',
        'license': 'CC-BY-SA 4.0',
        'citation': 'Geodata from HGIS-Indias, retrieved with ARCA workflow '
                    '(www.hgis-indias.net)',
        'fair_use': 'Open, no key required. Results are capped at {} per request '
                    '(default {}); page with limit & offset. Please be gentle — '
                    'cache results and avoid tight request loops.'.format(MAX_LIMIT, DEFAULT_LIMIT),
        'endpoints': {
            'places': base + 'places',
            'territories': base + 'territories',
            'officials': base + 'officials',
            'official': base + 'officials/<official_id>',
            'offices': base + 'offices',
            'foreignkeys': base + 'foreignkeys?gz_id=… | ?official_id=…',
            'resolve': base + 'resolve?id=whg:167886',
        },
    })


@api_bp.route('/places')
def places():
    rows = query_places(request.args)
    page, meta = paginate(rows, request.args)
    return _ok([serialize_place(r) for r in page], meta)


@api_bp.route('/territories')
def territories():
    rows = query_territories(request.args)
    page, meta = paginate(rows, request.args)
    return _ok([serialize_territory(r) for r in page], meta)


def _match_official(o, name_terms, order, active_year, birth_year, death_year):
    if name_terms:
        hay = ' '.join([_s(o.get('NOM_entero')), _s(o.get('Nombres')),
                        _s(o.get('Apellidos'))])
        candidates = (hay.lower(), normalize_string(hay).lower())
        if not any(t in c for t in name_terms for c in candidates):
            return False
    if order and _s(o.get('religious_order')).lower() != order.lower():
        return False
    if active_year is not None:
        s, e = _i(o.get('RANGE_S')), _i(o.get('RANGE_E'))
        if s is not None and e is not None and not (s <= active_year <= e):
            return False
    if birth_year is not None and _year4(o.get('Nacimiento_y') or o.get('Nacimiento_num')) != birth_year:
        return False
    if death_year is not None and _year4(o.get('Fallecimiento_y') or o.get('Fallecimiento_num')) != death_year:
        return False
    return True


@api_bp.route('/officials')
def officials():
    name = request.args.get('name', '').strip()
    name_terms = [normalize_string(t.strip()).lower() for t in name.split('OR') if t.strip()] if name else []
    order = request.args.get('religious_order', '').strip()
    active_year = request.args.get('active_year', type=int)
    birth_year = request.args.get('birth_year', type=int)
    death_year = request.args.get('death_year', type=int)
    include_offices = request.args.get('include', '').strip() == 'offices'

    rows = [o for o in oficiales_csv
            if _match_official(o, name_terms, order, active_year, birth_year, death_year)]
    page, meta = paginate(rows, request.args)
    return _ok([serialize_official(o, include_offices) for o in page], meta)


@api_bp.route('/officials/<official_id>')
def official(official_id):
    o = _OFFICIAL_BY_ID.get(official_id)
    if o is None:
        return _err(404, 'No official with id {!r}'.format(official_id))
    data = serialize_official(o, include_offices=True)
    data['external_ids'] = [serialize_official_fk(r)
                            for r in _FK_BY_OFFICIAL.get(official_id, [])]
    return jsonify(data)


def _tenure_range(l):
    start = _i(l.get('Primera_Fecha_y')) or _i(l.get('Nombramiento_y')) or _i(l.get('Posesion_y'))
    end = _i(l.get('Ultima_Fecha_y')) or _i(l.get('Fin_y'))
    return start, end


@api_bp.route('/offices')
def offices():
    """Tenure-centric: administrators of a territory (and/or by title/period)."""
    territory = request.args.get('territory', '').strip()
    title = request.args.get('title', '').strip()
    year = request.args.get('year', type=int)
    year_start = request.args.get('year_start', type=int)
    year_end = request.args.get('year_end', type=int)
    if year is not None:
        year_start = year_end = year

    if territory:
        # Resolve to a set of EntidadIDs: exact id, plus territories whose name
        # or variants contain the term.
        tn = normalize_string(territory).lower()
        ent_ids = {territory}
        for t in entidades_csv:
            if tn and (tn in normalize_string(_s(t.get('Nombre'))).lower()
                       or tn in normalize_string(_s(t.get('Variantes'))).lower()):
                ent_ids.add(t.get('Entidad'))
        rows = [l for l in oficiales_entity_csv if l.get('EntidadID') in ent_ids]
    else:
        rows = list(oficiales_entity_csv)

    if title:
        tnorm = normalize_string(title).lower()
        rows = [l for l in rows
                if tnorm in normalize_string(_s(l.get('Titulo'))).lower()
                or tnorm in normalize_string(_s(l.get('Titulo 2'))).lower()]

    if year_start is not None or year_end is not None:
        ys = year_start if year_start is not None else -9999
        ye = year_end if year_end is not None else 9999
        kept = []
        for l in rows:
            s, e = _tenure_range(l)
            s = s if s is not None else -9999
            e = e if e is not None else 9999
            if e >= ys and s <= ye:
                kept.append(l)
        rows = kept

    page, meta = paginate(rows, request.args)
    return _ok([serialize_office(l) for l in page], meta)


@api_bp.route('/foreignkeys')
def foreignkeys():
    """Forward lookup: external IDs for a place (?gz_id=) or official (?official_id=)."""
    gz_id = request.args.get('gz_id', '').strip()
    official_id = request.args.get('official_id', '').strip()
    if gz_id:
        rows = _FK_BY_GZ.get(gz_id, [])
        return _ok([serialize_place_fk(r) for r in rows],
                   {'total': len(rows), 'count': len(rows), 'gz_id': gz_id})
    if official_id:
        rows = _FK_BY_OFFICIAL.get(official_id, [])
        return _ok([serialize_official_fk(r) for r in rows],
                   {'total': len(rows), 'count': len(rows), 'official_id': official_id})
    return _err(400, 'Pass gz_id or official_id.')


@api_bp.route('/resolve')
def resolve():
    """Reverse lookup: external id -> ARCA place. ?id=whg:167886 or ?site=whg&foreign_id=167886."""
    ident = request.args.get('id', '').strip().lower()
    if not ident:
        site = request.args.get('site', '').strip().lower()
        fid = request.args.get('foreign_id', '').strip()
        if site and fid:
            ident = '{}:{}'.format(site, fid)
    if not ident:
        return _err(400, 'Pass id (e.g. whg:167886) or site + foreign_id.')

    gz = _RESOLVE.get(ident)
    if gz is None:
        return _err(404, 'No ARCA place matches {!r}.'.format(ident))
    row = _PLACE_ROW_BY_ID.get(gz, {})
    return jsonify({
        'query': ident,
        'match': {
            'type': 'place',
            'gz_id': _i(gz) if _i(gz) is not None else gz,
            'label': _s(row.get('label')) or _s(row.get('nombre')),
            'url': _place_url(gz),
        },
    })
