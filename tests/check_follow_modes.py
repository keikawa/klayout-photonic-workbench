# SPDX-License-Identifier: MPL-2.0
"""A moved endpoint must not skew a Manhattan route's middle segment."""
import pya
from photonic_workbench.route_planner import plan_route, Route
from photonic_workbench.route_geometry import RoutingScene, centerline, occupied
from photonic_workbench import runtime, route_links
from photonic_workbench.routing_ui import Endpoint
from photonic_workbench.route_editing import snapshot, plan_repairs


def check_follow_modes():
    rt = runtime.current_runtime()
    ly = pya.Layout()
    ly.dbu = .001
    top = ly.create_cell('FOLLOW_MODES')
    device = ly.create_cell('WG_Straight', rt.definition.component_library, {'length':10.,'width':.5})
    left = top.insert(pya.DCellInstArray(device.cell_index(),pya.DTrans(0,False,-10.,0.)))
    right = top.insert(pya.DCellInstArray(device.cell_index(),pya.DTrans(0,False,40.,20.)))
    path = pya.DPath([pya.DPoint(x,y) for x,y in ((0,0),(20,0),(20,20),(40,20))],.5)
    cell = rt.router.create_cell(ly,path,5,rt.definition.process.waveguides[0])
    wire = top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans()))
    route_links.attach(wire,Endpoint('a',(0,0),0,.5,(0,0),(),chain=(left,),port_name='2'),
                       Endpoint('b',(40,20),180,.5,(0,0),(),chain=(right,),port_name='1'),'manhattan')
    for mode in ('manhattan','shortest'):
        right.dcplx_trans = pya.DCplxTrans(1,0,False,40,20)
        data = route_links.record(wire)
        data['mode'] = mode
        route_links.write(wire,data)
        before = snapshot(top)
        right.dcplx_trans = pya.DCplxTrans(1,0,False,50,30)
        plans = plan_repairs(top,before,snapshot(top),True,False,2)
        assert len(plans)==1
        route = next(iter(plans.values()))
        orthogonal = all(abs(p[0]-q[0])<1e-8 or abs(p[1]-q[1])<1e-8
                         for p,q in zip(route.points,route.points[1:]))
        assert orthogonal == (mode=='manhattan'), (mode,route)
        assert route.points[0]==(0,0) and route.points[-1]==(50,30)
        if mode=='shortest':
            expected=plan_route((0,0),0,(50,30),180,5,mode='shortest')
            assert abs(route.length-expected.length)<ly.dbu, (route.length,expected.length)
    # Repeated moves must shed obsolete detours, including collapse to a straight,
    # return to an earlier position, and an endpoint rotation.
    count=0
    for x,y,angle in ((60,0,0),(20,1,0),(55,-15,0),(40,20,0),(60,30,30),(70,0,0)):
        before=snapshot(top)
        right.dcplx_trans=pya.DCplxTrans(1,angle,False,float(x),float(y))
        ends=[((0,0),0),((x,y),(180+angle)%360)]
        route=next(iter(plan_repairs(top,before,snapshot(top),True,False,2).values()))
        expected=plan_route(*ends[0],*ends[1],5,mode='shortest')
        assert abs(route.length-expected.length)<ly.dbu, (ends,route.length,expected.length)
        scene=RoutingScene(occupied(top,(0,0),[wire]),ly.dbu,.5,5,ends,2)
        assert scene.clear(route,True), (ends,route)
        wire.change_pcell_parameter('path_obj',pya.DPath([pya.DPoint(*p) for p in route.points],.5))
        count+=1
    # An existing legal obstacle detour remains a candidate: do not replace it
    # with a longer circular loop, or accept a shorter route through an obstacle.
    points=((0,0),(10,0),(10,20),(70,20),(70,0),(80,0))
    preferred=Route(points,centerline(points,5)[1])
    obstacle=pya.Region(pya.DBox(30,-5,50,5).to_itype(.001))
    scene=RoutingScene(obstacle,.001,.5,5,[((0,0),0),((80,0),180)],2)
    route=scene.plan((0,0),0,(80,0),180,'shortest',preferred)
    assert scene.clear(route,True) and route.length<=preferred.length+.001
    fresh=scene.plan((0,0),0,(80,0),180,'shortest')
    assert route.length<=fresh.length+.001
    reversed_route=scene.plan((80,0),180,(0,0),0,'shortest',Route(points[::-1],preferred.length))
    assert reversed_route.points==route.points[::-1]

    return dict(manhattan_follow=True, stored_mode_respected=True, shortest_repeated_moves=count, obstacle_detour_preserved=True)
