"""0.4.125: HA panel notes empty-state hint line,
readable Cancel in the delete confirm, admin unpair forgets pair_issued.json."""

from __future__ import annotations

import json
import re
from pathlib import Path

from custom_components.patrimony_collection import clients as hc
from tests.test_04114_owner_rows import _hass, _pair

ROOT = Path(__file__).resolve().parents[1]
PANEL = (ROOT / "custom_components" / "patrimony_collection" / "www" / "index.html").read_text(
    encoding="utf-8"
)

EMPTY_HINT = "Add notes for this home, such as heating, parking or bin days."
EMPTY_BODY = "Notes added here are shared with everyone in this home."


def _empty_block() -> str:
    start = PANEL.index('<div id="notes_empty"')
    end = PANEL.index('id="notes_add_empty"', start)
    return PANEL[start:end]


def test_empty_state_has_hint_line_above_shared_line():
    block = _empty_block()
    title = block.index(">No notes yet<")
    hint = block.index(EMPTY_HINT)
    body = block.index(EMPTY_BODY)
    assert title < hint < body
    assert f'<p class="quiet" id="notes_empty_hint">{EMPTY_HINT}</p>' in block
    assert "alarm" not in block.lower()



# ------------------------------------------------------------------ confirm Cancel contrast


def _vars() -> dict[str, str]:
    root = PANEL[PANEL.index(":root {"):]
    root = root[: root.index("}")]
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})", root))


def _rule(selector: str) -> str:
    i = PANEL.index(selector + " {")
    return PANEL[i: PANEL.index("}", i)]


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    c = [int(h[i: i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _contrast(a: str, b: str) -> float:
    la, lb = sorted([_lum(a), _lum(b)], reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_confirm_dialog_uses_panel_surface():
    rule = _rule("dialog.patrimony-confirm")
    assert "background: var(--panel)" in rule
    assert "color: var(--cream)" in rule


def test_confirm_cancel_is_secondary_ghost_with_unchanged_wording():
    assert 'cancel.className = "ghost confirm-cancel";' in PANEL
    assert 'cancel.textContent = "Cancel";' in PANEL
    # Same secondary style as the rest of the panel.
    ghost = _rule(".ghost")
    assert "color: var(--cream)" in ghost


def test_confirm_cancel_meets_wcag_aa():
    v = _vars()
    # Old state: browser default white dialog, cream ghost text.
    assert _contrast(v["--cream"], "#ffffff") < 4.5
    assert _contrast(v["--cream"], v["--panel"]) >= 4.5


# ------------------------------------------------------------------ admin unpair / pair_issued


def test_admin_unpair_forgets_pair_issued_marker_immediately(tmp_path):
    hass, user = _hass(tmp_path)
    rid = _pair(hass, user)
    assert hc.is_pair_issued(hass, rid)
    row = hc.mark_unpaired(hass, rid)
    assert row is not None and row["status"] == "unpaired"
    # Before the phone collects its unpaired answer.
    assert not hc.is_pair_issued(hass, rid)
    assert hc.get_client(hass, rid)["status"] == "unpaired"


def test_unpair_of_unknown_client_leaves_markers_alone(tmp_path):
    hass, user = _hass(tmp_path)
    rid = _pair(hass, user)
    assert hc.mark_unpaired(hass, "no-such-client-000000") is None
    assert hc.is_pair_issued(hass, rid)


# ------------------------------------------------------------------ version


def test_manifest_and_addon_version_is_04125():
    man = json.loads(
        (ROOT / "custom_components" / "patrimony_collection" / "manifest.json").read_text()
    )
    assert man["version"] == "0.4.125"
    cfg = (ROOT / "addons" / "patrimony_collection" / "config.yaml").read_text()
    assert 'version: "0.4.125"' in cfg
