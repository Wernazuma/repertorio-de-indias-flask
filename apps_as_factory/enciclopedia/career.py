"""Places of a person's life for the map tab of the prosopographic pages.

* Birth and death: the gazetteer ID given in da_adm_Oficiales. An ID whose place
  lies in another country than the one the record names is a slip in the table
  ("Lima, PER" with the ID of Santiago de Chile) and is not used. Without a
  usable ID, the ID that other records give for the same name and country counts,
  provided they all agree.
* Offices: the capital that the territory had when the office began.
"""
from . import routes as data

# Country codes of the people table that differ from those of the gazetteer
_COUNTRY = {'PAR': 'PRY', 'URU': 'URY', 'ELS': 'SLV'}
_LIFE = {
    'birth': ('PlaceOfBirth_Settlement', 'PlaceOfBirth_Province', 'PlaceOfBirth_Country',
              'PlaceOfBirth_GZ_ID', 'Nacimiento_y', 'N_date_t'),
    'death': ('PlaceOfDeath_Settlement', 'Fallecimiento_Province', 'PlaceOfDeath_Country',
              'PlaceOfDeath_GZ_ID', 'Fallecimiento_y', 'F_date_t'),
}


def _val(row, key):
    return (row.get(key) or '').strip()


def _year(value):
    """Year as int; None for empty cells and slips such as '806'."""
    value = str(value or '').strip()
    return int(value[:4]) if len(value) >= 4 and value[:4].isdigit() and value[0] == '1' else None


def _point(lat, lon):
    """(lat, lon) or None; the gazetteer marks 'no place' with latitude 90."""
    try:
        lat, lon = (float(str(v).replace(',', '.')) for v in (lat, lon))
    except ValueError:
        return None
    return (lat, lon) if abs(lat) < 89 else None


_places = {p['gz_id']: p for p in data.gz_entidades_csv}

_capitals = {}                  # Entidad -> [(start, end, point, gz_id, name)]
for _row in data.capital_csv:
    _pt = _point(_row['lat'], _row['lon'])
    _capitals.setdefault(_row['Entidad_ID'], [])    # empty: capital unknown
    if _pt:
        _capitals[_row['Entidad_ID']].append(
            (int(_row['start']), int(_row['end_']), _pt, _row['gz_id'], _row['Cabecera']))
for _rows in _capitals.values():
    _rows.sort(key=lambda r: r[:2])


# --- birth and death --------------------------------------------------------

def _life_id(person, kind):
    """The gazetteer ID of the record itself, if it fits the country named there."""
    _, _, country, gz_col, _, _ = _LIFE[kind]
    gz_id, country = _val(person, gz_col), _val(person, country)
    place = _places.get(gz_id)
    if place and (not country or _COUNTRY.get(country, country) == place['pais']):
        return gz_id
    return None


_ids_by_name = {}               # (settlement, country) -> {gz_id}
for _person in data.oficiales_csv:
    for _kind, _cols in _LIFE.items():
        _id = _life_id(_person, _kind)
        if _id and _val(_person, _cols[0]):
            _ids_by_name.setdefault((_val(_person, _cols[0]), _val(_person, _cols[2])), set()).add(_id)


def _life_event(person, kind):
    """Birth or death as an entry of the list; None if no place is recorded."""
    settlement, province, country, _, year, date = (_val(person, c) for c in _LIFE[kind])
    gz_id = _life_id(person, kind)
    if not gz_id:
        same = _ids_by_name.get((settlement, country), ()) if settlement else ()
        gz_id = next(iter(same)) if len(same) == 1 else None
    if not (gz_id or settlement or province or country):
        return None
    entry = {'kind': kind, 'dates': date or year}
    point = None
    if gz_id:
        place = _places[gz_id]
        # Some places moved: take the position of the time
        when = _year(year)
        rows = [r for r in data._gz_info_by_id.get(gz_id, ())
                if when and int(r['start']) <= when <= int(r['end_'])] + [place]
        point = next((p for p in (_point(r['lat'], r['lon']) for r in rows) if p), None)
    if point:
        entry.update(point=point, gz_id=gz_id, place=settlement or place['nombre'])
    else:
        entry['place'] = ', '.join(v for v in dict.fromkeys((settlement, province, country)) if v and v != '-')
        entry['reason'] = 'cv_no_gz'
    return entry


# --- offices ----------------------------------------------------------------

def office_years(office):
    """(first, last) known year; None where unknown."""
    first = next((y for y in (_year(_val(office, c)) for c in (
        'Primera_Fecha_y', 'Primera Fecha_num', 'Nombramiento_y', 'Posesion_y')) if y), None)
    last = next((y for y in (_year(_val(office, c)) for c in (
        'Ultima_Fecha_y', 'Ultima_Fecha_num', 'Fin_y')) if y), None)
    return first or last, last or first


def _sort_key(office):
    """Chronological by first date, then last date; undated offices at the end."""
    first, last = office_years(office)

    def full(col, year):
        num = _val(office, col)
        return (num if num.isdigit() and _year(num) == year else str(year or 9999)).ljust(8, '0')[:8]
    return full('Primera Fecha_num', first), full('Ultima_Fecha_num', last)


def _locate_office(office):
    """Fields that place an office: point, gz_id, place, and `capital_years` when
    the capital is recorded for another time only. {'reason': key} if impossible."""
    entity = office['EntidadID']
    rows = _capitals.get(entity)
    if not rows:
        # Loja: no dated capital, only its coordinates in the table of territories
        territory = data._entidad_by_id.get(entity) if rows is None else None
        point = territory and _point(territory['Lat_Capital'], territory['Lon_Capital'])
        if point:
            return {'point': point, 'gz_id': None, 'place': territory['Nombre']}
        return {'reason': 'cv_no_capital'}

    first, last = office_years(office)
    if first is None:
        if len({r[3] for r in rows}) > 1:
            return {'reason': 'cv_undated_moved'}
        row, fits = rows[-1], True
    else:
        # Capital in the first year; else the first one within the office's time;
        # else the one recorded nearest in time (the HGIS ends in 1808).
        def distance(r):
            if r[0] <= first <= r[1]:
                return (0, 0)
            if r[0] <= last and r[1] >= first:
                return (1, r[0])
            return (2, min(abs(r[0] - first), abs(r[1] - first)))
        row = min(rows, key=distance)
        fits = distance(row)[0] < 2
    found = {'point': row[2], 'gz_id': row[3], 'place': row[4]}
    if not fits:
        same = [r for r in rows if r[3] == row[3]]
        found['capital_years'] = (same[0][0], same[-1][1])
    return found


def career(person, offices):
    """(offices in chronological order, entries for the map tab).

    Entries are birth, the offices numbered from 1, and death. Those with a
    `point` can be drawn, the others carry the `reason` as a translation key."""
    offices = sorted(offices, key=_sort_key)
    entries = []
    for number, office in enumerate(offices, 1):
        first, last = office_years(office)
        entries.append(dict(_locate_office(office), kind='office', number=number,
                            office=office, undated=first is None,
                            years=(first, last)))
    birth, death = (_life_event(person, kind) for kind in ('birth', 'death'))
    return offices, [e for e in [birth] + entries + [death] if e]


def has_map(person, entries):
    """Something can be drawn, and the record is a person (not 'xxx Vacante')."""
    return person['nombre_id'] != 'xxx_vacante' and any('point' in e for e in entries)
