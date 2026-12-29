"""Data for the "Create map" tab of the territory pages (static/mapmaker.js).

Several parts, all cut to the surroundings of the territory's shape in the chosen
year and at the chosen level:
  base       the shape itself and the places (gz_info_1.csv: one row per place
             and period, with category, church status and importance)
  agua       rivers and lakes
  obispados  dioceses of that year
  fronteras  frontier areas of that year
  pueblos    indigenous peoples of that year (points)
All but the places come from the same ArcGIS Online account as the shapes.
"""
import gzip
import json
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future

from flask import Response, abort, jsonify, request

from i18n import resolve_locale, vt
from . import bp
from .routes import _entidad_by_id, gz_info_csv, pueblos_csv
from .shapes import (SHAPES_SERVICE, ShapeServiceError, _CACHE_SECONDS, _LAYER, _ask, _fetch_shape,
                     _shape_request)

_EXTRA_SERVICE = SHAPES_SERVICE.replace('00_INDIAS_base_territorios_WFL1', 'hgis_base_aditional_WFL1')
_RIOS, _LAGOS, _PUEBLOS = 23, 27, 19
_PARTS = ('base', 'agua', 'obispados', 'fronteras', 'pueblos')

# Groups of places the user can switch on. A place can belong to several.
PARISH = {'Curato', 'Sagrario'}
HEAD_MISSION = {'Mision cabecera'}
TOWN = {'Ciudad', 'Villa'}
FORT = {'Fuerte', 'Presidio', 'Fortin', 'Plaza', 'Vigia'}
MINING = {'Real de minas', 'Mineral', 'Asiento de minas', 'Rio-Mineral', 'Villa Imperial'}
NOT_A_PLACE = {'Dubleta', '[-]', 'error', ''}


def _groups(row):
    """Letters of the groups a place belongs to: c town, p parish, m head mission,
    f fort, n mining place. The switch "all places" needs no letter."""
    out = ''
    if row['categoria'] in TOWN:
        out += 'c'
    if row['iglesia_cat'] in PARISH:
        out += 'p'
    elif row['iglesia_cat'] in HEAD_MISSION:
        out += 'm'
    if row['parcialidad'].strip().lower() not in ('si', 'yes') and row['categoria'] != 'Parcialidad':
        special = row['categoria_especial']
        if row['categoria'] == 'Fuerte' or special in FORT:
            out += 'f'
        if special in MINING:
            out += 'n'
    return out


def _number(value, kind, default=None):
    try:
        return kind(value)
    except (TypeError, ValueError):
        return default


def _load_places():
    places = []
    for r in gz_info_csv:
        lat, lon = _number(r['lat'], float), _number(r['lon'], float)
        start, end = _number(r['start'], int), _number(r['end_'], int)
        if None in (lat, lon, start, end) or r['categoria'] in NOT_A_PLACE:
            continue
        places.append((start, end, lat, lon, r['gz_id'], r['label'] or r['nombre'], _groups(r),
                       _number(r['importancia'], int, 0), r['categoria'], r['iglesia_cat']))
    places.sort()             # by start: of two rows valid at once, the later one wins
    return places


_places = _load_places()


# --- Cache: what comes from ArcGIS Online, in memory only -------------------
class _Cache:
    """JSON values, kept compressed for an hour. Over `limit` bytes the entries unused
    for longest go. Requests for the same key at the same time share one fetch."""
    OVERHEAD = 500            # rough cost of an entry besides its data

    def __init__(self, limit):
        self.limit, self.size = limit, 0
        self._entries = OrderedDict()         # key -> (time, gzipped JSON)
        self._running = {}                    # key -> Future of the fetch under way
        self._lock = threading.Lock()

    def _drop(self, key):
        self.size -= len(self._entries.pop(key)[1]) + self.OVERHEAD

    def zipped(self, key, make):
        """gzipped JSON of make(), from the cache if possible. Errors are not kept."""
        with self._lock:
            hit = self._entries.get(key)
            if hit and time.time() - hit[0] < _CACHE_SECONDS:
                self._entries.move_to_end(key)
                return hit[1]
            running = self._running.get(key)
            if running is None:
                mine = self._running[key] = Future()
        if running is not None:
            return running.result()           # also raises the error of that fetch
        try:
            data = gzip.compress(json.dumps(make(), separators=(',', ':')).encode('utf-8'), 6)
        except BaseException as exc:
            with self._lock:
                del self._running[key]
            mine.set_exception(exc)
            raise
        with self._lock:
            del self._running[key]
            if key in self._entries:
                self._drop(key)
            self._entries[key] = (time.time(), data)
            self.size += len(data) + self.OVERHEAD
            while self.size > self.limit:
                self._drop(next(iter(self._entries)))
        mine.set_result(data)
        return data

    def get(self, key, make):
        return json.loads(gzip.decompress(self.zipped(key, make)))


_cache = _Cache(25 * 1024 * 1024)


def _shape(*where):
    """The shape (entidad_id, level, year) as a FeatureCollection."""
    return _cache.get(('shape',) + where, lambda: _fetch_shape(*where, preview=True))


def _map_bounds(*where):
    """Bounds of the map around that shape, None if there is no shape."""
    def make():
        shape = _shape(*where)
        return _bounds(shape) if shape['features'] else None
    return _cache.get(('bounds',) + where, make)


def _rings(shape):
    for f in shape['features']:
        g = f['geometry']
        for polygon in ([g['coordinates']] if g['type'] == 'Polygon' else g['coordinates']):
            yield from polygon


def _bounds(shape):
    """(west, south, east, north) of the map: the shape plus half its size around it."""
    xs, ys = zip(*((p[0], p[1]) for ring in _rings(shape) for p in ring))
    west, east, south, north = min(xs), max(xs), min(ys), max(ys)
    pad = max(east - west, north - south, 0.2) / 2
    return west - pad, south - pad, east + pad, north + pad


class _Inside:
    """Point in polygon (even-odd rule), with the edges sorted into latitude bands."""
    BANDS = 400

    def __init__(self, shape):
        edges = [(a[1], a[0], b[1], b[0]) for ring in _rings(shape)
                 for a, b in zip(ring, ring[1:]) if a[1] != b[1]]
        self.south = min(min(e[0], e[2]) for e in edges)
        self.north = max(max(e[0], e[2]) for e in edges)
        self.step = (self.north - self.south) / self.BANDS
        self.bands = [[] for _ in range(self.BANDS)]
        for e in edges:
            for i in range(self._band(min(e[0], e[2])), self._band(max(e[0], e[2])) + 1):
                self.bands[i].append(e)

    def _band(self, lat):
        return min(self.BANDS - 1, max(0, int((lat - self.south) / self.step)))

    def __call__(self, lat, lon):
        if not self.south <= lat <= self.north:
            return False
        inside = False
        for y1, x1, y2, x2 in self.bands[self._band(lat)]:
            if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                inside = not inside
        return inside


def _places_around(shape, year, bounds):
    """[[id, label, lat, lon, groups, importance, inside, category, church], ...]"""
    west, south, east, north = bounds
    inside, lang, found = _Inside(shape), resolve_locale(), {}
    for start, end, lat, lon, gz_id, name, groups, weight, category, church in _places:
        if start <= year <= end and south <= lat <= north and west <= lon <= east:
            found[gz_id] = [gz_id, name, round(lat, 4), round(lon, 4), groups, weight,
                            int(inside(lat, lon)), vt(category, lang),
                            '' if church in ('', 's.d.', '[-]') else vt(church, lang)]
    return list(found.values())


# --- Layers from ArcGIS Online ---------------------------------------------
def _in_year(year):
    return "START<=DATE '{0:04d}-12-31' AND END_>=DATE '{0:04d}-01-01'".format(year)


def _query(service, layer, bounds, name_field, where='1=1', group_field=None):
    width = max(bounds[2] - bounds[0], bounds[3] - bounds[1])
    fields = [name_field] + ([group_field] if group_field else [])
    params = {'where': where, 'outFields': ','.join(fields), 'geometry': ','.join('%.4f' % v for v in bounds),
              'geometryType': 'esriGeometryEnvelope', 'inSR': 4326, 'spatialRel': 'esriSpatialRelIntersects',
              'outSR': 4326, 'geometryPrecision': 4, 'maxAllowableOffset': round(max(0.001, width / 4000), 4),
              'f': 'geojson'}
    data = _ask('/{}/query'.format(layer), params, timeout=40, service=service)
    found = []
    for f in data.get('features', []):
        if f.get('geometry'):
            item = {'name': (f['properties'].get(name_field) or '').strip(), 'geometry': f['geometry']}
            if group_field:
                item['group'] = (f['properties'].get(group_field) or '').strip()
            found.append(item)
    return found


def _frontiers(bounds, year):
    """Without 'Indefinido', a catch-all that before 1601 also covers settled provinces."""
    return _query(SHAPES_SERVICE, _LAYER['fronteras'], bounds, 'Label',
                  _in_year(year) + " AND Entidad_ID<>'XXXXXXXX'")


_people_pages = {(p.get('nombre_pueblo') or '').strip().lower(): (p.get('peopleID') or '').strip()
                 for p in pueblos_csv}


def _peoples(bounds, year):
    """[{name, group, geometry, page}, ...]; page is empty if the people has none."""
    found = _query(_EXTRA_SERVICE, _PUEBLOS, bounds, 'Nombre', _in_year(year), 'Complejo')
    for f in found:
        f['page'] = _people_pages.get(f['name'].lower(), '')
    return found


def _layer_data(part, bounds, year):
    if part == 'agua':
        return {'rivers': _query(_EXTRA_SERVICE, _RIOS, bounds, 'NAME'),
                'lakes': _query(_EXTRA_SERVICE, _LAGOS, bounds, 'Name')}
    if part == 'obispados':
        return {'dioceses': _query(SHAPES_SERVICE, _LAYER['obispado'], bounds, 'Label', _in_year(year))}
    if part == 'fronteras':
        return {'frontiers': _frontiers(bounds, year)}
    return {'peoples': _peoples(bounds, year)}


@bp.route('/territory/<territory_id>/mapa/<part>')
def territory_map_data(territory_id, part):
    if territory_id not in _entidad_by_id or part not in _PARTS:
        abort(404)
    wanted = _shape_request()
    if wanted is None:
        return jsonify({'error': 'request'}), 400
    where = (territory_id,) + wanted
    year = wanted[1]
    try:
        bounds = _map_bounds(*where)
        if bounds is None:
            return jsonify({'error': 'empty'}), 404
        if part == 'base':
            shape = _shape(*where)
            response = jsonify({'shape': [f['geometry'] for f in shape['features']], 'bounds': bounds,
                                'places': _places_around(shape, year, bounds)})
        else:
            data = _cache.zipped((part,) + where, lambda: _layer_data(part, bounds, year))
            if 'gzip' in request.accept_encodings:       # sent as it is kept
                response = Response(data, mimetype='application/json')
                response.headers['Content-Encoding'] = 'gzip'
            else:
                response = Response(gzip.decompress(data), mimetype='application/json')
    except ShapeServiceError:
        return jsonify({'error': 'service'}), 502
    response.headers['Cache-Control'] = 'private, max-age={}'.format(_CACHE_SECONDS)
    response.headers['Vary'] = 'Cookie, Accept-Encoding'
    return response
