# SPDX-License-Identifier: MPL-2.0
"""Elliptical crossing: mask, ports, independent channels and native measurement."""
import math
import pya
import photonic_workbench as pwb
from photonic_workbench.ports import read_ports
from photonic_workbench.path_length import PathGraph, measurement
from photonic_workbench.path_traces import trace_points
from photonic_workbench.measurement_ui import MODE


def check_crossing(output):
    rt=next(r for r in pwb.runtime._runtimes.values() if r.definition.technology=="GeneralPhotonics")
    mw=pya.Application.instance().main_window()
    cv=mw.create_layout(rt.definition.technology,1)
    view,ly=mw.current_view(),cv.layout()
    rt.router.watcher.timer.stop()
    top=ly.create_cell("CROSS_MEASUREMENT");cv.cell=top

    def make(**params):
        return ly.create_cell("WG_Cross",rt.definition.component_library,params)

    def at(graph,point):
        return next(n for n,p in graph.ports.items()
                    if math.dist((p["center"]["x"],p["center"]["y"]),(point.x,point.y))<.002)

    for width,a,b,offset,length,layer in ((.5,3.6,1.,2.76,30.,0),(.8,5.,1.5,3.5,20.,1),(.44,3.,.8,2.,12.,2)):
        cell=make(width=width,a=a,b=b,offset=offset,length=length,layer=pya.LayerInfo(layer,0))
        region=pya.Region(cell.begin_shapes_rec(ly.layer(layer,0))).merged()
        assert region.count()==1 and next(region.each()).holes()==0
        assert (region ^ region.transformed(pya.Trans(1))).is_empty()
        extent=round(length/2/ly.dbu)
        assert region.bbox()==pya.Box(-extent,-extent,extent,extent)
        ports={p.name:p for p in read_ports(cell)}
        half=length/2
        expected={"1":(-half,0,180),"2":(half,0,0),"3":(0,-half,270),"4":(0,half,90)}
        polygon=next(region.each())
        # Off-center lobes must be present on all four arms. Two centered
        # ellipses fail these points even if ports and path lengths are correct.
        for quarter in range(4):
            trans=pya.DTrans(quarter)
            assert polygon.inside((trans*pya.DPoint(offset,.9*b)).to_itype(ly.dbu))
            assert not polygon.inside((trans*pya.DPoint(offset,b+.05)).to_itype(ly.dbu))
        assert set(ports)==set(expected)
        for name,(x,y,angle) in expected.items():
            port=ports[name]
            assert port.trans.disp==pya.DVector(x,y) and abs(port.trans.angle-angle)<1e-8
            assert port.width==width and port.layer==pya.LayerInfo(layer,0)
            # The port is on a cap, its normal points outside, and the centerline
            # remains within the merged mask all the way to the opposite cap.
            assert next(region.each()).inside((port.trans*pya.DPoint(-.05,0)).to_itype(ly.dbu))
            assert not next(region.each()).inside((port.trans*pya.DPoint(.05,0)).to_itype(ly.dbu))
            for fraction in (0.,.25,.5,.75,.99):
                assert next(region.each()).inside(pya.DPoint(x*fraction,y*fraction).to_itype(ly.dbu))
        graph=PathGraph(rt.extractor.netlist(ly,cell));cid=next(iter(graph.components))
        for p,q in (("1","2"),("3","4"),("2","1"),("4","3")):
            paths,limited=graph.paths_between((cid,p),(cid,q))
            assert len(paths)==1 and not limited
            assert abs(measurement(paths[0])["length_um"]-length)<1e-9
            points=trace_points(paths[0][0]["trace"])
            assert points[0]==expected[p][:2] and points[-1]==expected[q][:2]
        assert not graph.paths_between((cid,"1"),(cid,"3"))[0]
        assert not graph.paths_between((cid,"1"),(cid,"4"))[0]
        assert len(graph.edges)==4
    off=make(ports=False)
    assert read_ports(off)==[]
    assert rt.extractor.extract(ly,off)[0]["paths"]==[]
    general=make(layer=pya.LayerInfo(*rt.definition.process.layer_map["MET0.core"]))
    assert not read_ports(general)
    assert rt.extractor.extract(ly,general)[0]["paths"]==[]
    decl=rt.pcell_library.layout().pcell_declaration("WG_Cross")
    parameters=decl.get_parameters()
    for bad in ({"width":0},{"b":0},{"a":.5},{"width":5},{"a":float("nan")},
                {"offset":0},{"offset":4},{"length":12}):
        values=[bad.get(p.name,p.default) for p in parameters]
        try: decl.coerce_parameters(ly,values)
        except (ValueError,RuntimeError): pass
        else: raise AssertionError(("Invalid crossing dimensions accepted",bad))

    cross=make()
    top.insert(pya.DCellInstArray(cross.cell_index(),pya.DTrans()))
    stub=ly.create_cell("WG_Straight",rt.definition.component_library,dict(length=10,width=.5))
    outer={}
    for port in read_ports(cross):
        top.insert(pya.DCellInstArray(stub.cell_index(),port.trans))
        outer[port.name]=port.trans*pya.DPoint(10,0)
    circuit=rt.extractor.netlist(ly,top)
    assert circuit["valid"] and len(circuit["nets"])==4 and len(circuit["open_ports"])==4
    graph=PathGraph(circuit)
    expected_length=40.
    for p,q in (("1","2"),("3","4")):
        paths,_=graph.paths_between(at(graph,outer[p]),at(graph,outer[q]))
        assert len(paths)==1 and len(paths[0])==3
        assert abs(measurement(paths[0])["length_um"]-expected_length)<1e-9
    assert not graph.paths_between(at(graph,outer["1"]),at(graph,outer["3"]))[0]
    transformed=ly.create_cell("CROSS_TRANSFORMED")
    trans=pya.DCplxTrans(2,37,True,100,200)
    transformed.insert(pya.DCellInstArray(top.cell_index(),trans))
    graph2=PathGraph(rt.extractor.netlist(ly,transformed))
    paths,_=graph2.paths_between(at(graph2,trans*outer["1"]),at(graph2,trans*outer["2"]))
    assert abs(measurement(paths[0])["length_um"]-2*expected_length)<1e-9

    # Native ruler highlights only one straight-through axis at a time.
    view.add_missing_layers();view.max_hier_levels=999
    mw.resize(1500,900);mw.show()
    view.zoom_box(pya.DBox(-32,-32,32,32));view.switch_mode(MODE)
    pya.QApplication.processEvents()
    canvas=view.widget().findChild("canvas")
    def click(point):
        pos=view.viewport_trans()*point
        q=pya.QPointF(pos.x*canvas.width/view.viewport_width(),(view.viewport_height()-pos.y)*canvas.height/view.viewport_height())
        for kind in (pya.QEvent.MouseMove,pya.QEvent.MouseButtonPress,pya.QEvent.MouseButtonRelease):
            button=pya.Qt.NoButton if kind==pya.QEvent.MouseMove else pya.Qt.LeftButton
            buttons=pya.Qt.LeftButton if kind==pya.QEvent.MouseButtonPress else pya.Qt.NoButton
            pya.QApplication.sendEvent(canvas,pya.QMouseEvent(kind,q,button,buttons,pya.Qt.NoModifier))
        pya.QApplication.processEvents()
    for p,q in (("1","2"),("3","4")):
        click(outer[p]);click(outer[q])
        tool=pwb._measurement_ui.active_tool()
        assert len(tool.paths)==1 and len(tool.path_markers)==5
        assert pwb._measurement_ui.total.text=="40.0 µm"
        assert pwb._measurement_ui.details.item(1,0).text=="WG_Cross"
        assert not pwb._measurement_ui.status.text
        mw.grab().save(str(output/("crossing-"+p+q+".png")))
    view.switch_mode("select")
    for suffix in ("gds","oas"):
        filename=output/("crossing."+suffix)
        pwb.runtime.prepare_save(ly);ly.write(str(filename))
        loaded=pya.Layout();loaded.read(str(filename))
        graph=PathGraph(rt.extractor.netlist(loaded,loaded.cell("CROSS_MEASUREMENT")))
        paths,_=graph.paths_between(at(graph,outer["1"]),at(graph,outer["2"]))
        assert abs(measurement(paths[0])["length_um"]-expected_length)<1e-9
    return dict(status="passed",length_um=expected_length,ports=4,independent_channels=True,
                geometry_symmetric=True,invalid_dimensions_rejected=True,native_clicks=True,
                transform=True,save_reload=["gds","oas"])
