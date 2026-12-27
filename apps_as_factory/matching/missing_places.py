"""Places a user could not find in the database, sent to ARCA for review.

They travel like the Encyclopedia's suggestions: one Issue each in the private
suggestions repo, labelled ``missing-place``, which the owner's review tool lists.
Sending happens at export, when the decisions are final. {prefix}_missing_sent.json
remembers what was sent, so exporting a run again sends nothing twice."""
import csv
import io
import json
import os
import threading
import time

import pandas as pd
from flask import current_app

from enciclopedia import github_sink

LOCATED, UNLOCATED = "manual_new", "missing_unlocated"
OUTCOMES = (LOCATED, UNLOCATED)
SENT_SUFFIX = "_missing_sent.json"
_BUDGET = 15          # seconds the download may wait; the rest is sent afterwards
_CONTEXT = [("Partido", ("ref_Partido", "ref_partido")), ("Jurisdiccion", ("ref_Jurisdiccion",)),
            ("Provincia", ("ref_Provincia", "ref_ProvinciaMenor", "ref_ProvinciaMayor")),
            ("Obispado", ("ref_Obispado",)), ("Region", ("ref_Region",))]
FIELDS = ["place_name", "category", "lat", "lon"] + [c for c, _ in _CONTEXT] + [
    "Desde", "Hasta", "Dataset", "row_ids"]


def _text(v):
    return "" if v is None or pd.isna(v) else str(v).strip()


def collect(prefix, proc, input_rows, to_coord):
    """One dict (FIELDS + _key) per distinct missing place of the run."""
    out = {}
    for r in proc[proc["phase_1a_outcome"].isin(OUTCOMES)].to_dict("records"):
        name = _text(r.get("ref_Label"))
        located = r["phase_1a_outcome"] == LOCATED
        lat = to_coord(r.get("manual_lat")) if located else None
        lon = to_coord(r.get("manual_lon")) if located else None
        context = {c: next((_text(r.get(x)) for x in cols if _text(r.get(x))), "")
                   for c, cols in _CONTEXT}
        where = [lat, lon] if located else sorted(context.items())
        key = json.dumps([name.casefold(), where], ensure_ascii=False)
        rec = out.setdefault(key, {
            "place_name": name, "category": _text(r.get("manual_category")) if located else "",
            "lat": "" if lat is None else lat, "lon": "" if lon is None else lon,
            **context, "Dataset": prefix, "_ids": [], "_years": []})
        rid = _text(r.get("rowID"))
        if rid not in rec["_ids"]:
            rec["_ids"].append(rid)
        rec["_years"] += [(s, e) for label, s, e in input_rows.get(rid, [])
                          if label.strip() == name]
    for key, rec in out.items():
        starts = [s for s, _ in rec["_years"] if s is not None]
        ends = [e for _, e in rec["_years"] if e is not None]
        rec.update(Desde=min(starts) if starts else "", Hasta=max(ends) if ends else "",
                   row_ids=", ".join(rec.pop("_ids")), _key=key)
        rec.pop("_years")
    return list(out.values())


def _sent_path(folder, prefix):
    return os.path.join(folder, prefix + SENT_SUFFIX)


def _read_sent(folder, prefix):
    try:
        with open(_sent_path(folder, prefix), encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def _send_one(place, submitter, comment):
    from enciclopedia.suggestions import _issue_table
    row = {f: place[f] for f in FIELDS}
    row.update({"User name": submitter["name"], "User email": submitter["email"],
                "Institution": submitter["institution"], "Comment": comment})
    return github_sink.create_issue("[missing-place] " + (place["place_name"] or "?"),
                                    _issue_table(row), labels=["suggestion", "missing-place"])


def send(folder, prefix, places, submitter, comment):
    """Send what was not sent before; returns {key: "sent" | "queued" | "not sent"}."""
    done = _read_sent(folder, prefix)
    status = {p["_key"]: "sent" for p in places if p["_key"] in done}
    todo = [p for p in places if p["_key"] not in done]
    if not github_sink.configured():
        return {**status, **{p["_key"]: "not sent" for p in todo}}

    started = time.time()
    while todo and time.time() - started < _BUDGET:
        place = todo.pop(0)
        ok = _send_one(place, submitter, comment) is not None
        status[place["_key"]] = "sent" if ok else "not sent"
        if ok:
            done.add(place["_key"])
            try:
                with open(_sent_path(folder, prefix), "w", encoding="utf-8") as f:
                    json.dump(sorted(done), f, ensure_ascii=False)
            except OSError:
                pass
    if todo:
        app = current_app._get_current_object()

        def _rest():
            with app.app_context():
                failed = [p["place_name"] for p in todo
                          if _send_one(p, submitter, comment) is None]
                if failed:
                    app.logger.error("Missing places of %s not sent: %s", prefix, failed)
        threading.Thread(target=_rest, daemon=True).start()
        status.update({p["_key"]: "queued" for p in todo})
    return status


def as_csv(places, status):
    """The list that ships in the user's own bundle."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(FIELDS + ["sent_to_ARCA"])
    for p in places:
        w.writerow([p[f] for f in FIELDS] + [status.get(p["_key"], "not sent")])
    return buf.getvalue().encode("utf-8-sig")
