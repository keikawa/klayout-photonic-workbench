# SPDX-License-Identifier: MPL-2.0
"""Core collisions, valid junctions, atomic interiors and native navigation."""
import pya
import photonic_workbench as pwb
from photonic_workbench.check_ui import check_result
from photonic_workbench.component_records import add_component_record


def check_overlaps(output):
    mw = pya.Application.instance().main_window()
    cv = mw.create_layout('GeneralPhotonics', 1)
    view, ly = mw.current_view(), cv.layout()
    ly.dbu = .001
    rt = pwb.runtime.current_runtime()
    rt.router.watcher.timer.stop()
    core = ly.layer(0, 0)
    straight = ly.create_cell('WG_Straight', rt.definition.component_library, dict(length=10, width=.5))

    def top(name):
        cell = ly.create_cell(name)
        cv.cell = cell
        return cell

    def put(parent, cell=straight, x=0, y=0, angle=0):
        return parent.insert(pya.DCellInstArray(cell.cell_index(), pya.DCplxTrans(1, angle, False, x, y)))

    def overlaps(cell):
        cv.cell = cell
        return check_result(rt, rt.active_context())['overlaps']

    crossing = top('CROSSING')
    put(crossing)
    put(crossing, x=5, y=-5, angle=90)
    findings = overlaps(crossing)
    assert len(findings) == 1 and len(findings[0]['polygons']) == 1
    intersection = pya.DPolygon.from_s(findings[0]['polygons'][0])
    assert abs(intersection.area() - .25) < 1e-9
    assert intersection.bbox().center() == pya.DPoint(5,0)

    routed = top('ROUTE_AND_COMPONENT')
    route = rt.router.create_cell(ly, pya.DPath([pya.DPoint(0,0),pya.DPoint(20,0)],.5),
                                  5, rt.definition.process.waveguides[0])
    put(routed, route)
    put(routed, x=5, y=-5, angle=90)
    assert len(overlaps(routed)) == 1

    joint = top('VALID_JOINT')
    put(joint)
    second = put(joint, x=10)
    assert not overlaps(joint)
    second.dcplx_trans = pya.DCplxTrans(1,0,False,9.999,0)
    assert not overlaps(joint), 'A one-DBU port junction is valid'
    second.dcplx_trans = pya.DCplxTrans(1,0,False,9.99,0)
    assert overlaps(joint), 'A penetration beyond connection tolerance is an overlap'

    separate = top('DIFFERENT_LAYERS')
    other = ly.create_cell('WG_Straight', rt.definition.component_library,
                          dict(length=10, width=.5, layer=pya.LayerInfo(1,0)))
    put(separate)
    put(separate, other, x=5, y=-5, angle=90)
    assert not overlaps(separate)
    separate.shapes(ly.layer(0,2)).insert(pya.DBox(0,-2,10,2))
    assert not overlaps(separate), 'Helper layers are outside this check'

    atomic = ly.create_cell('ATOMIC_CROSSING')
    put(atomic)
    put(atomic, x=5, y=-5, angle=90)
    add_component_record(atomic, pya.LayerInfo(104,9), 'CrossingDevice', ['WG0'], {})
    device_top = top('DEVICE_TOP')
    put(device_top, atomic)
    assert not overlaps(device_top), 'Do not inspect a declared device interior'
    put(device_top, x=1, y=-5, angle=90)
    assert len(overlaps(device_top)) == 1

    # A valid connection excludes only its interface, not the entire pair.
    branch = ly.create_cell('BRANCHED_STATIC')
    branch.copy_tree(straight)
    from photonic_workbench.ports import read_ports, _write_port
    for index, port in enumerate(read_ports(straight)):
        _write_port(branch, port, index)
    branch.shapes(core).insert(pya.DBox(15,-.25,16,.25))
    branched = top('JOINT_AND_COLLISION')
    put(branched, branch)
    put(branched, x=10)
    assert len(rt.extractor.netlist(ly,branched)['nets']) == 1
    assert len(overlaps(branched)) == 1

    parent = top('NESTED_ARRAY')
    trans = pya.DCplxTrans(2,37,True,100,200)
    parent.insert(pya.DCellInstArray(crossing.cell_index(), trans,
                  pya.DVector(50,0),pya.DVector(0,0),2,1))
    findings = overlaps(parent)
    assert len(findings) == 2
    for item in findings:
        assert abs(sum(pya.DPolygon.from_s(s).area() for s in item['polygons'])-1.) < .01

    # Reproduce the reported problem with the actual MMI PCells.
    mmi = ly.create_cell('WG_MMI2x2', rt.definition.component_library, {})
    mmis = top('MMI_OVERLAP')
    put(mmis, mmi)
    put(mmis, mmi, x=3, y=5)
    assert overlaps(mmis)
    view.add_missing_layers()
    view.max_hier_levels = 999
    view.zoom_fit()
    ui = pwb._check_ui
    ui.run()
    row = next(i for i,item in enumerate(ui.items) if item['kind']=='overlap')
    assert 'overlap' in ui.summary.text
    ui.table.setCurrentCell(row,0)
    assert len(ui.markers) == len(ui.items[row]['polygons'])
    pya.QApplication.processEvents()
    view.widget().grab().save(str(output/'mmi-overlap.png'))
    ui.highlight_all()
    assert len(ui.markers) > 1

    # Geometry edits with unchanged ports must invalidate old overlap highlights.
    cv.cell = branched
    ui.run()
    before = rt.extractor.netlist(ly,branched)
    dirty = view.is_dirty()
    indices = tuple(ly.layer_indexes())
    ui.highlight_all()
    assert view.is_dirty() == dirty and tuple(ly.layer_indexes()) == indices
    branch.shapes(core).clear()
    assert rt.extractor.netlist(ly,branched) == before
    ui.highlight_all()
    assert not ui.markers and ui.table.rowCount == 0
    ui.run()
    assert not any(i['kind']=='overlap' for i in ui.items)
    ui.panel.hide()
    return dict(status='passed', crossings=True, route_component=True, normal_junctions=True,
        junction_tolerance=True, separate_layers=True, atomic_interiors=True,
        connected_pair_collision=True, nested_arrays=True, actual_mmi=True,
        polygon_highlights=True, stale_geometry=True, read_only=True)
