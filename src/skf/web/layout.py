"""A hierarchical layout for editor documents, computed by Graphviz ``dot``.

The document's nodes and LANs become the vertices of a ``dot`` digraph,
oriented away from a root router (the one with the most router neighbours) in
each connected part, so that routers come first, then LANs and switches, then
hosts. Vertices are named ``v0``, ``v1``…: no name from the lab ever reaches
``dot``. Each vertex has roughly the size of its card on the canvas.

``dot`` is looked up on PATH and run without a shell, with a timeout. When it
is missing, fails or is too slow, ``arrange`` falls back to the simple row
layout (``project.auto_layout``) and returns a note saying why; the editor
shows it. Nothing is written to disk.
"""

from __future__ import annotations

import shutil
import subprocess
from collections import deque
from typing import Any

from skf.web.project import auto_layout

DOT_TIMEOUT = 5.0
POINTS = 72  # Graphviz works in inches; the canvas in pixels at 72 per inch

NOTE_MISSING = "Graphviz is not installed (sudo apt install graphviz): using the simple layout."
NOTE_TIMEOUT = "Graphviz took more than 5 s: using the simple layout."

Vertex = tuple[str, str, int, int]  # (kind "node" | "network", document id, width px, height px)


def _failed(reason: str) -> str:
    return f"Graphviz failed ({reason}): using the simple layout."


def vertex_size(kind: str, item: dict[str, Any], members: int) -> tuple[int, int]:
    """Canvas pixels of a device card or a LAN bar (as drawn by Canvas.tsx)."""
    if kind == "node":
        return max(112, 30 + 44 * len(item.get("ports", []))), 72
    return min(300, 190 + max(0, members - 2) * 15), 28


def _graph(document: dict[str, Any]) -> tuple[list[Vertex], list[tuple[int, int]]]:
    """Vertices and undirected edges (vertex indexes), dangling references skipped."""
    nodes = document.get("nodes", [])
    lans = [network for network in document.get("networks", []) if network.get("kind", "lan") == "lan"]
    links = {network["id"] for network in document.get("networks", []) if network.get("kind") == "link"}
    node_index = {node["id"]: index for index, node in enumerate(nodes)}
    lan_index = {lan["id"]: len(nodes) + index for index, lan in enumerate(lans)}
    types = {node["id"]: node.get("type", "host") for node in nodes}

    edges: list[tuple[int, int]] = []
    lan_members: dict[str, int] = {lan_id: 0 for lan_id in lan_index}
    link_members: dict[str, list[int]] = {link: [] for link in links}
    for node in nodes:
        here = node_index[node["id"]]
        for port in node.get("ports", []):
            network = port.get("network")
            if network in lan_index:
                edges.append((here, lan_index[network]))
                lan_members[network] += 1
            elif network in link_members:
                link_members[network].append(here)
            switch = port.get("switch")
            if switch in node_index and types[switch] == "switch":
                edges.append((here, node_index[switch]))
            peer = port.get("connect")
            if types[node["id"]] == "switch" and peer in node_index and types[peer] == "switch" and node["id"] < peer:
                edges.append((here, node_index[peer]))
    for members in link_members.values():
        if len(members) == 2:
            edges.append((members[0], members[1]))

    vertices: list[Vertex] = [("node", node["id"], *vertex_size("node", node, 0)) for node in nodes]
    vertices += [("network", lan["id"], *vertex_size("network", lan, lan_members[lan["id"]])) for lan in lans]
    return vertices, edges


def _depths(vertices: list[Vertex], edges: list[tuple[int, int]], routers: set[int], hubs: set[int]) -> dict[int, int]:
    """Breadth-first depth of every vertex from the root of its connected part.

    The root is a router; in a part without routers, a switch or LAN (``hubs``);
    only a part of hosts alone is rooted at a host.
    """
    neighbours: dict[int, list[int]] = {index: [] for index in range(len(vertices))}
    for a, b in edges:
        neighbours[a].append(b)
        neighbours[b].append(a)
    depth: dict[int, int] = {}
    for start in range(len(vertices)):
        if start in depth:
            continue
        part, queue = {start}, deque([start])
        while queue:
            for other in neighbours[queue.popleft()]:
                if other not in part:
                    part.add(other)
                    queue.append(other)
        candidates = sorted(part & routers) or sorted(part & hubs) or sorted(part)
        root = min(candidates, key=lambda v: (-sum(1 for n in neighbours[v] if n in routers), -len(neighbours[v]), v))
        depth[root] = 0
        queue = deque([root])
        while queue:
            current = queue.popleft()
            for other in neighbours[current]:
                if other not in depth:
                    depth[other] = depth[current] + 1
                    queue.append(other)
    return depth


def dot_source(document: dict[str, Any]) -> tuple[str, list[Vertex]]:
    """The ``dot`` digraph of a document, and what each ``vN`` stands for."""
    vertices, edges = _graph(document)
    types = [document["nodes"][index].get("type") if kind == "node" else "lan"
             for index, (kind, _, _, _) in enumerate(vertices)]
    routers = {index for index, kind in enumerate(types) if kind == "router"}
    hubs = {index for index, kind in enumerate(types) if kind in ("switch", "lan")}
    depth = _depths(vertices, edges, routers, hubs)
    lines = [
        "digraph lab {",
        "  graph [rankdir=TB nodesep=0.5 ranksep=1.1];",
        '  node [shape=box fixedsize=true label=""];',
        "  edge [dir=none];",
    ]
    for index, (_, _, width, height) in enumerate(vertices):
        lines.append(f"  v{index} [width={width / POINTS:.3f} height={height / POINTS:.3f}];")
    for a, b in edges:
        if depth[a] == depth[b]:
            lines.append(f"  v{a} -> v{b} [constraint=false];")
        elif depth[a] < depth[b]:
            lines.append(f"  v{a} -> v{b};")
        else:
            lines.append(f"  v{b} -> v{a};")
    lines.append("}")
    return "\n".join(lines) + "\n", vertices


def parse_plain(text: str, vertices: list[Vertex]) -> dict[str, dict[str, dict[str, int]]]:
    """Top-left canvas positions from ``dot -Tplain`` output (y grows downwards)."""
    height = None
    positions: dict[str, dict[str, dict[str, int]]] = {"nodes": {}, "networks": {}}
    for line in text.splitlines():
        tokens = line.split()
        if not tokens:
            continue
        if tokens[0] == "graph":
            height = float(tokens[3])
        elif tokens[0] == "node":
            if height is None:
                raise ValueError("no graph line before the nodes")
            kind, item, width, tall = vertices[int(tokens[1][1:])]
            x, y = float(tokens[2]) * POINTS, (height - float(tokens[3])) * POINTS
            table = positions["nodes" if kind == "node" else "networks"]
            table[item] = {"x": round(x - width / 2), "y": round(y - tall / 2)}
    missing = len(vertices) - len(positions["nodes"]) - len(positions["networks"])
    if missing:
        raise ValueError(f"{missing} elements have no position")
    return positions


def hierarchical_layout(document: dict[str, Any], timeout: float = DOT_TIMEOUT) -> tuple[dict | None, str | None]:
    """``(positions, None)``, or ``(None, note)`` when Graphviz cannot be used."""
    program = shutil.which("dot")
    if program is None:
        return None, NOTE_MISSING
    source, vertices = dot_source(document)
    if not vertices:
        return {"nodes": {}, "networks": {}}, None
    try:
        # errors="replace": a message dot prints in another encoding must not escape the fallback
        done = subprocess.run([program, "-Tplain"], input=source, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, NOTE_TIMEOUT
    except OSError as exc:
        return None, _failed(str(exc))
    if done.returncode != 0:
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        return None, _failed(lines[-1].strip() if lines else f"exit {done.returncode}")
    try:
        return parse_plain(done.stdout, vertices), None
    except (ValueError, IndexError) as exc:
        return None, _failed(f"unreadable output: {exc}")


def arrange(document: dict[str, Any], timeout: float = DOT_TIMEOUT) -> dict[str, Any]:
    """Lay the document out (in place, keeping its viewport); say which engine did it and why."""
    try:
        positions, note = hierarchical_layout(document, timeout)
    except Exception as exc:  # noqa: BLE001 - no Graphviz problem may stop a lab from opening
        positions, note = None, _failed(str(exc))
    engine = "dot"
    if positions is None:
        positions, engine = auto_layout(document), "rows"
    viewport = (document.get("layout") or {}).get("viewport")
    document["layout"] = {"nodes": positions["nodes"], "networks": positions["networks"]}
    if viewport is not None:
        document["layout"]["viewport"] = viewport
    return {"engine": engine, "note": note}
