"""Flight tracking: step() decisions and one run() against stubbed APIs. No network."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import lib  # noqa: E402
import track_flights as tf  # noqa: E402

T0 = datetime(2026, 12, 9, 12, 0, tzinfo=lib.LOCAL_TZ).timestamp()
ROUTE = {"airline": "Delta Air Lines",
         "origin": {"code": "BCN", "name": "Barcelona", "lat": 41.2971, "lon": 2.07846},
         "destination": {"code": "ATL", "name": "Atlanta", "lat": 33.6367, "lon": -84.4281}}


def seen(t, lat=42.66, lon=-5.07, alt=9450.0, on_ground=False, speed=246.0):
    return {"t": t, "lat": lat, "lon": lon, "alt": alt, "on_ground": on_ground, "speed": speed}


def watch(status="waiting", state=None, created=T0):
    return {"callsign": "DAL195", "status": status, "state": state or {}, "created_at": created}


def test_distance_and_eta():
    assert tf.distance_km(41.2971, 2.07846, 33.6367, -84.4281) == pytest.approx(7365, rel=0.01)
    s = seen(T0)
    km = tf.distance_km(s["lat"], s["lon"], 33.6367, -84.4281)
    assert tf.eta(s, ROUTE) == pytest.approx(T0 + km * 1000 / 246 + tf.APPROACH_S)
    # a climbing aircraft's low speed is not used for the ETA
    assert tf.eta(seen(T0, speed=60), ROUTE) == pytest.approx(T0 + km * 1000 / tf.DEFAULT_SPEED + tf.APPROACH_S)
    assert tf.eta(s, None) is None


def test_sighting_from_feed_row():
    row = ["ab4fae", "DAL195  ", "United States", 0, 0, -5.0664, 42.6578, 9448.8, False, 245.86, 277.3, 0, None, 9784.08]
    assert tf.sighting(row, T0) == {"t": T0, "lat": 42.6578, "lon": -5.0664, "alt": 9784.08,
                                    "on_ground": False, "speed": 245.86}
    row[5] = None
    assert tf.sighting(row, T0) is None


def test_on_the_ground_then_takeoff_says_took_off_with_eta():
    status, state, news = tf.step(watch(), seen(T0, lat=41.29, lon=2.07, alt=4, on_ground=True, speed=0), ROUTE, T0)
    assert status == "waiting" and state["seen_on_ground"] and news == []
    status, state, news = tf.step(watch(state=state), seen(T0 + 600, lat=41.4, lon=1.9, alt=2000, speed=150), None, T0 + 600)
    assert status == "airborne" and state["route"] == ROUTE and state["eta"]
    assert news[0]["title"] == "✈️ DAL195 kalktı"
    assert news[0]["body"].startswith("Barcelona (BCN) → Atlanta (ATL) · tahmini varış ")


def test_already_in_the_air_says_airborne():
    status, _, news = tf.step(watch(), seen(T0), ROUTE, T0)
    assert status == "airborne" and news[0]["title"] == "✈️ DAL195 havada"


def test_no_route_still_tracks():
    status, state, news = tf.step(watch(), seen(T0), None, T0)
    assert status == "airborne" and "eta" not in state
    assert news[0]["body"] == "Rota bilinmiyor; inişte haber vereceğim."


def test_never_takes_off_expires_after_a_day():
    assert tf.step(watch(), None, ROUTE, T0 + 3600)[0] == "waiting"
    status, _, news = tf.step(watch(), None, ROUTE, T0 + tf.NO_TAKEOFF_S)
    assert status == "expired" and news[0]["title"] == "❓ DAL195 bulunamadı"


def airborne_state():
    s = seen(T0)
    return {"route": ROUTE, "last": s, "eta": tf.eta(s, ROUTE)}


def test_eta_moving_20_min_is_news_once():
    state = airborne_state()
    slower = seen(T0 + 1800, lat=42.5, lon=-8.0, speed=200)    # head wind: later
    status, new_state, news = tf.step(watch("airborne", state), slower, None, T0 + 1800)
    assert status == "airborne" and news[0]["title"] == "⏱️ DAL195 rötar"
    assert new_state["eta"] > state["eta"] + tf.ETA_CHANGE_S
    # the same pace again is not news
    again = dict(slower, t=T0 + 1920)
    assert tf.step(watch("airborne", new_state), again, None, T0 + 1920)[2] == []
    # small changes are not news
    assert tf.step(watch("airborne", state), seen(T0 + 120, speed=240), None, T0 + 120)[2] == []


def test_early_arrival():
    state = airborne_state()
    _, _, news = tf.step(watch("airborne", state), seen(T0 + 600, lat=42.6, lon=-7.0, speed=290), None, T0 + 600)
    assert news[0]["title"] == "⏩ DAL195 erken varıyor"


def test_seen_on_the_ground_at_destination_is_landed():
    status, _, news = tf.step(watch("airborne", airborne_state()),
                              seen(T0 + 9 * 3600, lat=33.64, lon=-84.43, alt=300, on_ground=True, speed=10),
                              None, T0 + 9 * 3600)
    assert status == "landed" and news[0]["title"] == "🛬 DAL195 indi"
    assert news[0]["body"].startswith("Atlanta (ATL) · ")


def test_signal_gap_over_the_ocean_is_not_a_landing():
    state = airborne_state()
    state["last"] = seen(T0 + 3600, lat=45.0, lon=-30.0)
    assert tf.step(watch("airborne", state), None, None, T0 + 4 * 3600) == ("airborne", state, [])


def test_vanishing_low_near_destination_is_a_landing():
    state = airborne_state()
    state["last"] = seen(T0 + 8 * 3600, lat=33.8, lon=-84.6, alt=1200, speed=80)
    assert tf.step(watch("airborne", state), None, None, T0 + 8 * 3600 + 300)[0] == "airborne"
    status, _, news = tf.step(watch("airborne", state), None, None, T0 + 8 * 3600 + tf.VANISHED_NEAR_DEST_S)
    assert status == "landed" and news[0]["title"] == "🛬 DAL195 indi"


def test_long_past_eta_without_signal_is_assumed_complete():
    state = airborne_state()
    state["last"] = seen(T0 + 3600, lat=45.0, lon=-30.0)
    status, _, news = tf.step(watch("airborne", state), None, None, state["eta"] + tf.PAST_ETA_S)
    assert status == "landed" and news[0]["title"] == "🛬 DAL195 uçuşu tamamlanmış olmalı"


def test_no_route_and_no_signal_for_hours_is_lost():
    state = {"last": seen(T0)}
    assert tf.step(watch("airborne", state), None, None, T0 + 3600)[0] == "airborne"
    status, _, news = tf.step(watch("airborne", state), None, None, T0 + tf.NO_ROUTE_LOST_S)
    assert status == "lost" and news[0]["title"] == "📡 DAL195 izlenemiyor"


def test_run_notifies_then_saves(monkeypatch):
    calls, pushes = [], []
    watches = [{"watch_id": "w1", "callsign": "DAL195", "status": "waiting", "state": {},
                "created_at": "2026-12-09T09:00:00+00:00"}]
    row = ["ab4fae", "DAL195  ", "US", 0, 0, -5.0664, 42.6578, 9448.8, False, 245.86, 277.3, 0, None, 9784.08]

    def request(method, url, body=None, headers=None, timeout=lib.TIMEOUT):
        calls.append((method, url, body))
        if url.endswith("/flights?active=1"):
            return {"flights": watches}
        if url.endswith("/api/flights"):
            return {"states": [row]}
        if "/api/adsbdb/route/DAL195" in url:
            return {"found": True, **ROUTE}
        return {"ok": True}

    monkeypatch.setattr(lib, "request", request)
    monkeypatch.setattr(lib, "notify", lambda title, body="", url="/ui/", tag="automation": pushes.append((title, tag)))
    assert tf.run(T0) == 1
    assert pushes == [("✈️ DAL195 havada", "flight-dal195")]
    method, url, body = calls[-1]
    assert (method, url.endswith("/flights/w1/update"), body["status"]) == ("POST", True, "airborne")
    assert body["state"]["route"]["destination"]["code"] == "ATL"


def test_run_does_nothing_without_watches(monkeypatch):
    calls = []
    monkeypatch.setattr(lib, "request", lambda *a, **k: calls.append(a) or {"flights": []})
    assert tf.run(T0) == 0 and len(calls) == 1
