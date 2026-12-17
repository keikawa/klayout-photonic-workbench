# SPDX-License-Identifier: MPL-2.0
"""KLayout-native two-click waveguide tool and visible routing defaults."""
from dataclasses import dataclass
from pathlib import Path
import math
import pya
from .layout_helpers import discard_destroyed_plugins, edit_transaction
from .ports import read_ports
from .component_records import is_component
from .view_markers import clear_markers, screen_scale, add_marker, box_marker
from .route_planner import ROUTE_MODES
from .route_geometry import RoutingScene, occupied
from . import route_links
from .route_editing import EditController, route_state
from .route_properties import selected_route, edit_route
from .component_follow import PropertyEdits

MODE = 'photonic_workbench_route'


@dataclass(frozen=True)
class Endpoint:
    name: str
    position: tuple
    angle: float
    width: float
    layer: tuple
    key: tuple
    error: str = ''
    chain: tuple = ()
    port_name: str = ''
    array_indices: tuple = ()


def placed_ports(cell, transform, chain=(), ports=None, array_indices=()):
    result = []
    for port in read_ports(cell) if ports is None else ports:
        if port.port_type != 'optical':
            continue
        error = ''
        if 'pwb_path_length' in port.info and port.info.get('pwb_direction') != 'outward':
            error = 'This cell has old port definitions. Regenerate its PCell before routing.'
        t = transform * port.trans
        xy = (t.disp.x, t.disp.y)
        layer = (port.layer.layer, port.layer.datatype)
        key = (cell.cell_index(), port.name, transform.to_s())
        result.append(Endpoint(cell.basic_name() + ':' + port.name, xy, t.angle,
                              port.width * transform.mag, layer, key, error, chain, port.name, array_indices))
    return result


def ports_in_box(context, box):
    """Query exposed component ports in the viewport, preserving instance identity."""
    top, layout = context['top_cell'], context['layout']
    definitions = {}

    def definition(cell):
        if cell.cell_index() not in definitions:
            ports = read_ports(cell)
            definitions[cell.cell_index()] = ports, is_component(cell, ports)
        return definitions[cell.cell_index()]

    ports, atomic = definition(top)
    result = placed_ports(top, pya.DCplxTrans(), ports=ports)
    if not atomic:
        iterator = top.begin_instances_rec_touching(box.to_itype(layout.dbu))
        while not iterator.at_end():
            cell = iterator.inst_cell()
            path = list(iterator.path())
            # Native iteration may visit children first. Test ancestors rather
            # than depending on traversal order or exposing device internals.
            ancestors = [element.inst().cell for element in path]
            visible = not any(context['cell_view'].is_cell_hidden(c) for c in [cell] + ancestors)
            if visible and not any(definition(c)[1] for c in ancestors):
                ports, atomic = definition(cell)
                if atomic:
                    transform = iterator.dtrans() * iterator.inst_dtrans()
                    elements = path + [iterator.current_inst_element()]
                    chain = tuple(e.inst() for e in elements)
                    indices = tuple((e.ia(),e.ib()) if e.inst().is_regular_array() else None for e in elements)
                    result.extend(placed_ports(cell, transform, chain, ports, indices))
            iterator.next()
    return [port for port in result if box.contains(pya.DPoint(*port.position))]


class RouteTool(pya.Plugin):
    def __init__(self, owner, view):
        super().__init__()
        self.owner, self.canvas = owner, view
        self.active = False
        self.start = self.end = self.route = self.path = None
        self.port_markers, self.preview_markers = [], []
        self.preview_layout = None
        self.last_position = None
        self.context_key = None
        self.preview_key = None
        self.preview_error = None
        self._selection = self.owner.refresh
        view.on_selection_changed += self._selection
        self._changed = self.context_changed
        self._viewport = self.viewport_changed
        view.on_cellview_changed += self._changed
        view.on_active_cellview_changed += self._changed
        view.on_viewport_changed += self._viewport

    def context(self):
        runtime = self.owner.current_runtime()
        context = runtime.active_context() if runtime else None
        if context is None or context['layout_view'] != self.canvas:
            raise ValueError('Open a layout with a Workbench PDK.')
        if context['top_cell'].is_library_cell() or context['top_cell'].is_pcell_variant():
            raise ValueError('Route in an editable parent cell, not inside a library/PCell.')
        cv = context['cell_view']
        key = (context['layout'], cv.index(), cv.cell_index, cv.technology, cv.context_dtrans().to_s())
        if self.context_key is not None and key != self.context_key:
            self.clear_connection()
        self.context_key = key
        return runtime, context

    def say(self, text):
        if self.active:
            self.owner.status.setText(text)
            self.owner.status.setToolTip(text)

    def clear_preview(self):
        self.preview_key = None
        self.preview_error = None
        clear_markers(self.preview_markers)
        self.preview_layout = None
        self.route = self.path = self.end = None

    def clear_connection(self):
        self.clear_preview()
        self.start = None
        self.last_position = None
        self.say('Click a start port')

    def activated(self):
        self.owner.toolbar.show()
        # Drawing uses new-route settings, not a previously selected route.
        self.canvas.object_selection = []
        self.active = True
        self.owner.refresh()
        self.clear_connection()
        self.show_ports()

    def deactivated(self):
        self.clear_connection()
        clear_markers(self.port_markers)
        self.active = False
        self.owner.status.setText('Waveguide: click two ports')

    def context_changed(self, *args):
        if self.active:
            self.context_key = None
            self.clear_connection()
            self.show_ports()

    def viewport_changed(self, *args):
        self.editor.redraw_feedback()
        self.preview_key = None
        if self.active:
            self.show_ports()
            if self.preview_error is not None:
                self.show_preview_error(*self.preview_error)

    def show_preview_error(self, position, message):
        """Keep feedback at the snapped endpoint, without adding layout shapes."""
        clear_markers(self.preview_markers)
        self.route = self.path = self.end = None
        self.preview_layout = None
        self.preview_error = (position, message)
        scale = screen_scale(self.canvas)
        half = 7 / scale
        add_marker(self.canvas, pya.DBox(position.x-half, position.y-half,
                   position.x+half, position.y+half), 0xc04040, self.preview_markers)
        # Use the inward-facing side near viewport edges. Text stays horizontal
        # and uses KLayout's screen-sized font, independently of layout zoom.
        box = self.canvas.box()
        right = position.x <= box.center().x
        above = position.y <= box.center().y
        offset = 14 / scale
        summary = message.split('. ', 1)[0]
        label = pya.DText(summary, pya.DTrans(
            position.x + (offset if right else -offset),
            position.y + (offset if above else -offset)))
        label.halign = 0 if right else 2
        label.valign = 0 if above else 2
        marker = pya.Marker(self.canvas)
        marker.color = 0xc04040
        marker.halo = 1
        marker.text_frame_enabled = True
        marker.set(label)
        self.preview_markers.append(marker)

    def marker_box(self, port, context, color, pixels, markers):
        box_marker(context, pya.DPoint(*port.position), color, pixels, markers)

    def show_ports(self):
        clear_markers(self.port_markers)
        try:
            _, context = self.context()
            box = context['cell_view'].context_dtrans().inverted() * self.canvas.box()
            for port in ports_in_box(context, box):
                self.marker_box(port, context, 0x008fba if not port.error else 0xc04040, 4, self.port_markers)
        except (ValueError, RuntimeError) as error:
            self.say(str(error))

    def pick(self, position, context):
        inverse = context['cell_view'].context_dtrans().inverted()
        local = inverse * position
        distance = 12 / screen_scale(self.canvas) * inverse.mag
        box = pya.DBox(local.x - distance, local.y - distance, local.x + distance, local.y + distance)
        candidates = ports_in_box(context, box)
        if self.start is not None:
            candidates = [p for p in candidates if p.key != self.start.key]
        candidates.sort(key=lambda port: math.dist(port.position, (local.x, local.y)))
        if not candidates or math.dist(candidates[0].position, (local.x, local.y)) > distance:
            return None
        if len(candidates) > 1 and math.dist(candidates[0].position, candidates[1].position) < context['layout'].dbu / 2:
            raise ValueError('Overlapping ports.')
        return candidates[0]

    def update_preview(self, position, force=False):
        self.preview_anchor = position
        try:
            self._update_preview(position, force)
        except (ValueError, RuntimeError) as error:
            self.show_preview_error(self.preview_anchor, str(error))
            raise

    def _update_preview(self, position, force=False):
        self.last_position = position
        try:
            runtime, context = self.context()
            endpoint = self.pick(position, context)
        except (ValueError, RuntimeError):
            self.clear_preview()
            raise
        # A snapped port is stationary even when the cursor moves over it.
        # Cache only this displayed preview; clicks always validate fresh geometry.
        def identity(port):
            return (port.key,port.position,port.angle,port.width,port.layer,port.error) if port else None
        key=(self.context_key,identity(self.start),identity(endpoint),runtime.router.get_default_radius(),
             self.owner.route_mode(runtime),self.owner.route_clearance(runtime))
        if not force and key==self.preview_key: return
        preferred=self.route if key==self.preview_key else None
        self.clear_preview()
        self.preview_key=key
        if self.start is not None:
            self.marker_box(self.start, context, 0x00a060, 6, self.preview_markers)
        if endpoint is None:
            self.say('Click an end port · Esc cancels' if self.start else 'Click a start port')
            return
        self.preview_anchor = context['cell_view'].context_dtrans() * pya.DPoint(*endpoint.position)
        self.marker_box(endpoint, context, 0x008fba, 7, self.preview_markers)
        if endpoint.error:
            raise ValueError(endpoint.error)
        if self.start is None:
            self.end = endpoint
            self.say('%s · width %g um · click to start' % (endpoint.name, endpoint.width))
            return
        start = self.start
        if start.layer != endpoint.layer or abs(start.width - endpoint.width) > 1e-8:
            raise ValueError('Layer and width must match the start port.')
        self.target = next((wg for wg in runtime.definition.process.waveguides if wg.pair('core') == start.layer), None)
        if self.target is None:
            raise ValueError('No waveguide definition for this layer.')
        radius = runtime.router.get_default_radius()
        scene=RoutingScene(occupied(context['top_cell'],start.layer),context['layout'].dbu,
                           start.width,radius,[(start.position,start.angle),(endpoint.position,endpoint.angle)],
                           self.owner.route_clearance(runtime))
        route = scene.plan(start.position,start.angle,endpoint.position,endpoint.angle,self.owner.route_mode(runtime),preferred)
        if len(route.points) > 2 and radius <= start.width / 2:
            raise ValueError('Radius must exceed half the waveguide width for a bend.')
        path = pya.DPath([pya.DPoint(*p) for p in route.points], start.width)
        scratch = pya.Layout()
        scratch.technology_name = runtime.definition.technology
        scratch.dbu = context['layout'].dbu
        cell = runtime.router.create_cell(scratch, path, radius, self.target)
        core = scratch.layer(pya.LayerInfo(*start.layer))
        warning = scratch.layer(pya.LayerInfo(*runtime.definition.process.layer_map['system.warning']))
        if not cell.shapes(warning).is_empty():
            raise ValueError('This connection cannot keep the specified radius.')
        transform = context['cell_view'].context_dtrans()
        for polygon in pya.Region(cell.begin_shapes_rec(core)).each():
            add_marker(self.canvas, transform * polygon.to_dtype(scratch.dbu),
                       0x008fba, self.preview_markers)
        self.route, self.path, self.end = route, path, endpoint
        self.preview_layout = scratch
        self.say('%s → %s · %.1f um · click to connect' % (start.name, endpoint.name, route.length))

    def mouse_moved_event(self, position, buttons, prio):
        if prio and self.active:
            self.set_cursor(pya.Cursor.Cross)
            try:
                self.update_preview(position)
            except (ValueError, RuntimeError) as error:
                self.say(str(error))
        return False

    def mouse_click_event(self, position, buttons, prio):
        if not prio or not self.active:
            return False
        if buttons & pya.ButtonState.RightButton:
            self.clear_connection()
            return True
        if not buttons & pya.ButtonState.LeftButton:
            return False
        try:
            self.update_preview(position,force=True)
            if self.end is None:
                return True
            if self.start is None:
                self.start = self.end
                self.clear_preview()
                _, context = self.context()
                self.marker_box(self.start, context, 0x00a060, 6, self.preview_markers)
                self.say('Click an end port · Esc cancels')
            elif self.path is not None:
                self.insert_route()
        except (ValueError, RuntimeError) as error:
            self.say(str(error))
        return True

    def insert_route(self):
        runtime, context = self.context()
        path = self.path
        if path is None:
            return
        route_links.validate_attachment(self.start, self.end)
        with edit_transaction(self.canvas, 'Connect waveguide ports'):
            cell = runtime.router.create_cell(context['layout'], path, runtime.router.get_default_radius(), self.target)
            inst=context['top_cell'].insert(pya.DCellInstArray(cell.cell_index(), pya.DTrans()))
            route_links.attach(inst,self.start,self.end,self.owner.route_mode(runtime))
            self.canvas.add_missing_layers()
        self.clear_connection()
        self.show_ports()
        self.say('Connected · click another start port · Ctrl+Z undoes')

    def shortcut_override_event(self, key, buttons):
        return self.active and key == pya.Qt.Key_Escape.to_i()

    def key_event(self, key, buttons):
        if self.active and key == pya.Qt.Key_Escape.to_i():
            if self.start is None:
                self.canvas.switch_mode('select')
            else:
                self.clear_connection()
            return True
        return False

    def drag_cancel(self):
        self.clear_connection()

    def close(self):
        self.editor.close()
        self.deactivated()
        self.canvas.on_selection_changed -= self._selection
        self.canvas.on_cellview_changed -= self._changed
        self.canvas.on_active_cellview_changed -= self._changed
        self.canvas.on_viewport_changed -= self._viewport


class RouteFactory(pya.PluginFactory):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.plugins = []
        self.register(100000, MODE, 'Waveguide', str(Path(__file__).with_name('waveguide.svg')))

    def create_plugin(self, manager, dispatcher, view):
        discard_destroyed_plugins(self.plugins)
        plugin = RouteTool(self.owner, view)
        plugin.editor = EditController(self.owner,view,manager)
        self.plugins.append(plugin)
        return plugin


class RoutingToolbar:
    def __init__(self, current_runtime):
        self.current_runtime = current_runtime
        self.window = pya.Application.instance().main_window()
        self.toolbar = pya.QToolBar('Waveguide routing', self.window)
        self.toolbar.setObjectName('photonic_workbench_routing')
        self.window.addToolBarBreak(pya.Qt.TopToolBarArea)
        self.window.addToolBar(pya.Qt.TopToolBarArea, self.toolbar)
        self.scope = pya.QLabel('New route', self.toolbar)
        self.toolbar.addWidget(self.scope)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(pya.QLabel(' Mode: ', self.toolbar))
        self.mode_selector = pya.QComboBox(self.toolbar)
        self.mode_selector.addItems([mode.title() for mode in ROUTE_MODES])
        self.mode_selector.setToolTip('Shortest: minimize curved length. Manhattan: prefer horizontal/vertical runs, with local S bends and endpoint transitions.')
        self.toolbar.addWidget(self.mode_selector)
        self.mode_selector.currentIndexChanged = self.set_mode
        self.width_label = pya.QLabel(' Width [um]: ', self.toolbar)
        self.width_label_action = self.toolbar.addWidget(self.width_label)
        self.width = pya.QDoubleSpinBox(self.toolbar)
        self.width.setDecimals(3)
        self.width.setSingleStep(.1)
        self.width.setRange(0.,1e6)
        self.width.setKeyboardTracking(False)
        self.width_action = self.toolbar.addWidget(self.width)
        self.width.valueChanged = lambda value: self.set_property('width',value)
        self.layer_selector = pya.QComboBox(self.toolbar)
        self.layer_selector_action = self.toolbar.addWidget(self.layer_selector)
        self.layer_selector.currentIndexChanged = lambda index: self.set_property('layer',index)
        self.layer_choices = ()
        self.toolbar.addWidget(pya.QLabel(' Radius [um]: ', self.toolbar))
        self.radius = pya.QDoubleSpinBox(self.toolbar)
        self.radius.setDecimals(3)
        self.radius.setRange(.001, 1e6)
        self.radius.setKeyboardTracking(False)
        self.radius.setToolTip('Bend radius for new waveguides. Existing routes are unchanged.')
        self.toolbar.addWidget(self.radius)
        self.radius.valueChanged = self.set_radius
        self.toolbar.addSeparator()
        self.toolbar.addWidget(pya.QLabel(' Clearance [um]: ', self.toolbar))
        self.clearance = pya.QDoubleSpinBox(self.toolbar)
        self.clearance.setDecimals(3)
        self.clearance.setRange(0., 1e6)
        self.clearance.setKeyboardTracking(False)
        self.clearance.setToolTip('Minimum edge-to-edge gap to same-core geometry, except at connected ports. Used for new routes, Follow and Shove; existing routes change only when edited.')
        self.toolbar.addWidget(self.clearance)
        self.clearance.valueChanged = self.set_clearance
        self.toolbar.addSeparator()
        self.follow=pya.QCheckBox('Follow',self.toolbar)
        self.shove=pya.QCheckBox('Shove',self.toolbar)
        app=pya.Application.instance()
        self.follow.setChecked(app.get_config('photonic_workbench.follow')!='false')
        self.shove.setChecked(app.get_config('photonic_workbench.shove')=='true')
        self.follow.setToolTip('Keep connections when moving or resizing components. Unrepaired resize connections are highlighted. One Undo restores the whole edit.')
        self.shove.setToolTip('After Partial/Move, reroute obstructing unfixed Workbench waveguides. Cancel the edit if no clear route fits.')
        for field,name in ((self.follow,'follow'),(self.shove,'shove')):
            self.toolbar.addWidget(field)
            field.toggled=lambda checked,n=name: app.set_config('photonic_workbench.'+n,'true' if checked else 'false')
        self.lock_action=self.toolbar.addAction('Protect route')
        self.lock_action.setCheckable(True)
        self.lock_action.setToolTip('Protect selected routes from automatic Follow/Shove. Direct manual edits remain possible. Checked means all selected routes are protected.')
        self.lock_action.triggered=self.toggle_fixed
        self.toolbar.addSeparator()
        self.status = pya.QLabel('Waveguide: click two ports', self.toolbar)
        self.status.setMinimumWidth(240)
        self.toolbar.addWidget(self.status)
        self.updating = False
        self.factory = RouteFactory(self)
        self.property_edits = PropertyEdits(self)
        self.timer = pya.QTimer()
        self.timer.timeout = self.refresh
        self.timer.start(500)
        self.refresh()
        # Autorun may run after the main window is already visible.
        self.toolbar.show()

    def selected_routes(self):
        try: runtime=self.current_runtime()
        except ValueError: return None,[]
        context=runtime.active_context() if runtime else None
        if context is None: return None,[]
        view=context['layout_view']; instances=[]
        for selected in view.object_selection:
            inst=selected_route(selected,runtime,context)
            if inst is not None and not any(inst==other for other in instances):
                instances.append(inst)
        return view,instances

    def refresh_lock(self,*args):
        _,instances=self.selected_routes()
        count=sum(bool(route_links.record(i).get('fixed',False)) for i in instances)
        self.lock_action.setVisible(bool(instances))
        self.lock_action.setEnabled(bool(instances))
        self.lock_action.setChecked(bool(instances) and count==len(instances))
        text='Protect route' if len(instances)<=1 else 'Protect routes'
        if instances: text+=' (%d/%d)'%(count,len(instances))
        self.lock_action.setText(text)

    def toggle_fixed(self, *args):
        try:
            view, instances = self.selected_routes()
            if not instances:
                return
            for inst in instances:
                route_links.validate_write(inst)
            fixed = not all(route_links.record(i).get('fixed', False) for i in instances)
            selection = list(view.object_selection)
            cv_index = view.active_cellview().index()
            with edit_transaction(view, 'Fix waveguides' if fixed else 'Unfix waveguides'):
                for inst in instances:
                    # Adding the first property can relocate a hand-drawn route.
                    paths = [s for s in selection if s.cv_index == cv_index
                             and s.path_length() == 1 and s.path_nth(0).inst() == inst]
                    data = route_links.record(inst)
                    data['fixed'] = fixed
                    route_links.write(inst, data)
                    for path in paths:
                        path.path = [pya.InstElement(inst)]
            view.object_selection = selection
            label = 'Protected from Follow/Shove' if fixed else 'Follow/Shove allowed'
            self.status.setText(f'{label}: {len(instances)} route(s)')
        except (ValueError, RuntimeError) as error:
            self.status.setText(str(error))
        finally:
            self.refresh_lock()

    def active_plugin(self):
        view = self.window.current_view()
        return next((plugin for plugin in self.factory.plugins
                     if not plugin._destroyed() and plugin.canvas == view and plugin.active), None)

    @staticmethod
    def route_mode(runtime):
        value = pya.Application.instance().get_config(runtime.definition.setting_key('routing_mode'))
        return value if value in ROUTE_MODES else 'manhattan'

    @staticmethod
    def route_clearance(runtime):
        value=pya.Application.instance().get_config(runtime.definition.setting_key('routing_clearance'))
        try: gap=float(value)
        except (ValueError,TypeError): return 2.
        return gap if math.isfinite(gap) and gap>=0 else 2.

    def set_clearance(self,value):
        if self.updating: return
        try:
            runtime=self.current_runtime()
            if runtime:
                pya.Application.instance().set_config(runtime.definition.setting_key('routing_clearance'),str(value))
                self.update_active_preview()
        except (ValueError, RuntimeError) as error:
            self.status.setText(str(error))
            self.refresh()

    def update_active_preview(self):
        plugin = self.active_plugin()
        if plugin and plugin.last_position is not None:
            plugin.mouse_moved_event(plugin.last_position, 0, True)

    def set_mode(self, index):
        if 0 <= index < len(ROUTE_MODES):
            self.set_property('mode', ROUTE_MODES[index])

    def refresh(self, *args):
        if self.updating: return
        for plugin in self.factory.plugins:
            if not plugin._destroyed(): plugin.editor.bind()
        self.updating = True
        try:
            runtime = self.current_runtime()
            enabled = runtime is not None and bool(runtime.definition.process.waveguides)
            self.radius.setEnabled(enabled)
            self.mode_selector.setEnabled(enabled)
            self.clearance.setEnabled(enabled)
            self.width.setEnabled(False)
            self.layer_selector.setEnabled(False)
            self.refresh_lock()
            if enabled:
                context = runtime.active_context()
                selection = list(context['layout_view'].object_selection) if context else []
                inst = selected_route(selection[0], runtime, context) if len(selection)==1 else None
                state = route_state(inst) if inst is not None else None
                choices = tuple((wg.name,wg.pair('core')) for wg in runtime.definition.process.waveguides)
                if choices != self.layer_choices:
                    self.layer_selector.clear()
                    self.layer_selector.addItems([name for name,pair in choices])
                    self.layer_choices = choices
                self.scope.setText('Selected route' if state else 'Select one route' if selection else 'New route')
                self.width.setEnabled(state is not None)
                self.layer_selector.setEnabled(state is not None)
                self.radius.setEnabled(state is not None or not selection)
                self.mode_selector.setEnabled(state is not None or not selection)
                self.mode_selector.setToolTip('Routing mode for this route on Follow/Shove; changing it does not redraw the current path.' if state else 'Routing mode for new connections.')
                for field in (self.width_label_action,self.width_action,self.layer_selector_action):
                    field.setVisible(bool(selection))
                plugin = self.active_plugin()
                port = plugin.start if plugin else None
                width = state['width'] if state else port.width if port else .0
                pair = state['layer'] if state else port.layer if port else None
                self.width.setSpecialValueText('From port')
                if self.width.value != width:
                    self.width.setValue(width)
                self.layer_selector.setCurrentIndex(next((i for i,(_,p) in enumerate(choices) if p==pair),-1))
                value = state['radius'] if state else runtime.router.get_default_radius()
                mode = state['data'].get('mode','manhattan') if state else self.route_mode(runtime)
                index = ROUTE_MODES.index(mode) if mode in ROUTE_MODES else -1
                gap = self.route_clearance(runtime)
                changed = value != self.radius.value or index != self.mode_selector.currentIndex or gap != self.clearance.value
                if gap != self.clearance.value:
                    self.clearance.setValue(gap)
                if value != self.radius.value:
                    self.radius.setValue(value)
                if index != self.mode_selector.currentIndex:
                    self.mode_selector.setCurrentIndex(index)
                if changed:
                    self.update_active_preview()
                self.radius.setToolTip('Selected route radius' if state else 'New waveguide radius')
        except (ValueError,RuntimeError):
            self.width.setEnabled(False)
            self.layer_selector.setEnabled(False)
            self.radius.setEnabled(False)
            self.mode_selector.setEnabled(False)
            self.clearance.setEnabled(False)
            self.lock_action.setEnabled(False)
        finally:
            self.updating = False

    def set_property(self, field, value):
        if self.updating: return
        try:
            runtime = self.current_runtime()
            context = runtime.active_context() if runtime else None
            if context is None: return
            selections = list(context['layout_view'].object_selection)
            if not selections:
                if field == 'radius':
                    runtime.router.set_default_radius(value)
                    self.update_active_preview()
                elif field == 'mode':
                    pya.Application.instance().set_config(runtime.definition.setting_key('routing_mode'),value)
                    self.update_active_preview()
                return
            inst = selected_route(selections[0],runtime,context) if len(selections)==1 else None
            if inst is None: return
            edit_route(runtime,context,inst,field,value,not selections[0].is_cell_inst())
            self.status.setText('Mode saved for Follow/Shove · Ctrl+Z undoes' if field=='mode' else 'Waveguide updated · Ctrl+Z undoes')
        except (ValueError,RuntimeError) as error:
            self.status.setText(str(error))
        finally:
            self.refresh()

    def set_radius(self, value):
        self.set_property('radius',value)

    def connect(self, *args):
        view = self.window.current_view()
        if view:
            view.switch_mode(MODE)

    def close(self):
        self.timer.stop()
        self.property_edits.close()
        self.timer._destroy()
        for plugin in self.factory.plugins:
            if not plugin._destroyed():
                if plugin.canvas.mode_name() == MODE:
                    plugin.canvas.switch_mode('select')
                plugin.close()
        self.factory._destroy()
        self.window.removeToolBarBreak(self.toolbar)
        self.window.removeToolBar(self.toolbar)
        self.toolbar._destroy()
