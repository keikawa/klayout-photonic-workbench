# SPDX-License-Identifier: MPL-2.0
"""Array member identity, native Move, rigid rotation and stream round trips."""
import math
import pya
import photonic_workbench as pwb
from photonic_workbench import route_links
from photonic_workbench.route_editing import route_state
from photonic_workbench.routing_ui import ports_in_box


def check_array_follow(output):
    mw=pya.Application.instance().main_window();mw.show()
    cv=mw.create_layout('GeneralPhotonics',1);view=mw.current_view();ly=cv.layout()
    rt=pwb.runtime.current_runtime();tb=pwb._routing_toolbar
    tb.follow.setChecked(True);tb.shove.setChecked(False);tb.clearance.setValue(2)
    pya.Application.instance().set_config(rt.definition.setting_key('routing_mode'),'manhattan')
    rt.router.watcher.timer.stop();tb.refresh()
    editor=next(p.editor for p in tb.factory.plugins if p.canvas==view);editor.bind()
    cell=ly.create_cell('WG_Straight',rt.definition.component_library,{'length':10.,'width':.5})

    def events():
        for _ in range(5):pya.QApplication.processEvents()
    def activate(name):
        view.object_selection=[];view.switch_mode('select')
        top=ly.create_cell(name);view.select_cell(top.cell_index(),cv.index())
        return top
    def wires(top):return [i for i in top.each_inst() if route_state(i)]
    def arrays(top):return [i for i in top.each_inst() if i.is_regular_array()]
    def undo():mw.menu().action('edit_menu.undo').trigger();events()
    def redo():mw.menu().action('edit_menu.redo').trigger();events()
    def array(top,x=0):
        return top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(x,0.),pya.DVector(0,30),pya.DVector(60,0),2,2))
    def ports():return ports_in_box(rt.active_context(),pya.DBox(-1000,-1000,1000,1000))
    def add_route(top,start,end):
        path=pya.DPath([pya.DPoint(*start.position),pya.DPoint(*end.position)],start.width)
        wire=rt.router.create_cell(ly,path,5,rt.definition.process.waveguides[0])
        inst=top.insert(pya.DCellInstArray(wire.cell_index(),pya.DTrans()))
        route_links.validate_attachment(start,end);route_links.attach(inst,start,end,'manhattan')
        return inst

    top=activate('ARRAY_DIRECT_MOVE');array(top);right=array(top,10.)
    view.add_missing_layers();view.zoom_box(pya.DBox(-10,-10,120,50));events();editor.bind()
    right=max(arrays(top),key=lambda i:i.dcplx_trans.disp.x)
    view.switch_mode('select')
    canvas=view.widget().findChild('canvas')
    def click(x):
        for kind in (pya.QEvent.MouseMove,pya.QEvent.MouseButtonPress,pya.QEvent.MouseButtonRelease):
            p=view.viewport_trans()*pya.DPoint(x,0)
            q=pya.QPointF(p.x*canvas.width/view.viewport_width(),(view.viewport_height()-p.y)*canvas.height/view.viewport_height())
            button=pya.Qt.NoButton if kind==pya.QEvent.MouseMove else pya.Qt.LeftButton
            buttons=pya.Qt.LeftButton if kind==pya.QEvent.MouseButtonPress else pya.Qt.NoButton
            pya.QApplication.sendEvent(canvas,pya.QMouseEvent(kind,q,button,buttons,pya.Qt.NoModifier))
    for mode,x in (('select',15),('move',15),('move',35)):
        view.switch_mode(mode);click(x)
    events()
    assert len(arrays(top))==2 and len(wires(top))==4,tb.status.text
    seen=set()
    for wire in wires(top):
        state=route_state(wire);refs=state['data']['ends']
        assert math.dist(*state['points'])==20
        for endpoint,ref in zip(state['points'],refs):
            assert route_links.resolve(top,ref)[0]==endpoint
            seen.add((ref['path'][0]['a'],ref['path'][0]['b']))
    assert seen=={(0,0),(0,1),(1,0),(1,1)}
    click(35);click(45);events()
    assert len(wires(top))==4 and all(math.dist(*route_state(i)['points'])==30 for i in wires(top)),tb.status.text
    undo();assert len(wires(top))==4
    undo();assert len(arrays(top))==2 and not wires(top)
    assert sorted(i.dcplx_trans.disp.x for i in arrays(top))==[0,10]
    redo();assert len(wires(top))==4
    moved=max(arrays(top),key=lambda i:i.dcplx_trans.disp.x)
    editor.begin();view.transaction('Move array again')
    moved.transform(pya.DCplxTrans(1,0,False,10,0))
    view.commit();editor.finish();events()
    assert len(wires(top))==4
    assert all(abs(route_state(i)['points'][1][0]-route_state(i)['points'][0][0]-30)<1e-8 for i in wires(top))
    result=dict(native_array_move=True,direct_members=True,subsequent_follow=True,undo_redo=True)

    top=activate('ARRAY_ROTATE');arr=array(top)
    target=top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(60.,30.)))
    view.add_missing_layers();view.zoom_box(pya.DBox(-60,-10,90,110));events()
    endpoints=ports()
    start=next(p for p in endpoints if p.array_indices==((1,0),) and p.port_name=='2')
    end=next(p for p in endpoints if p.position==(60,30) and p.port_name=='1' and p.array_indices==(None,))
    add_route(top,start,end)
    editor.begin();view.transaction('Rotate array')
    arrays(top)[0].transform(pya.DCplxTrans(1,90,False,0,0))
    view.commit();editor.finish();events()
    arr=arrays(top)[0]
    assert arr.da==pya.DVector(-30,0) and arr.db==pya.DVector(0,60),tb.status.text
    state=route_state(wires(top)[0])
    assert state['points'][0]==(-30,10) and state['points'][-1]==(60,30),tb.status.text
    assert route_links.resolve(top,state['data']['ends'][0])[1]==90
    undo()
    arr=arrays(top)[0]
    assert arr.da==pya.DVector(0,30) and arr.db==pya.DVector(60,0)
    assert route_state(wires(top)[0])['points']==((10,30),(60,30))
    redo();assert arrays(top)[0].da==pya.DVector(-30,0)
    result['rotation_restores_lattice']=True

    top=activate('ARRAY_SHARED_REFERENCE');array(top)
    view.add_missing_layers();events()
    endpoints=ports()
    start=next(p for p in endpoints if p.array_indices==((0,0),) and p.port_name=='2')
    end=next(p for p in endpoints if p.array_indices==((0,1),) and p.port_name=='1')
    add_route(top,start,end)
    refs=route_links.record(wires(top)[0])['ends']
    assert refs[0]['path'][0]['id']==refs[1]['path'][0]['id']
    assert {route_links.resolve(top,r)[0] for r in refs}=={(10,0),(60,0)}
    editor.begin();view.transaction('Move shared array')
    arrays(top)[0].transform(pya.DCplxTrans(1,0,False,20,0))
    view.commit();editor.finish();events()
    assert route_state(wires(top)[0])['points']==((30,0),(80,0)),tb.status.text
    result['shared_array_reference']=True

    top=activate('ARRAY_NESTED_FOLLOW');child=ly.create_cell('ARRAY_FOLLOW_CHILD');array(child)
    top.insert(pya.DCellInstArray(child.cell_index(),pya.DTrans(),pya.DVector(200,0),pya.DVector(0,200),2,1))
    top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans(60.,30.)))
    view.add_missing_layers();events();endpoints=ports()
    start=next(p for p in endpoints if p.array_indices==((0,0),(1,0)) and p.port_name=='2')
    end=next(p for p in endpoints if p.array_indices==(None,) and p.port_name=='1')
    add_route(top,start,end)
    editor.begin();view.transaction('Move nested array')
    arrays(top)[0].transform(pya.DCplxTrans(1,0,False,20,0))
    view.commit();editor.finish();events()
    assert route_state(wires(top)[0])['points']==((30,30),(60,30)),tb.status.text
    undo();assert route_state(wires(top)[0])['points']==((10,30),(60,30))
    result['nested_follow']=True

    top=activate('ARRAY_NESTED')
    child=ly.create_cell('ARRAY_INNER')
    child.insert(pya.DCellInstArray(cell.cell_index(),pya.DCplxTrans(2,37,True,10,20),
                 pya.DVector(40,5),pya.DVector(-6,50),2,2))
    outer=top.insert(pya.DCellInstArray(child.cell_index(),pya.DCplxTrans(1,90,True,100,200),
                 pya.DVector(200,0),pya.DVector(0,200),2,2))
    view.add_missing_layers();events()
    endpoint=next(p for p in ports() if p.array_indices==((1,0),(0,1)) and p.port_name=='2')
    ref=route_links.reference(endpoint.chain,endpoint.port_name,endpoint.array_indices)
    resolved=route_links.resolve(top,ref)
    assert math.dist(resolved[0],endpoint.position)<1e-8 and abs(resolved[1]-endpoint.angle)<1e-8
    assert abs(resolved[2]-endpoint.width)<1e-8
    arrays(top)[0].transform(pya.DCplxTrans(1,0,False,10,0))
    assert math.dist(route_links.resolve(top,ref)[0],(endpoint.position[0]+10,endpoint.position[1]))<1e-8
    start=route_links.resolve(top,ref)[0]
    guide=rt.router.create_cell(ly,pya.DPath([pya.DPoint(*start),pya.DPoint(start[0]+30,start[1])],1),5,rt.definition.process.waveguides[0])
    wire=top.insert(pya.DCellInstArray(guide.cell_index(),pya.DTrans()))
    route_links.attach_references(wire,[ref,None],'manhattan')
    for suffix in ('gds','oas'):
        filename=output/('array-follow.'+suffix)
        pwb.runtime.prepare_save(ly);ly.write(str(filename))
        restored=pya.Layout();restored.read(str(filename));loaded=restored.cell(top.name)
        stored=route_links.record(wires(loaded)[0])['ends'][0]
        actual=route_links.resolve(loaded,stored)
        assert math.dist(actual[0],start)<.003 and abs(actual[2]-1)<1e-8
        assert arrays(loaded)[0].na==2 and arrays(loaded)[0].nb==2
    result['nested_reflection_scale_and_streams']=True
    arrays(top)[0].na=1
    try:route_links.resolve(top,ref)
    except ValueError:pass
    else:raise AssertionError('A removed array member resolved to a different member')
    result['missing_member_explicit']=True
    rt.router.watcher.timer.start(500)
    return dict(status='passed',**result)
