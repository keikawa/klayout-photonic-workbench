# SPDX-License-Identifier: MPL-2.0
"""Array PCell dimensions use the same connection repair as single instances."""
import pya
from unittest.mock import patch
import photonic_workbench as pwb
from photonic_workbench import route_links
from photonic_workbench.route_editing import route_state
from photonic_workbench.route_geometry import RoutingScene


def check_array_resize(output):
    mw=pya.Application.instance().main_window();mw.show()
    cv=mw.create_layout('GeneralPhotonics',1);view=mw.current_view();ly=cv.layout()
    rt=pwb.runtime.current_runtime();tb=pwb._routing_toolbar
    pya.Application.instance().set_config(rt.definition.setting_key('routing_mode'),'manhattan')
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
    def native(inst,value,field_name='length',cancel=False,extra=None):
        selected=pya.ObjectInstPath();selected.cv_index=cv.index();selected.top=view.active_cellview().cell_index
        selected.append_path(pya.InstElement(inst));view.object_selection=[selected]
        mw.menu().action('edit_menu.show_properties').trigger();events()
        dialog=next(w for w in pya.QApplication.topLevelWidgets() if w.objectName=='properties_dialog' and w.isVisible())
        field=dialog.findChild(field_name);assert field is not None
        field.setFocus();assert field.setProperty('text',str(value))
        for name,value in (extra or {}).items():
            field=dialog.findChild(name);field.setFocus();assert field.setProperty('text',str(value))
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

    # Pitch is a placement change, including junctions inside the same array.
    top=activate('ARRAY_PITCH')
    top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(),pya.DVector(10,0),pya.DVector(0,40),3,2))
    view.add_missing_layers();events()
    native(left(top),60,'column_y_le')
    assert not wires(top) and not editor.feedback_markers
    undo();assert left(top).db==pya.DVector(0,40)
    def pitch_check(pitch,dy=0,length=10,column=(0,40)):
        arr=left(top)
        assert arr.da==pya.DVector(pitch,dy) and arr.db==pya.DVector(*column) and arr.na==3 and arr.nb==2,tb.status.text
        assert len(wires(top))==4,tb.status.text
        for wire in wires(top):
            state=route_state(wire)
            ends=tuple(route_links.resolve(top,r)[0] for r in state['data']['ends'])
            assert ends==(state['points'][0],state['points'][-1]),tb.status.text
        cx,cy=column
        expected={frozenset(((a*pitch+length+b*cx,a*dy+b*cy),((a+1)*pitch+b*cx,(a+1)*dy+b*cy))) for a in range(2) for b in range(2)}
        assert {frozenset((s['points'][0],s['points'][-1])) for s in map(route_state,wires(top))}==expected
    native(left(top),30,'row_x_le');pitch_check(30)
    undo();assert not wires(top) and left(top).da==pya.DVector(10,0)
    redo();pitch_check(30)
    native(left(top),40,'row_x_le');pitch_check(40)
    # A retained protected guide must not be crossed by another repaired guide.
    protected=next(i for i in wires(top) if set(route_state(i)['points'])=={(10,0),(40,0)})
    data=route_links.record(protected);data['fixed']=True;route_links.write(protected,data)
    previous={route_state(i)['points'] for i in wires(top)}
    native(left(top),25,'row_x_le')
    assert left(top).da==pya.DVector(25,0) and editor.feedback_markers
    assert {route_state(i)['points'] for i in wires(top)}==previous
    undo();pitch_check(40)
    protected=next(i for i in wires(top) if route_links.record(i).get('fixed'))
    data=route_links.record(protected);data['fixed']=False;route_links.write(protected,data)
    pya.Application.instance().set_config(rt.definition.setting_key('routing_mode'),'shortest')
    planner=RoutingScene.plan
    with patch.object(RoutingScene,'plan',autospec=True,side_effect=planner) as calls:
        native(left(top),25,'row_x_le');pitch_check(25)
    assert calls.call_count==4 and all(call.args[5]=='manhattan' for call in calls.call_args_list)
    # One new endpoint may pass through the other's old location.
    native(left(top),40,'row_x_le');pitch_check(40)
    native(left(top),25,'row_x_le');pitch_check(25)
    native(left(top),35,'row_x_le',cancel=True);pitch_check(25)
    # The same dialog can change both placement and dimensions.
    native(left(top),40,'row_x_le',extra={'row_y_le':20,'length':5});pitch_check(40,20,5)
    native(left(top),70,'column_y_le',extra={'column_x_le':15});pitch_check(40,20,5,(15,70))
    undo();pitch_check(40,20,5)
    undo();pitch_check(25)
    tb.follow.setChecked(False);native(left(top),35,'row_x_le')
    assert left(top).da==pya.DVector(35,0) and len(wires(top))==4
    assert all(abs(s['points'][-1][0]-s['points'][0][0])==15 for s in map(route_state,wires(top)))
    undo();tb.follow.setChecked(True);pitch_check(25)
    result.update(native_pitch=True,repeated_pitch_follow=True,pitch_undo_redo=True,
                  pitch_cancel=True,pitch_follow_off=True,pitch_and_dimensions=True,
                  both_array_vectors=True,retained_guide_collision=True)
    top=activate('ARRAY_PITCH_SHORTEST')
    top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(),pya.DVector(10,0),pya.DVector(0,40),3,2))
    view.add_missing_layers();events()
    native(left(top),40,'row_x_le',extra={'row_y_le':20});pitch_check(40,20)
    assert all(route_links.record(i)['mode']=='shortest' for i in wires(top))
    pya.Application.instance().set_config(rt.definition.setting_key('routing_mode'),'manhattan')
    result['routing_modes']=True
    rt.router.watcher.timer.start(500)
    return dict(status='passed',**result)
