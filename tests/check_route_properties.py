# SPDX-License-Identifier: MPL-2.0
"""Native selection, parameter edits and undo for the route properties bar."""
import pya

def check_route_properties(output):
    import photonic_workbench as pwb
    from photonic_workbench import runtime
    from photonic_workbench.route_properties import selected_route
    # Re-registering tools with layouts open must detach the old mouse filters.
    previous = [p.editor for p in pwb._routing_toolbar.factory.plugins]
    pwb.install()
    assert all(editor.closed for editor in previous)
    assert all(not p._destroyed() for p in pwb._routing_toolbar.factory.plugins)
    mw = pya.Application.instance().main_window()
    mw.show()
    cv = mw.create_layout('GeneralPhotonics', 1)
    ly = cv.layout()
    top = ly.create_cell('PROPERTIES')
    cv.cell = top
    view = mw.current_view()
    rt = runtime.current_runtime()
    rt.router.watcher.timer.stop()
    tb = pwb._routing_toolbar
    route = rt.router.create_cell(ly, pya.DPath([pya.DPoint(0, 0), pya.DPoint(20, 0), pya.DPoint(20, 20)], 0.5), 5, rt.definition.process.waveguides[0])
    a = top.insert(pya.DCellInstArray(route.cell_index(), pya.DTrans()))
    b = top.insert(pya.DCellInstArray(route.cell_index(), pya.DTrans(0, False, 50.0, 0.0)))
    view.max_hier_levels = 999
    view.add_missing_layers()
    view.zoom_box(pya.DBox(-10, -10, 90, 35))
    mw.resize(1450, 800)

    def select(inst, guide=False):
        s = pya.ObjectInstPath()
        s.cv_index = cv.index()
        s.append_path(pya.InstElement(inst))
        if guide:
            s.layer = ly.layer(inst.pcell_parameters_by_name()['guide_layer'])
            s.shape = next((x for x in inst.cell.shapes(s.layer).each() if x.is_path()))
        view.object_selection = [s]
        tb.refresh()
    default = rt.router.get_default_radius()
    select(a)
    assert tb.scope.text == 'Selected route' and tb.width.value == 0.5 and (tb.radius.value == 5)
    from photonic_workbench import route_links
    from photonic_workbench.route_planner import ROUTE_MODES
    assert tb.width_action.isVisible()
    new_mode = tb.route_mode(rt)
    target_mode = 'shortest' if ROUTE_MODES[tb.mode_selector.currentIndex]=='manhattan' else 'manhattan'
    tb.mode_selector.setCurrentIndex(ROUTE_MODES.index(target_mode))
    a = next(i for i in top.each_inst() if i.dcplx_trans.disp.x==0)
    b = next(i for i in top.each_inst() if i.dcplx_trans.disp.x==50)
    assert route_links.record(a)['mode']==target_mode and tb.route_mode(rt)==new_mode
    assert tb.mode_selector.currentIndex==ROUTE_MODES.index(target_mode)
    ly.write(str(output/'route-mode.gds'))
    saved = pya.Layout()
    saved.read(str(output/'route-mode.gds'))
    assert any(route_links.record(i).get('mode')==target_mode for i in saved.cell('PROPERTIES').each_inst())
    tb.width.stepUp()
    assert abs(tb.width.value - .6) < 1e-9
    tb.width.setValue(0.8)
    assert a.pcell_parameters_by_name()['path_obj'].width == 0.8
    assert b.pcell_parameters_by_name()['path_obj'].width == 0.5
    select(a, True)
    assert selected_route(view.object_selection[0], rt, rt.active_context()) == a
    tb.radius.setValue(7)
    assert a.pcell_parameters_by_name()['radius'] == 7 and rt.router.get_default_radius() == default
    tb.layer_selector.setCurrentIndex(1)
    params = a.pcell_parameters_by_name()
    assert params['target_layer'] == pya.LayerInfo(1, 0) and params['guide_layer'] == pya.LayerInfo(1, 2) and (params['port_layer'] == pya.LayerInfo(1, 1))
    assert not view.object_selection[0].is_cell_inst()
    manager = mw.manager()
    manager.undo()
    a = next((i for i in top.each_inst() if i.dcplx_trans.disp.x == 0))
    tb.refresh()
    assert a.pcell_parameters_by_name()['target_layer'] == pya.LayerInfo(0, 0)
    manager.redo()
    a = next((i for i in top.each_inst() if i.dcplx_trans.disp.x == 0))
    tb.refresh()
    assert a.pcell_parameters_by_name()['target_layer'] == pya.LayerInfo(1, 0)
    select(a)
    tb.radius.setValue(50)
    assert a.pcell_parameters_by_name()['radius'] == 7
    view.object_selection = []
    tb.refresh()
    assert not tb.width_action.isVisible()
    assert tb.scope.text == 'New route' and tb.radius.value == default and (not tb.width.isEnabled())
    select(a)
    first = view.object_selection[0]
    b = next(i for i in top.each_inst() if i.dcplx_trans.disp.x == 50)
    select(b)
    view.object_selection = [first, view.object_selection[0]]
    tb.refresh()
    assert not tb.radius.isEnabled() and (not tb.width.isEnabled()) and (not tb.layer_selector.isEnabled())
    tb.set_radius(9)
    assert rt.router.get_default_radius() == default and a.pcell_parameters_by_name()['radius'] == 7
    a.dcplx_trans = pya.DCplxTrans(2, 90, False, 0, 0)
    select(a)
    assert tb.width.value == 1.6 and tb.radius.value == 14
    tb.radius.setValue(12)
    assert a.pcell_parameters_by_name()['radius'] == 6
    tb.width.setValue(0)
    assert a.pcell_parameters_by_name()['path_obj'].width == 0.8
    a.dcplx_trans = pya.DCplxTrans()
    select(a)
    tb.status.setText('Waveguide updated')
    pya.QApplication.processEvents()
    view.max_hier()
    pya.QApplication.processEvents()
    mw.grab().save(str(output / 'route-properties.png'))
    # A selected route must not make the drawing toolbar display a mode
    # different from the one used for new previews and committed geometry.
    from photonic_workbench.route_planner import plan_route
    app=pya.Application.instance()
    previous_mode=tb.route_mode(rt)
    app.set_config(rt.definition.setting_key('routing_mode'),'shortest')
    select(a)
    tb.mode_selector.setCurrentIndex(ROUTE_MODES.index('manhattan'))
    assert tb.route_mode(rt)=='shortest'
    component=ly.create_cell('WG_Straight',rt.definition.component_library,
                            {'length':10.,'width':.5})
    top.insert(pya.DCellInstArray(component.cell_index(),pya.DTrans(0,False,100,100)))
    top.insert(pya.DCellInstArray(component.cell_index(),pya.DTrans(0,False,140,120)))
    view.zoom_box(pya.DBox(90,90,160,140))
    tb.connect()
    assert not view.object_selection and tb.scope.text=='New route'
    assert ROUTE_MODES[tb.mode_selector.currentIndex]=='shortest'
    tool=tb.active_plugin()
    tool.mouse_click_event(pya.DPoint(110,100),pya.ButtonState.LeftButton,True)
    tool.mouse_moved_event(pya.DPoint(140,120),0,True)
    assert tool.route is not None
    shortest=tool.route.points
    tb.mode_selector.setCurrentIndex(ROUTE_MODES.index('manhattan'))
    expected=plan_route((110.,100.),0.,(140.,120.),180.,default,mode='manhattan')
    assert tb.route_mode(rt)=='manhattan' and tool.route.points==expected.points
    assert tool.route.points!=shortest
    tool.mouse_click_event(pya.DPoint(140,120),pya.ButtonState.LeftButton,True)
    added=next(i for i in top.each_inst() if route_links.record(i).get('ends'))
    assert route_links.record(added)['mode']=='manhattan'
    points=tuple((p.x,p.y) for p in added.pcell_parameters_by_name()['path_obj'].each_point())
    assert points==expected.points
    view.switch_mode('select')
    app.set_config(rt.definition.setting_key('routing_mode'),previous_mode)
    # First protection writes a property, which can move the instance in KLayout.
    plain = top.insert(pya.DCellInstArray(route.cell_index(), pya.DTrans(0, False, 200., 0.)))
    select(plain, True)
    tb.lock_action.trigger()
    assert tb.lock_action.isChecked() and not view.object_selection[0].is_cell_inst()
    tb.lock_action.trigger()
    assert tb.lock_action.isEnabled() and not tb.lock_action.isChecked()
    first = view.object_selection[0]
    foreign = top.insert(pya.DCellInstArray(route.cell_index(), pya.DTrans(0, False, 250., 0.)))
    foreign.set_property(route_links.PROPERTY, "foreign")
    select(foreign)
    view.object_selection = [first, view.object_selection[0]]
    tb.refresh()
    tb.lock_action.trigger()
    assert '126' in tb.status.text and not tb.lock_action.isChecked()
    assert foreign.property(route_links.PROPERTY) == "foreign"
    assert not any(route_links.record(i).get('fixed') for i in top.each_inst())
    view.object_selection = []
    tb.refresh()
    return dict(status='passed', drawing_mode_matches_toolbar=True, selection_types=True, isolated_instance=True, defaults_unchanged=True, layer_family=True, undo_redo=True, invalid_radius_rejected=True)
