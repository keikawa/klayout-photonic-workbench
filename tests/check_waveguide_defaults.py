# SPDX-License-Identifier: MPL-2.0
"""PDK defaults feed new components/routes without replacing explicit dimensions."""
import json
import math
import pya
from photonic_workbench import BUNDLED_PDK_FILE, runtime
from photonic_workbench.pdk import load_pdk
from pdk_fixture import write_technology
from check_geometry import shape_snapshot


def check_waveguide_defaults(output_dir):
    import photonic_workbench as pwb
    general = runtime.current_runtime()
    assert general.definition.waveguide_defaults.width_um == .44
    assert general.definition.waveguide_defaults.bend_radius_um == 5.
    folder = output_dir / 'waveguide defaults'
    folder.mkdir()
    manifest = json.loads(BUNDLED_PDK_FILE.read_text(encoding='utf-8'))
    manifest['pcells'] = str(general.definition.pcell_file)
    manifest['waveguide_defaults'] = dict(width_um=.8, bend_radius_um=10.)
    process = json.loads(BUNDLED_PDK_FILE.with_name('process.json').read_text(encoding='utf-8'))
    process['id'] = 'defaults-test'
    (folder/'pdk.json').write_text(json.dumps(manifest), encoding='utf-8')
    (folder/'process.json').write_text(json.dumps(process), encoding='utf-8')
    write_technology(folder, 'PWB_Defaults')
    changed = runtime.register_pdk(load_pdk(folder/'pdk.json'))
    assert changed.provider is general.provider
    common = {
        'WG_Straight': ('width',), 'WG_Taper': ('start_width',), 'WG_TaperExp': ('start_width',),
        'WG_RectSpiral': ('width', 'radius'), 'WG_EdgeCoupler': ('wg1_width',),
        'WG_Bend90': ('width', 'radius'), 'WG_SBend': ('width', 'radius'), 'WG_SBendCos': ('width',),
        'WG_DirectionalCoupler': ('width', 'radius'), 'WG_MMI1x2': ('width', 'radius'),
        'WG_MMI2x2': ('width', 'radius'), 'WG_Microring': ('width', 'bend_radius'),
        'WG_Racetrack': ('width', 'bend_radius'), 'WG_Cross': ('width',),
        'WG_BraggGrating': ('taper_start_width',), 'WG_Termination': ('width',),
    }
    original_layout, changed_layout = pya.Layout(), pya.Layout()
    original_layout.technology_name = general.definition.technology
    changed_layout.technology_name = changed.definition.technology
    for name, keys in common.items():
        before = original_layout.create_cell(name, general.definition.component_library, {})
        after = changed_layout.create_cell(name, changed.definition.component_library, {})
        old_params, new_params = before.pcell_parameters_by_name(), after.pcell_parameters_by_name()
        explicit = {}
        for key in keys:
            is_radius = 'radius' in key
            assert old_params[key] == (5. if is_radius else .44), (name, key, old_params[key])
            assert new_params[key] == (10. if is_radius else .8), (name, key, new_params[key])
            explicit[key] = old_params[key]
        # All remaining recipe dimensions and explicit parameter geometry stay unchanged.
        assert {k: v for k, v in old_params.items() if k not in keys} == {
            k: v for k, v in new_params.items() if k not in keys}, name
        retained = changed_layout.create_cell(name, changed.definition.component_library, explicit)
        assert shape_snapshot(retained) == shape_snapshot(before), name
    for name in ('GC_Focusing', 'GC_Focusing_Elliptic', 'WG_StraightRib', 'Elec_CoplanarLine'):
        a = original_layout.create_cell(name, general.definition.component_library, {})
        b = changed_layout.create_cell(name, changed.definition.component_library, {})
        assert shape_snapshot(a) == shape_snapshot(b), name
    assert general.router.get_default_radius() == 5. and changed.router.get_default_radius() == 10.
    direct = changed_layout.create_cell('PolygonWG_v10', changed.definition.routing_library, {})
    assert direct.pcell_parameters_by_name()['radius'] == 10.
    assert direct.pcell_parameters_by_name()['path_obj'].width == .8

    mw = pya.Application.instance().main_window()
    cv = mw.create_layout(changed.definition.technology, 1)
    view, layout = mw.current_view(), cv.layout()
    top = layout.create_cell('DEFAULT_ROUTES')
    cv.cell = top
    path_layer = layout.layer(0, 2)
    def draw_path(y, expected_radius):
        top.shapes(path_layer).insert(pya.DPath([pya.DPoint(0, y), pya.DPoint(60, y)], .7))
        changed.router.watcher.on_timeout()
        inst = list(top.each_inst())[-1]
        params = inst.pcell_parameters_by_name()
        assert top.shapes(path_layer).is_empty()
        assert math.isclose(params['path_obj'].width, .7) and params['radius'] == expected_radius, params
    draw_path(-100, 10.)
    changed.router.set_default_radius(12.)
    draw_path(-200, 12.)
    # The routing bar remains an operation override, not a mutation of PDK/PCell defaults.
    bend = layout.create_cell('WG_Bend90', changed.definition.component_library, {})
    assert bend.pcell_parameters_by_name()['radius'] == 10.
    changed.router.set_default_radius(10.)
    straight = layout.create_cell('WG_Straight', changed.definition.component_library, {'width':.6, 'length':10.})
    for x in (0., 50.):
        top.insert(pya.DCellInstArray(straight.cell_index(), pya.DTrans(x, 0.)))
    view.add_missing_layers()
    view.zoom_box(pya.DBox(-10, -20, 70, 20))
    toolbar = pwb._routing_toolbar
    toolbar.refresh()
    toolbar.connect()
    tool = toolbar.active_plugin()
    tool.mouse_click_event(pya.DPoint(10, 0), pya.ButtonState.LeftButton, True)
    assert tool.start is not None, toolbar.status.text
    tool.mouse_click_event(pya.DPoint(50, 0), pya.ButtonState.LeftButton, True)
    routes = [i for i in top.each_inst() if 'path_obj' in i.pcell_parameters_by_name()]
    assert len(routes) == 3, toolbar.status.text
    assert all(math.isclose(a, b) for a, b in zip(
        sorted(i.pcell_parameters_by_name()['path_obj'].width for i in routes), [.6, .7, .7]))
    assert sorted(i.pcell_parameters_by_name()['radius'] for i in routes) == [10., 10., 12.]
    view.switch_mode('select')
    mw.create_layout(general.definition.technology, 1)
    toolbar.refresh()
    return dict(status='passed', shared_pcell_defaults=len(common), isolated_pdks=True,
                device_dimensions_preserved=True, explicit_geometry_preserved=True,
                path_width_preserved=True, port_width_preserved=True, routing_override_preserved=True)
