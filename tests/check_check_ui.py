# SPDX-License-Identifier: MPL-2.0
"""Known junctions and native result navigation for the lightweight checker."""
import pya
import photonic_workbench as pwb
from photonic_workbench.check_ui import check_items
from photonic_workbench.ports import add_port, clear_port_metadata


def check_check_ui(output):
    mw = pya.Application.instance().main_window()
    mw.show()
    mw.create_layout("GeneralPhotonics", 1)
    view = mw.current_view()
    cv = view.active_cellview()
    ly = cv.layout()
    ly.dbu = .001
    rt = pwb.runtime.current_runtime()
    top = ly.create_cell("CONNECTION_CHECK")
    cv.cell = top
    core = pya.LayerInfo(0, 0)
    text = pya.LayerInfo(100, 9)
    # Use the PDK's actual port layer, independently of presentation conventions.
    helper = pya.LayerInfo(*rt.definition.process.waveguides[0].pair("port"))

    def straight(width=.5):
        return ly.create_cell("WG_Straight", rt.definition.component_library, dict(length=10, width=width))

    def place(parent, cell, x=0, y=0):
        return parent.insert(pya.DCellInstArray(cell.cell_index(), pya.DTrans(0, False, float(x), float(y))))

    narrow, wide = straight(), straight(.8)
    place(top, narrow)
    moved = place(top, wide, 10)
    # 2 nm gap is an open pair, never silently joined. Other pair is valid.
    place(top, narrow, 0, 10)
    place(top, narrow, 10.002, 10)
    place(top, narrow, 0, 20)
    place(top, narrow, 10, 20)
    data = rt.extractor.netlist(ly, top)
    items = check_items(data)
    assert sum(i["kind"] == "mismatch" for i in items) == 1
    assert sum(i["kind"] == "open" for i in items) == 8
    assert items[0]["title"] == "Width mismatch" and len(items[0]["refs"]) == 2
    assert not any(ref in items[0]["refs"] for i in items[1:] for ref in i["refs"])

    # A three-way junction is one issue, not arbitrary pairs or duplicate opens.
    triple = ly.create_cell("TRIPLE")
    place(triple, narrow)
    place(triple, narrow, 10)
    place(triple, wide, 10)
    assert any(i["title"] == "Multiple connections" and len(i["refs"]) == 3
               for i in check_items(rt.extractor.netlist(ly, triple)))

    # Explicitly declared boundary ports are not dangling ends.
    external = ly.create_cell("EXTERNAL")
    place(external, narrow)
    add_port(external, "input", pya.DPoint(0, 0), 180, .5, text, helper)
    add_port(external, "output", pya.DPoint(10, 0), 0, .5, text, helper)
    assert check_items(rt.extractor.netlist(ly, external)) == []

    # Unrepresented geometry is not a connection error or a clean bill of health.
    raw = ly.create_cell("RAW_GEOMETRY")
    raw.shapes(core).insert(pya.DBox(0, 0, 10, .5))
    raw_items = check_items(rt.extractor.netlist(ly, raw))
    assert len(raw_items) == 1 and raw_items[0]["kind"] == "unchecked"
    # Ports can establish connections without component parameter records.
    blackbox = ly.create_cell("BLACKBOX")
    add_port(blackbox, "a", pya.DPoint(0, 0), 180, .5, text, helper)
    assert [i["kind"] for i in check_items(rt.extractor.netlist(ly, blackbox))] == ["open"]
    vertical = ly.create_cell("VERTICAL")
    from photonic_workbench.ports import read_ports, _write_port
    add_port(vertical, "a", pya.DPoint(0, 0), 180, .5, text, helper)
    port = read_ports(vertical)[0]
    port.port_type = "vertical"
    clear_port_metadata(vertical)
    _write_port(vertical, port, 0)
    assert check_items(rt.extractor.netlist(ly, vertical)) == []

    view.add_missing_layers()
    view.max_hier_levels = 999
    view.zoom_fit()
    mw.resize(1350, 850)
    pya.QApplication.processEvents()
    ui = pwb._check_ui
    dirty = view.is_dirty()
    snapshot = rt.extractor.netlist(ly, top)
    mw.menu().action("@toolbar.photonic_workbench_check").trigger()
    pya.QApplication.processEvents()
    assert ui.table.rowCount == 9, ui.summary.text
    assert ui.summary.text == "1 mismatch · 8 open ports"
    assert len(ui.markers) == 9 and ui.all_button.isEnabled()
    assert [marker.color & 0xffffff for marker in ui.markers].count(0xc13e36) == 1
    assert [marker.color & 0xffffff for marker in ui.markers].count(0x26728c) == 8
    assert view.box().contains(pya.DPoint(0, 0)) and view.box().contains(pya.DPoint(20.002, 20))
    pya.QApplication.processEvents()
    mw.grab().save(str(output / "connection-check-all.png"))
    ui.table.setCurrentCell(0, 0)
    assert len(ui.markers) == 1 and view.box().contains(pya.DPoint(10, 0)), ui.summary.text
    pya.QApplication.processEvents()
    mw.grab().save(str(output / "connection-check.png"))
    ui.all_button.click()
    assert len(ui.markers) == 9 and ui.table.currentRow() == -1
    ui.table.setCurrentCell(0, 0)
    assert len(ui.markers) == 1
    ui.table.setCurrentCell(1, 0)
    assert len(ui.markers) == 1
    assert rt.extractor.netlist(ly, top) == snapshot and view.is_dirty() == dirty

    # Native edit commands retire results before the next canvas edit. Merely
    # selecting or zooming keeps the results available for inspection.
    menu = mw.menu()
    menu.action("edit_menu.mode_menu.select").trigger()
    view.zoom_box(view.box().enlarged(2))
    pya.QApplication.processEvents()
    assert ui.markers and ui.table.rowCount == 9
    for mode in ("move", "partial", "path", "photonic_workbench_route"):
        menu.action("edit_menu.mode_menu." + mode).trigger()
        pya.QApplication.processEvents()
        assert not ui.markers and ui.table.rowCount == 0, mode
        assert not ui.all_button.isEnabled() and ui.summary.text == "Run Check again"
        ui.run()
        assert ui.markers and ui.table.rowCount == 9, ui.summary.text
    menu.action("edit_menu.mode_menu.move").trigger()
    view.transaction("Move for check")
    moved.dtrans = pya.DTrans(0, False, 12.0, 0.0)
    view.commit()
    pya.QApplication.processEvents()
    assert not ui.markers and ui.table.rowCount == 0 and not ui.all_button.isEnabled()
    ui.button.click()
    assert sum(i["kind"] == "mismatch" for i in ui.items) == 0
    assert sum(i["kind"] == "open" for i in ui.items) == 10
    assert len(ui.markers) == 10
    menu.action("edit_menu.undo").trigger()
    pya.QApplication.processEvents()
    assert not ui.markers and ui.table.rowCount == 0
    ui.run()
    assert ui.items[0]["title"] == "Width mismatch"
    menu.action("edit_menu.redo").trigger()
    pya.QApplication.processEvents()
    assert not ui.markers and ui.context is None
    ui.run()
    assert len(ui.markers) == 10
    menu.action("edit_menu.undo").trigger()
    ui.run()
    assert ui.items[0]["title"] == "Width mismatch"

    # Nested rotated/reflected placements navigate to absolute port coordinates.
    parent = ly.create_cell("ROTATED_CHECK")
    transform = pya.DCplxTrans(2, 37, True, 100, 200)
    parent.insert(pya.DCellInstArray(top.cell_index(), transform))
    cv.cell = parent
    pya.QApplication.processEvents()
    assert not ui.markers and ui.table.rowCount == 0
    ui.run()
    assert len(ui.markers) == 9 and view.box().contains(transform * pya.DPoint(20.002, 20))
    ui.table.setCurrentCell(0, 0)
    assert len(ui.markers) == 1 and view.box().contains(transform * pya.DPoint(10, 0))
    ui.all_button.click()
    assert len(ui.markers) == 9
    ui.panel.hide()
    pya.QApplication.processEvents()
    assert not ui.markers and ui.context is None
    ui.run()
    empty_cv = mw.create_layout("GeneralPhotonics", 1)
    empty_cv.cell = empty_cv.layout().create_cell("EMPTY")
    pya.QApplication.processEvents()
    assert not ui.markers and ui.table.rowCount == 0
    ui.run()
    assert ui.summary.text == "No optical ports to check"
    assert not ui.markers and not ui.all_button.isEnabled()
    mw.close_current_view()
    pya.QApplication.processEvents()
    assert not ui.markers and ui.context is None
    cv.cell = raw
    ui.run()
    assert ui.table.rowCount == 1 and ui.items[0]["kind"] == "unchecked"
    assert not ui.markers and not ui.all_button.isEnabled()
    pwb.install()
    assert list(mw.menu().items("@toolbar")).count("@toolbar.photonic_workbench_check") == 1
    return dict(status="passed", open_ports_informational=True, junctions_deduplicated=True,
                uncheckable_explicit=True, external_ports=True, native_navigation=True,
                highlight_all=True, single_all_switch=True, transformed_locations=True,
                native_edit_invalidation=True, inspection_preserved=True,
                edit_undo_refresh=True, lifecycle=True, read_only=True)
