"""Territory shapes: download of a territory's polygon in a given year and at a
given territorial level, as GeoJSON.

The polygons live in the public ArcGIS Online feature service that the HGIS
workflow publishes (one layer per level; START / END_ are inclusive years stored
as dates). It is the only source: levels and years are asked from the service, so
the choices offered always match what can be downloaded.
"""
import datetime
import json
import time
import urllib.parse
import urllib.request

from flask import Response, abort, jsonify, render_template, request

from i18n import resolve_locale, t as translate
from . import bp
from .routes import _entidad_by_id, _merge_intervals

SHAPES_SERVICE = ("https://services2.arcgis.com/fKO2K6qiLNlgkZ2U/arcgis/rest/"
                  "services/00_INDIAS_base_territorios_WFL1/FeatureServer")

# (key, layer id, es, en), from the smallest to the largest unit
SHAPE_LEVELS = [
    ('partido',         5,  'Partido',            'Partido (district)'),
    ('jurisdiccion',    7,  'Jurisdicción',       'Jurisdiction'),
    ('provincia_menor', 2,  'Provincia menor',    'Minor province'),
    ('provincia',       1,  'Provincia',          'Province'),
    ('provincia_mayor', 3,  'Provincia mayor',    'Major province'),
    ('intendencia',     8,  'Intendencia',        'Intendencia'),
    ('senorio',         0,  'Señorío',            'Señorío'),
    ('audiencia',       11, 'Audiencia',          'Audiencia'),
    ('principal',       4,  'Entidad principal',  'Main division'),
    ('obispado',        6,  'Obispado',           'Bishopric'),
    ('arzobispado',     12, 'Arzobispado',        'Archbishopric'),
    ('fronteras',       9,  'Fronteras',          'Frontiers'),
    ('extranjero',      10, 'Extranjero',         'Foreign territory'),
]
_LAYER = {key: layer for key, layer, _es, _en in SHAPE_LEVELS}
_SHAPE_FIELDS = 'Entidad_ID,Nombre,Label,Tipo,Nivel,Cabecera,GZ_ID,START,END_'

_CACHE_SECONDS = 3600
_years_cache = {}            # entidad_id -> (time, {level: [(start, end), ...]})


class ShapeServiceError(Exception):
    pass


def _ask(path, params, timeout, service=SHAPES_SERVICE):
    url = '{}{}?{}'.format(service, path, urllib.parse.urlencode(params))
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.load(resp)
    except (OSError, ValueError) as exc:
        raise ShapeServiceError(str(exc))
    if 'error' in data:                      # ArcGIS reports errors with status 200
        raise ShapeServiceError(str(data['error']))
    return data


def _year(ms):
    if ms is None:
        return None
    return (datetime.datetime(1970, 1, 1) + datetime.timedelta(milliseconds=ms)).year


def shape_years(entidad_id):
    """{level: [(start, end), ...]}: the years with a shape, per level."""
    cached = _years_cache.get(entidad_id)
    if cached and time.time() - cached[0] < _CACHE_SECONDS:
        return cached[1]
    where = "Entidad_ID='{}'".format(entidad_id.replace("'", "''"))
    data = _ask('/query', {
        'layerDefs': json.dumps([{'layerId': layer, 'where': where, 'outFields': 'START,END_'}
                                 for layer in _LAYER.values()]),
        'returnGeometry': 'false', 'f': 'json'}, timeout=15)
    by_layer = {layer['id']: [(_year(f['attributes']['START']), _year(f['attributes']['END_']))
                              for f in layer.get('features', [])]
                for layer in data.get('layers', [])}
    years = {}
    for key, layer in _LAYER.items():
        spans = [(s, e) for s, e in by_layer.get(layer, []) if s is not None and e is not None]
        if spans:
            years[key] = _merge_intervals(spans)
    _years_cache[entidad_id] = (time.time(), years)
    return years


def _fetch_shape(entidad_id, level, year, preview=False):
    """FeatureCollection in WGS84: full detail (6 decimals, about 10 cm), or
    generalised to about 200 m for the small map on the page."""
    detail = ({'geometryPrecision': 4, 'maxAllowableOffset': 0.002} if preview
              else {'geometryPrecision': 6})
    data = _ask('/{}/query'.format(_LAYER[level]), {
        'where': "Entidad_ID='{0}' AND START<=DATE '{1:04d}-12-31' AND END_>=DATE '{1:04d}-01-01'"
                 .format(entidad_id.replace("'", "''"), year),
        'outFields': _SHAPE_FIELDS, 'outSR': 4326, 'f': 'geojson', **detail},
        timeout=30 if preview else 90)
    features = [f for f in data.get('features', []) if f.get('geometry')]
    for f in features:
        f['properties']['START'] = _year(f['properties'].get('START'))
        f['properties']['END_'] = _year(f['properties'].get('END_'))
    return {'type': 'FeatureCollection',
            'name': '{}_{}_{}'.format(entidad_id, level, year),
            'features': features}


@bp.route('/territory/<territory_id>/formas')
def territory_shape_levels(territory_id):
    """Levels and years with a shape, for the form on the territory page."""
    if territory_id not in _entidad_by_id:
        abort(404)
    try:
        years = shape_years(territory_id)
    except ShapeServiceError:
        return jsonify({'error': 'service'}), 502
    lang = resolve_locale()
    return jsonify({'levels': [{'value': key, 'label': en if lang == 'en' else es, 'years': years[key]}
                               for key, _layer, es, en in SHAPE_LEVELS if key in years]})


def _shape_request():
    """(level, year) of the request, or None if either is missing or invalid."""
    level = request.args.get('level', '').strip().lower()
    year = request.args.get('year', type=int)
    if level not in _LAYER or year is None or not 1 <= year <= 9999:
        return None
    return level, year


@bp.route('/territory/<territory_id>/forma')
def territory_shape(territory_id):
    """Generalised shape for the map on the territory page."""
    if territory_id not in _entidad_by_id:
        abort(404)
    wanted = _shape_request()
    if wanted is None:
        return jsonify({'error': 'request'}), 400
    try:
        shape = _fetch_shape(territory_id, *wanted, preview=True)
    except ShapeServiceError:
        return jsonify({'error': 'service'}), 502
    if not shape['features']:
        return jsonify({'error': 'empty'}), 404
    response = jsonify(shape)
    response.headers['Cache-Control'] = 'max-age={}'.format(_CACHE_SECONDS)
    return response


@bp.route('/territory/<territory_id>/forma-descarga')
def territory_shape_download(territory_id):
    territory = _entidad_by_id.get(territory_id)
    if territory is None:
        abort(404)

    def message(key, status, **kw):
        return render_template('download_empty.html', territory=territory,
                               message=translate(key, **kw)), status

    wanted = _shape_request()
    if wanted is None:
        return message('shape_need', 400)
    level, year = wanted
    try:
        shape = _fetch_shape(territory_id, level, year)
    except ShapeServiceError:
        return message('shape_service', 502)
    if not shape['features']:
        return message('shape_empty', 404, year=year)
    response = Response(json.dumps(shape, ensure_ascii=False, separators=(',', ':')),
                        mimetype='application/geo+json')
    response.headers.set('Content-Disposition', 'attachment', filename=shape['name'] + '.geojson')
    return response
