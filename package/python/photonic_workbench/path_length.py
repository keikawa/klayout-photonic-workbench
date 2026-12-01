# SPDX-License-Identifier: MPL-2.0
"""Physical path measurements on the existing optical connectivity graph.

PCell-supplied paths describe reciprocal internal traversals. Lengths are local
centerline or component reference lengths in um. This module neither infers
optical delay nor guesses multiport topology.
"""
from collections import defaultdict
import math
from .path_traces import validate_trace, reversed_trace


def ref_key(ref):
    return ref["component"], ref["port"]


class PathGraph:
    def __init__(self, result):
        if not result["valid"]:
            errors = [i["message"] for i in result["diagnostics"] if i["severity"] == "error"]
            raise ValueError("Resolve connectivity errors before measuring:\n" + "\n".join(errors[:5]))
        self.components = {c["component_id"]: c for c in result["components"]}
        ports = {(c["component_id"], p["name"]): p for c in result["components"]
                 for p in c["ports"] if p["port_type"] == "optical"}
        self.nodes = {key: key for key in ports}
        # A connected pair is one measurement position. Clicking the joint must
        # not require choosing between two coincident, equivalent ports.
        for net in result["nets"]:
            keys = [ref_key(r) for r in net["ports"]]
            node = min(keys)
            for key in keys:
                self.nodes[key] = node
        self.ports, self.members = {}, defaultdict(list)
        for key, port in ports.items():
            node = self.nodes[key]
            self.ports[node] = port
            self.members[node].append(key)
        self.edges = defaultdict(list)
        self.undefined = []
        for comp in result["components"]:
            cid = comp["component_id"]
            names = {p["name"] for p in comp["ports"] if p["port_type"] == "optical"}
            paths = comp.get("paths")
            if paths is None or paths == []:
                if len(names) >= 2:
                    self.undefined.append(cid)
                paths = []
            if not isinstance(paths, list):
                raise ValueError("Invalid path definitions: " + cid)
            seen = set()
            for path in paths:
                if not isinstance(path, dict):
                    raise ValueError("Invalid path definition: " + cid)
                pair, kind, length = path.get("ports"), path.get("kind"), path.get("length_um")
                if (not isinstance(pair, (list, tuple)) or len(pair) != 2
                        or not all(isinstance(p, str) and p in names for p in pair)
                        or pair[0] == pair[1] or tuple(sorted(pair)) in seen):
                    raise ValueError("Invalid or duplicate path ports: " + cid)
                seen.add(tuple(sorted(pair)))
                if kind not in ("waveguide", "component"):
                    raise ValueError("Invalid path kind: " + cid)
                if length is not None:
                    if (isinstance(length, bool) or not isinstance(length, (int, float))
                            or not math.isfinite(length) or length < 0):
                        raise ValueError("Invalid physical path length: " + cid)
                    length *= comp["placement"]["magnification"]
                a, b = (self.nodes[(cid, name)] for name in pair)
                edge = dict(component=cid, ports=list(pair), kind=kind, length_um=length)
                reverse = dict(edge, ports=list(reversed(pair)))
                if "trace" in path:
                    validate_trace(path["trace"])
                    edge["trace"] = path["trace"]
                    reverse["trace"] = reversed_trace(path["trace"])
                self.edges[a].append((b, edge))
                self.edges[b].append((a, reverse))

    def paths_between(self, start, end, limit=32, budget=20000):
        """Return simple paths and an explicit search-limit flag, never a guess.

        A component is traversed once per path: composing several transfers
        inside one MMI would invent routes. Resonator round trips belong to a
        circuit model, not to this geometric ruler.
        """
        start, end = self.nodes.get(start, start), self.nodes.get(end, end)
        if start not in self.ports or end not in self.ports:
            raise ValueError("A selected port no longer exists. Select it again.")
        pending = [(start, [], frozenset([start]), frozenset())]
        paths, visited = [], 0
        while pending and visited < budget and len(paths) < limit:
            node, path, nodes, components = pending.pop()
            visited += 1
            if node == end:
                paths.append(path)
                continue
            for other, edge in reversed(self.edges[node]):
                cid = edge["component"]
                if other not in nodes and cid not in components:
                    pending.append((other, path + [edge], nodes | {other}, components | {cid}))
        return paths, bool(pending)


def measurement(path):
    missing = [edge for edge in path if edge["length_um"] is None]
    return dict(length_um=None if missing else math.fsum(edge["length_um"] for edge in path),
                complete=not missing, missing=missing, segments=path)
