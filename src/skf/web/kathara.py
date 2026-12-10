"""A Katharà lab folder as a read-only editor document.

Only ``lab.conf`` and the ``<node>.startup`` files are read, as texts the
browser sent; the disk is never touched. ``lab.conf`` gives the nodes, their
collision domains, images and ``sysctl`` forwarding. The startup files give the node type (a bridge
makes a switch; FRR, Quagga or forwarding make a router) and the first address
of each interface. Routing, static routes and gateways are not read.

The document has the shape of ``project.config_to_document`` and is laid out
with ``project.auto_layout``. Lines of ``lab.conf`` that cannot be read become
notes for the user, never silent gaps.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from skf.web.project import auto_layout

LAB_INFO = {
    "LAB_DESCRIPTION": "description",
    "LAB_VERSION": "version",
    "LAB_AUTHOR": "author",
    "LAB_EMAIL": "email",
    "LAB_WEB": "web",
}

_NODE_LINE = re.compile(r"^(?P<node>[^\s\[\]=]+)\[(?P<key>[^\]]+)\]\s*=\s*(?P<value>.*)$")
_LAB_LINE = re.compile(r"^(?P<key>LAB_[A-Z_]+)\s*=\s*(?P<value>.*)$")
_SWITCH = re.compile(r"type\s+bridge|brctl\s+addbr|ovs-vsctl\s+add-br")
_ROUTER = re.compile(
    r"\b(frr|quagga|zebra|ospfd|bgpd|ripd|bird)\b|ip_forward\s*=\s*1|forwarding\s*=\s*1"
    r"|echo\s+1\s*>\s*/proc/sys/net/ipv4/(ip_forward|conf/\S+/forwarding)"
)
_CIDR = re.compile(r"^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$")
_IFCONFIG = re.compile(
    r"\bifconfig\s+(?P<dev>eth\d+)\s+(?P<ip>\d{1,3}(?:\.\d{1,3}){3})(?:/(?P<len>\d{1,2}))?"
    r"(?:.*\bnetmask\s+(?P<mask>\d{1,3}(?:\.\d{1,3}){3}))?"
)
_STARTUP_NAME = re.compile(r"^[^/\\]+\.startup$")
SHARED_STARTUP = "shared.startup"  # Katharà runs it on every device: not a node
MAX_INTERFACE = 1023  # a larger ethN is a mistake (or a trap): it would make millions of ports


class FolderError(ValueError):
    """The files sent are not a Katharà lab folder the editor can show."""


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _check_names(files: Mapping[str, str]) -> None:
    if "lab.conf" not in files:
        raise FolderError("not a Katharà lab: lab.conf is missing")
    for name in files:
        if name == "lab.conf":
            continue
        if not _STARTUP_NAME.match(name) or ".." in name:
            raise FolderError(f"unexpected file {name!r}: only lab.conf and <node>.startup are read")


@dataclass
class _LabConf:
    interfaces: dict[str, dict[int, str]] = field(default_factory=dict)  # node -> ethN -> collision domain
    images: dict[str, str] = field(default_factory=dict)
    info: dict[str, str] = field(default_factory=dict)
    domains: list[str] = field(default_factory=list)  # in order of first appearance
    forwarding: set[str] = field(default_factory=set)  # nodes with node[sysctl]="net.ipv4.ip_forward=1"
    notes: list[str] = field(default_factory=list)


def _read_lab_conf(text: str) -> _LabConf:
    conf = _LabConf()
    interfaces, domains, notes = conf.interfaces, conf.domains, conf.notes
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip().strip("\r")
        if not line or line.startswith("#"):
            continue
        match = _NODE_LINE.match(line)
        if match:
            name, key, value = match["node"], match["key"].strip(), _unquote(match["value"])
            node = interfaces.setdefault(name, {})
            if key.isdigit():
                index = int(key)
                if index > MAX_INTERFACE:
                    notes.append(f"lab.conf line {number}: interface number {index} is too large, line skipped")
                    continue
                domain = value.split("/", 1)[0]
                if index in node:
                    notes.append(f"lab.conf line {number}: {name}[{index}] repeated, the last one is shown")
                node[index] = domain
                if domain not in domains:
                    domains.append(domain)
            elif key == "image":
                conf.images[name] = value
            elif key == "sysctl" and _ROUTER.search(value):
                conf.forwarding.add(name)
            continue
        match = _LAB_LINE.match(line)
        if match:
            if match["key"] in LAB_INFO:
                conf.info[LAB_INFO[match["key"]]] = _unquote(match["value"])
            continue
        notes.append(f"lab.conf line {number}: not understood: {line}")
    return conf


def _without_comments(startup: str) -> str:
    return "\n".join(line for line in startup.splitlines() if not line.lstrip().startswith("#"))


def _node_type(name: str, startup: str, paths: Sequence[str], forwarding: bool) -> str:
    startup = _without_comments(startup)
    if _SWITCH.search(startup):
        return "switch"
    if forwarding or _ROUTER.search(startup) or any(path.startswith((f"{name}/etc/frr/", f"{name}/etc/quagga/")) for path in paths):
        return "router"
    return "host"


def _addresses(startup: str) -> dict[int, str]:
    """The first address written for each ethN in a startup file."""
    found: dict[int, str] = {}
    for raw in startup.splitlines():
        line = raw.strip()
        tokens = line.split()
        if tokens and tokens[0] == "ip" and "add" in tokens and "dev" in tokens:
            verb = tokens.index("add")
            if any(token in ("a", "addr", "address") for token in tokens[1:verb]):
                cidr = next((token for token in tokens[verb + 1:] if _CIDR.match(token)), None)
                dev_at = tokens.index("dev") + 1
                device = tokens[dev_at] if dev_at < len(tokens) else ""
                if cidr and re.fullmatch(r"eth\d+", device):
                    found.setdefault(int(device[3:]), cidr)
            continue
        match = _IFCONFIG.search(line)
        if match:
            address = match["ip"]
            if match["len"]:
                address += f"/{match['len']}"
            elif match["mask"]:
                try:
                    length = ipaddress.IPv4Network("0.0.0.0/" + match["mask"]).prefixlen
                    address += f"/{length}"
                except ValueError:
                    pass  # a netmask that is not one: the bare address is still worth showing
            found.setdefault(int(match["dev"][3:]), address)
    return found


def view_folder(folder: str, files: Mapping[str, str], paths: Sequence[str]) -> tuple[dict[str, Any], list[str]]:
    """The document for a Katharà lab folder, and notes on what could not be read.

    ``files`` maps ``lab.conf`` and ``<node>.startup`` to their texts; ``paths``
    are the folder's relative paths (``/`` separators), used to find routers by
    their ``etc/frr`` or ``etc/quagga`` folders.
    """
    _check_names(files)
    conf = _read_lab_conf(files["lab.conf"])
    interfaces, domains, notes = conf.interfaces, conf.domains, conf.notes
    for name in files:
        if name not in ("lab.conf", SHARED_STARTUP):
            interfaces.setdefault(name[: -len(".startup")], {})
    if not interfaces:
        notes.append("lab.conf lists no nodes")

    startup = {name: files.get(f"{name}.startup", "") for name in interfaces}
    types = {name: _node_type(name, startup[name], paths, name in conf.forwarding) for name in interfaces}
    node_id = {name: f"n:{name}" for name in interfaces}

    members: dict[str, list[tuple[str, int]]] = {domain: [] for domain in domains}
    for name, cables in interfaces.items():
        for index, domain in cables.items():
            members[domain].append((name, index))

    # What each interface is cabled to: a switch port, a network, or nothing.
    cable: dict[tuple[str, int], dict[str, Any]] = {}
    networks = []
    for domain in domains:
        attached = members[domain]
        switches = [item for item in attached if types[item[0]] == "switch"]
        if switches and len(attached) == 2:
            (a, a_index), (b, b_index) = attached
            cable[(a, a_index)] = {"peer": b}
            cable[(b, b_index)] = {"peer": a}
            continue
        if switches and len(attached) == 1:
            cable[attached[0]] = {"peer": None}
            continue
        kind = "link" if len(attached) == 2 else "lan"
        networks.append({"id": f"l:{domain}", "name": domain, "kind": kind, "subnet": None, "capture": False})
        for item in attached:
            cable[item] = {"network": f"l:{domain}"}

    nodes = []
    for name, cables in interfaces.items():
        is_switch = types[name] == "switch"
        addresses = {} if is_switch else _addresses(startup[name])
        ports = []
        for index in range(max(cables, default=-1) + 1):
            port: dict[str, Any] = {"id": f"{node_id[name]}:p{index}"}
            where = cable.get((name, index), {}) if index in cables else {}
            peer = where.get("peer")
            if is_switch:
                if "network" in where:
                    port["network"] = where["network"]
                else:
                    port["connect"] = node_id[peer] if peer else None
            elif peer is not None and types[peer] == "switch":
                port.update(network=None, switch=node_id[peer], ip=addresses.get(index))
            else:
                port.update(network=where.get("network"), ip=addresses.get(index))
            ports.append(port)
        node: dict[str, Any] = {"id": node_id[name], "name": name, "type": types[name], "ports": ports}
        if name in conf.images:
            node["image"] = conf.images[name]
        nodes.append(node)

    document: dict[str, Any] = {
        "version": 1,
        "revision": 0,
        "lab": {"name": folder, **conf.info},
        "addressing": {},
        "networks": networks,
        "nodes": nodes,
    }
    document["layout"] = auto_layout(document)
    return document, notes
