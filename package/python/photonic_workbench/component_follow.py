# SPDX-License-Identifier: MPL-2.0
"""Preserve component connections during native Move and PCell edits."""
import math
import pya
from .netlist import connect_ports
from .route_geometry import RoutingScene, occupied, centerline, region
from .route_planner import Route, SearchBudget
from .view_markers import box_marker, screen_scale
from .route_links import element_transform


def connections(runtime, states):
    """Capture valid physical junctions before the native property dialog edits."""
    components, references, ports = [], {}, {}
    for n, state in enumerate(states):
        inst = state['inst']
        members = ((a,b) for a in range(inst.na) for b in range(inst.nb)) if inst.is_regular_array() else (None,)
        for member in members:
            key = str(len(components))
            placed = runtime.extractor._ports(inst.cell, element_transform(inst,member))
            components.append(dict(component_id=key, ports=placed))
            for port in placed:
                references[key,port['name']] = (n,port['name'],member)
                ports[key,port['name']] = port
    nets, _, _ = connect_ports(components, [], runtime.active_context()['layout'].dbu, [])
    return [(tuple(references[r['component'],r['port']] for r in net['ports']),
             tuple(ports[r['component'],r['port']] for r in net['ports'])) for net in nets]


def xy(port):
    return (port['center']['x'], port['center']['y'])


def unresolved(runtime, after, junctions, message):
    issues = []
    for refs, old in junctions:
        points = []
        for (n, name, member), previous in zip(refs, old):
            try:
                inst=after[n]['inst']
                ports = runtime.extractor._ports(inst.cell, element_transform(inst,member))
                points.append(xy(next((p for p in ports if p['name'] == name), previous)))
            except (ValueError, RuntimeError):
                points.append(xy(previous))
        issues.append(dict(points=points, message=message))
    return issues


def show_issues(context, issues, markers):
    """Transient view overlays; never add warning geometry to the layout."""
    view = context['layout_view']
    offset = 14 / screen_scale(view)
    for issue in issues:
        drawn = []
        for position in issue['points']:
            if not any(math.dist(position, previous) < offset/2 for previous in drawn):
                box_marker(context, pya.DPoint(*position), 0xc04040, 7, markers)
                drawn.append(position)
        point = context['cell_view'].context_dtrans() * pya.DPoint(*issue['points'][0])
        right = point.x <= view.box().center().x
        above = point.y <= view.box().center().y
        label = pya.DText('Check connection', pya.DTrans(point.x+(offset if right else -offset),
                                                       point.y+(offset if above else -offset)))
        label.halign, label.valign = (0 if right else 2), (0 if above else 2)
        marker = pya.Marker(view)
        marker.color, marker.halo, marker.text_frame_enabled = 0xc04040, 1, True
        marker.set(label)
        markers.append(marker)


def plan(runtime, top, before, after, junctions, gap, mode='manhattan'):
    """Plan each route independently; report connections that need manual work."""
    relocated = {n for n, (a, b) in enumerate(zip(before, after))
                 if a['trans'] != b['trans'] or a['array'] != b['array']}
    modified = relocated | {n for n, (a, b) in enumerate(zip(before, after)) if a['params'] != b['params']}
    modified = {n for n in modified if before[n]['route'] is None}
    dbu = top.layout().dbu
    current = {}
    plans, bridges, issues, groups = {}, [], [], {}
    budget = SearchBudget()

    def lookup(ref, old):
        n, name, member = ref
        key=n,member
        if key not in current:
            inst=after[n]['inst']
            current[key] = runtime.extractor._ports(inst.cell, element_transform(inst,member))
        matches = [p for p in current[key] if p['name'] == name]
        return matches

    def port(ref, old, reroute):
        matches = lookup(ref, old)
        if len(matches) != 1:
            raise ValueError('A connected port was removed or renamed.')
        new = matches[0]
        if (new['source'] != 'metadata' or new['layer'] != old['layer'] or abs(new['width']-old['width']) > 1e-9
                or new['port_type'] != old['port_type']
                or (not reroute and abs((new['angle_deg']-old['angle_deg']+180) % 360-180) > 1e-6)):
            raise ValueError('Connected port width, layer or direction changed.')
        dx, dy = (b-a for a, b in zip(xy(old), xy(new)))
        angle = math.radians(old['angle_deg'])
        if not reroute and abs(-dx*math.sin(angle)+dy*math.cos(angle)) > dbu:
            raise ValueError('The port moved sideways.')
        return new

    for index, (refs, old) in enumerate(junctions):
        if not any(n in modified for n, _, _ in refs):
            continue
        route = next((n for n, _, _ in refs if before[n]['route'] is not None), None)
        groups.setdefault((route, index if route is None else None), []).append((refs, old))
    affected_routes = {n for n, _ in groups if n is not None}
    obstacles, added, checks = {}, {}, []
    for (route_index, _), group in groups.items():
        state = before[route_index]['route'] if route_index is not None else None
        points = list(state['points']) if state else None
        angles = [state['a'], state['b']] if state else None
        reroute = any(n in relocated for refs, _ in group for n, _, _ in refs)
        touched = False
        try:
            for refs, old in group:
                new = tuple(port(ref, p, reroute) for ref, p in zip(refs, old))
                if all(math.dist(xy(a), xy(b)) <= dbu and
                       abs((a['angle_deg']-b['angle_deg']+180) % 360-180) <= 1e-6 for a, b in zip(old, new)):
                    continue
                touched = True
                if state:
                    if state['data'].get('fixed', False):
                        raise ValueError('The route is protected.')
                    if before[route_index]['params'] != after[route_index]['params']:
                        raise ValueError('The route was also edited.')
                    side = next(k for k, (n, _, _) in enumerate(refs) if n == route_index)
                    matches = [k for k in (0, -1) if math.dist(state['points'][k], xy(old[side])) <= dbu]
                    if len(matches) != 1:
                        raise ValueError('Cannot identify the route endpoint.')
                    points[matches[0]] = xy(new[1-side])
                    angles[0 if matches[0] == 0 else 1] = new[1-side]['angle_deg']
                else:
                    points = [xy(p) for p in new]
                    layer = (new[0]['layer']['layer'], new[0]['layer']['datatype'])
                    width = new[0]['width']
                    angles = [p['angle_deg'] for p in new]
            if not touched:
                continue
            if (state is None and math.dist(points[0], points[-1]) <= dbu and
                    abs((angles[0]-angles[1]) % 360-180) <= 1e-6):
                continue
            if state:
                layer, width = state['layer'], state['width']
            if layer not in {wg.pair('core') for wg in runtime.definition.process.waveguides}:
                raise ValueError('No waveguide definition for this layer.')
            radius = state['radius'] if state else runtime.router.get_default_radius()
            if layer not in obstacles:
                obstacles[layer] = occupied(top, layer, [after[n]['inst'] for n in affected_routes])
            ends = [(points[0], angles[0]), (points[-1], angles[1])]
            scene = RoutingScene(obstacles[layer] + added.get(layer, pya.Region()), dbu, width, radius, ends, gap)
            if reroute:
                route_mode = state['data'].get('mode', 'manhattan') if state else mode
                candidate = scene.plan(points[0], angles[0], points[-1], angles[1], route_mode, budget=budget)
                sampled, _ = centerline(candidate.points, radius)
            else:
                # Dimension edits retain the guide's interior bends and tangents.
                for end, near, angle in ((0, 1, angles[0]), (-1, -2, angles[1])):
                    dx, dy = (b-a for a, b in zip(points[end], points[near]))
                    radians = math.radians(angle)
                    if dx*math.cos(radians)+dy*math.sin(radians) <= dbu or abs(-dx*math.sin(radians)+dy*math.cos(radians)) > 2*dbu:
                        raise ValueError('The connection needs rerouting.')
                sampled, length = centerline(points, radius)
                candidate = Route(tuple(points), length)
                if not scene.clear(candidate):
                    raise ValueError('The connection is obstructed.')
            if state:
                plans[route_index] = candidate
            else:
                bridges.append(dict(refs=refs, points=candidate.points, width=width, layer=layer))
            added[layer] = added.get(layer, pya.Region()) + region(sampled, width, dbu)
            checks.append((candidate, layer, width, radius, ends))
        except (ValueError, RuntimeError) as error:
            issues.extend(unresolved(runtime, after, group, str(error)))
    if affected_routes - plans.keys():
        # Unchanged or failed guides remain in the layout. Validate the batch
        # against them before committing any repairs, including new bridges.
        retained = {}
        for candidate, layer, width, radius, ends in checks:
            if layer not in retained:
                retained[layer] = occupied(top, layer, [after[n]['inst'] for n in plans])
            if not RoutingScene(retained[layer], dbu, width, radius, ends, gap).clear(candidate):
                raise ValueError('The connection is obstructed by a route that could not be updated.')
    return plans, bridges, issues


def direct_moves(runtime, top, before, after, junctions, repairs, gap, mode):
    """Route junctions that had no waveguide before the components moved."""
    bridges, issues, bases, reserved = [], [], {}, {}
    moved = {n for n, (a, b) in enumerate(zip(before, after)) if a['trans'] != b['trans'] or a['array'] != b['array']}
    budget = SearchBudget()
    radius, dbu = runtime.router.get_default_radius(), top.layout().dbu
    for refs, old in junctions:
        if not any(n in moved for n, _, _ in refs) or any(before[n]['route'] for n, _, _ in refs):
            continue
        try:
            new = []
            for (n, name, member), previous in zip(refs, old):
                inst=after[n]['inst']
                ports = runtime.extractor._ports(inst.cell, element_transform(inst,member))
                matches = [p for p in ports if p['name'] == name]
                if len(matches) != 1:
                    raise ValueError('A connected port was removed or renamed.')
                p = matches[0]
                if (p['source'] != 'metadata' or p['layer'] != previous['layer']
                        or abs(p['width']-previous['width']) > 1e-9 or p['port_type'] != previous['port_type']):
                    raise ValueError('Connected port width or layer changed.')
                new.append(p)
            if math.dist(xy(new[0]), xy(new[1])) <= dbu:
                if abs((new[0]['angle_deg']-new[1]['angle_deg']) % 360-180) > 1e-6:
                    raise ValueError('Connected ports no longer face each other.')
                continue
            budget.check()
            layer = (new[0]['layer']['layer'], new[0]['layer']['datatype'])
            if layer not in {wg.pair('core') for wg in runtime.definition.process.waveguides}:
                raise ValueError('No waveguide definition for this layer.')
            if layer not in bases:
                bases[layer] = occupied(top, layer, [after[n]['inst'] for n in repairs])
                for n, route in repairs.items():
                    state = after[n]['route']
                    if state['layer'] == layer:
                        samples, _ = centerline(route.points, state['radius'])
                        bases[layer] += region(samples, state['width'], dbu)
            ends = [(xy(p), p['angle_deg']) for p in new]
            scene = RoutingScene(bases[layer] + reserved.get(layer, pya.Region()), dbu,
                                 new[0]['width'], radius, ends, gap)
            route = scene.plan(*ends[0], *ends[1], mode, budget=budget)
            bridges.append(dict(refs=refs, points=route.points, width=new[0]['width'], layer=layer))
            samples, _ = centerline(route.points, radius)
            reserved[layer] = reserved.get(layer, pya.Region()) + region(samples, new[0]['width'], dbu)
        except (ValueError, RuntimeError) as error:
            issues.extend(unresolved(runtime, after, [(refs, old)], str(error)))
    return bridges, issues


class PropertyEdits(pya.QObject):
    """Observe the native dialog once, including Cancel's own rollback.

    The property dialog does not emit EditorHooks. Capture when it opens and
    defer completion from Hide until its native transaction has finished.
    """
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.editor = None
        self.dialog = None
        self.timer = pya.QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout = self.opened
        self.action = owner.window.menu().action('edit_menu.show_properties')
        self._watch = self.watch
        self.action.on_triggered += self._watch
        self._clear = self.clear_feedback
        self.edit_actions = [owner.window.menu().action('edit_menu.'+name)
                             for name in ('undo', 'redo', 'undo_list', 'redo_list', 'delete', 'cut', 'paste')]
        for action in self.edit_actions:
            action.on_triggered += self._clear

    def clear_feedback(self, *args):
        for plugin in self.owner.factory.plugins:
            if not plugin._destroyed():
                plugin.editor.clear_feedback()

    def watch(self, *args):
        self.clear_feedback()
        self.timer.start(0)

    def opened(self):
        if self.editor is not None or not self.owner.follow.isChecked():
            return
        dialog = next((w for w in pya.QApplication.topLevelWidgets()
                       if w.objectName == 'properties_dialog' and w.isVisible()), None)
        view = self.owner.window.current_view()
        plugin = next((p for p in self.owner.factory.plugins
                       if not p._destroyed() and p.canvas == view), None)
        if dialog is not None and plugin is not None:
            try:
                plugin.editor.begin(resize=True)
                self.editor, self.dialog = plugin.editor, dialog
                dialog.installEventFilter(self)
            except (ValueError, RuntimeError) as error:
                self.owner.status.setText('Automatic repair unavailable: '+str(error))

    def eventFilter(self, obj, event):
        if event.type() == pya.QEvent.Hide and self.editor is not None:
            if not self.editor.closed:
                self.editor.timer.start(0)
            obj.removeEventFilter(self)
            self.editor = None
            self.dialog = None
        return False

    def close(self):
        self.action.on_triggered -= self._watch
        for action in self.edit_actions:
            action.on_triggered -= self._clear
        self.timer.stop()
        self.timer._destroy()
        if self.dialog is not None and not self.dialog._destroyed():
            self.dialog.removeEventFilter(self)
        self.editor = None
        self.dialog = None
