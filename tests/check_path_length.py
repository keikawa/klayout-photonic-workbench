# SPDX-License-Identifier: MPL-2.0
"""Known lengths, branches, missing data and real canvas interaction."""
import copy
import math
import pya
import photonic_workbench as pwb
from photonic_workbench.ports import read_ports
from photonic_workbench.path_length import PathGraph, measurement
from photonic_workbench.measurement_ui import MODE
from photonic_workbench.path_traces import trace_points


def check_path_length(output):
    rt = next(r for r in pwb.runtime._runtimes.values() if r.definition.technology == "GeneralPhotonics")
    app = pya.Application.instance()
    mw = app.main_window()
    mw.resize(1500, 900)
    mw.show()
    cv = mw.create_layout(rt.definition.technology, 1)
    view, ly = mw.current_view(), cv.layout()
    top = ly.create_cell("PATH_LENGTH")
    cv.cell = top
    rt.router.watcher.timer.stop()

    def pcell(name, **params):
        return ly.create_cell(name, rt.definition.component_library, params)

    def place(cell, x=0, y=0, angle=0, mag=1, parent=None, mirror=False):
        return (parent or top).insert(pya.DCellInstArray(cell.cell_index(), pya.DCplxTrans(mag, angle, mirror, x, y)))

    def at(graph, x, y):
        return next(n for n, p in graph.ports.items() if math.dist((p["center"]["x"],p["center"]["y"]),(x,y)) < .002)

    straight = pcell("WG_Straight", length=40)
    bend = pcell("WG_Bend90", radius=5)
    tail = pcell("WG_Straight", length=30)
    place(straight)
    place(bend, 40)
    place(tail, 45, 5, 90)
    graph = PathGraph(rt.extractor.netlist(ly, top))
    a, b = at(graph,0,0), at(graph,45,35)
    paths, limited = graph.paths_between(a,b)
    expected = 70 + math.pi*5/2
    assert len(paths)==1 and not limited
    assert abs(measurement(paths[0])["length_um"]-expected)<1e-9
    assert measurement(paths[0])["complete"]
    reverse, _ = graph.paths_between(b,a)
    assert abs(measurement(reverse[0])["length_um"]-expected)<1e-9
    assert len(graph.members[at(graph,40,0)]) == 2

    # Formula-specific PCells: centerline rather than projected displacement.
    cases = [("WG_Taper",dict(length=17),17),
             ("WG_TaperExp",dict(length=18),18),
             ("WG_EdgeCoupler",dict(wg1_length=5,wg2_length=100,taper_length=20),125),
             ("WG_RectSpiral",dict(loops=2,inner_length=40,interval=5,radius=10),
              8*40+5*sum(i//2 for i in range(8))+8*math.pi*10/2),
             ("WG_SBendCos",dict(length=50,offset=10,num_points=128),None),
             ("WG_SBend",dict(radius=5),None),
             ("WG_BraggGrating",{},None),
             ("WG_StraightRib",dict(length=23),23)]
    for name, params, length in cases:
        cell=pcell(name,**params)
        result=rt.extractor.netlist(ly,cell)
        g=PathGraph(result)
        nodes=list(g.ports)
        route,_=g.paths_between(nodes[0],nodes[1])
        assert len(route)==1 and measurement(route[0])["complete"],name
        actual=measurement(route[0])["length_um"]
        if length is not None: assert abs(actual-length)<1e-9,(name,actual,length)
        p0,p1=(g.ports[n]["center"] for n in nodes)
        chord=math.hypot(p1["x"]-p0["x"],p1["y"]-p0["y"])
        assert actual+ly.dbu>=chord,(name,actual,chord)
        if name=="WG_SBendCos": assert 51 < actual < 52
        if name=="WG_SBend": assert 8.8 < actual < 9.0
    # MMI reference = body + tapers + both access sections, not just body length.
    # These default 90-degree cases have independently known snap straights.
    for name, count, expected_length in (("WG_MMI1x2",2,2.6+4+5.7+5*math.pi/2+.7+.55),
                                          ("WG_MMI2x2",4,16.+5.2+2*(5*math.pi/2+.4+.35))):
        cell=pcell(name)
        result=rt.extractor.netlist(ly,cell)
        entries=result["components"][0]["paths"]
        assert len(entries)==count
        assert all(p["kind"]=="component" and abs(p["length_um"]-expected_length)<1e-9 for p in entries)
        g=PathGraph(result);cid=next(iter(g.components))
        route,_=g.paths_between((cid,"1"),(cid,"2"))
        assert abs(measurement(route[0])["length_um"]-expected_length)<1e-9
        # S-bend access: compare to port displacements and analytic arc length.
        cell=pcell(name,use_sbend=True)
        params=cell.pcell_parameters_by_name()
        ports={p.name:p for p in read_ports(cell)}
        x,y=ports["2"].trans.disp.x,abs(ports["2"].trans.disp.y)
        r=params["radius"];x1=params["mmi_length"]/2+params["taper_length"]
        access=math.pi*r/2+(x-x1-math.sqrt(2)*r)+(math.sqrt(2)-1)*(y-params["separation"]-(2-math.sqrt(2))*r)
        expected_length=params["mmi_length"]+2*params["taper_length"]
        expected_length+=2*access if name=="WG_MMI2x2" else (-ports["1"].trans.disp.x-x1)+access
        result=rt.extractor.netlist(ly,cell)
        assert all(abs(p["length_um"]-expected_length)<.003 for p in result["components"][0]["paths"])
    dc=pcell("WG_DirectionalCoupler")
    entries=rt.extractor.netlist(ly,dc)["components"][0]["paths"]
    assert len(entries)==4 and all(28 < p["length_um"] < 29 for p in entries)
    for name,vertical in (("WG_Microring",0),("WG_Racetrack",10)):
        cell=pcell(name)
        entries=rt.extractor.netlist(ly,cell)["components"][0]["paths"]
        lengths={tuple(p["ports"]):p["length_um"] for p in entries}
        assert abs(lengths[("1","3")]-lengths[("1","2")]-(5+math.pi*5+vertical))<1e-9
        assert lengths[("1","2")]==lengths[("3","4")]
        PathGraph(rt.extractor.netlist(ly,cell))

    # A display trace belongs to the selected port pair, in local um. Check
    # both directions against the actual port positions, including placement.
    def check_traces(result):
        graph=PathGraph(result)
        count=0
        for node,edges in graph.edges.items():
            for other,edge in edges:
                points=trace_points(edge["trace"])
                p=graph.components[edge["component"]]["placement"]
                trans=pya.DCplxTrans(p["magnification"],p["angle_deg"],p["mirror"],p["x"],p["y"])
                for point,endpoint in ((points[0],node),(points[-1],other)):
                    actual=trans*pya.DPoint(*point);target=graph.ports[endpoint]["center"]
                    assert math.dist((actual.x,actual.y),(target["x"],target["y"])) < .004, (edge,actual,target)
                if edge["kind"]=="waveguide":
                    local_length=0.
                    for segment in edge["trace"]:
                        if "line" in segment:
                            local_length+=sum(math.dist(a,b) for a,b in zip(segment["line"],segment["line"][1:]))
                        else:
                            _,_,r,_,sweep=segment["arc"]
                            local_length+=r*abs(math.radians(sweep))
                    assert abs(local_length*p["magnification"]-edge["length_um"])<.004, edge
                count+=1
        assert count
        return graph

    for name in ("WG_MMI1x2","WG_MMI2x2","WG_DirectionalCoupler","WG_Microring","WG_Racetrack"):
        variants=[{},dict(use_sbend=True)] if "MMI" in name else [{}]
        for params in variants:
            cell=pcell(name,**params)
            check_traces(rt.extractor.netlist(ly,cell))
            transformed=ly.create_cell("TRACE_"+name)
            place(cell,37,59,37,2,parent=transformed,mirror=True)
            check_traces(rt.extractor.netlist(ly,transformed))
            # Compact analytic arcs remain comfortably within a GDS text record.
            for shape in cell.shapes(ly.layer(pya.LayerInfo(104,9))).each():
                if shape.is_text(): assert len(shape.text.string.encode("utf-8"))<16000
    # Waveguides carry their actual centerlines too: no polygon fallback and
    # no chord from port to port across a curved guide.
    waveguide_cells=[straight,bend]+[pcell(name,**params) for name,params,_ in cases]
    waveguide_cells.append(pcell("WG_SBendCos",length=40,offset=-12,num_points=256))
    route_specs=[([(5,7),(25,17)],5),
                 ([(0,0),(20,0),(20,20)],5),
                 ([(0,0),(20,0),(40,20),(60,20)],5),
                 ([(0,0),(3,0),(3,3)],5)]  # Existing manual-route radius reduction.
    for points,radius in route_specs:
        waveguide_cells.append(rt.router.create_cell(ly,pya.DPath([pya.DPoint(*p) for p in points],.5),
                                                     radius,rt.definition.process.waveguides[0]))
    for cell in waveguide_cells:
        check_traces(rt.extractor.netlist(ly,cell))
        transformed=ly.create_cell("TRACE_"+cell.name)
        place(cell,37,59,37,2,parent=transformed,mirror=True)
        check_traces(rt.extractor.netlist(ly,transformed))
    # The rounded corner never follows the unrounded editing vertex (20,0).
    rounded=check_traces(rt.extractor.netlist(ly,waveguide_cells[-3]))
    edge=next(iter(rounded.edges.values()))[0][1]
    assert min(math.dist(p,(20,0)) for p in trace_points(edge["trace"]))>2.

    # The through path stays on its own bus; drop uses the ring and one drop arm.
    ring=check_traces(rt.extractor.netlist(ly,pcell("WG_Microring")))
    cid=next(iter(ring.components))
    through=ring.paths_between((cid,"1"),(cid,"2"))[0][0][0]
    drop=ring.paths_between((cid,"1"),(cid,"3"))[0][0][0]
    assert max(y for x,y in trace_points(through["trace"])) < 0
    assert min(y for x,y in trace_points(drop["trace"])) < 0 < max(y for x,y in trace_points(drop["trace"]))

    shifted_bragg=pcell("WG_BraggGrating",layer=pya.LayerInfo(1,0))
    shifted=rt.extractor.netlist(ly,shifted_bragg)
    assert all(p["layer"]==dict(layer=1,datatype=0) for p in shifted["components"][0]["ports"])

    # Nested mirrored/magnified arrays use the placement scale exactly once.
    hierarchy=ly.create_cell("MEASURE_ARRAY")
    hierarchy.insert(pya.DCellInstArray(straight.cell_index(),pya.DTrans(),pya.DVector(40,0),pya.DVector(0,100),3,1))
    scaled=ly.create_cell("MEASURE_SCALED")
    place(hierarchy,100,200,37,2,parent=scaled,mirror=True)
    g=PathGraph(rt.extractor.netlist(ly,scaled))
    tr=pya.DCplxTrans(2,37,True,100,200)
    p0,p1=tr*pya.DPoint(),tr*pya.DPoint(120,0)
    route,_=g.paths_between(at(g,p0.x,p0.y),at(g,p1.x,p1.y))
    assert abs(measurement(route[0])["length_um"]-240)<1e-9

    # Branches have different known lengths; no silent shortest-path selection.
    branch=ly.create_cell("BRANCH_MEASUREMENT")
    splitter=pcell("WG_MMI1x2",use_sbend=True)
    core=pya.LayerInfo(0,0)
    ports={p.name:p for p in read_ports(splitter)}
    branch_start=ports["1"].trans.disp.x
    x,y=ports["3"].trans.disp.x,ports["3"].trans.disp.y
    spacing=2*x+100
    branch_end=spacing-branch_start
    place(splitter,parent=branch)
    place(splitter,spacing,0,180,parent=branch)
    guide=pcell("WG_Straight",length=100)
    place(guide,x,y,parent=branch)
    detour=rt.router.create_cell(ly,pya.DPath([pya.DPoint(px,py) for px,py in
        [(x,-y),(x+20,-y),(x+20,-y-20),(x+80,-y-20),(x+80,-y),(x+100,-y)]],ports["3"].width),5,rt.definition.process.waveguides[0])
    place(detour,parent=branch)
    # The snapped S access has 0.621 um at 45 degrees and 0.008 um horizontal.
    mmi_length=2.6+4+5.7+5*math.pi/2+math.sqrt(2)*.621+.008
    result=rt.extractor.netlist(ly,branch)
    g=PathGraph(result)
    routes, limited=g.paths_between(at(g,branch_start,0),at(g,branch_end,0))
    assert len(routes)==2 and not limited
    lengths=sorted(measurement(p)["length_um"] for p in routes)
    assert abs(lengths[0]-(100+2*mmi_length))<1e-9 and abs(lengths[1]-(100+10*math.pi+2*mmi_length))<1e-9,lengths
    assert all(measurement(p)["complete"] and len(measurement(p)["segments"])==3 for p in routes)
    assert g.paths_between(at(g,branch_start,0),at(g,branch_end,0),limit=1)[1]
    assert g.paths_between(at(g,branch_start,0),at(g,branch_end,0),budget=1)[1]
    # No chaining of transfers within the splitter (2->1->3).
    local=PathGraph(rt.extractor.netlist(ly,splitter))
    assert local.paths_between(at(local,x,y),at(local,x,-y))[0]==[]

    # Missing and malformed metadata never becomes a fabricated length.
    unknown=copy.deepcopy(rt.extractor.netlist(ly,straight))
    del unknown["components"][0]["paths"]
    ug=PathGraph(unknown); nodes=list(ug.ports)
    assert ug.paths_between(*nodes)[0] == [] and ug.undefined
    unknown["components"][0]["paths"]=[dict(ports=["1","2"],kind="waveguide",length_um=None)]
    ug=PathGraph(unknown)
    route,_=ug.paths_between(*nodes)
    assert not measurement(route[0])["complete"] and measurement(route[0])["length_um"] is None
    for length in (-1,float("nan"),True):
        bad=copy.deepcopy(unknown)
        bad["components"][0]["paths"]=[dict(ports=["1","2"],kind="waveguide",length_um=length)]
        try: PathGraph(bad)
        except ValueError: pass
        else: raise AssertionError("Invalid length accepted")
    for trace in ([],[{"line":[[0,0],[float("nan"),0]]}],
                  [{"arc":[0,0,-1,0,90]}],[{"line":[[0,0]]}],
                  [{"line":[[0,0],[1,0]],"arc":[0,0,1,0,90]}]):
        bad=copy.deepcopy(unknown)
        bad["components"][0]["paths"][0]["trace"]=trace
        try: PathGraph(bad)
        except ValueError: pass
        else: raise AssertionError("Invalid trace accepted")
    disconnected=ly.create_cell("DISCONNECTED_MEASURE")
    place(straight,parent=disconnected);place(tail,100,parent=disconnected)
    dg=PathGraph(rt.extractor.netlist(ly,disconnected))
    assert dg.paths_between(at(dg,0,0),at(dg,130,0))[0]==[]

    # Native clicks at a connected joint and both sides of a bend.
    view.add_missing_layers(); view.max_hier_levels=999
    view.zoom_box(pya.DBox(-10,-10,65,50))
    view.switch_mode(MODE)
    pya.QApplication.processEvents()
    canvas=view.widget().findChild("canvas")
    def click(x,y):
        pos=view.viewport_trans()*pya.DPoint(x,y)
        q=pya.QPointF(pos.x*canvas.width/view.viewport_width(),(view.viewport_height()-pos.y)*canvas.height/view.viewport_height())
        for kind in (pya.QEvent.MouseMove,pya.QEvent.MouseButtonPress,pya.QEvent.MouseButtonRelease):
            button=pya.Qt.NoButton if kind==pya.QEvent.MouseMove else pya.Qt.LeftButton
            buttons=pya.Qt.LeftButton if kind==pya.QEvent.MouseButtonPress else pya.Qt.NoButton
            pya.QApplication.sendEvent(canvas,pya.QMouseEvent(kind,q,button,buttons,pya.Qt.NoModifier))
        pya.QApplication.processEvents()
    before=ly.cells()
    click(0,0);click(45,35)
    tool=pwb._measurement_ui.active_tool()
    assert tool is not None and len(tool.paths)==1, pwb._measurement_ui.status.text
    assert pwb._measurement_ui.total.text == "77.9 µm"
    assert tool.path_markers and ly.cells()==before
    mw.grab().save(str(output/"path-length.png"))
    click(40,0);click(45,35)
    assert pwb._measurement_ui.total.text == "37.9 µm"
    # Switching cells clears stale endpoints and lets the user choose a branch.
    cv.cell=branch;view.zoom_box(pya.DBox(branch_start-10,-35,branch_end+10,20))
    view.switch_mode(MODE)
    pya.QApplication.processEvents()
    click(branch_start,0);click(branch_end,0)
    assert len(tool.paths)==2 and pwb._measurement_ui.selector.currentIndex==0, (len(tool.paths), pwb._measurement_ui.selector.currentIndex, tool.active, view.mode_name(), pwb._measurement_ui.status.text)
    assert pwb._measurement_ui.details.rowCount==0 and not tool.port_markers
    short_index=1+next(i for i,path in enumerate(tool.paths) if abs(measurement(path)["length_um"]-lengths[0])<1e-9)
    long_index=3-short_index
    pwb._measurement_ui.selector.setCurrentIndex(short_index)
    assert pwb._measurement_ui.total.text=="142.1 µm",pwb._measurement_ui.total.text
    assert pwb._measurement_ui.details.rowCount==3
    assert pwb._measurement_ui.details.item(0,0).text=="WG_MMI1x2"
    assert pwb._measurement_ui.details.item(0,2).text=="21.0"
    assert pwb._measurement_ui.details.item(1,2).text=="100.0"
    assert pwb._measurement_ui.details.item(2,2).text=="21.0"
    assert not pwb._measurement_ui.status.text
    # Two endpoint boxes and three centerlines, with the same display style.
    # Neither MMI trace enters the unused arm.
    assert len(tool.path_markers)==5 and not tool.port_markers
    def check_selected_arm(index,sign):
        for edge in tool.paths[index-1]:
            if "trace" not in edge: continue
            p=tool.graph.components[edge["component"]]["placement"]
            trans=pya.DCplxTrans(p["magnification"],p["angle_deg"],p["mirror"],p["x"],p["y"])
            ys=[(trans*pya.DPoint(*point)).y for point in trace_points(edge["trace"])]
            assert min(sign*y for y in ys)>-.001
            assert max(sign*y for y in ys)>3.9
    check_selected_arm(short_index,1)
    pwb._measurement_ui.selector.setCurrentIndex(long_index)
    assert pwb._measurement_ui.total.text=="173.5 µm"
    check_selected_arm(long_index,-1)
    mw.grab().save(str(output/"path-length-branch-lower.png"))
    pwb._measurement_ui.selector.setCurrentIndex(short_index)
    mw.grab().save(str(output/"path-length-branch.png"))
    # Zoom must not reintroduce the unselected port boxes.
    view.zoom_box(pya.DBox(branch_start-12,-37,branch_end+12,22))
    pya.QApplication.processEvents()
    assert not tool.port_markers
    tool.reset()
    assert tool.port_markers and not tool.path_markers
    pwb._measurement_ui.panel.hide();pya.QApplication.processEvents()
    assert view.mode_name()=="select" and not tool.path_markers and not tool.port_markers

    # A later invalid edit must clear the old result instead of leaving a
    # selectable, apparently valid measurement from the previous extraction.
    view.switch_mode(MODE)
    click(branch_start,0);click(branch_end,0)
    pwb._measurement_ui.selector.setCurrentIndex(1)
    invalid=branch.shapes(core).insert(pya.DBox(30,30,31,31))
    click(branch_start,0)
    assert not tool.paths and pwb._measurement_ui.details.rowCount==0 and pwb._measurement_ui.total.text=="—"
    assert pwb._measurement_ui.selector.count==0 and not tool.path_markers
    invalid.delete()
    view.switch_mode("select")

    # A wide guide makes a centerline visually distinct from its two edges.
    wide_top=ly.create_cell("CENTERLINE_DISPLAY")
    wide=rt.router.create_cell(ly,pya.DPath([pya.DPoint(*p) for p in
        [(0,0),(30,0),(30,30),(70,30),(80,40)]],4),10,rt.definition.process.waveguides[0])
    place(wide,parent=wide_top)
    cv.cell=wide_top;view.zoom_box(pya.DBox(-10,-15,90,55));view.switch_mode(MODE)
    pya.QApplication.processEvents()
    click(0,0);click(80,40)
    assert len(tool.paths)==1 and len(tool.path_markers)==3
    assert not pwb._measurement_ui.status.text
    mw.grab().save(str(output/"path-length-centerline.png"))
    view.switch_mode("select")

    # Normal save/reload retains local path definitions, including on static
    # cells, without the ruler making any layout annotations.
    for suffix in ("gds","oas"):
        filename=output/("path-length."+suffix)
        pwb.runtime.prepare_save(ly);ly.write(str(filename))
        restored=pya.Layout();restored.read(str(filename))
        rg=PathGraph(rt.extractor.netlist(restored,restored.cell("BRANCH_MEASUREMENT")))
        loaded,_=rg.paths_between(at(rg,branch_start,0),at(rg,branch_end,0))
        assert sorted(measurement(p)["length_um"] for p in loaded)==lengths
        for cell in waveguide_cells:
            check_traces(rt.extractor.netlist(restored,restored.cell(cell.name)))
    pwb.install()
    assert list(mw.menu().items("@toolbar")).count("@toolbar.photonic_workbench_measure")==1
    assert mw.menu().action("@toolbar.photonic_workbench_measure").title.strip() == "Length"
    return dict(status="passed",physical_length_um=expected,branched_lengths_um=lengths,component_reference_um=mmi_length,
                native_clicks=True,coincident_joint=True,hierarchy_array_scale=True,selected_port_pair_highlight=True,waveguide_centerlines=True,
                waveguide_trace_cells=[cell.name for cell in waveguide_cells],
                missing_length_explicit=True,malformed_rejected=True,save_reload=["gds","oas"],read_only=True)
