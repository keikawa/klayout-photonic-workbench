# SPDX-License-Identifier: MPL-2.0
"""Array PCell dimensions use the same connection repair as single instances."""
import pya
import photonic_workbench as pwb
from photonic_workbench import route_links
from photonic_workbench.route_editing import route_state


def check_array_resize(output):
    mw=pya.Application.instance().main_window();mw.show()
    cv=mw.create_layout('GeneralPhotonics',1);view=mw.current_view();ly=cv.layout()
    rt=pwb.runtime.current_runtime();tb=pwb._routing_toolbar
    tb.follow.setChecked(True);tb.shove.setChecked(False);tb.clearance.setValue(2)
    rt.router.watcher.timer.stop();tb.refresh()
    editor=next(p.editor for p in tb.factory.plugins if p.canvas==view)
    cell=ly.create_cell('WG_Straight',rt.definition.component_library,{'length':10.,'width':.5})

    def events():
        for _ in range(5):pya.QApplication.processEvents()
    def activate(name):
        view.object_selection=[];view.switch_mode('select')
        top=ly.create_cell(name);view.select_cell(top.cell_index(),cv.index())
        return top
    def insert(top,cell,trans):
        return top.insert(pya.DCellInstArray(cell.cell_index(),trans,pya.DVector(0,50),pya.DVector(100,0),2,2))
    def wires(top):return [i for i in top.each_inst() if route_state(i)]
    def left(top):return min((i for i in top.each_inst() if i.is_regular_array()),key=lambda i:i.dcplx_trans.disp.x)
    def undo():mw.menu().action('edit_menu.undo').trigger();events()
    def redo():mw.menu().action('edit_menu.redo').trigger();events()
    def native(inst,value,field_name='length',cancel=False):
        selected=pya.ObjectInstPath();selected.cv_index=cv.index();selected.top=view.active_cellview().cell_index
        selected.append_path(pya.InstElement(inst));view.object_selection=[selected]
        mw.menu().action('edit_menu.show_properties').trigger();events()
        dialog=next(w for w in pya.QApplication.topLevelWidgets() if w.objectName=='properties_dialog' and w.isVisible())
        field=dialog.findChild(field_name);assert field is not None
        field.setFocus();assert field.setProperty('text',str(value))
        button=dialog.findChild('cancel_button' if cancel else 'ok_button');button.setFocus()
        for kind in (pya.QEvent.KeyPress,pya.QEvent.KeyRelease):
            pya.QApplication.sendEvent(button,pya.QKeyEvent(kind,pya.Qt.Key_Space.to_i(),pya.Qt.NoModifier))
        events();assert not dialog.isVisible()
    def check(top,length):
        assert left(top).pcell_parameters_by_name()['length']==length,tb.status.text
        assert len(wires(top))==4,tb.status.text
        expected={((100*b+length,50*a),(100*b+10,50*a)) for a in range(2) for b in range(2)}
        assert {route_state(i)['points'] for i in wires(top)}==expected,tb.status.text
        for i in wires(top):
            s=route_state(i)
            assert tuple(route_links.resolve(top,r)[0] for r in s['data']['ends'])==s['points']
        assert all(i.na==2 and i.nb==2 for i in top.each_inst() if i.is_regular_array())

    top=activate('ARRAY_DIMENSIONS')
    insert(top,cell,pya.DTrans());insert(top,cell,pya.DTrans(10.,0.))
    view.add_missing_layers();view.zoom_box(pya.DBox(-10,-10,140,80));events()
    native(left(top),5);check(top,5)
    undo();assert not wires(top) and left(top).pcell_parameters_by_name()['length']==10
    redo();check(top,5)
    native(left(top),3);check(top,3)
    native(left(top),7);check(top,7)
    native(left(top),2,cancel=True);check(top,7)
    result=dict(native_array_properties=True,direct_junctions=True,repeated_resize=True,
                growth_shortens_routes=True,undo_redo=True,cancel=True)

    # An impossible growth remains applied and marks the affected connections.
    native(left(top),11)
    assert left(top).pcell_parameters_by_name()['length']==11,tb.status.text
    assert len(wires(top))==4 and editor.feedback_markers,tb.status.text
    assert all(abs(s['points'][-1][0]-s['points'][0][0]-3)<1e-8 for s in map(route_state,wires(top)))
    undo();check(top,7);assert not editor.feedback_markers
    tb.follow.setChecked(False);native(left(top),5)
    assert left(top).pcell_parameters_by_name()['length']==5
    assert all(abs(s['points'][-1][0]-s['points'][0][0]-3)<1e-8 for s in map(route_state,wires(top)))
    undo();tb.follow.setChecked(True);check(top,7)
    result.update(failed_growth_preserves_dimensions=True,follow_off=True)

    # A multiport array keeps its placement and its neighboring component arrays.
    top=activate('ARRAY_MMI_DIMENSIONS')
    mmi=ly.create_cell('WG_MMI2x2',rt.definition.component_library,{'mmi_length':20,'use_sbend':True,'width':.5})
    insert(top,mmi,pya.DTrans())
    for port in rt.extractor._ports(mmi,pya.DCplxTrans()):
        x,y=port['center']['x'],port['center']['y']
        insert(top,cell,pya.DTrans(x-(10 if port['angle_deg']==180 else 0),y))
    view.add_missing_layers();events()
    placements=sorted((i.dcplx_trans.to_s(),i.da.to_s(),i.db.to_s(),i.na,i.nb) for i in top.each_inst())
    selected=next(i for i in top.each_inst() if i.cell.basic_name()=='WG_MMI2x2')
    native(selected,10,'mmi_length')
    assert len(wires(top))==16,tb.status.text
    assert sorted((i.dcplx_trans.to_s(),i.da.to_s(),i.db.to_s(),i.na,i.nb) for i in top.each_inst() if i.is_regular_array())==placements
    for i in wires(top):
        s=route_state(i)
        assert abs(abs(s['points'][-1][0]-s['points'][0][0])-5)<1e-8
        assert s['points'][0][1]==s['points'][-1][1]
    undo();assert not wires(top)
    assert next(i for i in top.each_inst() if i.cell.basic_name()=='WG_MMI2x2').pcell_parameters_by_name()['mmi_length']==20
    redo();assert len(wires(top))==16
    result['mmi_array_all_ports']=True
    rt.router.watcher.timer.start(500)
    return dict(status='passed',**result)
