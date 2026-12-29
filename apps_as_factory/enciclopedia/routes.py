import csv, os, random, unicodedata, re
from flask import Flask, render_template, request, jsonify, Response, send_from_directory, abort, current_app
from rapidfuzz import fuzz as _rf_fuzz
from functools import lru_cache
from fuzzywuzzy import fuzz
from io import StringIO
from i18n import resolve_locale, t as translate, timespan
from . import bp

# Configure Flask
#app = Flask(__name__, static_url_path='/static')

# Function to read data from CSV files
def read_csv(filename):
    data = []
    # utf-8-sig: tolerate a BOM (Excel / the source table), else the first
    # column name would start with '﻿'.
    with open(filename, 'r', encoding='utf-8-sig') as file:
        reader = csv.DictReader(file, delimiter=';')
        for row in reader:
            data.append(row)
    return data

# Read the CSV files
gz_entidades_csv = read_csv('data/gz_entidades.csv')
church_csv = read_csv('data/gz_iglesia.csv')
name_csv = read_csv('data/gz_nombres.csv')
category_csv = read_csv('data/gz_categoria.csv')
geometry_csv = read_csv('data/gz_geometry.csv')
cabildo_csv = read_csv('data/gz_cabildo.csv')
foreignkeys_csv = read_csv('data/gz_foreignkeys.csv')
reference_gazetteer_csv = read_csv('data/reference_gazetteer.csv')
gz_info_csv = read_csv('data/gz_info_1.csv')
capital_csv = read_csv('data/Cabeceras-Entidades.csv')
institution_csv = read_csv('data/instituciones.csv')

oficiales_entity_csv = read_csv('data/da_adm_Oficial_link.csv')
infotable_csv = read_csv('data/infotable.csv')
fuentes_entidades_csv = read_csv('data/entidades_fuentes.csv')
entidades_csv = read_csv('data/entidades.csv')

fuentes_csv = read_csv('data/fuentes.csv')
oficiales_csv = read_csv('data/da_adm_Oficiales.csv')
oficiales_foreignkeys_csv = read_csv('data/da_adm_Oficiales_foreignkeys.csv')


def _repair_accents(text):
    """Undo UTF-8 text that was once read as Latin-1 ('CaquetÃ¡' -> 'Caquetá')."""
    if 'Ã' in text or 'Â' in text:
        for encoding in ('cp1252', 'latin-1'):
            try:
                return text.encode(encoding).decode('utf-8')
            except UnicodeError:
                pass
    return text


def _read_variants(filename, id_field, name_field):
    """{id: [variant, ...]} from a variants table, without repetitions."""
    variants = {}
    if os.path.isfile(filename):
        for row in read_csv(filename):
            name = _repair_accents((row.get(name_field) or '').strip())
            names = variants.setdefault((row.get(id_field) or '').strip(), [])
            if name and name not in names:
                names.append(name)
    return {key: names for key, names in variants.items() if key and names}


def _use_variants(rows, id_field, field, variants):
    """Replace the old variants field of `rows` by the names of the variants
    table, for display, search, API and downloads alike. If the table has no rows
    at all (blank export) the old field stays, else every variant would vanish."""
    if variants:
        for row in rows:
            row[field] = ' @ '.join(variants.get(row[id_field], []))


place_variants = _read_variants('data/gz_variantes.csv', 'gz_id', 'Variante')
territory_variants = _read_variants('data/entidades_variantes.csv', 'Entidad', 'Nombre')
_use_variants(gz_entidades_csv, 'gz_id', 'variantes', place_variants)
_use_variants(gz_info_csv, 'gz_id', 'variantes', place_variants)
_use_variants(entidades_csv, 'Entidad', 'Variantes', territory_variants)


#############################################
### reference_gazetteer belonging helpers ###
#############################################
# reference_gazetteer.csv is wide: each place row carries one column-set per
# administrative level (jurisdiccion, provincia, ... obispado) rather than one
# row per belonging (as the old espartede.csv did). These helpers explode a wide
# row back into the per-level "belonging" dicts the templates/filters expect,
# keyed the same way espartede rows were (Nivel, polygon_*, overlap_*).

def _to_int(value, default):
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return default

# The wide file has no per-level "type" column, and an entity's type is
# period-specific (e.g. JUNEMXMX was a Corregimiento 1574-1786, then a
# Jurisdiccion). We recover the type valid for a belonging's time slice from
# infotable.csv, falling back to the canonical entidades.csv type.
tipo_by_entidad = {e['Entidad']: e.get('tipo', '') for e in entidades_csv}
infotable_by_entidad = {}
for _inf in infotable_csv:
    infotable_by_entidad.setdefault(_inf['Entidad'], []).append(
        (_to_int(_inf.get('START'), -99999), _to_int(_inf.get('END'), 99999), _inf.get('tipo', ''))
    )

def _tipo_for_period(entidad, overlap_start):
    """Entity type valid at overlap_start (period-accurate), else canonical."""
    start = _to_int(overlap_start, None)
    if start is not None:
        for ist, ien, tp in infotable_by_entidad.get(entidad, []):
            if tp and ist <= start <= ien:
                return tp
    return tipo_by_entidad.get(entidad, '')

# (Nivel value used by templates, column prefix in reference_gazetteer.csv)
REF_LEVELS = [
    ('Jurisdiccion',    'jurisdiccion'),
    ('Provincia',       'provincia'),
    ('Provincia_Menor', 'provincia_menor'),
    ('Provincia_Mayor', 'provincia_mayor'),
    ('Partido',         'partido'),
    ('Audiencia',       'audiencia'),
    ('Obispado',        'obispado'),
    ('Principal',       'principal'),
]

# Territory types / titles offered in the place-search drop-down:
# (value, es_label, en_label, exact). The value is compared, ignoring case and
# accents, with the period-specific `tipo` of infotable.csv: by default every
# type CONTAINING it matches (Audiencia -> Audiencia Real, Primera Audiencia...),
# with exact=True only the type itself. English labels follow the thesaurus.
TERR_TYPE_OPTIONS = [
    ('Alcaldia Mayor',     'Alcaldía mayor',     'Alcaldía mayor',     False),
    ('Audiencia',          'Audiencia',          'Audiencia',          False),
    ('Capitania a Guerra', 'Capitanía a guerra', 'Capitanía a guerra', False),
    ('Comandancia',        'Comandancia',        'Commandancy',        False),
    ('Corregimiento',      'Corregimiento',      'Corregimiento',      False),
    ('Fronteras',          'Fronteras',          'Frontiers',          True),
    ('Gobernacion',        'Gobernación',        'Gobernación',        False),
    ('Intendencia',        'Intendencia',        'Intendencia',        False),
    ('Jurisdiccion',       'Jurisdicción',       'Jurisdiction',       False),
    ('Misiones',           'Misiones',           'Missions',           False),
    ('Obispado',           'Obispado',           'Bishopric',          False),
    ('Partido',            'Partido',            'District (partido)', False),
    ('Provincia',          'Provincia',          'Province',           True),
    ('Subdelegacion',      'Subdelegación',      'Subdelegación',      False),
    ('Tenencia',           'Tenencia',           'Tenencia',           False),
]


def _terr_type_options(lang):
    """[(value, label)] for the drop-down, alphabetical in the page language."""
    opts = [(v, en if lang == 'en' else es) for v, es, en, _exact in TERR_TYPE_OPTIONS]
    return sorted(opts, key=lambda o: normalize_string(o[1]).lower())

# Territory Entidad ID -> its generic region (kept for other callers).
entidad_region = {t['Entidad']: (t.get('Region') or '').strip()
                  for t in entidades_csv if t.get('Entidad')}

# Territory Entidad ID -> its own name.
entidad_nombre = {t['Entidad']: (t.get('Nombre') or '').strip()
                  for t in entidades_csv if t.get('Entidad')}

# Places carry a 3-letter region CODE (gz_entidades.region); territories carry a
# full name (entidades.Region). The place-search "generic region" filter narrows
# by the PLACE's own region, so it uses the codes (and the friendly names below).
REGION_CODE_TO_NAME = {
    "NES": "Nueva España",
    "GDJ": "Nueva Galicia y Septentrion",
    "GUA": "Guatemala",
    "SDO": "Santo Domingo",
    "VEN": "Venezuela",
    "TFI": "Tierra Firme",
    "NGR": "Nuevo Reino de Granada",
    "QUI": "Quito",
    "PER": "Peru",
    "CHA": "Charcas",
    "CHL": "Chile",
    "RPL": "Rio de la Plata",
    "FIL": "Filipinas",
    "EXT": "Exterior",
}

# gz_id -> place region code, and the region checkbox options (code, label) that
# actually occur among places, ordered by friendly name.
# Places deliberately kept out of search results: a dummy record (1000000) and
# two copyright-trap "non-places" (3130313, 3133130) that flag uncited reuse of
# the dataset. Their detail pages still resolve by direct URL.
EXCLUDED_PLACE_IDS = {'1000000', '3130313', '3133130'}

gz_region = {e['gz_id']: (e.get('region') or '').strip() for e in gz_entidades_csv}
PLACE_REGION_OPTIONS = sorted(
    {code for code in gz_region.values() if code},
    key=lambda c: REGION_CODE_TO_NAME.get(c, c),
)
PLACE_REGION_OPTIONS = [(c, REGION_CODE_TO_NAME.get(c, c)) for c in PLACE_REGION_OPTIONS]

# The reference gazetteer stops at a final time-slice (overlap_end caps ~1807).
# Concrete years beyond that would otherwise match no belonging slice, so the
# belonging year filter clamps the query at this ceiling. Set on index build.
_MAX_OVERLAP_END = 9999


# Lazy index for the belonging filter, so a name search compares against the
# ~1.7k DISTINCT territories, not ~650k exploded belonging rows.
#   name_index: entidad_id -> {'names': set(normalized), 'niveles': set, 'region': str}
#   members:    entidad_id -> [(gz_id, overlap_start, overlap_end), ...]
# Built on first use (needs fold_name, which is defined further down).
_TERR_INDEX = None


def _build_territory_index():
    global _MAX_OVERLAP_END
    name_index, members = {}, {}
    max_end = 0
    for row in reference_gazetteer_csv:
        gz = row['gz_id']
        ostart = row.get('overlap_start', '')
        oend = row.get('overlap_end', '')
        _e = _to_int(oend, 0)
        if _e and _e < 9999 and _e > max_end:
            max_end = _e
        for nivel, prefix in REF_LEVELS:
            ent = (row.get(prefix + '_entidad_id') or '').strip()
            if not ent:
                continue
            rec = name_index.get(ent)
            if rec is None:
                names = {fold_name(v) for v in ((row.get(prefix + '_label') or '').strip(),
                                                entidad_nombre.get(ent, '')) if v}
                for vv in (territory_variants.get(ent, []) if territory_variants
                           else (row.get(prefix + '_variantes') or '').split('@')):
                    vv = vv.strip()
                    if vv:
                        names.add(fold_name(vv))
                name_index[ent] = {'names': names, 'niveles': {nivel},
                                   'region': entidad_region.get(ent, '')}
            else:
                rec['niveles'].add(nivel)
            members.setdefault(ent, []).append((gz, ostart, oend))
    if max_end:
        _MAX_OVERLAP_END = max_end
    return name_index, members


def _territory_index():
    global _TERR_INDEX
    if _TERR_INDEX is None:
        _TERR_INDEX = _build_territory_index()
    return _TERR_INDEX


def _territories_matching(qnorm, level_set):
    """Entidad IDs whose name fuzzy-matches qnorm (substring, then rapidfuzz
    token_set_ratio >= 88) and sit at one of the chosen structural level(s).
    (Generic region is a property of the PLACE, filtered separately.)"""
    name_index, _ = _territory_index()
    out = set()
    for ent, rec in name_index.items():
        if level_set and not (rec['niveles'] & level_set):
            continue
        if qnorm:
            hit = False
            for nm in rec['names']:
                if nm and (qnorm in nm or _rf_fuzz.token_set_ratio(qnorm, nm) >= 88):
                    hit = True
                    break
            if not hit:
                continue
        out.add(ent)
    return out


def _terr_type_matcher(terr_type):
    """Predicate telling whether a (period-specific) type matches terr_type."""
    q = normalize_string(terr_type).lower()
    exact = any(o[3] and normalize_string(o[0]).lower() == q for o in TERR_TYPE_OPTIONS)

    def matches(tipo):
        tp = normalize_string(tipo or '').lower().strip()
        return bool(tp) and (tp == q if exact else q in tp)
    return matches


def _terr_type_rows(entidad, matches):
    """[(start, end, tipo)] of the territory's periods whose type matches.
    Territories without any infotable row use their canonical type throughout."""
    rows = (infotable_by_entidad.get(entidad)
            or [(-99999, 99999, tipo_by_entidad.get(entidad, ''))])
    return sorted(r for r in rows if matches(r[2]))


def _terr_type_periods(entidad, terr_type):
    """[(start, end)] during which the territory held a type matching terr_type."""
    return [(s, e) for s, e, _tp in _terr_type_rows(entidad, _terr_type_matcher(terr_type))]


def _territory_titles(entidad, matches, year_start, year_end):
    """The matching titles a territory held within the year range, one entry per
    title: [(tipo, START, END)], consecutive periods of a title joined."""
    lo = year_start if year_start is not None else -99999
    hi = year_end if year_end is not None else 99999
    out = []
    for s, e, tp in _terr_type_rows(entidad, matches):
        if e < lo or s > hi:
            continue
        if out and out[-1][0] == tp and s <= out[-1][2] + 1:
            out[-1][2] = max(out[-1][2], e)
        else:
            out.append([tp, s, e])
    return [tuple(r) for r in out]


def _places_for_territories(match_ents, keep_ids, year_start, year_end, terr_type=''):
    """Union the gz_ids that belong to any matched territory, restricted to
    keep_ids and (optionally) the year range via the belonging time slices.
    With terr_type, the territory must have held that type while the place
    belonged to it (and within the year range, if given)."""
    _, members = _territory_index()
    # The data's final slice ends at _MAX_OVERLAP_END (~1807); clamp the query so
    # a concrete year at/after that boundary still matches the latest slice
    # instead of silently returning nothing.
    ys = min(year_start, _MAX_OVERLAP_END) if year_start is not None else None
    filtered = set()
    for ent in match_ents:
        periods = None
        if terr_type:
            periods = _terr_type_periods(ent, terr_type)
            if not periods:
                continue
        for gz, os_, oe_ in members.get(ent, []):
            if gz not in keep_ids or gz in filtered:
                continue
            if periods is not None:
                lo = max(_to_int(os_, 0), ys if ys is not None else -99999)
                hi = min(_to_int(oe_, 9999), year_end if year_end is not None else 99999)
                if not any(max(lo, a) <= min(hi, b) for a, b in periods):
                    continue
            if ys is not None or year_end is not None:
                try:
                    s = int(float(os_)) if os_ else 0
                    e = int(float(oe_)) if oe_ else 9999
                    if ys is not None and e < ys:
                        continue
                    if year_end is not None and s > year_end:
                        continue
                except (ValueError, TypeError):
                    continue
            filtered.add(gz)
    return filtered


def reference_belongings(row):
    """Explode one wide reference_gazetteer row into per-level belonging dicts."""
    out = []
    ostart = row.get('overlap_start', '')
    oend = row.get('overlap_end', '')
    for nivel, prefix in REF_LEVELS:
        ent = (row.get(prefix + '_entidad_id') or '').strip()
        label = (row.get(prefix + '_label') or '').strip()
        if not ent and not label:
            continue
        out.append({
            'gz_id': row['gz_id'],
            'Nivel': nivel,
            'polygon_label': label,
            'polygon_variantes': row.get(prefix + '_variantes', ''),
            'polygon_entidad_id': ent,
            'polygon_tipo': _tipo_for_period(ent, ostart) or nivel,
            'overlap_start': ostart,
            'overlap_end': oend,
        })
    return out

def _combine_belongings(parts):
    """Join the belongings of one place that follow each other without a gap in
    the same territory with the same name and type. The table starts a new slice
    for all levels whenever the territory of ANY level changes."""
    out = []
    latest = {}                 # (level, territory, type, name) -> its last row
    for part in sorted(parts, key=lambda p: _to_int(p['overlap_start'], 0)):
        key = (part['Nivel'], part['polygon_entidad_id'], part['polygon_tipo'], part['polygon_label'])
        last = latest.get(key)
        if last and _to_int(part['overlap_start'], 0) <= _to_int(last['overlap_end'], 9999) + 1:
            if _to_int(part['overlap_end'], 9999) > _to_int(last['overlap_end'], 9999):
                last['overlap_end'] = part['overlap_end']
        else:
            latest[key] = dict(part)
            out.append(latest[key])
    return out


# gz_id -> its wide rows (one per time slice), for quick per-place lookup.
reference_by_gzid = {}
for _r in reference_gazetteer_csv:
    reference_by_gzid.setdefault(_r['gz_id'], []).append(_r)

def reference_parts_for(gz_ids):
    """Yield exploded belonging dicts for the given gz_ids (used by search/download)."""
    for row in reference_gazetteer_csv:
        if row['gz_id'] not in gz_ids:
            continue
        for part in reference_belongings(row):
            yield part


#################################################
### Territory hierarchy (depends-on / subordinate)
#################################################
# The old jerarquia.csv only carried a partial hierarchy (often just the
# provincia link) and rendered the wrong time span. Instead we DERIVE the full
# stack from reference_gazetteer's per-level columns: for a territory E we look
# at the places it contains, read the higher-level slots (jurisdiccion,
# provincia*, audiencia, obispado, principal), and -- for obispados -- climb to
# the arzobispado via Obispado-Arzobispado.csv. Overlap ranges are merged, then
# split by the superior's period-specific type/name from infotable so, e.g.,
# PRGDDU00 shows "Gob.-Cap. Gen. de Nueva Vizcaya" until 1786 and
# "Gob.-Intendencia de Durango" thereafter.

obispado_arzobispado_csv = read_csv('data/Obispado-Arzobispado.csv')
arzobispado_by_obispado = {}
for _oa in obispado_arzobispado_csv:
    arzobispado_by_obispado.setdefault((_oa.get('Obispado') or '').strip(), []).append(_oa)

entidades_by_id = {e['Entidad']: e for e in entidades_csv}

# Entidad -> [(start, end, tipo, label)] period-specific attributes for display.
infotable_periods = {}
for _inf in infotable_csv:
    infotable_periods.setdefault(_inf['Entidad'], []).append((
        _to_int(_inf.get('START'), -99999), _to_int(_inf.get('END'), 99999),
        _inf.get('tipo', ''), _inf.get('Label', '')))

# Civil containment ladder (smallest first) + the cross-cutting slots.
_LADDER = ['partido', 'jurisdiccion', 'provincia_menor', 'provincia', 'provincia_mayor']
_ALL_SLOTS = _LADDER + ['audiencia', 'obispado', 'principal']

# For an entity at a given level, which superior levels the "depends on" shows.
_SUPERIOR_RULES = {
    'partido':         ['jurisdiccion', 'provincia_menor', 'provincia', 'provincia_mayor', 'obispado', 'audiencia', 'principal'],
    'jurisdiccion':    ['provincia_menor', 'provincia', 'provincia_mayor', 'obispado', 'audiencia', 'principal'],
    'provincia_menor': ['provincia', 'provincia_mayor', 'audiencia', 'principal'],
    'provincia':       ['provincia_mayor', 'audiencia', 'principal'],
    'provincia_mayor': ['audiencia', 'principal'],
    'audiencia':       ['principal'],
    'obispado':        ['arzobispado'],
    'arzobispado':     [],
    'principal':       [],
}
# Display/sort order of the superior (and subordinate) levels.
_LEVEL_ORDER = ['jurisdiccion', 'provincia_menor', 'provincia', 'provincia_mayor',
                'obispado', 'audiencia', 'arzobispado', 'principal', 'partido']

# entidad_id -> reference rows it appears in (any slot), once each.
ref_rows_by_entity = {}
for _r in reference_gazetteer_csv:
    _seen = set()
    for _pref in _ALL_SLOTS:
        _eid = (_r.get(_pref + '_entidad_id') or '').strip()
        if _eid and _eid not in _seen:
            _seen.add(_eid)
            ref_rows_by_entity.setdefault(_eid, []).append(_r)


def _row_level(eid, row):
    """The finest slot the entity fills in this particular reference row."""
    for lvl in _ALL_SLOTS:
        if (row.get(lvl + '_entidad_id') or '').strip() == eid:
            return lvl
    return None


def _entity_level(eid):
    """The finest slot the entity ever fills (its 'own' level), for sorting."""
    rows = ref_rows_by_entity.get(eid, [])
    for lvl in _ALL_SLOTS:
        if any((r.get(lvl + '_entidad_id') or '').strip() == eid for r in rows):
            return lvl
    return None


def _merge_intervals(intervals):
    """Merge overlapping/adjacent (gap <= 1) [start, end] year ranges."""
    out = []
    for s, e in sorted(set(intervals)):
        if out and s <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _period_rows(eid, a, b):
    """Split [a, b] by the entity's infotable periods -> (start, end, tipo, label)."""
    out = []
    for ps, pe, tipo, label in sorted(infotable_periods.get(eid, [])):
        s, e = max(a, ps), min(b, pe)
        if s <= e:
            out.append((s, e, tipo, label))
    if not out:
        ent = entidades_by_id.get(eid, {})
        out = [(a, b, ent.get('tipo', ''), ent.get('Nombre', ''))]
    return out


def _dedup_periods(rows):
    """Drop identical (tipo, label) periods and merge their contiguous spans."""
    grouped = {}
    for s, e, tipo, label in rows:
        grouped.setdefault((tipo, label), []).append((s, e))
    out = []
    for (tipo, label), ivs in grouped.items():
        for s, e in _merge_intervals(ivs):
            out.append((s, e, tipo, label))
    return out


def _min_level(levels):
    """The most-specific level (earliest in the display order) among those given."""
    return min(levels, key=lambda l: _LEVEL_ORDER.index(l) if l in _LEVEL_ORDER else 99)


def territory_superiors(eid):
    """Territories this one depends on, per the per-nivel rule, with
    period-accurate names and merged chronology."""
    rows = ref_rows_by_entity.get(eid, [])
    acc = {}          # superior entidad_id -> {'ivs': [(start,end)], 'lvls': {slot}}
    is_obispado = False
    for r in rows:
        rl = _row_level(eid, r)
        if rl is None:
            continue
        if rl == 'obispado':
            is_obispado = True
        os_ = _to_int(r.get('overlap_start'), None)
        oe = _to_int(r.get('overlap_end'), None)
        if os_ is None or oe is None:
            continue
        for slvl in _SUPERIOR_RULES.get(rl, []):
            if slvl == 'arzobispado':
                continue
            seid = (r.get(slvl + '_entidad_id') or '').strip()
            if seid and seid != eid:
                d = acc.setdefault(seid, {'ivs': [], 'lvls': set()})
                d['ivs'].append((os_, oe))
                d['lvls'].add(slvl)
    if is_obispado:  # obispado -> arzobispado from the dedicated table
        for oa in arzobispado_by_obispado.get(eid, []):
            aeid = (oa.get('Arzobispado') or '').strip()
            s = _to_int(oa.get('START'), None)
            e = _to_int(oa.get('END_'), None)
            if aeid and aeid != eid and s is not None and e is not None:
                d = acc.setdefault(aeid, {'ivs': [], 'lvls': set()})
                d['ivs'].append((s, e))
                d['lvls'].add('arzobispado')

    out = []
    for seid, d in acc.items():
        lvl = _min_level(d['lvls'])
        for a, b in _merge_intervals(d['ivs']):
            for s, e, tipo, label in _dedup_periods(_period_rows(seid, a, b)):
                out.append({'Ent_sup': seid, 'sup_tipo': tipo, 'sup_Label': label,
                            'level': lvl, 'START': s, 'END': e})
    out.sort(key=lambda d: (_LEVEL_ORDER.index(d['level']), d['START']))
    return out


def territory_subordinates(eid):
    """Territories that depend on this one (inverse of the rule)."""
    rows = ref_rows_by_entity.get(eid, [])
    acc = {}
    for r in rows:
        rl = _row_level(eid, r)
        if rl is None:
            continue
        os_ = _to_int(r.get('overlap_start'), None)
        oe = _to_int(r.get('overlap_end'), None)
        if os_ is None or oe is None:
            continue
        for slvl in _ALL_SLOTS:
            if slvl == rl or rl not in _SUPERIOR_RULES.get(slvl, []):
                continue
            feid = (r.get(slvl + '_entidad_id') or '').strip()
            if feid and feid != eid:
                d = acc.setdefault(feid, {'ivs': [], 'lvls': set()})
                d['ivs'].append((os_, oe))
                d['lvls'].add(slvl)
    # if E is an arzobispado, its subordinate obispados come from the table
    for oa in obispado_arzobispado_csv:
        if (oa.get('Arzobispado') or '').strip() == eid:
            feid = (oa.get('Obispado') or '').strip()
            s = _to_int(oa.get('START'), None)
            e = _to_int(oa.get('END_'), None)
            if feid and feid != eid and s is not None and e is not None:
                d = acc.setdefault(feid, {'ivs': [], 'lvls': set()})
                d['ivs'].append((s, e))
                d['lvls'].add('obispado')

    out = []
    for feid, d in acc.items():
        lvl = _min_level(d['lvls'])
        for a, b in _merge_intervals(d['ivs']):
            for s, e, tipo, label in _dedup_periods(_period_rows(feid, a, b)):
                out.append({'Entidad': feid, 'tipo': tipo, 'Label': label,
                            'level': lvl, 'START': s, 'END': e})
    out.sort(key=lambda d: (_LEVEL_ORDER.index(d['level']), d['START']))
    return out


########################
### Helper functions ###
########################

def stopwordremove(inputstring):
    # Remove specified Spanish stopwords
    stopwords = [' de ', ' la ', ' el ', ' del ', ' las ', ' los ', ' Nuestra Señora ']
    for stopword in stopwords:
        inputstring = inputstring.replace(stopword, ' ')
    inputstring = re.sub(r' +', ' ', inputstring)  # Remove extra spaces
    return inputstring.strip()

def normalize(inputstring):
    # Clean punctuation and apply transformations
    inputstring = re.sub(r'[\.,;:-]', '', str(inputstring))  # Clean punctuation
    inputstring=re.sub(r'á', 'a',  str(inputstring))
    inputstring=re.sub(r'é', 'e',  str(inputstring))
    inputstring=re.sub(r'í', 'i',  str(inputstring))
    inputstring=re.sub(r'ó', 'o',  str(inputstring))
    inputstring=re.sub(r'ú', 'u',  str(inputstring))
    inputstring = re.sub(r'x([aeiouáéíóú])', r'j\1', inputstring)
    inputstring = re.sub(r'X([aeiouáéíóú])', r'J\1', inputstring)
    inputstring = re.sub(r'g([éeií])', r'j\1', inputstring)
    inputstring = re.sub(r'G([éeíi])', r'J\1', inputstring)
    inputstring = re.sub(r'gu', 'hu', inputstring)
    inputstring = re.sub(r'Gu', 'Hu', inputstring)
    inputstring = re.sub(r'v', 'b', inputstring)
    inputstring = re.sub(r'tz', 'z', inputstring)
    inputstring = re.sub(r'y', 'i', inputstring)
    inputstring = re.sub(r'z', 's', inputstring)
    inputstring = re.sub(r's([éeíi])', r'c\1', inputstring)
    inputstring = re.sub(r'ñ', r'n', inputstring)
    inputstring = re.sub(r'Ñ', r'N', inputstring)
    inputstring = re.sub(r'([A-ZÑa-záéíóúüñç-]+)tan\b', r'\1tlan', inputstring)
    inputstring = re.sub(r'([A-ZÑa-záéíóúüñç-]+)cinco\b', r'\1cingo', inputstring)
    inputstring = re.sub(r'([A-ZÑa-záéíóúüñç-]+)zinco\b', r'\1cingo', inputstring)
    inputstring = re.sub(r' +', ' ', inputstring)  # Remove extra spaces
    return inputstring.strip()

def normalize_string(inputstring):
    # Normalize input while keeping the original string unchanged for display
    cleaned_string = stopwordremove(inputstring)
    normalized_string = normalize(cleaned_string)
    return normalized_string

@lru_cache(maxsize=100000)
def fold_name(text):
    """Key for comparing names regardless of case, accents and spelling variants.
    Lowercases FIRST: most rules of normalize() only know lowercase letters, so
    "Valladolid" and "valladolid" (v -> b) would otherwise get different keys."""
    return normalize_string((text or '').strip().lower())

# Helper function to calculate best Levenshtein match
def get_best_levenshtein_match(search_term, target_fields):
    """
    Calculate the best Levenshtein match score for a search term against multiple target fields.
    Returns the highest score found.
    """
    if not search_term or not target_fields:
        return 0
    
    best_score = 0
    search_term_lower = search_term.lower()
    search_term_folded = fold_name(search_term)
    
    for field in target_fields:
        if field:
            # Compare with both original and normalized versions
            score1 = fuzz.ratio(search_term_lower, field.lower())
            score2 = fuzz.ratio(search_term_folded, fold_name(field))
            best_score = max(best_score, score1, score2)
    
    return best_score / 100.0  # Convert to 0-1 scale



def _name_matcher(name_query, fuzzy=False):
    """Predicate over a list of name fields, or None when no name was given.
    The ONE definition of name matching for places, territories and surnames: used
    by the search pages, the CSV downloads and the JSON API, so all agree.

    Alternatives are separated by OR. By default whole words match ("Cali" does
    not find "Californias"), * is a wildcard; with fuzzy, a Levenshtein score of
    at least 0.8 on the whole name. Case and accents never matter."""
    terms = [term.strip() for term in (name_query or '').split('OR')]
    terms = [term for term in terms if term]
    if not terms:
        return None

    if fuzzy:
        return lambda fields: any(
            get_best_levenshtein_match(term, fields) >= 0.8 for term in terms)

    def pattern(term):
        return re.compile(r'\b' + '.*'.join(re.escape(part) for part in term.split('*')) + r'\b',
                          re.IGNORECASE)

    # As typed against the name as written, and folded against folded.
    patterns = [(pattern(term), pattern(fold_name(term))) for term in terms]
    return lambda fields: any(
        written.search(field) or folded.search(fold_name(field))
        for field in fields if field for written, folded in patterns)


def _place_name_fields(entity):
    return [entity['nombre'], entity['label'], entity.get('variantes', '')]


def _territory_name_fields(territory):
    return [territory['Nombre'], territory.get('Variantes', '')]

def convert_decimal_commas(value):
    if isinstance(value, float):
        return str(value).replace('.', ',')
    if isinstance(value, str):
        try:
            f = float(value)
            return str(f).replace('.', ',')
        except:
            return value
    return value


####################
###### ROUTES ######
####################

# Home route (replaces /discover)
def _last_office(oficial_id):
    """Readable last office of an official, e.g. 'Obispo de Córdoba', taken from
    the office-link table (latest by Ultima_Fecha_num) — the same 'Titulo de
    entidad_nombre' the person detail page shows. Empty string if unknown."""
    if not oficial_id:
        return ''
    links = [l for l in oficiales_entity_csv if l.get('OficialID') == oficial_id]
    if not links:
        return ''
    def _num(l):
        try:
            return int(float(l.get('Ultima_Fecha_num') or 0))
        except (ValueError, TypeError):
            return 0
    last = max(links, key=_num)
    titulo = (last.get('Titulo') or '').strip()
    ent = (last.get('entidad_nombre') or last.get('Entidad_nombre_generico') or '').strip()
    office = '{} de {}'.format(titulo, ent) if titulo and ent else (titulo or ent)
    return office[:1].upper() + office[1:] if office else ''


def _year_or_q(v):
    """Format a birth/death year, or '?' when it is missing (blank / 0 / NaN)."""
    try:
        n = int(float(str(v).strip()))
    except (ValueError, TypeError):
        n = 0
    return str(n) if n else '?'


def _random_previews():
    """One random place / territory / person / term for the home carousel."""
    items = []
    if gz_entidades_csv:
        p = random.choice(gz_entidades_csv)
        items.append({
            'kind_key': 'enc_card_places',
            'title': p.get('label') or p.get('nombre') or p.get('gz_id'),
            'subtitle': ', '.join(x for x in [p.get('partido_generico'),
                                              p.get('provincia_generica'), p.get('region')] if x),
            'url': f"/apps/enciclopedia/place/{p.get('gz_id')}",
        })
    if entidades_csv:
        tt = random.choice(entidades_csv)
        items.append({
            'kind_key': 'enc_card_territories',
            'title': tt.get('Nombre') or tt.get('Entidad'),
            'subtitle': ', '.join(x for x in [tt.get('tipo'), tt.get('Region')] if x),
            'url': f"/apps/enciclopedia/territory/{tt.get('Entidad')}",
        })
    if oficiales_csv:
        o = random.choice(oficiales_csv)
        birth = _year_or_q(o.get('Nacimiento_y'))
        death = _year_or_q(o.get('Fallecimiento_y'))
        if birth != '?' or death != '?':
            meta = '({}–{})'.format(birth, death)  # (1650–1720), (1650–?), (?–1720)
        else:
            meta = ''
        items.append({
            'kind_key': 'enc_card_people',
            'title': o.get('NOM_entero') or o.get('OficialID'),
            'meta': meta,
            # Readable last office ("Obispo de Córdoba"), not the cargo_ultimo code.
            'subtitle': _last_office(o.get('OficialID')),
            'url': f"/apps/enciclopedia/people/persIndias{o.get('OficialID')}",
        })
    thes = _tesauro()
    with_text = [c for c in thes.published() if c.has_text()] if thes is not None else []
    if with_text:
        c = random.choice(with_text)
        items.append({
            'kind_key': 'enc_card_thesaurus',
            'title': c.label(resolve_locale()),
            'subtitle': '',
            'url': f"/apps/enciclopedia/tesauro/{c.id}",
        })
    return items


@bp.route('/')
def index():
    places_count = len(gz_entidades_csv)
    territories_count = len(entidades_csv)
    officials_count = len(oficiales_csv)

    return render_template(
        'home.html',
        places=places_count,
        territories=territories_count,
        officials=officials_count,
        carousel=_random_previews()
    )


##################################
### Detail/Landing page routes ###
##################################

# Route for viewing place details
@bp.route('/place/<place_id>')
def place_detail(place_id):
    place = None
    for p in gz_entidades_csv:
        if p['gz_id'] == place_id:
            place = p
            break
    
    if place is None:
        return render_template('404.html'), 404

    church_data = [c for c in church_csv if c['gz_id'] == place_id]
    name_data = [n for n in name_csv if n['gz_id'] == place_id]
    category_data = [ct for ct in category_csv if ct['gz_id'] == place_id]
    geometry_data = [g for g in geometry_csv if g['gz_id'] == place_id]
    cabildo_data = [cb for cb in cabildo_csv if cb['gz_id'] == place_id]
    foreignkeys_data = [f for f in foreignkeys_csv if f['gz_id'] == place_id]
    espartede_data = []
    for _row in reference_by_gzid.get(place_id, []):
        espartede_data.extend(reference_belongings(_row))
    dependent_data = [d for d in gz_info_csv if d['es_parte_de'] == place_id]
    capital_data = [cp for cp in capital_csv if cp['gz_id'] == place_id]
    institution_data = [inst for inst in institution_csv if inst['gz_id'] == place_id]

    foreignkeys_data = sorted(foreignkeys_data, key=lambda x: x['foreignkey'], reverse=True)
    name_data = sorted(name_data, key=lambda x: x['start'])
    geometry_data = sorted(geometry_data, key=lambda x: x['start'])
    category_data = sorted(category_data, key=lambda x: x['start'])
    cabildo_data = sorted(cabildo_data, key=lambda x: x['start'])
    espartede_data = _combine_belongings(espartede_data)
    dependent_data = sorted(dependent_data, key=lambda x: x['start'])
    capital_data = sorted(capital_data, key=lambda x: (x['Entidad_ID'], x['start']))
    institution_data = sorted(institution_data, key=lambda x: x['START_'])

    # Two independent history sources, shown together when both are present:
    #   history_exists        -> dedicated historiographic article
    #   reconstruction_exists -> notes on reconstruction decisions / particularities
    history_exists = os.path.isfile(os.path.join(
        current_app.root_path, 'data', 'historia_gz_entidades', f'gz_{place_id}.html'))
    reconstruction_exists = os.path.isfile(os.path.join(
        current_app.static_folder, 'articulos', f'gz_{place_id}.html'))

    coordinates = [{'lat': float(g['lat']), 'lng': float(g['lon'])} for g in geometry_data if 'lat' in g and 'lon' in g]

    return render_template('place_detail.html', place=place, church_data=church_data,
                           name_data=name_data, geometry_data=geometry_data,
                           category_data=category_data, cabildo_data=cabildo_data,
                           foreignkeys_data=foreignkeys_data, espartede_data=espartede_data,
                           dependent_data=dependent_data, capital_data=capital_data,
                           institution_data=institution_data,
                           history_exists=history_exists, reconstruction_exists=reconstruction_exists,
                           coordinates=coordinates)

def _load_basemap_manifest():
    """{WikiID: [years]} of the hosted base maps (copy of the manifest written by
    transform/compress_basemaps.py). Missing file -> no base-map links."""
    import json
    try:
        with open(os.path.join('data', 'mapas_base_manifest.json'), encoding='utf-8') as f:
            m = json.load(f)
        return m.get('ext', '.webp'), {k.lower(): v for k, v in m.get('maps', {}).items()}
    except (OSError, ValueError):
        return '.webp', {}


_BASEMAP_EXT, _BASEMAP_YEARS = _load_basemap_manifest()
# Base maps are hosted outside the app (GitHub Pages repo Wernazuma/hgis-mapas-base).
# Override with ARCA_BASEMAP_URL if they move.
BASEMAP_URL = os.environ.get('ARCA_BASEMAP_URL',
                             'https://wernazuma.github.io/hgis-mapas-base').rstrip('/')


def territory_basemaps(wiki_id):
    """[(year, url)] for the territory's base maps that exist."""
    wid = (wiki_id or '').strip()
    return [(y, '{}/{}_{}{}'.format(BASEMAP_URL, wid, y, _BASEMAP_EXT))
            for y in _BASEMAP_YEARS.get(wid.lower(), [])]


# Route for viewing territory details
def _combine_capitals(rows):
    """Join the rows of a capital that follow each other without a gap. The table
    starts a new row whenever the TERRITORY changes its type or name, although
    the capital stays the same. The popup then lists every type with its years."""
    groups = []
    latest = {}                 # gz_id -> its current group
    for row in sorted(rows, key=lambda r: (_to_int(r['start'], 0), _to_int(r['end_'], 9999))):
        group = latest.get(row['gz_id'])
        if group and _to_int(row['start'], 0) <= group['end'] + 1:
            group['rows'].append(row)
            group['end'] = max(group['end'], _to_int(row['end_'], 9999))
        else:
            group = {'rows': [row], 'end': _to_int(row['end_'], 9999)}
            latest[row['gz_id']] = group
            groups.append(group)

    out = []
    for group in groups:
        rows = group['rows']
        if len(rows) == 1:
            out.append(rows[0])
            continue
        merged = dict(rows[0])
        for start, start_ex, end, end_ex in (('start', 'START_ex', 'end_', 'END_ex'),
                                             ('C_START', 'C_Start_ex', 'C_END_', 'C_END_ex')):
            first = min(rows, key=lambda r: _to_int(r[start], 99999))
            last = max(rows, key=lambda r: _to_int(r[end], -99999))
            merged.update({start: first[start], start_ex: first[start_ex],
                           end: last[end], end_ex: last[end_ex]})
        merged['Label'] = ' / '.join(dict.fromkeys(r['Label'] for r in rows if r['Label']))
        types = {}
        for r in rows:
            types.setdefault(r['tipo'], []).append((_to_int(r['start'], 1111), _to_int(r['end_'], 9999)))
        if len(types) > 1:
            spans = sorted((s, e, tipo) for tipo, ivs in types.items() for s, e in _merge_intervals(ivs))
            merged['tipo'] = '; '.join('{} ({})'.format(tipo, timespan(s, e)) for s, e, tipo in spans)
        out.append(merged)
    return out


@bp.route('/territory/<territory_id>')
def territory_detail(territory_id):
    territory = None
    for t in entidades_csv:
        if t['Entidad'] == territory_id:
            territory = t
            break
    
    if territory is None:
        return render_template('404.html'), 404

    oficiales_entity_data = _territory_officials(territory_id)
    infotable_data = [inf for inf in infotable_csv if inf['Entidad'] == territory_id]
    fuentes_entidades_data = [f for f in fuentes_entidades_csv if f['entidadID'] == territory_id]
    # Full hierarchy derived from reference_gazetteer (+ Obispado-Arzobispado),
    # already sorted by level then chronology.
    jerarquia_sup_data = territory_superiors(territory_id)
    jerarquia_sub_data = territory_subordinates(territory_id)
    capital_terr_data = [cp for cp in capital_csv if cp['Entidad_ID'] == territory_id]

    infotable_data = sorted(infotable_data, key=lambda x: x['START'])
    capital_terr_data = _combine_capitals(capital_terr_data)

    fuentes_entidades_grouped = {}
    for fuente in fuentes_entidades_data:
        grupo = fuente['grupo']
        if grupo not in fuentes_entidades_grouped:
            fuentes_entidades_grouped[grupo] = []
        fuentes_entidades_grouped[grupo].append(fuente)
    
    for grupo, fuentes in fuentes_entidades_grouped.items():
        fuentes_entidades_grouped[grupo] = sorted(
            fuentes,
            key=lambda x: (
                x['tiempo'],  # sort lexicographically by tiempo as a string
                'si' != x['foco'],  # custom order: 'si' comes first
                'no' != x['foco'],
                'implicito' != x['foco']
            )
        )


    # History article + HGIS-Indias comment each come from an HTML chunk per entidad.
    article_exists = os.path.isfile(os.path.join(
        current_app.root_path, 'data', 'historia_entidades', f'{territory_id}.html'))
    comment_exists = os.path.isfile(os.path.join(
        current_app.root_path, 'data', 'historia_entidades', 'comentarioshgis', f'{territory_id}.html'))

    return render_template('territory_detail.html', territory=territory,
                           oficiales_entity_data=oficiales_entity_data, infotable_data=infotable_data,
                           fuentes_entidades_data=fuentes_entidades_grouped, jerarquia_sup_data=jerarquia_sup_data,
                           jerarquia_sub_data=jerarquia_sub_data, capital_terr_data=capital_terr_data,
                           article_exists=article_exists, comment_exists=comment_exists,
                           place_years=_dependent_place_bounds(territory_id),
                           sub_years=_year_bounds((j['START'], j['END']) for j in jerarquia_sub_data),
                           basemaps=territory_basemaps(territory.get('WikiID')))



# Route for viewing people details
def _office_more(o):
    """Readable field set for a curriculum row's 'More' popup (non-empty only)."""
    fields = [
        ('Título', 'Titulo'), ('Título 2', 'Titulo 2'),
        ('Entidad', 'entidad_nombre'), ('Tipo de entidad', 'Entidad_tipo_generico'),
        ('Emanador', 'Emanador'),
        ('Nombramiento', 'Nombramiento_y'), ('Posesión', 'Posesion_y'), ('Fin', 'Fin_y'),
        ('Primera fecha', 'Primera_Fecha_y'), ('Última fecha', 'Ultima_Fecha_y'),
        ('Fuente', 'Fuente'), ('Comentario', 'Comentario'),
    ]
    return {label: (o.get(col) or '').strip()
            for label, col in fields if (o.get(col) or '').strip()}


def _bio_more(p):
    """Readable field set for the basic-bio 'More' popup (non-empty only).
    Excludes technical/standardization columns and the internal FullOficialID."""
    fields = [
        ('Nombre', 'NOM_entero'),
        ('Nacimiento', 'N_date_t'), ('Lugar de nacimiento', 'PlaceOfBirth_Settlement'),
        ('Provincia de nacimiento', 'PlaceOfBirth_Province'), ('País de nacimiento', 'PlaceOfBirth_Country'),
        ('Fallecimiento', 'F_date_t'), ('Lugar de defunción', 'PlaceOfDeath_Settlement'),
        ('Provincia de defunción', 'Fallecimiento_Province'), ('País de defunción', 'PlaceOfDeath_Country'),
        ('Títulos de nobleza', 'titulo_de_nobleza'), ('Orden religiosa', 'religious_order'),
        ('Fuente', 'Fuente'), ('Nota', 'Nota'),
    ]
    return {label: (p.get(col) or '').strip()
            for label, col in fields if (p.get(col) or '').strip()}


@bp.route('/people/persIndias<OficialID>')
def people_detail(OficialID):
    people = None
    for o in oficiales_csv:
        if o.get('OficialID') == OficialID:
            people = o
            break

    if people is None:
        return render_template('404.html'), 404

    oficiales_entity_data = [o for o in oficiales_entity_csv if o.get('OficialID') == OficialID]
    oficiales_foreignkeys_data = [f for f in oficiales_foreignkeys_csv if f.get('OficialID') == OficialID]
    # Offices in chronological order; their position is their number on the map
    from .career import career, has_map, office_years
    oficiales_entity_data, career_places = career(people, oficiales_entity_data)

    # Fresh copies carrying a curated '_more' dict for the per-row popup (never
    # mutate the module-level cached rows).
    entity_view = []
    for o in oficiales_entity_data:
        item = dict(o)
        item['_more'] = _office_more(o)
        item['_years'] = office_years(o)
        entity_view.append(item)

    return render_template('people_detail.html', people=people,
                           oficiales_entity_data=entity_view,
                           career_places=career_places if has_map(people, career_places) else [],
                           bio_more=_bio_more(people),
                           oficiales_foreignkeys_data=oficiales_foreignkeys_data)


#####################
### Search routes ###
#####################

_entidad_by_id = {t['Entidad']: t for t in entidades_csv}
_gz_info_by_id = {}
for _gi in gz_info_csv:
    _gz_info_by_id.setdefault(_gi['gz_id'], []).append(_gi)


def _tenure_years(office):
    """(first, last) year of an office; a missing one is taken from the other,
    (None, None) when the office is undated."""
    first = _to_int(office.get('Primera_Fecha_y'), None)
    last = _to_int(office.get('Ultima_Fecha_y'), None)
    return (first if first is not None else last), (last if last is not None else first)


def _offices_in_territories(terr_name, terr_type, region, year):
    """{OficialID: [office rows]} for offices held in a matching territory.
    All conditions apply to ONE office: the territory's name (or ID) and region,
    the type / title it held DURING that office, and the year in office."""
    name_matches = _name_matcher(terr_name)
    type_matches = _terr_type_matcher(terr_type) if terr_type else None
    out, ent_ok = {}, {}
    for office in oficiales_entity_csv:
        ent = office.get('EntidadID', '')
        if ent not in ent_ok:
            # A few offices point to a territory missing from entidades.csv
            terr = _entidad_by_id.get(ent) or {
                'Nombre': office.get('entidad_nombre') or office.get('Entidad_nombre_generico') or ''}
            ent_ok[ent] = ((name_matches is None or terr_name.upper() == ent
                            or name_matches(_territory_name_fields(terr)))
                           and (not region or terr.get('Region') == region))
        if not ent_ok[ent]:
            continue
        first, last = _tenure_years(office)
        if year is not None and (first is None or not first <= year <= last):
            continue
        if type_matches:
            lo = year if year is not None else first
            hi = year if year is not None else last
            if not any(lo is None or (s <= hi and e >= lo)
                       for s, e, _tp in _terr_type_rows(ent, type_matches)):
                continue
        out.setdefault(office['OficialID'], []).append(office)
    shown = ('Titulo', 'Titulo 2', 'EntidadID', 'Primera_Fecha_y', 'Ultima_Fecha_y')
    for oid, rows in out.items():
        # Some offices are recorded twice: list them once
        unique = {tuple((o.get(k) or '').lower() for k in shown): o for o in rows}
        out[oid] = sorted(unique.values(), key=lambda o: _tenure_years(o)[0] or 0)
    return out


@bp.route('/people/search', methods=['GET', 'POST'])
def people_search():
    # Retrieve and process the last_name_query
    last_name_query = request.args.get('last_name', '').strip()
    year_query = request.args.get('year', type=int)
    fuzzy_search = request.args.get('fuzzy_search') == 'on'

    # Territorial filter: people who held office in a matching territory
    terr_name = request.args.get('terr_name', '').strip()
    terr_type = request.args.get('terr_type', '').strip()
    if terr_type not in {o[0] for o in TERR_TYPE_OPTIONS}:
        terr_type = ''
    region = request.args.get('region', '').strip()
    offices = None
    if terr_name or terr_type or region:
        offices = _offices_in_territories(terr_name, terr_type, region, year_query)

    name_matches = _name_matcher(last_name_query, fuzzy_search)

    results = []
    for o in oficiales_csv:
        if offices is not None:
            # The year has been applied to the office itself
            if o['OficialID'] in offices and (
                    name_matches is None or name_matches([o.get('Apellidos', '')])):
                results.append(o)
            continue
        try:
            range_s = int(float(o.get('RANGE_S', 0)))
            range_e = int(float(o.get('RANGE_E', 0)))
        except ValueError:
            continue

        # Check for matches on any of the last name terms
        last_name_match = name_matches is None or name_matches([o.get('Apellidos', '')])
        year_match = (range_s <= year_query < range_e) if year_query else True

        if last_name_match and year_match:
            results.append(o)

    # Sort results by last names for better user experience
    results = sorted(results, key=lambda x: x['Apellidos'].lower())

    return render_template('people_search.html', results=results, last_name=last_name_query, year=year_query, fuzzy_search=fuzzy_search,
                           terr_name=terr_name, terr_type=terr_type, selected_region=region,
                           type_options=_terr_type_options(resolve_locale()),
                           regions=sorted({t['Region'] for t in entidades_csv if t['Region']}),
                           offices=offices or {})


@bp.route('/territory/search', methods=['GET'])
def territory_search():
    name_query = request.args.get('name', '').strip()
    region = request.args.get('region', '').strip()
    tipo = request.args.get('tipo', '').strip()
    # Type / title actually held (period-specific), as in the place search.
    terr_type = request.args.get('terr_type', '').strip()
    if terr_type not in {o[0] for o in TERR_TYPE_OPTIONS}:
        terr_type = ''
    entidad = request.args.get('Entidad', '').strip()
    year_start = request.args.get('year_start', type=int)
    year_end = request.args.get('year_end', type=int)
    year = request.args.get('year', type=int)
    fuzzy_search = request.args.get('fuzzy_search') == 'on'

    if year is not None:
        year_start = year_end = year

    name_matches = _name_matcher(name_query, fuzzy_search)

    regions = sorted({t['Region'] for t in entidades_csv if t['Region']})
    tipos = sorted({t['tipo'] for t in entidades_csv if t['tipo']})
    entidades = sorted({t['Entidad'] for t in entidades_csv if t['Entidad']})

    # Initial match on name/region/tipo/Entidad from entidades_csv
    prefiltered = [
        t for t in entidades_csv if 
        (name_matches is None or name_matches(_territory_name_fields(t))) and
        (region == '' or t['Region'] == region) and
        (tipo == '' or t['tipo'] == tipo) and
        (entidad == '' or t['Entidad'] == entidad)
    ]

    # If year filtering is active, filter based on infotable_csv using START/END
    if year_start is not None or year_end is not None:
        # default boundaries
        y_start = year_start if year_start is not None else -9999
        y_end = year_end if year_end is not None else 9999

        # Build a set of Entidad values that have a matching row in infotable_csv
        valid_entidades = set()
        for row in infotable_csv:
            try:
                row_start = int(float(row.get('START', -9999)))
                row_end = int(float(row.get('END', 9999)))
                if row_end >= y_start and row_start <= y_end:
                    valid_entidades.add(row['Entidad'])
            except (ValueError, TypeError):
                continue

        # Filter only if Entidad is in the valid set
        results = [t for t in prefiltered if t['Entidad'] in valid_entidades]
    else:
        results = prefiltered

    # Type / title filter: the territory must have held a matching type at some
    # point (within the year range, if given). `titles` is shown in the results.
    titles = {}
    if terr_type:
        matches = _terr_type_matcher(terr_type)
        for t in results:
            held = _territory_titles(t['Entidad'], matches, year_start, year_end)
            if held:
                titles[t['Entidad']] = held
        results = [t for t in results if t['Entidad'] in titles]

    results = sorted(results, key=lambda x: (x['Nombre'].lower(), x['Region'].lower()))

    return render_template(
        'territory_search.html',
        results=results,
        regions=regions,
        tipos=tipos,
        entidades=entidades,
        name_query=name_query,
        selected_region=region,
        selected_tipo=tipo,
        type_options=_terr_type_options(resolve_locale()),
        terr_type=terr_type,
        titles=titles,
        selected_entidad=entidad,
        year_start=year_start,
        year_end=year_end,
        year=year,
        fuzzy_search=fuzzy_search
    )

@bp.route('/place/search', methods=['GET', 'POST'])
def place_search():
    # Retrieve all search parameters
    name_query = request.args.get('name', '').strip()
    # Belonging filter (from the reference gazetteer): keep places that belonged
    # to a territory whose Nombre/Variantes fuzzy-matches `terr_name` and/or that
    # held the type / title `terr_type` at the time.
    terr_name = request.args.get('terr_name', '').strip()
    terr_type = request.args.get('terr_type', '').strip()
    if terr_type not in {o[0] for o in TERR_TYPE_OPTIONS}:
        terr_type = ''
    # Generic region narrows by the PLACE's own region code (not the territory's).
    place_regions = [r.strip() for r in request.args.getlist('region') if r.strip()]
    year_start = request.args.get('year_start', type=int)
    year_end = request.args.get('year_end', type=int)
    category_query = request.args.get('category', '').strip()
    subcategory_query = request.args.get('subcategory', '').strip()
    church_category = request.args.get('church_category', '').strip()
    religious_order = request.args.get('religious_order', '').strip()
    year = request.args.get('year', type=int)
    fuzzy_search = request.args.get('fuzzy_search') == 'on'

    if year is not None:
        year_start = year_end = year

    # Define church category mappings
    church_category_mappings = {
        'curatos': ['Curato', 'Parroquia', 'Vicaria', 'Sagrario'],
        'misiones': ['Mision capital', 'Mision cabecera', 'Mision'],
        'curatos_misiones': ['Curato', 'Parroquia', 'Vicaria', 'Sagrario', 
                            'Mision capital', 'Mision cabecera', 'Mision'],
        'sede_obispado': ['Sagrario']
    }

    # Get all religious orders for the dropdown
    religious_orders = sorted(list(set(
        info.get('servido_por') for info in gz_info_csv 
        if info.get('servido_por')
    )))

    # Get subcategories for current category if one is selected
    subcategories = []
    if category_query:
        subcategories = sorted(list(set(
            info['categoria_especial'] for info in gz_info_csv 
            if info.get('categoria') == category_query and info.get('categoria_especial')
        )))

    # Step 1: Initial set of matching GZ IDs based on category, subcategory, church category, and religious order
    matching_gz_ids = set()
    for info in gz_info_csv:
        # Check main category
        if category_query and info.get('categoria') != category_query:
            continue
            
        # Check subcategory if specified
        if subcategory_query and info.get('categoria_especial') != subcategory_query:
            continue

        # Check church category if specified
        if church_category:
            church_types = church_category_mappings.get(church_category, [])
            if info.get('iglesia_cat') not in church_types:
                continue

        # Check religious order if specified
        if religious_order and info.get('servido_por') != religious_order:
            continue

        # Apply temporal filtering to gz_info_csv
        if year_start is not None or year_end is not None:
            try:
                start = int(float(info.get('start', '0'))) if info.get('start') else 0
                end = int(float(info.get('end_', '9999'))) if info.get('end_') else 9999
                if year_start is not None and end < year_start:
                    continue
                if year_end is not None and start > year_end:
                    continue
            except (ValueError, TypeError):
                continue

        matching_gz_ids.add(info['gz_id'])

    # Step 2: Filter by name and variants in gz_entidades
    name_matches = _name_matcher(name_query, fuzzy_search)
    if name_matches:
        matching_gz_ids = {entity['gz_id'] for entity in gz_entidades_csv
                           if entity['gz_id'] in matching_gz_ids
                           and name_matches(_place_name_fields(entity))}

    # Step 2b: Generic-region filter on the PLACE's own region code.
    if place_regions:
        rset = set(place_regions)
        matching_gz_ids = {gz for gz in matching_gz_ids if gz_region.get(gz) in rset}

    # Step 3: Belonging filter (reference gazetteer). Keep places that belonged to
    # a territory matching the given name (fuzzy on Nombre/Variantes) and / or
    # type, honouring the time slices.
    if terr_name or terr_type:
        qnorm = fold_name(terr_name)
        match_ents = _territories_matching(qnorm, set())
        matching_gz_ids = _places_for_territories(match_ents, matching_gz_ids,
                                                  year_start, year_end, terr_type)

    # Never surface the dummy / copyright-trap non-places in search results.
    matching_gz_ids -= EXCLUDED_PLACE_IDS

    # Step 4: Retrieve final results
    results = [
        {
            'gz_id': entity['gz_id'],
            'label': entity['label'],
            'nombre': entity['nombre'],
            'partido_generico': entity.get('partido_generico', 'N/A'),
            'provincia_generica': entity.get('provincia_generica', 'N/A'),
            'region': entity.get('region', 'N/A')
        }
        for entity in gz_entidades_csv if entity['gz_id'] in matching_gz_ids
    ]

    # Sort results
    results = sorted(results, key=lambda x: x['gz_id'].lower())

    return render_template(
        'place_search.html',
        results=results,
        name=name_query,
        region_options=PLACE_REGION_OPTIONS,
        type_options=_terr_type_options(resolve_locale()),
        terr_name=terr_name,
        terr_type=terr_type,
        place_regions=place_regions,
        year_start=year_start,
        year_end=year_end,
        category=category_query,
        subcategory=subcategory_query,
        subcategories=subcategories,
        church_category=church_category,
        religious_order=religious_order,
        religious_orders=religious_orders,
        fuzzy_search=fuzzy_search
    )



###########################
### Table detail routes ###
###########################
# Source landing page (popup): full citation + RIS download.
# Sources are addressed by their slug (FuenteID, as used in entidades_fuentes /
# gz_categoria) or by the numeric fuenteID of the source table.
def _source_index():
    idx = {}
    for s in fuentes_csv:
        num = (s.get('fuenteID') or '').strip().lower()
        if num:
            idx.setdefault(num, s)
    for s in fuentes_csv:                    # slugs win over numeric ids
        slug = (s.get('FuenteID') or '').strip().lower()
        if slug:
            idx[slug] = s
    return idx


_fuentes_by_id = _source_index()


def _find_source(source_id):
    """(row, duplicate_row): a 'Dubleta' row resolves to the row it duplicates."""
    src = _fuentes_by_id.get((source_id or '').strip().lower())
    if src is None:
        return None, None
    target = _fuentes_by_id.get((src.get('duplicate_of') or '').strip().lower())
    if target is not None and target is not src:
        return target, src
    return src, None


def _source_type_label(doc_type, lang):
    from .suggestions import SOURCE_TYPES       # lazy: suggestions imports this module
    key = re.sub(r'\s*/\s*', '/', (doc_type or '').strip().lower())
    for _k, _cls, es, en, _ris in SOURCE_TYPES:
        if re.sub(r'\s*/\s*', '/', en.lower()) == key:
            return es if lang == 'es' else en
    return doc_type or ''


@bp.route('/fuentes/<source_id>')
def source_detail(source_id):
    from .citation import format_citation
    source, duplicate = _find_source(source_id)
    if source is None:
        return render_template('404.html'), 404
    lang = resolve_locale()
    return render_template('source_detail.html', source=source, duplicate=duplicate,
                           citation=format_citation(source, lang),
                           type_label=_source_type_label(source.get('doc_type'), lang))


@bp.route('/fuentes/<source_id>/ris')
def source_ris(source_id):
    from .citation import to_ris
    source, _dup = _find_source(source_id)
    if source is None:
        abort(404)
    name = re.sub(r'[^A-Za-z0-9_.-]+', '_', (source.get('FuenteID') or source.get('fuenteID')
                                              or 'source').strip()) or 'source'
    return Response(to_ris(source), mimetype='application/x-research-info-systems',
                    headers={'Content-Disposition': 'attachment; filename="{}.ris"'.format(name)})


@bp.route('/instituciones/<InstID>')
def institucion_detail(InstID):
    rows = [i for i in institution_csv if i['InstID'] == InstID]
    if not rows:
        return render_template('404.html'), 404

    # All rows of an InstID share Label/Tipo/Fuente; they differ by Cardinalidad
    # and/or settlement over time.
    base = rows[0]
    cardinalidad_data = sorted(rows, key=lambda x: _to_int(x.get('START_'), 0))

    # Settlements can change over time -> distinct (gz_id, Lugar) with merged spans.
    sett_groups = {}
    for r in rows:
        gz = (r.get('gz_id') or '').strip()
        lugar = (r.get('Lugar') or '').strip()
        if not gz and not lugar:
            continue
        s = _to_int(r.get('START_'), None)
        e = _to_int(r.get('END_'), None)
        sett_groups.setdefault((gz, lugar), []).append((s, e))
    settlement_data = []
    for (gz, lugar), ivs in sett_groups.items():
        numeric = [(s, e) for s, e in ivs if s is not None and e is not None]
        if numeric:
            for a, b in _merge_intervals(numeric):
                settlement_data.append({'gz_id': gz, 'Lugar': lugar, 'START_': a, 'END_': b})
        else:
            settlement_data.append({'gz_id': gz, 'Lugar': lugar, 'START_': None, 'END_': None})
    settlement_data.sort(key=lambda x: (x['START_'] if x['START_'] is not None else 0))

    # distinct sources for the Resources & Sources tab
    fuentes = []
    for r in rows:
        f = (r.get('Fuente') or '').strip()
        if f and f not in fuentes:
            fuentes.append(f)

    article_exists = os.path.isfile(os.path.join(
        current_app.root_path, 'data', 'historia_instituciones', f'{InstID}.html'))

    return render_template('institucion_detail.html', inst=base,
                           cardinalidad_data=cardinalidad_data,
                           settlement_data=settlement_data, fuentes=fuentes,
                           article_exists=article_exists)


# Indigenous peoples (pueblos indígenas): a thesaurus-like domain. Each row keys an
# optional HTML snippet in data/pueblos_indigenas/<peopleID>.html.
try:
    pueblos_csv = read_csv('data/pueblos_indigenas.csv')
except (FileNotFoundError, OSError):
    pueblos_csv = []
pueblos_by_id = {p.get('peopleID', '').strip(): p for p in pueblos_csv if p.get('peopleID')}


# Thesaurus (tesauro): one structured XML database, data/tesauro.xml, validated
# by data/tesauro.xsd. Loaded through enciclopedia/tesauro_xml.py, which caches
# the parse and reloads it when the file changes (edits made with the local
# editor show up without a restart). Children and siblings are derived from
# the <broader> relations.
from . import tesauro_xml as _tx


def _tesauro():
    """The parsed thesaurus, or None if data/tesauro.xml is missing."""
    path, _xsd = _tx.data_paths(current_app.root_path)
    try:
        return _tx.load(path)
    except (OSError, IOError):
        return None


def _source_short(row):
    """'Surname year' for footnote citations of a source row."""
    author = (row.get('author') or row.get('editor') or '').split(';')[0].strip()
    surname = author.split(',')[0].strip() if author else (row.get('short_title') or row.get('title') or '')[:40]
    year = (row.get('year') or '').strip()
    return ' '.join(x for x in (surname, year) if x)


def _resolve_source_for_tesauro(lang):
    from .citation import format_citation

    def resolve(sid):
        row, _dup = _find_source(sid)
        if row is None:
            return None
        return {'html': format_citation(row, lang), 'short': _source_short(row)}
    return resolve


@bp.route('/tesauro')
def tesauro_index():
    lang = resolve_locale()
    thes = _tesauro()
    concepts = []
    if thes is not None:
        for c in thes.published():
            concepts.append({'id': c.id, 'label': c.label(lang), 'has_text': c.has_text(),
                             'categories': c.categories})
    concepts.sort(key=lambda c: _tx._fold(c['label']))
    used = {k for c in concepts for k in c['categories']}
    categories = [{'code': k, 'label': v[0 if lang == 'es' else 1]}
                  for k, v in thes.categories.items() if k in used] if thes is not None else []
    return render_template('tesauro_index.html', concepts=concepts, categories=categories)


@bp.route('/tesauro/<term>')
def tesauro_detail(term):
    lang = resolve_locale()
    thes = _tesauro()
    concept = thes.lookup(term) if thes is not None else None
    if concept is None or concept.status == 'draft':
        return render_template('tesauro_detail.html', page=None,
                               term_display=term.replace('_', ' ')), 404
    page = _tx.render_page(thes, concept.id, lang, _resolve_source_for_tesauro(lang))
    return render_template('tesauro_detail.html', page=page, term_display=page['label'])


# Images referenced by <graphic url="..."> in the thesaurus (relative to data/tesauro/).
@bp.route('/data/tesauro/<path:filename>')
def tesauro_article(filename):
    directory = os.path.join(current_app.root_path, 'data', 'tesauro')
    if os.path.isfile(os.path.join(directory, filename)):
        return send_from_directory(directory, filename)
    abort(404)


@bp.route('/pueblos')
def pueblos_index():
    pueblos = sorted(pueblos_csv, key=lambda p: (p.get('nombre_pueblo') or '').lower())
    return render_template('pueblos_index.html', pueblos=pueblos)


@bp.route('/pueblos/<pid>')
def pueblos_detail(pid):
    row = pueblos_by_id.get(pid)
    if row is None:
        key = pid.replace('_', ' ').strip().lower()
        for p in pueblos_csv:
            if ((p.get('numID') or '').strip() == pid
                    or (p.get('nombre_pueblo') or '').strip().lower() == key):
                row = p
                break
    if row is None:
        abort(404)
    # Optional article HTML lives in data/pueblos_indigenas/<peopleID>.html.
    slug = (row.get('peopleID') or '').strip()
    pdir = os.path.join(current_app.root_path, 'data', 'pueblos_indigenas')
    article_exists = bool(slug) and os.path.isfile(os.path.join(pdir, f'{slug}.html'))
    return render_template('pueblos_detail.html', row=row, term_slug=slug,
                           article_exists=article_exists)


@bp.route('/data/pueblos_indigenas/<path:filename>')
def pueblos_article(filename):
    directory = os.path.join(current_app.root_path, 'data', 'pueblos_indigenas')
    if os.path.isfile(os.path.join(directory, filename)):
        return send_from_directory(directory, filename)
    abort(404)


@bp.route('/categoria/<gz_id>')
def category_detail(gz_id):
    place = None
    for p in gz_entidades_csv:
        if p['gz_id'] == gz_id:
            place = p
            break
    
    if place is None:
        return render_template('404.html'), 404

    category_data = [row for row in category_csv if row['gz_id'] == gz_id]
    
    if not category_data:
        return render_template('404.html'), 404

    return render_template('category_detail.html', place=place, category_data=category_data)

#######################
### Download routes ###
#######################
def _slice_rows(rows, args):
    """Optional limit/offset for the CSV download views (default: return all).
    The JSON API has its own capped paginate(); here nothing is dropped unless
    the caller explicitly passes limit/offset."""
    offset = args.get('offset', type=int) or 0
    if offset > 0:
        rows = rows[offset:]
    limit = args.get('limit', type=int)
    if limit is not None and limit >= 0:
        rows = rows[:limit]
    return rows


def query_territories(args):
    """Filter territories by the same parameters as the /territory/download and
    /territory/search views. Returns the list of output rows (Entidad_ID, tipo,
    Label, REG, START, END_, Nivel) — shared by the CSV view and the JSON API."""
    # Extract search parameters
    name_query = args.get('name', '').strip()
    region = args.get('region', '').strip()
    tipo = args.get('tipo', '').strip()
    terr_type = args.get('terr_type', '').strip()
    type_matches = _terr_type_matcher(terr_type) if terr_type else None
    entidad = args.get('Entidad', '').strip()
    year_start = args.get('year_start', type=int)
    year_end = args.get('year_end', type=int)
    year = args.get('year', type=int)

    if year is not None:
        year_start = year_end = year

    name_matches = _name_matcher(name_query, args.get('fuzzy_search') == 'on')

    # Initial filter logic from entidades_csv (same as search)
    prefiltered = [
        t for t in entidades_csv if 
        (name_matches is None or name_matches(_territory_name_fields(t))) and
        (region == '' or t['Region'] == region) and
        (tipo == '' or t['tipo'] == tipo) and
        (entidad == '' or t['Entidad'] == entidad)
    ]

    # Apply year filtering if specified
    if year_start is not None or year_end is not None:
        y_start = year_start if year_start is not None else -9999
        y_end = year_end if year_end is not None else 9999

        valid_entidades = set()
        for row in infotable_csv:
            try:
                row_start = int(float(row.get('START', -9999)))
                row_end = int(float(row.get('END', 9999)))
                if row_end >= y_start and row_start <= y_end:
                    valid_entidades.add(row['Entidad'])
            except (ValueError, TypeError):
                continue

        filtered_results = [t for t in prefiltered if t['Entidad'] in valid_entidades]
    else:
        filtered_results = prefiltered

    # Now build the final output by pulling tipo and Label from infotable_csv
    final_rows = []
    
    for territory in filtered_results:
        entidad_id = territory['Entidad']
        
        # Find matching rows in infotable_csv for this Entidad
        matching_infotable_rows = [
            row for row in infotable_csv 
            if row['Entidad'] == entidad_id
        ]
        
        # If year filtering is active, apply temporal overlap to infotable rows
        if year_start is not None or year_end is not None:
            y_start = year_start if year_start is not None else -9999
            y_end = year_end if year_end is not None else 9999
            
            temporal_matching_rows = []
            for row in matching_infotable_rows:
                try:
                    row_start = int(float(row.get('START', -9999)))
                    row_end = int(float(row.get('END', 9999)))
                    if row_end >= y_start and row_start <= y_end:
                        temporal_matching_rows.append(row)
                except (ValueError, TypeError):
                    continue
            matching_infotable_rows = temporal_matching_rows

        # Type / title filter: only the periods in which a matching type was held
        if type_matches:
            if not _terr_type_rows(entidad_id, type_matches):
                continue
            had_rows = bool(matching_infotable_rows)
            matching_infotable_rows = [row for row in matching_infotable_rows
                                       if type_matches(row.get('tipo'))]
            if had_rows and not matching_infotable_rows:
                continue

        # Create rows for each matching infotable entry
        if matching_infotable_rows:
            for info_row in matching_infotable_rows:
                final_rows.append({
                    'Entidad_ID': entidad_id,
                    'tipo': info_row.get('tipo', ''),
                    'Label': info_row.get('Label', ''),  # Changed from 'Nombre'
                    'REG': territory.get('Region', ''),
                    'START': info_row.get('START', ''),
                    'END_': info_row.get('END', ''),
                    'Nivel': territory.get('Nivel_default', '')  # Added Nivel from entidades_csv
                })
        else:
            # If no infotable match found, create a row with empty tipo and Label
            final_rows.append({
                'Entidad_ID': entidad_id,
                'tipo': '',
                'Label': '',
                'REG': territory.get('Region', ''),
                'START': '',
                'END_': '',
                'Nivel': territory.get('Nivel_default', '')
            })

    return final_rows


@bp.route('/territory/download', methods=['GET'])
def territory_download():
    final_rows = _slice_rows(query_territories(request.args), request.args)

    # Create CSV in memory
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=['Entidad_ID', 'tipo', 'Label', 'REG', 'START', 'END_', 'Nivel'], delimiter=';')
    writer.writeheader()
    for row in final_rows:
        writer.writerow(row)

    # Prepare response
    response = Response(output.getvalue(), mimetype='text/csv')
    response.headers.set("Content-Disposition", "attachment", filename="territory_results.csv")
    return response


# Columns of the officials list offered on each territory page
OFFICIALS_EXPORT_FIELDS = ['IndiasID', 'oficial_nombre', 'Titulo', 'Titulo 2', 'EntidadID',
                           'Entidad_nombre', 'Entidad_tipo', 'Emanador', 'Nombramiento_y',
                           'Posesion_y', 'Fin_y', 'Primera_Fecha_y', 'Ultima_Fecha_y',
                           'Fuente', 'Comentario']


def _territory_officials(territory_id):
    """The territory's offices in the order shown on its page."""
    return sorted((o for o in oficiales_entity_csv if o['EntidadID'] == territory_id),
                  key=lambda x: x['Ultima_Fecha_num'])


@bp.route('/territory/<territory_id>/oficiales-descarga')
def territory_officials_download(territory_id):
    """The officials recorded for one territory, as CSV. Entidad_tipo is the type
    the territory had during the office."""
    territory = _entidad_by_id.get(territory_id)
    if territory is None:
        abort(404)
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=OFFICIALS_EXPORT_FIELDS, delimiter=';',
                            extrasaction='ignore')
    writer.writeheader()
    for o in _territory_officials(territory_id):
        writer.writerow({**o,
                         'IndiasID': 'persIndias' + o['OficialID'],
                         'Entidad_nombre': territory['Nombre'],
                         'Entidad_tipo': _tipo_for_period(territory_id, _tenure_years(o)[0])})
    return _csv_attachment(output, '{}_funcionarios.csv'.format(territory_id))


def _csv_attachment(output, filename):
    # BOM, so that Excel reads the accents correctly
    response = Response(output.getvalue().encode('utf-8-sig'), mimetype='text/csv')
    response.headers.set('Content-Disposition', 'attachment', filename=filename)
    return response


# --- What a territory comprised in a given year: places and territories ------
DEPENDENT_PLACE_FIELDS = (
    ['gz_id', 'label', 'nombre', 'categoria', 'categoria_especial', 'iglesia_cat',
     'servido_por', 'lat', 'lon', 'cert']
    + [prefix + suffix for _nivel, prefix in REF_LEVELS for suffix in ('', '_entidad_id')])
DEPENDENT_TERRITORY_FIELDS = ['EntidadID', 'tipo', 'Label', 'Nombre', 'Region', 'Nivel',
                              'START', 'END_', 'Cabecera', 'Cabecera_gz_id']


_LAST_SLICE = max(_to_int(r.get('overlap_end'), 0) for r in reference_gazetteer_csv)


# The belongings of places are still too incomplete before this year to be
# offered per territory; lower it once the earlier data is ready.
DEPENDENT_PLACES_FROM = 1701


def _slice_year(year):
    """The belongings end with a slice up to 1807; 1808, the end of the study
    period, is answered with that last slice."""
    return _LAST_SLICE if year == _LAST_SLICE + 1 else year


def _year_bounds(spans):
    """(min, max) year offered in a download form, or None without data."""
    spans = [(s, e) for s, e in spans if s is not None and e is not None]
    if not spans:
        return None
    last = max(e for _s, e in spans)
    return min(s for s, _e in spans), (last + 1 if _slice_year(last + 1) == last else last)


def _dependent_place_bounds(eid):
    bounds = _year_bounds((_to_int(r.get('overlap_start'), None), _to_int(r.get('overlap_end'), None))
                          for r in ref_rows_by_entity.get(eid, []))
    if bounds is None or bounds[1] < DEPENDENT_PLACES_FROM:
        return None
    return max(bounds[0], DEPENDENT_PLACES_FROM), bounds[1]


def _in_year(row, year, start_key, end_key):
    return (_to_int(row.get(start_key), -99999) <= year <= _to_int(row.get(end_key), 99999))


def _dependent_places(eid, year):
    """One row per place that existed in `year` and belonged to the territory
    then, described as it was in that year (as in the place search)."""
    slice_year = _slice_year(year)
    out = []
    for ref in ref_rows_by_entity.get(eid, []):
        if not _in_year(ref, slice_year, 'overlap_start', 'overlap_end'):
            continue
        states = [i for i in _gz_info_by_id.get(ref['gz_id'], []) if _in_year(i, year, 'start', 'end_')]
        if not states:
            continue
        # In a year of change the newer state counts
        info = max(states, key=lambda i: _to_int(i.get('start'), -99999))
        row = {k: info.get(k, '') for k in DEPENDENT_PLACE_FIELDS[:10]}
        for k in ('lat', 'lon'):
            row[k] = (row[k] or '').replace('.', ',')
        for _nivel, prefix in REF_LEVELS:
            row[prefix] = ref.get(prefix + '_label', '')
            row[prefix + '_entidad_id'] = ref.get(prefix + '_entidad_id', '')
        out.append(row)
    return sorted(out, key=lambda r: (r['label'].lower(), r['gz_id']))


def _dependent_territories(eid, year):
    """The dependent territories of the page's list, as of `year`; START / END_
    delimit the time they depended on it under that type and name."""
    slice_year = _slice_year(year)
    out = []
    for sub in territory_subordinates(eid):
        if not sub['START'] <= slice_year <= sub['END']:
            continue
        ent = _entidad_by_id.get(sub['Entidad'], {})
        # gz_id -> name; two in a year of change
        capitals = {c['gz_id']: c['Cabecera'] for c in capital_csv
                    if c['Entidad_ID'] == sub['Entidad'] and _in_year(c, year, 'start', 'end_')}
        out.append({'EntidadID': sub['Entidad'], 'tipo': sub['tipo'], 'Label': sub['Label'],
                    'Nombre': ent.get('Nombre', ''), 'Region': ent.get('Region', ''),
                    'Nivel': sub['level'], 'START': sub['START'], 'END_': sub['END'],
                    'Cabecera': ' / '.join(capitals.values()),
                    'Cabecera_gz_id': ' / '.join(capitals)})
    return out


def _dependents_download(territory_id, get_rows, fields, name, first_year=None):
    territory = _entidad_by_id.get(territory_id)
    if territory is None:
        abort(404)
    year = request.args.get('year', type=int)
    if year is not None and first_year is not None and year < first_year:
        return render_template('download_empty.html', territory=territory,
                               message=translate('dl_from_year', year=first_year)), 400
    rows = get_rows(territory_id, year) if year is not None else []
    if not rows:
        message = (translate('dl_empty', year=year) if year is not None
                   else translate('dl_need_year'))
        return render_template('download_empty.html', territory=territory,
                               message=message), (404 if year is not None else 400)
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=fields, delimiter=';')
    writer.writeheader()
    writer.writerows(rows)
    return _csv_attachment(output, '{}_{}_{}.csv'.format(territory_id, name, year))


@bp.route('/territory/<territory_id>/lugares-descarga')
def territory_places_download(territory_id):
    return _dependents_download(territory_id, _dependent_places, DEPENDENT_PLACE_FIELDS, 'lugares',
                                DEPENDENT_PLACES_FROM)


@bp.route('/territory/<territory_id>/territorios-descarga')
def territory_subordinates_download(territory_id):
    return _dependents_download(territory_id, _dependent_territories,
                                DEPENDENT_TERRITORY_FIELDS, 'territorios')


def query_places(args):
    """Filter places by the same parameters as the /place/download and
    /place/search views. Returns the matching gz_info_csv rows (unformatted, in
    source order) — shared by the CSV view and the JSON API, which format them
    differently."""
    # Retrieve search parameters
    name_query = args.get('name', '').strip()
    terr_name = args.get('terr_name', '').strip()
    terr_type = args.get('terr_type', '').strip()
    terr_levels = [l.strip() for l in args.getlist('terr_level') if l.strip()]
    # Generic region narrows by the PLACE's own region code (not the territory's).
    place_regions = [r.strip() for r in args.getlist('region') if r.strip()]
    year_start = args.get('year_start', type=int)
    year_end = args.get('year_end', type=int)
    category_query = args.get('category', '').strip()
    subcategory_query = args.get('subcategory', '').strip()
    church_category = args.get('church_category', '').strip()
    religious_order = args.get('religious_order', '').strip()

    church_category_mappings = {
        'curatos': ['Curato', 'Parroquia', 'Vicaria', 'Sagrario'],
        'misiones': ['Mision capital', 'Mision cabecera', 'Mision'],
        'curatos_misiones': ['Curato', 'Parroquia', 'Vicaria', 'Sagrario',
                             'Mision capital', 'Mision cabecera', 'Mision'],
        'sede_obispado': ['Sagrario']
    }

    # Step 1: Initial filter by category, subcategory, church category, order, and temporal filtering
    matching_gz_ids = set()
    for info in gz_info_csv:
        if category_query and info.get('categoria') != category_query:
            continue
        if subcategory_query and info.get('categoria_especial') != subcategory_query:
            continue
        if church_category:
            if info.get('iglesia_cat') not in church_category_mappings.get(church_category, []):
                continue
        if religious_order and info.get('servido_por') != religious_order:
            continue
        
        # Apply temporal filtering to gz_info_csv
        if year_start is not None or year_end is not None:
            try:
                start = int(float(info.get('start', '0'))) if info.get('start') else 0
                end = int(float(info.get('end_', '9999'))) if info.get('end_') else 9999
                if year_start is not None and end < year_start:
                    continue
                if year_end is not None and start > year_end:
                    continue
            except (ValueError, TypeError):
                continue
        
        matching_gz_ids.add(info['gz_id'])

    # Step 2: Filter by name (same matching as the search page)
    name_matches = _name_matcher(name_query, args.get('fuzzy_search') == 'on')
    if name_matches:
        matching_gz_ids = {entity['gz_id'] for entity in gz_entidades_csv
                           if entity['gz_id'] in matching_gz_ids
                           and name_matches(_place_name_fields(entity))}

    # Step 2b: Generic-region filter on the PLACE's own region code.
    if place_regions:
        rset = set(place_regions)
        matching_gz_ids = {gz for gz in matching_gz_ids if gz_region.get(gz) in rset}

    # Step 3: Belonging filter — mirror place_search (territory name / type);
    # the structural terr_level is offered to download / API users only.
    if terr_name or terr_type or terr_levels:
        qnorm = fold_name(terr_name)
        match_ents = _territories_matching(qnorm, set(terr_levels))
        matching_gz_ids = _places_for_territories(match_ents, matching_gz_ids,
                                                  year_start, year_end, terr_type)

    # Return the matching gz_info rows in source order (unformatted).
    return [row for row in gz_info_csv if row.get('gz_id') in matching_gz_ids]


# Columns exported by the place CSV download (and the place JSON serializer).
PLACE_EXPORT_FIELDS = ['gz_id', 'label', 'nombre', 'categoria', 'categoria_especial',
                       'iglesia_cat', 'servido_por', 'start', 'start_ex', 'end_',
                       'end_ex', 'lat', 'lon', 'cert']


@bp.route('/place/download', methods=['GET'])
def place_download():
    rows = _slice_rows(query_places(request.args), request.args)

    # Helper function to convert values with proper data types
    def format_value_with_type(key, value):
        if not value or value == '':
            return ''
            
        # Handle gz_id as int
        if key == 'gz_id':
            try:
                return int(value)
            except (ValueError, TypeError):
                return value
        
        # Handle start and end_ as int
        elif key in ['start', 'end_']:
            try:
                return int(float(value))
            except (ValueError, TypeError):
                return value
        
        # Handle lat and lon as float with comma delimiter
        elif key in ['lat', 'lon']:
            try:
                float_val = float(value)
                return str(float_val).replace('.', ',')
            except (ValueError, TypeError):
                return value
        
        # For other fields, use the original convert_decimal_commas logic
        else:
            return convert_decimal_commas(value)

    # Step 4: Build final data from the matching rows
    final_rows = []
    for row in rows:
        formatted_row = {}
        for key in PLACE_EXPORT_FIELDS:
            formatted_row[key] = format_value_with_type(key, row.get(key, ''))
        final_rows.append(formatted_row)

    # Create CSV with the requested fields
    output = StringIO()
    fieldnames = PLACE_EXPORT_FIELDS
    writer = csv.DictWriter(output, fieldnames=fieldnames, delimiter=';')
    writer.writeheader()
    for row in final_rows:
        writer.writerow(row)

    # Return CSV response
    response = Response(output.getvalue(), mimetype='text/csv')
    response.headers.set("Content-Disposition", "attachment", filename="place_results.csv")
    return response


#####################
### Helper routes ###
#####################
@bp.route('/get_subcategories/<category>')
def get_subcategories(category):
    # Get unique subcategories for the selected category
    subcategories = sorted(list(set(
        info['categoria_especial'] for info in gz_info_csv 
        if info.get('categoria') == category and info.get('categoria_especial')
    )))
    return jsonify(subcategories)

@bp.route('/data/historia_gz_entidades/<path:filename>')
def historia_lugar(filename):
    directory = os.path.join(current_app.root_path, 'data', 'historia_gz_entidades')
    if os.path.isfile(os.path.join(directory, filename)):
        return send_from_directory(directory, filename)
    else:
        abort(404)
@bp.route('/data/historia_entidades/<path:filename>')
def historia_territorio(filename):
    directory = os.path.join(current_app.root_path, 'data', 'historia_entidades')
    if os.path.isfile(os.path.join(directory, filename)):
        return send_from_directory(directory, filename)
    else:
        abort(404)

@bp.route('/data/historia_instituciones/<path:filename>')
def historia_institucion(filename):
    directory = os.path.join(current_app.root_path, 'data', 'historia_instituciones')
    if os.path.isfile(os.path.join(directory, filename)):
        return send_from_directory(directory, filename)
    else:
        abort(404)




# "More" popups on place / territory pages (see popups.py).
from .popups import more_popup as _more_popup


@bp.app_context_processor
def _inject_more_popup():
    return {'more_popup': _more_popup}
