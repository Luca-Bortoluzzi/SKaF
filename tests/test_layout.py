"""The hierarchical layout of editor documents with Graphviz dot (skf.web.layout)."""

from __future__ import annotations

import copy
import re
import shutil
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from skf.web import layout, project
from tests import ROOT

MISSING = "Graphviz is not installed (sudo apt install graphviz): using the simple layout."
TIMEOUT = "Graphviz took more than 5 s: using the simple layout."
HAS_DOT = shutil.which("dot") is not None


def lab_document(name: str) -> dict:
    text = (ROOT / "configs" / f"{name}.yml").read_text(encoding="utf-8")
    return project.config_to_document(project.load_yaml(text))


def edges(source: str) -> list[tuple[str, str, str]]:
    """(from, to, attributes) for every edge line of a DOT text."""
    return re.findall(r"^\s*(v\d+) -> (v\d+)\s*(\[[^\]]*\])?;", source, flags=re.M)


def vertex_of(vertices: list, kind: str, item_id: str) -> str:
    return next(f"v{index}" for index, (k, i, _, _) in enumerate(vertices) if k == kind and i == item_id)


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skf-layout-"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def script(self, body: str) -> str:
        path = self.tmp / "dot"
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return str(path)

    def test_dot_source_never_contains_names(self):
        document = {
            "nodes": [
                {"id": "n:x", "name": 'a"b -> {c} è', "type": "router", "ports": [{"id": "p0", "network": "l:k", "ip": None}]},
                {"id": "n:y", "name": "plain", "type": "host", "ports": [{"id": "p1", "network": "l:k", "ip": None}]},
            ],
            "networks": [{"id": "l:k", "name": "lan {x}", "kind": "lan", "subnet": None, "capture": False}],
            "layout": {"nodes": {}, "networks": {}},
        }
        source, vertices = layout.dot_source(document)
        for text in ('a"b', "è", "{c}", "lan {x}", "n:x", "l:k"):
            self.assertNotIn(text, source)
        for text in ("v0", "dir=none", "fixedsize=true", "rankdir=TB"):
            self.assertIn(text, source)
        self.assertEqual([(kind, item) for kind, item, _, _ in vertices], [("node", "n:x"), ("node", "n:y"), ("network", "l:k")])

    def test_root_and_orientation(self):
        document = lab_document("dos_lab")
        source, vertices = layout.dot_source(document)
        found = edges(source)
        routers = {node["id"] for node in document["nodes"] if node["type"] == "router"}
        # router neighbours, from the direct links between routers
        neighbours = {router: set() for router in routers}
        for network in document["networks"]:
            attached = [node["id"] for node in document["nodes"] for port in node["ports"] if port.get("network") == network["id"]]
            if network["kind"] == "link" and len(attached) == 2 and set(attached) <= routers:
                neighbours[attached[0]].add(attached[1])
                neighbours[attached[1]].add(attached[0])
        best = max(len(n) for n in neighbours.values())
        candidates = {vertex_of(vertices, "node", r) for r, n in neighbours.items() if len(n) == best}
        roots = {v for v in (f"v{i}" for i in range(len(vertices))) if v in {a for a, _, _ in found} and v not in {b for _, b, _ in found}}
        self.assertEqual(len(roots), 1)
        self.assertTrue(roots <= candidates, (roots, candidates))
        hosts = {vertex_of(vertices, "node", node["id"]) for node in document["nodes"] if node["type"] == "host"}
        self.assertFalse(hosts & {a for a, _, _ in found})
        self.assertTrue(any("constraint=false" in attributes for _, _, attributes in found))

    def test_parse_plain(self):
        text = (
            "graph 1 4 3\n"
            'node v0 1 2.5 1.556 1 "" solid box black lightgrey\n'
            'node v1 2 0.5 2.639 0.389 "" solid box black lightgrey\n'
            "stop\n"
        )
        vertices = [("node", "n:r1", 112, 72), ("network", "l:lan", 190, 28)]
        self.assertEqual(
            layout.parse_plain(text, vertices),
            {"nodes": {"n:r1": {"x": 16, "y": 0}}, "networks": {"l:lan": {"x": 49, "y": 166}}},
        )

    def test_dangling_refs_and_switch_on_lan(self):
        document = {
            "nodes": [
                {"id": "n:h", "name": "h", "type": "host", "ports": [
                    {"id": "a", "network": "?nope", "ip": None},
                    {"id": "b", "network": None, "switch": "n:ghost", "ip": None},
                ]},
                {"id": "n:s", "name": "s", "type": "switch", "ports": [{"id": "c", "network": "l:x"}]},
                {"id": "n:r", "name": "r", "type": "router", "ports": [{"id": "d", "network": "l:x", "ip": None}]},
            ],
            "networks": [{"id": "l:x", "name": "x", "kind": "lan", "subnet": None, "capture": False}],
            "layout": {"nodes": {}, "networks": {}},
        }
        source, vertices = layout.dot_source(document)
        pairs = {frozenset((a, b)) for a, b, _ in edges(source)}
        switch, lan, host = (vertex_of(vertices, "node", "n:s"), vertex_of(vertices, "network", "l:x"),
                             vertex_of(vertices, "node", "n:h"))
        self.assertIn(frozenset((switch, lan)), pairs)
        self.assertFalse(any(host in pair for pair in pairs))

    def test_empty_and_single_host(self):
        empty = {"nodes": [], "networks": [], "layout": {"nodes": {}, "networks": {}}}
        lonely = {"nodes": [{"id": "n:h", "name": "h", "type": "host", "ports": []}], "networks": [],
                  "layout": {"nodes": {}, "networks": {}}}
        for document in (empty, lonely):
            with self.subTest(nodes=len(document["nodes"])):
                result = layout.arrange(document)
                self.assertIn(result["engine"], ("dot", "rows"))
                self.assertEqual(set(document["layout"]["nodes"]), {node["id"] for node in document["nodes"]})

    def test_missing_dot_falls_back(self):
        document = lab_document("dos_lab")
        with mock.patch("skf.web.layout.shutil.which", return_value=None):
            result = layout.arrange(document)
        self.assertEqual(result, {"engine": "rows", "note": MISSING})
        self.assertEqual(document["layout"], project.auto_layout(document))

    def test_failing_dot_falls_back(self):
        fake = self.script("echo boom >&2\nexit 3")
        document = lab_document("multi_AS")
        with mock.patch("skf.web.layout.shutil.which", return_value=fake):
            result = layout.arrange(document)
        self.assertEqual(result, {"engine": "rows", "note": "Graphviz failed (boom): using the simple layout."})
        self.assertEqual(document["layout"], project.auto_layout(document))

    def test_undecodable_output_falls_back(self):
        fake = self.script("printf '\\377\\376 bad\\n' >&2\nprintf '\\377\\376'\nexit 1")
        document = lab_document("multi_AS")
        with mock.patch("skf.web.layout.shutil.which", return_value=fake):
            result = layout.arrange(document)
        self.assertEqual(result["engine"], "rows")
        self.assertTrue(result["note"].startswith("Graphviz failed ("), result["note"])
        self.assertEqual(document["layout"], project.auto_layout(document))

    def test_unexpected_error_falls_back(self):
        document = lab_document("multi_AS")
        with mock.patch("skf.web.layout.dot_source", side_effect=RuntimeError("surprise")):
            result = layout.arrange(document)
        self.assertEqual(result, {"engine": "rows", "note": "Graphviz failed (surprise): using the simple layout."})

    def test_root_without_routers_is_a_switch_or_lan(self):
        # h has two cables, as many as the switch: the switch must still be the root
        document = {
            "nodes": [
                {"id": "n:h", "name": "h", "type": "host", "ports": [
                    {"id": "a", "network": None, "switch": "n:s", "ip": None},
                    {"id": "b", "network": "l:x", "ip": None},
                ]},
                {"id": "n:s", "name": "s", "type": "switch", "ports": [{"id": "c", "connect": "n:h"}, {"id": "d", "connect": "n:g"}]},
                {"id": "n:g", "name": "g", "type": "host", "ports": [{"id": "e", "network": None, "switch": "n:s", "ip": None}]},
                {"id": "n:k", "name": "k", "type": "host", "ports": [{"id": "f", "network": "l:x", "ip": None}]},
            ],
            "networks": [{"id": "l:x", "name": "x", "kind": "lan", "subnet": None, "capture": False}],
            "layout": {"nodes": {}, "networks": {}},
        }
        source, vertices = layout.dot_source(document)
        found = edges(source)
        roots = {a for a, _, _ in found} - {b for _, b, _ in found}
        self.assertNotIn(vertex_of(vertices, "node", "n:h"), roots)
        self.assertTrue(roots <= {vertex_of(vertices, "node", "n:s"), vertex_of(vertices, "network", "l:x")}, roots)

    def test_slow_dot_falls_back(self):
        fake = self.script("exec sleep 3")
        document = lab_document("multi_AS")
        started = time.monotonic()
        with mock.patch("skf.web.layout.shutil.which", return_value=fake):
            result = layout.arrange(document, timeout=0.3)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(result, {"engine": "rows", "note": TIMEOUT})

    @unittest.skipUnless(HAS_DOT, "Graphviz (dot) is not installed")
    def test_warnings_on_stderr_are_ignored(self):
        fake = self.script(f'"{shutil.which("dot")}" "$@"\necho "Warning: x" >&2\nexit 0')
        document = lab_document("multi_AS")
        with mock.patch("skf.web.layout.shutil.which", return_value=fake):
            result = layout.arrange(document)
        self.assertEqual(result, {"engine": "dot", "note": None})


@unittest.skipUnless(HAS_DOT, "Graphviz (dot) is not installed")
class DotLayoutTest(unittest.TestCase):
    def test_dos_lab_is_hierarchical(self):
        document = lab_document("dos_lab")
        source, vertices = layout.dot_source(document)
        found = edges(source)
        root_vertex = next(v for v in {a for a, _, _ in found} if v not in {b for _, b, _ in found})
        root = vertices[int(root_vertex[1:])][1]
        result = layout.arrange(document)
        self.assertEqual(result, {"engine": "dot", "note": None})
        positions = document["layout"]
        lans = [n["id"] for n in document["networks"] if n["kind"] == "lan"]
        hosts = [n["id"] for n in document["nodes"] if n["type"] == "host"]
        self.assertEqual(set(positions["nodes"]), {n["id"] for n in document["nodes"]})
        self.assertEqual(set(positions["networks"]), set(lans))
        top = positions["nodes"][root]["y"]
        lowest_lan = max(positions["networks"][lan]["y"] for lan in lans)
        self.assertTrue(all(top < positions["networks"][lan]["y"] for lan in lans))
        # each host sits below the LAN it is on
        for node in document["nodes"]:
            if node["type"] != "host":
                continue
            for port in node["ports"]:
                if port.get("network") in positions["networks"]:
                    self.assertGreater(positions["nodes"][node["id"]]["y"], positions["networks"][port["network"]]["y"])
        self.assertLessEqual(lowest_lan, max(positions["nodes"][h]["y"] for h in hosts))

    def test_deterministic(self):
        first, second = lab_document("dos_lab"), lab_document("dos_lab")
        layout.arrange(first)
        layout.arrange(second)
        self.assertEqual(first["layout"], second["layout"])

    def test_keeps_viewport(self):
        document = lab_document("multi_AS")
        document["layout"]["viewport"] = {"x": 1, "y": 2, "zoom": 0.5}
        layout.arrange(copy.deepcopy(document))
        layout.arrange(document)
        self.assertEqual(document["layout"]["viewport"], {"x": 1, "y": 2, "zoom": 0.5})


if __name__ == "__main__":
    unittest.main()
