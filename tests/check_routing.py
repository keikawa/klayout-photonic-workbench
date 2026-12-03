# SPDX-License-Identifier: MPL-2.0
"""Routing acceptance: useful geometry and native editing behavior."""
import math
import random
import pya
from photonic_workbench import runtime
from photonic_workbench.route_planner import plan_route, ROUTE_MODES
from photonic_workbench.routing_ui import MODE, ports_in_box
from photonic_workbench.ports import read_ports


def check_geometry(start, a, end, b, radius, mode="shortest"):
    route = plan_route(start, a, end, b, radius, mode=mode)
    points = route.points
    angles = [math.atan2(q[1] - p[1], q[0] - p[0]) for p, q in zip(points, points[1:])]
    assert abs((math.degrees(angles[0]) - a + 180) % 360 - 180) < 1e-6
    assert abs((math.degrees(angles[-1]) - b) % 360 - 180) < 1e-6
    turns = [abs((v - u + math.pi) % (2 * math.pi) - math.pi) for u, v in zip(angles, angles[1:])]
    setbacks = [0.] + [radius * math.tan(t / 2) for t in turns] + [0.]
    lengths = [math.dist(p, q) for p, q in zip(points, points[1:])]
    assert all(length + 1e-7 >= setbacks[i] + setbacks[i + 1] for i, length in enumerate(lengths))
    expected = sum(lengths) - 2 * sum(setbacks) + radius * sum(turns)
    assert abs(expected - route.length) < 1e-6
    return route


def check_routing(output):
    import photonic_workbench as pwb
    result = {}
    small = check_geometry((0, 0), 0, (20, 1), 180, 5)
    assert 20 <= small.length < 20.1
    assert all(-1e-8 <= x <= 20 + 1e-8 and -1e-8 <= y <= 1 + 1e-8 for x, y in small.points)
    straight = check_geometry((0, 0), 0, (40, 0), 180, 5)
    assert straight.points == ((0, 0), (40, 0)) and straight.length == 40
    quarter = check_geometry((0, 0), 0, (5, 5), 270, 5)
    assert abs(quarter.length - math.pi * 5 / 2) < 1e-8
    check_geometry((0, 0), 0, (20, 10), 17, 5)
    for i in range(100):
        rng = random.Random(i)
        check_geometry((0, 0), rng.uniform(-180, 180), (rng.uniform(-100, 100), rng.uniform(-100, 100)),
                       rng.uniform(-180, 180), rng.uniform(1, 20))
    manhattan_small = check_geometry((0, 0), 0, (20, 1), 180, 5, 'manhattan')
    assert small.length < manhattan_small.length < 20.2
    assert 8 < manhattan_small.points[1][0] < 10  # Long axial leads, local S.
    z = check_geometry((0, 0), 0, (20, 20), 180, 5, 'manhattan')
    assert z.points == ((0, 0), (10., 0.), (10., 20.), (20, 20))
    assert abs(z.length - (20 + 5 * math.pi)) < 1e-8
    elbow = check_geometry((0, 0), 0, (20, 20), 270, 5, 'manhattan')
    assert elbow.points == ((0, 0), (20., 0.), (20, 20))
    # Below/at/above the 2R offset transition, no sudden detour or length jump.
    transition = [check_geometry((0, 0), 0, (20, y), 180, 5, 'manhattan')
                  for y in (9.9999, 10., 10.0001)]
    assert max(r.length for r in transition) - min(r.length for r in transition) < .001
    physical_cases = [(manhattan_small, 5.), (z, 5.), (elbow, 5.)]
    for i in range(100):
        rng = random.Random(i)
        a, b = [rng.uniform(-180, 180) for _ in range(2)]
        end = (rng.uniform(-100, 100), rng.uniform(-100, 100))
        radius = rng.uniform(1, 20)
        r = check_geometry((0, 0), a, end, b, radius, 'manhattan')
        backward = plan_route(end, b, (0, 0), a, radius, mode='manhattan')
        assert r.points == tuple(reversed(backward.points)) and r.length == backward.length
        assert r.length + 1e-7 >= plan_route((0, 0), a, end, b, radius).length
        if i < 20:
            physical_cases.append((r, radius))
    for a in range(0, 360, 90):
        for b in range(0, 360, 90):
            for end in ((2, 1), (20, 20), (-20, 0), (0, -20)):
                r = check_geometry((0, 0), a, end, b, 5., 'manhattan')
                if end == (2, 1):
                    physical_cases.append((r, 5.))
    result['routing_modes'] = dict(manhattan_small_offset_um=manhattan_small.length,
                                   centered_z=True, arbitrary_angles=100, cardinal_cases=64,
                                   reverse_clicks=True, offset_transition=True)
    result['geometry'] = dict(small_offset_um=small.length, straight_um=40, quarter_circle=True, arbitrary_angles=100)
    mw = pya.Application.instance().main_window()
    mw.resize(1200, 800)
    # Normal autorun adds the toolbar to an already visible main window.
    # Earlier -z checks only created it before showing/grabbing the window.
    mw.show()
    pwb.install()
    pya.QApplication.processEvents()
    assert pwb._routing_toolbar.toolbar.isVisible()
    assert pwb._routing_toolbar.mode_selector.isVisible()
    result['toolbar_added_to_visible_window'] = 'passed'
    cv = mw.create_layout('GeneralPhotonics', 1)
    view, layout = mw.current_view(), cv.layout()
    top = layout.create_cell('NATIVE_ROUTING_TEST')
    cv.cell = top
    active = runtime.current_runtime()
    active.router.watcher.timer.stop()
    checked_ports = 0
    components = pya.Layout()
    components.dbu = .001
    for name in active.pcell_library.layout().pcell_names():
        params = {'length':20.} if name == 'WG_StraightRib' else {}
        cell = components.create_cell(name, active.definition.component_library, params)
        for port in read_ports(cell):
            if port.port_type != 'optical':
                continue
            assert port.info.get('pwb_direction') == 'outward'
            polygons = list(pya.Region(cell.begin_shapes_rec(components.layer(port.layer))).each())
            distance = max(.002, min(port.width / 4, .1))
            def inside(sign):
                q = port.trans * pya.DPoint(sign * distance, 0)
                return any(poly.inside(q.to_itype(.001)) for poly in polygons)
            assert not inside(1) and inside(-1), ('Port must point outward', name, port.name, port.trans)
            checked_ports += 1
    result['outward_component_ports'] = checked_ports
    for r, radius in physical_cases:
        scratch = pya.Layout()
        scratch.dbu = .001
        cell = active.router.create_cell(scratch, pya.DPath([pya.DPoint(*p) for p in r.points], .5),
                                         radius, active.definition.process.waveguides[0])
        warning = scratch.layer(pya.LayerInfo(*active.definition.process.layer_map['system.warning']))
        assert cell.shapes(warning).is_empty(), ('Manhattan radius reduced', r)
    result['manhattan_physical_radius_cases'] = len(physical_cases)
    old_radius = active.router.get_default_radius()
    active.router.set_default_radius(5.)
    toolbar = pwb._routing_toolbar
    old_mode = toolbar.route_mode(active)
    old_gap = toolbar.route_clearance(active)
    pya.Application.instance().set_config(active.definition.setting_key('routing_mode'), 'shortest')
    toolbar.refresh()
    toolbar.radius.setValue(8.)
    assert active.router.get_default_radius() == 8.
    toolbar.radius.setValue(5.)
    assert toolbar.route_clearance(active)==2. and toolbar.clearance.value==2.
    toolbar.clearance.setValue(1.)
    assert toolbar.route_clearance(active)==1.
    component = layout.create_cell('WG_Straight', active.definition.component_library, {'length':10., 'width':.5})
    assert [p.trans.angle for p in read_ports(component)] == [180., 0.]
    top.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans()))
    top.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans(0, False, 30, 1)))
    view.add_missing_layers()
    view.max_hier_levels = 2
    view.zoom_box(pya.DBox(-5, -15, 45, 15))
    mw.grab()
    pya.QApplication.processEvents()
    toolbar.connect()
    tool = toolbar.active_plugin()
    assert tool is not None and len(tool.port_markers) == 4
    view.switch_mode('select')
    toolbar.toolbar.hide()
    assert not toolbar.mode_selector.isVisible()
    toolbar.connect()
    pya.QApplication.processEvents()
    assert toolbar.toolbar.isVisible() and toolbar.mode_selector.isVisible()
    result['toolbar_restored_on_activation'] = 'passed'
    context = active.active_context()
    # A timed-out click must not create a route or alter endpoint properties.
    from unittest.mock import patch
    from photonic_workbench.route_planner import SearchBudget
    tool.update_preview(pya.DPoint(10,0))
    tool.start = tool.end
    saved = [(i.cell_index, i.prop_id) for i in top.each_inst()]
    with patch('photonic_workbench.route_geometry.SearchBudget', return_value=SearchBudget(0)):
        tool.mouse_click_event(pya.DPoint(30,1),pya.ButtonState.LeftButton,True)
    assert 'time limit' in toolbar.status.text
    assert saved == [(i.cell_index, i.prop_id) for i in top.each_inst()]
    assert not view.is_transacting() and tool.route is None
    assert tool.preview_error and 'time limit' in tool.preview_error[1]
    assert len(tool.preview_markers) == 2
    tool.clear_connection()
    assert tool.preview_error is None and not tool.preview_markers
    result['timed_out_click_unchanged']='passed'
    # Hover failures are visible before a click and cached at the snapped port.
    tool.update_preview(pya.DPoint(10,0))
    tool.start = tool.end
    with patch('photonic_workbench.routing_ui.RoutingScene.plan',
               side_effect=ValueError('No non-crossing route found at this radius.')) as planner:
        tool.mouse_moved_event(pya.DPoint(30,1),0,True)
        assert tool.preview_error and tool.preview_error[0] == pya.DPoint(30,1)
        assert tool.path is None and tool.end is None
        for x in (30.01,30.02,30.):
            tool.mouse_moved_event(pya.DPoint(x,1),0,True)
        assert planner.call_count == 1
    tool.mouse_moved_event(pya.DPoint(20,10),0,True)
    assert tool.preview_error is None
    tool.mouse_moved_event(pya.DPoint(30,1),0,True)
    assert tool.path is not None and tool.preview_error is None
    duplicate = top.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans(30.,1.)))
    tool.mouse_moved_event(pya.DPoint(30,1),0,True)
    assert tool.preview_error and 'Overlapping' in tool.preview_error[1]
    assert tool.path is None
    duplicate.delete()
    tool.mouse_moved_event(pya.DPoint(30,1),0,True)
    assert tool.path is not None and tool.preview_error is None
    tool.clear_connection()
    assert saved == [(i.cell_index, i.prop_id) for i in top.each_inst()]
    result['hover_error_feedback']='passed'
    before = layout.cells(), len(list(top.each_inst())), tuple(layout.layer_indexes())
    canvas = view.widget().findChild('canvas')
    def mouse(kind, x, y):
        p = view.viewport_trans() * pya.DPoint(x, y)
        q = pya.QPointF(p.x * canvas.width / view.viewport_width(),
                       (view.viewport_height() - p.y) * canvas.height / view.viewport_height())
        button = pya.Qt.NoButton if kind == pya.QEvent.MouseMove else pya.Qt.LeftButton
        buttons = pya.Qt.LeftButton if kind == pya.QEvent.MouseButtonPress else pya.Qt.NoButton
        pya.QApplication.sendEvent(canvas, pya.QMouseEvent(kind, q, button, buttons, pya.Qt.NoModifier))
    def move(x, y):
        mouse(pya.QEvent.MouseMove, x, y)
    def click(x, y):
        move(x, y)
        mouse(pya.QEvent.MouseButtonPress, x, y)
        mouse(pya.QEvent.MouseButtonRelease, x, y)
    def escape():
        pya.QApplication.sendEvent(canvas, pya.QKeyEvent(pya.QEvent.ShortcutOverride, pya.Qt.Key_Escape.to_i(), pya.Qt.NoModifier))
        pya.QApplication.sendEvent(canvas, pya.QKeyEvent(pya.QEvent.KeyPress, pya.Qt.Key_Escape.to_i(), pya.Qt.NoModifier))
    click(10, 0)
    assert tool.start is not None and tool.path is None
    move(30, 1)
    assert tool.path is not None and tool.route.length < 20.1, (toolbar.status.text, tool.route)
    assert (layout.cells(), len(list(top.each_inst())), tuple(layout.layer_indexes())) == before
    # Same snapped endpoint reuses the rendered PCell and skips the planner.
    from photonic_workbench.route_geometry import RoutingScene
    original_plan=RoutingScene.plan
    calls=[]
    def counted(scene,*args,**kwargs):
        calls.append(1)
        return original_plan(scene,*args,**kwargs)
    RoutingScene.plan=counted
    cached_layout=tool.preview_layout
    try:
        for k in range(20): move(30+k*.001,1)
        assert not calls and tool.preview_layout is cached_layout
        toolbar.clearance.setValue(2.)
        assert calls and tool.preview_layout is not cached_layout
        toolbar.clearance.setValue(1.)
    finally: RoutingScene.plan=original_plan
    result['stationary_port_preview_reused']='passed'
    # A changed obstacle cannot be committed using that cached preview.
    obstacle=top.shapes(layout.layer(0,0)).insert(pya.DBox(9,-2,12,2))
    click(30,1)
    assert tool.path is None and len(list(top.each_inst()))==2
    obstacle.delete();tool.context_changed();click(10,0);move(30,1)
    assert tool.path is not None
    result['cached_preview_rechecked_before_commit']='passed'
    # Invalid cursor target clears the previous route: no stale click-to-commit.
    move(15, -10)
    assert tool.path is None
    click(15, -10)
    assert len(list(top.each_inst())) == 2 and tool.start is not None
    move(30, 1)
    toolbar.radius.setValue(8.)
    assert tool.start is not None and tool.path is not None
    assert '8' in str(tool.preview_layout.top_cell().pcell_parameters_by_name()['radius'])
    toolbar.radius.setValue(5.)
    shortest_points = tool.route.points
    toolbar.mode_selector.setCurrentIndex(ROUTE_MODES.index('manhattan'))
    assert tool.start is not None and tool.path is not None
    assert tool.route.points != shortest_points and 20.1 < tool.route.length < 20.2
    assert toolbar.route_mode(active) == 'manhattan'
    assert (layout.cells(), len(list(top.each_inst())), tuple(layout.layer_indexes())) == before
    toolbar.mode_selector.setCurrentIndex(ROUTE_MODES.index('shortest'))
    assert tool.route.points == shortest_points
    escape()
    assert tool.start is None and tool.path is None
    assert len(list(top.each_inst())) == 2
    result['preview_cancel_radius_change'] = 'passed'
    click(10, 0); move(30, 1)
    pya.QApplication.processEvents()
    mw.grab().save(str(output / 'routing-shortest-preview.png'))
    toolbar.mode_selector.setCurrentIndex(ROUTE_MODES.index('manhattan'))
    expected = tool.path.to_s()
    pya.QApplication.processEvents()
    mw.grab().save(str(output / 'routing-preview.png'))
    result['live_mode_switch'] = 'passed'
    click(30, 1)
    assert len(list(top.each_inst())) == 3 and tool.start is None
    inserted = next(i for i in top.each_inst() if i.cell.basic_name().startswith('PolygonWG_v10'))
    assert "_v10" not in inserted.cell.pcell_declaration().display_text(inserted.pcell_parameters())
    assert inserted.pcell_parameters_by_name()['path_obj'].to_s() == expected
    assert inserted.cell.shapes(layout.guiding_shape_layer()).size() == 1
    warning = layout.layer(pya.LayerInfo(*active.definition.process.layer_map['system.warning']))
    assert inserted.cell.shapes(warning).is_empty()
    mw.menu().action('edit_menu.undo').trigger()
    assert len(list(top.each_inst())) == 2
    mw.menu().action('edit_menu.redo').trigger()
    assert len(list(top.each_inst())) == 3
    result['native_canvas_events_and_undo_redo'] = 'passed'
    # Actual polygon caps must reach the ports, including zero-length straights.
    for route, end, end_angle in ((quarter, (5, 5), 270), (small, (20, 1), 180)):
        scratch = pya.Layout()
        scratch.dbu = .001
        cell = active.router.create_cell(scratch, pya.DPath([pya.DPoint(*p) for p in route.points], .5), 5., active.definition.process.waveguides[0])
        polygons = list(pya.Region(cell.begin_shapes_rec(scratch.layer(0, 0))).each())
        for x, y, angle in ((0, 0, 0), (*end, end_angle)):
            q = pya.DPoint(x + .002 * math.cos(math.radians(angle)), y + .002 * math.sin(math.radians(angle))).to_itype(.001)
            assert any(p.inside(q) for p in polygons), ('Endpoint gap', end, q)
    result['physical_caps_reach_ports'] = 'passed'
    # Hierarchy, array members, reflection and edit-in-place must remain in the
    # active target-cell coordinates, not be inserted in the displayed parent.
    child = layout.create_cell('ROUTING_CHILD')
    child.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans()))
    child.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans(0, False, 30, 1)))
    outer = top.insert(pya.DCellInstArray(child.cell_index(), pya.DCplxTrans(2, 37, True, 100, 50)))
    cv.descend([pya.InstElement(outer)])
    tool.context_changed()
    a = cv.context_dtrans() * pya.DPoint(10, 0)
    b = cv.context_dtrans() * pya.DPoint(30, 1)
    click(a.x, a.y); move(b.x, b.y)
    assert tool.path is not None and math.dist(tool.route.points[0], (10, 0)) < 1e-7
    count = len(list(top.each_inst()))
    click(b.x, b.y)
    assert len(list(child.each_inst())) == 3 and len(list(top.each_inst())) == count
    cv.cell = top
    toolbar.connect()
    tool.context_changed()
    # Array-expanded ports use their individual placements.
    array = top.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans(0, False, 0, 80),
                                        pya.DVector(50, 0), pya.DVector(0, 20), 2, 1))
    ports = ports_in_box(active.active_context(), pya.DBox(49, 79, 61, 81))
    assert sorted(p.position for p in ports) == [(50., 80.), (60., 80.)]
    result['hierarchy_edit_in_place_array'] = 'passed'
    # A mismatch cannot leave a previous valid preview enabled.
    bad = layout.create_cell('WG_Straight', active.definition.component_library, {'length':10., 'width':.8})
    top.insert(pya.DCellInstArray(bad.cell_index(), pya.DTrans(0, False, 30, 20)))
    tool.context_changed()
    click(60, 80); move(30, 20)
    assert tool.path is None and 'width' in toolbar.status.text, (toolbar.status.text, tool.start, tool.end, view.mode_name())
    click(30, 20)
    escape()
    escape()
    assert view.mode_name() == 'select' and not tool.port_markers and not tool.preview_markers
    result['mismatch_and_mode_exit'] = 'passed'
    runtime.prepare_save(layout)
    layout.write(str(output / 'routing-result.gds'))
    saved = pya.Layout();saved.read(str(output / 'routing-result.gds'))
    assert len(read_ports(next(c for c in saved.each_cell() if c.basic_name().startswith('PolygonWG_v10')))) == 2
    toolbar.clearance.setValue(2.5)
    old_toolbar = toolbar.toolbar
    pwb.install()
    assert old_toolbar._destroyed()
    assert sum(n == MODE for n in view.mode_names()) == 1
    result['save_and_lifecycle'] = 'passed'
    toolbar = pwb._routing_toolbar
    toolbar.refresh()
    assert toolbar.mode_selector.currentIndex == ROUTE_MODES.index('manhattan') and toolbar.route_mode(active) == 'manhattan'
    assert toolbar.clearance.value == 2.5 and toolbar.route_clearance(active)==2.5
    result['clearance_settings_persist']='passed'
    alternatives = [rt for rt in runtime._runtimes.values() if rt is not active and rt.definition.process.waveguides]
    if alternatives:
        other = alternatives[0]
        previous = other.router.get_default_radius()
        previous_mode = toolbar.route_mode(other)
        previous_gap = toolbar.route_clearance(other)
        pya.Application.instance().set_config(other.definition.setting_key('routing_mode'), 'shortest')
        other.router.set_default_radius(11.)
        cv.technology = other.definition.technology
        toolbar.refresh()
        assert toolbar.radius.value == 11. and toolbar.mode_selector.currentIndex == ROUTE_MODES.index('shortest')
        assert toolbar.route_mode(active) == "manhattan"
        toolbar.clearance.setValue(3.)
        assert toolbar.route_clearance(other)==3. and toolbar.route_clearance(active)==2.5
        pya.Application.instance().set_config(other.definition.setting_key('routing_clearance'),str(previous_gap))
        toolbar.radius.setValue(12.)
        assert other.router.get_default_radius() == 12. and active.router.get_default_radius() == 5.
        other.router.set_default_radius(previous)
        pya.Application.instance().set_config(other.definition.setting_key("routing_mode"), previous_mode)
        cv.technology = active.definition.technology
        toolbar.refresh()
        assert toolbar.mode_selector.currentIndex == ROUTE_MODES.index('manhattan')
        result['pdk_settings'] = 'passed'
    pya.Application.instance().set_config(active.definition.setting_key('routing_clearance'),str(old_gap))
    active.router.set_default_radius(old_radius)
    pya.Application.instance().set_config(active.definition.setting_key("routing_mode"), old_mode)
    toolbar.refresh()
    active.router.watcher.timer.start(500)
    return result
