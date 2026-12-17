# SPDX-License-Identifier: MPL-2.0
"""Port metadata (KFactory v3) and dedicated-layer display helpers.

All public port coordinates and widths are in micrometers. No KFactory runtime
is required: KLayout serializes the values through LayoutMetaInfo.
"""
from dataclasses import dataclass, field
import math
import pya

PORT_PREFIX = "kfactory:ports:"
REMOVED_KEY = "photonic_workbench:ports_removed"


@dataclass
class Port:
    name: str
    trans: pya.DCplxTrans  # micrometers, relative to the cell
    width: float
    layer: pya.LayerInfo  # physical layer, not the display-helper datatype
    port_type: str = "optical"
    info: dict = field(default_factory=dict)


def _put(obj, key, value):
    obj.add_meta_info(pya.LayoutMetaInfo(key, value, "", True))


def clear_port_metadata(cell):
    """Reset before producing a PCell, including when it emits zero ports."""
    for key in [m.name for m in cell.each_meta_info() if m.name.startswith(PORT_PREFIX)]:
        cell.remove_meta_info(key)
    cell.remove_meta_info(REMOVED_KEY)


def remove_port_metadata(cell):
    """Honor explicit removal even when a library source still has ports."""
    clear_port_metadata(cell)
    if cell.is_library_cell():
        _put(cell, REMOVED_KEY, True)


def read_ports(cell):
    """Read local ports, resolving library proxies and their source DBU."""
    while True:
        if cell.meta_info_value(REMOVED_KEY):
            return []
        if not cell.is_library_cell():
            break
        cell = cell.library().layout().cell(cell.library_cell_index())
    layout = cell.layout()
    entries = [m for m in cell.each_meta_info() if m.name.startswith(PORT_PREFIX)]
    if entries and layout.meta_info_value("kfactory:settings:meta_format") != "v3":
        raise ValueError("Unsupported port metadata format in " + cell.name)
    try:
        return _decode_ports(layout, entries)
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError) as error:
        raise ValueError("Invalid port metadata in " + cell.name) from error


def _decode_ports(layout, entries):
    result = []
    for entry in sorted(entries, key=lambda m: int(m.name[len(PORT_PREFIX):])):
        value = entry.value
        xs = layout.meta_info_value("kfactory:cross_section:" + value["cross_section"])
        enclosure = layout.meta_info_value("kfactory:layer_enclosure:" + xs["layer_enclosure"])
        trans = value.get("dcplx_trans")
        if trans is None:
            trans = pya.DCplxTrans(value["trans"].to_dtype(layout.dbu))
        port = Port(value["name"], trans, xs["width"] * layout.dbu,
                    enclosure["main_layer"], value["port_type"], value.get("info", {}))
        if not (isinstance(port.name, str) and isinstance(port.trans, pya.DCplxTrans)
                and isinstance(port.layer, pya.LayerInfo) and isinstance(port.info, dict)
                and math.isfinite(port.width)):
            raise ValueError("Invalid port fields")
        result.append(port)
    return result


def _check_format(layout):
    version = layout.meta_info_value("kfactory:settings:meta_format")
    if version is not None and version != "v3":
        raise ValueError("Cannot mix KFactory metadata formats: " + str(version))


def _write_port(cell, port, index):
    layout = cell.layout()
    width = int(round(port.width / layout.dbu))
    enclosure = "pwb_L%d_D%d" % (port.layer.layer, port.layer.datatype)
    cross_section = enclosure + "_W" + str(width)
    _put(layout, "kfactory:settings:meta_format", "v3")
    _put(layout, "kfactory:layer_enclosure:" + enclosure,
         dict(name=enclosure, main_layer=port.layer, sections=[]))
    _put(layout, "kfactory:cross_section:" + cross_section,
         dict(width=width, layer_enclosure=enclosure))
    _put(cell, PORT_PREFIX + str(index), dict(name=port.name,
         cross_section=cross_section, dcplx_trans=port.trans,
         port_type=port.port_type, info=port.info))


def synchronize_layout(layout, libraries):
    """Prepare registered Workbench library proxies for normal or scripted save.

    Unrelated libraries and static cells are untouched. Resolve before replacing
    a proxy's entries; source/target DBU may differ. Do not copy layout-local IDs.
    """
    library_ids = {library.id() for library in libraries}
    # Validate the entire set before replacing any saved port records.
    updates = [(cell, read_ports(cell)) for cell in layout.each_cell()
               if cell.is_library_cell() and cell.library().id() in library_ids]
    if any(ports for _, ports in updates):
        _check_format(layout)
    for cell, definitions in updates:
        removed = bool(cell.meta_info_value(REMOVED_KEY))
        clear_port_metadata(cell)
        if removed:
            _put(cell, REMOVED_KEY, True)
        for index, port in enumerate(definitions):
            _write_port(cell, port, index)
    # Discard only our unused definitions; otherwise removed/changed ports leave
    # stale cross sections in the file (and can prevent an external reader loading it).
    used = {m.value.get("cross_section") for c in layout.each_cell()
            for m in c.each_meta_info() if m.name.startswith(PORT_PREFIX)
            and isinstance(m.value, dict)}
    for m in list(layout.each_meta_info()):
        if m.name.startswith("kfactory:cross_section:pwb_") and m.name.split(":", 2)[2] not in used:
            layout.remove_meta_info(m.name)
    enclosures = {m.value.get("layer_enclosure") for m in layout.each_meta_info()
                  if m.name.startswith("kfactory:cross_section:") and isinstance(m.value, dict)}
    for m in list(layout.each_meta_info()):
        if m.name.startswith("kfactory:layer_enclosure:pwb_") and m.name.split(":", 2)[2] not in enclosures:
            layout.remove_meta_info(m.name)


def add_port(cell, name, position, direction_deg, width, text_layer, path_layer, *, path_length=0.5, port_type="optical", label=True):
    """Write a named port at a DPoint in micrometers.

    direction_deg is the outward tangent, counterclockwise from +x.
    Callers define it explicitly; no geometry-based direction inference is used.
    Layer arguments use KLayout's LayerInfo or layout-local layer indexes.
    label=False omits only the number; metadata and the port helper remain.
    """
    if not isinstance(position, pya.DPoint):
        raise TypeError("Port position must be a pya.DPoint in micrometers")
    direction_deg = float(direction_deg) % 360.0
    width = float(width)
    path_length = float(path_length)

    layout = cell.layout()
    helper = path_layer if isinstance(path_layer, pya.LayerInfo) else layout.get_info(path_layer)
    if helper.datatype != 1:
        raise ValueError("Port display helpers require the Workbench port datatype (1)")
    port = Port(str(name), pya.DCplxTrans(1, direction_deg, False, position.x, position.y),
                width, pya.LayerInfo(helper.layer, 0), port_type,
                {"pwb_path_length": path_length, "pwb_direction": "outward"})
    index = sum(m.name.startswith(PORT_PREFIX) for m in cell.each_meta_info())
    _check_format(layout)
    _write_port(cell, port, index)

    theta = math.radians(direction_deg)
    dx = path_length * math.cos(theta)
    dy = path_length * math.sin(theta)

    if label:
        # Keep the label beside the guide, on the component-facing side.
        ux, uy = math.cos(theta), math.sin(theta)
        nx, ny = -uy, ux
        box = cell.dbbox(layout.layer(port.layer))
        center = position if box.empty() else box.center()
        toward_center = (center.x - position.x) * nx + (center.y - position.y) * ny
        if toward_center < -layout.dbu or (abs(toward_center) <= layout.dbu
                and (ny < -1e-9 or (abs(ny) <= 1e-9 and nx < 0))):
            nx, ny = -nx, -ny
        inset, side = path_length / 2 + 1.0, width / 2 + 1.0
        dtext = pya.DText(str(name), pya.DTrans(0, False,
            position.x - inset * ux + side * nx,
            position.y - inset * uy + side * ny))
        dtext.halign = 1
        dtext.valign = 1
        dtext.size = 0.5
        cell.shapes(text_layer).insert(dtext)

    pt1 = pya.DPoint(position.x - dx / 2.0, position.y - dy / 2.0)
    pt2 = pya.DPoint(position.x + dx / 2.0, position.y + dy / 2.0)
    cell.shapes(path_layer).insert(pya.DPath([pt1, pt2], width))
