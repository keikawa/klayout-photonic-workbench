# SPDX-License-Identifier: MPL-2.0
"""Compact display traces: local-um lines and circular arcs, separate from length."""
import math


def line(*points):
    return {"line": [list(point) for point in points]}


def arc(center, radius, start_deg, sweep_deg):
    return {"arc": [*center, radius, start_deg, sweep_deg]}


def reflected(trace, sx=1, sy=1, scale=1):
    """Reflect a PCell construction trace and/or convert its drawing units."""
    result = []
    for segment in trace:
        if "line" in segment:
            result.append(line(*[(x*sx*scale, y*sy*scale) for x,y in segment["line"]]))
        else:
            x,y,r,start,sweep = segment["arc"]
            a = math.radians(start)
            start = math.degrees(math.atan2(sy*math.sin(a), sx*math.cos(a)))
            result.append(arc((x*sx*scale,y*sy*scale), r*scale, start, sweep*sx*sy))
    return result


def reversed_trace(trace):
    result = []
    for segment in reversed(trace):
        if "line" in segment:
            result.append(line(*reversed(segment["line"])))
        else:
            x,y,r,start,sweep = segment["arc"]
            result.append(arc((x,y),r,start+sweep,-sweep))
    return result


def validate_trace(trace):
    if not isinstance(trace, list) or not trace:
        raise ValueError("Empty path trace")
    for segment in trace:
        if not isinstance(segment, dict):
            raise ValueError("Invalid path trace segment")
        if set(segment) == {"line"}:
            points = segment["line"]
            if (not isinstance(points, list) or len(points) < 2
                    or any(not isinstance(p, list) or len(p) != 2 for p in points)):
                raise ValueError("Invalid path trace line")
            values = [v for p in points for v in p]
        elif set(segment) == {"arc"}:
            values = segment["arc"]
            if not isinstance(values, list) or len(values) != 5:
                raise ValueError("Invalid path trace arc")
        else:
            raise ValueError("Unknown path trace segment")
        if any(isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) for v in values):
            raise ValueError("Non-finite path trace coordinates")
        if "arc" in segment and (values[2] <= 0 or abs(values[4]) > 360):
            raise ValueError("Invalid path trace radius or sweep")


def trace_points(trace, tolerance=.01):
    """Tessellate only for display, to a bounded chord error in local um."""
    validate_trace(trace)
    result = []
    for segment in trace:
        if "line" in segment:
            points = segment["line"]
        else:
            x,y,r,start,sweep = segment["arc"]
            angle = math.radians(sweep)
            step = 2 * math.acos(max(-1., min(1., 1 - max(tolerance,1e-9)/r)))
            count = min(4096, max(1, math.ceil(abs(angle)/max(step,1e-6))))
            points = [(x+r*math.cos(math.radians(start)+angle*i/count),
                       y+r*math.sin(math.radians(start)+angle*i/count)) for i in range(count+1)]
        for point in points:
            if not result or math.dist(result[-1],point)>1e-10:
                result.append(tuple(point))
    return result
