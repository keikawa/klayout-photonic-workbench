# SPDX-License-Identifier: MPL-2.0
"""Fill axial gaps after PCell edits without moving neighboring components."""
import math
import pya
from .netlist import connect_ports
from .route_geometry import RoutingScene, occupied, centerline, region
from .route_planner import Route


def connections(runtime, states):
    """Capture valid physical junctions before the native property dialog edits."""
    components = [dict(component_id=str(n), ports=runtime.extractor._ports(s['inst'].cell, s['trans']))
                  for n, s in enumerate(states) if not s['inst'].is_regular_array()]
    ports = {(int(c['component_id']), p['name']): p for c in components for p in c['ports']}
    nets, _, _ = connect_ports(components, [], runtime.active_context()['layout'].dbu, [])
    return [(tuple((int(r['component']), r['port']) for r in net['ports']),
             tuple(ports[(int(r['component']), r['port'])] for r in net['ports'])) for net in nets]


def xy(port):
    return (port['center']['x'], port['center']['y'])


def plan(runtime, top, before, after, junctions, gap):
    """Plan only outward-facing straight gaps; existing route bends stay put."""
    modified = {n for n, (a, b) in enumerate(zip(before, after)) if a['params'] != b['params']}
    connected = {n for refs, _ in junctions for n, _ in refs}
    if not modified.intersection(connected) or any(before[n]['route'] is not None for n in modified):
        return {}, []
    if any(a['trans'] != b['trans'] for a, b in zip(before, after)):
        raise ValueError('Move components separately from dimension changes.')
    dbu = top.layout().dbu
    current = {}
    paths, bridges, segments = {}, [], []

    def port(ref, old):
        n, name = ref
        if n not in current:
            current[n] = runtime.extractor._ports(after[n]['inst'].cell, after[n]['trans'])
        matches = [p for p in current[n] if p['name'] == name]
        if len(matches) != 1:
            raise ValueError('A connected port was removed or renamed.')
        new = matches[0]
        if (new['source'] != 'metadata' or new['layer'] != old['layer'] or abs(new['width']-old['width']) > 1e-9
                or new['port_type'] != old['port_type']
                or abs((new['angle_deg']-old['angle_deg']+180) % 360-180) > 1e-6):
            raise ValueError('Connected port width, layer or direction changed.')
        dx, dy = (b-a for a, b in zip(xy(old), xy(new)))
        angle = math.radians(old['angle_deg'])
        if dx*math.cos(angle)+dy*math.sin(angle) > dbu or abs(-dx*math.sin(angle)+dy*math.cos(angle)) > dbu:
            raise ValueError('This change needs more than a straight extension. Turn off Follow to edit manually.')
        return new

    for refs, old in junctions:
        if not any(n in modified for n, _ in refs):
            continue
        new = tuple(port(ref, p) for ref, p in zip(refs, old))
        if all(math.dist(xy(a), xy(b)) <= dbu for a, b in zip(old, new)):
            continue
        layer = (new[0]['layer']['layer'], new[0]['layer']['datatype'])
        if layer not in {wg.pair('core') for wg in runtime.definition.process.waveguides}:
            raise ValueError('No waveguide definition for this layer.')
        width = new[0]['width']
        route_side = next((k for k, (n, _) in enumerate(refs) if before[n]['route'] is not None), None)
        if route_side is None:
            points = tuple(xy(p) for p in new)
            bridges.append(dict(refs=refs, points=points, width=width, layer=layer))
            segments.append((points, new[0]['angle_deg'], layer, width, None))
        else:
            n, name = refs[route_side]
            state = before[n]['route']
            if state['data'].get('fixed', False):
                raise ValueError('A connected route is protected.')
            matches = [k for k in (0, -1) if math.dist(state['points'][k], xy(old[route_side])) <= dbu]
            if len(matches) != 1:
                raise ValueError('Cannot identify the connected route endpoint.')
            endpoint = new[1-route_side]
            points = paths.setdefault(n, list(state['points']))
            points[matches[0]] = xy(endpoint)
            segments.append(((xy(endpoint), xy(old[route_side])), endpoint['angle_deg'], layer, width, n))

    plans = {n: Route(tuple(points), centerline(points, before[n]['route']['radius'])[1])
             for n, points in paths.items()}
    obstacles, added = {}, {}
    for points, angle, layer, width, ignored in segments:
        dx, dy = (b-a for a, b in zip(*points))
        radians = math.radians(angle)
        # Instance origins are DBU-quantized even when port positions are not.
        # Validate straight landings in length units, not exact floating angles.
        if dx*math.cos(radians)+dy*math.sin(radians) <= dbu or abs(-dx*math.sin(radians)+dy*math.cos(radians)) > 2*dbu:
            raise ValueError('The gap is not a straight extension.')
        key = layer, ignored
        if key not in obstacles:
            obstacles[key] = occupied(top, layer, () if ignored is None else (after[ignored]['inst'],))
        radius = before[ignored]['route']['radius'] if ignored is not None else runtime.router.get_default_radius()
        scene = RoutingScene(obstacles[key] + added.get(layer, pya.Region()), dbu, width, radius,
                             [(points[0], angle), (points[1], (angle+180) % 360)], gap)
        if not scene.clear(Route(points, math.dist(*points))):
            raise ValueError('The extension is obstructed. Turn off Follow to edit manually.')
        added[layer] = added.get(layer, pya.Region()) + region(points, width, dbu)
    return plans, bridges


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

    def watch(self, *args):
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
        self.timer.stop()
        self.timer._destroy()
        if self.dialog is not None and not self.dialog._destroyed():
            self.dialog.removeEventFilter(self)
        self.editor = None
        self.dialog = None
