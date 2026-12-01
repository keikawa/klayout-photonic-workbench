# SPDX-License-Identifier: MPL-2.0
"""Run in KLayout with startup enabled; reference mode uses explicit snapshots."""
import json
import os
from pathlib import Path
import sys
import traceback
import pya

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / "tests"))
from capture_inherited import capture, load_reference

report = {"status": "failed"}
report_path = Path(os.environ["PWB_CHECK_REPORT"])
reference = os.environ.get("PWB_REFERENCE") == "1"
try:
    app = pya.Application.instance()
    expected_home = Path(os.environ["KLAYOUT_HOME"]).resolve()
    assert Path(app.application_data_path()).resolve() == expected_home
    production = Path.home() / "KLayout"
    assert all(Path(p).resolve() != production.resolve() for p in app.klayout_path())
    if reference:
        assert "photonic_workbench" not in sys.modules
        ns = load_reference(repo)
        report["klayout_version"] = app.version()
        report["application_data_path"] = app.application_data_path()
    else:
        assert "photonic_workbench" in sys.modules, "Package did not auto-load"
        import photonic_workbench as pwb
        report.update(pwb.environment_info())
        expected_package = Path(os.environ["PWB_EXPECT_PACKAGE"]).resolve()
        assert Path(pwb.__file__).resolve().is_relative_to(expected_package)
        libraries = list(pya.Library.library_names())
        report["libraries"] = libraries
        assert "PhotonicsKit_PCells" not in libraries
        assert "PolygonWGLib_v10" not in libraries
        assert "GeneralPhotonics_PCells" in libraries
        assert "GeneralPhotonics_Routing" in libraries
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
    report["inheritance"] = capture(repo, ns, reference, expected_home)
    if not reference:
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
        from check_route_editing import check_route_editing
        report['route_editing'] = check_route_editing(expected_home)
        from check_route_properties import check_route_properties
        report['route_properties'] = check_route_properties(expected_home)
        from check_partial_properties import check_partial_properties
        report['partial_properties'] = check_partial_properties()
        from check_follow_modes import check_follow_modes
        report['follow_modes'] = check_follow_modes()
    app.set_config("photonic-workbench-environment-check", "passed")
    app.write_config(str(expected_home / "klayoutrc"))
    report["status"] = "passed"
except Exception:
    report["error"] = traceback.format_exc()
finally:
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
if report["status"] != "passed":
    raise RuntimeError(report["error"])
