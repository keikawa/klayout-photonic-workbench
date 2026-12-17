# SPDX-License-Identifier: MPL-2.0
"""Technology ownership, collision handling, and display validation."""
from dataclasses import replace
import xml.etree.ElementTree as ET
import pya
from photonic_workbench import BUNDLED_PDK_FILE, runtime
from photonic_workbench.pdk import load_pdk
from photonic_workbench.technology import layer_display_xml, prepare_technology
from pdk_fixture import write_technology


def check_technology(output_dir):
    general = load_pdk(BUNDLED_PDK_FILE)
    folder = output_dir / "technology validation"
    lyt = write_technology(folder, "PWB_Collision", dbu=0.004)
    definition = replace(general, process=replace(general.process, process_id="tech-check"), technology_file=lyt)
    # A same-name technology with different DBU or I/O settings must not be reused silently.
    tech = pya.Technology.create_technology(definition.technology)
    tech.load(str(lyt))
    tech.dbu = 0.005
    before = set(pya.Library.library_names())
    for conflict in ("dbu", "writer", "resolved_writer"):
        if conflict in ('writer', 'resolved_writer'):
            if conflict == 'resolved_writer':
                tech.assign(prepare_technology(definition))
            else:
                tech.load(str(lyt))
            options = tech.save_layout_options
            options.gds2_max_vertex_count = 4000
            tech.save_layout_options = options
        xml = tech.to_xml()
        try:
            runtime.register_pdk(definition)
        except ValueError as exc:
            assert "Registered Technology differs" in str(exc), str(exc)
        else:
            raise AssertionError("Conflicting Technology accepted: " + conflict)
        assert tech.to_xml() == xml
        assert set(pya.Library.library_names()) == before
    pya.Technology.remove_technology(definition.technology)
    # Re-register a Technology restored from our own resolved display configuration.
    restored = pya.Technology.create_technology(definition.technology)
    restored.assign(prepare_technology(definition))
    registered = runtime.register_pdk(definition)
    assert registered.definition == definition
    assert definition.component_library in pya.Library.library_names()
    registered.stop()
    runtime._runtimes.pop(definition.key)
    for library in (registered.pcell_library, registered.router.library):
        library.delete()
    pya.Technology.remove_technology(definition.technology)
    # Existing names in .lyp are resolved by process roles, not their display labels.
    style = folder / "GeneralPhotonics.lyp"
    tree = ET.parse(style)
    leaf = next(node for node in tree.iter("group-members") if node.findtext("source") == "WG0.core")
    leaf.find("name").text = "Display label may change"
    tree.write(style, encoding="utf-8")
    result = ET.fromstring(layer_display_xml(general.process, style))
    metals = next(node for node in result.findall("properties") if node.findtext("name") == "Metals")
    entries = {node.findtext("name"): node.findtext("source") for node in metals.findall("group-members")}
    assert all(entries["MET%d" % n] == "%d/0" % (20 + n) for n in range(3))
    assert not any(node.findtext("name") in ("MET1", "MET2", "MET1.core", "MET2.core") for node in result.findall("properties"))
    leaf = next(node for node in result.iter("group-members") if node.findtext("name") == "Display label may change")
    assert leaf.findtext("source") == "0/0"
    # A typo or obsolete numeric source is rejected before any registration.
    for value in ("WG0.typo", "0/0"):
        tree = ET.parse(style)
        tree.find(".//group-members/source").text = value
        tree.write(style, encoding="utf-8")
        before_tech = set(pya.Technology.technology_names())
        try:
            runtime.register_pdk(definition)
        except ValueError as exc:
            assert "Unknown layer display source" in str(exc), str(exc)
        else:
            raise AssertionError("Invalid display source accepted")
        assert set(pya.Technology.technology_names()) == before_tech
        assert set(pya.Library.library_names()) == before
    # Metadata is derived only from .lyt; invalid units are rejected there.
    for dbu in (0, -0.001):
        write_technology(folder, "PWB_InvalidDbu", dbu=dbu)
        try:
            replace(definition, technology_file=lyt)
        except ValueError as exc:
            assert "dbu" in str(exc)
        else:
            raise AssertionError("Invalid Technology dbu accepted")
    check_operation_settings(output_dir)
    return dict(status="passed", collision_rejected=True, symbolic_display=True, invalid_display_rejected=True, operation_settings=True)


def check_operation_settings(output_dir):
    """Native dialogs: Cancel and failed output must not persist changed inputs."""
    from unittest.mock import patch
    from photonic_workbench import settings, trench
    app = pya.Application.instance()
    mw = app.main_window()
    general = load_pdk(BUNDLED_PDK_FILE)
    keys = [general.setting_key("default_bend_radius_um"),
            general.setting_key("trench_width_um"),
            general.setting_key("trench_corner_radius_um")]
    previous = [app.get_config(key) for key in keys]
    timer = pya.QTimer()
    timer.setSingleShot(True)
    errors = []

    def invoke(command, field, initial, value, accept, image=None):
        dialogs = []
        def respond():
            dialog = pya.QApplication.activeModalWidget()
            dialogs.append(dialog)
            try:
                spin = dialog.findChild(field)
                assert spin.value == initial, (field, spin.value, initial)
                spin.setValue(value)
                if image:
                    dialog.grab().save(str(output_dir / image))
                buttons = next(w for w in dialog.children() if isinstance(w, pya.QDialogButtonBox))
                buttons.button(pya.QDialogButtonBox.Ok if accept else pya.QDialogButtonBox.Cancel).click()
                assert not dialog.isVisible()
            except Exception as error:
                errors.append(error)
                if dialog is not None:
                    dialog.reject()
        timer.timeout = respond
        timer.start(0)
        try:
            command()
        finally:
            assert dialogs and dialogs[0]._destroyed()
        assert not errors, errors

    try:
        settings.write_float_config(keys[0], 7)
        settings.write_float_config(keys[1], 3)
        settings.write_float_config(keys[2], 1.2)
        assert settings.read_float_config(keys[0], 0) == 7
        assert trench.read_trench_width_um(general) == 3
        context = {"main_window": mw}
        with patch("photonic_workbench.trench.generate_trench_copy") as output:
            invoke(lambda: trench.run(context, general), "trench_width_um", 3, 4, False)
            output.assert_not_called()
            assert trench.read_trench_width_um(general) == 3
            invoke(lambda: trench.run(context, general), "trench_width_um", 3, 4, True, "trench-settings.png")
            output.assert_called_once_with(context, 4, general, corner_radius_um=1.2)
            assert trench.read_trench_width_um(general) == 4
        with patch("photonic_workbench.trench.generate_trench_copy") as output:
            invoke(lambda: trench.run(context, general), "trench_corner_radius_um", 1.2, .8, True)
            output.assert_called_once_with(context, 4, general, corner_radius_um=.8)
            assert trench.read_corner_radius_um(general, 4) == .8
        with patch("photonic_workbench.trench.generate_trench_copy", side_effect=OSError("Test output failure")):
            try:
                invoke(lambda: trench.run(context, general), "trench_width_um", 4, 5, True)
            except OSError:
                pass
            else:
                raise AssertionError("Output failure was swallowed")
            assert trench.read_trench_width_um(general) == 4
        assert trench.read_corner_radius_um(general, 4) == .8
    finally:
        timer.stop()
        timer._destroy()
        for key, value in zip(keys, previous):
            app.set_config(key, value or "")
        app.commit_config()
