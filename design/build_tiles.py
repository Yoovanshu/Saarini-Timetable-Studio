"""Build the three style-tile pages (design/tiles/<id>.html) from palettes.py.

Usage:  python3 design/build_tiles.py
Each tile shows: name and concept, the full palette (11-step neutral, primary, accent, states,
12 categorical), the font pairing, and live samples (a Day-view slice with clash, warning,
locked and pinned cards; buttons; a form with an open dropdown; a table row; the four hall-size
badges; the availability painter's four states). All sample data is synthetic.
Depends on: palettes.py, colour.py (stdlib only).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from directions import DIRECTIONS  # noqa: E402
from palettes import STEPS, Direction  # noqa: E402

OUT = Path(__file__).parent / "tiles"

ICONS = {
    "lock": '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "pin": '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
    "link": '<path d="M9 17H7A5 5 0 0 1 7 7h2"/><path d="M15 7h2a5 5 0 1 1 0 10h-2"/><line x1="8" x2="16" y1="12" y2="12"/>',
    "warn": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    "clash": '<path d="m15 9-6 6"/><path d="M2.586 16.726A2 2 0 0 1 2 15.312V8.688a2 2 0 0 1 .586-1.414l4.688-4.688A2 2 0 0 1 8.688 2h6.624a2 2 0 0 1 1.414.586l4.688 4.688A2 2 0 0 1 22 8.688v6.624a2 2 0 0 1-.586 1.414l-4.688 4.688a2 2 0 0 1-1.414.586H8.688a2 2 0 0 1-1.414-.586z"/><path d="m9 9 6 6"/>',
    "check": '<path d="M20 6 9 17l-5-5"/>',
    "chevron": '<path d="m6 9 6 6 6-6"/>',
    "search": '<path d="m21 21-4.34-4.34"/><circle cx="11" cy="11" r="8"/>',
    "plus": '<path d="M5 12h14"/><path d="M12 5v14"/>',
    "users": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><path d="M16 3.128a4 4 0 0 1 0 7.744"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><circle cx="9" cy="7" r="4"/>',
    "building": '<path d="M10 12h4"/><path d="M10 8h4"/><path d="M14 21v-3a2 2 0 0 0-4 0v3"/><path d="M6 10H4a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-2"/><path d="M6 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16"/>',
    "x": '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    "heart": '<path d="M2 9.5a5.5 5.5 0 0 1 9.591-3.676.56.56 0 0 0 .818 0A5.49 5.49 0 0 1 22 9.5c0 2.29-1.5 4-3 5.5l-5.492 5.313a2 2 0 0 1-3 .019L5 15c-1.5-1.5-3-3.2-3-5.5"/>',
    "ban": '<circle cx="12" cy="12" r="10"/><path d="M4.929 4.929 19.07 19.071"/>',
    "house": '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-6a2 2 0 0 1 2.582 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "table": '<path d="M3 9h18"/><path d="M9 3v18"/><rect x="3" y="3" width="18" height="18" rx="2"/>',
    "book": '<path d="M12 5v16"/><path d="M20.001 19A2 2 0 0022 17V5a2 2 0 00-1.999-2L16 3.002A5 5 0 0012 5a5 5 0 00-4-2H4a2 2 0 00-2 2v12a2 2 0 001.999 2H8a5 5 0 014 2 5 5 0 014-2z"/>',
    "cap": '<path d="M21.42 10.922a1 1 0 0 0-.019-1.838L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 0 0 1.832l8.57 3.908a2 2 0 0 0 1.66 0z"/><path d="M22 10v6"/><path d="M6 12.5V16a6 3 0 0 0 12 0v-3.5"/>',
    "user": '<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
    "settings": '<path d="M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915"/><circle cx="12" cy="12" r="3"/>',
    "filedown": '<path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z"/><path d="M14 2v5a1 1 0 0 0 1 1h5"/><path d="M12 18v-6"/><path d="m9 15 3 3 3-3"/>',
    "wand": '<path d="m21.64 3.64-1.28-1.28a1.21 1.21 0 0 0-1.72 0L2.36 18.64a1.21 1.21 0 0 0 0 1.72l1.28 1.28a1.2 1.2 0 0 0 1.72 0L21.64 5.36a1.2 1.2 0 0 0 0-1.72"/><path d="m14 7 3 3"/><path d="M5 6v4"/><path d="M19 14v4"/><path d="M10 2v2"/><path d="M7 8H3"/><path d="M21 16h-4"/><path d="M11 3H9"/>',
    "layers": '<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z"/><path d="M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12"/><path d="M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17"/>',
    "grip": '<circle cx="9" cy="12" r="1"/><circle cx="9" cy="5" r="1"/><circle cx="9" cy="19" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="15" cy="5" r="1"/><circle cx="15" cy="19" r="1"/>',
}


def icon(name: str, size: int = 14, cls: str = "") -> str:
    return (
        f'<svg class="i {cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.75" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>'
    )


def root_css(d: Direction) -> str:
    lines = [f"  --{k}: {v.css()};" for k, v in d.tokens.items()]
    for i, c in enumerate(d.categorical, 1):
        lines.append(f"  --cat-{i}: {c['bar'].css()};")  # type: ignore[union-attr]
        lines.append(f"  --cat-{i}-tint: {c['tint'].css()};")  # type: ignore[union-attr]
        lines.append(f"  --cat-{i}-text: {c['text'].css()};")  # type: ignore[union-attr]
    f, s = d.fonts, d.shape
    lines += [
        f"  --font-display: {f.display}, system-ui, sans-serif;",
        f"  --font-body: {f.body}, system-ui, sans-serif;",
        f"  --font-dense: {f.dense}, system-ui, sans-serif;",
        f"  --font-deva: {f.deva}, sans-serif;",
        f"  --display-weight: {f.display_weight};",
        f"  --display-tracking: {f.display_tracking};",
        f"  --body-size: {f.body_size_px}px;",
        f"  --card-size: {f.card_size_px}px;",
        f"  --r-panel: {s.radius_panel}px;",
        f"  --r-card: {s.radius_card}px;",
        f"  --r-input: {s.radius_input}px;",
        f"  --r-chip: {s.radius_chip}px;",
        f"  --shadow: {s.shadow};",
    ]
    return ":root {\n" + "\n".join(lines) + "\n}"


BASE_CSS = """
* { box-sizing: border-box; }
html { background: var(--bg); }
body { margin: 0; font-family: var(--font-body); font-size: var(--body-size); color: var(--text);
  background: var(--bg); line-height: 1.45; font-variant-numeric: tabular-nums;
  -webkit-font-smoothing: antialiased; }
.i { flex: none; vertical-align: -2px; }
h1, h2, h3 { font-family: var(--font-display); font-weight: var(--display-weight);
  letter-spacing: var(--display-tracking); margin: 0; color: var(--ink); }
.page { width: 1366px; padding: 28px 32px 40px; }
.intro { display: grid; grid-template-columns: 1fr 420px; gap: 40px; align-items: end;
  padding-bottom: 22px; margin-bottom: 22px; border-bottom: 1px solid var(--border); }
.intro h1 { font-size: 44px; line-height: 1.05; }
.intro .concept { font-size: 18px; color: var(--text); margin: 10px 0 6px; max-width: 64ch; }
.intro .story { color: var(--text-muted); margin: 0; max-width: 78ch; }
.fontpair { background: var(--surface); border: 1px solid var(--border); border-radius: var(--r-panel);
  padding: 14px 16px; }
.fontpair .wordmark { display: flex; align-items: baseline; gap: 10px; }
.fontpair .wordmark b { font-family: var(--font-display); font-weight: var(--display-weight);
  font-size: 28px; color: var(--ink); letter-spacing: var(--display-tracking); }
.fontpair .wordmark span { font-family: var(--font-deva); font-weight: 700; font-size: 22px; color: var(--primary-text); }
.fontpair dl { display: grid; grid-template-columns: auto 1fr; gap: 2px 12px; margin: 10px 0 0; font-size: 13px; }
.fontpair dt { color: var(--text-muted); }
.fontpair dd { margin: 0; }
.layout { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 22px; }
.panel { background: var(--surface); border: 1px solid var(--border); border-radius: var(--r-panel); }
.panel-h { display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 12px 16px; border-bottom: 1px solid var(--border); }
.panel-h h2 { font-size: 17px; }
.muted { color: var(--text-muted); }
.subtle { color: var(--text-subtle); font-size: 13px; }

/* app frame */
.app { display: grid; grid-template-columns: 172px minmax(0, 1fr); overflow: hidden; }
.side { background: var(--surface-2); border-right: 1px solid var(--border); padding: 14px 10px; font-size: 13.5px; }
.side .brand { display: flex; align-items: baseline; gap: 6px; padding: 2px 8px 14px; }
.side .brand b { font-family: var(--font-display); font-weight: var(--display-weight); font-size: 19px; color: var(--ink); }
.side .brand span { font-family: var(--font-deva); font-weight: 700; font-size: 14px; color: var(--primary-text); }
.nav { display: flex; align-items: center; gap: 9px; padding: 6px 8px; border-radius: var(--r-input); color: var(--text-muted); }
.nav.on { background: var(--primary-tint-strong); color: var(--primary-text); font-weight: 600; }
.main { min-width: 0; }
.topbar { display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-bottom: 1px solid var(--border); }
.term { display: inline-flex; align-items: center; gap: 6px; padding: 6px 10px; border: 1px solid var(--border-input);
  border-radius: var(--r-input); background: var(--surface); font-size: 13.5px; }
.search { flex: 1; min-width: 0; white-space: nowrap; display: flex; align-items: center; gap: 8px; padding: 6px 10px; color: var(--text-subtle);
  background: var(--surface-2); border-radius: var(--r-input); font-size: 13.5px; }
.kbd { font-size: 11.5px; padding: 1px 5px; border: 1px solid var(--border-strong); border-radius: 4px; color: var(--text-muted); background: var(--surface); }
.btn { display: inline-flex; align-items: center; gap: 7px; padding: 7px 13px; border-radius: var(--r-input);
  font: 600 13.5px var(--font-body); border: 1px solid transparent; cursor: pointer; white-space: nowrap; }
.btn-primary { background: var(--primary); color: var(--primary-fg); }
.btn-secondary { background: var(--surface); color: var(--text); border-color: var(--border-input); }
.btn-ghost { background: transparent; color: var(--primary-text); }
.btn-danger { background: var(--surface); color: var(--clash-text); border-color: var(--clash-border); }
.btn-disabled { background: var(--surface-2); color: var(--text-subtle); border-color: var(--border); }
.btn-focus { outline: 2px solid var(--focus); outline-offset: 2px; }
.wstrip { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-bottom: 1px solid var(--border); }
.days { display: inline-flex; gap: 2px; padding: 2px; background: var(--surface-2); border-radius: var(--r-input); }
.day { padding: 4px 11px; border-radius: calc(var(--r-input) - 2px); font-size: 13px; color: var(--text-muted); }
.day.on { background: var(--surface); color: var(--text); font-weight: 600; box-shadow: 0 0 0 1px var(--border); }
.chip { display: inline-flex; align-items: center; gap: 5px; padding: 2px 9px; border-radius: var(--r-chip);
  font-size: 12.5px; border: 1px solid var(--border); background: var(--surface); color: var(--text-muted); }
.chip .sw { width: 8px; height: 8px; border-radius: 2px; }
.chip.on { border-color: var(--primary-border); background: var(--primary-tint); color: var(--primary-text); }

/* day grid */
.grid { display: grid; grid-template-columns: 124px repeat(2, minmax(0, 1fr)) 6px repeat(2, minmax(0, 1fr)) 24px repeat(2, minmax(0, 1fr));
  font-size: var(--card-size); }
.gh { padding: 8px 8px 7px; border-bottom: 1px solid var(--border-strong); background: var(--surface); }
.gh b { display: block; font-size: 12.5px; color: var(--text); }
.gh span { color: var(--text-subtle); font-size: 12px; }
.brk { background: var(--surface-2); border-left: 1px solid var(--border); border-right: 1px solid var(--border); }
.lunch { background: repeating-linear-gradient(135deg, var(--surface-2) 0 6px, var(--surface-3) 6px 7px);
  border-left: 1px solid var(--border); border-right: 1px solid var(--border); }
.lunch-h { writing-mode: vertical-rl; transform: rotate(180deg); font-size: 11.5px; color: var(--text-muted);
  display: flex; align-items: center; justify-content: center; border-bottom: 1px solid var(--border-strong); }
.bld { grid-column: 1 / -1; display: flex; align-items: center; gap: 8px; padding: 6px 10px;
  background: var(--surface-2); color: var(--text-muted); font-size: 12.5px; font-weight: 600;
  border-bottom: 1px solid var(--border); }
.hall { padding: 8px 10px; border-bottom: 1px solid var(--border); border-right: 1px solid var(--border);
  display: flex; flex-direction: column; gap: 4px; justify-content: center; }
.hall b { font-size: 13px; }
.hall .top { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; }
.hall .top span { color: var(--text-muted); font-size: 12px; white-space: nowrap; }
.hall .size { align-self: flex-start; }
.cell { border-bottom: 1px solid var(--border); border-right: 1px solid var(--rule); padding: 4px; min-height: 76px; position: relative; min-width: 0; }
.cell.unav { background: repeating-linear-gradient(45deg, var(--avail-unavailable-bg) 0 5px, var(--surface-2) 5px 10px); }
.span2 { grid-column: span 2; }

.card { height: 100%; min-height: 66px; border-radius: var(--r-card); background: var(--c-tint); color: var(--c-text);
  border: 1px solid color-mix(in oklch, var(--c-bar) 35%, transparent); border-left: 4px solid var(--c-bar);
  padding: 5px 7px 5px 8px; display: flex; flex-direction: column; gap: 1px; font-family: var(--font-dense);
  line-height: 1.3; position: relative; overflow: hidden; }
.card .top { display: flex; align-items: center; gap: 5px; white-space: nowrap; }
.card .code { font-weight: 700; }
.card .tag { font-size: 11px; font-weight: 600; padding: 0 4px; border-radius: 3px; background: var(--surface);
  color: var(--c-text); border: 1px solid color-mix(in oklch, var(--c-bar) 40%, transparent); }
.card .icons { margin-left: auto; display: flex; gap: 3px; }
.card .name { color: var(--text); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.card .who { color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.card.clash { background: repeating-linear-gradient(135deg, var(--clash-tint) 0 7px, color-mix(in oklch, var(--clash-tint) 70%, var(--clash-border)) 7px 8px);
  border-color: var(--clash); border-left-color: var(--clash); color: var(--clash-text); box-shadow: 0 0 0 1px var(--clash); }
.card.clash .ic-clash { color: var(--clash); }
.ic-warn { color: var(--warning); }
.ic-lock { color: var(--locked); }
.ic-pin { color: var(--pinned); }
.ic-link { color: var(--text-muted); }
.card.lift { box-shadow: 0 10px 24px oklch(0.3 0.03 250 / 0.18), 0 2px 6px oklch(0.3 0.03 250 / 0.12); transform: rotate(-1.2deg); }

.drop-ok { background: var(--success-tint); outline: 1.5px dashed var(--success-border); outline-offset: -4px; }
.drop-warn { background: var(--warning-tint); outline: 1.5px dashed var(--warning-border); outline-offset: -4px; }
.drop-clash { background: repeating-linear-gradient(135deg, var(--clash-tint) 0 6px, color-mix(in oklch, var(--clash-tint) 60%, var(--clash-border)) 6px 7px); outline: 1.5px dashed var(--clash-border); outline-offset: -4px; }
.drop-label { display: flex; align-items: center; gap: 5px; font-size: 11.5px; font-weight: 600; padding: 6px; }
.drop-ok .drop-label { color: var(--success-text); }
.drop-warn .drop-label { color: var(--warning-text); }
.drop-clash .drop-label { color: var(--clash-text); }

.status { display: flex; gap: 18px; padding: 9px 14px; border-top: 1px solid var(--border); font-size: 12.5px; color: var(--text-muted); background: var(--surface); }
.status span { display: inline-flex; align-items: center; gap: 5px; }
.status .ok { color: var(--success-text); }
.status .warnc { color: var(--warning-text); }

/* palette column */
.sw-row { display: grid; grid-template-columns: repeat(11, 1fr); gap: 2px; }
.sw-row div { height: 26px; border-radius: 3px; }
.sw-lbl { display: grid; grid-template-columns: repeat(11, 1fr); gap: 2px; font-size: 10.5px; color: var(--text-subtle); margin: 2px 0 10px; text-align: center; }
.pal { padding: 12px 16px 14px; }
.pal h3 { font-size: 13.5px; margin: 0 0 6px; font-family: var(--font-body); font-weight: 700; color: var(--text); letter-spacing: 0; }
.states { display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px; margin-bottom: 12px; }
.state { border-radius: var(--r-card); padding: 7px 6px; font-size: 11.5px; font-weight: 600; display: flex; flex-direction: column; gap: 4px; align-items: flex-start; }
.cats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 5px; margin-bottom: 12px; }
.cat { border-radius: var(--r-card); background: var(--c-tint); border-left: 4px solid var(--c-bar); padding: 5px 5px; font-size: 11px; color: var(--c-text); font-weight: 600; }
.cat small { display: block; font-weight: 400; color: var(--text-muted); }
.sizes { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.size { display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px 3px 6px; border-radius: var(--r-chip); font-size: 12px; font-weight: 600; }
.bars { display: inline-flex; gap: 1.5px; align-items: flex-end; height: 11px; }
.bars i { width: 3px; background: currentColor; opacity: 0.28; border-radius: 1px; }
.bars i:nth-child(1) { height: 5px; } .bars i:nth-child(2) { height: 7px; } .bars i:nth-child(3) { height: 9px; } .bars i:nth-child(4) { height: 11px; }
.bars i.f { opacity: 1; }

.painter { display: grid; grid-template-columns: 34px repeat(10, 1fr); gap: 2px; font-size: 10.5px; }
.painter .d { color: var(--text-muted); display: flex; align-items: center; }
.painter .h { text-align: center; color: var(--text-subtle); }
.pc { height: 22px; border-radius: 3px; display: flex; align-items: center; justify-content: center; border: 1px solid var(--border); }
.pc.pr { background: var(--avail-preferred-bg); color: var(--avail-preferred-fg); border-color: transparent; }
.pc.ne { background: var(--avail-neutral-bg); color: var(--avail-neutral-fg); }
.pc.av { background: repeating-linear-gradient(45deg, var(--avail-avoid-bg) 0 4px, var(--avail-avoid-hatch) 4px 5px); color: var(--avail-avoid-fg); border-color: transparent; }
.pc.un { background: repeating-linear-gradient(45deg, var(--avail-unavailable-bg) 0 3px, var(--avail-unavailable-hatch) 3px 4px), var(--avail-unavailable-bg); color: var(--avail-unavailable-fg); border-color: transparent; }
.legend { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px 10px; margin-top: 10px; font-size: 12px; }
.legend div { display: flex; align-items: center; gap: 7px; }
.legend .pc { width: 22px; height: 18px; }

/* lower row */
.lower { display: grid; grid-template-columns: 280px minmax(0, 1fr) 330px; gap: 22px; margin-top: 22px; }
.form { padding: 14px 16px; display: grid; gap: 11px; }
.field label { display: block; font-size: 12.5px; font-weight: 600; margin-bottom: 4px; }
.input { display: flex; align-items: center; justify-content: space-between; padding: 7px 10px; border: 1px solid var(--border-input);
  border-radius: var(--r-input); background: var(--surface); font-size: 13.5px; }
.input.focus { border-color: var(--focus); box-shadow: 0 0 0 3px color-mix(in oklch, var(--focus) 22%, transparent); }
.help { font-size: 12px; color: var(--text-subtle); margin-top: 3px; }
.listbox { margin-top: 4px; border: 1px solid var(--border-strong); border-radius: var(--r-input); background: var(--surface); box-shadow: var(--shadow); padding: 4px; font-size: 13.5px; }
.opt { padding: 6px 8px; border-radius: calc(var(--r-input) - 2px); display: flex; align-items: center; justify-content: space-between; }
.opt.hl { background: var(--primary-tint-strong); color: var(--primary-text); font-weight: 600; }
.opt small { color: var(--text-subtle); }
.btnrow { display: flex; flex-wrap: wrap; gap: 8px; padding: 14px 16px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th { text-align: left; font-weight: 600; color: var(--text-muted); font-size: 12.5px; padding: 8px 10px; border-bottom: 1px solid var(--border-strong); background: var(--surface-2); }
td { padding: 9px 10px; border-bottom: 1px solid var(--border); vertical-align: middle; white-space: nowrap; }
tr.sel td { background: var(--primary-tint); }
.prio { display: inline-flex; align-items: center; gap: 4px; padding: 1px 8px; border-radius: var(--r-chip); font-size: 12px; font-weight: 600; background: var(--accent-tint-strong); color: var(--accent-text); }
.load { width: 56px; margin-right: 4px; height: 6px; border-radius: 3px; background: var(--surface-3); overflow: hidden; display: inline-block; vertical-align: middle; }
.load i { display: block; height: 100%; background: var(--primary); }
.load.warn i { background: var(--warning); }
.thumb { display: inline-grid; grid-template-columns: repeat(10, 4px); gap: 1px; vertical-align: middle; }
.thumb i { width: 4px; height: 4px; border-radius: 1px; background: var(--surface-3); }
.thumb i.p { background: var(--success); } .thumb i.a { background: var(--warning); } .thumb i.u { background: var(--n-700); }
.type { padding: 14px 16px; }
.type .t1 { font-family: var(--font-display); font-weight: var(--display-weight); font-size: 30px; letter-spacing: var(--display-tracking); color: var(--ink); line-height: 1.1; }
.type .t2 { font-family: var(--font-display); font-weight: var(--display-weight); font-size: 20px; letter-spacing: var(--display-tracking); color: var(--ink); margin-top: 6px; }
.type p { margin: 8px 0; max-width: 60ch; }
.nums { font-size: 15px; display: flex; gap: 14px; color: var(--text); }
.codes { font-family: var(--font-dense); font-size: 15px; display: flex; gap: 16px; color: var(--ink); font-weight: 600; }
.tray { padding: 10px 12px; display: grid; gap: 8px; }
.traycard { display: grid; grid-template-columns: 1fr auto; gap: 6px; align-items: center; border: 1px solid var(--border); border-left: 4px solid var(--c-bar); border-radius: var(--r-card); padding: 7px 9px; background: var(--surface); }
.traycard .code { font-weight: 700; color: var(--c-text); }
.traycard .meta { font-size: 12px; color: var(--text-muted); }
"""

EXTRA_CSS = {
    "ledger": """
.page { background-image: linear-gradient(var(--bg), var(--bg)); }
.gh { border-bottom: 3px double var(--rule-strong); background: var(--surface); }
.gh b { font-family: var(--font-display); font-weight: 600; font-size: 13.5px; color: var(--ink); }
.cell { background-image: linear-gradient(to bottom, transparent calc(100% - 1px), var(--rule) calc(100% - 1px)); border-right: 1px solid var(--rule); }
.hall { border-right: 2px solid var(--rule-strong); }
.hall b { font-family: var(--font-display); font-weight: 600; color: var(--ink); }
.panel-h { border-bottom: 3px double var(--rule); }
.side { background: var(--surface); }
.nav.on { background: transparent; color: var(--primary-text); box-shadow: inset 3px 0 0 var(--primary); border-radius: 0; }
.card { border-top-color: transparent; border-right-color: transparent; border-bottom-color: color-mix(in oklch, var(--c-bar) 30%, transparent); }
th { background: var(--surface); border-bottom: 3px double var(--rule-strong); color: var(--ink); }
td { border-bottom: 1px solid var(--rule); }
.day.on { box-shadow: inset 0 -2px 0 var(--primary); border-radius: 0; background: transparent; color: var(--ink); }
.days { background: transparent; gap: 8px; }
.intro { border-bottom: 3px double var(--rule-strong); }
""",
    "sky": """
.panel { border-color: color-mix(in oklch, var(--border) 70%, transparent); box-shadow: var(--shadow); }
.side { background: var(--surface); border-right-color: color-mix(in oklch, var(--border) 70%, transparent); }
.nav { border-radius: 999px; }
.nav.on { background: var(--primary-tint-strong); }
.btn { border-radius: 999px; padding: 8px 16px; }
.days { border-radius: 999px; }
.day { border-radius: 999px; }
.term, .search { border-radius: 999px; }
.gh { background: var(--primary-tint); border-bottom-color: var(--border); }
.gh b { color: var(--primary-text); }
.cell { border-right-color: color-mix(in oklch, var(--border) 60%, transparent); padding: 5px; }
.card { border: none; border-left: none; box-shadow: inset 4px 0 0 var(--c-bar); padding-left: 11px; }
.card.clash { box-shadow: inset 4px 0 0 var(--clash), 0 0 0 1.5px var(--clash); }
.bld { background: transparent; color: var(--primary-text); }
.intro h1 { font-size: 48px; }
.lunch { background: var(--primary-tint); color: var(--primary-text); }
.brk { background: transparent; }
""",
    "signal": """
.intro h1 { font-size: 54px; letter-spacing: 0; }
.side { background: var(--surface); }
.side .brand b { color: var(--ink); }
.nav.on { background: var(--accent); color: var(--accent-fg); }
.gh { position: relative; padding-top: 18px; border-bottom: 2px solid var(--ink); }
.gh:not(.corner)::before { content: ""; position: absolute; left: 0; right: 0; top: 7px; height: 3px; background: var(--ink); }
.gh:not(.corner)::after { content: ""; position: absolute; left: 6px; top: 3px; width: 11px; height: 11px; border-radius: 50%; background: var(--surface); border: 3px solid var(--ink); box-sizing: border-box; }
.gh b { font-family: var(--font-display); font-size: 15px; font-weight: 600; color: var(--ink); }
.card { border: none; border-left: 6px solid var(--c-bar); border-radius: 3px; }
.card.clash { border-left-color: var(--clash); }
.day.on { background: var(--accent); color: var(--accent-fg); box-shadow: none; }
.bld { background: var(--surface); color: var(--ink); border-bottom: 2px solid var(--ink); font-family: var(--font-display); font-size: 14px; }
.hall b { font-family: var(--font-display); font-size: 15px; font-weight: 600; color: var(--ink); }
th { background: var(--surface); border-bottom: 2px solid var(--ink); color: var(--ink); }
tr.sel td { background: var(--accent-tint); }
.chip.on { background: var(--accent-tint-strong); border-color: var(--accent-border); color: var(--accent-fg); }
.opt.hl { background: var(--accent-tint-strong); color: var(--accent-fg); }
.prio { background: var(--primary-tint-strong); color: var(--primary-text); }
.btn { border-radius: 6px; }
.panel-h h2 { font-size: 20px; }
""",
    "clarity": """
.intro h1 { font-size: 56px; letter-spacing: -0.03em; font-weight: 700; }
.panel { border: none; box-shadow: var(--shadow); }
.fontpair { border: none; box-shadow: var(--shadow); }
.side { background: var(--surface-2); border-right: 1px solid var(--border); }
.nav { border-radius: 8px; }
.nav.on { background: var(--surface-3); color: var(--text); font-weight: 600; }
.nav.on svg { color: var(--primary); }
.btn { border-radius: 980px; padding: 8px 16px; font-weight: 500; }
.btn-secondary { background: var(--surface-3); border-color: transparent; }
.btn-danger { background: var(--clash-tint); border-color: transparent; }
.days { background: var(--surface-3); border-radius: 9px; padding: 2px; }
.day { border-radius: 7px; }
.day.on { background: var(--surface); box-shadow: 0 1px 3px oklch(0 0 0 / 0.14), 0 0 0 0.5px oklch(0 0 0 / 0.06); }
.term { border-radius: 10px; border-color: var(--border-strong); }
.search { background: var(--surface-3); border-radius: 10px; color: var(--text-subtle); }
.gh { background: var(--surface); border-bottom: 1px solid var(--border); }
.gh b { font-weight: 600; }
.bld { background: var(--surface); color: var(--text); font-weight: 600; font-size: 13px; }
.card { border: none; border-left: 3px solid var(--c-bar); border-radius: 6px; }
.card.clash { border-left-color: var(--clash); }
.chip { border-radius: 999px; border-color: transparent; background: var(--surface-3); color: var(--text-muted); }
.chip.on { background: var(--primary); color: var(--primary-fg); }
.chip.on .sw { outline: 1.5px solid var(--primary-fg); }
th { background: var(--surface); color: var(--text-subtle); font-weight: 500; }
.panel-h { border-bottom: 1px solid var(--border); }
.panel-h h2 { font-size: 19px; }
.prio { background: var(--accent-tint-strong); color: var(--accent-text); border-radius: 999px; }
.input.focus { box-shadow: 0 0 0 4px color-mix(in oklch, var(--focus) 30%, transparent); }
.listbox { border: none; box-shadow: 0 4px 24px oklch(0 0 0 / 0.14), 0 0 0 0.5px oklch(0 0 0 / 0.1); border-radius: 12px; }
.opt.hl { background: var(--primary); color: var(--primary-fg); }
.btn-focus { outline: none; box-shadow: 0 0 0 4px color-mix(in oklch, var(--focus) 45%, transparent); }
""",
    "material": """
.intro h1 { font-size: 54px; font-weight: 400; letter-spacing: -0.01em; }
.panel, .fontpair { border: none; }
.side { background: var(--bg); border-right: none; }
.app { background: var(--surface); }
.nav { border-radius: 999px; padding: 7px 12px; color: var(--text-muted); }
.nav.on { background: var(--accent-tint-strong); color: var(--pinned-text); font-weight: 600; }
.btn { border-radius: 999px; padding: 9px 18px; font-weight: 500; }
.btn-secondary { background: var(--surface); border-color: var(--border-input); color: var(--primary-text); }
.btn-danger { border-color: var(--border-input); }
.btn-disabled { background: color-mix(in oklch, var(--text) 10%, transparent); border-color: transparent; }
.search { background: var(--surface-3); border-radius: 999px; }
.term { border-radius: 8px; }
.days { background: transparent; gap: 0; padding: 0; border: 1px solid var(--border-input); border-radius: 999px; overflow: hidden; }
.day { border-radius: 0; border-right: 1px solid var(--border-input); padding: 5px 14px; }
.day:last-child { border-right: none; }
.day.on { background: var(--accent-tint-strong); color: var(--pinned-text); box-shadow: none; }
.chip { border-radius: 8px; border-color: var(--border-input); color: var(--text-muted); }
.chip.on { background: var(--accent-tint-strong); border-color: transparent; color: var(--pinned-text); }
.gh { background: var(--surface-2); border-bottom: none; }
.bld { background: var(--surface); color: var(--primary-text); font-weight: 500; }
.card { border: none; border-radius: 8px; box-shadow: inset 4px 0 0 var(--c-bar); padding-left: 11px; }
.card.clash { box-shadow: inset 4px 0 0 var(--clash), 0 0 0 1.5px var(--clash); }
th { background: var(--surface-2); border-bottom: none; }
.panel-h { border-bottom: none; }
.panel-h h2 { font-weight: 500; font-size: 20px; }
.prio { background: var(--primary-tint-strong); color: var(--pinned-text); border-radius: 8px; }
.input { border-radius: 4px; }
.input.focus { border: 2px solid var(--focus); box-shadow: none; padding: 6px 9px; }
.listbox { border: none; box-shadow: var(--shadow); background: var(--surface-2); border-radius: 4px; }
.opt { border-radius: 0; }
.opt.hl { background: var(--surface-3); color: var(--text); }
.status { background: var(--surface-2); }
""",
    "fluent": """
.intro h1 { font-size: 44px; font-weight: 600; }
.panel, .fontpair { border: none; box-shadow: var(--shadow); }
.side { background: var(--surface-2); }
.nav { border-radius: 4px; }
.nav.on { background: var(--surface-3); color: var(--text); font-weight: 600; box-shadow: inset 3px 0 0 var(--primary); }
.nav.on svg { color: var(--primary); }
.btn { border-radius: 4px; padding: 6px 12px; font-weight: 600; }
.btn-secondary { border-color: var(--border-strong); }
.btn-danger { border-color: var(--border-strong); }
.btn-focus { outline: 2px solid var(--text); outline-offset: 1px; }
.days { background: transparent; gap: 4px; padding: 0; }
.day { border-radius: 4px; position: relative; padding: 6px 10px; }
.day.on { background: transparent; box-shadow: none; font-weight: 600; color: var(--text); }
.day.on::after { content: ""; position: absolute; left: 10px; right: 10px; bottom: -2px; height: 3px; border-radius: 2px; background: var(--primary); }
.term { border-radius: 4px; border-color: var(--border-strong); border-bottom-color: var(--text-subtle); }
.search { border-radius: 4px; background: var(--surface); border: 1px solid var(--border-strong); border-bottom-color: var(--text-subtle); }
.input { border-radius: 4px; border-color: var(--border-strong); border-bottom-color: var(--text-subtle); }
.input.focus { box-shadow: inset 0 -2px 0 var(--primary); border-bottom-color: var(--primary); }
.gh { background: var(--surface-2); border-bottom: 1px solid var(--border-strong); }
.bld { background: var(--surface-2); color: var(--text); font-weight: 600; }
.card { border-radius: 4px; }
th { background: var(--surface); font-weight: 600; color: var(--text); border-bottom: 1px solid var(--border-strong); }
.chip { border-radius: 4px; }
.chip.on { background: var(--primary-tint-strong); border-color: var(--primary-border); color: var(--primary-text); }
.prio { border-radius: 4px; background: var(--primary-tint); color: var(--primary-text); }
.panel-h h2 { font-size: 16px; font-weight: 600; }
.listbox { border-radius: 4px; border: none; box-shadow: 0 0 2px oklch(0 0 0 / 0.12), 0 8px 16px oklch(0 0 0 / 0.14); }
.opt { border-radius: 4px; }
.opt.hl { background: var(--surface-3); color: var(--text); font-weight: 600; }
""",
}



def swatches(scale: dict) -> str:
    cells = "".join(f'<div style="background:{scale[s].css()}"></div>' for s in STEPS)
    labels = "".join(f"<span>{s}</span>" for s in STEPS)
    return f'<div class="sw-row">{cells}</div><div class="sw-lbl">{labels}</div>'


def prog(i: int) -> str:
    return f"--c-bar: var(--cat-{i}); --c-tint: var(--cat-{i}-tint); --c-text: var(--cat-{i}-text);"


def card(p: int, code: str, tag: str, name: str, who: str, icons: str = "", cls: str = "") -> str:
    return (
        f'<div class="card {cls}" style="{prog(p)}"><div class="top"><span class="code">{code}</span>'
        f'<span class="tag">{tag}</span><span class="icons">{icons}</span></div>'
        f'<div class="name">{name}</div><div class="who">{who}</div></div>'
    )


def bars(n: int) -> str:
    return '<span class="bars">' + "".join(f'<i class="{"f" if k < n else ""}"></i>' for k in range(4)) + "</span>"


def size_badge(key: str, label: str, n: int) -> str:
    return (
        f'<span class="size" style="background: var(--size-{key}-bg); color: var(--size-{key}-fg)">'
        f"{bars(n)}{label}</span>"
    )


def hall_cell(name: str, seats: int, key: str, label: str, n: int) -> str:
    return (
        f'<div class="hall"><div class="top"><b>{name}</b><span>{seats} seats</span></div>'
        f"{size_badge(key, label, n)}</div>"
    )


PAINTER = [
    "pppnnnnnaa",
    "nnnnnnnnau",
    "pppnnnnuuu",
    "nnnnnnnnaa",
    "uuuuunnnnn",
]


def painter() -> str:
    cls = {"p": "pr", "n": "ne", "a": "av", "u": "un"}
    ic = {"p": icon("heart", 11), "n": "", "a": icon("warn", 11), "u": icon("x", 11)}
    out = ['<div class="painter"><span></span>']
    out += [f'<span class="h">P{k}</span>' for k in range(1, 11)]
    for day, row in zip(("Mon", "Tue", "Wed", "Thu", "Fri"), PAINTER, strict=True):
        out.append(f'<span class="d">{day}</span>')
        out += [f'<span class="pc {cls[c]}">{ic[c]}</span>' for c in row]
    out.append("</div>")
    return "".join(out)


def thumb(pattern: list[str]) -> str:
    m = {"p": "p", "n": "", "a": "a", "u": "u"}
    return '<span class="thumb">' + "".join(f'<i class="{m[c]}"></i>' for row in pattern for c in row) + "</span>"


def body(d: Direction) -> str:
    lock = icon("lock", 13, "ic-lock")
    pin = icon("pin", 13, "ic-pin")
    link = icon("link", 13, "ic-link")
    warn = icon("warn", 13, "ic-warn")
    clash = icon("clash", 13, "ic-clash")
    nav = [
        ("house", "Home", False),
        ("table", "Timetable", True),
        ("users", "Who teaches what", False),
        ("cap", "Classes & students", False),
        ("user", "Teachers", False),
        ("building", "Halls", False),
        ("book", "Courses", False),
        ("layers", "Rules & preferences", False),
        ("filedown", "Import / Export", False),
        ("settings", "Settings", False),
    ]
    nav_html = "".join(
        f'<div class="nav {"on" if on else ""}">{icon(i, 15)}{label}</div>' for i, label, on in nav
    )
    periods = [
        ("P1", "8:25–9:20"),
        ("P2", "9:20–10:15"),
        None,
        ("P3", "10:25–11:20"),
        ("P4", "11:20–12:15"),
        "lunch",
        ("P5", "12:45–13:40"),
        ("P6", "13:40–14:35"),
    ]
    head = ['<div class="gh corner"><span>Hall</span></div>']
    for p in periods:
        if p is None:
            head.append('<div class="brk"></div>')
        elif p == "lunch":
            head.append('<div class="lunch lunch-h">Lunch</div>')
        else:
            head.append(f'<div class="gh"><b>{p[0]}</b><span>{p[1]}</span></div>')

    def c(content: str = "", cls: str = "") -> str:
        return f'<div class="cell {cls}">{content}</div>'

    def row(hall: str, left: list[str], right: list[str]) -> str:
        """left = cells for P1-P2, then P3-P4 (break inserted); right = P5-P6."""
        return hall + left[0] + '<div class="brk"></div>' + left[1] + '<div class="lunch"></div>' + right[0]

    def building(name: str) -> str:
        return (
            f'<div class="bld" style="grid-column: 1 / 7">{icon("building", 13)}{name}</div>'
            '<div class="lunch"></div><div class="bld" style="grid-column: 8 / 10"></div>'
        )

    def drop(kind: str, ic: str, text: str) -> str:
        return c(f'<div class="drop-label">{icon(ic, 13)}{text}</div>', f"drop-{kind}")

    rows = [
        building("Main building"),
        row(
            hall_cell("Hall 1", 60, "medium", "Medium", 2),
            [
                c(card(2, "DC 3.4", "L", "Demo Analytics", "Dr D017, MBA-BA III", lock), "span2"),
                c(card(4, "DC 1.2", "L", "Demo Accounts", "Dr D042, M.Com I A")) + c(),
            ],
            [c(card(2, "DC 3.6", "P G1", "Demo Analytics Lab", "Dr D017, BA III G1", link), "span2")],
        ),
        row(
            hall_cell("Hall 2", 120, "mediumhigh", "Medium-High", 3),
            [
                c(card(4, "EL F3", "L G1", "Demo Elective F3", "Dr D051, M.Com III", pin)) + c(),
                c(card(4, "DC 3.1", "L", "Demo Taxation", "Dr D008, M.Com III A+B", warn), "span2"),
            ],
            [c() + c(card(6, "RM 1", "L", "Demo Research Methods", "Prof D003, Ph.D."))],
        ),
        row(
            hall_cell("Hall 3", 150, "max", "Max", 4),
            [
                c() + c(card(1, "DC 1.5", "L", "Demo Trade", "Dr D017, MBA-IB I", clash, "clash")),
                drop("ok", "check", "Fits here") + drop("warn", "warn", "Teacher prefers not"),
            ],
            [c(card(5, "DC 1.3", "L", "Demo Economics", "Dr D066, M.Com 1Y")) + drop("clash", "clash", "Students busy")],
        ),
        row(
            hall_cell("Hall 4", 36, "small", "Small", 1),
            [
                c() + c(),
                c(card(4, "DC 3.1", "T 3", "Demo Taxation tutorial", "Tutor D093, 4 combos"), "span2"),
            ],
            [c(card(3, "DC 3.2", "L", "Demo People Analytics", "Dr D024, MBA-HR III", "", "lift")) + c()],
        ),
        building("Annexe"),
        row(
            hall_cell("Room A1", 45, "medium", "Medium", 2),
            [
                c(card(3, "DC 3.7", "L", "Demo Labour Law", "Dr D031, MBA-HR III"), "span2"),
                c() + c(card(1, "DC 1.8", "T", "Demo Trade tutorial", "Tutor D101, MBA-IB I")),
            ],
            [c("", "unav") + c("", "unav")],
        ),
    ]
    grid = '<div class="grid">' + "".join(head) + "".join(rows) + "</div>"

    states = "".join(
        f'<div class="state" style="background: var(--{k}-tint); color: var(--{k}-text)">'
        f'<span style="color: var(--{k})">{icon(ic, 15)}</span>{label}</div>'
        for k, ic, label in (
            ("clash", "clash", "Clash"),
            ("warning", "warn", "Warning"),
            ("success", "check", "OK"),
            ("locked", "lock", "Locked"),
            ("pinned", "pin", "Pinned"),
        )
    )
    progs = ["MBA-IB", "MBA-BA", "MBA-HR", "M.Com 2Y", "M.Com 1Y", "Ph.D."]
    cats = "".join(
        f'<div class="cat" style="{prog(i)}">{progs[i - 1] if i <= 6 else c["name"]}'
        f'<small>{c["name"]}</small></div>'
        for i, c in enumerate(d.categorical, 1)
    )
    sizes = (
        size_badge("small", "Small", 1)
        + size_badge("medium", "Medium", 2)
        + size_badge("mediumhigh", "Medium-High", 3)
        + size_badge("max", "Max", 4)
    )
    legend = (
        '<div class="legend">'
        f'<div><span class="pc pr">{icon("heart", 11)}</span>1 Preferred</div>'
        '<div><span class="pc ne"></span>2 Neutral</div>'
        f'<div><span class="pc av">{icon("warn", 11)}</span>3 Avoid</div>'
        f'<div><span class="pc un">{icon("x", 11)}</span>4 Unavailable</div>'
        "</div>"
    )
    f = d.fonts

    def family(css: str) -> str:
        return css.strip("'")

    return f"""
<div class="page">
  <section class="intro">
    <div>
      <h1>{d.name}</h1>
      <p class="concept">{d.concept}</p>
      <p class="story">{d.story}</p>
    </div>
    <div class="fontpair">
      <div class="wordmark"><b>Saarini</b><span>सारिणी</span></div>
      <dl>
        <dt>Titles</dt><dd style="font-family: var(--font-display); font-weight: var(--display-weight)">{family(f.display)}</dd>
        <dt>Text</dt><dd>{family(f.body)}</dd>
        <dt>Dense cells</dt><dd style="font-family: var(--font-dense)">{family(f.dense)}</dd>
        <dt>Devanagari</dt><dd>{family(f.deva)}</dd>
      </dl>
    </div>
  </section>

  <div class="layout">
    <div class="panel app">
      <aside class="side">
        <div class="brand"><b>Saarini</b><span>सारिणी</span></div>
        {nav_html}
      </aside>
      <div class="main">
        <div class="topbar">
          <span class="term">{icon("layers", 14)}July–December 2026 (Odd){icon("chevron", 14)}</span>
          <span class="search">{icon("search", 14)}Search<span style="margin-left:auto" class="kbd">Ctrl K</span></span>
          <span class="btn btn-secondary">{icon("filedown", 15)}Export</span>
          <span class="btn btn-primary">{icon("wand", 15)}Generate</span>
        </div>
        <div class="wstrip">
          <span class="days"><span class="day on">Mon</span><span class="day">Tue</span><span class="day">Wed</span><span class="day">Thu</span><span class="day">Fri</span></span>
          <span style="width:12px"></span>
          <span class="chip on"><span class="sw" style="background: var(--cat-1)"></span>All programmes</span>
          <span class="chip"><span class="sw" style="background: var(--cat-2)"></span>MBA</span>
          <span class="chip"><span class="sw" style="background: var(--cat-4)"></span>M.Com</span>
          <span class="chip"><span class="sw" style="background: var(--cat-6)"></span>Ph.D.</span>
        </div>
        {grid}
        <div class="status">
          <span class="ok">{icon("check", 13)}612 placed</span>
          <span>3 unplaced</span>
          <span style="color: var(--clash-text)">{icon("clash", 13)}1 clash</span>
          <span class="warnc">{icon("warn", 13)}14 warnings</span>
          <span style="margin-left:auto">Saved</span>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-h"><h2>Palette</h2><span class="subtle">OKLCH, checked for WCAG AA</span></div>
      <div class="pal">
        <h3>Neutral</h3>{swatches(d.scales["neutral"])}
        <h3>Primary</h3>{swatches(d.scales["primary"])}
        <h3>Accent</h3>{swatches(d.scales["accent"])}
        <h3>States</h3><div class="states">{states}</div>
        <h3>Programmes and courses</h3><div class="cats">{cats}</div>
        <h3>Hall sizes</h3><div class="sizes">{sizes}</div>
        <h3>Availability painter</h3>{painter()}{legend}
      </div>
    </div>
  </div>

  <div class="lower">
    <div class="panel">
      <div class="panel-h"><h2>Add a teacher</h2></div>
      <div class="form">
        <div class="field"><label>Full name</label><div class="input focus">Dr Demo Teacher 118</div></div>
        <div class="field"><label>Designation</label>
          <div class="input"><span>Guest Faculty</span>{icon("chevron", 15)}</div>
          <div class="listbox">
            <div class="opt">Professor <small>Highest priority</small></div>
            <div class="opt">Associate Professor <small>High</small></div>
            <div class="opt">Assistant Professor <small>Normal</small></div>
            <div class="opt hl">Guest Faculty {icon("check", 14)}</div>
            <div class="opt">Tutor / Research Scholar</div>
          </div>
        </div>
        <div class="field"><label>Most periods in a week</label><div class="input">16</div>
          <div class="help">Going over this only shows a warning.</div></div>
      </div>
    </div>
    <div style="display:grid; gap:24px; align-content:start">
      <div class="panel">
        <div class="panel-h"><h2>Teachers</h2><span class="btn btn-ghost">{icon("plus", 15)}Add teacher</span></div>
        <table>
          <tr><th>Name</th><th>Designation</th><th>Priority</th><th>Load</th><th>Availability</th></tr>
          <tr class="sel"><td><b>Dr Demo 017</b></td><td>Associate Professor</td><td><span class="prio">High</span></td>
            <td><span class="load"><i style="width:88%"></i></span> 14 of 16</td><td>{thumb(PAINTER)}</td></tr>
          <tr><td><b>Dr Demo 042</b></td><td>Guest Faculty</td><td><span class="prio" style="background:var(--surface-2);color:var(--text-muted)">Normal</span></td>
            <td><span class="load warn"><i style="width:100%"></i></span> 9 of 8</td><td>{thumb(["uuuuunnnnn", "nnnnnnnnnn", "uuuuuuuuuu", "nnnnnnnnnn", "uuuuuuuuuu"])}</td></tr>
        </table>
      </div>
      <div class="panel">
        <div class="btnrow">
          <span class="btn btn-primary">{icon("wand", 15)}Generate timetable</span>
          <span class="btn btn-secondary">{icon("filedown", 15)}Export</span>
          <span class="btn btn-ghost">Cancel</span>
          <span class="btn btn-danger">Delete hall</span>
          <span class="btn btn-disabled">Publish</span>
          <span class="btn btn-secondary btn-focus">Focused</span>
        </div>
      </div>
    </div>
    <div style="display:grid; gap:24px; align-content:start">
      <div class="panel type">
        <div class="t1">Who teaches what</div>
        <div class="t2">M.Com Sem III, Section B</div>
        <p>Covers 17 combinations and 124 students (estimated) in Sections A and B. 3 periods a week, as 2+1.</p>
        <div class="nums"><span>08:25</span><span>09:20</span><span>10:15</span><span>10:25</span><span>11:20</span></div>
        <div class="codes" style="margin-top:6px"><span>BF3F5I5</span><span>CF3F5I5</span><span>AFM</span><span>Il1 O0</span></div>
      </div>
      <div class="panel">
        <div class="panel-h"><h2>Unplaced</h2><span class="subtle">3 sessions</span></div>
        <div class="tray">
          <div class="traycard" style="{prog(4)}"><div><span class="code">DC 3.9</span> Demo Audit, L(2)<div class="meta">2 possible slots left</div></div><span class="btn btn-secondary">Auto-place</span></div>
          <div class="traycard" style="{prog(2)}"><div><span class="code">DC 3.5</span> Demo Marketing, L(1)<div class="meta">6 possible slots left</div></div><span class="btn btn-secondary">Auto-place</span></div>
        </div>
      </div>
    </div>
  </div>
</div>
"""


def page(d: Direction) -> str:
    return f"""<!doctype html>
<html lang="en-IN"><head><meta charset="utf-8">
<meta name="viewport" content="width=1366">
<title>Saarini style tile: {d.name}</title>
<style>
{d.fonts.face_css}
{root_css(d)}
{BASE_CSS}
{EXTRA_CSS[d.id]}
</style></head>
<body>{body(d)}</body></html>
"""


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for d in DIRECTIONS:
        (OUT / f"{d.id}.html").write_text(page(d), encoding="utf-8")
        print("wrote", OUT / f"{d.id}.html")


if __name__ == "__main__":
    main()
