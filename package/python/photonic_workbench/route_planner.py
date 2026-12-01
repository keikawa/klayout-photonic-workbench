# SPDX-License-Identifier: MPL-2.0
"""Circular-arc routes with fixed radius and continuous endpoint tangents."""
from dataclasses import dataclass
from functools import lru_cache
import heapq
import math
import time

TAU = 2 * math.pi


class SearchBudget:
    """One deadline shared by all attempts at a connection or follow/shove edit."""
    def __init__(self, seconds=2.0):
        self.deadline = time.monotonic() + seconds

    def check(self):
        if time.monotonic() >= self.deadline:
            # RuntimeError deliberately bypasses the no-path ValueError fallback.
            raise RuntimeError('Route search stopped: time limit reached. Use a manual guide.')


@dataclass(frozen=True)
class Route:
    points: tuple  # tangent intersections for the existing rounded-Path PCell
    length: float


def _wrap(angle):
    angle %= TAU
    return 0. if min(angle, TAU - angle) < 1e-10 else angle


def _center(point, heading, turn, radius):
    return (point[0] - turn * radius * math.sin(heading),
            point[1] + turn * radius * math.cos(heading))


def _guide(start, heading, end, radius, segments):
    """Encode arcs as tangent intersections, not sampled/rounded curve points."""
    x, y = start
    points = [tuple(start)]
    length = 0.
    for turn, amount in segments:
        if not turn:
            x += amount * math.cos(heading)
            y += amount * math.sin(heading)
            length += amount
            continue
        if amount < 1e-10:
            continue
        count = max(1, math.ceil(amount / (math.pi / 2)))
        delta = amount / count
        for _ in range(count):
            setback = radius * math.tan(delta / 2)
            points.append((x + setback * math.cos(heading), y + setback * math.sin(heading)))
            following = heading + turn * delta
            x += radius / turn * (math.sin(following) - math.sin(heading))
            y += radius / turn * (math.cos(heading) - math.cos(following))
            heading = following
        length += radius * amount
    if math.dist((x, y), end) > max(1e-7, radius * 1e-8):
        raise ArithmeticError('Route construction did not reach its endpoint.')
    points.append(tuple(end))
    return Route(tuple(points), length)


def circular_routes(start, start_angle, end, end_angle, radius):
    """Shortest of the circular arc/straight and three-arc families.

    Inputs are um and degrees. Both endpoint angles point out of the component.
    CSC uses the forward common tangent of the endpoint circles. CCC uses the
    intersections of circles with radius 2R to join three tangent arcs. Both
    turning senses are considered; no cardinal-angle or small-offset cutoff.
    This is a curvature-constrained connection, without obstacle avoidance.
    """
    a = math.radians(start_angle)
    b = math.radians(end_angle + 180)
    candidates = []
    for first in (-1, 1):
        c0 = _center(start, a, first, radius)
        for last in (-1, 1):
            c1 = _center(end, b, last, radius)
            dx, dy = c1[0] - c0[0], c1[1] - c0[1]
            distance = math.hypot(dx, dy)
            offset = (last - first) * radius
            if distance + 1e-10 < abs(offset):
                continue
            if distance < 1e-10:
                tangent = a
                straight = 0.
            else:
                tangent = math.atan2(dy, dx) - math.asin(max(-1., min(1., offset / distance)))
                straight = math.sqrt(max(0., distance * distance - offset * offset))
            segments = [(first, _wrap(first * (tangent - a))),
                        (0, straight), (last, _wrap(last * (b - tangent)))]
            candidates.append(_guide(start, a, end, radius, segments))
        c1 = _center(end, b, first, radius)
        dx, dy = c1[0] - c0[0], c1[1] - c0[1]
        distance = math.hypot(dx, dy)
        if not 1e-10 < distance <= 4 * radius:
            continue
        height = math.sqrt(max(0., 4 * radius * radius - distance * distance / 4))
        for side in (-1, 1):
            mid = ((c0[0] + c1[0]) / 2 - side * height * dy / distance,
                   (c0[1] + c1[1]) / 2 + side * height * dx / distance)
            t0 = math.atan2(mid[1] - c0[1], mid[0] - c0[0]) + first * math.pi / 2
            t1 = math.atan2(c1[1] - mid[1], c1[0] - mid[0]) - first * math.pi / 2
            segments = [(first, _wrap(first * (t0 - a))),
                        (-first, _wrap(-first * (t1 - t0))),
                        (first, _wrap(first * (b - t1)))]
            candidates.append(_guide(start, a, end, radius, segments))
    if not candidates:
        raise ValueError('No circular-arc connection was found.')
    return sorted(candidates, key=lambda route: (route.length, len(route.points)))


ROUTE_MODES = ('manhattan', 'shortest')
_AXES = ((1, 0), (0, 1), (-1, 0), (0, -1))


def plan_route(start, start_angle, end, end_angle, radius, *, mode='shortest'):
    """Plan with stable endpoint ordering; both angles point out of components.

    Manhattan prioritizes few axis-aligned bends, then length, then balanced
    placement. Local S bends and short endpoint transitions may be oblique.
    Shortest minimizes circular-arc/straight length without axis preference.
    Neither mode performs obstacle avoidance.
    """
    values = (*start, *end, start_angle, end_angle, radius)
    if not all(math.isfinite(v) for v in values) or radius <= 0:
        raise ValueError('Coordinates and positive radius must be finite.')
    if mode not in ROUTE_MODES:
        raise ValueError('Unknown routing mode: ' + str(mode))
    if math.dist(start, end) < 1e-8:
        raise ValueError('These ports are already at the same position.')
    start, end = tuple(start), tuple(end)
    start_angle, end_angle = start_angle % 360, end_angle % 360
    reverse = (*start, start_angle) > (*end, end_angle)
    if reverse:
        start, start_angle, end, end_angle = end, end_angle, start, start_angle
    route = _plan_ordered(start, start_angle, end, end_angle, radius, mode)
    return Route(tuple(reversed(route.points)), route.length) if reverse else route


@lru_cache(maxsize=128)
def _plan_ordered(start, a, end, b, radius, mode):
    # Hovering over the same port must not repeat a graph search at mouse rate.
    if mode == 'shortest':
        return circular_routes(start, a, end, b, radius)[0]
    return _manhattan_route(start, a, end, b, radius)


def _local_sbend(start, a, end, b, radius):
    if abs((a - b) % 360 - 180) > 1e-8 or abs(a / 90 - round(a / 90)) > 1e-8:
        return None
    heading = math.radians(a)
    dx, dy = end[0] - start[0], end[1] - start[1]
    x = dx * math.cos(heading) + dy * math.sin(heading)
    y = -dx * math.sin(heading) + dy * math.cos(heading)
    if x <= 0 or abs(y) >= 2 * radius:
        return None
    angle = math.acos(max(-1., min(1., 1 - abs(y) / (2 * radius))))
    advance = 2 * radius * math.sin(angle)
    if advance > x + 1e-9:
        return None
    lead = max(0., (x - advance) / 2)
    turn = 1 if y >= 0 else -1
    return _guide(start, heading, end, radius,
                  [(0, lead), (turn, angle), (-turn, angle), (0, lead)])


def _launches(point, angle, radius):
    """Short endpoint arcs to the bracketing X/Y headings (at most 90 deg)."""
    heading = math.radians(angle)
    scaled = angle / 90
    if abs(scaled - round(scaled)) < 1e-9:
        return [(point, int(round(scaled)) % 4, [])]
    result = []
    for axis in (math.floor(scaled), math.ceil(scaled)):
        following = axis * math.pi / 2
        delta = following - heading
        turn = 1 if delta > 0 else -1
        target = (point[0] + radius / turn * (math.sin(following) - math.sin(heading)),
                  point[1] + radius / turn * (math.cos(heading) - math.cos(following)))
        result.append((target, axis % 4, [(turn, abs(delta))]))
    return result


def _axis_route(start, start_axis, end, end_axis, radius, clear=None, anchors=(), budget=None):
    """Search tangent states using actual straights and R-radius quarter arcs.

    The finite coordinate set is anchored at both ports and their midpoint,
    with radius-spaced lines around them. It is not a user/grid-resolution
    discretization. Cost is (90-degree bends, length, distance of bend centers
    from the midpoint), so equal-length Z routes are centered rather than
    being chosen according to the search's visitation order.
    """
    budget = budget or SearchBudget()
    x, y = (end[0] - start[0]) / radius, (end[1] - start[1]) / radius
    key = lambda value: round(value, 12)
    ax = (0., x, x / 2) + tuple((p[0] - start[0]) / radius for p in anchors)
    ay = (0., y, y / 2) + tuple((p[1] - start[1]) / radius for p in anchors)
    xs = sorted({key(anchor + k) for anchor in ax for k in range(-3, 4)})
    ys = sorted({key(anchor + k) for anchor in ay for k in range(-3, 4)})
    if len(xs) * len(ys) > 100000:
        raise ValueError('Routing region is too complex; use intermediate connections.')
    xi, yi = {v:i for i, v in enumerate(xs)}, {v:i for i, v in enumerate(ys)}
    origin = (xi[0.], yi[0.], start_axis)
    goal = (xi[key(x)], yi[key(y)], end_axis)
    distances = {origin:(0, 0., 0.)}
    previous = {}
    def priority(cost, node):
        i, j, direction = node
        turns = min((direction-end_axis) % 4, (end_axis-direction) % 4)
        return (cost[0]+turns, cost[1]+math.hypot(xs[i]-x, ys[j]-y), cost[2])

    queue = [(priority(distances[origin], origin), distances[origin], origin)]
    while queue:
        budget.check()
        _, cost, node = heapq.heappop(queue)
        if distances.get(node) != cost:
            continue
        if node == goal:
            segments = []
            while node != origin:
                parent, segment = previous[node]
                segments.append(segment)
                node = parent
            return list(reversed(segments)), cost
        i, j, direction = node
        ux, uy = _AXES[direction]
        candidates = []
        ni, nj = i + ux, j + uy
        if 0 <= ni < len(xs) and 0 <= nj < len(ys):
            length = abs(xs[ni] - xs[i]) + abs(ys[nj] - ys[j])
            candidates.append(((ni, nj, direction), (0, length * radius), (0, length, 0.)))
        for turn in (-1, 1):
            following = (direction + turn) % 4
            vx, vy = _AXES[following]
            ni, nj = xi.get(key(xs[i] + ux + vx)), yi.get(key(ys[j] + uy + vy))
            if ni is None or nj is None:
                continue
            cx, cy = xs[i] - turn * uy, ys[j] + turn * ux
            balance = (cx - x / 2) ** 2 + (cy - y / 2) ** 2
            candidates.append(((ni, nj, following), (turn, math.pi / 2), (1, math.pi / 2, balance)))
        for target, segment, increment in candidates:
            candidate_cost = (cost[0] + increment[0], round(cost[1] + increment[1], 10),
                              round(cost[2] + increment[2], 10))
            if target in distances and candidate_cost >= distances[target]:
                continue
            if clear is not None:
                p = (start[0] + xs[i] * radius, start[1] + ys[j] * radius)
                q = (start[0] + xs[target[0]] * radius, start[1] + ys[target[1]] * radius)
                edge = _guide(p, direction * math.pi / 2, q, radius, [segment])
                if not clear(edge):
                    continue
            distances[target] = candidate_cost
            previous[target] = (node, segment)
            heapq.heappush(queue, (priority(candidate_cost, target), candidate_cost, target))
    raise ValueError('No Manhattan connection found within the routing corridor.')


def _manhattan_route(start, a, end, b, radius, clear=None, anchors=(), budget=None):
    budget = budget or SearchBudget()
    budget.check()
    local = _local_sbend(start, a, end, b, radius)
    if local is not None and (clear is None or clear(local)):
        return local
    candidates = []
    midpoint = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
    for p, heading, prefix in _launches(start, a, radius):
        for q, outward, suffix in _launches(end, b, radius):
            try:
                middle, cost = _axis_route(p, heading, q, (outward + 2) % 4, radius, clear, anchors, budget)
            except ValueError:
                continue
            segments = prefix + middle + [(-turn, amount) for turn, amount in reversed(suffix)]
            route = _guide(start, math.radians(a), end, radius, segments)
            if clear is not None and not clear(route):
                continue
            balance = sum(math.dist(point, midpoint) ** 2 for point in route.points[1:-1])
            candidates.append(((cost[0] + len(prefix) + len(suffix), route.length, balance), route))
    if not candidates:
        raise ValueError('No Manhattan connection found; try Shortest or a smaller radius.')
    return min(candidates, key=lambda entry: entry[0])[1]
