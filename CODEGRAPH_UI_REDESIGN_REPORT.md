# CodeGraph UI Redesign Report (v2)

## 1. Objective

Redesign the CodeGraph web application to match the approved landing visual
identity across every screen while keeping all real scanner, graph, scanner
contracts, auth and data behaviour intact:

- Public landing page stays the source of truth: zigzag `#features`, reveal
  animations, mobile stack, reduced-motion support and no-JS fallback preserved.
- Authenticated workspace uses the same monochrome-first token system
  (`#090909` / `#151515`, `#FFFFFF`, `#F7F7F5`, `#DEDEDA`, `#FF6B35`,
  `#4C8DFF`, `#9270F5`, `#35A875`, muted `#666661`).
- Separate Home (`/analyzer/index/`), Analysis (`/analyzer/analysis/`) and
  History (`/analyzer/history/`) pages.
- Graph workspace keeps all real node/edge data and existing IDs/contracts, and
  remains centered, large and motionless after layout settles.
- Right-side node details panel redesigned as a native part of the graph
  workspace, with a light code editor matched to the existing palette.

## 2. Delivered Pages and Shell

| Area | Route | Summary |
| --- | --- | --- |
| Landing | `/` | Preserved approved landing narrative, zigzag feature stories, animations, mobile stack, reduced-motion and no-JS fallback |
| Login / Register | `/login/`, `/register/` | Shared auth shell, password show/hide toggle, password-match check, inline errors, loading state |
| Home | `/analyzer/index/` | Personalized workspace overview with real scan stats, recent scans, empty state, and no import forms |
| Analysis | `/analyzer/analysis/` | Exactly two import methods: public GitHub repository URL and ZIP upload with drag/drop, file validation, size limit and loading/error states |
| History | `/analyzer/history/` | Real scans only: search, findings filter, view, delete confirmation, empty state; no import cards |
| Graph workspace | `/analyzer/graph/<scan_id>/` | Left filters/drawer, centered primary graph canvas, right node inspector/details panel, toolbar, context menu, PNG export, browser-local notes |

Shared app shell (`analyzer/templates/analyzer/app_base.html`,
`partials/_sidebar.html`, `static/analyzer/js/sidebar.js`):

- Sidebar 256px expanded / 76px collapsed desktop, `cg.appSidebarCollapsed`
  persistence, Escape/keyboard support, focus restoration.
- Offcanvas sidebar below the 900px breakpoint; mobile drawer opens within the
  viewport and closes on Escape, restoring focus to its trigger.
- Shared styles in `tokens.css`, `components.css`, `app-shell.css`, `auth.css`,
  `landing.css` and `graph.css`; no React, GSAP, Three.js or new dependencies.

## 3. Graph Workspace Stability and Centering

The graph used to drift/rotate for several seconds after load. Root causes and
fixes:

- Added the missing base `.graph-filters-backdrop { display: none; }` rule so the
  backdrop button no longer consumed a grid track on desktop.
- Replaced invalid `fit({ minZoomLevel, maxZoomLevel })` usage with supported
  vis-network options and deterministic vertical layout shaping
  (`shapeLayoutForCanvas()`), so the isotropic force layout fills the tall
  desktop canvas while keeping labels legible.
- Froze physics on stabilization and via a 3500ms safety net:
  `network.stopSimulation()` + `network.setOptions({ physics: false })`.
- Added `fitView()` / `scheduleRefit()` triggered on viewport resize,
  `ResizeObserver` on the canvas container and panel transitions/selection, so
  the graph stays centered and large.
- Verified with `graph_probe.mjs`: identical canvas pixel signature from
  0.4s through 8s, zoom 89%, fill width `0.913`, fill height `0.872`, center
  offset `(-1, +2)` px on a 493×748 canvas at 1440px.

Focus-restoration fixes verified in the full browser run:

- Filters offcanvas drawer returns focus to `[data-graph-filters-toggle]` on
  Escape and backdrop click even when opened with synthetic `.click()`.
- Mobile app sidebar drawer returns focus to `[data-drawer-open]` after Escape.

## 4. Right-Side Node Details Panel Redesign

### Layout and visual consistency

- Desktop column width stays **342px** (existing
  `252px minmax(0,1fr) 342px` grid; existing `320px` at ≤1179px and `292px` at
  ≤900px). The panel was **not widened at the graph's expense**.
- Surface/border/radius/typography tokens match the panel's neighbours: white
  card, `#F7F7F5` paper stats/notes strips, `#DEDEDA` hairlines, subtle shadow,
  dark ink text, accent used only for state/selection/type cues.
- Toolbar gained a `Details` toggle (`#btn-detail-toggle[data-detail-toggle]`,
  `aria-controls="detail-panel"`, synced `aria-expanded`).
- A close button in the node header (`[data-detail-close]`) collapses the panel
  on desktop; the graph expands into the freed space and focus returns to the
  Details toggle. Selecting a node again reopens the panel with the new node.

### Node identity header

- Sticky `<header class="detail-top">` remains visible while the panel scrolls.
- Header contains a semantic node-type badge (inline `--node-color` accent and
  coloured dot), dead-code and circular-import badges, node title (wraps with
  `overflow-wrap: anywhere`, `tabindex="-1"` for focus), file path with icon
  and compact `Line N` chip, plus the close button.
- Long paths and titles wrap gracefully; no fixed-width clipping.

### Compact statistics

- `<dl class="detail-meta">` uses a two-column hairline grid: incoming count,
  outgoing count, node type, source line, then a full-width monospace Node ID.
- Values are compact type groups, not nested cards; labels use mono uppercase
  captions for hierarchy.

### Source code viewer (light palette preserved)

- The first draft used a dark editor card; per user instruction this was
  reverted so the viewer stays on the overall light combination:
  `#FCFCFB` editor surface, `--cg-paper` caption bar, `--cg-border` hairlines,
  paper/orange selection highlight, existing monospace stack and ink-derived
  token colours (`--cg-violet-ink`, `--cg-green-ink`, `--cg-orange-ink`,
  `--cg-blue-ink`, `--cg-grey-600`).
- File breadcrumb rendered from the stored `node.file` path; `Starts at line N`
  caption; line-number gutter with tabular numerals; continuous code rows using
  the existing `highlightPythonLine()` tokenizer and line mapping.
- Fixed a specificity collision where `.app-content code` (`0.88em` font,
  padding, border, radius, grey background) leaked onto each
  `<code class="line-code">` row. Scoped overrides under `.code-viewer .line-code`
  and `.code-viewer .code-empty code` make code render as continuous editor text
  at 10.5px with 0 border and transparent background.
- Horizontal overflow is contained inside `.code-scroll`
  (`overflow-x: auto; overflow-y: hidden; max-height: none; overscroll-behavior-x: contain`),
  so long source lines scroll horizontally without widening the panel or page.
- Unavailable snippets show the existing `.code-empty` state inside the same
  editor card (e.g., file nodes with structural-only references), with the
  existing partial-AST caption preserved.

### Relationship exploration

- Incoming and outgoing sections list real relations only: related node label,
  relation type pill (semantic `.rel-type--*` colours), derived file path
  (`targetNode.file[:lineno]` or `File path not stored`), and a chevron.
- Rows remain native `<button type="button" data-goto="...">` inside
  `.rel-list`; clicking runs `navigateToNode(id, true)`, selects/focuses the node
  in vis-network, ensures its type filter is enabled, updates the panel,
  scrolls it to top and focuses the new title.
- Missing target nodes and >60-row truncation render non-interactive
  `.rel-empty` notices instead of broken links. No relationship data is
  invented; no nested scroll area is used.

### Scrolling model

- `.graph-detail` is the single primary vertical scroller
  (`overflow-y: auto; overflow-x: hidden; overscroll-behavior-y: contain`).
- Removed nested vertical scrolling from the code viewer and relationship list;
  detail probe confirmed zero vertically scrollable descendants inside the panel.
- Sticky identity header stays pinned at the panel top while content scrolls.
- Horizontal code scrolling leaves the panel/page scroll position untouched.

### Notes section

- Retains browser-local-only behaviour (`cg.notes.v1.user.<uid>.scan.<sid>`),
  add/edit/delete/cancel, confirmation dialog, toasts and local-storage warning.
- Re-styled with a paper caption strip, compact textarea/actions, and hairline
  note cards; wording that notes are stored in this browser only and are not
  uploaded/shared/synced is preserved verbatim.

### Transitions and reduced motion

- Selecting a different node applies a subtle 180ms section fade/translate
  (`.detail-enter`), resetting panel scroll and code horizontal scroll on every
  selection; no full-page reload occurs.
- `@media (prefers-reduced-motion: reduce)` disables the detail enter animation
  and reduces detail/backdrop/code/relationship transitions to ~0ms.

### Responsive behaviour

| Width | Behaviour |
| --- | --- |
| ≥1180px | Three-column workspace: filters 252px, graph flexible (~495px at 1440), details 342px; collapse hides details column and expands graph |
| ≤1179px, >900px | Filters become offcanvas drawer; graph + 320px details column |
| ≤900px, >820px | Graph + 292px details column |
| ≤820px | Details become a fixed right slide-over drawer (`width: min(392px, 92vw)`, `100dvh`, z-index 95) with a dimmed backdrop (z-index 90); closed offscreen by default; selecting a node opens it automatically and focuses the title; toggle, Escape or backdrop closes it and restores focus to the Details toggle |
| ≤760px | Single-column stack: filters offcanvas, graph canvas 520px (400px at ≤480px), details remain slide-over rather than a stacked section |
| ≤480px / ≤360px | Reduced panel padding, 34px line-number gutter, compact code font/padding, 30px close button; no horizontal page overflow down to 320px |

## 5. Files Changed (redesign scope)

- `analyzer/templates/analyzer/graph.html` — Details toolbar toggle, detail
  backdrop, enhanced empty-inspector state, preserved IDs/contracts.
- `analyzer/static/analyzer/js/graph.js` — graph freeze/fit/layout shaping,
  detail builders/header/stats/relationships, open/close/drawer state,
  focus handling, Escape handling, notes/relationships navigation.
- `analyzer/static/analyzer/css/graph.css` — complete details panel styles,
  light code editor, sticky header, compact stats, relationship rows,
  responsive breakpoints and reduced-motion rules.
- `analyzer/static/analyzer/js/sidebar.js` — mobile sidebar focus restoration.
- `analyzer/tests/test_ui_redesign.py` — added marker test for detail panel
  template/JS/CSS, light editor palette and responsive drawer state.
- Other redesign files from earlier phases remain in the working tree
  (`app_base.html`, `_sidebar.html`, `index.html`, `analysis.html`,
  `history.html`, `tokens.css`, `components.css`, `app-shell.css`, `landing.css`,
  `auth.css`, `analysis.js`, `history.js`, `sidebar.js`, `ui.js`, `auth.js`,
  landing/workspace tests). No scanner, AST, graph model, GitHub backend, ZIP
  extraction, auth backend or API contract was changed.

## 6. Verification Evidence

### Automated

- `node --check` passed for `graph.js`, `sidebar.js`, `analysis.js`,
  `history.js`, `landing.js` (and other static JS checked earlier).
- `venv/Scripts/python.exe manage.py check` — no issues.
- Django test suite after UI changes:
  `analyzer.tests.test_ui_redesign` 22/22 OK (after fixing an over-broad new
  marker assertion), and the final full-suite run
  `venv/Scripts/python.exe manage.py test -v 1` passed **229/229 tests (OK)**.
- Full CDP browser verification (`verify.mjs`, `verify-results.json`,
  `verify-run.log`): **161/161 checks passed, 0 failed, 0 page issues**. Covers
  landing animations/mobile/no-JS, auth flows, Analysis two-method upload/GitHub
  validation, History search/filter/delete, graph rendering, auto-fit/5-second
  stability, filters, search, highlight, zoom/fit/reset/export, context menu,
  relationships, notes CRUD + reload persistence, offcanvas filters at 1024,
  responsive sweeps at 1440/1280/1024/768/430/390/375/320, mobile sidebar
  drawer, reduced motion, logout, register, empty workspace states.
- Focused detail-panel browser probe (`detail_probe.mjs`,
  `detail-probe-results.json`): **20/20 checks passed, 0 console errors**. Covers
  single panel scrollbar/no nested vertical scrollers, 342px desktop column,
  sticky header, light `rgb(252,252,251)` editor, 10.5px continuous line-code
  rows with 0 border/transparent background, horizontal containment with a long
  source line (349px content in 296px viewer, page scroll unchanged), derived
  relationship paths, data-goto navigation + title focus, desktop collapse →
  graph 847px/focus toggle → toggle reopen → node-click reopen, 768px drawer
  default hidden/full-width graph, open within viewport/backdrop/focus, Escape
  close + focus restore, toggle/backdrop close, 390px drawer within 92vw, and
  no page overflow.

### Screenshots (`docs/ui-redesign-v2/`)

- Core pages: `landing-1440.png`, `landing-390.png`, `login-1440.png`,
  `login-error-1440.png`, `register-mismatch-1440.png`, `home-1440.png`,
  `home-390.png`, `analysis-1440.png`, `analysis-390.png`,
  `history-1440.png`, `history-390.png`, `history-delete-dialog-1440.png`,
  `home-empty-1440.png`, `history-empty-1440.png`.
- Graph workspace: `graph-1440.png`, `graph-390.png`,
  `graph-node-detail-1440.png`, `graph-node-detail-redesigned-1440.png`,
  `graph-node-detail-scrolled-1440.png`, `graph-details-collapsed-1440.png`,
  `graph-details-drawer-768.png`, `graph-details-drawer-390.png`,
  `graph-note-added-1440.png`, `graph-context-menu-1440.png`,
  `graph-filters-drawer-1024.png`, `graph-probe-1440.png`,
  `graph-probe-full-1440.png`, `home-drawer-390.png`.

## 7. Known Limitations / Notes

- The code viewer shows the stored AST segment for a node, not a full file;
  snippets exist only for node types where the scanner stores source. File
  nodes show the in-card empty state (structural references only), unchanged
  backend behaviour.
- Relationship lists intentionally cap at 60 rows per direction and show a
  "+ N more not shown" notice to keep the panel light; graph data is untouched.
- Notes remain browser-local by design and are clearly labelled as such.
- No live GitHub network calls were added; existing mocked backend tests cover
  GitHub import. Verification ran against the temp SQLite copy of the real
  sample scans (`Sample Django Project`, `Inventory API`).
