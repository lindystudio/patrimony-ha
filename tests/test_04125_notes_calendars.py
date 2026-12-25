"""0.4.125: owner GET /notes If-None-Match -> 304 parity and calendars.py defensive edge cases."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.patrimony_collection import calendars as cal
from custom_components.patrimony_collection import http as hh
from custom_components.patrimony_collection import notes as house_notes
from custom_components.patrimony_collection.const import DOMAIN


class _Config:
    def __init__(self, root: Path):
        self._root = root

    def path(self, *parts: str) -> str:
        return str(self._root.joinpath(*parts))


class _Hass:
    def __init__(self, root: Path, *, states=None, services=None):
        self.config = _Config(root)
        self.data = {DOMAIN: {"e1": {"property_id": "prop-1", "timezone": "UTC"}}}
        self.config_entries = SimpleNamespace(
            async_entries=lambda _d: [SimpleNamespace(data={"property_id": "prop-1"}, options={})]
        )
        self.states = states
        self.services = services

    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


def _req(headers=None):
    return SimpleNamespace(headers=headers or {}, query={})


# ---------------------------------------------------------------- owner GET /notes 304 parity

def test_owner_notes_get_if_none_match_returns_304_empty_body(tmp_path, monkeypatch):
    class _Resp:
        def __init__(self, status=200, headers=None, body=b"", text=""):
            self.status = status
            self.headers = dict(headers or {})
            self.body = body
            self.text = text

    class _Web:
        @staticmethod
        def json_response(data, status=200, headers=None):
            txt = json.dumps(data)
            return _Resp(status=status, headers=headers, body=txt.encode(), text=txt)

        @staticmethod
        def Response(status=200, headers=None, body=b""):
            return _Resp(status=status, headers=headers, body=body, text="")

    monkeypatch.setitem(sys.modules, "aiohttp", SimpleNamespace(web=_Web))

    hass = _Hass(tmp_path)
    house_notes.save_notes(hass, "Gate code in hallway", "prop-1")
    view = hh.PatrimonyNotesView(hass)

    resp_200 = asyncio.run(view.get(_req()))
    assert resp_200.status == 200
    etag = resp_200.headers["ETag"]
    assert resp_200.headers["Cache-Control"] == "no-store"
    body = json.loads(resp_200.text)
    assert body["etag"] == etag

    # Exact ETag -> 304 with same ETag and empty body
    resp_304 = asyncio.run(view.get(_req({"If-None-Match": etag})))
    assert resp_304.status == 304
    assert resp_304.headers["ETag"] == etag
    assert resp_304.headers["Cache-Control"] == "no-store"
    assert not resp_304.body

    # Weak ETag and wildcard also return 304
    assert asyncio.run(view.get(_req({"If-None-Match": f"W/{etag}"}))).status == 304
    assert asyncio.run(view.get(_req({"if-none-match": "*"}))).status == 304

    # Stale ETag returns 200 with fresh body
    resp_stale = asyncio.run(view.get(_req({"If-None-Match": '"stale-etag"'})))
    assert resp_stale.status == 200
    assert json.loads(resp_stale.text)["etag"] == etag


# ---------------------------------------------------------------- calendars.py defensive edge cases

def test_calendar_states_handles_missing_or_failing_states(tmp_path):
    class _BrokenStates:
        def async_all(self, *args):
            if args:
                raise TypeError("no domain arg")
            raise RuntimeError("boom")

    class _NoneStates:
        def async_all(self, *args):
            return None

    for st in (_BrokenStates(), _NoneStates(), None):
        hass = _Hass(tmp_path, states=st)
        out = asyncio.run(cal.build_list(hass, member=False))
        assert out == {"calendars": [], "timezone": "UTC"}


def test_visible_calendars_ignores_missing_entities_and_bad_attrs(tmp_path):
    cal.save_config(
        _Hass(tmp_path),
        {
            "calendar.missing_one": {"expose": True, "role": "stays"},
            "calendar.bad_attrs": {"expose": True, "role": None},
        },
    )

    class _States:
        def async_all(self, *args):
            return [SimpleNamespace(entity_id="calendar.bad_attrs", attributes="not-a-dict")]

    hass = _Hass(tmp_path, states=_States())
    cals = cal.visible_calendars(hass, member=False)
    assert len(cals) == 1
    assert cals[0]["_entity"] == "calendar.bad_attrs"
    assert cals[0]["name"] == "Bad Attrs"


def test_normalize_event_drops_empty_malformed_and_overflow_dates():
    z = timezone.utc
    assert cal.normalize_event("c1", "not-a-dict", z) is None  # type: ignore[arg-type]
    assert cal.normalize_event("c1", {}, z) is None
    assert cal.normalize_event("c1", {"start": ""}, z) is None
    assert cal.normalize_event("c1", {"start": "not-a-date"}, z) is None
    assert cal.normalize_event("c1", {"start": "2026-02-30"}, z) is None
    assert cal.normalize_event("c1", {"start": "9999-12-31"}, z) is None
    # Valid start with malformed end still normalizes cleanly (falls back to +1d / start)
    ok = cal.normalize_event("c1", {"start": "2026-12-24", "end": "bad", "summary": "Stay"}, z)
    assert ok is not None and ok["start"] == "2026-12-24" and ok["end"] == "2026-12-25"


def test_fetch_raw_handles_non_dict_and_non_list_service_responses(tmp_path):
    for bad_resp in (None, [], "oops", {"calendar.a": "bad"}, {"calendar.a": {"events": "bad"}}):
        class _Svc:
            async def async_call(self, *a, **kw):
                return bad_resp

        hass = _Hass(tmp_path, services=_Svc())
        now = datetime(2026, 12, 24, tzinfo=timezone.utc)
        out = asyncio.run(cal._fetch_raw(hass, "calendar.a", now, now))
        assert out == []


def test_parse_bound_rejects_empty_and_non_string():
    for bad in ("", "   ", 123, None, "2026-02-30"):
        with pytest.raises(cal.WindowError) as exc:
            cal._parse_bound(bad, timezone.utc)
        assert exc.value.code == "bad_range"
