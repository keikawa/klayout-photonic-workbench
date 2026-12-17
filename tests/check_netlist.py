# SPDX-License-Identifier: MPL-2.0
"""Small circuits with independently known topology, run in real KLayout."""
import csv
import json
import math
from unittest.mock import patch
import pya
from photonic_workbench.extractor import Extractor
from photonic_workbench.component_records import add_component_record, RECORD_KEY
from photonic_workbench.ports import add_port, _write_port
from photonic_workbench.netlist import write_export
from photonic_workbench.extraction_ui import create_dialog
from photonic_workbench import runtime


def check_netlist(output_dir):
    rt = next(r for r in runtime._runtimes.values() if r.definition.technology == "GeneralPhotonics")
    ex = Extractor(rt.definition.process, lambda: None)
    wg = rt.definition.process.waveguides[0]
    core = pya.LayerInfo(*wg.pair("core"))
    helper = pya.LayerInfo(*wg.pair("port"))
    text, record = pya.LayerInfo(100, 9), pya.LayerInfo(104, 9)

    def design():
        ly = pya.Layout()
        ly.dbu = .001
        return ly, ly.create_cell("TOP")

    def straight(ly, name="Straight", length=10, width=.5):
        cell = ly.create_cell(name)
        cell.shapes(core).insert(pya.DBox(0, -width / 2, length, width / 2))
        add_port(cell, "1", pya.DPoint(0, 0), 180, width, text, helper)
        add_port(cell, "2", pya.DPoint(length, 0), 0, width, text, helper)
        add_component_record(cell, name, [wg.name], dict(length=length, width=width))
        return cell

    def place(top, cell, x=0, y=0, angle=0, mirror=False, mag=1):
        return top.insert(pya.DCellInstArray(cell.cell_index(), pya.DCplxTrans(mag, angle, mirror, x, y)))

    def codes(result):
        return {i["code"] for i in result["diagnostics"]}

    # Array expansion + exact circuit: three series guides, 2 internal nets.
    ly, top = design()
    cell = straight(ly)
    top.insert(pya.DCellInstArray(cell.cell_index(), pya.DTrans(), pya.DVector(10, 0), pya.DVector(0, 20), 3, 1))
    count_before = ly.layers()
    result = ex.netlist(ly, top)
    assert result["valid"], result["diagnostics"]
    assert len(result["components"]) == 3 and len(result["nets"]) == 2 and len(result["open_ports"]) == 2
    assert len({c["component_id"] for c in result["components"]}) == 3
    assert ly.layers() == count_before
    assert ex.netlist(ly, top) == result
    target = output_dir / "series.netlist.json"
    write_export(result, target)
    contents = target.read_bytes()
    write_export(ex.netlist(ly, top), target)
    assert target.read_bytes() == contents
    with patch("photonic_workbench.netlist.os.replace", side_effect=OSError("test write failure")):
        try:
            write_export(result, target)
        except OSError:
            pass
        else:
            raise AssertionError("Write failure hidden")
    assert target.read_bytes() == contents
    assert not list(output_dir.glob(".series.netlist.json.*.tmp"))
    bad = dict(result, valid=False)
    try:
        write_export(bad, target)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid netlist exported")
    assert target.read_bytes() == contents
    write_export(bad, output_dir / "invalid.extraction.json", "report")
    write_export(result, output_dir / "series.csv", "components")
    with (output_dir / "series.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 3 and json.loads(rows[0]["params_json"])["length"] == 10

    # Full transform is composed before coordinates and widths are exported.
    ly, top = design()
    child = ly.create_cell("Nested")
    s = straight(ly)
    place(child, s)
    place(child, s, 10)
    transform = pya.DCplxTrans(2, 37, True, 100, 200)
    top.insert(pya.DCellInstArray(child.cell_index(), transform))
    rotated = ex.netlist(ly, top)
    assert rotated["valid"] and len(rotated["nets"]) == 1
    port = rotated["components"][0]["ports"][1]
    expected = transform * pya.DPoint(10, 0)
    assert math.dist((port["center"]["x"], port["center"]["y"]), (expected.x, expected.y)) < 1e-10
    assert port["width"] == 1 and abs(port["angle_deg"] - 37) < 1e-10
    assert rotated["components"][0]["params"]["length"] == 10
    assert rotated["components"][0]["placement"]["magnification"] == 2

    # Export root interfaces only when explicitly declared. Nested interfaces
    # are aliases, not extra instances at a junction.
    ly, top = design()
    s = straight(ly)
    wrapper = ly.create_cell("Wrapper")
    place(wrapper, s)
    add_port(wrapper, "in", pya.DPoint(0, 0), 180, .5, text, helper)
    place(top, wrapper)
    place(top, s, 10)
    add_port(top, "input", pya.DPoint(0, 0), 180, .5, text, helper)
    add_port(top, "output", pya.DPoint(20, 0), 0, .5, text, helper)
    named = ex.netlist(ly, top)
    assert named["valid"] and len(named["components"]) == 2 and len(named["nets"]) == 1
    assert len(named["external_ports"]) == 2 and not named["open_ports"]

    # Crossed physical guides have no coincident endpoints: no invented junction.
    ly, top = design()
    s = straight(ly)
    place(top, s, -5)
    place(top, s, 0, -5, 90)
    crossed = ex.netlist(ly, top)
    assert crossed["valid"] and not crossed["nets"] and len(crossed["open_ports"]) == 4

    # Nonmatching layer/type, finite gap, width, orientation and three-way ambiguity.
    for case in ("gap", "width", "angle", "three", "layer", "vertical", "duplicate"):
        ly, top = design()
        s = straight(ly)
        t = straight(ly, "Other", width=.8 if case == "width" else .5)
        if case in ("layer", "vertical", "duplicate"):
            from photonic_workbench.ports import clear_port_metadata, read_ports
            ports = read_ports(t)
            clear_port_metadata(t)
            for i, p in enumerate(ports):
                if case == "layer":
                    p.layer = pya.LayerInfo(77, 0)
                if case == "vertical":
                    p.port_type = "vertical"
                if case == "duplicate":
                    p.name = "same"
                _write_port(t, p, i)
        place(top, s)
        place(top, t, 10.002 if case == "gap" else 10, angle=90 if case == "angle" else 0)
        if case == "three":
            place(top, t, 10)
        checked = ex.netlist(ly, top)
        if case in ("gap", "layer", "vertical"):
            assert checked["valid"] and not checked["nets"], (case, checked)
        else:
            expected_code = dict(width="width_mismatch", angle="direction_mismatch", three="ambiguous_connection", duplicate="invalid_port_name")[case]
            assert not checked["valid"] and expected_code in codes(checked), (case, checked)

    # Independently quantized placements can differ by 1 DBU. Floating-point
    # bucket boundaries must not accidentally turn this into an open connection.
    from photonic_workbench.netlist import connect_ports
    near = []
    for i, (x, angle) in enumerate(((.009999999999999998, 0), (.011, 180))):
        near.append(dict(component_id=str(i), ports=[dict(name="p", center=dict(x=x, y=0),
            layer=dict(layer=0, datatype=0), width=.5, angle_deg=angle,
            port_type="optical", source="metadata")]))
    issues=[]
    nets, opens, _ = connect_ports(near, [], .001, issues)
    assert len(nets) == 1 and not opens and not issues

    # A missing definition, malformed JSON or flattened multi-record cell is
    # visible as an error instead of silently dropping parts of the circuit.
    for case in ("geometry", "record", "flatten", "legacy"):
        ly, top = design()
        s = straight(ly)
        place(top, s)
        if case == "geometry":
            top.shapes(core).insert(pya.DBox(20, 0, 30, .5))
        elif case == "record":
            s.remove_meta_info(RECORD_KEY)
            s.shapes(record).clear()
            s.shapes(record).insert(pya.DText("[]", pya.DTrans()))
        elif case == "flatten":
            s.shapes(record).insert(pya.DText(s.meta_info_value(RECORD_KEY), pya.DTrans()))
            s.remove_meta_info(RECORD_KEY)
            place(top, s, 10)
            top.flatten(True)
        else:
            from photonic_workbench.ports import clear_port_metadata
            # Legacy layouts placed names directly at port centers. Build that
            # historical format explicitly, independent of current label styling.
            from photonic_workbench.ports import read_ports
            old_ports = read_ports(s)
            s.shapes(text).clear()
            for port in old_ports:
                s.shapes(text).insert(pya.DText(port.name, pya.DTrans(port.trans.disp)))
            clear_port_metadata(s)
        checked = ex.netlist(ly, top)
        assert not checked["valid"], (case, checked)
        assert dict(geometry="unrepresented_geometry", record="invalid_record", flatten="multiple_records", legacy="legacy_port")[case] in codes(checked)

    # Real PCell + router: lengths remain full precision, no dependency on the
    # router's tracking properties, and library-free GDS readback gives the circuit.
    ly, top = design()
    s = ly.create_cell("WG_Straight", rt.definition.component_library, dict(length=10, width=.5))
    place(top, s)
    route = rt.router.create_cell(ly, pya.DPath([pya.DPoint(10, 0), pya.DPoint(35.123, 0)], .5), 10, wg)
    place(top, route)
    place(top, s, 35.123)
    real = ex.netlist(ly, top)
    assert real["valid"] and len(real["nets"]) == 2, real
    route_record = next(c for c in real["components"] if c["component"] == "PolygonWG")
    assert abs(route_record["params"]["length"] - 25.123) < 1e-10
    runtime.prepare_save(ly)
    filename = output_dir / "netlist-roundtrip.gds"
    ly.write(str(filename))
    readback = pya.Layout()
    options = pya.LoadLayoutOptions()
    options.enable_properties = True
    options.enable_text_objects = True
    readback.read(str(filename), options)
    # Layout.read can restore library proxies; turn them into static cells so
    # extraction has to use file-resident data rather than the registered source.
    for cell in list(readback.each_cell()):
        if cell.is_library_cell() or cell.is_pcell_variant():
            readback.convert_cell_to_static(cell.cell_index())
    restored = ex.netlist(readback, readback.cell("TOP"))
    assert restored["valid"] and len(restored["nets"]) == 2 and len(restored["components"]) == 3, restored
    assert [c["params"] for c in restored["components"]] == [c["params"] for c in real["components"]]

    # Exercise the actual clicked(bool) signal, including when export is disabled.
    for data in (real, dict(real, valid=False)):
        dialog = create_dialog(data, pya.Application.instance().main_window())
        try:
            assert dialog.findChild("export_extraction").isEnabled() == data["valid"]
            dialog.show()
            assert dialog.isVisible()
            if data["valid"]:
                with patch.object(pya, "FileDialog") as chooser, patch.object(pya, "MessageBox") as box:
                    chooser.ask_save_file_name.side_effect = RuntimeError("Test dialog failure")
                    dialog.findChild("export_extraction").click()
                    box.warning.assert_called_once()
                    assert dialog.isVisible()
            dialog.findChild("close_extraction").click()
            assert not dialog.isVisible()
        finally:
            dialog._destroy()
    return dict(status="passed", array=True, transforms=True, hierarchy=True, explicit_external_ports=True,
                ambiguity_rejected=True, crossing_not_connected=True, atomic_export=True,
                full_precision_routes=True, gds_readback=True, native_dialog=True)
