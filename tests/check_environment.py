# SPDX-License-Identifier: MPL-2.0
"""Run integration checks in an isolated KLayout with package startup enabled."""
import json
import os
from pathlib import Path
import sys
import traceback
import pya

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / "tests"))
from check_geometry import check_geometry

report = {"status": "failed"}
report_path = Path(os.environ["PWB_CHECK_REPORT"])
try:
    app = pya.Application.instance()
    expected_home = Path(os.environ["KLAYOUT_HOME"]).resolve()
    assert Path(app.application_data_path()).resolve() == expected_home
    production = Path.home() / "KLayout"
    assert all(Path(p).resolve() != production.resolve() for p in app.klayout_path())
    assert "photonic_workbench" in sys.modules, "Package did not auto-load"
    import photonic_workbench as pwb
    report.update(pwb.environment_info())
    initial_runtime = pwb.runtime.current_runtime()
    mode_key = initial_runtime.definition.setting_key('routing_mode')
    toolbar = pwb._routing_toolbar
    assert not app.get_config(mode_key), 'Fresh install already has a saved mode'
    assert toolbar.route_mode(initial_runtime) == 'manhattan'
    toolbar.refresh()
    assert toolbar.mode_selector.currentText == 'Manhattan'
    for mode in ('shortest', 'manhattan'):
        app.set_config(mode_key, mode)
        toolbar.refresh()
        assert toolbar.route_mode(initial_runtime) == mode
        assert toolbar.mode_selector.currentText == mode.title()
    app.set_config(mode_key, '')
    toolbar.refresh()
    report['initial_routing_mode'] = 'manhattan'
    expected_package = Path(os.environ["PWB_EXPECT_PACKAGE"]).resolve()
    assert Path(pwb.__file__).resolve().is_relative_to(expected_package)
    libraries = list(pya.Library.library_names())
    report["libraries"] = libraries
    assert "PhotonicsKit_PCells" not in libraries
    assert "GeneralPhotonics_PCells" in libraries
    assert "GeneralPhotonics_Routing" in libraries
    assert set(initial_runtime.router.library.layout().pcell_names()) == {"PolygonWG_v10", "PolygonWG"}
    assert "PhotonicWorkbench_PCells" not in libraries
    assert "PhotonicWorkbench_Routing" not in libraries
    assert "PhotonicWorkbench_Legacy" not in pya.Technology.technology_names()
    assert not any(name.startswith("photonics.") for name in app.get_config_names())
    assert "GeneralPhotonics" in pya.Technology.technology_names()
    menu = app.main_window().menu()
    assert menu.is_valid(pwb.MENU_PATH)
    assert menu.is_valid(pwb.MENU_ROOT + ".extract")
    assert not menu.is_valid("tools_menu.photonics_extract_components")
    assert menu.is_valid("@toolbar.photonic_workbench_extract")
    assert menu.is_valid("@toolbar.photonic_workbench_check")
    pwb.install()
    assert sum(item == pwb.MENU_PATH for item in menu.items(pwb.MENU_ROOT)) == 1
    pwb.uninstall()
    assert not menu.is_valid(pwb.MENU_ROOT)
    assert not menu.is_valid("@toolbar.photonic_workbench_extract")
    assert not menu.is_valid("@toolbar.photonic_workbench_check")
    pwb.install()
    assert menu.is_valid(pwb.MENU_PATH)
    ns = pwb.runtime.current_runtime()
    report["menu_lifecycle"] = "passed"
    report["geometry"] = check_geometry(ns, expected_home)
    from check_trenches import check_trenches
    report['trench_rounding'] = check_trenches(ns, expected_home)
    from check_route_names import check_route_names
    report["route_names"] = check_route_names(ns, expected_home)
    from check_flatten_export import check_flatten_export
    report["flatten_export"] = check_flatten_export(ns, expected_home)
    from check_port_persistence import check_port_persistence
    report["port_persistence"] = check_port_persistence(expected_home)
    from check_process_json import check_process_json
    report['process_json'] = check_process_json(expected_home)
    from check_pdk_json import check_pdk_json
    report["pdk_json"] = check_pdk_json(expected_home)
    from check_waveguide_defaults import check_waveguide_defaults
    report["waveguide_defaults"] = check_waveguide_defaults(expected_home)
    from check_processes import check_processes
    report['process_isolation'] = check_processes(expected_home)
    from check_netlist import check_netlist
    report["netlist"] = check_netlist(expected_home)
    from check_integrity import check_integrity
    report["integrity"] = check_integrity(expected_home)
    from check_check_ui import check_check_ui
    report["connection_check"] = check_check_ui(expected_home)
    from check_overlaps import check_overlaps
    report['overlap_check'] = check_overlaps(expected_home)
    from check_component_metadata import check_component_metadata
    report['component_metadata'] = check_component_metadata(expected_home)
    from check_component_api import check_component_api
    report["component_api"] = check_component_api()
    from check_technology import check_technology
    report['technology'] = check_technology(expected_home)
    from check_routing import check_routing
    report['routing'] = check_routing(expected_home)
    from check_placement import check_placement
    report["placement"] = check_placement(expected_home)
    from check_path_length import check_path_length
    report["path_length"] = check_path_length(expected_home)
    from check_crossing import check_crossing
    report["crossing"] = check_crossing(expected_home)
    from check_termination import check_termination
    report["termination"] = check_termination(expected_home)
    from check_route_editing import check_route_editing
    report['route_editing'] = check_route_editing(expected_home)
    from check_component_resize import check_component_resize
    report['component_resize'] = check_component_resize(expected_home)
    from check_direct_moves import check_direct_moves
    report['direct_moves'] = check_direct_moves(expected_home)
    from check_array_follow import check_array_follow
    report['array_follow'] = check_array_follow(expected_home)
    from check_array_resize import check_array_resize
    report['array_resize'] = check_array_resize(expected_home)
    from check_route_properties import check_route_properties
    report['route_properties'] = check_route_properties(expected_home)
    from check_partial_properties import check_partial_properties
    report['partial_properties'] = check_partial_properties()
    from check_follow_modes import check_follow_modes
    report['follow_modes'] = check_follow_modes()
    # The next process must retain an explicit choice over the new default.
    app.set_config(mode_key, 'shortest')
    app.set_config("photonic-workbench-environment-check", "passed")
    app.write_config(str(expected_home / "klayoutrc"))
    report["status"] = "passed"
except Exception:
    report["error"] = traceback.format_exc()
finally:
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
if report["status"] != "passed":
    raise RuntimeError(report["error"])
