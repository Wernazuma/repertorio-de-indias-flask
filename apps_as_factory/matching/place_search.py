"""Name search over ALL places for manual resolution.

Names are matched by the Encyclopedia's own matcher, so both searches agree. The
search runs on gz_entidades (one row per place), not on the matching gazetteer: that
one has a row per time slice, which is slow, and lacks places without a record in its
time span."""
import pandas as pd
from rapidfuzz import fuzz

CENTRAL_IGLESIA = {"Curato", "Mision cabecera"}
CIUDAD_VILLA = {"Ciudad", "Villa"}
SIMILAR_MIN = 75          # similarity (0-100) for the fallback list
_IMPORTANCE = ["Ciudad", "Villa", "Pueblo", "Poblacion"]


def _text(v):
    return "" if v is None or pd.isna(v) or str(v).strip().lower() == "nan" else str(v).strip()


def build_index(entidades, gzinfo, to_coord):
    """List of place dicts from gz_entidades, completed from gz_info_1."""
    latest, iglesias = {}, {}
    for r in gzinfo.sort_values(["_start", "_end"]).to_dict("records"):
        if pd.isna(r["_gz"]):
            continue
        gz = int(r["_gz"])
        latest[gz] = r
        iglesias.setdefault(gz, set()).add(_text(r.get("iglesia_cat")))

    places, seen = [], set()
    for r in entidades.to_dict("records"):
        gz = pd.to_numeric(r.get("gz_id"), errors="coerce")
        if pd.isna(gz) or int(gz) in seen:
            continue
        gz = int(gz)
        seen.add(gz)
        info = latest.get(gz, {})
        lat, lon = to_coord(r.get("lat")), to_coord(r.get("lon"))
        if lat is None or lon is None:
            lat, lon = to_coord(info.get("lat")), to_coord(info.get("lon"))
        places.append({
            "gz_id": gz,
            "lugar_label": _text(r.get("label")),
            "lugar_nombre": _text(r.get("nombre")),
            "lugar_variantes": _text(r.get("variantes")),
            "lugar_categoria": _text(info.get("categoria")) or _text(r.get("categoria")),
            "lugar_categoria_especial": _text(info.get("categoria_especial")),
            "lugar_iglesia_cat": _text(info.get("iglesia_cat")),
            "lugar_partido_generico": _text(r.get("partido_generico")),
            "lugar_provincia_generica": _text(r.get("provincia_generica")),
            "lugar_region": _text(r.get("region")),
            "lat": lat, "lon": lon,
            "_iglesias": iglesias.get(gz, set()),
        })
    return places


def _names(place):
    """[(field, one name), ...]: nombre, label and each variant."""
    out = [("nombre", place["lugar_nombre"]), ("label", place["lugar_label"])]
    out += [("variante", v.strip()) for v in place["lugar_variantes"].split("@")]
    return [(field, name) for field, name in out if name]


def outside_constraints(place, constraints):
    """True when the place breaks the run's global constraints."""
    regions = constraints.get("regions") or []
    provinces = constraints.get("provinces") or []
    if regions and place["lugar_region"] not in regions:
        return True
    if provinces and place["lugar_provincia_generica"] not in provinces:
        return True
    try:
        w, s, e, n = (float(x) for x in constraints.get("bbox") or ())
    except (TypeError, ValueError):
        return False
    if place["lat"] is None or place["lon"] is None:
        return True
    return not (min(s, n) <= place["lat"] <= max(s, n)
                and min(w, e) <= place["lon"] <= max(w, e))


def search(index, term, filters, constraints, near=None, typed=False, limit=20):
    """(candidates, direct). ``direct`` is False when no name matches and the list
    holds merely similar names.

    ``typed``: the user wrote the term, so OR and * work as in the Encyclopedia; a
    row's own label is taken literally. ``near`` (lat, lon) orders equal names."""
    from enciclopedia.routes import _name_matcher, fold_name
    from .disambiguation import _haversine_km

    term = (term or "").strip()
    query = term if typed else term.lower().replace("*", " ")
    matches = _name_matcher(query)
    if matches is None:
        return [], True
    wanted = fold_name(term)

    def _allowed(p):
        if filters.get("region") and p["lugar_region"] != filters["region"]:
            return False
        if filters.get("province") and p["lugar_provincia_generica"] != filters["province"]:
            return False
        if (filters.get("district") not in (None, "", "Unknown")
                and p["lugar_partido_generico"] != filters["district"]):
            return False
        if filters.get("central") and not (p["_iglesias"] & CENTRAL_IGLESIA):
            return False
        return not filters.get("ciudadvilla") or p["lugar_categoria"] in CIUDAD_VILLA

    pool = [p for p in index if _allowed(p)]
    found = [p for p in pool if matches([n for _f, n in _names(p)])]
    direct = bool(found)
    if direct:
        scored = []
        for p in found:
            field, score = next(((f, 100) for f, n in _names(p) if fold_name(n) == wanted),
                                (None, 0))
            if field is None:       # the name is part of a longer one
                field, score = max(((f, fuzz.ratio(wanted, fold_name(n)))
                                    for f, n in _names(p)), key=lambda x: x[1])
            scored.append((p, field, score))
    else:
        scored = []
        for p in pool:
            field, score = max(((f, fuzz.ratio(wanted, fold_name(n))) for f, n in _names(p)),
                               key=lambda x: x[1], default=(None, 0))
            if score >= SIMILAR_MIN:
                scored.append((p, field, score))

    out = []
    for p, field, score in scored:
        km = _haversine_km(near[0], near[1], p["lat"], p["lon"]) if near else None
        cat = p["lugar_categoria"]
        c = {k: v for k, v in p.items() if not k.startswith("_")}
        c.update(match_field=field, match_score=round(score / 100, 2),
                 outside=outside_constraints(p, constraints),
                 distance_km=None if km is None else round(km))
        out.append(((-round(score), c["outside"], km if km is not None else 1e9,
                     _IMPORTANCE.index(cat) if cat in _IMPORTANCE else len(_IMPORTANCE)), c))
    out.sort(key=lambda x: x[0])
    return [c for _key, c in out[:limit]], direct
