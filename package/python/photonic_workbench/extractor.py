# SPDX-License-Identifier: MPL-2.0
"""Read logical components without changing the layout or its libraries."""
import json
import math
from urllib.parse import quote
import pya

from .layer_conventions import SYSTEM_LAYERS
from .ports import read_ports, REMOVED_KEY
from .component_records import read_records, is_component


def _shapes(cell, pair):
    index = cell.layout().find_layer(*pair)
    return () if index is None else cell.shapes(index).each()


def _xy(point):
    return {"x": float(point.x), "y": float(point.y)}


def _record(record):
    value = json.loads(record[0])
    if (not isinstance(value, dict) or value.get("version") != 1
            or not isinstance(value.get("component"), str) or not value["component"].strip()
            or not isinstance(value.get("domains"), list)
            or not all(isinstance(d, str) for d in value["domains"])
            or not isinstance(value.get("params"), dict)):
        raise ValueError("Expected a component v1 object with component, domains and params.")
    # Python's JSON decoder accepts NaN/Infinity, but export must be strict JSON.
    json.dumps(value, allow_nan=False)
    position = value.get("position", {"x": 0., "y": 0.})
    if (not isinstance(position, dict) or not all(isinstance(position.get(k), (int, float))
            and math.isfinite(position[k]) for k in ("x", "y"))):
        raise ValueError("Invalid component position.")
    return value


class Extractor:
    def __init__(self, process, get_active_context):
        self.process = process
        self.get_active_context = get_active_context
        self.domains = {layer.pair("core"): layer.name for layer in process.waveguides}

    def _ports(self, cell, transform):
        result = []
        for port in read_ports(cell):
            t = transform * port.trans
            pair = (port.layer.layer, port.layer.datatype)
            values = (t.disp.x, t.disp.y, t.angle, port.width, transform.mag)
            if (not all(math.isfinite(v) for v in values) or port.width <= 0
                    or transform.mag <= 0 or any(n < 0 or n > 65535 for n in pair)
                    or not isinstance(port.name, str) or not port.name
                    or not isinstance(port.port_type, str) or not port.port_type):
                raise ValueError("Invalid port name, type, position or width.")
            result.append(dict(name=port.name, domain=self.domains.get(pair, "L%dD%d" % pair),
                layer=dict(layer=pair[0], datatype=pair[1]), center=_xy(t.disp),
                width=port.width * transform.mag, angle_deg=t.angle % 360,
                port_type=port.port_type, source="metadata"))
            if "pwb_path_length" in port.info and port.info.get("pwb_direction") != "outward":
                result[-1]["source"] = "legacy"
        if result or cell.meta_info_value(REMOVED_KEY):
            return result
        # Keep old GDS readable as an inventory. Helpers alone do not establish
        # trustworthy port identities/types for a valid netlist.
        texts = [s.dtext for s in _shapes(cell, SYSTEM_LAYERS["system.text"]) if s.is_text()]
        for wg in self.process.waveguides:
            for shape in _shapes(cell, wg.pair("port")):
                if not shape.is_path():
                    continue
                path = shape.dpath
                pts = list(path.each_point())
                if len(pts) < 2 or pts[0] == pts[-1]:
                    raise ValueError("Invalid legacy port path.")
                center = pya.DPoint((pts[0].x + pts[-1].x) / 2, (pts[0].y + pts[-1].y) / 2)
                nearby = [t.string for t in texts if math.hypot(t.trans.disp.x - center.x, t.trans.disp.y - center.y) <= max(.02, path.width / 2 + 2 * cell.layout().dbu)]
                angle = math.degrees(math.atan2(pts[-1].y - pts[0].y, pts[-1].x - pts[0].x))
                t = transform * pya.DCplxTrans(1, angle, False, center.x, center.y)
                result.append(dict(name=nearby[0] if len(nearby) == 1 else "", domain=wg.name,
                    layer=dict(layer=wg.number, datatype=0), center=_xy(t.disp),
                    width=path.width * transform.mag, angle_deg=t.angle % 360,
                    port_type="optical", source="legacy"))
        return result

    def _collect(self, layout, top_cell, descend=False):
        components, issues, external = [], [], []

        def issue(severity, code, message, path):
            issues.append(dict(severity=severity, code=code, message=message, component=path))

        def visit(cell, transform, path, ancestors):
            if cell.cell_index() in ancestors:
                issue("error", "recursive_hierarchy", "Recursive cell hierarchy.", path)
                return
            records = read_records(cell)
            try:
                ports = self._ports(cell, transform)
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                ports = []
                issue("error", "invalid_ports", str(error), path)
            instances = list(cell.each_inst())
            if len(records) > 1:
                issue("error", "multiple_records", "Multiple component records in one cell; port ownership is ambiguous. Extract before flattening.", path)
                return
            payload = None
            if records:
                try:
                    payload = _record(records[0])
                except (ValueError, TypeError) as error:
                    issue("error", "invalid_record", str(error), path)
                    return
            atomic = is_component(cell, ports, records)
            if atomic:
                if payload is None:
                    payload = dict(component=cell.basic_name(), domains=sorted({p["domain"] for p in ports}), params={}, version=None)
                    issue("warning", "no_component_record", "Port-bearing cell has no component record; parameters are unavailable.", path)
                position = payload.get("position", {"x": 0., "y": 0.})
                local_position = pya.DPoint(position["x"], position["y"])
                if records and records[0][1] is not None:
                    local_position = records[0][1]
                comp = dict(component_id=path, component=payload["component"], cell=cell.name,
                    domains=payload["domains"], params=payload["params"], version=payload["version"],
                    placement=dict(**_xy(transform.disp), angle_deg=transform.angle % 360,
                                   mirror=transform.is_mirror(), magnification=transform.mag),
                    comprec_position=_xy(transform * local_position),
                    ports=ports)
                if "paths" in payload:
                    comp["paths"] = payload["paths"]
                components.append(comp)
                if not ports:
                    optical = bool(set(payload["domains"]) & set(self.domains.values()))
                    issue("error" if optical else "warning", "no_ports", "Component has no ports; connectivity cannot be extracted.", path)
                if abs(transform.mag - 1) > 1e-10:
                    issue("warning", "scaled_component", "Parameters are local recipe values; placement magnification is recorded separately.", path)
                if not descend:
                    return
            elif cell == top_cell:
                external.extend(ports)
            # Physical core geometry outside an atomic component must not vanish
            # silently from the circuit (e.g. an unconverted hand-drawn guide).
            if not atomic:
                for pair in self.domains:
                    if any(not s.is_text() for s in _shapes(cell, pair)):
                        issue("error", "unrepresented_geometry", "Waveguide core geometry has no component/port definition on %d/%d." % pair, path)
            for i, inst in enumerate(instances):
                child = inst.cell
                for a, trans in enumerate(inst.dcell_inst.each_cplx_trans()):
                    suffix = str(i) if a == 0 else "%d:%d" % (i, a)
                    visit(child, transform * trans, path + "/" + quote(child.name, safe="") + "[" + suffix + "]",
                          ancestors | {cell.cell_index()})

        visit(top_cell, pya.DCplxTrans(), "/" + quote(top_cell.name, safe=""), set())
        return components, external, issues

    def _context(self, layout, top_cell):
        if layout is not None and top_cell is None:
            raise ValueError("Specify a top cell when supplying a layout.")
        if layout is None and top_cell is not None:
            layout = top_cell.layout()
        if layout is None or top_cell is None:
            context = self.get_active_context()
            if context is None:
                raise ValueError("Open a layout with a Workbench PDK.")
            layout, top_cell = context["layout"], context["top_cell"]
        if top_cell.layout() != layout:
            raise ValueError("Top cell does not belong to the specified layout.")
        return layout, top_cell

    def extract(self, layout=None, top_cell=None, descend_into_components=False):
        layout, top_cell = self._context(layout, top_cell)
        components, _, issues = self._collect(layout, top_cell, descend_into_components)
        errors = [i["component"] + ": " + i["message"] for i in issues if i["severity"] == "error" and i["code"] != "no_ports"]
        if errors:
            raise ValueError("\n".join(errors))
        return components

    def netlist(self, layout=None, top_cell=None):
        from .netlist import connect_ports
        layout, top_cell = self._context(layout, top_cell)
        components, external, issues = self._collect(layout, top_cell)
        nets, open_ports, external_ports = connect_ports(components, external, layout.dbu, issues)
        return dict(schema_version=1, connectivity="optical", top_cell=top_cell.name,
            process=dict(id=self.process.process_id, version=self.process.version),
            units=dict(coordinates="um", angles="deg"), dbu_um=layout.dbu,
            connection_tolerance_um=layout.dbu, components=components, nets=nets,
            open_ports=open_ports, external_ports=external_ports, diagnostics=issues,
            valid=not any(i["severity"] == "error" for i in issues))

    def run(self):
        from .extraction_ui import show_extraction
        return show_extraction(self)
