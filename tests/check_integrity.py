# SPDX-License-Identifier: MPL-2.0
"""Cross-feature component boundaries and failure atomicity in native KLayout."""
from unittest.mock import patch
import pya
import photonic_workbench as pwb
from photonic_workbench import route_links
from photonic_workbench.component_records import add_component_record
from photonic_workbench.ports import add_port
from photonic_workbench.routing_ui import ports_in_box, placed_ports
from photonic_workbench.layout_helpers import edit_transaction


def check_integrity(output):
    mw = pya.Application.instance().main_window()
    cv = mw.create_layout("GeneralPhotonics", 1)
    view, ly = mw.current_view(), cv.layout()
    ly.dbu = .001
    rt = pwb.runtime.current_runtime()
    rt.router.watcher.timer.stop()
    wg = rt.definition.process.waveguides[0]
    guide = ly.create_cell("WG_Straight", rt.definition.component_library, dict(length=10, width=.5))
    top = ly.create_cell("BOUNDARY_CHECK")
    cv.cell = top
    device = ly.create_cell("ATOMIC_DEVICE")
    device.insert(pya.DCellInstArray(guide.cell_index(), pya.DTrans()))
    for name, x, angle in (("in", 0, 180), ("out", 10, 0)):
        add_port(device, name, pya.DPoint(x, 0), angle, .5, pya.LayerInfo(100, 9), pya.LayerInfo(*wg.pair("port")))
    add_component_record(device, pya.LayerInfo(104, 9), "AtomicDevice", [wg.name], {})
    top.insert(pya.DCellInstArray(device.cell_index(), pya.DTrans(), pya.DVector(20, 0), pya.DVector(0, 20), 2, 1))
    bounds = pya.DBox(-1000, -1000, 1000, 1000)

    def coordinates():
        ports = ports_in_box(rt.active_context(), bounds)
        extracted = rt.extractor.netlist(ly, cv.cell)
        expected = [(p["center"]["x"], p["center"]["y"]) for c in extracted["components"] for p in c["ports"]]
        assert sorted(p.position for p in ports) == sorted(expected), (ports, expected)
        return ports

    ports = coordinates()
    assert len(ports) == 4 and all(p.port_name in ("in", "out") for p in ports)
    # An unrecorded wrapper's ports are aliases, not additional components.
    wrapper = ly.create_cell("WRAPPER")
    wrapper.insert(pya.DCellInstArray(device.cell_index(), pya.DCplxTrans(2, 37, True, 100, 200)))
    add_port(wrapper, "alias", pya.DPoint(100, 200), 217, 1, pya.LayerInfo(100, 9), pya.LayerInfo(*wg.pair("port")))
    nested = ly.create_cell("NESTED")
    nested.insert(pya.DCellInstArray(wrapper.cell_index(), pya.DTrans()))
    cv.cell = nested
    assert len(coordinates()) == 2
    # Distinct coincident placements must remain ambiguous, not be deduplicated.
    nested.insert(pya.DCellInstArray(wrapper.cell_index(), pya.DTrans()))
    assert len(coordinates()) == 4

    target = ly.create_cell("ROUTE_FAILURE")
    cv.cell = target
    target.insert(pya.DCellInstArray(guide.cell_index(), pya.DTrans()))
    target.insert(pya.DCellInstArray(guide.cell_index(), pya.DTrans(0, False, 30., 0.)))
    tool = next(p for p in pwb._routing_toolbar.factory.plugins if not p._destroyed() and p.canvas == view)
    manager = mw.manager()

    def prepare():
        a, b = sorted(target.each_inst(), key=lambda i: i.dcplx_trans.disp.x)
        tool.start = next(p for p in placed_ports(guide, a.dcplx_trans, (a,)) if p.port_name == "2")
        tool.end = next(p for p in placed_ports(guide, b.dcplx_trans, (b,)) if p.port_name == "1")
        tool.path = pya.DPath([pya.DPoint(10, 0), pya.DPoint(30, 0)], .5)
        tool.target = wg
        return a, b

    def expect_failure(action):
        try:
            action()
        except (ValueError, RuntimeError):
            pass
        else:
            raise AssertionError("Expected failure")
        assert not view.is_transacting()

    a, b = prepare()
    b.set_property(126, "another-application")
    with edit_transaction(view, "Previous user edit"):
        target.shapes(ly.layer(88, 0)).insert(pya.Box(0, 0, 10, 10))
    manager.undo()
    assert manager.has_redo()
    cells = len(list(ly.each_cell()))
    expect_failure(tool.insert_route)
    assert len(list(target.each_inst())) == 2 and len(list(ly.each_cell())) == cells
    assert manager.has_redo() and manager.transaction_for_redo() == "Previous user edit"
    assert a.property(126) is None and b.property(126) == "another-application"
    for invalid in (route_links.PREFIX + "[]", route_links.PREFIX + "invalid"):
        b.set_property(126, invalid)
        assert route_links.record(b) == {}
        expect_failure(tool.insert_route)
        assert len(list(target.each_inst())) == 2 and manager.has_redo()
    b.delete_property(126)
    manager.redo()

    # An exception after geometry and both endpoint identities were written
    # restores all of them, while preserving the earlier user's edit.
    attach = route_links.attach
    def fail_after_attach(*args):
        attach(*args)
        raise RuntimeError("Injected attachment failure")
    prepare()
    with patch("photonic_workbench.routing_ui.route_links.attach", side_effect=fail_after_attach):
        expect_failure(tool.insert_route)
    assert len(list(target.each_inst())) == 2
    assert all(i.property(126) is None for i in target.each_inst())
    assert len(list(ly.each_cell())) == cells
    assert not manager.has_redo()
    assert target.shapes(ly.layer(88, 0)).size() == 1

    # Empty failure with an identical preceding label must not undo that edit.
    with edit_transaction(view, "Connect waveguide ports"):
        target.shapes(ly.layer(88, 0)).insert(pya.Box(20, 0, 30, 10))
    prepare()
    with patch.object(rt.router, "create_cell", side_effect=RuntimeError("Before mutation")):
        expect_failure(tool.insert_route)
    assert target.shapes(ly.layer(88, 0)).size() == 2
    assert manager.transaction_for_undo() == "Connect waveguide ports"
    prepare()
    tool.insert_route()
    assert len(list(target.each_inst())) == 3
    undo_label = str(manager.transaction_for_undo())
    manager.undo()
    assert len(list(target.each_inst())) == 2, (undo_label, len(list(target.each_inst())))
    manager.redo()
    assert len(list(target.each_inst())) == 3

    # The automatic path conversion shares the same all-or-nothing behavior.
    auto = ly.create_cell("AUTO_FAILURE")
    cv.cell = auto
    path_layer = ly.layer(*wg.pair("path"))
    for y in (0, 20):
        auto.shapes(path_layer).insert(pya.DPath([pya.DPoint(0, y), pya.DPoint(10, y)], .5))
    original = pya.Cell.insert
    calls = []
    def fail_second_insert(cell, *args):
        if cell == auto:
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("Injected conversion failure")
        return original(cell, *args)
    with patch.object(pya.Cell, "insert", fail_second_insert):
        rt.router.watcher.on_timeout()
    assert len(calls) == 2
    assert auto.shapes(path_layer).size() == 2 and not list(auto.each_inst())
    assert not manager.has_redo() and not view.is_transacting()
    with patch.object(pya.Layout, "create_cell", return_value=None):
        rt.router.watcher.on_timeout()
    assert auto.shapes(path_layer).size() == 2 and not list(auto.each_inst())
    rt.router.watcher.on_timeout()
    assert auto.shapes(path_layer).size() == 0 and len(list(auto.each_inst())) == 2
    manager.undo()
    assert auto.shapes(path_layer).size() == 2 and not list(auto.each_inst())
    return dict(status="passed", atomic_device_boundary=True, aliases=True, arrays_transforms=True,
                distinct_coincident_instances=True, failure_before_edit=True, prior_redo_preserved=True,
                failure_after_edit=True, empty_failure_preserves_undo=True, route_undo_redo=True,
                auto_conversion_rollback=True)
