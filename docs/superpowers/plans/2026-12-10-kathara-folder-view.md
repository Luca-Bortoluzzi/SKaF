# Katharà folder view Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In `skaf ui`, pick any Katharà lab folder from the browser and show its topology on the canvas, read only.

**Architecture:** The browser reads the top-level `lab.conf` and `*.startup` files of the picked folder and sends them, with the folder's relative paths, to a new `POST /api/kathara/view`. A new module `src/skf/web/kathara.py` turns them into an editor document laid out by `project.auto_layout`. The frontend loads that document in a read-only mode: no save, generate, validate, edit or draft.

**Tech Stack:** Python 3.10+, FastAPI, `unittest`; React 19 + TypeScript + @xyflow/react, built with Vite into `src/skf/web/static`.

**Spec:** `docs/superpowers/specs/2026-12-10-kathara-folder-view-design.md`

## Global Constraints

- Only the standard library `unittest`, no pytest. Python must work on 3.10 and 3.12.
- No new dependencies, in Python or npm.
- The endpoint writes nothing to disk and goes through the existing token, Origin, Host and `MAX_BODY_BYTES` checks of `create_app`.
- Only `lab.conf` and `<name>.startup` files may be sent: no other file names, no `/` in names.
- Read-only view: Save, Save as, Generate, Validate, Export YAML, undo/redo, the add palette and every Inspector field are disabled. No `/api/validate` call is made and no local draft is written. Dragging, zooming and panning still work.
- Routing (`frr.conf`, OSPF/RIP/BGP), static routes and gateways are not read.
- UI copy in English, like the rest of the editor.
- Commits: no `Co-Authored-By` or other attribution trailer (user rule).
- After any frontend change: `npm run build` in `frontend/` and commit the rebuilt `src/skf/web/static` (CI compares them).

## Review Focus

1. Files with Windows line endings (`\r\n`): course labs often have them. They must parse exactly like `\n` files. Test in Task 1.
2. `ip addr add` variants: `brd +` or `dev ethN` before the address, `ip -4 a add`. The first address per interface must still be found. Test in Task 1.
3. The user picks the folder one level too high, so `lab.conf` is not at the top level. Expected: a clear "no lab.conf at the top of <folder>" message and no request. Manual check in Task 3.
4. The same `node[N]` is written twice in `lab.conf`. Expected: the last one is shown and a note names the line. Test in Task 1.
5. A huge folder (large startup files) goes over `MAX_BODY_BYTES`. Expected: a 413 shown as an error toast, the current document untouched. Test in Task 2; toast checked manually in Task 3.

---

### Task 1: Parse a Katharà folder into an editor document

**Files:**
- Create: `src/skf/web/kathara.py`
- Test: `tests/test_kathara_view.py`

**Interfaces:**
- Consumes: `skf.web.project.auto_layout(document: dict) -> dict` (existing).
- Produces:
  - `class FolderError(ValueError)`;
  - `def view_folder(folder: str, files: Mapping[str, str], paths: Sequence[str]) -> tuple[dict[str, Any], list[str]]`. It returns `(document, notes)` and raises `FolderError` when `"lab.conf"` is missing from `files`, or when a key of `files` is not `lab.conf` or `<name>.startup` (or contains `/`, `\` or `..`). `paths` are relative to the lab folder, with `/` separators.

Document shape (same as `project.config_to_document`):
- `{"version": 1, "revision": 0, "lab": {...}, "addressing": {}, "networks": [...], "nodes": [...], "layout": auto_layout(...)}`.
- Lab info: `lab.name = folder`. `LAB_DESCRIPTION`, `LAB_VERSION`, `LAB_AUTHOR`, `LAB_EMAIL` and `LAB_WEB` map to `description`, `version`, `author`, `email` and `web`.
- Node id `n:<name>`, network id `l:<collision domain>`, port id `n:<name>:p<index>`.
- Networks: `{"id", "name", "kind": "lan"|"link", "subnet": None, "capture": False}`.
- Nodes: `{"id", "name", "type", "ports", "image"?}`. Ports are listed in interface order. A gap in the numbers is filled with an unconnected port (`{"id", "network": None, "ip": None}`), so that `ethN` labels stay right.

Parsing rules (all from the spec):
- `lab.conf`:
  - lines are stripped and `\r` is ignored; blank lines and `#` comments are skipped;
  - `name[N]="cd"`, with quotes optional (`'` or `"`): `cd` up to the first `/` (the MAC suffix is dropped);
  - `name[image]=...` sets `image`; any other `name[word]=...` is ignored silently;
  - `LAB_*=` fills the lab info (other `LAB_*` keys are ignored);
  - any other line gives the note `lab.conf line <n>: not understood: <line>`;
  - a repeated `name[N]` gives the note `lab.conf line <n>: <name>[<N>] repeated, the last one is shown`;
  - nodes with only a `<name>.startup` are added after those of `lab.conf`, with no ports;
  - an empty lab gives the note `lab.conf lists no nodes`.
- Type:
  - switch: the startup matches `type\s+bridge`, `brctl\s+addbr` or `ovs-vsctl\s+add-br`;
  - otherwise router: the startup matches `\b(frr|quagga|zebra|ospfd|bgpd|ripd|bird)\b` or `ip_forward\s*=\s*1`, or a path starts with `<name>/etc/frr/` or `<name>/etc/quagga/`;
  - otherwise host.
- Collision domains (a node appearing twice counts twice):
  - a switch with exactly one other member: no network. The switch port is `{"connect": <other id>}`. The other's port is `{"switch": <switch id>, "network": None, "ip": ...}`, or `{"connect": <switch id>}` if the other is also a switch.
  - exactly two members, no switch: `kind: "link"`.
  - anything else: `kind: "lan"`. A switch port on it is `{"network": <lan id>}`.
  - a switch alone on a domain: `{"connect": None}`.
  - networks are listed in order of first appearance in `lab.conf`.
- Addresses, from each startup line (after stripping `\r`):
  - an `ip` command whose tokens contain `add` after `a`, `addr` or `address`: the first token after `add` that looks like `a.b.c.d/len`, and the token after `dev` (anywhere on the line);
  - `ifconfig ethN a.b.c.d[/len] [netmask m.m.m.m]`: a netmask is turned into `/len`; without a length, only the bare address is shown;
  - only the first address per interface is kept;
  - switch ports never get an `ip`.

- [ ] **Step 1: Write the failing tests** in `tests/test_kathara_view.py`, class `KatharaViewTest(unittest.TestCase)`, calling `kathara.view_folder` directly:
  - `test_skaf_generated_lab`: the files of the SKaF-generated `labs/Oke` written inline (`sw1` bridge with `sw1_eth0`/`sw1_eth1`, `pc1` with `ip address add 10.0.1.11/24 dev eth0`), plus a router `r1` with `systemctl start frr` and `r1[0]="lan_a"` shared with `pc3`, and `pc4` on that LAN. Assert:
    - `sw1` type `switch`, ports `[{"connect": "n:pc1"}, {"connect": "n:pc2"}]` (compare the `connect` values);
    - `pc1` port 0 has `switch == "n:sw1"` and `ip == "10.0.1.11/24"`;
    - no network named `sw1_eth0`;
    - `r1` type `router`;
    - `lan_a` kind `lan`;
    - every node and network has a position in `document["layout"]`.
  - `test_handwritten_lab`:
    - `lab.conf` with `\r\n` endings, `r1[0]=A` unquoted, `r1[1]="B/02:42:ac:11:00:02"`, `pc1[0]='A'`, `pc2[2]="B"` (gap), and `r1[0]="A"` written twice;
    - `LAB_DESCRIPTION="demo"`, a line `garbage here`;
    - `r1.startup` with `ip addr add 10.0.0.1/24 brd + dev eth0` and `ip -4 a add dev eth1 10.0.1.1/24`;
    - `pc1.startup` with `ifconfig eth0 10.0.0.2 netmask 255.255.255.0 up`;
    - `paths` containing `r1/etc/quagga/zebra.conf`.

    Assert:
    - `r1` type `router` (from the path), with ips `10.0.0.1/24` and `10.0.1.1/24`;
    - `r1` port 1 network `l:B` (MAC dropped);
    - `pc1` ip `10.0.0.2/24`;
    - `pc2` has 3 ports, ports 0 and 1 with `network is None`, port 2 on `l:B`;
    - `B` is a `lan`, and `A` is a `link` only if it has exactly two members (with `r1` and `pc1` it does: assert `link`);
    - `lab == {"name": "demo_folder", "description": "demo"}`;
    - notes contain `"lab.conf line 7: not understood: garbage here"` and one note mentioning `r1[0] repeated` (line numbers per your fixture).
  - `test_switch_on_shared_domain`: `sw1[0]="X"`, `a[0]="X"`, `b[0]="X"`, and `sw1.startup` with `brctl addbr br0`. Assert `X` is a `lan` and the `sw1` port has `network == "l:X"`.
  - `test_rejects_bad_input`: `FolderError` for files without `lab.conf`, for the key `../x.startup`, for `notes.txt` and for `a/b.startup`.
  - `test_empty_lab_conf`: no nodes, the note `lab.conf lists no nodes`.

- [ ] **Step 2: Run the tests to see them fail**

Run: `python -m unittest tests.test_kathara_view -v`
Expected: ERROR with `ImportError: cannot import name 'kathara' from 'skf.web'`.

- [ ] **Step 3: Implement `FolderError` and `view_folder` in `src/skf/web/kathara.py`** following the rules above. Start the module with a docstring that states it reads only `lab.conf` and `*.startup` and never touches the disk. Keep the helpers small: `_read_lab_conf`, `_node_type`, `_addresses`.

- [ ] **Step 4: Run the tests to see them pass**

Run: `python -m unittest tests.test_kathara_view -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/skf/web/kathara.py tests/test_kathara_view.py
git commit -m "Read a Katharà lab folder into an editor document"
```

### Task 2: `POST /api/kathara/view`

**Files:**
- Modify: `src/skf/web/server.py` (module docstring endpoint list; new route after `export`)
- Test: `tests/test_web.py` (class `ServerTest`)

**Interfaces:**
- Consumes: `kathara.view_folder`, `kathara.FolderError` (Task 1).
- Produces: `POST /api/kathara/view`.
  - Body: `{"folder": str, "files": {str: str}, "paths": [str]}`.
  - 200: `{"document": dict, "notes": [str]}`.
  - 400: a wrong shape (`folder` not a non-empty string, `files` not a str→str mapping, `paths` not a list of str), or a `FolderError` (`detail` is its message).
  - 413: from the existing middleware.

- [ ] **Step 1: Write the failing tests** in `ServerTest`:
  - `test_kathara_view`:
    - a POST with a two-node `lab.conf` and one startup gives 200, `document["lab"]["name"] == folder`, and `notes == []`;
    - `self.labs` and `self.workspace` are unchanged afterwards (list them before and after).
  - `test_kathara_view_rejects`:
    - no token: 401;
    - `files` without `lab.conf`: 400;
    - file name `../evil.startup`: 400;
    - `files` as a list: 400;
    - a body of `MAX_BODY_BYTES + 1` bytes (one big startup): 413.

- [ ] **Step 2: Run them to see them fail**

Run: `python -m unittest tests.test_web.ServerTest.test_kathara_view tests.test_web.ServerTest.test_kathara_view_rejects -v`
Expected: FAIL. The 200 assertions get 404 or 405.

- [ ] **Step 3: Add the route `view_kathara(payload: dict = Body(...)) -> dict[str, Any]` in `create_app`.** Check the shape, call `kathara.view_folder`, and map `FolderError` to `HTTPException(400)`. Add the line `POST /api/kathara/view   Katharà lab files -> read-only document, nothing written` to the module docstring.

- [ ] **Step 4: Run the tests to see them pass**, then the whole suite

Run: `python -m unittest discover -s tests -t . -v && python scripts/check.py`
Expected: all PASS, and `check.py` OK.

- [ ] **Step 5: Commit**

```bash
git add src/skf/web/server.py tests/test_web.py
git commit -m "Add POST /api/kathara/view to the editor server"
```

### Task 3: Open a folder and show it read only

**Files:**
- Create: `frontend/src/kathara.ts`
- Modify:
  - `frontend/src/api.ts`;
  - `frontend/src/Dialogs.tsx` (`OpenDialog`);
  - `frontend/src/App.tsx` (`Editor`);
  - `frontend/src/Canvas.tsx` (`CanvasProps`, `<ReactFlow>`);
  - `frontend/src/styles.css`;
  - `docs/editor.md` (section "Saving and generating", the paragraph on **Open**);
  - `src/skf/web/static/` (rebuilt).

**Interfaces:**
- Consumes: `POST /api/kathara/view` (Task 2).
- Produces:
  - `api.viewKathara(folder: string, files: Record<string, string>, paths: string[]) => Promise<{ document: LabDocument; notes: string[] }>`;
  - in `kathara.ts`: `readKatharaFolder(list: FileList) => Promise<{ folder: string; files: Record<string, string>; paths: string[] }>`. It throws `Error("No lab.conf at the top of <folder>: pick the folder that contains lab.conf.")` when there is none.

- [ ] **Step 1: `readKatharaFolder` in `frontend/src/kathara.ts`.**
  - The folder is the first segment of `webkitRelativePath`.
  - `paths` are all relative paths with that segment removed.
  - Only files with exactly one remaining segment, named `lab.conf` or ending in `.startup`, are read with `file.text()`.

- [ ] **Step 2: `api.viewKathara`** in `api.ts`, a `POST` to `/api/kathara/view` through `call`.

- [ ] **Step 3: Open dialog.**
  - `OpenDialog` gets a prop `onOpenFolder: (files: FileList) => void`.
  - Below the project list, add a button "Open Katharà folder…". It clicks a hidden `<input type="file" webkitdirectory multiple>`. Its `onChange` calls `onOpenFolder` when files were chosen, then resets the input value.
  - React types lack `webkitdirectory`: set it with a ref (`input.webkitdirectory = true`), not with a cast attribute.

- [ ] **Step 4: Read-only state in `Editor`.**
  - New state `viewOnly: { folder: string } | null`.
  - `openFolder(files)`:
    1. ask `discardChanges("open a Katharà folder")`;
    2. call `readKatharaFolder`, then `api.viewKathara`;
    3. `load(document, null, null)`, then `setViewOnly({ folder })`;
    4. set `analysis` to `{ revision: 0, valid: true, yaml: "", issues: notes.map(n => ({ severity: "warning", message: n, path: "", line: null, target: { kind: "document" } })), derived: { ports: {}, gateways: {} } }`;
    5. open the Problems drawer if there are notes;
    6. any error is an error toast, and the current document stays as it was.
  - `newLab` and `openProject` call `setViewOnly(null)` after loading.
  - While `viewOnly`:
    - the validation effect returns early (add `viewOnly` to its deps);
    - `dirty` is `false`, so no draft, no beforeunload warning and no "(modified)" title;
    - the keyboard handler ignores Ctrl+S, undo/redo and Delete;
    - the palette is not rendered;
    - Save, Save as, Undo, Redo, Validate, Export YAML and Generate are `disabled`;
    - the status button shows `Read only`;
    - the Inspector is wrapped in `<fieldset disabled className="inspector-readonly">`.
  - `onMove` still runs, so dragging works. It records history, but undo is disabled.

- [ ] **Step 5: Canvas.** Add `readOnly: boolean` to `CanvasProps`. When true, pass `nodesConnectable={false}` and leave out `onConnect`, `onConnectEnd`, `onDrop` and `onDragOver`.

- [ ] **Step 6: Banner.**
  - When `viewOnly`, render under the toolbar, styled like `.draft-banner` (class `readonly-banner`, `role="status"`):
    `Katharà lab <strong>{folder}</strong> – read only. Addresses come from the .startup files; routing is not shown.`
  - The brand file label shows `{folder}/ (Katharà)`.
  - Style `fieldset.inspector-readonly` with no border, margin or padding.

- [ ] **Step 7: Docs.** In `docs/editor.md`, after the paragraph on **Open**, add a short paragraph:
  - **Open Katharà folder…** shows any Katharà lab folder read only: nodes, collision domains, cables and the addresses found in the `.startup` files;
  - the browser asks to upload the folder, but only `lab.conf` and `*.startup` are read;
  - the type of each node is guessed (bridge → switch; FRR/Quagga or `ip_forward` → router; otherwise host);
  - nothing can be saved or generated.

  Also add the endpoint to the API list in that file.

- [ ] **Step 8: Typecheck and build**

Run: `cd frontend && npm run build`
Expected: no TypeScript errors, and the bundle is written to `src/skf/web/static`.

- [ ] **Step 9: Manual check in the browser** (use the `run` skill to start `skaf ui`).
  - Open `labs/Oke`: the switch has two cables, and pc1 shows `10.0.1.11/24`.
  - Open `labs/dos_lab`: routers and LANs appear, and the banner is shown.
  - Check that Save, Generate and the Inspector fields are disabled, that nodes can be dragged and that no `/api/validate` request appears in the network tab.
  - Pick `labs/` itself: the toast says there is no `lab.conf` at the top.
  - Open a YAML project afterwards: editing works again and the banner is gone.
  - Large-folder case: temporarily lower `MAX_BODY_BYTES`, or send a folder with a big startup file. Expect an error toast, with the previous drawing still shown.

- [ ] **Step 10: Full CI set, then commit**

Run: `python -m unittest discover -s tests -t . -v && python scripts/check.py`
Expected: all PASS.

```bash
git add frontend/src src/skf/web/static docs/editor.md
git commit -m "Open a Katharà lab folder read only in the editor"
```
