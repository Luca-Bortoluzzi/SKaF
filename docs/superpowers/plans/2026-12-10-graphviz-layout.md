# Graphviz hierarchical layout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every automatic placement in `skaf ui` is the hierarchical Graphviz `dot` layout, with a Rearrange button, and today's row layout as the fallback.

**Architecture:**
- A new module `src/skf/web/layout.py` turns an editor document into a `dot` digraph. The graph is oriented away from a root router; identifiers are generated (`v0`, `v1`…).
- The module runs `dot -Tplain` as a subprocess (no shell, 5 s timeout) and converts the positions into the document's `layout`.
- `project.auto_layout` stays the cheap row layout. The documents built by `config_to_document` and `kathara.view_folder` still get it, so the many existing tests do not need Graphviz.
- The server endpoints that hand a document to the editor replace that layout through `layout.arrange()`. These are: open a project, the Katharà view, and the new `POST /api/layout`. Each answer reports which engine was used.

**Tech Stack:** Python 3.10+, `subprocess`/`shutil`, FastAPI, `unittest`; React 19 + TypeScript; Graphviz `dot` (2.43 locally).

**Spec:** `docs/superpowers/specs/2026-12-10-graphviz-layout-design.md`

## Global Constraints

- Graphviz is optional. If it is missing, fails or is slow, the editor must still open the lab with the row layout and show the reason once.
- `dot` is found with `shutil.which("dot")` and run with a list of arguments, `shell=False`, `timeout=5` seconds. User text (node or network names) never appears in the DOT source.
- The canvas look does not change: only positions do. A switch stays a star.
- Only standard library `unittest`; no new Python or npm dependencies.
- Python 3.10 compatible syntax: no nested f-strings with the same quote.
- Fallback notes, verbatim:
  - missing: `Graphviz is not installed (sudo apt install graphviz): using the simple layout.`
  - failed: `Graphviz failed (<reason>): using the simple layout.`
  - timeout: `Graphviz took more than 5 s: using the simple layout.`
- UI copy in English. The button label is `Rearrange`.
- Commits have no `Co-Authored-By` or other attribution trailer (user rule).
- After a frontend change, run `npm run build` in `frontend/` and commit `src/skf/web/static`.

## Review Focus

1. **An empty lab, or one with no cables** (new lab, a single host). Expected: `arrange` returns a complete (possibly empty) layout with engine `dot` or `rows`, and no exception. Test in Task 1.
2. **Names with quotes, spaces, `->`, `{` or unicode.** Expected: they never reach the DOT text and the layout still works. Test in Task 1.
3. **`dot` exits with an error, or prints warnings on stderr but exits 0.** Expected: on an error, a "Graphviz failed" note and the row layout; on warnings only, the layout is used normally. Test in Task 1 with a fake `dot` script.
4. **`dot` hangs on a large lab.** Expected: after the timeout, the row layout and the timeout note, and the server is not blocked forever. Test in Task 1 with a fake `dot` that sleeps and a short timeout.
5. **Ports that point at ids the document lacks** (`"?missing"`, a deleted network), and a switch port on a LAN (Katharà view). Expected: dangling references are skipped, and the switch–LAN edge is drawn. Test in Task 1.

---

### Task 1: `layout.py` — graph, `dot` call, conversion, fallback

**Files:**
- Create: `src/skf/web/layout.py`
- Test: `tests/test_layout.py`

**Interfaces:**
- Consumes: `skf.web.project.auto_layout(document: dict) -> dict` (the row layout, unchanged).
- Produces:
  - `DOT_TIMEOUT = 5.0`;
  - `def vertex_size(kind: str, item: dict, members: int) -> tuple[int, int]`: canvas pixels (width, height).
    - devices (`kind == "node"`): `(max(112, 30 + 44 * len(item["ports"])), 72)`;
    - LANs (`kind == "network"`): `(min(300, 190 + max(0, members - 2) * 15), 28)`.
  - `def dot_source(document: dict) -> tuple[str, list[tuple[str, str, int, int]]]`: the DOT text, and for each `vN` its `(kind, id, width_px, height_px)`;
  - `def parse_plain(text: str, vertices: list[tuple[str, str, int, int]]) -> dict`: `{"nodes": {id: {"x", "y"}}, "networks": {id: {"x", "y"}}}`, with top-left integer pixels;
  - `def hierarchical_layout(document: dict, timeout: float = DOT_TIMEOUT) -> tuple[dict | None, str | None]`: `(positions, None)` on success, or `(None, note)`;
  - `def arrange(document: dict, timeout: float = DOT_TIMEOUT) -> dict`. It sets `document["layout"]` to the new positions while keeping an existing `viewport` key, and returns `{"engine": "dot" | "rows", "note": str | None}`. On fallback it sets the layout to `project.auto_layout(document)`.

**Graph rules** (from the spec):
- **Vertices:** every node in document order, then every network with `kind == "lan"`.
- **Edges:**
  - a node port with `network` = a LAN id: node–LAN;
  - a `link` network with exactly two member ports: node–node;
  - a port with `switch`: node–switch;
  - a switch port with `connect` to another switch: one edge per pair;
  - a switch port with `network` on a LAN: switch–LAN;
  - references to ids that do not exist are skipped.
- **Root of each connected part:**
  - a router, by most router neighbours, then most edges, then document order;
  - with no router: the vertex with most edges, then document order.
- **Orientation:**
  - depth comes from a breadth-first search from the root;
  - an edge goes from lower to higher depth;
  - an edge between equal depths keeps document order and gets `[constraint=false]`.
- **DOT header:** `digraph lab { graph [rankdir=TB nodesep=0.4 ranksep=0.7]; node [shape=box fixedsize=true label=""]; edge [dir=none]; … }`.
- **Each vertex:** `vN [width=<w/72> height=<h/72>];`, with inches to 3 decimals.
- **`-Tplain` conversion:**
  - the `graph <scale> <W> <H>` line gives the height `H`;
  - each `node vN x y w h …` line becomes centre pixels `cx = x*72`, `cy = (H - y)*72`;
  - the top-left corner is `(round(cx - w_px/2), round(cy - h_px/2))`.
- **Failure handling:**
  - `which("dot") is None`: the missing note;
  - `subprocess.TimeoutExpired`: the timeout note (the text says "5 s" even when a test passes a shorter timeout);
  - a non-zero exit: the failed note, where `<reason>` is the last stderr line, or `exit <code>`;
  - an `OSError`, or output that cannot be parsed: the failed note with the exception message.

- [ ] **Step 1: Write the failing tests** in `tests/test_layout.py`, class `LayoutTest`. Documents come from `project.config_to_document(project.load_yaml(<configs/x.yml text>))` or are built inline.
  - `test_dot_source_never_contains_names`: an inline document with a node named `a"b -> {c} è`. The DOT text has no `a"b`, no `è` and no `{c}`; it contains `v0`, `dir=none` and `fixedsize=true`.
  - `test_root_and_orientation`: on `configs/dos_lab.yml`, find the edge lines.
    - The root is the router with the most router neighbours (compute the expected one in the test from the document). It has no incoming edge.
    - Every host vertex has only incoming edges.
    - Some edge carries `constraint=false` when two routers share a depth (assert at least one exists for `dos_lab`).
  - `test_parse_plain`: a fixed text with two nodes:

    ```
    graph 1 4 3
    node v0 1 2.5 1.556 1 "" solid box black lightgrey
    node v1 2 0.5 2.639 0.389 "" solid box black lightgrey
    stop
    ```

    The vertices are `[("node","n:r1",112,72), ("network","l:lan",190,28)]`. Expect `{"nodes": {"n:r1": {"x": 16, "y": 0}}, "networks": {"l:lan": {"x": 49, "y": 166}}}`.
  - `test_dangling_refs_and_switch_on_lan`: an inline document. One port has `network: "?nope"`, one has `switch: "n:ghost"`, and a switch has a port with `network: "l:x"` on a LAN. `dot_source` must not raise; it has an edge between the switch's `vN` and the LAN's `vN`, and no edge for the dangling refs.
  - `test_empty_and_single_host`: `arrange` on a document with no nodes and on one with a single unconnected host. No exception, `engine` is `"dot"` or `"rows"`, and every node id is in `layout["nodes"]`.
  - `test_missing_dot_falls_back`: patch `skf.web.layout.shutil.which` to return `None`. `arrange(dos_lab)` gives `{"engine": "rows", "note": <missing note verbatim>}`, and the layout equals `project.auto_layout(document)`.
  - `test_failing_dot_falls_back`: a temp executable script `#!/bin/sh\necho boom >&2\nexit 3`, with `which` patched to return it. The engine is `"rows"` and the note is `"Graphviz failed (boom): using the simple layout."`.
  - `test_slow_dot_falls_back`: a temp script `#!/bin/sh\nsleep 3`, with `arrange(doc, timeout=0.3)`. The engine is `"rows"`, the note is the timeout note verbatim, and the call returns in under 2 s.
  - `test_warnings_on_stderr_are_ignored`: a temp script that runs the real `dot` with its arguments and stdin, then writes `Warning: x` to stderr and exits 0. The engine is `"dot"`. Skip with a visible reason if the real `dot` is missing.
  - `DotLayoutTest`, skipped with the reason `"Graphviz (dot) is not installed"` when `shutil.which("dot")` is None:
    - `test_dos_lab_is_hierarchical`: after `arrange(dos_lab)` the engine is `"dot"`, the root router's `y` < every LAN's `y` < every host's `y`, and every node and LAN id has a position;
    - `test_deterministic`: two `arrange` calls on fresh copies give equal layouts;
    - `test_keeps_viewport`: a document with `layout.viewport` keeps it.

- [ ] **Step 2: Run them to see them fail**

Run: `python -m unittest tests.test_layout -v`
Expected: ERROR `cannot import name 'layout' from 'skf.web'`. The import must not be wrapped in a skip.

- [ ] **Step 3: Implement `src/skf/web/layout.py`** with the interfaces and rules above. Start with a module docstring saying what is read, what is run (`dot`, no shell, timeout) and that failures fall back to `project.auto_layout`.

- [ ] **Step 4: Run them to see them pass**

Run: `python -m unittest tests.test_layout -v`
Expected: all PASS. Locally nothing is skipped, because `dot` is installed.

- [ ] **Step 5: Commit**

```bash
git add src/skf/web/layout.py tests/test_layout.py
git commit -m "Lay out lab documents hierarchically with Graphviz dot"
```

### Task 2: Server endpoints and CI

**Files:**
- Modify: `src/skf/web/server.py` (docstring list; `open_project`; `view_kathara`; new route)
- Modify: `.github/workflows/tests.yml` (install Graphviz)
- Test: `tests/test_web.py` (class `ServerTest`)

**Interfaces:**
- Consumes: `layout.arrange(document) -> {"engine", "note"}` (Task 1).
- Produces:
  - `GET /api/projects/{name}` answers `{name, document, base, arranged: {engine, note}}`;
  - `POST /api/kathara/view` answers `{document, notes, arranged}`;
  - `POST /api/layout`, body `{document}`, answers `{layout: {nodes, networks}, arranged: {engine, note}}`. A malformed document (`project.check_document` raises `DocumentError`) is a 400. Nothing is written.

- [ ] **Step 1: Write the failing tests** in `ServerTest`:
  - `test_open_reports_layout_engine`: open `client-router-server` and assert `answer["arranged"]["engine"]` is in `("dot", "rows")`. If `shutil.which("dot")` is set, assert `"dot"` and `note is None`.
  - `test_layout_endpoint`:
    - POST the opened document to `/api/layout`: 200, every node id in `layout["nodes"]`, and the workspace and labs unchanged (reuse `self.snapshot()`);
    - `{"document": "x"}`: 400;
    - no token: 401.
  - `test_layout_endpoint_without_graphviz`: with `skf.web.layout.shutil.which` patched to return `None`, the answer has `arranged == {"engine": "rows", "note": <missing note>}`.
  - Extend `test_kathara_view`: assert `"arranged" in data`.

- [ ] **Step 2: Run them to see them fail**

Run: `python -m unittest tests.test_web.ServerTest -v`
Expected: the new tests FAIL (KeyError `arranged`, and 404/405 for `/api/layout`); the existing ones pass.

- [ ] **Step 3: Implement.**
  - `open_project` and `view_kathara` call `layout.arrange(document)` and add `arranged`.
  - Add the route `arrange_layout(payload: dict = Body(...))`. It checks the document, calls `arrange` on a `copy.deepcopy`, and returns `layout` without `viewport`, plus `arranged`.
  - Add `POST /api/layout   document -> hierarchical positions (Graphviz dot, or the simple layout)` to the docstring.

- [ ] **Step 4: CI.** In `.github/workflows/tests.yml`, add a step before the pip install:
  `- name: Install Graphviz` with `run: sudo apt-get update && sudo apt-get install -y graphviz`.

- [ ] **Step 5: Run the whole suite and the checks**

Run: `python -m unittest discover -s tests -t . -v && python scripts/check.py`
Expected: all PASS, `check.py` OK.

- [ ] **Step 6: Commit**

```bash
git add src/skf/web/server.py tests/test_web.py .github/workflows/tests.yml
git commit -m "Serve Graphviz layouts from the editor API"
```

### Task 3: Rearrange button, fallback note, docs

**Files:**
- Modify:
  - `frontend/src/types.ts`;
  - `frontend/src/api.ts`;
  - `frontend/src/App.tsx`;
  - `docs/editor.md` (the paragraph on **Open**, the Katharà paragraph and the API table);
  - `README.md` (the install section, editor part);
  - `src/skf/web/static/` (rebuilt).

**Interfaces:**
- Consumes: the answers of Task 2.
- Produces:
  - `export interface Arranged { engine: "dot" | "rows"; note: string | null }` in `types.ts`;
  - in `api.ts`:
    - `api.open` returns `{ name; document; base; arranged: Arranged }`;
    - `api.viewKathara` returns `{ document; notes; arranged: Arranged }`;
    - new `api.arrange(document: LabDocument) => Promise<{ layout: Pick<Layout, "nodes" | "networks">; arranged: Arranged }>`.

- [ ] **Step 1: Types and API** as above.

- [ ] **Step 2: Fallback note.**
  - In `openProject` and `openFolder`, after loading, call `toast("info", arranged.note)` when `arranged.note`.
  - Use a ref (`noteShown`) so the same note text is shown at most once per page session.

- [ ] **Step 3: Rearrange.**
  - New callback `rearrange()`:
    1. `setBusy("Arranging…")`;
    2. `api.arrange(doc)`;
    3. `edit((d) => { d.layout.nodes = answer.layout.nodes; d.layout.networks = answer.layout.networks; })`;
    4. after 50 ms, `flow.fitView({ padding: 0.25, maxZoom: 1.1 })`;
    5. show the note once, as in Step 2;
    6. on errors, an error toast;
    7. `setBusy(null)` in `finally`.
  - The button goes in the Edit nav, after Redo: `<button type="button" disabled={!!busy || (!doc.nodes.length && !doc.networks.length)} onClick={() => void rearrange()} title="Arrange the drawing automatically (Graphviz)">Rearrange</button>`. It is enabled in read-only mode too.

- [ ] **Step 4: Docs.**
  - In `docs/editor.md`, replace the description of the automatic layout in the **Open** paragraph:
    - labs open with a hierarchical layout computed by Graphviz `dot` (the most connected router at the top, then the other routers, LANs and switches, hosts at the bottom);
    - **Rearrange** applies it to the drawing again, and Ctrl+Z undoes it;
    - without Graphviz (`sudo apt install graphviz`), the editor uses the simple layout (routers in a row) and says so.
  - Adjust the Katharà paragraph if it mentions the layout.
  - Add `POST /api/layout` to the API table, and `arranged` to the open and Katharà answers.
  - In `README.md`, where the editor install is described, add one line: Graphviz (`dot`) is optional and gives the hierarchical layout.

- [ ] **Step 5: Build**

Run: `cd frontend && npm run build`
Expected: no TypeScript errors, and the bundle is written.

- [ ] **Step 6: Browser check** (`skaf ui` on a free port, Playwright-core with the system Chrome from the scratchpad, as for the Katharà view).
  - **Open `dos_lab.yml`:** the root router (the one Task 1 picks) is above the LANs, which are above the hosts. No console errors.
  - **Rearrange:**
    1. drag a node far away and click Rearrange: it goes back into the tree;
    2. Ctrl+Z: the dragged position returns;
    3. open the Katharà folder `labs/dos_lab`: it is hierarchical, and Rearrange works in read-only.
  - **Without Graphviz:** run `skaf ui` with `PATH` that has no `dot` (e.g. `PATH=/tmp/claude-1000/s/077904310385/scratchpad/nodot:$VENV/bin`, a folder with symlinks to `python` only). Opening a lab shows the missing note once, and the drawing uses rows.
  - Take a screenshot of `dos_lab` and look at it.

- [ ] **Step 7: Full CI set, then commit**

Run: `python -m unittest discover -s tests -t . -v && python scripts/check.py`
Expected: all PASS.

```bash
git add frontend/src src/skf/web/static docs/editor.md README.md
git commit -m "Add Rearrange and the Graphviz layout to the editor"
```
