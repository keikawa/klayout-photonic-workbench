# SPDX-License-Identifier: MPL-2.0
"""Both released routing keys reconnect to the same editable implementation."""
import pya
from photonic_workbench import runtime
from photonic_workbench.route_editing import route_state
from photonic_workbench.ports import read_ports


def check_route_names(rt, output):
    layout = pya.Layout()
    layout.dbu = .001
    top = layout.create_cell('ROUTE_NAMES')
    path = pya.DPath([pya.DPoint(0, 0), pya.DPoint(30, 0), pya.DPoint(30, 30)], .5)
    current = rt.router.create_cell(layout, path, 5, rt.definition.process.waveguides[0])
    assert current.pcell_declaration().name() == 'PolygonWG_v10'
    for index, name in enumerate(('PolygonWG_v10', 'PolygonWG')):
        cell = layout.create_cell(name, rt.definition.routing_library, {'path_obj': path, 'radius': 5.})
        top.insert(pya.DCellInstArray(cell.cell_index(), pya.DTrans(100.*index, 0.)))
    runtime.prepare_save(layout)
    for suffix in ('gds', 'oas'):
        file = output / ('route-names.' + suffix)
        layout.write(str(file))
        restored = pya.Layout()
        restored.read(str(file))
        names = set()
        for inst in restored.top_cell().each_inst():
            assert inst.is_pcell()
            names.add(inst.cell.pcell_declaration().name())
            assert route_state(inst)['radius'] == 5.
            before = pya.Region(inst.cell.begin_shapes_rec(restored.layer(0, 0)))
            inst.change_pcell_parameter('radius', 10.)
            assert route_state(inst)['radius'] == 10.
            after = pya.Region(inst.cell.begin_shapes_rec(restored.layer(0, 0)))
            assert not (before ^ after).is_empty()
            assert len(read_ports(inst.cell)) == 2
            assert inst.cell.pcell_declaration().display_text(inst.pcell_parameters()) == 'PolygonWG(R=10)'
        assert names == {'PolygonWG_v10', 'PolygonWG'}
    return dict(status='passed', original_key=True, v02317_key=True, editable=True)
