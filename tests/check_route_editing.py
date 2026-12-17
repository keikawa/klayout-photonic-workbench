# SPDX-License-Identifier: MPL-2.0
"""User-reported topology regressions and native edit/Undo acceptance."""
import json
import math
import pya
from photonic_workbench import runtime, route_links
from photonic_workbench.route_geometry import RoutingScene, occupied, centerline, region, simple_line, rounded_bends
from photonic_workbench.route_editing import snapshot, plan_repairs, route_state
from photonic_workbench.routing_ui import Endpoint, MODE


def check_route_editing(output):
    import photonic_workbench as pwb
    result={}
    # Generation and collision checks share the same curve. Only manual PCells
    # may reduce R=10 to R=5 to fit a five-micron quarter-circle guide.
    quarter = ((0,0),(5,0),(5,5))
    bends, length = rounded_bends(quarter, 10, allow_radius_reduction=True)
    assert len(bends) == 1 and abs(bends[0].radius-5) < 1e-12
    assert abs(length-2.5*math.pi) < 1e-12
    assert abs(centerline(quarter, 5)[1]-length) < 1e-12
    for points, radius in ((quarter,10), (quarter,0),
                           (((0,0),(0,0),(5,0)),5), (((0,0),(5,0),(0,0)),5)):
        try: centerline(points,radius)
        except ValueError: pass
        else: raise AssertionError('Invalid strict route geometry accepted')
    result['shared_bend_geometry']='passed'
    scene=RoutingScene(pya.Region(),.001,.5,5,[((0,0),270),((12,-4),180)])
    # This tight connection previously silently switched Manhattan to Shortest.
    # An unavailable Manhattan route must be rejected, not change the mode.
    from unittest.mock import patch
    with patch('photonic_workbench.route_geometry.circular_routes',
               side_effect=AssertionError('Manhattan switched to Shortest')):
        try:
            route=scene.plan((0,0),270,(12,-4),180,'manhattan')
        except ValueError:
            pass
        else:
            assert scene.clear(route,True)
            assert all(abs(p[0]-q[0])<1e-8 or abs(p[1]-q[1])<1e-8
                       for p,q in zip(route.points,route.points[1:]))
    route=scene.plan((0,0),270,(12,-4),180,'shortest')
    assert abs(route.length-14.930708764879435)<1e-8
    assert simple_line(centerline(route.points,5)[0])
    result['reported_self_crossing_um']=route.length
    result['manhattan_no_silent_mode_switch']='passed'
    obstruction=pya.Region(pya.DBox(-20,-.5,2,.5).to_itype(.001))
    scene=RoutingScene(obstruction,.001,.5,5,[((0,6),90),((0,-6),270)])
    route=scene.plan((0,6),90,(0,-6),270,'manhattan')
    assert scene.clear(route,True) and min(p[0] for p in route.points)>-1e-6,route
    result['reported_component_side']='right'
    # Closed wall: fail rather than draw through it.
    wall=pya.Region(pya.DBox(-1,-1,1,1).to_itype(.001))
    blocked=RoutingScene(wall,.001,.5,5,[((0,0),0),((20,0),180)])
    try: blocked.plan((0,0),0,(20,0),180,'shortest')
    except ValueError: pass
    else: raise AssertionError('Blocked port accepted')
    result['blocked_port']='rejected'
    # A disconnected target with off-grid obstacle anchors used to exhaust the
    # graph on the UI thread. All fallback families must share one deadline.
    from photonic_workbench.route_planner import SearchBudget
    obstacles = pya.Region(pya.DBox(35,-10,55,10).to_itype(.001)) - pya.Region(pya.DBox(39,-6,51,6).to_itype(.001))
    for i in range(12):
        obstacles.insert(pya.DBox(i*5.123-5,14+i*1.137,i*5.123-2.731,17+i*1.137).to_itype(.001))
    for mode in ('shortest','manhattan'):
        scene = RoutingScene(obstacles,.001,.5,5,[((0,0),17),((45,0),193)],2)
        assert (pya.Region([p for _,p in scene._tiles]) ^ scene.blocked).is_empty()
        try: scene.plan((0,0),17,(45,0),193,mode,budget=SearchBudget(.01))
        except RuntimeError as error: assert 'time limit' in str(error)
        else: raise AssertionError('Search deadline was swallowed by a fallback')
    result['unreachable_search_deadline']='passed'
    from photonic_workbench.route_planner import Route
    straight=Route(((0,0),(80,0)),80.)
    ends=[((0,0),0),((80,0),180)]
    for width in (.5,2.):
        for edge_gap,valid in ((.8,False),(1.1,True)):
            parallel=pya.Region(pya.DBox(5,width/2+edge_gap,75,width/2+edge_gap+.5).to_itype(.001))
            assert RoutingScene(parallel,.001,width,5,ends,gap=1).clear(straight,True)==valid
            assert RoutingScene(parallel,.001,width,5,ends,gap=0).clear(straight,True)
    result['edge_clearance_independent_of_width']='passed'
    mw=pya.Application.instance().main_window();mw.show()
    cv=mw.create_layout('GeneralPhotonics',1);ly=cv.layout();top=ly.create_cell('EDIT_ACCEPTANCE');cv.cell=top
    view=mw.current_view();rt=runtime.current_runtime();rt.router.watcher.timer.stop()
    tb=pwb._routing_toolbar;tb.refresh();tb.follow.setChecked(True);tb.shove.setChecked(False)
    tb.connect();tool=tb.active_plugin();ed=tool.editor;ed.bind()
    wg=ly.create_cell('WG_Straight',rt.definition.component_library,{'length':10.,'width':.5})
    left=top.insert(pya.DCellInstArray(wg.cell_index(),pya.DTrans()))
    right=top.insert(pya.DCellInstArray(wg.cell_index(),pya.DTrans(0,False,50,0)))
    target=rt.definition.process.waveguides[0]
    def add_route(points,radius=5.):
        cell=rt.router.create_cell(ly,pya.DPath([pya.DPoint(*p) for p in points],.5),radius,target)
        return top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans()))
    wire=add_route(((10,0),(50,0)))
    a=Endpoint('a',(10,0),0,.5,(0,0),(),chain=(left,),port_name='2')
    b=Endpoint('b',(50,0),180,.5,(0,0),(),chain=(right,),port_name='1')
    route_links.attach(wire,a,b,'manhattan')
    wid=route_links.record(wire)['id']; rid=route_links.record(right)['id']
    def by_id(token): return next(i for i in top.each_inst() if route_links.record(i).get('id')==token)
    view.add_missing_layers();view.max_hier_levels=2
    view.zoom_box(pya.DBox(-10,-15,75,25));mw.resize(1200,800);mw.grab();pya.QApplication.processEvents()
    canvas=view.widget().findChild('canvas')
    def mouse(kind,x,y,pressed=False):
        p=view.viewport_trans()*pya.DPoint(x,y)
        q=pya.QPointF(p.x*canvas.width/view.viewport_width(),(view.viewport_height()-p.y)*canvas.height/view.viewport_height())
        button=pya.Qt.NoButton if kind==pya.QEvent.MouseMove else pya.Qt.LeftButton
        buttons=pya.Qt.LeftButton if pressed else pya.Qt.NoButton
        pya.QApplication.sendEvent(canvas,pya.QMouseEvent(kind,q,button,buttons,pya.Qt.NoModifier))
    def drag(x,y,u,v):
        mouse(pya.QEvent.MouseMove,x,y)
        mouse(pya.QEvent.MouseButtonPress,x,y,True)
        mouse(pya.QEvent.MouseMove,(x+u)/2,(y+v)/2,True)
        mouse(pya.QEvent.MouseMove,u,v,True)
        mouse(pya.QEvent.MouseButtonRelease,u,v)
        pya.QApplication.processEvents()
        pya.QApplication.processEvents()
    selection=pya.ObjectInstPath();selection.cv_index=cv.index();selection.append_path(pya.InstElement(right))
    view.object_selection=[selection]
    view.switch_mode('move')
    mouse(pya.QEvent.MouseMove,55,0)
    mouse(pya.QEvent.MouseButtonPress,55,0,True)
    mouse(pya.QEvent.MouseButtonRelease,55,0)
    mouse(pya.QEvent.MouseMove,55,5)
    mouse(pya.QEvent.MouseButtonPress,55,5,True)
    mouse(pya.QEvent.MouseButtonRelease,55,5)
    pya.QApplication.processEvents()
    pya.QApplication.processEvents()
    wire,right=by_id(wid),by_id(rid)
    assert right.dcplx_trans.disp.y==5 and route_state(wire)['points'][-1]==(50,5), ('Native Move',tb.status.text,ed.before,right.dcplx_trans.to_s(),route_state(wire))
    ed.manager.undo();wire,right=by_id(wid),by_id(rid)
    assert right.dcplx_trans.disp.y==0 and route_state(wire)['points']==((10,0),(50,0))
    result['native_move_clicks']='passed'
    ed.begin();view.transaction('Move test');right.dcplx_trans=pya.DCplxTrans(1,0,False,50,5);view.commit();ed.finish()
    wire,right=by_id(wid),by_id(rid)
    assert route_state(wire) is not None, (wire.to_s(), wire.cell.name, tb.status.text, [(i.to_s(),i.cell.name) for i in top.each_inst()])
    points=route_state(wire)['points']
    assert points[-1]==(50,5) and points[0]==(10,0),(points,tb.status.text)
    assert len(points)>2,'Tangent-changing diagonal line accepted'
    ed.manager.undo()
    wire,right=by_id(wid),by_id(rid)
    assert right.dcplx_trans.disp.y==0 and route_state(wire)['points']==((10,0),(50,0))
    ed.manager.redo()
    wire,right=by_id(wid),by_id(rid)
    assert right.dcplx_trans.disp.y==5 and route_state(wire)['points'][-1]==(50,5)
    result['follow_undo_redo']='passed'
    # Follow disabled: a component move leaves the guide untouched.
    tb.follow.setChecked(False);old=route_state(wire)['points']
    ed.begin();view.transaction('Move without follow');right.dcplx_trans=pya.DCplxTrans(1,0,False,50,6);view.commit();ed.finish()
    assert route_state(wire)['points']==old
    ed.manager.undo();tb.follow.setChecked(True)
    wire,right=by_id(wid),by_id(rid)
    # Lock is enforced, with whole edit cancellation.
    data=route_links.record(wire);data['fixed']=True;route_links.write(wire,data)
    ed.begin();view.transaction('Move fixed route');right.dcplx_trans=pya.DCplxTrans(1,0,False,50,7);view.commit();ed.finish()
    wire,right=by_id(wid),by_id(rid)
    assert right.dcplx_trans.disp.y==5 and route_state(wire)['points']==old,tb.status.text
    data['fixed']=False;route_links.write(wire,data)
    assert not ed.manager.has_redo(), 'Invalid edit can be redone'
    result['follow_off_and_fixed']='passed'
    # Save references and resolve them in a fresh layout without pointer IDs.
    runtime.prepare_save(ly);ly.write(str(output/'route-links.gds'))
    saved=pya.Layout();saved.read(str(output/'route-links.gds'));st=saved.cell('EDIT_ACCEPTANCE')
    sw=next(i for i in st.each_inst() if route_state(i))
    assert route_links.resolve(st,route_links.record(sw)['ends'][1])[0]==(50,5)
    result['persistent_links']='passed'
    wire,right=by_id(wid),by_id(rid)
    ed.begin();view.transaction('Rotate reflected component');right.dcplx_trans=pya.DCplxTrans(1,30,True,50,5);view.commit();ed.finish()
    wire,right=by_id(wid),by_id(rid)
    assert abs(right.dcplx_trans.angle-30)<1e-8 and right.dcplx_trans.is_mirror(),tb.status.text
    state=route_state(wire);port=route_links.resolve(top,route_links.record(wire)['ends'][1])
    assert abs((state['b']-port[1]+180)%360-180)<1e-6
    ed.manager.undo();wire,right=by_id(wid),by_id(rid)
    result['follow_rotation_reflection']='passed'
    # Independent cell for shove tests, with free endpoints and R=2.
    top=ly.create_cell('SHOVE_ACCEPTANCE');cv.cell=top;view.switch_mode('partial')
    driver=add_route(((0,0),(80,0)),2.)
    neighbor=add_route(((0,8),(80,8)),2.)
    fixed=add_route(((0,20),(80,20)),2.)
    route_links.write(fixed,{'fixed':True})
    did=route_links.identity(driver);nid=route_links.identity(neighbor);fid=route_links.identity(fixed)
    tb.shove.setChecked(True)
    edited=pya.DPath([pya.DPoint(x,y) for x,y in ((0,0),(20,0),(20,8),(60,8),(60,0),(80,0))],.5)
    ed.begin();view.transaction('Partial test');driver.change_pcell_parameter('path_obj',edited);view.commit();ed.finish()
    driver,neighbor,fixed=by_id(did),by_id(nid),by_id(fid)
    assert route_state(driver)['points']==tuple((p.x,p.y) for p in edited.each_point()),tb.status.text
    assert route_state(neighbor)['points']!=((0,8),(80,8)),tb.status.text
    assert route_state(fixed)['points']==((0,20),(80,20))
    ns=route_state(neighbor)
    scene=RoutingScene(occupied(top,(0,0),(neighbor,)),ly.dbu,.5,2,[((0,8),0),((80,8),180)])
    from photonic_workbench.route_planner import Route
    assert scene.clear(Route(ns['points'],0),True)
    ed.manager.undo()
    driver,neighbor,fixed=by_id(did),by_id(nid),by_id(fid)
    assert route_state(driver)['points']==((0,0),(80,0)) and route_state(neighbor)['points']==((0,8),(80,8))
    ed.manager.redo()
    driver,neighbor,fixed=by_id(did),by_id(nid),by_id(fid)
    assert route_state(neighbor)['points']!=((0,8),(80,8))
    result['shove_undo_redo_fixed']='passed'
    # Revert then turn off shove: adjacent routes remain untouched.
    ed.manager.undo();tb.shove.setChecked(False)
    driver,neighbor,fixed=by_id(did),by_id(nid),by_id(fid)
    ed.begin();view.transaction('Partial without shove');driver.change_pcell_parameter('path_obj',edited);view.commit();ed.finish()
    assert route_state(neighbor)['points']==((0,8),(80,8))
    result['shove_off']='passed'
    ed.manager.undo()
    driver,neighbor,fixed=by_id(did),by_id(nid),by_id(fid)
    original=pya.DPath([pya.DPoint(x,y) for x,y in ((0,0),(20,0),(20,4),(60,4),(60,0),(80,0))],.5)
    view.transaction('Partial fixture');driver.change_pcell_parameter('path_obj',original);view.commit()
    driver,neighbor,fixed=by_id(did),by_id(nid),by_id(fid)
    view.add_missing_layers();view.zoom_box(pya.DBox(-10,-10,90,25));mw.grab();pya.QApplication.processEvents()
    selection=pya.ObjectInstPath();selection.cv_index=cv.index();selection.append_path(pya.InstElement(driver))
    view.object_selection=[selection];view.switch_mode('partial');tb.shove.setChecked(True)
    for kind,x,y,pressed in ((pya.QEvent.MouseMove,40,4,False),(pya.QEvent.MouseButtonPress,40,4,True),
        (pya.QEvent.MouseButtonRelease,40,4,False),(pya.QEvent.MouseMove,40,8,False),
        (pya.QEvent.MouseButtonPress,40,8,True),(pya.QEvent.MouseButtonRelease,40,8,False)):
        mouse(kind,x,y,pressed)
    pya.QApplication.processEvents();pya.QApplication.processEvents()
    driver,neighbor=by_id(did),by_id(nid)
    assert max(p[1] for p in route_state(driver)['points'])==8, ('Native Partial',route_state(driver),tb.status.text)
    assert route_state(neighbor)['points']!=((0,8),(80,8)),('Native shove',tb.status.text)
    mw.grab().save(str(output/'shove-native.png'))
    ed.manager.undo();driver,neighbor=by_id(did),by_id(nid)
    assert max(p[1] for p in route_state(driver)['points'])==4 and route_state(neighbor)['points']==((0,8),(80,8))
    result['native_partial_shove']='passed'
    # Lock toggle uses the actual instance selection.
    selection=pya.ObjectInstPath();selection.cv_index=cv.index();selection.append_path(pya.InstElement(neighbor))
    view.object_selection=[selection];tb.refresh_lock()
    assert tb.lock_action.isEnabled() and not tb.lock_action.isChecked()
    tb.lock_action.trigger()
    neighbor=by_id(nid);assert route_links.record(neighbor)['fixed']
    assert tb.lock_action.isChecked() and '(1/1)' in tb.lock_action.text
    selected_driver=pya.ObjectInstPath();selected_driver.cv_index=cv.index();selected_driver.append_path(pya.InstElement(driver))
    view.object_selection=[selection,selected_driver];tb.refresh_lock()
    assert not tb.lock_action.isChecked() and '(1/2)' in tb.lock_action.text
    view.object_selection=[selection]
    tb.toggle_fixed();neighbor=by_id(nid);assert not route_links.record(neighbor)['fixed']
    view.object_selection=[];tb.refresh_lock()
    assert not tb.lock_action.isEnabled()
    result['protection_selection_state']='passed'
    # Proximity alone (no physical overlap) must trigger shove at the chosen gap.
    near=pya.DPath([pya.DPoint(x,y) for x,y in ((0,0),(20,0),(20,6.8),(60,6.8),(60,0),(80,0))],.5)
    distant=add_route(((200,8),(280,8)),2.);distant_id=route_links.identity(distant)
    top.shapes(ly.layer(0,0)).insert(pya.DBox(210,8.75,270,9.25))
    for gap in (0.,1.):
        tb.clearance.setValue(gap)
        driver,neighbor=by_id(did),by_id(nid)
        ed.begin();view.transaction('Clearance shove');driver.change_pcell_parameter('path_obj',near);view.commit();ed.finish()
        driver,neighbor=by_id(did),by_id(nid)
        assert max(p[1] for p in route_state(driver)['points'])==6.8,tb.status.text
        assert (route_state(neighbor)['points']!=((0,8),(80,8)))==bool(gap),tb.status.text
        assert route_state(by_id(distant_id))['points']==((200,8),(280,8)), 'Unrelated old spacing was changed'
        if gap:
            index=ly.layer(0,0)
            physical=pya.Region(driver.cell.begin_shapes_rec(index)).transformed(driver.cplx_trans)
            other=pya.Region(neighbor.cell.begin_shapes_rec(index)).transformed(neighbor.cplx_trans)
            assert (physical.sized(999)&other).is_empty(), 'Actual PCell polygons violate the requested gap'
        ed.manager.undo()
    result['clearance_shove_and_zero_override']='passed'
    driver,neighbor=by_id(did),by_id(nid)
    # A second movable neighbor must be shoved without crossing the first.
    extra=add_route(((0,12),(80,12)),2.);eid=route_links.identity(extra)
    driver,neighbor=by_id(did),by_id(nid)
    ed.begin();view.transaction('Cascade partial');driver.change_pcell_parameter('path_obj',edited);view.commit();ed.finish()
    driver,neighbor,extra=by_id(did),by_id(nid),by_id(eid)
    assert route_state(extra)['points']!=((0,12),(80,12)),tb.status.text
    for inst in (driver,neighbor,extra):
        s=route_state(inst)
        sc=RoutingScene(occupied(top,s['layer'],(inst,)),ly.dbu,s['width'],s['radius'],[(s['points'][0],s['a']),(s['points'][-1],s['b'])],gap=1.)
        assert sc.clear(Route(s['points'],0),True),s
    ed.manager.undo()
    driver,neighbor,extra=by_id(did),by_id(nid),by_id(eid)
    assert route_state(neighbor)['points']==((0,8),(80,8)) and route_state(extra)['points']==((0,12),(80,12))
    result['shove_cascade']='passed'
    too_far=pya.DPath([pya.DPoint(x,y) for x,y in ((0,0),(20,0),(20,22),(60,22),(60,0),(80,0))],.5)
    ed.begin();view.transaction('Partial hits fixed route');driver.change_pcell_parameter('path_obj',too_far);view.commit();ed.finish()
    driver,neighbor,extra=by_id(did),by_id(nid),by_id(eid)
    assert max(p[1] for p in route_state(driver)['points'])==4,tb.status.text
    assert route_state(neighbor)['points']==((0,8),(80,8)) and not ed.manager.has_redo()
    result['failed_shove_rollback']='passed'
    unknown=pya.Technology.create_technology('RouteUnregisteredTest')
    cv.technology=unknown.name
    ed.begin();assert ed.before is None
    cv.technology=rt.definition.technology
    result['unregistered_technology_untouched']='passed'
    # A guide with no segment produces an empty PCell.
    assert route_state(add_route(((0, 0),))) is None
    # Invalid port references must not escape a native mouse callback.
    bad = ly.create_cell('INCOMPLETE_PORTS')
    bad.add_meta_info(pya.LayoutMetaInfo('kfactory:ports:0', {'cross_section': 'missing'}, '', True))
    top.insert(pya.CellInstArray(bad.cell_index(), pya.Trans()))
    tb.follow.setChecked(True)
    for mode in ('move', 'partial'):
        view.switch_mode(mode)
        tb.status.setText('')
        assert not ed.eventFilter(ed.canvas, pya.QEvent(pya.QEvent.MouseButtonPress))
        assert ed.before is None and bad.name in tb.status.text
    view.switch_mode('select')
    rt.router.watcher.timer.start(500)
    return result
