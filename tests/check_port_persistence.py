# SPDX-License-Identifier: MPL-2.0
"""Exercise installed save hooks with real PDKs in the native KLayout GUI."""
import json
from pathlib import Path
import shutil
from unittest.mock import patch
import pya
import photonic_workbench as pwb
from photonic_workbench.ports import read_ports, PORT_PREFIX, clear_port_metadata
from photonic_workbench.process_operations import cleanup_cell
from photonic_workbench import save_hooks
from check_geometry import shape_snapshot


def port_values(cell):
    return sorted([dict(name=p.name, center=[p.trans.disp.x, p.trans.disp.y],
        width=p.width, orientation=p.trans.angle % 360, layer=[p.layer.layer, p.layer.datatype],
        port_type=p.port_type, mirror=p.trans.is_mirror()) for p in read_ports(cell)],
        key=lambda p:p["name"])


def check_port_persistence(output_dir):
    out = Path(output_dir)
    mw = pya.Application.instance().main_window()
    rt = pwb.runtime.current_runtime()
    rt.router.watcher.timer.stop()
    files = {}
    # Run after the immutable-reference capture: do not seed its PCell cache.
    # Give that check's views filenames so Save All does not ask to save them.
    for vi in range(mw.views()):
        existing = mw.view(vi)
        for ci in range(existing.cellviews()):
            options = pya.SaveLayoutOptions()
            options.format = "GDS2"
            existing.save_as(ci, str(out / ("prior-view-%d-%d.gds" % (vi, ci))), options)
    assert len(save_hooks._hooks) == 3
    pwb.install()
    assert len(save_hooks._hooks) == 3
    rt.router.watcher.timer.stop()

    def view(path, dbu):
        cv = mw.create_layout(rt.definition.technology, 1)
        lv = mw.current_view()
        layout = cv.layout()
        layout.dbu = dbu
        top = layout.create_cell("SAVE_TOP")
        component = layout.create_cell("WG_Straight", rt.definition.component_library,
                                      {"length": 10., "width": .5})
        top.insert(pya.CellInstArray(component.cell_index(), pya.Trans()))
        cv.cell = top
        options = pya.SaveLayoutOptions()
        options.format = "GDS2"
        lv.save_as(cv.index(), str(path), options)
        return lv, layout, top

    def snapshot(label, path, layout):
        target = out / ("ports-" + label + path.suffix)
        shutil.copyfile(path, target)
        expected = {c.name: port_values(c) for c in layout.each_cell()}
        # Check actual serialized proxy data without following a registered library.
        loaded = pya.Layout()
        loaded.read(str(target))
        for cell in loaded.each_cell():
            values = [m.value for m in cell.each_meta_info() if m.name.startswith(PORT_PREFIX)]
            assert sorted(v["name"] for v in values) == sorted(p["name"] for p in expected[cell.name]), label
        files[target.name] = expected

    def change(lv, top, **params):
        lv.transaction("Port persistence test")
        next(top.each_inst()).change_pcell_parameters(params)
        lv.commit()

    file1 = out / "normal-save.gds"
    v1, ly1, top1 = view(file1, .002)
    raw = pya.Layout()
    raw.read(str(file1))
    assert not any(m.name.startswith(PORT_PREFIX) for c in raw.each_cell() for m in c.each_meta_info())
    geometry = shape_snapshot(top1)
    mw.menu().action("file_menu.save").trigger()
    snapshot("initial", file1, ly1)
    assert shape_snapshot(top1) == geometry
    # A format conflict must leave the previous proxy records intact.
    key = "kfactory:settings:meta_format"
    proxy = next(top1.each_inst()).cell
    saved = [m.name for m in proxy.each_meta_info() if m.name.startswith(PORT_PREFIX)]
    assert len(saved) == 2
    ly1.add_meta_info(pya.LayoutMetaInfo(key, "v2", "", True))
    with patch.object(pya, "MessageBox") as box:
        mw.menu().action("file_menu.save").trigger()
        box.warning.assert_called_once()
        assert "v2" in box.warning.call_args.args[1]
    assert ly1.meta_info_value(key) == "v2"
    assert [m.name for m in proxy.each_meta_info() if m.name.startswith(PORT_PREFIX)] == saved
    ly1.add_meta_info(pya.LayoutMetaInfo(key, "v3", "", True))
    change(v1, top1, length=22., width=.8)
    mw.menu().action("file_menu.save").trigger()
    snapshot("edited", file1, ly1)
    ports = port_values(next(top1.each_inst()).cell)
    assert len(ports) == 2 and ports[1]["center"] == [22., 0.] and ports[1]["width"] == .8
    change(v1, top1, ports=False)
    mw.menu().action("file_menu.save").trigger()
    snapshot("ports-disabled", file1, ly1)
    assert read_ports(next(top1.each_inst()).cell) == []
    mw.menu().action("edit_menu.undo").trigger()
    mw.menu().action("file_menu.save").trigger()
    snapshot("undo", file1, ly1)
    assert len(read_ports(next(top1.each_inst()).cell)) == 2
    mw.menu().action("edit_menu.redo").trigger()
    mw.menu().action("file_menu.save").trigger()
    snapshot("redo", file1, ly1)
    assert read_ports(next(top1.each_inst()).cell) == []
    change(v1, top1, ports=True)
    file2 = out / "normal-save-all.gds"
    v2, ly2, top2 = view(file2, .001)
    change(v2, top2, length=40., width=1.2)
    mw.menu().action("file_menu.save_all").trigger()
    snapshot("all-first", file1, ly1)
    snapshot("all-second", file2, ly2)

    original = rt.provider.add_port
    try:
        def first_only(cell, name, *args, **kwargs):
            if name == "1":
                original(cell, name, *args, **kwargs)
        rt.provider.add_port = first_only
        rt.pcell_library.refresh()
        mw.menu().action("file_menu.save_all").trigger()
        snapshot("refresh-one", file2, ly2)
        assert len(read_ports(next(top2.each_inst()).cell)) == 1
        rt.provider.add_port = lambda *args, **kwargs: None
        rt.pcell_library.refresh()
        mw.menu().action("file_menu.save_all").trigger()
        snapshot("refresh-zero", file2, ly2)
        assert read_ports(next(top2.each_inst()).cell) == []
    finally:
        rt.provider.add_port = original
        rt.pcell_library.refresh()
    mw.menu().action("file_menu.save_all").trigger()
    snapshot("refresh-restored", file2, ly2)

    # Real Save As dialogs, including options; no replacement of native actions.
    pya.QApplication.setAttribute(pya.Qt.AA_DontUseNativeDialogs, True)
    for extension in ("oas", "gds"):
        target = out / ("normal-save-as." + extension)
        errors, titles = [], []
        timer = pya.QTimer()
        timer.interval = 100
        ticks = [0]
        def accept_dialog():
            ticks[0] += 1
            dlg = pya.QApplication.activeModalWidget()
            if dlg is None:
                return
            try:
                titles.append(str(dlg.windowTitle))
                (out / "port-save-dialogs.json").write_text(json.dumps(titles))
                if ticks[0] > 50:
                    raise RuntimeError("Save As dialog did not complete")
                if hasattr(dlg, "selectFile"):
                    filters = dlg.nameFilters
                    if callable(filters):
                        filters = filters()
                    selected = next(f for f in filters if ("OASIS" if extension == "oas" else "GDS2") in f)
                    dlg.selectNameFilter(selected)
                    dlg.setDirectory(str(out))
                    dlg.selectFile(target.name)
                    dlg.accept()
                elif dlg.windowTitle == "Save Layout Options":
                    dlg.accept()
                else:
                    raise RuntimeError("Unexpected dialog: " + str(dlg.windowTitle))
            except Exception as error:
                errors.append(str(error))
                dlg.reject()
        timer.timeout = accept_dialog
        timer.start()
        try:
            mw.menu().action("file_menu.save_as").trigger()
        finally:
            timer.stop()
        assert not errors, errors
        assert target.exists(), titles
        snapshot("save-as-" + extension, target, ly2)

    # The inherited Bragg helper paths can have odd DBU widths, which OASIS
    # cannot encode. Use GDS for the all-component geometry regression.
    file2 = target
    # Every bundled component and the router: geometry helpers and metadata agree.
    all_top = ly2.create_cell("ALL_COMPONENTS")
    for name in rt.pcell_library.layout().pcell_names():
        cell = ly2.create_cell(name, rt.definition.component_library, {})
        all_top.insert(pya.CellInstArray(cell.cell_index(), pya.Trans()))
        paths = sum(sum(s.is_path() for s in cell.shapes(ly2.layer(*wg.pair("port"))).each())
                    for wg in rt.definition.process.waveguides)
        assert len(read_ports(cell)) == paths, name
    route = ly2.create_cell("PolygonWG_v10", rt.definition.routing_library,
                           {"path_obj": pya.DPath([pya.DPoint(0,0),pya.DPoint(20,0),pya.DPoint(20,20)], .5), "radius": 5})
    all_top.insert(pya.CellInstArray(route.cell_index(), pya.Trans()))
    assert len(read_ports(route)) == 2
    mw.menu().action("file_menu.save").trigger()
    snapshot("all-components", file2, ly2)

    # Explicit removal must not be undone by the next save.
    current = next(top1.each_inst()).cell
    cleanup_cell(current, ly1, rt.definition.process, "ports")
    pwb.runtime.prepare_save(ly1)
    assert read_ports(current) == []
    assert not any(m.name.startswith(PORT_PREFIX) for m in current.each_meta_info())
    assert rt.extractor.extract(ly1, top1)[0]["ports"] == []
    mw.menu().action("file_menu.save_all").trigger()
    snapshot("removed", file1, ly1)

    # Static metadata and unrelated libraries must not be overwritten by a save.
    static = ly1.create_cell("STATIC")
    from photonic_workbench.ports import add_port
    add_port(static, "s", pya.DPoint(1, 2), 90, .5, pya.LayerInfo(100,9), pya.LayerInfo(31,1))
    before = port_values(static)
    foreign = pya.Library()
    foreign.layout().create_cell("FOREIGN")
    foreign.register("PWB_PortTest_Foreign")
    proxy = ly1.create_cell("FOREIGN", "PWB_PortTest_Foreign")
    proxy.add_meta_info(pya.LayoutMetaInfo("kfactory:ports:99", {"keep": True}, "", True))
    pwb.runtime.prepare_save(ly1)
    assert port_values(static) == before
    assert proxy.meta_info_value("kfactory:ports:99") == {"keep": True}
    # Removal from a static cell and helper cleanup remove information too.
    cleanup_cell(static, ly1, rt.definition.process, "ports")
    assert read_ports(static) == []
    # Report an incomplete external definition through the normal UI error path.
    static.add_meta_info(pya.LayoutMetaInfo(PORT_PREFIX + "0", {"cross_section": "missing"}, "", True))
    try:
        read_ports(static)
    except ValueError as error:
        assert static.name in str(error)
    else:
        raise AssertionError("Missing cross section accepted")
    clear_port_metadata(static)
    # Lifecycle: repeated install did not duplicate callbacks; uninstall detaches.
    pwb.uninstall()
    assert len(save_hooks._hooks) == 0
    pwb.install()
    assert len(save_hooks._hooks) == 3
    rt.router.watcher.timer.stop()
    return dict(status="passed", files=files, standard_save=True, undo_redo=True,
                refresh=True, all_pcells=len(rt.pcell_library.layout().pcell_names()), router=True, save_as_gds_oasis=True,
                removed_ports_stay_removed=True, foreign_and_static_untouched=True)
