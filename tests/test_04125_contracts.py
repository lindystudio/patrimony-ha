"""0.4.125 contract fixes:
1. Ingress add-on notes empty state carries the hint line, like the HA panel.
2. GET /members: empty/whitespace-only optional strings read as null, never "".
3. Admin POST /clients/{id}: 400 for invalid input, 404 only when the client does not exist.
Names in this file are fixtures."""
from __future__ import annotations

import re
from pathlib import Path

from custom_components.patrimony_collection import clients as hc
from custom_components.patrimony_collection import http as hh
from custom_components.patrimony_collection import members as hm
from tests.test_04119_clients_member_name import _guest, _patch
from tests.test_members import (  # noqa: F401  (autouse fixtures re-exported)
    _Admin, _Hass, _Req, _fake_web, run,
)

ROOT = Path(__file__).resolve().parents[1]
PANEL = (ROOT / "custom_components" / "patrimony_collection" / "www" / "index.html").read_text(
    encoding="utf-8"
)
ADDON = (ROOT / "addons" / "patrimony_collection" / "static" / "index.html").read_text(
    encoding="utf-8"
)
EMPTY_HINT = "Add notes for this home, such as heating, parking or bin days."
EMPTY_BODY = "Notes added here are shared with everyone in this home."


# ------------------------------------------------------------------ 1. Ingress empty state


def _ingress_empty_block() -> str:
    start = ADDON.index('<div id="notes_ingress_empty"')
    end = ADDON.index("</div>", start)
    return ADDON[start:end]


def test_ingress_empty_state_has_hint_line_above_shared_line():
    block = _ingress_empty_block()
    title = block.index(">No notes yet<")
    hint = block.index(EMPTY_HINT)
    body = block.index(EMPTY_BODY)
    assert title < hint < body
    assert f'<p class="quiet" id="notes_ingress_empty_hint">{EMPTY_HINT}</p>' in block
    assert "alarm" not in block.lower()


def test_ingress_empty_state_matches_panel_copy_and_order():
    p_start = PANEL.index('<div id="notes_empty"')
    panel = PANEL[p_start: PANEL.index('id="notes_add_empty"', p_start)]
    ingress = _ingress_empty_block()
    strip = lambda s: [t.strip() for t in re.findall(r"<p[^>]*>([^<]*)</p>", s)]
    assert strip(ingress) == strip(panel) == ["No notes yet", EMPTY_HINT, EMPTY_BODY]


def test_ingress_read_only_renderer_still_toggles_empty_state():
    js = ADDON[ADDON.find("function renderIngressNotes"): ADDON.find("async function saveNotesNow")]
    assert 'empty.hidden = items.length !== 0' in js


# ------------------------------------------------------------------ 2. GET /members null


def _members(hass):
    r = run(hh.PatrimonyMembersView(hass).get(_Req(user=_Admin())))
    assert r.status == 200
    return r.json()


def _no_empty_strings(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            _no_empty_strings(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _no_empty_strings(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        assert obj.strip() != "", f"empty string at {path}"


def test_unnamed_guest_member_name_is_null_in_get_members(tmp_path):
    hass = _Hass(tmp_path)
    _guest(hass, "prn_a", "Fixture A")
    _guest(hass, "prn_b", "Fixture B")
    _patch(hass, "prn_b", None)
    doc = _members(hass)
    by = {m["principalId"]: m for m in doc["members"]}
    assert by["prn_a"]["memberName"] == "Fixture A"
    assert by["prn_b"]["memberName"] is None


def test_get_members_never_returns_empty_strings(tmp_path):
    hass = _Hass(tmp_path)
    _guest(hass, "prn_a", "Fixture A")
    _guest(hass, "prn_b", "Fixture B")
    _patch(hass, "prn_b", "")
    hm.revoke_principal(hass, "prn_a")
    doc = _members(hass)
    assert doc["inactive"], "revoked guest should be listed as inactive"
    _no_empty_strings(doc)
    for m in doc["members"] + doc["inactive"]:
        if m["expiresAt"] is None:
            assert m["expiresAtDisplay"] is None


def test_public_row_normalizes_blank_optional_strings():
    row = {
        "memberId": "abc", "principalId": "  ", "memberName": "", "inviteId": "",
        "createdAt": 1.0, "revokedBy": "", "revokeSource": " ", "revokedVia": "",
        "credentialType": "", "credentialIdPrefix": "",
    }
    pub = hm.public_row(row)
    for k in ("principalId", "memberName", "inviteId", "revokedBy", "revokeSource",
              "revokedVia", "credentialType", "credentialIdPrefix"):
        assert pub[k] is None, k
    row.update(principalId="prn_x", memberName="Fixture", inviteId="inv_1")
    pub = hm.public_row(row)
    assert (pub["principalId"], pub["memberName"], pub["inviteId"]) == ("prn_x", "Fixture", "inv_1")


def test_get_clients_unnamed_guest_member_name_is_null(tmp_path):
    hass = _Hass(tmp_path)
    _mid, cid = _guest(hass, "prn_b", "Fixture B")
    _patch(hass, "prn_b", None)
    r = run(hh.PatrimonyClientsView(hass).get(_Req(user=_Admin())))
    rows = {c["clientId"]: c for c in r.json()["clients"]}
    assert rows[cid]["memberName"] is None


# ------------------------------------------------------------------ 3. POST /clients/{id}


def _rename(hass, cid, body):
    r = run(hh.PatrimonyClientView(hass).post(_Req(user=_Admin(), body=body), cid))
    return r.status, r.json()


def test_admin_rename_invalid_input_is_400_for_existing_client(tmp_path):
    hass = _Hass(tmp_path)
    hc.upsert_client(hass, "rt-phone-1", device_name="Kitchen Phone")
    st, out = _rename(hass, "rt-phone-1", {"displayName": "x" * 81})
    assert st == 400 and out["error"]["code"] == "too_long"
    st, out = _rename(hass, "rt-phone-1", {"displayName": "token abc"})
    assert st == 400 and out["error"]["code"] == "invalid"
    assert hc.get_client(hass, "rt-phone-1")["displayName"] == "Kitchen Phone"


def test_admin_rename_invalid_input_is_400_before_unknown_client_404(tmp_path):
    hass = _Hass(tmp_path)
    for cid in ("unknown", ""):
        assert _rename(hass, cid, {"displayName": "x" * 81})[0] == 400
        assert _rename(hass, cid, {"displayName": "token abc"})[0] == 400
        assert _rename(hass, cid, ["not", "an", "object"])[0] == 400
        assert _rename(hass, cid, None)[0] == 400


def test_admin_rename_unknown_client_with_valid_input_is_404(tmp_path):
    hass = _Hass(tmp_path)
    hc.upsert_client(hass, "rt-phone-1", device_name="Kitchen Phone")
    for body in ({"displayName": "Fixture New"}, {"displayName": ""}, {}):
        st, out = _rename(hass, "unknown", body)
        assert st == 404 and out["error"]["code"] == "not_found"


def test_admin_rename_valid_and_blank_keep_existing_behaviour(tmp_path):
    hass = _Hass(tmp_path)
    hc.upsert_client(hass, "rt-phone-1", device_name="Kitchen Phone")
    st, out = _rename(hass, "rt-phone-1", {"displayName": "  Fixture New "})
    assert st == 200 and out["client"]["displayName"] == "Fixture New"
    # Blank keeps the previous name (documented rename_client behaviour, unchanged).
    st, out = _rename(hass, "rt-phone-1", {"displayName": ""})
    assert st == 200 and out["client"]["displayName"] == "Fixture New"


def test_admin_rename_non_string_display_name_is_400(tmp_path):
    hass = _Hass(tmp_path)
    hc.upsert_client(hass, "rt-phone-1", device_name="Kitchen Phone")
    for bad in (42, True, ["a"], {"a": 1}):
        st, out = _rename(hass, "rt-phone-1", {"displayName": bad})
        assert st == 400 and out["error"]["code"] == "invalid"
        st2, out2 = _rename(hass, "unknown", {"displayName": bad})
        assert st2 == 400 and out2["error"]["code"] == "invalid"
    assert hc.get_client(hass, "rt-phone-1")["displayName"] == "Kitchen Phone"
