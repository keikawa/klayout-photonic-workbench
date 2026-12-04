# SPDX-License-Identifier: MPL-2.0
"""KLayout Photonic Workbench, with the bundled General Photonics PDK."""
from pathlib import Path
import pya

from . import runtime, settings, placement
from .routing_ui import RoutingToolbar
from .measurement_ui import MeasurementUI
from .check_ui import CheckUI
from .pdk import load_pdk

__version__ = "0.23.11"
BUNDLED_PDK_FILE = Path(__file__).resolve().parents[2] / "tech/GeneralPhotonics/pdk.json"
MENU_ROOT = "tools_menu.photonic_workbench"
MENU_ID = "info"
MENU_PATH = MENU_ROOT + "." + MENU_ID
_actions = []
_routing_toolbar = None
_measurement_ui = None
_check_ui = None


def environment_info():
    app = pya.Application.instance()
    return {
        "product": "KLayout Photonic Workbench",
        "version": __version__,
        "klayout_version": app.version(),
        "application_data_path": app.application_data_path(),
        "search_paths": list(app.klayout_path()),
        "module_file": __file__,
    }


def show_info():
    info = environment_info()
    message = (
        "KLayout Photonic Workbench " + __version__
        + "\nKLayout " + info["klayout_version"]
        + "\n\nSettings: " + info["application_data_path"]
        + "\n\nBundled PDK: General Photonics."
    )
    pya.MessageBox.info("KLayout Photonic Workbench", message, pya.MessageBox.Ok)


def uninstall():
    global _routing_toolbar, _measurement_ui, _check_ui
    if _check_ui is not None:
        _check_ui.close()
        _check_ui = None
    if _measurement_ui is not None:
        _measurement_ui.close()
        _measurement_ui = None
    if _routing_toolbar is not None:
        _routing_toolbar.close()
        _routing_toolbar = None
    placement.uninstall()
    settings.uninstall()
    runtime.stop()
    window = pya.Application.instance().main_window()
    if window is not None and window.menu().is_valid(MENU_ROOT):
        window.menu().delete_item(MENU_ROOT)
    for name in ("check", "extract"):
        path = "@toolbar.photonic_workbench_" + name
        if window is not None and window.menu().is_valid(path):
            window.menu().delete_item(path)
    _actions.clear()


def _add_action(name, title, callback):
    action = pya.Action()
    action.title = title
    action.on_triggered = callback
    pya.Application.instance().main_window().menu().insert_item(
        MENU_ROOT + ".end", name, action
    )
    _actions.append(action)
    return action


def install():
    global _routing_toolbar, _measurement_ui, _check_ui
    window = pya.Application.instance().main_window()
    if window is None:
        return False
    uninstall()
    window.menu().insert_menu("tools_menu.end", "photonic_workbench", "KLayout Photonic Workbench")
    default_pdk = load_pdk(BUNDLED_PDK_FILE)
    runtime.install(default_pdk)
    settings.install(default_pdk.component_library)
    placement.install(runtime.current_runtime)
    _routing_toolbar = RoutingToolbar(runtime.current_runtime)
    _measurement_ui = MeasurementUI(runtime.current_runtime)
    _check_ui = CheckUI(runtime.current_runtime)
    draw_action = _add_action("connect_ports", "Draw Waveguide", _routing_toolbar.connect)
    draw_action.icon = str(Path(__file__).with_name("waveguide.svg"))
    measure_action = _add_action("measure", "Measure Path Length", _measurement_ui.activate)
    measure_action.icon = str(Path(__file__).with_name("measure.svg"))
    check_action = _add_action("check", "Check", _check_ui.run)
    check_action.icon = str(Path(__file__).with_name("check.svg"))
    check_action.tool_tip = "Check optical connections and open ports"
    extract_action = _add_action('extract', 'Extract', lambda: runtime.run_command('extract'))
    extract_action.icon = str(Path(__file__).with_name('extract.svg'))
    extract_action.tool_tip = 'Extract components and optical netlist'
    # Group Workbench buttons after the standard toolbar buttons.
    menu = window.menu()
    for name in ("photonic_workbench_route", "photonic_workbench_measure"):
        action = menu.action("@toolbar." + name)
        menu.delete_item("@toolbar." + name)
        menu.insert_item("@toolbar.end", name, action)
    menu.insert_item("@toolbar.end", "photonic_workbench_check", check_action)
    menu.insert_item("@toolbar.end", "photonic_workbench_extract", extract_action)
    for name, title in (
        ("trench", "Generate Trench Copy"),
        ("flatten", "Flatten Instances and Remove Helpers"),
    ):
        _add_action(name, title, lambda name=name: runtime.run_command(name))
    _add_action(MENU_ID, "About / Environment", show_info)
    return True
