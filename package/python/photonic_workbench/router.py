# SPDX-License-Identifier: MPL-2.0
"""Process-bound routing library and watcher."""
from dataclasses import dataclass
from typing import Callable
import math
import pya
from .ports import add_port, clear_port_metadata
from .path_traces import line, arc
from .component_records import add_component_record, component_domains
from .settings import read_float_config, write_float_config
from .layout_helpers import iter_matching_shapes, edit_transaction
from .route_geometry import rounded_bends


@dataclass
class RouterTools:
    library: object
    watcher: object
    get_default_radius: Callable
    set_default_radius: Callable
    create_cell: Callable


def create_router(pdk, get_active_context):
    process = pdk.process
    layers = {role: pya.LayerInfo(*pair) for role, pair in process.layer_map.items()}
    COMPREC_LAYER = layers["system.comprec"]
    routes = process.waveguides
    path_routes = {route.pair("path"): route for route in routes}
    layer_domains = {pair: route.name for route in routes
                     for role, pair in process.layer_map.items() if role.startswith(route.name + ".")}
    default_route = routes[0] if routes else None
    ROUTER_LIBRARY_NAME = pdk.routing_library
    # Stable persisted PCell key; display/record names are independent of it.
    ROUTER_PCELL_NAME = 'PolygonWG_v10'
    ROUTER_COMPONENT_NAME = 'PolygonWG'

    DEFAULT_RADIUS_CONFIG_KEY = pdk.setting_key('default_bend_radius_um')
    defaults = pdk.waveguide_defaults


    def get_default_radius():
        return read_float_config(DEFAULT_RADIUS_CONFIG_KEY, defaults.bend_radius_um)


    def set_default_radius(value):
        write_float_config(DEFAULT_RADIUS_CONFIG_KEY, value)
        pya.Application.instance().commit_config()


    class PolygonSmoothWaveguidePCell(pya.PCellDeclarationHelper):
        def __init__(self):
            super().__init__()


            self.param(
                'path_obj',
                self.TypeShape,
                'Guide Path',
                default=pya.DPath([pya.DPoint(0, 0), pya.DPoint(10, 0)], defaults.width_um),
            )
            self.param('radius', self.TypeDouble, 'Bend Radius', default=defaults.bend_radius_um)
            self.param('target_layer', self.TypeLayer, 'Target Layer', default=pya.LayerInfo(*default_route.pair("core")), hidden=True)
            self.param('port_layer', self.TypeLayer, 'Port Layer', default=pya.LayerInfo(*default_route.pair("port")), hidden=True)
            self.param('guide_layer', self.TypeLayer, 'Guide Layer', default=pya.LayerInfo(*default_route.pair("path")), hidden=True)
            self.param('text_layer', self.TypeLayer, 'Text Layer', default=layers["system.text"], hidden=True)

        def display_text_impl(self):
            return f'{ROUTER_COMPONENT_NAME}(R={self.radius:g})'

        def coerce_parameters_impl(self):
            pass

        def produce_impl(self):
            clear_port_metadata(self.cell)
            path = self.path_obj
            if hasattr(path, 'dpath'):
                path = path.dpath

            try:
                pts = [point for point in path.each_point()]
            except Exception:
                return

            if len(pts) < 2:
                return

            width = path.width
            radius_val = self.radius

            target_layer_idx = self.target_layer_layer
            port_layer_idx = self.port_layer_layer
            guide_layer_idx = self.guide_layer_layer
            text_layer_idx = self.text_layer_layer
            warning_layer_idx = self.layout.layer(layers["system.warning"])
            comprec_layer_idx = self.layout.layer(COMPREC_LAYER)

            self.cell.shapes(guide_layer_idx).insert(path)

            bends, total_length = rounded_bends(pts, radius_val, allow_radius_reduction=True)
            bend90_count = sum(abs(bend.angle-math.pi/2) < 1e-4 for bend in bends)

            left_boundary = []
            right_boundary = []
            prev_end_pt = pts[0]
            label_sections = []
            trace = []

            def add_straight(p_start, p_end):
                dx = p_end.x - p_start.x
                dy = p_end.y - p_start.y
                length = math.hypot(dx, dy)
                if length < 1e-5:
                    return

                trace.append(line((p_start.x,p_start.y),(p_end.x,p_end.y)))
                ux = dx / length
                uy = dy / length
                nx, ny = -uy, ux
                if ny < 0 or (abs(ny) < 1e-9 and nx < 0):
                    label_nx, label_ny = -nx, -ny
                else:
                    label_nx, label_ny = nx, ny
                label_sections.append((length, (p_start.x + p_end.x) / 2,
                                       (p_start.y + p_end.y) / 2, label_nx, label_ny))

                lx1 = p_start.x + nx * width / 2.0
                ly1 = p_start.y + ny * width / 2.0
                lx2 = p_end.x + nx * width / 2.0
                ly2 = p_end.y + ny * width / 2.0
                rx1 = p_start.x - nx * width / 2.0
                ry1 = p_start.y - ny * width / 2.0
                rx2 = p_end.x - nx * width / 2.0
                ry2 = p_end.y - ny * width / 2.0

                if not left_boundary or abs(left_boundary[-1].x - lx1) > 1e-5 or abs(left_boundary[-1].y - ly1) > 1e-5:
                    left_boundary.append(pya.DPoint(lx1, ly1))
                left_boundary.append(pya.DPoint(lx2, ly2))

                if not right_boundary or abs(right_boundary[-1].x - rx1) > 1e-5 or abs(right_boundary[-1].y - ry1) > 1e-5:
                    right_boundary.append(pya.DPoint(rx1, ry1))
                right_boundary.append(pya.DPoint(rx2, ry2))

            def add_radius_warning(center_pt, actual_radius):
                marker_size = max(width, 1.0)
                self.cell.shapes(warning_layer_idx).insert(
                    pya.DBox(
                        center_pt.x - marker_size / 2.0,
                        center_pt.y - marker_size / 2.0,
                        center_pt.x + marker_size / 2.0,
                        center_pt.y + marker_size / 2.0,
                    )
                )
                warning_text = pya.DText(
                    'r = ' + str(round(actual_radius, 3)) + ' um < ' + str(round(radius_val, 3)) + ' um',
                    pya.DTrans(0, False, center_pt.x, center_pt.y),
                )
                warning_text.size = max(width, 1.0)
                warning_text.halign = 1
                warning_text.valign = 1
                self.cell.shapes(warning_layer_idx).insert(warning_text)

            for bend in bends:
                eff_radius, direction = bend.radius, bend.direction
                p_start, p_end = bend.start, bend.end
                center_x, center_y = bend.center.x, bend.center.y
                start_angle, end_angle = bend.start_angle, bend.end_angle
                if eff_radius < radius_val - 1e-6:
                    add_radius_warning(pts[bend.vertex], eff_radius)
                add_straight(prev_end_pt, p_start)

                if eff_radius > 0:
                    trace.append(arc((center_x,center_y),eff_radius,
                                     math.degrees(start_angle),math.degrees(end_angle-start_angle)))
                arc_length = eff_radius * abs(end_angle - start_angle)
                mid_angle = (start_angle + end_angle) / 2
                label_sections.append((arc_length,
                    center_x + eff_radius * math.cos(mid_angle),
                    center_y + eff_radius * math.sin(mid_angle),
                    math.cos(mid_angle), math.sin(mid_angle)))

                base = max(int(arc_length / 0.1), 1)
                num_points = max(int(2 ** math.ceil(math.log(base, 2))), 8)
                for point_idx in range(num_points + 1):
                    angle = start_angle + (end_angle - start_angle) * point_idx / num_points
                    cos_val = math.cos(angle)
                    sin_val = math.sin(angle)
                    left_r = eff_radius - direction * (width / 2.0)
                    right_r = eff_radius + direction * (width / 2.0)
                    # Include the arc's endpoints even when the adjoining
                    # straight has zero length (e.g. a pure quarter-circle).
                    for boundary, arc_radius in ((left_boundary, left_r), (right_boundary, right_r)):
                        point = pya.DPoint(center_x + arc_radius * cos_val, center_y + arc_radius * sin_val)
                        if not boundary or abs(boundary[-1].x - point.x) > 1e-5 or abs(boundary[-1].y - point.y) > 1e-5:
                            boundary.append(point)

                prev_end_pt = p_end

            add_straight(prev_end_pt, pts[-1])
            polygon_dpts = left_boundary + list(reversed(right_boundary))
            self.cell.shapes(target_layer_idx).insert(pya.DPolygon(polygon_dpts))

            angle_start = math.degrees(math.atan2(pts[1].y - pts[0].y, pts[1].x - pts[0].x))
            add_port(self.cell, '1', pts[0], angle_start + 180.0, width, text_layer_idx, port_layer_idx, label=False)

            angle_end = math.degrees(math.atan2(pts[-1].y - pts[-2].y, pts[-1].x - pts[-2].x))
            add_port(self.cell, '2', pts[-1], angle_end, width, text_layer_idx, port_layer_idx, label=False)

            # Keep the length away from endpoint labels and outside the guide.
            _, x, y, nx, ny = max(label_sections, key=lambda section: section[0]) if label_sections else (0, pts[0].x, pts[0].y, 0, 1)
            gap = width / 2 + max(2.0, width)
            dtext = pya.DText(f'{total_length:.1f} um', pya.DTrans(0, False, x + gap * nx, y + gap * ny))
            dtext.size = width if width > 0 else 2.0
            dtext.halign = 0 if nx > 0.5 else 2 if nx < -0.5 else 1
            dtext.valign = 0 if ny > 0.5 else 2 if ny < -0.5 else 1
            self.cell.shapes(text_layer_idx).insert(dtext)

            add_component_record(
                self.cell,
                comprec_layer_idx,
                ROUTER_COMPONENT_NAME,
                component_domains([self.target_layer], layer_domains),
                {'radius': radius_val, 'width': width, 'length': total_length, 'bend90_count': bend90_count},
                pts[0],
                paths=[dict(ports=["1", "2"], kind="waveguide", length_um=total_length, trace=trace)],
            )


    library = pya.Library()
    library.layout().dbu = pdk.dbu_um
    library.description = 'Waveguide routing'
    if default_route is not None:
        library.layout().register_pcell(ROUTER_PCELL_NAME, PolygonSmoothWaveguidePCell())
    library.register(ROUTER_LIBRARY_NAME)


    def create_cell(layout, path, radius, target):
        cell = layout.create_cell(ROUTER_PCELL_NAME, ROUTER_LIBRARY_NAME, {
            'path_obj': path,
            'radius': float(radius),
            'target_layer': pya.LayerInfo(*target.pair("core")),
            'port_layer': pya.LayerInfo(*target.pair("port")),
            'guide_layer': pya.LayerInfo(*target.pair("path")),
            'text_layer': layers["system.text"],
        })
        if cell is None:
            raise RuntimeError('Waveguide PCell could not be created.')
        return cell


    class AutoConvertWatcher(object):
        def __init__(self):
            self.timer = pya.QTimer()
            self.timer.timeout = self.on_timeout
            self.timer.start(500)

        def on_timeout(self):
            context = get_active_context()
            if context is None:
                return

            lv = context['layout_view']
            if lv.is_transacting():
                return

            layout = context['layout']
            top_cell = context['top_cell']
            shapes_to_process = []
            for layer_index, info, shape in iter_matching_shapes(top_cell, layout, [pya.LayerInfo(*route.pair("path")) for route in routes]):
                if shape.is_path() and len(list(shape.dpath.each_point())) > 1:
                    shapes_to_process.append((shape, path_routes[(info.layer, info.datatype)]))

            if not shapes_to_process:
                return

            try:
                with edit_transaction(lv, 'Auto Convert Route'):
                    for shape, target in shapes_to_process:
                        pcell = create_cell(layout, shape.dpath, get_default_radius(), target)
                        top_cell.insert(pya.DCellInstArray(pcell.cell_index(), pya.DTrans()))
                        shape.delete()
                    lv.add_missing_layers()
            except Exception as error:
                context['main_window'].message('Waveguide conversion failed: '+str(error), 10000)
                return
    return RouterTools(library, AutoConvertWatcher(), get_default_radius, set_default_radius, create_cell)
