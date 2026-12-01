# SPDX-License-Identifier: MPL-2.0
"""Workbench component-record v1 encoding shared by components and routes."""
import json
import pya
from .layer_conventions import SYSTEM_LAYERS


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
    text = pya.DText(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=_encode_parameter),
                     pya.DTrans(0, False, position.x, position.y))
    text.halign = 1
    text.valign = 1
    text.size = 1.0
    cell.shapes(layer).insert(text)


def record_shapes(cell):
    """Local nonempty component declarations; do not create missing layers."""
    index = cell.layout().find_layer(*SYSTEM_LAYERS["system.comprec"])
    return [] if index is None else [s for s in cell.shapes(index).each()
                                    if s.is_text() and s.text.string.strip()]


def is_component(cell, ports, records=None):
    """Declared devices are atomic; unrecorded port-bearing leaves are black boxes.

    Ports on an unrecorded parent are aliases of its descendants, not another
    component. Callers may supply records already read for validation.
    """
    return bool(record_shapes(cell) if records is None else records) or (bool(ports) and not any(cell.each_inst()))
