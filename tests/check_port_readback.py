# SPDX-License-Identifier: MPL-2.0
"""Read saved ports in a fresh native KLayout with no PDK registered.

Run with -z -e -r this_file -rd report_path=<check report.json>.
"""
import json
import os
from pathlib import Path
import sys
import traceback
import pya

repo = Path(__file__).resolve().parents[1]
package = Path(os.environ.get("PWB_EXPECT_PACKAGE", repo / "package"))
sys.path.insert(0, str(package / "python"))
from photonic_workbench.ports import read_ports

path = Path(report_path)
report = json.loads(path.read_text(encoding="utf-8"))
assert "GeneralPhotonics_PCells" not in pya.Library.library_names()
result = dict(status="passed", libraries=list(pya.Library.library_names()), files={})
try:
    for filename, expected in report["port_persistence"]["files"].items():
        layout = pya.Layout()
        layout.read(str(path.parent / filename))
        count = 0
        for cell in layout.each_cell():
            assert not cell.is_library_cell()
            actual = sorted([dict(name=p.name, center=[p.trans.disp.x,p.trans.disp.y],
                width=p.width, orientation=p.trans.angle % 360,
                layer=[p.layer.layer,p.layer.datatype], port_type=p.port_type,
                mirror=p.trans.is_mirror()) for p in read_ports(cell)], key=lambda p:p["name"])
            wanted = expected[cell.name]
            assert len(actual) == len(wanted), (filename,cell.name,actual,wanted)
            for a,b in zip(actual,wanted):
                for key in ("name","layer","port_type","mirror"):
                    assert a[key] == b[key], (filename,cell.name,key,a,b)
                for key in ("width","orientation"):
                    assert abs(a[key]-b[key]) < 1e-8, (filename,cell.name,key,a,b)
                assert all(abs(x-y) < 1e-8 for x,y in zip(a["center"],b["center"])), (filename,cell.name,a,b)
            count += len(actual)
        result["files"][filename] = dict(status="passed", ports=count)
    if "path_length" in report:
        from photonic_workbench.pdk import load_pdk
        from photonic_workbench.extractor import Extractor
        from photonic_workbench.path_length import PathGraph, measurement
        from photonic_workbench.path_traces import trace_points
        definition=load_pdk(package / "tech/GeneralPhotonics/pdk.json")
        extractor=Extractor(definition.process, lambda: None)
        result["path_length"]={}
        for suffix in ("gds","oas"):
            layout=pya.Layout()
            layout.read(str(path.parent / ("path-length."+suffix)))
            assert all(not c.is_library_cell() for c in layout.each_cell())
            graph=PathGraph(extractor.netlist(layout,layout.cell("BRANCH_MEASUREMENT")))
            start=next(n for n,p in graph.ports.items() if p["center"]["x"]==min(q["center"]["x"] for q in graph.ports.values()))
            end=next(n for n,p in graph.ports.items() if p["center"]["x"]==max(q["center"]["x"] for q in graph.ports.values()))
            paths,limited=graph.paths_between(start,end)
            lengths=sorted(measurement(p)["length_um"] for p in paths)
            assert not limited and lengths==report["path_length"]["branched_lengths_um"]
            for route in paths:
                assert len(route)==3
                for edge in route:
                    points=trace_points(edge["trace"])
                    p=graph.components[edge["component"]]["placement"]
                    trans=pya.DCplxTrans(p["magnification"],p["angle_deg"],p["mirror"],p["x"],p["y"])
                    for point,name in ((points[0],edge["ports"][0]),(points[-1],edge["ports"][1])):
                        actual=trans*pya.DPoint(*point)
                        port=graph.ports[graph.nodes[(edge["component"],name)]]["center"]
                        assert abs(actual.x-port["x"])<.004 and abs(actual.y-port["y"])<.004
            for cell_name in report["path_length"]["waveguide_trace_cells"]:
                saved=PathGraph(extractor.netlist(layout,layout.cell(cell_name)))
                for edges in saved.edges.values():
                    for _,edge in edges:
                        assert len(trace_points(edge["trace"]))>=2
            result["path_length"][suffix]=lengths
    if "crossing" in report:
        import math
        result["crossing"]={}
        for suffix in ("gds","oas"):
            layout=pya.Layout();layout.read(str(path.parent/("crossing."+suffix)))
            graph=PathGraph(extractor.netlist(layout,layout.cell("CROSS_MEASUREMENT")))
            def outer(xsign,ysign):
                return max(graph.ports, key=lambda n:
                           graph.ports[n]["center"]["x"]*xsign+graph.ports[n]["center"]["y"]*ysign)
            for a,b in (((-1,0),(1,0)),((0,-1),(0,1))):
                routes,_=graph.paths_between(outer(*a),outer(*b))
                assert len(routes)==1
                assert abs(measurement(routes[0])["length_um"]-report["crossing"]["length_um"])<1e-9
                assert all(trace_points(e["trace"]) for e in routes[0])
            assert not graph.paths_between(outer(-1,0),outer(0,-1))[0]
            result["crossing"][suffix]="passed"
except Exception:
    result.update(status="failed", error=traceback.format_exc())
path.with_name("native-port-readback.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
assert result["status"] == "passed", result.get("error")
