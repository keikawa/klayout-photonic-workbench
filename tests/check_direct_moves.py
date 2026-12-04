# SPDX-License-Identifier: MPL-2.0
"""Direct component junctions become linked routes after native Move."""
import pya
import photonic_workbench as pwb
from photonic_workbench import route_links
from photonic_workbench.route_editing import route_state
from photonic_workbench.route_geometry import RoutingScene
from unittest.mock import patch


def check_direct_moves(output):
    mw=pya.Application.instance().main_window();mw.show()
    cv=mw.create_layout('GeneralPhotonics',1);view=mw.current_view();ly=cv.layout()
    rt=pwb.runtime.current_runtime();tb=pwb._routing_toolbar
    rt.router.watcher.timer.stop()
    tb.follow.setChecked(True);tb.shove.setChecked(False);tb.clearance.setValue(2)
    editor=next(p.editor for p in tb.factory.plugins if p.canvas==view)
    pya.Application.instance().set_config(rt.definition.setting_key('routing_mode'),'manhattan')

    def events():
        for _ in range(5):pya.QApplication.processEvents()

    def fixture(name):
        view.object_selection=[];view.switch_mode('select')
        top=ly.create_cell(name);view.select_cell(top.cell_index(),cv.index())
        cell=ly.create_cell('WG_Straight',rt.definition.component_library,{'length':10.,'width':.5})
        top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans()))
        top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(10.,0.)))
        view.add_missing_layers();view.zoom_box(pya.DBox(-10,-15,65,35));events()
        return top

    def components(top):return [i for i in top.each_inst() if not route_state(i)]
    def wires(top):return [i for i in top.each_inst() if route_state(i)]
    def right(top):return max(components(top),key=lambda i:i.dcplx_trans.disp.x)
    def move(inst,x,y):
        editor.begin();view.transaction('Move component')
        inst.dcplx_trans=pya.DCplxTrans(1,0,False,x,y)
        view.commit();editor.finish();events()
    def undo():mw.menu().action('edit_menu.undo').trigger();events()

    top=fixture('DIRECT_NATIVE_MOVE')
    tb.refresh();editor.bind()
    assert editor.canvas is not None
    selected=pya.ObjectInstPath();selected.cv_index=cv.index();selected.append_path(pya.InstElement(right(top)))
    view.object_selection=[selected];view.switch_mode('move')
    canvas=view.widget().findChild('canvas')
    def mouse(kind,x,y):
        p=view.viewport_trans()*pya.DPoint(x,y)
        q=pya.QPointF(p.x*canvas.width/view.viewport_width(),(view.viewport_height()-p.y)*canvas.height/view.viewport_height())
        button=pya.Qt.NoButton if kind==pya.QEvent.MouseMove else pya.Qt.LeftButton
        buttons=pya.Qt.LeftButton if kind==pya.QEvent.MouseButtonPress else pya.Qt.NoButton
        pya.QApplication.sendEvent(canvas,pya.QMouseEvent(kind,q,button,buttons,pya.Qt.NoModifier))
    for x in (15,35):
        mouse(pya.QEvent.MouseMove,x,0)
        mouse(pya.QEvent.MouseButtonPress,x,0)
        mouse(pya.QEvent.MouseButtonRelease,x,0)
    events()
    assert right(top).dcplx_trans.disp.x==30,tb.status.text
    assert len(wires(top))==1,tb.status.text
    wire=wires(top)[0];data=route_links.record(wire)
    assert route_state(wire)['points']==((10,0),(30,0))
    assert data['mode']=='manhattan' and len(data['ends'])==2
    assert {route_links.resolve(top,r)[0] for r in data['ends']}=={(10,0),(30,0)}
    assert len(view.object_selection)==1
    undo()
    assert not wires(top) and right(top).dcplx_trans.disp.x==10
    mw.menu().action('edit_menu.redo').trigger();events()
    assert len(wires(top))==1 and right(top).dcplx_trans.disp.x==30
    move(right(top),40,0)
    assert len(wires(top))==1 and route_state(wires(top)[0])['points'][-1]==(40,0)
    result=dict(native_move=True,undo_redo=True,subsequent_follow=True)

    for mode in ('manhattan','shortest'):
        top=fixture('DIRECT_'+mode.upper())
        pya.Application.instance().set_config(rt.definition.setting_key('routing_mode'),mode)
        original=RoutingScene.plan
        with patch.object(RoutingScene,'plan',autospec=True,side_effect=original) as planner:
            move(right(top),40,20)
        assert len(wires(top))==1,tb.status.text
        assert planner.call_args.args[5]==mode
        state=route_state(wires(top)[0])
        assert state['points'][0]==(10,0) and state['points'][-1]==(40,20)
        assert state['data']['mode']==mode
    result['routing_modes']=True

    top=fixture('DIRECT_BOTH_MOVED')
    editor.begin();view.transaction('Move pair')
    for inst in components(top):inst.dcplx_trans=pya.DCplxTrans(1,0,False,inst.dcplx_trans.disp.x,20)
    view.commit();editor.finish();events()
    assert not wires(top) and not editor.feedback_markers
    undo()
    assert all(i.dcplx_trans.disp.y==0 for i in components(top))
    result['pair_stays_joined']=True

    top=fixture('DIRECT_FOLLOW_OFF');tb.follow.setChecked(False)
    move(right(top),30,0)
    assert not wires(top) and right(top).dcplx_trans.disp.x==30
    tb.follow.setChecked(True)
    result['follow_off']=True

    top=fixture('DIRECT_BLOCKED')
    top.shapes(ly.layer(0,0)).insert(pya.DBox(25,-8,35,8))
    move(right(top),30,0)
    assert not wires(top) and right(top).dcplx_trans.disp.x==30,tb.status.text
    assert editor.feedback_markers and 'Move applied' in tb.status.text
    undo()
    assert right(top).dcplx_trans.disp.x==10 and not editor.feedback_markers
    top=fixture('DIRECT_CREATION_FAILED')
    with patch.object(rt.router,'create_cell',side_effect=RuntimeError('Creation failed')):
        move(right(top),30,0)
    assert not wires(top) and right(top).dcplx_trans.disp.x==30,tb.status.text
    assert editor.feedback_markers
    undo()
    assert right(top).dcplx_trans.disp.x==10
    result['failed_bridge_preserves_move']=True
    rt.router.watcher.timer.start(500)
    return dict(status='passed',**result)
