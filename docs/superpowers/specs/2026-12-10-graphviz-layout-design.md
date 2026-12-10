# Hierarchical automatic layout with Graphviz

Date: 2026-12-10 · Size: small change

## Intent

Labs opened in `skaf ui` are placed by `project.auto_layout`: routers in one
row, LANs and switches above and below, hosts in rows. On labs like `dos_lab`
this is hard to read. The user wants a better automatic drawing and, after
comparing Graphviz `dot`, `neato` and `fdp` on `dos_lab` and `multi_AS`, chose
the hierarchical `dot` layout (option A):
- the most connected router at the top, then the other routers;
- the LANs and switches below them;
- the hosts at the bottom.

## Goals / non-goals

- Goal: every automatic placement is hierarchical. This covers opening a YAML
  project and opening a Katharà folder (both go through `auto_layout`).
- Goal: a **Rearrange** button applies the layout to the drawing that is open,
  e.g. after adding nodes by hand. It can be undone with Ctrl+Z, and it also
  works in the read-only Katharà view.
- Non-goal: a menu of layouts, or choosing the root router (decided:
  automatic).
- Non-goal: saving positions in the YAML (positions stay lost on reopen, as
  today).
- Non-goal: changing how nodes, LANs or cables look on the canvas. Only the
  positions change; a switch stays a star, never a bus.
- Anti-goal: the editor fails, or opens nothing, because Graphviz is missing or
  misbehaves.

## Approaches considered

1. **Server runs the Graphviz `dot` program (chosen).** This is real Graphviz,
   with the layout the user picked. It needs little code and is tested in
   Python. It needs Graphviz installed on the machine; without it, the layout
   falls back to today's.
2. **Graphviz in the browser via WebAssembly (`@hpcc-js/wasm`).** Nothing to
   install, and allowed now that SKaF is MIT. But it is a new npm dependency,
   it makes the bundle much heavier, and it moves the layout to the browser,
   where nothing is tested.
3. **A layered layout written in Python, without Graphviz.** No dependency,
   but it is not Graphviz: crossing reduction would be worse, and there is
   more code to maintain.

The user left the choice to Claude, who picked 1.

## Design

### Server: `src/skf/web/layout.py` (new)
- `hierarchical_layout(document) -> dict | None` returns
  `{"nodes": {...}, "networks": {...}}` (the same shape as
  `project.auto_layout`), or `None` when Graphviz is unavailable or fails.
- **Graph.** Every node is a vertex, and so is every LAN (`kind: "lan"`).
  Edges, as in the throwaway prototype that produced option A:
  - node ↔ LAN for each port on a LAN;
  - node ↔ node for a direct link (`kind: "link"` with two members);
  - node ↔ switch for switch cables.
- **Orientation.** In each connected part, the root is:
  1. the router with the most router neighbours;
  2. on a tie, the one with the most cables;
  3. then the first in document order.
  
  With no router, the root is the most connected switch or LAN. Edges point away
  from the root in breadth-first order. An edge between two elements at the
  same depth gets `constraint=false`, so peers stay on one row.
- **Graphviz call.** Write a `digraph` with `edge [dir=none]` and `rankdir=TB`.
  Graphviz identifiers are generated indexes (`v0`, `v1`, …), never user names,
  so no quoting issue can reach `dot`. Each vertex's width and height
  approximate its card on the canvas:
  - device cards are at least 112 px wide and grow with the number of ports;
  - a LAN is `lanWidth(links)` wide (`190 + 15 per link above 2`, at most
    300 px).

  Run `dot -Tplain` with `shutil.which("dot")`, list arguments, no shell, and a
  5 s timeout.
- **Conversion.** Read the `node` lines of the `plain` output (centre in
  inches, y upwards). Convert to canvas pixels: ×72, flip y, and move from the
  centre to the top-left corner using the same size estimate.
- `auto_layout(document)` in `project.py` first tries `hierarchical_layout`.
  If that returns `None`, it uses today's row layout, kept as `row_layout`.
- **The user is always told about a fallback.** The API answers that carry a
  laid-out document (open a project, Katharà view, Rearrange) add
  `"layout": {"engine": "dot" | "rows", "note": str | None}`. The note says,
  for example, "Graphviz is not installed (sudo apt install graphviz): using
  the simple layout", or that `dot` failed or timed out.
- **New endpoint** `POST /api/layout`, body `{document}`, answer
  `{layout, engine, note}`. It goes through the existing token, Origin, Host
  and size checks, writes nothing, and a malformed document is a 400.

### Frontend
- **Rearrange button** in the Edit group of the toolbar.
  - It calls `/api/layout` and applies the positions as one undoable edit, then
    `fitView`.
  - In read-only it is enabled. The positions change without touching undo,
    which stays disabled there.
- **Fallback note.** When an answer has a `note`, show it once as an info toast.

### Elsewhere
- **CI:** `.github/workflows/tests.yml` installs Graphviz (`apt-get install -y
  graphviz`) so the tests that run `dot` are not skipped.
- **Docs:** `docs/editor.md` describes the layout, the Rearrange button and the
  fallback. The README install section mentions Graphviz as optional for the
  editor.

## Tests
- **Pure tests (always run):**
  - DOT text built for a small lab (vertices, edges, `constraint=false` on
    same-depth edges, no user names in identifiers);
  - root choice and edge orientation;
  - parsing of a fixed `-Tplain` sample into top-left pixel positions.
- **With `dot` installed** (skipped with a visible reason otherwise; CI
  installs it):
  - on `configs/dos_lab.yml` the root router is above the LANs, which are above
    the hosts;
  - every node and LAN gets a position;
  - the same document gives the same positions twice.
- **Fallback:** with `dot` not found (patch `shutil.which`), the engine is
  `rows`, there is a note, and the layout is still complete.
- **Endpoint:** a 200 with positions, a 400 for a malformed document, and the
  token checked.

## Left to the builder
- The exact size estimates per card and the spacing (`nodesep`, `ranksep`).
- The button's label and position in the toolbar.
- Whether the row layout code moves to `layout.py` or stays in `project.py`.
