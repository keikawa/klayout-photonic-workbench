# SPDX-License-Identifier: MPL-2.0
"""Optional interoperability check: run in an environment with KFactory installed.

Usage: python tests/check_external_ports.py <native report.json>
Do not add Workbench to this interpreter's import path.
"""
import json
from pathlib import Path
import sys
import traceback
import kfactory as kf

path = Path(sys.argv[1])
report = json.loads(path.read_text(encoding="utf-8"))
assert report["status"] == "passed"
result = dict(status="passed", kfactory=kf.__version__, klayout=kf.kdb.__version__, files={})
for name, expected in report["port_persistence"]["files"].items():
    raw = kf.kdb.Layout()
    raw.read(str(path.parent / name))
    odd_widths = [m.value["width"] for m in raw.each_meta_info()
                  if m.name.startswith("kfactory:cross_section:") and m.value["width"] % 2]
    try:
        kcl = kf.KCLayout("CHECK_" + name.replace(".", "_").replace("-", "_"))
        kcl.read(path.parent / name, test_merge=False)
        port_count = 0
        for cell in kcl.layout.each_cell():
            actual = []
            for p in kcl[cell.cell_index()].ports:
                d = p.to_dtype()
                actual.append(dict(name=p.name, center=[d.x,d.y], width=d.width,
                    orientation=d.orientation, layer=[p.layer_info.layer,p.layer_info.datatype],
                    port_type=p.port_type, mirror=d.mirror))
            actual.sort(key=lambda p:p["name"])
            wanted = expected[cell.name]
            assert len(actual) == len(wanted), (cell.name, actual, wanted)
            for a,b in zip(actual,wanted):
                for key in ("name","layer","port_type","mirror"):
                    assert a[key] == b[key], (cell.name,key,a,b)
                for key in ("width","orientation"):
                    assert abs(a[key]-b[key]) < 1e-8, (cell.name,key,a,b)
                assert all(abs(x-y) < 1e-8 for x,y in zip(a["center"],b["center"])), (cell.name,a,b)
            port_count += len(actual)
        result["files"][name] = dict(status="passed", ports=port_count)
    except Exception as error:
        if odd_widths and "multiple of 2 dbu" in str(error):
            result["files"][name] = dict(status="unsupported", odd_widths_dbu=odd_widths,
                reason="KFactory 3.5 symmetric cross sections require an even DBU width")
        else:
            result["status"] = "failed"
            result["files"][name] = dict(status="failed", error=traceback.format_exc())
if result["status"] != "failed" and any(x["status"] == "unsupported" for x in result["files"].values()):
    result["status"] = "passed_with_limitations"
target = path.with_name("external-ports.json")
target.write_text(json.dumps(result, indent=2), encoding="utf-8")
print(json.dumps(result, indent=2))
assert result["status"] != "failed", str(target)
