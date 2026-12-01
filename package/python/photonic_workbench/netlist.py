# SPDX-License-Identifier: MPL-2.0
"""Port-based optical connectivity and deterministic, atomic file exports."""
from collections import defaultdict
import csv
import io
import json
import math
import os
from pathlib import Path
import tempfile


def connect_ports(components, external, tolerance, issues):
    endpoints, eligible = [], []

    def issue(code, message, refs, severity="error"):
        issues.append(dict(severity=severity, code=code, message=message, ports=refs))

    def ref(comp, port):
        return dict(component=comp["component_id"], port=port["name"])

    def pair(port):
        return port["layer"]["layer"], port["layer"]["datatype"]

    def distance(a, b):
        return math.hypot(a["center"]["x"] - b["center"]["x"], a["center"]["y"] - b["center"]["y"])

    def angle_error(a, b, expected):
        return abs((a["angle_deg"] - b["angle_deg"] - expected + 180) % 360 - 180)

    # The DBU is a rounding tolerance, not an adjustable gap-closing distance.
    limit = tolerance + max(1e-12, tolerance * 1e-9)
    for comp in components:
        counts = defaultdict(int)
        for port in comp["ports"]:
            counts[port["name"]] += 1
        for port in comp["ports"]:
            endpoint = ref(comp, port)
            index = len(endpoints)
            endpoints.append((endpoint, port))
            if not port["name"] or counts[port["name"]] > 1:
                issue("invalid_port_name", "Port names must be nonempty and unique within a component.", [endpoint])
            elif port["source"] != "metadata":
                issue("legacy_port", "Legacy port helpers cannot establish a reliable netlist. Regenerate the PCell or supply port metadata.", [endpoint])
            elif port["port_type"] == "optical":
                eligible.append(index)
            elif port["port_type"] != "vertical":
                issue("unsupported_port_type", "Only in-plane optical connections are extracted; this port is retained as open.", [endpoint], "warning")

    # Build proximity groups before pairing: three coincident ports must never
    # turn into a seemingly valid pair plus one unexplained open port.
    buckets, neighbors = defaultdict(list), defaultdict(set)
    for index in eligible:
        _, port = endpoints[index]
        x, y = (math.floor(port["center"][axis] / (2 * limit)) for axis in ("x", "y"))
        layer = pair(port)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for other in buckets.get((layer, x + dx, y + dy), ()):
                    if distance(port, endpoints[other][1]) <= limit:
                        neighbors[index].add(other)
                        neighbors[other].add(index)
        buckets[(layer, x, y)].append(index)
    visited, connected, nets = set(), set(), []
    for index in eligible:
        if index in visited:
            continue
        group, pending = set(), [index]
        while pending:
            current = pending.pop()
            if current in group:
                continue
            group.add(current)
            pending.extend(neighbors[current] - group)
        visited.update(group)
        if len(group) == 1:
            continue
        members = sorted(group)
        refs = [endpoints[i][0] for i in members]
        if len(group) != 2:
            issue("ambiguous_connection", "More than two optical ports coincide; no connection was guessed.", refs)
            continue
        a, b = (endpoints[i][1] for i in members)
        if refs[0]["component"] == refs[1]["component"]:
            issue("self_connection", "Two ports of the same component coincide.", refs)
        elif abs(a["width"] - b["width"]) > limit:
            issue("width_mismatch", "Coincident ports have different widths.", refs)
        elif angle_error(a, b, 180) > 0.001:
            issue("direction_mismatch", "Coincident ports do not face each other.", refs)
        else:
            nets.append(dict(name="n%d" % (len(nets) + 1), ports=refs))
            connected.update(group)

    # Only explicitly declared top-cell ports become external interfaces.
    # An ordinary dangling port remains open, not an invented input/output.
    external_ports, used, names = [], set(), set()
    for port in external:
        name = port["name"]
        item = dict(port, connection=None)
        external_ports.append(item)
        if not name or name in names or port["source"] != "metadata":
            issue("invalid_external_port", "External port name/metadata is missing or duplicated: " + name, [])
            continue
        names.add(name)
        matches = [i for i, (_, p) in enumerate(endpoints)
                   if pair(p) == pair(port) and p["port_type"] == port["port_type"]
                   and distance(p, port) <= limit]
        if len(matches) != 1:
            issue("unresolved_external_port", "External port must identify one component port: " + name, [endpoints[i][0] for i in matches])
            continue
        i = matches[0]
        endpoint, p = endpoints[i]
        if (i in connected or i in used or abs(p["width"] - port["width"]) > limit
                or angle_error(p, port, 0) > .001):
            issue("invalid_external_connection", "External port does not match a unique free component interface: " + name, [endpoint])
            continue
        used.add(i)
        item["connection"] = endpoint
    return nets, [e for i, (e, _) in enumerate(endpoints) if i not in connected and i not in used], external_ports


def write_export(result, filename, kind="netlist"):
    """Serialize first, then atomically replace one file. Failure preserves it."""
    if kind == "netlist":
        if not result["valid"]:
            raise ValueError("Resolve extraction errors before exporting a netlist.")
        text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    elif kind == "components":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["component_id", "component", "cell", "domains", "params_json", "placement_json", "ports_json"])
        for comp in result["components"]:
            writer.writerow([comp["component_id"], comp["component"], comp["cell"], ";".join(comp["domains"]),
                *(json.dumps(comp[k], ensure_ascii=False, sort_keys=True, allow_nan=False) for k in ("params", "placement", "ports"))])
        text = output.getvalue()
    elif kind == "report":
        text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    else:
        raise ValueError("Unknown export format: " + str(kind))
    target = Path(filename)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=target.parent,
                                         prefix="." + target.name + ".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
