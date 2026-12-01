# SPDX-License-Identifier: MPL-2.0
import pya

def check_partial_properties():
    import photonic_workbench as pwb
    from photonic_workbench import runtime
    from photonic_workbench.route_properties import selected_route
    pwb.install()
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
    from photonic_workbench.routing_ui import Endpoint
    from photonic_workbench import route_links
    from photonic_workbench.route_editing import snapshot, plan_repairs
    b.delete()
    component = ly.create_cell('WG_Straight', rt.definition.component_library, {'length': 10.0, 'width': 0.5})
    left = top.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans()))
    right = top.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans(0, False, 60.0, 0.0)))
    a.change_pcell_parameter('path_obj', pya.DPath([pya.DPoint(x, y) for x, y in ((10, 0), (25, 0), (25, 15), (45, 15), (45, 0), (60, 0))], 0.5))
    route_links.attach(a, Endpoint('a', (10, 0), 0, 0.5, (0, 0), (), chain=(left,), port_name='2'), Endpoint('b', (60, 0), 180, 0.5, (0, 0), (), chain=(right,), port_name='1'), 'manhattan')
    select(a)
    tb.width.setValue(0.8)
    tb.follow.setChecked(True)
    tb.shove.setChecked(True)
    tb.clearance.setValue(2)
    view.zoom_box(pya.DBox(-10, -10, 85, 35))
    view.max_hier()
    mw.grab()
    pya.QApplication.processEvents()
    view.switch_mode('partial')
    tb.refresh()
    canvas = view.widget().findChild('canvas')

    def mouse(kind, x, y):
        pt = view.viewport_trans() * pya.DPoint(x, y)
        q = pya.QPointF(pt.x * canvas.width / view.viewport_width(), (view.viewport_height() - pt.y) * canvas.height / view.viewport_height())
        button = pya.Qt.NoButton if kind == pya.QEvent.MouseMove else pya.Qt.LeftButton
        buttons = pya.Qt.LeftButton if kind == pya.QEvent.MouseButtonPress else pya.Qt.NoButton
        pya.QApplication.sendEvent(canvas, pya.QMouseEvent(kind, q, button, buttons, pya.Qt.NoModifier))
    token = route_links.record(a)['id']
    for kind, x, y in [(pya.QEvent.MouseMove, 35, 15), (pya.QEvent.MouseButtonPress, 35, 15), (pya.QEvent.MouseButtonRelease, 35, 15), (pya.QEvent.MouseMove, 35, 20), (pya.QEvent.MouseButtonPress, 35, 20), (pya.QEvent.MouseButtonRelease, 35, 20)]:
        mouse(kind, x, y)
    pya.QApplication.processEvents()
    pya.QApplication.processEvents()
    a = next((i for i in top.each_inst() if route_links.record(i).get('id') == token))
    assert max((p.y for p in a.pcell_parameters_by_name()['path_obj'].each_point())) == 20, tb.status.text
    mw.manager().undo()
    a = next((i for i in top.each_inst() if route_links.record(i).get('id') == token))
    assert max((p.y for p in a.pcell_parameters_by_name()['path_obj'].each_point())) == 15
    assert abs(a.pcell_parameters_by_name()['path_obj'].width - 0.8) < 1e-09
    before = snapshot(top)
    right = next((i for i in top.each_inst() if i.cell.basic_name() == 'WG_Straight' and i.dcplx_trans.disp.x == 60))
    right.dcplx_trans = pya.DCplxTrans(1, 0, False, 65, 0)
    try:
        plan_repairs(top, before, snapshot(top), True, True, 2)
    except ValueError as error:
        assert 'width or layer' in str(error)
    else:
        raise AssertionError('Automatic reconnection accepted incompatible ports')
    return {'status': 'passed', 'native_partial_after_width_change': True, 'undo': True, 'follow_validation_retained': True}
