# SPDX-License-Identifier: MPL-2.0
"""Shared geometric checks for drawing, following and shoving waveguides."""
from dataclasses import dataclass
import math
import pya
from .route_planner import SearchBudget, Route, circular_routes, _manhattan_route


@dataclass(frozen=True)
class RoundedBend:
    vertex: int
    angle: float
    radius: float
    start: pya.DPoint
    end: pya.DPoint
    center: pya.DPoint
    direction: float
    start_angle: float
    end_angle: float


def rounded_bends(points, radius, *, allow_radius_reduction=False):
    """One rounded-Path construction for generated geometry and its checks.

    Manual guide PCells retain their historical local radius reduction. Routes
    created or repaired automatically must fit the requested radius instead.
    """
    pts = [p if isinstance(p, pya.DPoint) else pya.DPoint(*p) for p in points]
    if len(pts) < 2 or (radius <= 0 and not allow_radius_reduction):
        raise ValueError('A route needs two points and a positive radius.')
    vectors = [(b.x-a.x, b.y-a.y) for a, b in zip(pts, pts[1:])]
    lengths = [math.hypot(dx, dy) for dx, dy in vectors]
    if not allow_radius_reduction and min(lengths) < 1e-8:
        raise ValueError('The route contains a zero-length segment.')
    turns, distances, scales = {}, [0.] * len(pts), [1.] * len(pts)
    for i in range(1, len(pts)-1):
        if min(lengths[i-1:i+1]) < 1e-5:
            continue
        u1x, u1y = (v/lengths[i-1] for v in vectors[i-1])
        u2x, u2y = (v/lengths[i] for v in vectors[i])
        theta = math.acos(max(-1., min(1., u1x*u2x+u1y*u2y)))
        if not allow_radius_reduction and theta > math.pi-1e-6:
            raise ValueError('The route doubles back at a vertex.')
        if theta < 1e-4:
            continue
        distances[i] = radius * math.tan(theta/2)
        turns[i] = (theta, u1x, u1y, u2x, u2y)
    for i, length in enumerate(lengths):
        required = distances[i] + distances[i+1]
        if required > length and required > 0:
            if not allow_radius_reduction and length + 1e-7 < required:
                raise ValueError('This edit cannot preserve the bend radius.')
            if allow_radius_reduction:
                scale = length/required
                scales[i] = min(scales[i], scale)
                scales[i+1] = min(scales[i+1], scale)
    bends, length = [], sum(lengths)
    for i, (theta, u1x, u1y, u2x, u2y) in turns.items():
        d = distances[i] * scales[i]
        effective_radius = d/math.tan(theta/2)
        start = pya.DPoint(pts[i].x-d*u1x, pts[i].y-d*u1y)
        end = pya.DPoint(pts[i].x+d*u2x, pts[i].y+d*u2y)
        direction = 1. if u1x*u2y-u1y*u2x > 0 else -1.
        center = pya.DPoint(start.x+(-u1y*direction)*effective_radius,
                            start.y+(u1x*direction)*effective_radius)
        a = math.atan2(start.y-center.y, start.x-center.x)
        b = math.atan2(end.y-center.y, end.x-center.x)
        if direction > 0 and b < a:
            b += 2*math.pi
        if direction < 0 and b > a:
            b -= 2*math.pi
        bends.append(RoundedBend(i, theta, effective_radius, start, end, center, direction, a, b))
        length = length-2*d+effective_radius*abs(b-a)
    return bends, length


def centerline(points, radius, tolerance=.002):
    """Sample the same rounded guide used by the PCell, without radius reduction."""
    points = list(points)
    bends, length = rounded_bends(points, radius)
    result = [tuple(points[0])]
    def append(p):
        if math.dist(result[-1],p) > 1e-8:
            result.append(p)
    for bend in bends:
        append((bend.start.x, bend.start.y))
        sweep = bend.end_angle-bend.start_angle
        cx, cy, r = bend.center.x, bend.center.y, bend.radius
        step = 2*math.acos(max(-1., 1-min(tolerance/r, 1.)))
        count = max(2, math.ceil(abs(sweep)/step))
        for k in range(1, count+1):
            angle = bend.start_angle+sweep*k/count
            append((cx+r*math.cos(angle), cy+r*math.sin(angle)))
    append(tuple(points[-1]))
    return result, length


def simple_line(points, width=0.):
    # Only non-adjacent segments; a shared vertex is the intended continuation.
    def cross(a,b,c): return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    distances=[0.]
    for a,b in zip(points,points[1:]): distances.append(distances[-1]+math.dist(a,b))
    def point_distance(p,a,b):
        dx,dy=b[0]-a[0],b[1]-a[1]
        t=max(0.,min(1.,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy)))
        return math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)
    # Sweep segment bounding boxes instead of comparing every sampled pair.
    segments=[(min(a[0],b[0]),max(a[0],b[0]),min(a[1],b[1]),max(a[1],b[1]),i,a,b)
              for i,(a,b) in enumerate(zip(points,points[1:]))]
    active=[]; margin=max(width,1e-8)
    for current in sorted(segments):
        x0,x1,y0,y1,j,c,d=current
        active=[s for s in active if s[1]+margin>=x0]
        for _,_,v0,v1,i,a,b in active:
            if abs(i-j)<=1 or v1+margin<y0 or y1+margin<v0: continue
            lo,hi=sorted((i,j))
            if width and distances[hi]-distances[lo+1]>2*width:
                if min(point_distance(a,c,d),point_distance(b,c,d),point_distance(c,a,b),point_distance(d,a,b))<width:
                    return False
            if max(a[0],b[0])+1e-8<min(c[0],d[0]) or max(c[0],d[0])+1e-8<min(a[0],b[0]): continue
            if max(a[1],b[1])+1e-8<min(c[1],d[1]) or max(c[1],d[1])+1e-8<min(a[1],b[1]): continue
            if cross(a,b,c)*cross(a,b,d)<=1e-14 and cross(c,d,a)*cross(c,d,b)<=1e-14: return False
        active.append(current)
    return True


def region(points, width, dbu):
    return pya.Region(pya.DPath([pya.DPoint(*p) for p in points], width).to_itype(dbu).polygon())


def occupied(top, layer, ignored=()):
    layout=top.layout(); index=layout.find_layer(pya.LayerInfo(*layer))
    result=pya.Region()
    if index is None: return result
    if not ignored: return pya.Region(top.begin_shapes_rec(index)).merged()
    result.insert(top.shapes(index))
    for inst in top.each_inst():
        if any(inst==other for other in ignored): continue
        shapes=pya.Region(inst.cell.begin_shapes_rec(index))
        for trans in inst.cell_inst.each_cplx_trans():
            result += shapes.transformed(trans)
    return result.merged()


class RoutingScene:
    def __init__(self, obstacles, dbu, width, radius, ends, gap=0.):
        if not math.isfinite(gap) or gap < 0:
            raise ValueError('Clearance must be finite and non-negative.')
        if radius <= width/2:
            raise ValueError('Radius must exceed half the waveguide width.')
        self.dbu,self.width,self.radius,self.gap=dbu,width,radius,gap
        self.obstacles=obstacles
        self.ends=ends
        # A port cap may touch its component. Only a port-width landing area
        # at that cap is exempted, never the whole endpoint component.
        self.caps=pya.Region()
        for point,angle in ends:
            box=pya.DBox(-width/2-gap-3*dbu,-width/2-gap-3*dbu,width/2+gap+3*dbu,width/2+gap+3*dbu)
            self.caps.insert((pya.DCplxTrans(1,angle,False,*point)*pya.DPolygon(box)).to_itype(dbu))
        self.blocked=(obstacles.sized(max(1,math.ceil(gap/dbu))) - self.caps).merged()
        # Exact polygon pieces: avoid testing a whole connected circuit for
        # every short graph edge. The original region remains the final check.
        tiles = self.blocked.dup()
        tiles.break_(64, 4)
        self._tiles = [(p.bbox(), p) for p in tiles.each()]
        self._cache={}

    def clear(self, route, full=False):
        key=(route.points,full)
        if key in self._cache: return self._cache[key]
        try:
            obstacles = self.blocked
            if not full:
                xs,ys=zip(*route.points); pad=self.width/2+2*self.dbu
                box=pya.DBox(min(xs)-pad,min(ys)-pad,max(xs)+pad,max(ys)+pad).to_itype(self.dbu)
                nearby = [p for bounds, p in self._tiles if box.touches(bounds)]
                if not nearby:
                    self._cache[key]=True
                    return True
                obstacles = pya.Region(nearby)
            pts,_=centerline(route.points,self.radius,max(self.dbu,.002))
            aligned=True
            if full:
                ends=self.ends if math.dist(pts[0],self.ends[0][0])<1e-6 else self.ends[::-1]
                for (expected,angle),p,q in ((ends[0],pts[0],route.points[1]),(ends[1],pts[-1],route.points[-2])):
                    actual=math.degrees(math.atan2(q[1]-p[1],q[0]-p[0]))
                    aligned &= math.dist(expected,p)<1e-6 and abs((actual-angle+180)%360-180)<1e-6
            ok=aligned and (not full or simple_line(pts,max(0.,self.width+self.gap-2*self.dbu))) and (region(pts,self.width+4*self.dbu,self.dbu)&obstacles).is_empty()
        except ValueError: ok=False
        self._cache[key]=ok
        return ok

    def anchors(self, start, end):
        # Include nearby obstacle corners; distant chip contents need not
        # multiply the graph. Search is deliberately bounded and may fail.
        reach=math.dist(start,end)+8*self.radius
        area=pya.DBox(min(start[0],end[0])-reach,min(start[1],end[1])-reach,
                      max(start[0],end[0])+reach,max(start[1],end[1])+reach).to_itype(self.dbu)
        boxes=sorted((p.bbox() for p in self.blocked.interacting(pya.Region(area)).each()),
                     key=lambda b:b.area(),reverse=True)[:12]
        pad=self.width/2+4*self.dbu
        return tuple(p for b in boxes for p in ((b.left*self.dbu-pad,b.bottom*self.dbu-pad),
                                                (b.right*self.dbu+pad,b.top*self.dbu+pad)))

    def plan(self, start,a,end,b,mode='shortest', preferred=None, *, budget=None):
        budget = budget or SearchBudget()
        def clear(route, full=False):
            budget.check()
            result = self.clear(route, full)
            budget.check()
            return result

        if not all(math.isfinite(v) for v in (*start,*end,a,b,self.radius,self.width)) or math.dist(start,end)<1e-8:
            raise ValueError('Distinct finite endpoints and a finite radius/width are required.')
        # A translated endpoint can skew the middle of an otherwise orthogonal
        # guide. In Manhattan mode reuse only axis-aligned guides; regenerate
        # local S bends / arbitrary-angle launches through the mode's planner.
        orthogonal = preferred is not None and all(
            abs(p[0]-q[0]) < 1e-8 or abs(p[1]-q[1]) < 1e-8
            for p,q in zip(preferred.points,preferred.points[1:]))
        if preferred is not None and mode == 'manhattan' and orthogonal and clear(preferred,True):
            return preferred
        # Canonical ordering makes reversed clicks choose the same side.
        reverse=(*start,a%360)>(*end,b%360)
        if reverse: start,a,end,b=end,b,start,a
        candidates=[]
        if mode=='manhattan':
            try:
                r=_manhattan_route(start,a%360,end,b%360,self.radius,budget=budget)
                if clear(r,True): candidates.append(r)
                elif not self.blocked.is_empty():
                    r=_manhattan_route(start,a%360,end,b%360,self.radius,clear,budget=budget)
                    if clear(r,True): candidates.append(r)
            except ValueError: pass
            if candidates: result=candidates[0]
            else: result=None
        else: result=None
        if result is None and mode == 'shortest':
            # Families are ordered by length: later candidates cannot improve
            # the first legal route, and often contain costly loops.
            result=next((r for r in circular_routes(start,a,end,b,self.radius) if clear(r,True)),None)
        # Shortest must compare a repaired guide with newly planned geometry.
        # Keep a legal detour only if it is no longer (within one DBU); this
        # also avoids flipping equal-length routes around an obstacle.
        retained = None
        if mode == 'shortest' and preferred is not None:
            if (result is None or preferred.length <= result.length+self.dbu) and clear(preferred,True):
                retained = preferred
        if result is None:
            try:
                result=_manhattan_route(start,a%360,end,b%360,self.radius,clear,self.anchors(start,end),budget=budget)
            except ValueError:
                if retained is not None: return retained
                raise ValueError('No clear route found at this radius. Move a component or draw a manual guide path.') from None
            if not clear(result,True):
                if retained is not None: return retained
                raise ValueError('No non-crossing route found at this radius.')
        if retained is not None and retained.length <= result.length+self.dbu:
            return retained
        return Route(tuple(reversed(result.points)),result.length) if reverse else result
