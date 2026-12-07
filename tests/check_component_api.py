# SPDX-License-Identifier: MPL-2.0
"""Boundary checks for port units and component-record serialization."""
import json
import math
import pya
from photonic_workbench.ports import add_port
from photonic_workbench.component_records import add_component_record, component_domains, RECORD_KEY
from check_geometry import shape_snapshot


def check_component_api():
    layout = pya.Layout()
    layout.dbu = 0.002
    text_layer, port_layer = pya.LayerInfo(100, 9), pya.LayerInfo(7, 1)
    cells = [layout.create_cell("API_INFO"), layout.create_cell("API_INDEX")]
    for cell, text, port in ((cells[0], text_layer, port_layer),
                             (cells[1], layout.layer(text_layer), layout.layer(port_layer))):
        add_port(cell, "A", pya.DPoint(1.25, 2), 450, 0.4, text, port, path_length=0.8)
        path = next(cell.shapes(layout.layer(port_layer)).each()).dpath
        assert list(path.each_point()) == [pya.DPoint(1.25, 1.6), pya.DPoint(1.25, 2.4)]
        assert path.width == 0.4
    assert shape_snapshot(cells[0]) == shape_snapshot(cells[1])
    # A label follows the port frame, rather than a corner of its parent cell.
    # Opposing ports at a direct component connection keep separate numbers.
    for angle in (0, 37, 90, 180, 270):
        c = layout.create_cell('LABEL_%s' % angle)
        for name, direction in (('1', angle), ('2', angle+180)):
            add_port(c, name, pya.DPoint(0, 0), direction, .5, text_layer, port_layer)
        labels = list(c.shapes(layout.layer(text_layer)).each())
        offsets = [sh.dtext.trans.disp for sh in labels]
        assert math.hypot(offsets[0].x-offsets[1].x, offsets[0].y-offsets[1].y) > 2.
        for mirror in (False, True):
            for rotation in (0, 90, 180, 270):
                trans = pya.DCplxTrans(1, rotation, mirror, 20, 30)
                origin = trans * pya.DPoint(0, 0)
                for offset, direction in zip(offsets, (angle, angle+180)):
                    a = math.radians(direction)
                    tangent = trans * pya.DPoint(math.cos(a), math.sin(a)) - origin
                    delta = trans * pya.DPoint(offset.x, offset.y) - origin
                    assert delta.x*tangent.x + delta.y*tangent.y < -1.
                    assert abs(delta.x*tangent.y-delta.y*tangent.x) > 1.
        assert all(sh.dtext.size == .5 for sh in labels)
    # Upper/lower branches place their numbers in the space between them.
    c = layout.create_cell('BRANCH_LABELS')
    c.shapes(layout.layer(7, 0)).insert(pya.DBox(0, -10, 20, 10))
    for name, y in (('upper', 10), ('lower', -10)):
        add_port(c, name, pya.DPoint(20, y), 0, .5, text_layer, port_layer)
    labels = {sh.dtext.string: sh.dtext.trans.disp
              for sh in c.shapes(layout.layer(text_layer)).each()}
    assert labels['upper'].x < 20 and labels['upper'].y < 9
    assert labels['lower'].x < 20 and labels['lower'].y > -9
    c = layout.create_cell('WIDE_PORT_LABEL')
    add_port(c, '1', pya.DPoint(0,0), 0, 20, text_layer, port_layer, port_type='vertical')
    assert next(c.shapes(layout.layer(text_layer)).each()).dtext.size == .5
    cell = cells[0]
    before = shape_snapshot(cell)
    for position in (pya.Point(625, 1000), (1.25, 2)):
        try:
            add_port(cell, "BAD", position, 0, 0.4, text_layer, port_layer)
        except TypeError:
            pass
        else:
            raise AssertionError("Ambiguous coordinate units accepted")
    try:
        add_port(cell, layout, "OLD", pya.DPoint(0, 0), 0, 0.4, text_layer, port_layer)
    except TypeError:
        pass
    else:
        raise AssertionError("Obsolete port signature accepted")
    assert shape_snapshot(cell) == before
    domains = component_domains([pya.LayerInfo(7, 0), pya.LayerInfo(7, 6), pya.LayerInfo(42, 0)],
                                {(7, 0): "OPTICAL", (7, 6): "OPTICAL"})
    assert domains == ["OPTICAL", "L42D0"]
    record_layer = pya.LayerInfo(104, 9)
    add_component_record(cell, record_layer, "Example", domains,
        {"layer": pya.LayerInfo(7, 0), "position": pya.DPoint(1.25, 2),
         "box": pya.DBox(0, 0, 1, 2), "enabled": True, "optional": None})
    record = json.loads(cell.meta_info_value(RECORD_KEY))
    assert cell.shapes(layout.layer(record_layer)).is_empty()
    assert record["params"] == {"layer": "7/0", "position": {"x": 1.25, "y": 2},
        "box": {"left": 0, "bottom": 0, "right": 1, "top": 2}, "enabled": True, "optional": None}
    before = shape_snapshot(cell)
    try:
        add_component_record(cell, record_layer, "Bad", [], {"unsupported": object()})
    except TypeError:
        pass
    else:
        raise AssertionError("Unsupported parameter silently stringified")
    assert shape_snapshot(cell) == before
    return dict(status="passed", port_units=True, port_labels=True, obsolete_signature_rejected=True, component_records=True)
