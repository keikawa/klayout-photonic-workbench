# SPDX-License-Identifier: MPL-2.0
"""Quadratic termination mask, one-port connectivity, and file persistence."""
import math
import pya
from photonic_workbench import runtime
from photonic_workbench.ports import read_ports


def check_termination(output_dir):
    rt = next(r for r in runtime._runtimes.values() if r.definition.technology == 'GeneralPhotonics')
    ly = pya.Layout()
    ly.dbu = .001
    library = rt.definition.component_library
    default = ly.create_cell('WG_Termination', library, {})
    params = default.pcell_parameters_by_name()
    assert (params['width'], params['tip_width'], params['length']) == (.44, .10, 80.)
    for width, tip, length, layer in ((.44, .10, 80., 0), (.44, .08, 40., 0), (.8, .15, 80., 1), (.44, .08, 10., 2)):
        cell = ly.create_cell('WG_Termination', library,
                             dict(width=width, tip_width=tip, length=length, layer=pya.LayerInfo(layer, 0)))
        region = pya.Region(cell.begin_shapes_rec(ly.layer(layer, 0))).merged()
        assert region.count() == 1
        polygon = next(region.each())
        assert polygon.holes() == 0
        assert (region ^ region.transformed(pya.Trans(0, True))).is_empty()
        assert region.bbox() == pya.DBox(0, -width/2, length, width/2).to_itype(ly.dbu)
        # The integral and intermediate cross sections distinguish the quadratic
        # profile from a linear taper and from the EME simulation staircase.
        assert abs(region.area()*ly.dbu**2 - length*(tip+(width-tip)/3)) < length*.001
        points = [p.to_dtype(ly.dbu) for p in polygon.each_point_hull() if p.y > 0]
        points.sort(key=lambda p: p.x)
        assert all(a.y >= b.y for a, b in zip(points, points[1:]))
        assert abs(2*points[-1].y-tip) < 1e-9
        for i in range(101):
            x = length*i/100
            a, b = next((a, b) for a, b in zip(points, points[1:]) if a.x <= x <= b.x)
            half = a.y+(b.y-a.y)*(x-a.x)/(b.x-a.x)
            expected = (tip+(width-tip)*(1-x/length)**2)/2
            assert abs(half-expected) <= ly.dbu, (x, half, expected)
        ports = read_ports(cell)
        assert len(ports) == 1 and ports[0].name == '1'
        assert ports[0].trans.disp == pya.DVector(0, 0) and ports[0].trans.angle == 180
        assert ports[0].width == width and ports[0].layer == pya.LayerInfo(layer, 0)
        record = rt.extractor.extract(ly, cell)[0]
        assert record['component'] == 'WG_Termination' and record['paths'] == []
    assert not read_ports(ly.create_cell('WG_Termination', library, dict(ports=False)))
    declaration = rt.pcell_library.layout().pcell_declaration('WG_Termination')
    for bad in (dict(length=0), dict(width=.04), dict(tip_width=0), dict(width=math.nan), dict(length=math.inf)):
        values = [bad.get(p.name, p.default) for p in declaration.get_parameters()]
        try:
            declaration.coerce_parameters(ly, values)
        except (ValueError, RuntimeError):
            pass
        else:
            raise AssertionError(('Invalid termination accepted', bad))
    # A terminated straight has one external port, one connection, and no
    # spurious open port at the physical silicon tip.
    top = ly.create_cell('TERMINATED_STRAIGHT')
    straight = ly.create_cell('WG_Straight', library, dict(length=10.))
    top.insert(pya.DCellInstArray(straight.cell_index(), pya.DTrans()))
    top.insert(pya.DCellInstArray(default.cell_index(), pya.DTrans(10., 0.)))

    def check_circuit(layout, cell):
        circuit = rt.extractor.netlist(layout, cell)
        assert circuit['valid'], circuit['diagnostics']
        assert len(circuit['components']) == 2
        assert len(circuit['nets']) == 1 and len(circuit['open_ports']) == 1

    check_circuit(ly, top)
    for suffix in ('gds', 'oas'):
        filename = output_dir / ('termination.'+suffix)
        runtime.prepare_save(ly)
        ly.write(str(filename))
        loaded = pya.Layout()
        loaded.read(str(filename))
        check_circuit(loaded, loaded.cell(top.name))
    return dict(status='passed', length_um=80., width_um=.44, tip_width_um=.10,
                quadratic_profile=True, one_port=True, save_reload=['gds', 'oas'])
