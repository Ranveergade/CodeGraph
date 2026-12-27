# CodeGraph UI Redesign Audit (v2)

Audit date: 2026-12-27
Scope: landing identity, separate workspace pages, graph workspace stability,
right-side node details panel redesign, responsive/overflow and accessibility.

Status key: **PASS** = verified by automated browser/Django check; **PASS (code)**
= verified by code inspection/marker tests where a direct browser assertion was
not practical.

## 1. Global Visual System and Landing

| Check | Status | Evidence |
| --- | --- | --- |
| Landing remains source of truth; zigzag `#features`, animations, mobile stack, reduced motion, no-JS preserved | PASS | `verify-run.log` landing checks (7 feature stories, alternating zigzag, overflow sweep, reduced-motion, no-JS screenshots) |
| Existing v2 palette only; no new colour system | PASS (code) | `tokens.css` palette; `graph.css` uses `--cg-*` tokens + `#FCFCFB` near-white; test `test_detail_panel_redesign_markers_keep_light_editor` guards viewer stays light |
| Shared typography, radii, spacing, dividers, restrained shadows | PASS (code + visual) | `components.css` / `graph.css`; screenshots `graph-node-detail-redesigned-1440.png`, `analysis-1440.png`, `home-1440.png` |
| No horizontal overflow at 1440/1280/1024/768/430/390/375/320 | PASS | 4 pages × 8 widths = 32 sweep checks all pass in `verify-run.log` |

## 2. Route / Content Contracts

| Check | Status | Evidence |
| --- | --- | --- |
| Separate Home, Analysis, History routes with sidebar nav Home/Analysis/History + account/Logout | PASS | Django tests + `verify-run.log` global nav checks |
| Sidebar 256px/76px collapse, `cg.appSidebarCollapsed`, Escape/keyboard, 900px breakpoint | PASS | `verify-run.log` sidebar collapse/Escape checks; `sidebar.js` |
| Mobile sidebar drawer opens within viewport, closes on Escape, restores focus | PASS | `verify-run.log` final checks after focus fix |
| Analysis has exactly two methods: GitHub URL and ZIP upload (drag/drop, browse, filename/size, validation, loading/error) | PASS | Django tests + `verify-run.log` upload/ZIP validation checks; no sample UI |
| History only real scan rows (search/filter/view/delete confirm/empty) | PASS | Django tests + `verify-run.log`; no import forms/cards |
| Graph/backend contracts unchanged (IDs, graph JSON, scanner/AST/models/migrations/auth/API) | PASS (code) | Only templates/CSS/JS/test markers changed in redesign files; scanner/backend files untouched |
| Every visible control works; no mock data; notes browser-local labelled | PASS | `verify-run.log` controls/context menu/notes/toasts; notes caption text checked verbatim |

## 3. Graph Workspace

| Check | Status | Evidence |
| --- | --- | --- |
| Graph centered and large in canvas | PASS | `verify-run.log` auto-fit; `graph_probe.mjs`: 89% zoom, fillW 0.913, fillH 0.872, centerDx -1, centerDy +2 |
| Graph stops rotating/drifting after ~5s | PASS | `verify-run.log` identical signature/bbox/zoom at 0s vs 5s; `graph_probe.mjs` identical 0.4s–8s |
| Desktop keeps graph as primary column; details not widened | PASS | Grid `252px minmax(0,1fr) 342px`; detail probe canvas 493px and panel 342px; graph expands to 847px when details collapse |
| Filters offcanvas below 1180px, focus trap/close/backdrop restore focus | PASS | `verify-run.log` 1024 drawer checks + Escape/backdrop focus toggle checks |
| Fit/zoom/export/reset/highlight/search/type/edge filters | PASS | `verify-run.log` |
| Reduced motion respected | PASS | `verify-run.log`; `graph.css` disables detail enter animation/transitions under `prefers-reduced-motion: reduce` |

## 4. Right-Side Node Details Panel

### A. Visual consistency

| Check | Status | Evidence |
| --- | --- | --- |
| Same product language as graph canvas, left filters and app shell | PASS (visual + code) | `graph-node-detail-redesigned-1440.png`, `graph-details-collapsed-1440.png`; panel uses white/paper surfaces, `#DEDEDA` hairlines, existing badge/button tokens |
| No excessive card nesting / unnecessary borders; compact hierarchy | PASS (visual) | Stats as hairline grid, sections separated by single dividers, light code card, paper notes strip |
| Existing palette/accent usage only (orange/blue/violet/green semantic cues, muted `#666661`) | PASS (visual + code) | Type badge, relationship dots, syntax tokens use existing ink variants; selected line uses `--cg-accent-soft` + `--cg-accent` |
| Panel not darkened overall | PASS | Editor surface computed `rgb(252, 252, 251)`, viewer background `#FCFCFB`, panel white; no dark card left from draft |

### B. Node information header

| Check | Status | Evidence |
| --- | --- | --- |
| Type badge, prominent wrapping node name, file path, source line, close/collapse action | PASS | Detail probe layout/header; screenshots desktop/tablet/mobile |
| Semantic node-type colours | PASS | `buildTypeBadge` inline `--node-color` + dot; badge left accent border |
| Long names/paths wrap gracefully; accessible | PASS (visual + code) | `overflow-wrap: anywhere`; 768/390 screenshots; title focus target |
| Placeholder/empty inspector state matches redesign | PASS | `detail-empty-eyebrow` "Node inspector", copy + legend; `verify-run.log` Reset returns `.detail-empty` |

### C. Node statistics

| Check | Status | Evidence |
| --- | --- | --- |
| Incoming count, outgoing count, node type, source line, node ID/other metadata | PASS | `verify-run.log` meta count 5 (`INCOMING 2 references`, `OUTGOING 0 references`, `TYPE view`, `SOURCE LINE Line 7`, `NODE ID func:views.py:book_list`); probe metaItems 5 |
| Compact groups, not large cards | PASS (visual) | Two-column hairline `.detail-meta` band with full-width Node ID row |

### D. Source code viewer

| Check | Status | Evidence |
| --- | --- | --- |
| Professional light code-editor presentation | PASS | Computed viewer bg `rgb(252,252,251)`, radius 8px; screenshots |
| Monospace typography, readable spacing, line-number gutter, selected-line highlight | PASS | Computed font mono; `.line-code` 10.5px, line-height 1.9; `.line-no` gutter; selected line `#FFF1EA` tint + orange inset bar; test + probe |
| Continuous code presentation, never individually bordered code chips | PASS | Caught `.app-content code` specificity leak and fixed with `.code-viewer .line-code` overrides; probe verified code size 10.5px, border 0px, padding-left 12px, transparent bg, block display |
| File breadcrumb and line mapping preserved | PASS | `.code-breadcrumb` from `node.file`; `Starts at line N`; existing `highlightPythonLine()`/line numbering preserved; verify checks selected line no 7 and AST caption |
| Syntax highlighting consistent with palette | PASS (visual + code) | `.tok-keyword/decorator`, `.tok-string`, `.tok-comment`, `.tok-number`, `.tok-function` mapped to ink tokens; existing tokenizer not replaced |
| Horizontal overflow contained without breaking panel/page | PASS | Long-line probe: code scroll `scrollWidth 349 / clientWidth 296`, panel `330/330`, page `1425/1440`, `scrollLeft` moved to 53/120 while page `scrollTop` stayed 0 |
| Empty/unavailable state | PASS (visual + probe) | File-node drawer shows in-card `.code-empty` with explanation; existing code caption wording retained |

### E. Relationship exploration

| Check | Status | Evidence |
| --- | --- | --- |
| Related node name + relationship type + related file path | PASS | Probe `relPaths: ["views.py","urls.py"]`, `relLabels: ["views.py","/books/"]`, `relTypes: ["contains","url"]`; missing paths show `File path not stored`; test marker |
| Clickable navigation selects graph node and updates panel | PASS | `verify-run.log` relationship navigation; probe: clicking related node updates title to target label, focuses new title, resets panel scroll, panel width stays contained |
| No invented data; empty/truncated states clear | PASS (code + visual) | Data derived from `node.incoming/outgoing` and `nodesById`; missing targets render `.rel-empty`; 60-row cap notice |
| Preserves `[aria-label="Incoming references"] [data-goto]`, `.rel-list`, `.rel-label` matching node title | PASS | `verify-run.log` relationship checks; `.rel-list` count/`data-goto` preserved |

### F. Scrolling and panel behaviour

| Check | Status | Evidence |
| --- | --- | --- |
| One primary vertical panel scrollbar; no unnecessary nested scroll | PASS | Probe `overflowY auto`, `overflowX hidden`, `nestedVerticalScrollers: []`; `.code-scroll` `overflow-y: hidden`, `max-height: none`; `.rel-list` no overflow |
| Node identity header visible while scrolling | PASS | Probe sticky: `position: sticky`, top delta +1px after `scrollTop 260`; scrolled screenshot |
| Code viewer independently scrollable only when necessary | PASS | Horizontal only on overflow; computed `overflow-x auto`, `overflow-y hidden`; no max-height cap causing nested vertical scroll |
| Code scrolling does not scroll page unexpectedly | PASS | Probe `pageScrollTop 0` while code `scrollLeft` changed; `overscroll-behavior-x: contain` |
| Avoid clipping code/metadata; usable at smaller widths | PASS | Panel `scrollWidth <= clientWidth` at 1440/768/390; drawer padding/gutter adjustments; responsive sweep 0 overflow |

### G. Panel interaction

| Check | Status | Evidence |
| --- | --- | --- |
| Smooth content update on node selection; graph/code sync; no full reload | PASS | `renderDetail` updates innerHTML in place, resets scroll, refreshes graph selection via vis-network; `.detail-enter` animation; reduce-motion disables |
| Clear loading/empty/unavailable state | PASS | Graph status/network status existing; `.detail-empty`, `.code-empty`, `.rel-empty`, `.notes-empty` styled; Reset restores placeholder |
| Every visible button works | PASS | Details toggle, close, relationship rows, note add/edit/delete/cancel/confirm, backdrop all exercised in probe/verify |
| Keyboard accessibility and focus behaviour | PASS | Native buttons/forms; title `tabindex="-1"` focus target; mobile drawer focuses title on node open, closes on Escape and restores focus to toggle; desktop close restores focus to toggle; code scroll region focusable (`tabindex="0" role="region"` + focus-visible outline) |
| Desktop collapse/reopen | PASS | Probe: close -> `detail-hidden`, panel display none, canvas 493→847px, focus on Details toggle; toolbar toggle reopens at 342px with selected node preserved; clicking a node on widened canvas also reopens |

### H. Responsive behaviour

| Check | Status | Evidence |
| --- | --- | --- |
| Desktop three-column balance; graph primary; details readable | PASS | 1440 grid `252px 495px 342px`; detail probe; screenshot |
| Tablet adapt width, avoid squeezing graph | PASS | ≤1179 filters offcanvas, 320px panel; ≤900 292px; ≤820 detail becomes closed slide-over with full-width graph (768px probe: canvas wrap 716px, panel hidden/offscreen) |
| Mobile drawer/slide-over, not permanently obstructing graph | PASS | 768 & 390 probes: drawer opens on node selection within viewport (390: left 16/right 375/width 359 ≤ 92vw), dim backdrop covers viewport, closes via Escape/backdrop/toggle, no page overflow; screenshots `graph-details-drawer-768.png`, `graph-details-drawer-390.png` |
| Reduced motion disables detail animations/transitions | PASS (code + CSS test) | `@media (prefers-reduced-motion: reduce)` in `graph.css`, marker test |

## 5. Automated Test Summary

- JS syntax: `node --check` passed for all modified static JS files.
- Django system check: `manage.py check` — no issues.
- `analyzer.tests.test_ui_redesign`: 22/22 OK after adding detail panel marker test.
- Full Django suite: `manage.py test -v 1` — **Ran 229 tests ... OK** after
  the marker assertion fix.
- Full browser harness: 161/161 checks, 0 failures, 0 page issues.
- Detail panel probe: 20/20 checks, 0 console errors.

## 6. Residual Risks / Follow-ups

- Headless Chromium verification covers layout and interaction, not subjective
  cross-browser pixel parity; manual spot-check in Firefox/Edge is advisable
  before release.
- Notes are intentionally browser-local only; clearing site storage removes
  them. This is documented in the UI and unchanged from the prior phase.
- The 60-row relationship cap is a presentation safeguard; if larger lists are
  needed later, add an explicit "show all" affordance rather than nested
  scrolling.
- No functional regressions were found; prior unrelated working-tree changes
  were preserved untouched.
