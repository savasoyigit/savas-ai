"""
Flight tracking: the user tells Ares "DAL195'i takip et", the orchestrator
keeps a watch (GET /flights?active=1), and this timer (every 2 min) follows
the aircraft on God's Eye View's live ADS-B feed and pushes three kinds of
news: took off (with an ETA), the ETA moved (delay / early), landed.

The decisions are in step(), a pure function, so the tests need no network.
The ETA is distance to the destination / ground speed + a fixed approach
allowance: no timetable, so it is only an estimate.

Over oceans the ADS-B signal can be gone for hours; that is not a landing.
A flight counts as landed when it is seen on the ground, when it vanishes
near and low over its destination, or 90 min after the ETA with no signal.
"""

from __future__ import annotations

import math
import os
import sys
import time
from datetime import datetime

import lib

NAME = "track-flights"
GEV_URL = os.getenv("GEV_URL", "http://127.0.0.1:4173").rstrip("/")

APPROACH_S = 10 * 60          # taxi-in / approach allowance on top of cruise time
DEFAULT_SPEED = 230.0         # m/s, when the reported speed is a climb or a glitch
ETA_CHANGE_S = 20 * 60        # a new ETA at least this far from the last one is news
NO_TAKEOFF_S = 24 * 3600      # a watch that never takes off gives up
NEAR_DEST_KM = 60
LOW_ALT_M = 3000
VANISHED_NEAR_DEST_S = 10 * 60
PAST_ETA_S = 90 * 60
NO_ROUTE_LOST_S = 6 * 3600    # no destination known: give up after this long without signal

# OpenSky state vector indexes (GEV /api/flights)
CALLSIGN, LON, LAT, BARO_ALT, ON_GROUND, VELOCITY, GEO_ALT = 1, 5, 6, 7, 8, 9, 13


# ----------------------------------------------------------------------
# pure helpers
# ----------------------------------------------------------------------

def distance_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def sighting(state: list, now: float) -> dict | None:
    """A feed row -> the few fields the tracker keeps; None without a position."""
    if state[LAT] is None or state[LON] is None:
        return None
    alt = state[GEO_ALT] if state[GEO_ALT] is not None else state[BARO_ALT]
    return {"t": now, "lat": state[LAT], "lon": state[LON], "alt": alt or 0.0,
            "on_ground": bool(state[ON_GROUND]), "speed": state[VELOCITY] or 0.0}


def eta(seen: dict, route: dict | None) -> float | None:
    """Epoch seconds, or None without a destination."""
    dest = (route or {}).get("destination")
    if not dest:
        return None
    km = distance_km(seen["lat"], seen["lon"], dest["lat"], dest["lon"])
    speed = seen["speed"] if seen["speed"] >= 100 else DEFAULT_SPEED
    return seen["t"] + km * 1000 / speed + APPROACH_S


def clock(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, lib.LOCAL_TZ).strftime("%H:%M")


def place(airport: dict | None) -> str:
    if not airport:
        return "?"
    return f"{airport.get('name') or airport.get('code')} ({airport.get('code')})" if airport.get("code") else airport.get("name", "?")


def dest_km(seen: dict, route: dict | None) -> float | None:
    dest = (route or {}).get("destination")
    if not dest or not seen:
        return None
    return distance_km(seen["lat"], seen["lon"], dest["lat"], dest["lon"])


def step(watch: dict, seen: dict | None, route: dict | None, now: float):
    """
    One check of one watch -> (status, state, notifications).

    watch: {"callsign", "status": "waiting"|"airborne", "state": {...}, "created_at": epoch}
    seen: this run's sighting, or None when the callsign is not in the feed.
    """
    cs = watch["callsign"]
    status = watch["status"]
    state = dict(watch.get("state") or {})
    if route:
        state["route"] = route
    route = state.get("route")
    news = []
    leg = f"{place(route.get('origin'))} → {place(route.get('destination'))}" if route else "Rota bilinmiyor"

    if status == "waiting":
        if seen and seen["on_ground"]:
            state["seen_on_ground"] = True
            state["last"] = seen
        elif seen and seen["alt"] >= 300 and seen["speed"] >= 50:
            status = "airborne"
            state["last"] = seen
            state["airborne_at"] = now
            when = eta(seen, route)
            verb = "kalktı" if state.get("seen_on_ground") else "havada"
            if when:
                state["eta"] = when
                body = f"{leg} · tahmini varış {clock(when)} (TR)"
            else:
                body = f"{leg}; inişte haber vereceğim."
            news.append({"title": f"✈️ {cs} {verb}", "body": body})
        elif now - watch["created_at"] >= NO_TAKEOFF_S:
            status = "expired"
            news.append({"title": f"❓ {cs} bulunamadı", "body": "24 saattir havalanmadı; takip kapatıldı."})
        return status, state, news

    # airborne
    if seen:
        state["last"] = seen
        if seen["on_ground"] or (seen["alt"] < 100 and seen["speed"] < 40):
            km = dest_km(seen, route)
            where = place(route["destination"]) if km is not None and km <= NEAR_DEST_KM else "yere"
            news.append({"title": f"🛬 {cs} indi", "body": f"{where} · {clock(now)} (TR)"})
            return "landed", state, news
        when = eta(seen, route)
        far = (dest_km(seen, route) or 0) > 100
        if when and state.get("eta") and far and abs(when - state["eta"]) >= ETA_CHANGE_S:
            late = when > state["eta"]
            title = f"⏱️ {cs} rötar" if late else f"⏩ {cs} erken varıyor"
            news.append({"title": title,
                         "body": f"Tahmini varış {clock(state['eta'])} → {clock(when)} (TR) · {place(route['destination'])}"})
            state["eta"] = when
        elif when and not state.get("eta"):
            state["eta"] = when
        return status, state, news

    last = state.get("last") or {}
    missing = now - last.get("t", now)
    km = dest_km(last, route) if last else None
    if km is not None and km <= NEAR_DEST_KM and last.get("alt", 1e9) <= LOW_ALT_M and missing >= VANISHED_NEAR_DEST_S:
        news.append({"title": f"🛬 {cs} indi", "body": f"{place(route['destination'])} · yaklaşık {clock(last['t'] + 5 * 60)} (TR)"})
        return "landed", state, news
    if state.get("eta") and now >= state["eta"] + PAST_ETA_S:
        news.append({"title": f"🛬 {cs} uçuşu tamamlanmış olmalı",
                     "body": f"Tahmini varış {clock(state['eta'])} idi; o zamandan beri sinyal yok."})
        return "landed", state, news
    if not state.get("eta") and missing >= NO_ROUTE_LOST_S:
        news.append({"title": f"📡 {cs} izlenemiyor", "body": "6 saattir sinyal yok ve rota bilinmiyor; takip kapatıldı."})
        return "lost", state, news
    return status, state, news


# ----------------------------------------------------------------------
# I/O
# ----------------------------------------------------------------------

def gev(path: str):
    return lib.request("GET", GEV_URL + path, headers={"origin": GEV_URL})


def feed(now: float) -> dict:
    """callsign -> sighting for every aircraft in the live feed."""
    rows = (gev("/api/flights") or {}).get("states") or []
    seen = {}
    for row in rows:
        cs = (row[CALLSIGN] or "").strip().upper()
        if cs and (s := sighting(row, now)):
            seen[cs] = s
    return seen


def lookup_route(cs: str) -> dict | None:
    try:
        answer = gev(f"/api/adsbdb/route/{cs}")
    except lib.AutomationError:
        return None
    if not answer or not answer.get("found") or not answer.get("destination"):
        return None
    return {k: answer.get(k) for k in ("airline", "origin", "destination")}


def epoch(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


def run(now: float | None = None) -> int:
    now = time.time() if now is None else now
    watches = (lib.api("/flights?active=1") or {}).get("flights") or []
    if not watches:
        return 0
    seen = feed(now)
    for w in watches:
        cs = w["callsign"]
        state = w.get("state") or {}
        route = None if state.get("route") else lookup_route(cs)
        status, state, news = step(
            {"callsign": cs, "status": w["status"], "state": state, "created_at": epoch(w["created_at"])},
            seen.get(cs), route, now)
        # Notify first: if a push fails the watch is not saved, so the next run tries again.
        try:
            for n in news:
                lib.notify(n["title"], n["body"], tag=f"flight-{cs.lower()}"[:40])
                lib.log(NAME, f"{cs}: {n['title']}")
            lib.request("POST", f"{lib.ORCHESTRATOR_URL}/flights/{w['watch_id']}/update",
                        {"status": status, "state": state})
        except lib.AutomationError as exc:
            lib.log(NAME, f"{cs}: {exc}")
    return len(watches)


if __name__ == "__main__":
    # A oneshot service: systemd never starts a second run while one is going.
    try:
        run()
    except lib.AutomationError as exc:
        lib.log(NAME, f"hata: {exc}")
        sys.exit(1)
