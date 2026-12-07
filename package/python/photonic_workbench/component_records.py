# SPDX-License-Identifier: MPL-2.0
"""Workbench component-record v1 encoding shared by components and routes."""
import json
import pya
from .layer_conventions import SYSTEM_LAYERS

RECORD_KEY = "photonic_workbench:component"


def _encode_parameter(value):
    if isinstance(value, pya.LayerInfo):
        return "%d/%d" % (value.layer, value.datatype)
    if isinstance(value, (pya.DPoint, pya.Point)):
        return {"x": value.x, "y": value.y}
    if isinstance(value, (pya.DBox, pya.Box)):
        return {"left": value.left, "bottom": value.bottom, "right": value.right, "top": value.top}
    raise TypeError("Unsupported component parameter type: " + type(value).__name__)


def component_domains(layer_infos, domain_by_layer):
    """Resolve LayerInfo values using the caller's domains; preserve first-seen order."""
    return list(dict.fromkeys(domain_by_layer.get((layer.layer, layer.datatype),
        "L%dD%d" % (layer.layer, layer.datatype)) for layer in layer_infos))


def add_component_record(cell, layer, component, domains, params, position=None, *, paths=None):
    payload = {"component": str(component), "domains": list(domains), "params": params, "version": 1}
    if paths is not None:
        payload["paths"] = paths
    if position is None:
        position = pya.DPoint(0, 0)
    payload["position"] = {"x": position.x, "y": position.y}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':'), default=_encode_parameter, allow_nan=False)
    cell.add_meta_info(pya.LayoutMetaInfo(RECORD_KEY, encoded, "", True))
    # The legacy layer argument remains accepted for existing PDK recipes.
    index = cell.layout().find_layer(*SYSTEM_LAYERS["system.comprec"])
    if index is not None:
        cell.shapes(index).clear()


def read_records(cell):
    """Read the live library definition, or persisted data and legacy text."""
    while cell.is_library_cell():
        cell = cell.library().layout().cell(cell.library_cell_index())
    value = cell.meta_info_value(RECORD_KEY)
    if value is not None:
        return [(value, None)]
    index = cell.layout().find_layer(*SYSTEM_LAYERS["system.comprec"])
    return [] if index is None else [(s.text.string, s.dtext.trans * pya.DPoint())
                                    for s in cell.shapes(index).each()
                                    if s.is_text() and s.text.string.strip()]


def synchronize_layout(layout, libraries):
    """Persist component data on library proxies for ordinary Save/Save As."""
    ids = {library.id() for library in libraries}
    for cell in layout.each_cell():
        if not cell.is_library_cell() or cell.library().id() not in ids:
            continue
        source = cell
        while source.is_library_cell():
            source = source.library().layout().cell(source.library_cell_index())
        cell.remove_meta_info(RECORD_KEY)
        value = source.meta_info_value(RECORD_KEY)
        if value is not None:
            cell.add_meta_info(pya.LayoutMetaInfo(RECORD_KEY, value, "", True))


def is_component(cell, ports, records=None):
    """Declared devices are atomic; unrecorded port-bearing leaves are black boxes.

    Ports on an unrecorded parent are aliases of its descendants, not another
    component. Callers may supply records already read for validation.
    """
    return bool(read_records(cell) if records is None else records) or (bool(ports) and not any(cell.each_inst()))
