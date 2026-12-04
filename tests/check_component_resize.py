# SPDX-License-Identifier: MPL-2.0
"""Axial PCell resizing through native properties, with atomic Undo/Redo."""
import pya
import photonic_workbench as pwb
from photonic_workbench import route_links
from photonic_workbench.route_editing import route_state


def check_component_resize(output):
    mw=pya.Application.instance().main_window()
    mw.show()
    cv=mw.create_layout('GeneralPhotonics',1)
    view=mw.current_view();ly=cv.layout()
    rt=pwb.runtime.current_runtime();tb=pwb._routing_toolbar
    rt.router.watcher.timer.stop()
    tb.follow.setChecked(True);tb.shove.setChecked(True)
    tb.clearance.setValue(2)
    editor=next(p.editor for p in tb.factory.plugins if p.canvas==view)
    manager=mw.manager()

    def events():
        for _ in range(5):pya.QApplication.processEvents()

    def fixture(name,space=0):
        view.object_selection=[]
        top=ly.create_cell(name);view.select_cell(top.cell_index(),cv.index())
        cell=ly.create_cell('WG_Straight',rt.definition.component_library,{'length':20,'width':.5})
        left=top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans()))
        right=top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(20.+space,0.)))
        view.add_missing_layers();view.zoom_box(pya.DBox(-10,-10,80,20));events()
        return top,left,right

    def pick(top,x):
        return next(i for i in top.each_inst() if i.cell.basic_name()=='WG_Straight' and abs(i.dcplx_trans.disp.x-x)<1e-8)

    def wires(top):return [i for i in top.each_inst() if route_state(i)]

    def native(inst,value,cancel=False,field_name='length'):
        selected=pya.ObjectInstPath();selected.cv_index=cv.index();selected.append_path(pya.InstElement(inst))
        view.object_selection=[selected]
        mw.menu().action('edit_menu.show_properties').trigger();events()
        dialog=next(w for w in pya.QApplication.topLevelWidgets() if w.objectName=='properties_dialog' and w.isVisible())
        field=dialog.findChild(field_name)
        assert field is not None
        field.setFocus()
        assert field.setProperty('text',str(value))
        button=dialog.findChild('cancel_button' if cancel else 'ok_button')
        button.setFocus()
        for event in (pya.QEvent.KeyPress,pya.QEvent.KeyRelease):
            pya.QApplication.sendEvent(button,pya.QKeyEvent(event,pya.Qt.Key_Space.to_i(),pya.Qt.NoModifier))
        events()
        assert not dialog.isVisible()

    def resize(inst,field,value):
        editor.begin(resize=True)
        view.transaction('Resize component')
        inst.change_pcell_parameter(field,value)
        view.commit();editor.finish();events()

    top,left,right=fixture('RESIZE_DIRECT')
    native(left,10)
    assert pick(top,0).pcell_parameters_by_name()['length']==10,tb.status.text
    assert len(wires(top))==1,(tb.status.text,editor.before)
    wire=wires(top)[0]
    assert route_state(wire)['points']==((10,0),(20,0)),tb.status.text
    assert pick(top,20).pcell_parameters_by_name()['length']==20
    assert len(view.object_selection)==1, 'Component selection was lost after resizing'
    assert route_links.resolve(top,route_links.record(wire)['ends'][0])[0]==(10,0)
    mw.menu().action('edit_menu.undo').trigger();events()
    assert not wires(top) and pick(top,0).pcell_parameters_by_name()['length']==20
    mw.menu().action('edit_menu.redo').trigger();events()
    assert len(wires(top))==1 and pick(top,0).pcell_parameters_by_name()['length']==10
    native(pick(top,0),5)
    assert len(wires(top))==1 and route_state(wires(top)[0])['points']==((5,0),(20,0)),tb.status.text
    mw.menu().action('edit_menu.undo').trigger();events()
    assert route_state(wires(top)[0])['points']==((10,0),(20,0))
    native(pick(top,0),3,True)
    assert pick(top,0).pcell_parameters_by_name()['length']==10 and len(wires(top))==1
    assert route_state(wires(top)[0])['points']==((10,0),(20,0))
    result=dict(native_properties=True,direct_bridge=True,repeated_resize=True,undo_redo=True,cancel=True)

    # Growth shortens an existing guide and remains one native Undo operation.
    native(pick(top,0),15)
    assert pick(top,0).pcell_parameters_by_name()['length']==15
    assert route_state(wires(top)[0])['points']==((15,0),(20,0)),tb.status.text
    assert not editor.feedback_markers
    mw.menu().action('edit_menu.undo').trigger();events()
    assert pick(top,0).pcell_parameters_by_name()['length']==10
    assert route_state(wires(top)[0])['points']==((10,0),(20,0))
    result['growth_shortens_route']=True

    # Unsupported changes stay applied, with visible feedback at the connection.
    for field,value in [('length',25),('width',.8)]:
        resize(pick(top,0),field,value)
        assert pick(top,0).pcell_parameters_by_name()[field]==value,tb.status.text
        assert route_state(wires(top)[0])['points']==((10,0),(20,0))
        assert editor.feedback_markers and 'Dimensions updated' in tb.status.text
        mw.menu().action('edit_menu.undo').trigger();events()
        assert pick(top,0).pcell_parameters_by_name()[field]==(10 if field=='length' else .5)
        assert not editor.feedback_markers
    wire=wires(top)[0];data=route_links.record(wire);data['fixed']=True;route_links.write(wire,data)
    resize(pick(top,0),'length',5)
    assert pick(top,0).pcell_parameters_by_name()['length']==5,tb.status.text
    assert route_state(wires(top)[0])['points']==((10,0),(20,0)) and editor.feedback_markers
    mw.menu().action('edit_menu.undo').trigger();events()
    result['unsupported_edits_preserved']=True
    tb.follow.setChecked(False)
    native(pick(top,0),5)
    assert pick(top,0).pcell_parameters_by_name()['length']==5
    assert route_state(wires(top)[0])['points']==((10,0),(20,0))
    tb.follow.setChecked(True)
    result['follow_off']=True

    # Preserve all interior vertices of an existing bent guide.
    top,left,right=fixture('RESIZE_BENT',40)
    points=((20,0),(30,0),(30,20),(50,20),(50,0),(60,0))
    cell=rt.router.create_cell(ly,pya.DPath([pya.DPoint(*p) for p in points],.5),5,rt.definition.process.waveguides[0])
    top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans()))
    resize(left,'length',10)
    assert route_state(wires(top)[0])['points']==((10,0),)+points[1:],tb.status.text
    mw.menu().action('edit_menu.undo').trigger();events()
    assert route_state(wires(top)[0])['points']==points
    resize(pick(top,0),'length',22)
    assert route_state(wires(top)[0])['points']==((22,0),)+points[1:],tb.status.text
    mw.menu().action('edit_menu.undo').trigger();events()
    resize(pick(top,0),'length',27)
    assert pick(top,0).pcell_parameters_by_name()['length']==27
    assert route_state(wires(top)[0])['points']==points and editor.feedback_markers
    mw.menu().action('edit_menu.undo').trigger();events()
    result['bends_preserved']=True

    # A rotated, reflected placement still gets a collinear bridge.
    top,left,right=fixture('RESIZE_ROTATED')
    trans=pya.DCplxTrans(2,37,True,100,200)
    left.dcplx_trans=trans;right.dcplx_trans=trans*pya.DCplxTrans(1,0,False,20,0)
    resize(left,'length',10)
    assert len(wires(top))==1,tb.status.text
    actual=route_state(wires(top)[0])
    assert abs(actual['width']-1)<1e-9
    import math
    for a,x in zip(actual['points'],(10,20)):
        p=trans*pya.DPoint(x,0)
        assert math.dist(a,(p.x,p.y))<.002
    result['rotation_reflection_scale']=True

    # Both ends can retreat in one native transaction, without moving neighbors.
    top,left,right=fixture('RESIZE_BOTH')
    right.dcplx_trans=pya.DCplxTrans(1,180,False,40,0)
    editor.begin(resize=True);view.transaction('Resize both')
    left.change_pcell_parameter('length',10);right.change_pcell_parameter('length',10)
    view.commit();editor.finish();events()
    assert len(wires(top))==1 and route_state(wires(top)[0])['points']==((10,0),(30,0)),tb.status.text
    mw.menu().action('edit_menu.undo').trigger();events()
    assert not wires(top) and all(i.pcell_parameters_by_name()['length']==20 for i in top.each_inst())
    result['both_sides']=True

    # A real four-port component: shorten its body while keeping all neighbors.
    view.object_selection=[]
    top=ly.create_cell('RESIZE_MMI');view.select_cell(top.cell_index(),cv.index())
    cell=ly.create_cell('WG_MMI2x2',rt.definition.component_library,
                        {'mmi_length':20,'use_sbend':True,'width':.5})
    mmi=top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans()))
    straight=ly.create_cell('WG_Straight',rt.definition.component_library,{'length':20,'width':.5})
    for port in rt.extractor._ports(mmi.cell,mmi.dcplx_trans):
        x,y=port['center']['x'],port['center']['y']
        top.insert(pya.DCellInstArray(straight.cell_index(),pya.DTrans(x-(20 if port['angle_deg']==180 else 0),y)))
    placements=[i.dcplx_trans.to_s() for i in top.each_inst()]
    view.add_missing_layers();events()
    mmi=next(i for i in top.each_inst() if i.cell.basic_name()=='WG_MMI2x2')
    resize(mmi,'mmi_length',10)
    assert len(wires(top))==4,tb.status.text
    assert [i.dcplx_trans.to_s() for i in top.each_inst() if not route_state(i)]==placements
    for wire in wires(top):
        state=route_state(wire)
        assert abs(state['points'][1][0]-state['points'][0][0])==5
        assert state['points'][0][1]==state['points'][1][1]
    mw.menu().action('edit_menu.undo').trigger();events()
    assert not wires(top)
    result['mmi_four_ports']=True

    # A blocked or failed repair must retain the user's dimension change.
    top,left,right=fixture('RESIZE_BLOCKED')
    top.shapes(ly.layer(0,0)).insert(pya.DBox(14,-1,16,1))
    resize(left,'length',10)
    assert not wires(top) and pick(top,0).pcell_parameters_by_name()['length']==10,tb.status.text
    assert editor.feedback_markers
    mw.menu().action('edit_menu.undo').trigger();events()
    assert pick(top,0).pcell_parameters_by_name()['length']==20 and not editor.feedback_markers
    top,left,right=fixture('RESIZE_FAILED_CREATE')
    from unittest.mock import patch
    with patch.object(rt.router,'create_cell',side_effect=RuntimeError('Creation failed')):
        resize(left,'length',10)
    assert not wires(top) and pick(top,0).pcell_parameters_by_name()['length']==10,tb.status.text
    assert editor.feedback_markers
    mw.menu().action('edit_menu.undo').trigger();events()
    assert pick(top,0).pcell_parameters_by_name()['length']==20 and not editor.feedback_markers
    mw.menu().action('edit_menu.redo').trigger();events()
    assert pick(top,0).pcell_parameters_by_name()['length']==10 and not wires(top)
    result['obstruction_and_failure_preserve_edit']=True

    # One unsupported connection must not prevent independent repairs.
    top,left,right=fixture('RESIZE_MIXED')
    cell=ly.create_cell('WG_Straight',rt.definition.component_library,{'length':20,'width':.5})
    upper=top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(0.,20.)))
    top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(20.,20.)))
    editor.begin(resize=True);view.transaction('Resize mixed')
    left.change_pcell_parameter('length',20.1)
    upper.change_pcell_parameter('length',10)
    view.commit();editor.finish();events()
    lengths=sorted(i.pcell_parameters_by_name()['length'] for i in top.each_inst() if not route_state(i))
    assert lengths==[10,20,20,20.1]
    assert len(wires(top))==1 and route_state(wires(top)[0])['points']==((10,20),(20,20))
    assert editor.feedback_markers and 'Check 1 connection' in tb.status.text
    mw.resize(1200,800);view.zoom_box(pya.DBox(-10,-10,60,35));events()
    mw.grab().save(str(output/'resize-feedback.png'))
    mw.menu().action('edit_menu.undo').trigger();events()
    assert not wires(top) and not editor.feedback_markers
    assert all(i.pcell_parameters_by_name()['length']==20 for i in top.each_inst())
    result['independent_repairs_and_small_growth']=True
    rt.router.watcher.timer.start(500)
    return dict(status='passed',**result)
