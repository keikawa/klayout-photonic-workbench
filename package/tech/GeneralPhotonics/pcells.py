# SPDX-License-Identifier: MPL-2.0
"""General Photonics PCells, bound to process layers at library creation."""
import pya
import math
from photonic_workbench.ports import add_port, clear_port_metadata
from photonic_workbench.component_records import add_component_record, component_domains
from photonic_workbench.path_traces import line, arc, reflected, reversed_trace


REQUIRED_LAYERS = {**{f"WG{n}": "waveguide" for n in range(5)},
                   **{name: "general" for name in ("MET0", "MET1", "MET2", "RES", "RES_CONT",
                       "N_LOW", "N_MID", "N_HIGH", "P_LOW", "P_MID", "P_HIGH", "PAD", "WG_CONT")}}


def register_pcells(layout, process, layers, defaults):
    """Populate the library layout prepared by Workbench with component declarations."""
    PORT_LAYER_MAP = {layers[layer.name + ".core"]: layers[layer.name + ".port"]
                      for layer in process.waveguides}


    # Keep the domains emitted by the inherited recipes, including unknown-layer fallback.
    recorded_domains = {*(f"WG{n}" for n in range(5)),
                        "RES", "MET0", "MET1", "MET2", "PAD", "WG_CONT", "RES_CONT"}
    domain_by_layer = {(info.layer, info.datatype): role.split(".")[0]
                      for role, info in layers.items() if role.split(".")[0] in recorded_domains}

    def record_component(pcell, component, domain_layers, param_names, *, length=None, pairs=None, traces=None):
        params = {name: getattr(pcell, name) for name in param_names}
        paths = []
        if getattr(pcell, "ports", False):
            if pairs is not None:
                paths = [dict(ports=list(pair), kind="component", length_um=value) for pair, value in pairs.items()]
            elif length is not None:
                paths = [dict(ports=["1", "2"], kind="waveguide", length_um=length)]
        if traces:
            for path in paths:
                trace = traces.get(tuple(path["ports"]))
                if trace:
                    path["trace"] = reflected(trace, scale=pcell.layout.dbu)
        add_component_record(pcell.cell, layers["system.comprec"], component,
                             component_domains(domain_layers, domain_by_layer), params, paths=paths)

    def join_arms(arms, pairs):
        # Each arm runs from the coupling/MMI body out to its external port.
        return {pair: reversed_trace(arms[pair[0]])
                + [line(arms[pair[0]][0]["line"][0], arms[pair[1]][0]["line"][0])]
                + arms[pair[1]] for pair in pairs}

    def four_arms(right):
        return {"1": reflected(right,-1,-1), "2": reflected(right,1,-1),
                "3": reflected(right,-1,1), "4": right}

    def ring_traces(access_trace, r, x1, sep, half_vertical, pairs):
        bus_y = r + half_vertical + 2 * sep
        arms = four_arms([line((0,bus_y),(x1,bus_y))] + access_trace)
        traces = join_arms(arms, [pair for pair in pairs if pair in (("1","2"),("3","4"))])
        ring_half = [line((0,-r-half_vertical),(x1,-r-half_vertical)),
                     arc((x1,-half_vertical),r,-90,90),
                     line((x1+r,-half_vertical),(x1+r,half_vertical)),
                     arc((x1,half_vertical),r,0,90),
                     line((x1,r+half_vertical),(0,r+half_vertical))]
        drop = (reversed_trace(arms["1"]) + [line((0,-bus_y),(0,-r-half_vertical))]
                + ring_half + [line((0,r+half_vertical),(0,bus_y))] + arms["3"])
        if ("1","3") in pairs:
            traces[("1","3")] = drop
            traces[("2","4")] = reflected(drop,-1,1)
        return traces

    def draw_arc_segment(cell, layer, radius, width, theta_start, theta_end, num_points=None):
        """
        Draw an arc-shaped waveguide.
        
        - cell: Target cell.
        - layer: Target layer.
        - radius: Centerline radius.
        - width: Waveguide width.
        - theta_start, theta_end: Start and end angles [rad].
        - num_points: Number of subdivisions.
        """
        if num_points is None:
            arc_length = radius * abs(theta_end - theta_start)
            base = max(int(arc_length / 100), 1)
            num_points = int(2 ** math.ceil(math.log(base, 2)))
            num_points = max(num_points, 8)

        pts = []

        for i in range(num_points + 1):
            theta = theta_start + (theta_end - theta_start) * i / num_points
            x_outer = (radius + width / 2) * math.cos(theta)
            y_outer = (radius + width / 2) * math.sin(theta) + radius
            pts.append(pya.Point.from_dpoint(pya.DPoint(x_outer, y_outer)))

        for i in reversed(range(num_points + 1)):
            theta = theta_start + (theta_end - theta_start) * i / num_points
            x_inner = (radius - width / 2) * math.cos(theta)
            y_inner = (radius - width / 2) * math.sin(theta) + radius
            pts.append(pya.Point.from_dpoint(pya.DPoint(x_inner, y_inner)))

        cell.shapes(layer).insert(pya.Polygon(pts))


    def draw_sbend(cell, layer, width, radius, x0=0, y0=0, *, trace=None):
        """
        Insert an S-bend waveguide segment.

        - cell: Target cell.
        - layer: Target layer (LayerIndex or LayerInfo).
        - width: Waveguide width.
        - radius: Bend radius.
        - x0, y0: Segment start coordinates.
        """
        layout = cell.layout()
        layer_info = layer if isinstance(layer, pya.LayerInfo) else layout.get_info(layer)

        dbu = layout.dbu

        # Create a temporary layout.
        temp_layout = pya.Layout()
        temp_layer_index = temp_layout.insert_layer(layer_info)

        # Bend A
        bend_a_cell = temp_layout.create_cell("BEND45_A")
        draw_arc_segment(bend_a_cell, temp_layer_index, radius, width, -math.pi / 2, -math.pi / 4)
        bend_a_region = pya.Region(bend_a_cell.begin_shapes_rec(temp_layer_index))
        cell.shapes(layer).insert(bend_a_region.transformed(pya.ICplxTrans(1.0, 0, False, x0, y0)))

        # Start coordinates of the 45-degree waveguide used for y snapping.
        dx = 2 * radius * (math.cos(-math.pi / 4) - math.cos(-math.pi / 2))
        dy = 2 * radius * (math.sin(-math.pi / 4) - math.sin(-math.pi / 2))

        # Normal vector, rotated by +90 degrees, in floating point.
        nx = -math.sin(math.pi / 4)
        ny = math.cos(math.pi / 4)

        # Coordinates of both edges across the width.
        p1 = (round(x0 + dx / 2 + nx * width / 2), round(y0 + dy / 2 + ny * width / 2))
        p2 = (round(x0 + dx / 2 - nx * width / 2), round(y0 + dy / 2 - ny * width / 2))
        
        center_x = (p1[0] + p2[0]) / 2
        center_y = (p1[1] + p2[1]) / 2
        
        add_x = center_x - x0
        add_y = center_y - y0

        # Snapping correction.

        offset_y = ((y0 + 2 * add_y + 999) // 1000) * 1000 - (y0 + 2 * add_y)
        offset_x = ((x0 + 2 * add_x + offset_y + 999) // 1000) * 1000 - (x0 + 2 * add_x + offset_y)
        


        # Coordinates of both edges at the end.
        p3 = (p2[0] + offset_y, p2[1] + offset_y)
        p4 = (p1[0] + offset_y, p1[1] + offset_y)

        p34_center_x = (p3[0] + p4[0]) / 2
        p34_center_y = (p3[1] + p4[1]) / 2

        # Connecting polygon.
        cell.shapes(layer).insert(pya.Polygon([pya.Point.from_dpoint(pya.DPoint(*p)) for p in [p1, p2, p3, p4]]))

        # Bend B
        bend_b_cell = temp_layout.create_cell("BEND45_B")
        draw_arc_segment(bend_b_cell, temp_layer_index, radius, width, -math.pi / 2 + math.pi, -math.pi / 4 + math.pi)
        bend_b_region = pya.Region(bend_b_cell.begin_shapes_rec(temp_layer_index))
        cell.shapes(layer).insert(
            bend_b_region.transformed(pya.ICplxTrans(1.0, 0, False, x0 + 2 * add_x + offset_y, y0 + 2 * add_y + offset_y - 2 * radius))
        )

        # Straight waveguide at the end.
        cell.shapes(layer).insert(pya.Box.from_dbox(pya.DBox(
            x0 + 2 * add_x + offset_y,
            y0 + 2 * add_y + offset_y - width / 2,
            x0 + 2 * add_x + offset_y + offset_x,
            y0 + 2 * add_y + offset_y + width / 2
        )))
        if trace is not None:
            end_x = x0 + 2 * add_x + offset_y
            end_y = y0 + 2 * add_y + offset_y
            trace.extend([arc((x0, y0 + radius), radius, -90, 45),
                          line((center_x, center_y), (p34_center_x, p34_center_y)),
                          arc((end_x, end_y - radius), radius, 135, -45),
                          line((end_x, end_y), (end_x + offset_x, end_y))])
        return math.pi * radius / 2 + math.sqrt(2) * offset_y + offset_x


    def draw_taper(cell, layer, start_width, end_width, length):
        """
        Draw a tapered waveguide.

        - cell: Target cell.
        - layer: Target layer.
        - start_width: Start width.
        - end_width: End width.
        - length: Taper length.
        """
        w0 = start_width
        w1 = end_width
        l  = length

        pts = [
            pya.Point.from_dpoint(pya.DPoint(0, -w0 / 2)),
            pya.Point.from_dpoint(pya.DPoint(0,  w0 / 2)),
            pya.Point.from_dpoint(pya.DPoint(l,  w1 / 2)),
            pya.Point.from_dpoint(pya.DPoint(l, -w1 / 2))
        ]

        cell.shapes(layer).insert(pya.Polygon(pts))


    def draw_taper_exp(cell, layer, start_width, end_width, length, exponent=1.0, num=64):
        """
        Draw an exponential waveguide taper.

        - cell: Target cell.
        - layer: Target layer.
        - start_width: Start width.
        - end_width: End width.
        - length: Taper length.
        - exponent: Taper exponent.
        - num: Number of subdivisions.
        """
        w0 = start_width
        w1 = end_width
        l  = length

        ratio = w1 / w0
        pts = []
        for i in range(num + 1):
            t  = i / num
            x  = l * t
            w  = w0 * pow(ratio, pow(t, exponent))
            pts.append(pya.Point.from_dpoint(pya.DPoint(x,  w / 2)))
        for i in range(num, -1, -1):
            t  = i / num
            x  = l * t
            w  = w0 * pow(ratio, pow(t, exponent))
            pts.append(pya.Point.from_dpoint(pya.DPoint(x, -w / 2)))

        cell.shapes(layer).insert(pya.Polygon(pts))
        


    # Port helpers are imported from photonic_workbench.ports.


    def draw_cross_mark(cell, layer, center, length, width):
        """
        Draw a cross mark.

        Parameters:
        - cell: Target cell.
        - layer: Target layer (pya.LayerInfo or pya.LayerIndex).
        - center: Center coordinates (pya.DPoint).
        - length: Line length [um].
        - width: Line width [um].
        """
        l = length
        w = width
        cx = center.x
        cy = center.y

        # Horizontal line.
        h_box = pya.Box(
            int(cx - l / 2), int(cy - w / 2),
            int(cx + l / 2), int(cy + w / 2)
        )
        # Vertical line.
        v_box = pya.Box(
            int(cx - w / 2), int(cy - l / 2),
            int(cx + w / 2), int(cy + l / 2)
        )

        reg = pya.Region()
        reg.insert(h_box)
        reg.insert(v_box)

        cell.shapes(layer).insert(reg)


    class GC_Focusing(pya.PCellDeclarationHelper):
        """
        Fan-shaped grating coupler with a silicon base and rib grating.
        Mirrored horizontally to extend to the left.
        """
        def __init__(self):
            super().__init__()

            # Parameters.
            self.param("pitch", self.TypeDouble, "Pitch (µm)", default=0.654)
            self.param("duty", self.TypeDouble, "Duty Cycle (0.0-1.0)", default=0.5)
            self.param("n_periods", self.TypeInt, "Number of Periods", default=25)
            self.param("angle", self.TypeDouble, "Opening Angle (degree)", default=30.0)
            self.param("focus_length", self.TypeDouble, "Focus Length (µm)", default=20.0)
            self.param("wg_width", self.TypeDouble, "Input Waveguide Width (µm)", default=0.44)
            self.param("si_layer", self.TypeLayer, "Si Layer", default=layers["WG0.core"])
            self.param("rib_layer", self.TypeLayer, "Rib Layer", default=layers.get("WG0.slab"))
            self.param("nodmy_layer", self.TypeLayer, "No-Dummy Layer", default=layers["system.nodmy"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"GC_Fan_Rib_Rev(P={self.pitch:.3f}, D={self.duty:.2f}, Ang={self.angle:.1f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            # Shared constants.
            half_angle_rad = (self.angle / 2.0) * (math.pi / 180.0)
            grating_length = self.n_periods * self.pitch
            r_start = self.focus_length
            r_end = r_start + grating_length
            
            # Rib overhang.
            margin = 1.5 
            
            # Extend the silicon layer by 1.0 um.
            si_extension = 1.0
            r_si_end = r_end + si_extension

            # Bounds for the NODMY region.
            max_y_abs = 0.0

            # ---------------------------
            # 1. Draw the silicon base fan, mirrored horizontally.
            # ---------------------------
            si_pts = []
            
            # Start point at the waveguide input (0, 0).
            si_pts.append(pya.DPoint(0, self.wg_width / 2.0))
            si_pts.append(pya.DPoint(0, -self.wg_width / 2.0))

            # End arc at r_si_end, including the 1 um radius extension.
            arc_len = r_si_end * (half_angle_rad * 2)
            num_pts = int(arc_len / 0.1) + 4
            
            for i in range(num_pts + 1):
                a = -half_angle_rad + (2 * half_angle_rad * i / num_pts)
                # Mirror: x = -r * cos(a).
                x = -r_si_end * math.cos(a)
                y = r_si_end * math.sin(a)
                si_pts.append(pya.DPoint(x, y))
                
                # Include the silicon extent in the NODMY bounds.
                if abs(y) > max_y_abs:
                    max_y_abs = abs(y)

            self.cell.shapes(self.si_layer).insert(pya.DPolygon(si_pts))

            # ---------------------------
            # 2. Draw the rib grating, mirrored horizontally.
            # ---------------------------
            for n in range(self.n_periods):
                r_in = r_start + n * self.pitch
                r_out = r_in + self.pitch * self.duty
                
                # Calculate the angular extension from the inner radius.
                current_arc_len_half = r_in * half_angle_rad
                extended_arc_len_half = current_arc_len_half + margin
                extended_half_angle = extended_arc_len_half / r_in

                rib_pts = []
                rib_arc_len = r_out * (extended_half_angle * 2)
                rib_num_pts = int(rib_arc_len / 0.1) + 4

                # Outer arc.
                for i in range(rib_num_pts + 1):
                    a = -extended_half_angle + (2 * extended_half_angle * i / rib_num_pts)
                    x = -r_out * math.cos(a) # Mirrored.
                    y = r_out * math.sin(a)
                    rib_pts.append(pya.DPoint(x, y))
                    
                    # Track the maximum y coordinate for NODMY.
                    if abs(y) > max_y_abs:
                        max_y_abs = abs(y)
                
                # Inner arc.
                for i in range(rib_num_pts, -1, -1):
                    a = -extended_half_angle + (2 * extended_half_angle * i / rib_num_pts)
                    x = -r_in * math.cos(a) # Mirrored.
                    y = r_in * math.sin(a)
                    rib_pts.append(pya.DPoint(x, y))

                self.cell.shapes(self.rib_layer).insert(pya.DPolygon(rib_pts))

            # ---------------------------
            # 3. NODMY rectangle enclosing the full structure.
            # ---------------------------
            # Extra margin.
            bbox_margin = 5.0
            
            # Outermost rib radius.
            r_max_outer = r_start + (self.n_periods - 1) * self.pitch + self.pitch * self.duty
            
            # Use the farther of the silicon end and the outermost rib for the left edge.
            x_min_abs = max(r_max_outer, r_si_end)
            
            nodmy_box = pya.DBox(
                -x_min_abs - bbox_margin, 
                -max_y_abs - bbox_margin, 
                0, 
                max_y_abs + bbox_margin
            )
            self.cell.shapes(self.nodmy_layer).insert(nodmy_box)

            # ---------------------------
            # 4. Add ports.
            # ---------------------------
            if self.ports and self.si_layer in PORT_LAYER_MAP:
                # Connect from the right: orientation is 0 degrees (rightward).
                add_port(self.cell, "2", pya.DPoint(0, 0), 0, self.wg_width, layers["system.text"], PORT_LAYER_MAP[self.si_layer])
                
                # Mirror the output port center as well.
                center_x = -(r_start + grating_length / 2.0)
                add_port(self.cell, "1", pya.DPoint(center_x, 0), 180, r_end * math.sin(half_angle_rad)*2, layers["system.text"], PORT_LAYER_MAP[self.si_layer], port_type="vertical")

            record_component(self, "GC_Focusing", [self.si_layer, self.rib_layer], ['pitch', 'duty', 'n_periods', 'angle', 'focus_length', 'wg_width'])


    class GC_Focusing_Elliptic(pya.PCellDeclarationHelper):
        """
        Fan-shaped grating coupler using confocal ellipses.
        - Mirrored horizontally to extend to the left.
        - Elliptical geometry for phase matching.
        - Extended silicon backing.
        """
        def __init__(self):
            super().__init__()

            # Geometry parameters.
            self.param("pitch", self.TypeDouble, "Pitch (µm)", default=0.654)
            self.param("duty", self.TypeDouble, "Duty Cycle (0.0-1.0)", default=0.5)
            self.param("n_periods", self.TypeInt, "Number of Periods", default=25)
            self.param("angle", self.TypeDouble, "Opening Angle (degree)", default=30.0)
            self.param("focus_length", self.TypeDouble, "Focus Length (µm)", default=20.0)
            self.param("wg_width", self.TypeDouble, "Input Waveguide Width (µm)", default=0.44)
            
            # Physical parameters for the ellipse calculation.
            self.param("n_eff", self.TypeDouble, "Effective Index (neff)", default=2.57)
            self.param("n_clad", self.TypeDouble, "Cladding Index (nclad)", default=1.45)
            self.param("theta_deg", self.TypeDouble, "Fiber Angle (degree)", default=8.0)

            # Layer parameters.
            self.param("si_layer", self.TypeLayer, "Si Layer", default=layers["WG0.core"])
            self.param("rib_layer", self.TypeLayer, "Rib Layer", default=layers.get("WG0.slab"))
            self.param("nodmy_layer", self.TypeLayer, "No-Dummy Layer", default=layers["system.nodmy"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"GC_Elliptic(P={self.pitch:.3f}, Ang={self.angle:.1f}, Th={self.theta_deg:.1f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            # Shared constants.
            half_angle_rad = (self.angle / 2.0) * (math.pi / 180.0)
            grating_length = self.n_periods * self.pitch
            r_start = self.focus_length
            r_end = r_start + grating_length
            
            # Calculate eccentricity e.
            # Phase matching: neff * r - nclad * sin(theta) * x = const.
            # In polar coordinates: r = C / (1 - e * cos(a)).
            theta_rad = self.theta_deg * (math.pi / 180.0)
            e = (self.n_clad * math.sin(theta_rad)) / self.n_eff

            # Helper for the elliptical radius.
            # r0: Radius at angle 0, along the central axis.
            # ang: Angle from the central axis.
            def get_r(r0, ang):
                return r0 * (1.0 - e) / (1.0 - e * math.cos(ang))

            # Rib overhang [um].
            margin = 1.5 
            
            # Silicon extension, at least 1.0 um.
            si_extension = 1.5
            r_si_end_axis = r_end + si_extension

            # Track the maximum y coordinate for NODMY.
            max_y_abs = 0.0

            # ---------------------------
            # 1. Draw the silicon base fan.
            # ---------------------------
            si_pts = []
            
            # Start point at the waveguide input.
            si_pts.append(pya.DPoint(0, self.wg_width / 2.0))
            si_pts.append(pya.DPoint(0, -self.wg_width / 2.0))

            # Elliptical end arc.
            # Estimate the sampling resolution from the axial radius.
            r_si_max = get_r(r_si_end_axis, 0) # Use the axial radius as a sampling estimate.
            arc_len = r_si_max * (half_angle_rad * 2)
            num_pts = int(arc_len / 0.1) + 8
            
            for i in range(num_pts + 1):
                a = -half_angle_rad + (2 * half_angle_rad * i / num_pts)
                
                # Calculate the elliptical radius.
                r_local = get_r(r_si_end_axis, a)
                
                # Mirror horizontally toward negative x.
                x = -r_local * math.cos(a)
                y = r_local * math.sin(a)
                si_pts.append(pya.DPoint(x, y))
                
                if abs(y) > max_y_abs:
                    max_y_abs = abs(y)

            self.cell.shapes(self.si_layer).insert(pya.DPolygon(si_pts))

            # ---------------------------
            # 2. Draw the rib grating.
            # ---------------------------
            for n in range(self.n_periods):
                # Radius on the central axis.
                r_in_axis = r_start + n * self.pitch
                r_out_axis = r_in_axis + self.pitch * self.duty
                
                # Approximate the angular extension using the axial radius r_in_axis.
                current_arc_len_half = r_in_axis * half_angle_rad
                extended_arc_len_half = current_arc_len_half + margin
                extended_half_angle = extended_arc_len_half / r_in_axis

                rib_pts = []
                
                # Number of sampled points.
                rib_arc_len = r_out_axis * (extended_half_angle * 2)
                rib_num_pts = int(rib_arc_len / 0.1) + 4

                # Outer elliptical arc.
                for i in range(rib_num_pts + 1):
                    a = -extended_half_angle + (2 * extended_half_angle * i / rib_num_pts)
                    r_local = get_r(r_out_axis, a)
                    x = -r_local * math.cos(a)
                    y = r_local * math.sin(a)
                    rib_pts.append(pya.DPoint(x, y))
                    
                    if abs(y) > max_y_abs:
                        max_y_abs = abs(y)
                
                # Inner elliptical arc, in reverse order.
                for i in range(rib_num_pts, -1, -1):
                    a = -extended_half_angle + (2 * extended_half_angle * i / rib_num_pts)
                    r_local = get_r(r_in_axis, a)
                    x = -r_local * math.cos(a)
                    y = r_local * math.sin(a)
                    rib_pts.append(pya.DPoint(x, y))

                self.cell.shapes(self.rib_layer).insert(pya.DPolygon(rib_pts))

            # ---------------------------
            # 3. NODMY bounding box.
            # ---------------------------
            bbox_margin = 5.0
            
            # Calculate the left edge.
            # Use the farther of the silicon tip and the outermost rib tip.
            # At a = 0, cos(a) = 1 minimizes the denominator and maximizes the axial radius.
            
            r_rib_outer_axis = r_start + (self.n_periods - 1) * self.pitch + self.pitch * self.duty
            r_rib_max = get_r(r_rib_outer_axis, 0)
            r_si_max = get_r(r_si_end_axis, 0)
            
            x_min_abs = max(r_rib_max, r_si_max)

            nodmy_box = pya.DBox(
                -x_min_abs - bbox_margin, 
                -max_y_abs - bbox_margin, 
                0, 
                max_y_abs + bbox_margin
            )
            self.cell.shapes(self.nodmy_layer).insert(nodmy_box)

            # ---------------------------
            # 4. Add ports.
            # ---------------------------
            if self.ports and self.si_layer in PORT_LAYER_MAP:
                # Input port on the narrow waveguide side.
                add_port(self.cell, "2", pya.DPoint(0, 0), 0, self.wg_width, layers["system.text"], PORT_LAYER_MAP[self.si_layer])
                
                # Output port approximating the fiber coupling position.
                # Grating center position.
                center_dist_axis = r_start + grating_length / 2.0
                # Place the port on the central axis as a geometric approximation.
                center_x = -get_r(center_dist_axis, 0)
                
                # Approximate the port width by the terminal y span.
                port_width = r_end * math.sin(half_angle_rad) * 2
                add_port(self.cell, "1", pya.DPoint(center_x, 0), 180, port_width, layers["system.text"], PORT_LAYER_MAP[self.si_layer], port_type="vertical")

            record_component(self, "GC_Focusing_Elliptic", [self.si_layer, self.rib_layer], ['pitch', 'duty', 'n_periods', 'angle', 'focus_length', 'wg_width', 'n_eff', 'n_clad', 'theta_deg'])


    class WG_Straight(pya.PCellDeclarationHelper):
        """
        Straight waveguide.
        """
        def __init__(self):
            super().__init__()

            self.param("width", self.TypeDouble, "Waveguide width (um)", default=defaults.width_um)
            self.param("length", self.TypeDouble, "Length (um)", default=10.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Waveguide(L={self.length:.3f}, W={self.width:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w = self.width / dbu
            l = self.length / dbu

            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(0, -w / 2, l, w / 2)))

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.width, layers["system.text"], port_lyr)
                add_port(self.cell, "2", pya.DPoint(self.length, 0), 0, self.width, layers["system.text"], port_lyr)

            record_component(self, "WG_Straight", [self.layer], ['width', 'length'], length=self.length,
                             traces={("1","2"): [line((0,0),(l,0))]})


    class WG_Taper(pya.PCellDeclarationHelper):
        """
        Tapered waveguide.
        """
        def __init__(self):
            super().__init__()

            self.param("start_width", self.TypeDouble, "Start width (um)", default=defaults.width_um)
            self.param("end_width", self.TypeDouble, "End width (um)", default=1.0)
            self.param("length", self.TypeDouble, "Length (um)", default=10.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Taper(L={self.length:.3f}, W0={self.start_width:.3f}, W1={self.end_width:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            l = self.length / dbu
            w0 = self.start_width / dbu
            w1 = self.end_width / dbu

            draw_taper(self.cell, self.layer, w0, w1, l)

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.start_width, layers["system.text"], port_lyr)
                add_port(self.cell, "2", pya.DPoint(self.length, 0), 0, self.end_width, layers["system.text"], port_lyr)

            record_component(self, "WG_Taper", [self.layer], ['start_width', 'end_width', 'length'], length=self.length,
                             traces={("1","2"): [line((0,0),(l,0))]})


    class WG_TaperExp(pya.PCellDeclarationHelper):
        """
        Exponential waveguide taper.
        """
        def __init__(self):
            super().__init__()
            self.param("start_width", self.TypeDouble, "Start width (µm)", default=defaults.width_um)
            self.param("end_width",   self.TypeDouble, "End width (µm)",   default=1.0)
            self.param("length",      self.TypeDouble, "Length (µm)",      default=10.0)
            self.param("exponent",    self.TypeDouble, "Exponent",         default=1.0)
            self.param("layer",       self.TypeLayer,  "Layer",             default=layers["WG0.core"])
            self.param("ports",       self.TypeBoolean,"Add Ports",         default=True)

        def display_text_impl(self):
            return f"ExpTaper(L={self.length:.3f}, W0={self.start_width:.3f}, W1={self.end_width:.3f}, k={self.exponent:.2f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            draw_taper_exp(
                self.cell,
                self.layer,
                self.start_width / dbu,
                self.end_width   / dbu,
                self.length      / dbu,
                self.exponent
            )
            if self.ports and self.layer in PORT_LAYER_MAP:
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.start_width, layers["system.text"], port_lyr)
                add_port(self.cell, "2", pya.DPoint(self.length, 0), 0, self.end_width, layers["system.text"], port_lyr)

            record_component(self, "WG_TaperExp", [self.layer], ['start_width', 'end_width', 'length', 'exponent'], length=self.length,
                             traces={("1","2"): [line((0,0),(self.length/dbu,0))]})


    class WG_Termination(pya.PCellDeclarationHelper):
        """One-port quadratic taper ending at a finite-width silicon tip."""
        def __init__(self):
            super().__init__()
            self.param("width", self.TypeDouble, "Input width [um]", default=defaults.width_um)
            self.param("tip_width", self.TypeDouble, "Tip width [um]", default=0.10)
            self.param("length", self.TypeDouble, "Length [um]", default=80.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Termination(L={self.length:g}, W={self.width:g}, tip={self.tip_width:g})"

        def coerce_parameters_impl(self):
            if (not all(math.isfinite(v) for v in (self.width, self.tip_width, self.length))
                    or not 2 * self.layout.dbu <= self.tip_width <= self.width
                    or self.length < self.layout.dbu):
                raise ValueError("Termination requires finite dimensions, "
                                 "2*dbu <= tip_width <= width, and length >= dbu.")

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            # Continuous slow-tip profile: w(x) = tip + (width-tip)*(1-x/L)^2.
            # Bound each edge's chord error to dbu/4 before grid snapping.
            count = max(16, math.ceil(math.sqrt((self.width - self.tip_width) / (2 * dbu))))
            upper = [pya.DPoint(self.length * i / count,
                               (self.tip_width + (self.width - self.tip_width)
                                * (1 - i / count) ** 2) / 2).to_itype(dbu)
                     for i in range(count + 1)]
            lower = [pya.Point(p.x, -p.y) for p in reversed(upper)]
            self.cell.shapes(self.layer).insert(pya.Polygon(upper + lower))
            if self.ports and self.layer in PORT_LAYER_MAP:
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.width,
                         layers["system.text"], PORT_LAYER_MAP[self.layer])
            record_component(self, "WG_Termination", [self.layer], ['width', 'tip_width', 'length'])


    class WG_RectSpiral(pya.PCellDeclarationHelper):
        """
        Rectangular spiral delay line combining arcs and straight sections.
        """
        def __init__(self):
            super().__init__()

            self.param("width", self.TypeDouble, "Waveguide width (um)", default=defaults.width_um)
            self.param("radius", self.TypeDouble, "Bend radius (um)", default=defaults.bend_radius_um)
            self.param("interval", self.TypeDouble, "Center-to-center interval (um)", default=5.0)
            self.param("inner_length", self.TypeDouble, "Inner Straight Length (um)", default=40.0)
            self.param("loops", self.TypeInt, "Number of Loops", default=10)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"RectSpiral(R={self.radius:.3f}, N={self.loops}, I={self.interval:.3f})"

        def transformation_from_shape_impl(self):
            return pya.Trans(0, 0)

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w = self.width / dbu
            r = self.radius / dbu
            pitch = self.interval / dbu
            
            # Straight section lengths [horizontal, vertical].
            current_lens = [self.inner_length / dbu, self.inner_length / dbu]

            # Current drawing position and heading.
            current_pt = pya.DPoint(0, 0)
            current_angle = 0.0 # Radians (0 = east).

            # Port 1 (Start)
            if self.ports and self.layer in PORT_LAYER_MAP:
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.width, layers["system.text"], port_lyr)

            total_segments = self.loops * 4
            physical_length = 0.0
            trace = []

            for i in range(total_segments):
                # 1. Straight section.
                l = current_lens[i % 2]
                physical_length += (max(0, l) + math.pi * r / 2) * dbu
                
                if l > 0:
                    # Forward vector u and leftward normal v, rotated by +90 degrees.
                    ux = math.cos(current_angle)
                    uy = math.sin(current_angle)
                    vx = -uy
                    vy = ux
                    
                    # Calculate the four corners of the straight section.
                    # P1: Start Right
                    p1 = current_pt + pya.DPoint(vx * (-w/2), vy * (-w/2))
                    # P2: End Right
                    p2 = p1 + pya.DPoint(ux * l, uy * l)
                    # P3: End Left
                    p3 = current_pt + pya.DPoint(ux * l, uy * l) + pya.DPoint(vx * (w/2), vy * (w/2))
                    # P4: Start Left
                    p4 = current_pt + pya.DPoint(vx * (w/2), vy * (w/2))
                    
                    poly_pts = [p1, p2, p3, p4]
                    
                    # Convert DPoint to integer Point.
                    int_pts = [pya.Point.from_dpoint(p) for p in poly_pts]
                    self.cell.shapes(self.layer).insert(pya.Polygon(int_pts))

                    trace.append(line((current_pt.x,current_pt.y),
                                      (current_pt.x+ux*l,current_pt.y+uy*l)))
                    # Advance the position by the straight section length.
                    current_pt += pya.DPoint(ux * l, uy * l)

                # Increase the next straight section in this direction by one pitch.
                current_lens[i % 2] += pitch

                # 2. Corner: 90-degree left bend.
                
                # Center of curvature: R to the left of the heading (+90 degrees).
                center_angle = current_angle + math.pi/2
                center_pt = current_pt + pya.DPoint(r * math.cos(center_angle), r * math.sin(center_angle))

                # Start and end angles of the arc.
                arc_ang_start = current_angle - math.pi/2
                arc_ang_end = current_angle
                trace.append(arc((center_pt.x,center_pt.y),r,math.degrees(arc_ang_start),90))

                # Calculate the number of subdivisions.
                arc_length = r * abs(arc_ang_end - arc_ang_start)
                base = max(int(arc_length / 100), 1)
                num_points = int(2 ** math.ceil(math.log(base, 2)))
                num_points = max(num_points, 8)

                pts = []
                # Outer edge (right of the path): radius r + w/2.
                for j in range(num_points + 1):
                    theta = arc_ang_start + (arc_ang_end - arc_ang_start) * j / num_points
                    x = center_pt.x + (r + w/2) * math.cos(theta)
                    y = center_pt.y + (r + w/2) * math.sin(theta)
                    pts.append(pya.Point.from_dpoint(pya.DPoint(x, y)))

                # Inner edge (left of the path): radius r - w/2.
                for j in reversed(range(num_points + 1)):
                    theta = arc_ang_start + (arc_ang_end - arc_ang_start) * j / num_points
                    x = center_pt.x + (r - w/2) * math.cos(theta)
                    y = center_pt.y + (r - w/2) * math.sin(theta)
                    pts.append(pya.Point.from_dpoint(pya.DPoint(x, y)))

                self.cell.shapes(self.layer).insert(pya.Polygon(pts))

                # Rotate the heading by 90 degrees and advance to the arc end.
                current_angle += math.pi/2
                # End position: R from the center in direction arc_ang_end.
                current_pt = center_pt + pya.DPoint(r * math.cos(arc_ang_end), r * math.sin(arc_ang_end))

            # Port 2 (End)
            if self.ports and self.layer in PORT_LAYER_MAP:
                port_ang_deg = math.degrees(current_angle)
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "2", current_pt * dbu, port_ang_deg, self.width, layers["system.text"], port_lyr)

            record_component(self, "WG_RectSpiral", [self.layer], ['width', 'radius', 'interval', 'inner_length', 'loops'], length=physical_length,
                             traces={("1","2"): trace})


    class WG_EdgeCoupler(pya.PCellDeclarationHelper):
        """
        Edge Coupler (Spot-size Converter)
        Straight input waveguide, taper, and straight output waveguide.
        Optionally cover the entire structure with ND_LAYER.
        """

        def __init__(self):
            super().__init__()

            # Parameters.
            self.param("wg1_width", self.TypeDouble, "Input WG width (um)", default=defaults.width_um)
            self.param("wg1_length", self.TypeDouble, "Input WG length (um)", default=5.0)
            self.param("wg2_width", self.TypeDouble, "Output WG width (um)", default=0.2)
            self.param("wg2_length", self.TypeDouble, "Output WG length (um)", default=100.0)
            self.param("taper_length", self.TypeDouble, "Taper length (um)", default=20.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"EdgeCoupler(W1={self.wg1_width:.3f}, W2={self.wg2_width:.3f}, Lt={self.taper_length:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            cell = self.cell
            ly = self.layout

            # Convert to database units.
            w1 = int(round(self.wg1_width / dbu))
            w2 = int(round(self.wg2_width / dbu))
            l1 = int(round(self.wg1_length / dbu))
            l2 = int(round(self.wg2_length / dbu))
            lt = int(round(self.taper_length / dbu))

            total_length = l1 + lt + l2

            # Straight input waveguide.
            box1 = pya.Box(0, -w1 // 2, l1, w1 // 2)
            cell.shapes(self.layer).insert(box1)

            # Taper section.
            taper_pts = [
                pya.Point(l1, -w1 // 2),
                pya.Point(l1,  w1 // 2),
                pya.Point(l1 + lt,  w2 // 2),
                pya.Point(l1 + lt, -w2 // 2)
            ]
            taper_polygon = pya.Polygon(taper_pts)
            cell.shapes(self.layer).insert(taper_polygon)

            # Straight output waveguide.
            box2 = pya.Box(l1 + lt, -w2 // 2, l1 + lt + l2, w2 // 2)
            cell.shapes(self.layer).insert(box2)

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(cell, "1", pya.DPoint(0, 0), 180, self.wg1_width, layers["system.text"], port_lyr)
                add_port(cell, "2", pya.DPoint(total_length * dbu, 0), 0, self.wg2_width, layers["system.text"], port_lyr)

            record_component(self, "WG_EdgeCoupler", [self.layer], ['wg1_width', 'wg1_length', 'wg2_width', 'wg2_length', 'taper_length'], length=total_length * dbu,
                             traces={("1","2"): [line((0,0),(total_length,0))]})


    class WG_Bend90(pya.PCellDeclarationHelper):
        """
        90-degree waveguide bend.
        """
        def __init__(self):
            super().__init__()

            self.param("width", self.TypeDouble, "Waveguide width (um)", default=defaults.width_um)
            self.param("radius", self.TypeDouble, "Bend radius (um)", default=defaults.bend_radius_um)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Bend(R={self.radius:.3f}, W={self.width:.3f})"

        def transformation_from_shape_impl(self):
            return pya.Trans(0, 0)

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            r = self.radius / dbu
            w = self.width / dbu

            draw_arc_segment(self.cell, self.layer, r, w, -math.pi/2, 0, None)

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.width, layers["system.text"], port_lyr)
                add_port(self.cell, "2", pya.DPoint(self.radius, self.radius), 90, self.width, layers["system.text"], port_lyr)

            record_component(self, "WG_Bend90", [self.layer], ['width', 'radius'], length=math.pi * self.radius / 2,
                             traces={("1","2"): [arc((0,r),r,-90,90)]})


    class WG_SBend(pya.PCellDeclarationHelper):
        """
        S-bend waveguide.
        """
        def __init__(self):
            super().__init__()

            self.param("width", self.TypeDouble, "Waveguide width (um)", default=defaults.width_um)
            self.param("radius", self.TypeDouble, "Bend radius (um)", default=defaults.bend_radius_um)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"SBend(R={self.radius:.3f}, W={self.width:.3f})"

        def transformation_from_shape_impl(self):
            return pya.Trans(0, 0)
        
        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w = self.width / dbu
            r = self.radius / dbu

            trace = []
            physical_length = draw_sbend(self.cell, self.layer, w, r, trace=trace) * dbu

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                dx = 2 * r * (math.cos(-math.pi / 4) - math.cos(-math.pi / 2))
                dy = 2 * r * (math.sin(-math.pi / 4) - math.sin(-math.pi / 2))

                abs_y = dy
                offset_y = math.ceil(abs_y * dbu) / dbu - abs_y
                abs_x = dx + offset_y
                offset_x = math.ceil(abs_x * dbu) / dbu - abs_x

                x_end = (dx + offset_x + offset_y) * dbu
                y_end = (dy + offset_y) * dbu

                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.width, layers["system.text"], port_lyr)
                add_port(self.cell, "2", pya.DPoint(x_end, y_end), 0, self.width, layers["system.text"], port_lyr)

            record_component(self, "WG_SBend", [self.layer], ['width', 'radius'], length=physical_length,
                             traces={("1","2"): trace})


    class WG_SBendCos(pya.PCellDeclarationHelper):
        """
        Cosine S-bend with normal offsets and corrected endpoints.
        """

        def __init__(self):
            super().__init__()

            self.param("width", self.TypeDouble, "Waveguide width (um)", default=defaults.width_um)
            self.param("length", self.TypeDouble, "Horizontal length L (um)", default=50.0)
            self.param("offset", self.TypeDouble, "Vertical offset H (um)", default=10.0)
            self.param("num_points", self.TypeInt, "Number of points", default=128)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"SBendCos(L={self.length:.3f}, H={self.offset:.3f}, W={self.width:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w = self.width
            L = self.length
            H = self.offset
            num_pts = self.num_points

            center_pts = []
            for i in range(num_pts + 1):
                t = i / num_pts
                x = t * L
                y = H * (1 - math.cos(math.pi * t)) / 2
                center_pts.append((x, y))

            upper_pts = []
            lower_pts = []

            for i in range(num_pts + 1):
                if i == 0:
                    dx = center_pts[1][0] - center_pts[0][0]
                    dy = center_pts[1][1] - center_pts[0][1]
                elif i == num_pts:
                    dx = center_pts[-1][0] - center_pts[-2][0]
                    dy = center_pts[-1][1] - center_pts[-2][1]
                else:
                    dx = center_pts[i + 1][0] - center_pts[i - 1][0]
                    dy = center_pts[i + 1][1] - center_pts[i - 1][1]

                length = math.hypot(dx, dy)
                nx = -dy / length
                ny = dx / length

                x, y = center_pts[i]

                # Create the offset points.
                up = pya.DPoint(x + nx * w / 2, y + ny * w / 2)
                down = pya.DPoint(x - nx * w / 2, y - ny * w / 2)

                # Fix endpoint x coordinates to prevent drift.
                if i == 0:
                    up.x = 0
                    down.x = 0
                elif i == num_pts:
                    up.x = L
                    down.x = L

                upper_pts.append(up)
                lower_pts.append(down)

            pts = upper_pts + list(reversed(lower_pts))
            self.cell.shapes(self.layer).insert(pya.DPolygon(pts).to_itype(dbu))

            if self.ports and self.layer in PORT_LAYER_MAP:
                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.width, layers["system.text"], port_lyr)
                add_port(self.cell, "2", pya.DPoint(self.length, self.offset), 0, self.width, layers["system.text"], port_lyr)

            record_component(self, "WG_SBendCos", [self.layer], ['width', 'length', 'offset', 'num_points'], length=sum(math.dist(a, b) for a, b in zip(center_pts, center_pts[1:])),
                             traces={("1","2"): [line(*[(x/dbu,y/dbu) for x,y in center_pts])]})


    class WG_DirectionalCoupler(pya.PCellDeclarationHelper):
        """
        Directional coupler.
        """
        def __init__(self):
            super().__init__()
            self.param("width",            self.TypeDouble, "Waveguide width (µm)", default=defaults.width_um)
            self.param("coupler_length",   self.TypeDouble, "Coupler length (µm)", default=10.0)
            self.param("gap",              self.TypeDouble, "Gap (µm)", default=0.4)
            self.param("radius", self.TypeDouble, "Bend radius (um)", default=defaults.bend_radius_um)
            self.param("layer",            self.TypeLayer,  "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"DC(W={self.width:.2f}, L={self.coupler_length:.2f}, Gap={self.gap:.2f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w     = self.width          / dbu
            Lc    = self.coupler_length / dbu
            gap   = self.gap            / dbu
            sep   = gap / 2 + w / 2
            x1    = Lc / 2
            r = self.radius / dbu

            # Directional coupler body.
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-Lc / 2, + gap / 2, Lc / 2, w + gap / 2)))
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-Lc / 2, - w - gap / 2, Lc / 2, - gap / 2)))

            # Temporary layout for the S-bend.
            temp_layout = pya.Layout()
            temp_layer_index = temp_layout.insert_layer(pya.LayerInfo(self.layer.layer, self.layer.datatype))
            tmp_cell = temp_layout.create_cell("SBEND_TMP")
            access_trace = []
            access_length = draw_sbend(tmp_cell, temp_layer_index, w, r, x1, sep, trace=access_trace) * dbu
            region = pya.Region(tmp_cell.begin_shapes_rec(temp_layer_index))

            # Insert four rotated or mirrored copies into the cell.
            for trans in [
                pya.ICplxTrans(1.0, 0, False, 0, 0),
                pya.ICplxTrans(1.0, 0, True, 0, 0),
                pya.ICplxTrans(1.0, 180, False, 0, 0),
                pya.ICplxTrans(1.0, 180, True, 0, 0),
            ]:
                self.cell.shapes(self.layer).insert(region.transformed(trans))

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                dx = 2 * r * (math.cos(-math.pi / 4) - math.cos(-math.pi / 2))
                dy = 2 * r * (math.sin(-math.pi / 4) - math.sin(-math.pi / 2))

                offset_y = math.ceil((sep + dy) * dbu) / dbu - (sep + dy)
                offset_x = math.ceil((x1 + dx + offset_y) * dbu) / dbu - (x1 + dx + offset_y)

                x_end = (x1 + dx + offset_x + offset_y) * dbu
                y_end = (sep + dy + offset_y) * dbu

                port_lyr = PORT_LAYER_MAP[self.layer]
                add_port(self.cell, "1", pya.DPoint(-x_end, -y_end), 180, self.width, layers["system.text"], port_lyr)
                add_port(self.cell, "2", pya.DPoint(+x_end, -y_end), 0, self.width, layers["system.text"], port_lyr)
                add_port(self.cell, "3", pya.DPoint(-x_end, +y_end), 180, self.width, layers["system.text"], port_lyr)
                add_port(self.cell, "4", pya.DPoint(+x_end, +y_end), 0, self.width, layers["system.text"], port_lyr)

            physical_length = self.coupler_length + 2 * access_length
            arms = four_arms([line((0,sep),(x1,sep))] + access_trace)
            pairs = {pair: physical_length for pair in [("1", "2"), ("1", "4"), ("3", "2"), ("3", "4")]}
            record_component(self, "WG_DirectionalCoupler", [self.layer], ['width', 'coupler_length', 'gap', 'radius'], pairs=pairs, traces=join_arms(arms,pairs))


    class WG_MMI2x2(pya.PCellDeclarationHelper):
        """
        2×2 Multi-Mode Interference Coupler
        """
        def __init__(self):
            super().__init__()
            self.param("width",            self.TypeDouble, "Waveguide width (µm)", default=defaults.width_um)
            self.param("radius",           self.TypeDouble, "Bend radius (um)", default=defaults.bend_radius_um)
            self.param("taper_length",     self.TypeDouble, "Taper length (µm)", default=2.6)
            self.param("taper_end_width",  self.TypeDouble, "Taper end width (µm)", default=0.85)
            self.param("mmi_width",        self.TypeDouble, "MMI width (µm)", default=2.15)
            self.param("mmi_length",       self.TypeDouble, "MMI length (µm)", default=16.0)
            self.param("separation",       self.TypeDouble, "Separation (µm)", default=0.65)
            self.param("layer",            self.TypeLayer,  "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)
            self.param("use_sbend",        self.TypeBoolean, "Use S-Bend", default=False)

        def display_text_impl(self):
            return f"MMI2x2(W={self.width:.2f}, MMI={self.mmi_width:.2f}×{self.mmi_length:.2f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w       = self.width           / dbu
            tap_l   = self.taper_length    / dbu
            mmi_w   = self.mmi_width       / dbu
            mmi_l   = self.mmi_length      / dbu
            sep     = self.separation      / dbu
            taper_w = self.taper_end_width / dbu
            r       = self.radius          / dbu
            x1      = mmi_l / 2 + tap_l

            # MMI body.
            self.cell.shapes(self.layer).insert(
                pya.Box.from_dbox(pya.DBox(-mmi_l / 2, -mmi_w / 2, mmi_l / 2, mmi_w / 2))
            )

            # Temporary layout for the taper.
            temp_layout = pya.Layout()
            temp_layer_index = temp_layout.insert_layer(pya.LayerInfo(self.layer.layer, self.layer.datatype))
            tmp_taper = temp_layout.create_cell("TAPER_TMP")
            draw_taper(tmp_taper, temp_layer_index, w, taper_w, tap_l)
            taper_region_in = pya.Region(tmp_taper.begin_shapes_rec(temp_layer_index))

            # Place tapers.
            taper_transforms = [
                pya.ICplxTrans(1.0,   0, False, -x1,  sep),
                pya.ICplxTrans(1.0,   0, False, -x1, -sep),
                pya.ICplxTrans(1.0, 180, True,   x1,  sep),
                pya.ICplxTrans(1.0, 180, True,   x1, -sep),
            ]
            for trans in taper_transforms:
                self.cell.shapes(self.layer).insert(taper_region_in.transformed(trans))

            if self.use_sbend:
                # Place S-bends.
                tmp_sbend = temp_layout.create_cell("SBEND_TMP")
                access_trace = []
                access_length = draw_sbend(tmp_sbend, temp_layer_index, w, r, x1, sep, trace=access_trace) * dbu
                sbend_region = pya.Region(tmp_sbend.begin_shapes_rec(temp_layer_index))

                for trans in [
                    pya.ICplxTrans(1.0, 0, False, 0, 0),
                    pya.ICplxTrans(1.0, 0, True, 0, 0),
                    pya.ICplxTrans(1.0, 180, False, 0, 0),
                    pya.ICplxTrans(1.0, 180, True, 0, 0),
                ]:
                    self.cell.shapes(self.layer).insert(sbend_region.transformed(trans))

                # Place ports for the S-bends.
                if self.ports and self.layer in PORT_LAYER_MAP:
                    dx = 2 * r * (math.cos(-math.pi / 4) - math.cos(-math.pi / 2))
                    dy = 2 * r * (math.sin(-math.pi / 4) - math.sin(-math.pi / 2))
                    offset_y = math.ceil((sep + dy) * dbu) / dbu - (sep + dy)
                    offset_x = math.ceil((x1 + dx + offset_y) * dbu) / dbu - (x1 + dx + offset_y)
                    x_end = (x1 + dx + offset_x + offset_y) * dbu
                    y_end = (sep + dy + offset_y) * dbu

                    port_lyr = PORT_LAYER_MAP[self.layer]
                    add_port(self.cell, "1", pya.DPoint(-x_end, -y_end), 180, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "2", pya.DPoint(+x_end, -y_end), 0, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "3", pya.DPoint(-x_end, +y_end), 180, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "4", pya.DPoint(+x_end, +y_end), 0, self.width, layers["system.text"], port_lyr)

            else:
                # Place 90-degree bends and straight sections.
                offset_x = (math.ceil(x1 * dbu) / dbu - x1)
                offset_y = (math.ceil((sep + r) * dbu) / dbu - (sep + r))

                access_length = (math.pi * r / 2 + offset_x + offset_y) * dbu
                access_trace = [line((x1,sep),(x1+offset_x,sep)),
                                arc((x1+offset_x,sep+r),r,-90,90),
                                line((x1+offset_x+r,sep+r),(x1+offset_x+r,sep+r+offset_y))]
                tmp_bend = temp_layout.create_cell("BEND_TMP")
                draw_arc_segment(tmp_bend, temp_layer_index, r, w, -math.pi, -math.pi/2, None)
                bend_region = pya.Region(tmp_bend.begin_shapes_rec(temp_layer_index))

                bend_transforms = [
                    pya.ICplxTrans(1.0,   0, False, -mmi_l / 2 - tap_l - offset_x,  sep),
                    pya.ICplxTrans(1.0,   0, True,  -mmi_l / 2 - tap_l - offset_x, -sep),
                    pya.ICplxTrans(1.0, 180, True,   x1 + offset_x,                sep),
                    pya.ICplxTrans(1.0, 180, False,  x1 + offset_x,               -sep),
                ]
                for trans in bend_transforms:
                    self.cell.shapes(self.layer).insert(bend_region.transformed(trans))

                # Straight input and output sections.
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1 - offset_x, -w/2 + sep, -x1, w/2 + sep)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1 - offset_x, -w/2 - sep, -x1, w/2 - sep)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1, -w/2 + sep, x1 + offset_x, w/2 + sep)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1, -w/2 - sep, x1 + offset_x, w/2 - sep)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1 - offset_x - r - w / 2, sep + r, -x1 - offset_x - r + w / 2, sep + r + offset_y)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1 - offset_x - r - w / 2, -sep - r, -x1 - offset_x - r + w / 2, -sep - r - offset_y)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1 + offset_x + r - w / 2, sep + r, x1 + offset_x + r + w / 2, sep + r + offset_y)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1 + offset_x + r - w / 2, -sep - r, x1 + offset_x + r + w / 2, -sep - r - offset_y)))

                # Place ports for the 90-degree bends.
                if self.ports and self.layer in PORT_LAYER_MAP:
                    x_port_in  = (-x1 - offset_x - r) * dbu
                    x_port_out = ( x1 + offset_x + r) * dbu
                    y_top      = (sep + r + offset_y) * dbu
                    y_bot      = (-sep - r - offset_y) * dbu

                    port_lyr = PORT_LAYER_MAP[self.layer]
                    add_port(self.cell, "1", pya.DPoint(x_port_in,  y_bot), 270, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "2", pya.DPoint(x_port_out, y_bot), 270, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "3", pya.DPoint(x_port_in,  y_top), 90, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "4", pya.DPoint(x_port_out, y_top), 90, self.width, layers["system.text"], port_lyr)

            physical_length = self.mmi_length + 2 * self.taper_length + 2 * access_length
            right = [line((mmi_l/2,sep),(x1,sep))] + access_trace
            arms = four_arms(right)
            pairs = {pair: physical_length for pair in [("1", "2"), ("1", "4"), ("3", "2"), ("3", "4")]}
            record_component(self, "WG_MMI2x2", [self.layer], ['width', 'radius', 'taper_length', 'taper_end_width', 'mmi_width', 'mmi_length', 'separation', 'use_sbend'], pairs=pairs, traces=join_arms(arms,pairs))


    class WG_MMI1x2(pya.PCellDeclarationHelper):
        """
        1×2 Multi-Mode Interference Coupler
        """
        def __init__(self):
            super().__init__()
            self.param("width",            self.TypeDouble, "Waveguide width (µm)", default=defaults.width_um)
            self.param("radius",           self.TypeDouble, "Bend radius (um)", default=defaults.bend_radius_um)
            self.param("taper_length",     self.TypeDouble, "Taper length (µm)", default=2.0)
            self.param("taper_end_width",  self.TypeDouble, "Input taper end width (µm)", default=0.6)
            self.param("mmi_width",        self.TypeDouble, "MMI width (µm)", default=1.8)
            self.param("mmi_length",       self.TypeDouble, "MMI length (µm)", default=2.6)
            self.param("separation",       self.TypeDouble, "Separation (µm)", default=0.45)
            self.param("layer",            self.TypeLayer,  "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)
            self.param("use_sbend",        self.TypeBoolean, "Use S-Bend", default=False)
            self.param("output_taper_end_width", self.TypeDouble, "Output taper end width (µm)", default=-1.0)

        def display_text_impl(self):
            return f"MMI1x2(W={self.width:.2f}, MMI={self.mmi_width:.2f}×{self.mmi_length:.2f})"

        def coerce_parameters_impl(self):
            # Existing cells omit the new parameter and retain their shared taper width.
            if self.output_taper_end_width < 0:
                self.output_taper_end_width = self.taper_end_width

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w       = self.width           / dbu
            tap_l   = self.taper_length    / dbu
            mmi_w   = self.mmi_width       / dbu
            mmi_l   = self.mmi_length      / dbu
            sep     = self.separation      / dbu
            taper_w = self.taper_end_width / dbu
            r       = self.radius          / dbu
            x1      = mmi_l / 2 + tap_l
            offset_x = (math.ceil(x1 * dbu) / dbu - x1)
            offset_y = (math.ceil((sep + r) * dbu) / dbu - (sep + r))

            # MMI body.
            self.cell.shapes(self.layer).insert(
                pya.Box.from_dbox(pya.DBox(-mmi_l / 2, -mmi_w / 2, mmi_l / 2, mmi_w / 2))
            )

            # Create a temporary layout.
            temp_layout = pya.Layout()
            temp_layer_index = temp_layout.insert_layer(pya.LayerInfo(self.layer.layer, self.layer.datatype))

            # --- Taper in ---
            tmp_taper_in = temp_layout.create_cell("TAPER_IN_TMP")
            draw_taper(tmp_taper_in, temp_layer_index, w, taper_w, tap_l)
            taper_region_in = pya.Region(tmp_taper_in.begin_shapes_rec(temp_layer_index))
            self.cell.shapes(self.layer).insert(taper_region_in.transformed(
                pya.ICplxTrans(1.0, 0, False, -x1, 0)
            ))

            # --- Taper out ---
            tmp_taper_out = temp_layout.create_cell("TAPER_OUT_TMP")
            draw_taper(tmp_taper_out, temp_layer_index, self.output_taper_end_width / dbu, w, tap_l)
            taper_region_out = pya.Region(tmp_taper_out.begin_shapes_rec(temp_layer_index))
            for trans in [
                pya.ICplxTrans(1.0, 0, False, mmi_l / 2,  sep),
                pya.ICplxTrans(1.0, 0, False, mmi_l / 2, -sep),
            ]:
                self.cell.shapes(self.layer).insert(taper_region_out.transformed(trans))

            # Shared straight input section.
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1 - offset_x - r, -w/2, -x1, w/2)))

            input_length = (offset_x + r) * dbu
            if self.use_sbend:
                # S-bend.
                tmp_sbend = temp_layout.create_cell("SBEND_TMP")
                access_trace = []
                access_length = draw_sbend(tmp_sbend, temp_layer_index, w, r, x1, sep, trace=access_trace) * dbu
                sbend_region = pya.Region(tmp_sbend.begin_shapes_rec(temp_layer_index))

                for trans in [
                    pya.ICplxTrans(1.0, 0, False, 0, 0),  # Upper right.
                    pya.ICplxTrans(1.0, 0, True, 0, 0),   # Lower right.
                ]:
                    self.cell.shapes(self.layer).insert(sbend_region.transformed(trans))

                # Place ports for the S-bends.
                if self.ports and self.layer in PORT_LAYER_MAP:
                    dx = 2 * r * (math.cos(-math.pi / 4) - math.cos(-math.pi / 2))
                    dy = 2 * r * (math.sin(-math.pi / 4) - math.sin(-math.pi / 2))
                    offset_y_sbend = math.ceil((sep + dy) * dbu) / dbu - (sep + dy)
                    offset_x_sbend = math.ceil((x1 + dx + offset_y_sbend) * dbu) / dbu - (x1 + dx + offset_y_sbend)

                    x_port_in = (-x1 - offset_x - r) * dbu
                    x_end = (x1 + dx + offset_x_sbend + offset_y_sbend) * dbu
                    y_end = (sep + dy + offset_y_sbend) * dbu

                    port_lyr = PORT_LAYER_MAP[self.layer]
                    add_port(self.cell, "1", pya.DPoint(x_port_in, 0), 180, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "2", pya.DPoint(x_end, -y_end), 0, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "3", pya.DPoint(x_end, y_end), 0, self.width, layers["system.text"], port_lyr)

            else:
                # 90-degree bends.
                access_length = (math.pi * r / 2 + offset_x + offset_y) * dbu
                access_trace = [line((x1,sep),(x1+offset_x,sep)),
                                arc((x1+offset_x,sep+r),r,-90,90),
                                line((x1+offset_x+r,sep+r),(x1+offset_x+r,sep+r+offset_y))]
                tmp_bend = temp_layout.create_cell("BEND_TMP")
                draw_arc_segment(tmp_bend, temp_layer_index, r, w, -math.pi/2, 0, None)
                bend_region = pya.Region(tmp_bend.begin_shapes_rec(temp_layer_index))
                for trans in [
                    pya.ICplxTrans(1.0, 0, False, x1 + offset_x,  sep),
                    pya.ICplxTrans(1.0, 0, True,  x1 + offset_x, -sep),
                ]:
                    self.cell.shapes(self.layer).insert(bend_region.transformed(trans))

                # Straight output sections.
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1, -w/2 + sep, x1 + offset_x, w/2 + sep)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1, -w/2 - sep, x1 + offset_x, w/2 - sep)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1 + offset_x + r - w / 2, sep + r, x1 + offset_x + r + w / 2, sep + r + offset_y)))
                self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(x1 + offset_x + r - w / 2, -sep - r, x1 + offset_x + r + w / 2, -sep - r - offset_y)))

                # Place ports for the 90-degree bends.
                if self.ports and self.layer in PORT_LAYER_MAP:
                    x_port_in  = (-x1 - offset_x - r) * dbu
                    x_port_out = ( x1 + offset_x + r) * dbu
                    y_top      = (sep + r + offset_y) * dbu
                    y_bot      = (-sep - r - offset_y) * dbu

                    port_lyr = PORT_LAYER_MAP[self.layer]
                    add_port(self.cell, "1", pya.DPoint(x_port_in, 0), 180, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "2", pya.DPoint(x_port_out, y_bot), 270, self.width, layers["system.text"], port_lyr)
                    add_port(self.cell, "3", pya.DPoint(x_port_out, y_top), 90, self.width, layers["system.text"], port_lyr)

            physical_length = self.mmi_length + 2 * self.taper_length + input_length + access_length
            right = [line((mmi_l/2,sep),(x1,sep))] + access_trace
            arms = {"1": [line((-mmi_l/2,0),(-x1-offset_x-r,0))],
                    "2": reflected(right,1,-1), "3": right}
            pairs = {pair: physical_length for pair in [("1", "2"), ("1", "3")]}
            record_component(self, "WG_MMI1x2", [self.layer], ['width', 'radius', 'taper_length', 'taper_end_width', 'output_taper_end_width', 'mmi_width', 'mmi_length', 'separation', 'use_sbend'], pairs=pairs, traces=join_arms(arms,pairs))


    class WG_Microring(pya.PCellDeclarationHelper):
        """
        Microring Resonator
        """
        def __init__(self):
            super().__init__()
            self.param("width",            self.TypeDouble, "Waveguide width (µm)", default=defaults.width_um)
            self.param("bend_radius",      self.TypeDouble, "Bend radius (µm)", default=defaults.bend_radius_um)
            self.param("coupler_length",   self.TypeDouble, "Coupler length (µm)", default=5.0)
            self.param("gap",              self.TypeDouble, "Gap between waveguides (µm)", default=0.4)
            self.param("with_bus_waveguide",   self.TypeBoolean, "With bus waveguides", default=True)
            self.param("with_drop_waveguide",  self.TypeBoolean, "With drop waveguides", default=True)
            self.param("layer",            self.TypeLayer,  "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Microring(W={self.width:.2f}, L={self.coupler_length:.2f}, Gap={self.gap:.2f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w     = self.width          / dbu
            Lc    = self.coupler_length / dbu
            gap   = self.gap            / dbu
            sep   = gap / 2 + w / 2
            x1    = Lc / 2
            r     = self.bend_radius / dbu

            # Straight sections of the ring.
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1, -r - w / 2, x1, -r + w / 2)))
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1,  r - w / 2, x1,  r + w / 2)))

            # Temporary layout.
            temp_layout = pya.Layout()
            temp_layer_index = temp_layout.insert_layer(pya.LayerInfo(self.layer.layer, self.layer.datatype))

            # Draw one semicircular bend for reuse.
            tmp_bend = temp_layout.create_cell("BEND_TMP")
            draw_arc_segment(tmp_bend, temp_layer_index, r, w, -math.pi/2, math.pi/2, None)
            bend_region = pya.Region(tmp_bend.begin_shapes_rec(temp_layer_index))

            # Place the semicircular bends on both sides.
            bend_transforms = [
                pya.ICplxTrans(1.0,   0, False,  x1, -r),  # Lower right.
                pya.ICplxTrans(1.0, 180, True,  -x1, -r),  # Lower left.
            ]
            for trans in bend_transforms:
                self.cell.shapes(self.layer).insert(bend_region.transformed(trans))

            # Draw one S-bend for reuse.
            tmp_sbend = temp_layout.create_cell("SBEND_TMP")
            access_trace = []
            access_length = draw_sbend(tmp_sbend, temp_layer_index, w, r, x1, r + 2 * sep, trace=access_trace) * dbu
            sbend_region = pya.Region(tmp_sbend.begin_shapes_rec(temp_layer_index))

            # Bus waveguide.
            if self.with_bus_waveguide:
                # Straight section.
                self.cell.shapes(self.layer).insert(
                    pya.Box.from_dbox(pya.DBox(-x1, -r - 2 * sep - w / 2, x1, -r - 2 * sep + w / 2))
                )
                # S-bends on both sides.
                for trans in [
                    pya.ICplxTrans(1.0,   0, True,  0, 0),    # Right side, mirrored across the x axis.
                    pya.ICplxTrans(1.0, 180, False, 0, 0),    # Left side, rotated by 180 degrees.
                ]:
                    self.cell.shapes(self.layer).insert(sbend_region.transformed(trans))

            # Drop waveguide.
            if self.with_drop_waveguide:
                # Straight section.
                self.cell.shapes(self.layer).insert(
                    pya.Box.from_dbox(pya.DBox(-x1, r + 2 * sep - w / 2, x1, r + 2 * sep + w / 2))
                )
                # S-bends on both sides.
                for trans in [
                    pya.ICplxTrans(1.0,   0, False, 0, 0),    # Right side, original orientation.
                    pya.ICplxTrans(1.0, 180, True,  0, 0),    # Left side, mirrored across the x axis and rotated by 180 degrees.
                ]:
                    self.cell.shapes(self.layer).insert(sbend_region.transformed(trans))

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                dx = 2 * r * (math.cos(-math.pi / 4) - math.cos(-math.pi / 2))
                dy = 2 * r * (math.sin(-math.pi / 4) - math.sin(-math.pi / 2))

                offset_y = math.ceil((r + 2 * sep + dy) * dbu) / dbu - (r + 2 * sep + dy)
                offset_x = math.ceil((x1 + dx + offset_y) * dbu) / dbu - (x1 + dx + offset_y)

                x_end = x1 + dx + offset_x + offset_y
                y_end = r + 2 * sep + dy + offset_y

                ports = []
                if self.with_bus_waveguide:
                    ports += [
                        ("1", -x_end, -y_end, 0),
                        ("2",  x_end, -y_end, 180),
                    ]
                if self.with_drop_waveguide:
                    ports += [
                        ("3", -x_end,  y_end, 0),
                        ("4",  x_end,  y_end, 180),
                    ]

                port_lyr = PORT_LAYER_MAP[self.layer]
                for name, px, py, angle in ports:
                    add_port(self.cell, name, pya.DPoint(px * dbu, py * dbu), (angle + 180) % 360, self.width, layers["system.text"], port_lyr)

            through_length = self.coupler_length + 2 * access_length
            drop_length = through_length + self.coupler_length + math.pi * self.bend_radius
            pairs = {}
            if self.with_bus_waveguide:
                pairs[("1", "2")] = through_length
            if self.with_drop_waveguide:
                pairs[("3", "4")] = through_length
            if self.with_bus_waveguide and self.with_drop_waveguide:
                pairs.update({("1", "3"): drop_length, ("2", "4"): drop_length})
            traces = ring_traces(access_trace,r,x1,sep,0,pairs)
            record_component(self, "WG_Microring", [self.layer], ['width', 'bend_radius', 'coupler_length', 'gap', 'with_bus_waveguide', 'with_drop_waveguide'], pairs=pairs, traces=traces)


    class WG_Racetrack(pya.PCellDeclarationHelper):
        """
        Racetrack Resonator
        """
        def __init__(self):
            super().__init__()
            self.param("width",            self.TypeDouble, "Waveguide width (µm)", default=defaults.width_um)
            self.param("bend_radius",      self.TypeDouble, "Bend radius (µm)", default=defaults.bend_radius_um)
            self.param("straight_length",  self.TypeDouble, "Vertical straight length (µm)", default=10.0)
            self.param("coupler_length",   self.TypeDouble, "Coupler length (µm)", default=5.0)
            self.param("gap",              self.TypeDouble, "Gap between waveguides (µm)", default=0.4)
            self.param("with_bus_waveguide",   self.TypeBoolean, "With bus waveguides", default=True)
            self.param("with_drop_waveguide",  self.TypeBoolean, "With drop waveguides", default=True)
            self.param("layer",            self.TypeLayer,  "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Racetrack(W={self.width:.2f}, Lc={self.coupler_length:.2f}, Ls={self.straight_length:.2f}, Gap={self.gap:.2f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w     = self.width           / dbu
            Lc    = self.coupler_length  / dbu
            Ls    = self.straight_length / dbu
            gap   = self.gap             / dbu
            r     = self.bend_radius / dbu
            sep   = gap / 2 + w / 2
            x1    = Lc / 2
            x2    = x1 + r
            halfLs = Ls / 2

            # Horizontal straight sections of the ring at the couplers.
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1, -r - halfLs - w / 2, x1, -r - halfLs + w / 2)))
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(pya.DBox(-x1,  r + halfLs - w / 2, x1,  r + halfLs + w / 2)))

            # Temporary layout.
            temp_layout = pya.Layout()
            temp_layer_index = temp_layout.insert_layer(pya.LayerInfo(self.layer.layer, self.layer.datatype))

            # Quarter-circle bend.
            tmp_quarter = temp_layout.create_cell("Q_BEND_TMP")
            draw_arc_segment(tmp_quarter, temp_layer_index, r, w, -math.pi/2, 0, None)  # -90°→0°
            quarter_region = pya.Region(tmp_quarter.begin_shapes_rec(temp_layer_index))

            # Right side: lower and upper quarter circles with vertical offsets.
            self.cell.shapes(self.layer).insert(quarter_region.transformed(
                pya.ICplxTrans(1.0,   0, False,  x1, -r - halfLs)))   # Lower right.
            self.cell.shapes(self.layer).insert(quarter_region.transformed(
                pya.ICplxTrans(1.0,   0, True,   x1,  r + halfLs)))   # Upper right.

            # Left side: mirrored lower and upper quarter circles with vertical offsets.
            self.cell.shapes(self.layer).insert(quarter_region.transformed(
                pya.ICplxTrans(1.0, 180, True,  -x1, -r - halfLs)))   # Lower left.
            self.cell.shapes(self.layer).insert(quarter_region.transformed(
                pya.ICplxTrans(1.0, 180, False, -x1,  r + halfLs)))   # Upper left.

            # Vertical straight sections.
            # Right vertical section.
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(
                pya.DBox(x2 - w/2, - halfLs, x2 + w/2, + halfLs)))
            # Left vertical section.
            self.cell.shapes(self.layer).insert(pya.Box.from_dbox(
                pya.DBox(-x2 - w/2, - halfLs, -x2 + w/2, + halfLs)))

            # S-bends for the bus and drop waveguides.
            tmp_sbend = temp_layout.create_cell("SBEND_TMP")
            access_trace = []
            access_length = draw_sbend(tmp_sbend, temp_layer_index, w, r, x1, r + halfLs + 2 * sep, trace=access_trace) * dbu
            sbend_region = pya.Region(tmp_sbend.begin_shapes_rec(temp_layer_index))

            # Bus waveguide.
            if self.with_bus_waveguide:
                self.cell.shapes(self.layer).insert(
                    pya.Box.from_dbox(pya.DBox(-x1, -r - 2 * sep - halfLs - w / 2, x1, -r - 2 * sep - halfLs + w / 2))
                )
                for trans in [
                    pya.ICplxTrans(1.0,   0, True,  0, 0),    # Right side, mirrored across the x axis.
                    pya.ICplxTrans(1.0, 180, False, 0, 0),    # Left side, rotated by 180 degrees.
                ]:
                    self.cell.shapes(self.layer).insert(sbend_region.transformed(trans))

            # Drop waveguide.
            if self.with_drop_waveguide:
                self.cell.shapes(self.layer).insert(
                    pya.Box.from_dbox(pya.DBox(-x1, r + 2 * sep + halfLs - w / 2, x1, r + 2 * sep + halfLs + w / 2))
                )
                for trans in [
                    pya.ICplxTrans(1.0,   0, False, 0, 0),    # Right side, original orientation.
                    pya.ICplxTrans(1.0, 180, True,  0, 0),    # Left side, mirrored across the x axis and rotated by 180 degrees.
                ]:
                    self.cell.shapes(self.layer).insert(sbend_region.transformed(trans))

            # Place ports.
            if self.ports and self.layer in PORT_LAYER_MAP:
                dx = 2 * r * (math.cos(-math.pi / 4) - math.cos(-math.pi / 2))
                dy = 2 * r * (math.sin(-math.pi / 4) - math.sin(-math.pi / 2)) + halfLs

                offset_y = math.ceil((r + 2 * sep + dy) * dbu) / dbu - (r + 2 * sep + dy)
                offset_x = math.ceil((x1 + dx + offset_y) * dbu) / dbu - (x1 + dx + offset_y)

                x_end = x1 + dx + offset_x + offset_y
                y_end = r + 2 * sep + dy + offset_y

                ports = []
                if self.with_bus_waveguide:
                    ports += [
                        ("1", -x_end, -y_end, 0),
                        ("2",  x_end, -y_end, 180),
                    ]
                if self.with_drop_waveguide:
                    ports += [
                        ("3", -x_end,  y_end, 0),
                        ("4",  x_end,  y_end, 180),
                    ]

                port_lyr = PORT_LAYER_MAP[self.layer]
                for name, px, py, angle in ports:
                    add_port(self.cell, name, pya.DPoint(px * dbu, py * dbu), (angle + 180) % 360, self.width, layers["system.text"], port_lyr)

            through_length = self.coupler_length + 2 * access_length
            drop_length = through_length + self.coupler_length + math.pi * self.bend_radius + self.straight_length
            pairs = {}
            if self.with_bus_waveguide:
                pairs[("1", "2")] = through_length
            if self.with_drop_waveguide:
                pairs[("3", "4")] = through_length
            if self.with_bus_waveguide and self.with_drop_waveguide:
                pairs.update({("1", "3"): drop_length, ("2", "4"): drop_length})
            traces = ring_traces(access_trace,r,x1,sep,halfLs,pairs)
            record_component(self, "WG_Racetrack", [self.layer], ['width', 'bend_radius', 'straight_length', 'coupler_length', 'gap', 'with_bus_waveguide', 'with_drop_waveguide'], pairs=pairs, traces=traces)


    class WG_Cross(pya.PCellDeclarationHelper):
        """Four offset ellipses on the horizontal and vertical waveguide axes."""
        def __init__(self):
            super().__init__()
            self.param("width", self.TypeDouble, "Waveguide width (µm)", default=defaults.width_um)
            self.param("a", self.TypeDouble, "Ellipse semi-major axis (µm)", default=3.6)
            self.param("b", self.TypeDouble, "Ellipse semi-minor axis (µm)", default=1.0)
            self.param("offset", self.TypeDouble, "Ellipse center offset (µm)", default=2.76)
            self.param("length", self.TypeDouble, "Port-to-port length (µm)", default=20.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Cross(W={self.width:g}, a={self.a:g}, b={self.b:g}, d={self.offset:g})"

        def coerce_parameters_impl(self):
            if (not all(math.isfinite(v) for v in (self.width,self.a,self.b,self.offset,self.length))
                    or not 0 < self.width <= 2*self.b <= 2*self.a
                    or not 0 < self.offset < self.a
                    or self.length < 2*(self.a+self.offset)):
                raise ValueError("Cross requires finite dimensions, 0 < width <= 2*b <= 2*a, "
                                 "0 < offset < a, and length >= 2*(a+offset).")

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            a, b, d, w, half = self.a, self.b, self.offset, self.width, self.length/2
            # One complete ellipse per arm. Rotate the same snapped polygon
            # to keep all four arms exactly symmetric on the layout grid.
            ellipse = pya.DPolygon([pya.DPoint(d+a*math.cos(2*math.pi*i/256),
                                              b*math.sin(2*math.pi*i/256)) for i in range(256)]).to_itype(dbu)
            region = pya.Region()
            for quarter in range(4):
                region.insert(ellipse.transformed(pya.Trans(quarter)))
            region.insert(pya.DBox(-half,-w/2,half,w/2).to_itype(dbu))
            region.insert(pya.DBox(-w/2,-half,w/2,half).to_itype(dbu))
            self.cell.shapes(self.layer).insert(region.merged())
            ends = {"1": (-half,0), "2": (half,0), "3": (0,-half), "4": (0,half)}
            pairs = (("1","2"),("3","4"))
            if self.ports and self.layer in PORT_LAYER_MAP:
                for name, angle in (("1",180),("2",0),("3",270),("4",90)):
                    add_port(self.cell, name, pya.DPoint(*ends[name]), angle, w,
                             layers["system.text"], PORT_LAYER_MAP[self.layer])
            traces = {pair: [line(*[(x/dbu,y/dbu) for x,y in (ends[pair[0]],ends[pair[1]])])]
                      for pair in pairs}
            record_component(self, "WG_Cross", [self.layer], ['width','a','b','offset','length'],
                             pairs={pair: self.length for pair in pairs} if self.layer in PORT_LAYER_MAP else {},
                             traces=traces)


    class WG_BraggGrating(pya.PCellDeclarationHelper):
        """
        Bragg grating drawn directly on the waveguide layer.
        Straight waveguides and tapers at the input and output.
        """
        def __init__(self):
            super().__init__()

            self.param("wide_width", self.TypeDouble, "Wide width (µm)", default=0.75)
            self.param("narrow_width", self.TypeDouble, "Narrow width (µm)", default=0.45)
            self.param("period", self.TypeDouble, "Grating period (µm)", default=0.3)
            self.param("duty", self.TypeDouble, "Duty cycle (0~1)", default=0.5)
            self.param("num_periods", self.TypeInt, "Number of periods", default=50)
            self.param("taper_start_width", self.TypeDouble, "Taper start width (µm)", default=defaults.width_um)
            self.param("taper_end_width", self.TypeDouble, "Taper end width (µm)", default=0.6)
            self.param("taper_length", self.TypeDouble, "Taper length (µm)", default=10.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["WG0.core"])
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            bragg_length_um = self.period * self.num_periods + self.period * self.duty
            total_length_um = (
                bragg_length_um
                + 2.0 * self.taper_length
                + 2.0 * self._straight_length_um()
            )
            return f"BraggGrating(L={total_length_um:.3f}, P={self.period:.3f}, D={self.duty:.2f}, N={self.num_periods})"

        def _straight_length_um(self):
            bragg_length_um = self.period * self.num_periods + self.period * self.duty
            fixed_length_um = bragg_length_um + 2.0 * self.taper_length
            target_length_um = math.ceil(fixed_length_um - 1e-12)
            return max(0.0, (target_length_um - fixed_length_um) / 2.0)

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu

            period_dbu = self.period / dbu
            duty_len_dbu = self.period * self.duty / dbu

            w_wide = self.wide_width / dbu
            w_narrow = self.narrow_width / dbu
            w_taper_start = self.taper_start_width / dbu
            w_taper_end = self.taper_end_width / dbu

            bragg_len_dbu = self.num_periods * period_dbu + duty_len_dbu
            taper_len_dbu = self.taper_length / dbu
            straight_len_dbu = self._straight_length_um() / dbu
            total_len_dbu = bragg_len_dbu + 2.0 * taper_len_dbu + 2.0 * straight_len_dbu

            x0 = 0
            x1 = straight_len_dbu
            x2 = x1 + taper_len_dbu
            x3 = x2 + bragg_len_dbu
            x4 = x3 + taper_len_dbu
            x5 = total_len_dbu

            self.cell.shapes(self.layer).insert(
                pya.Box.from_dbox(
                    pya.DBox(
                        x0,
                        -w_taper_start / 2,
                        x1,
                        w_taper_start / 2
                    )
                )
            )

            self.cell.shapes(self.layer).insert(
                pya.Polygon([
                    pya.Point.from_dpoint(pya.DPoint(x1, -w_taper_start / 2)),
                    pya.Point.from_dpoint(pya.DPoint(x2, -w_taper_end / 2)),
                    pya.Point.from_dpoint(pya.DPoint(x2,  w_taper_end / 2)),
                    pya.Point.from_dpoint(pya.DPoint(x1,  w_taper_start / 2)),
                ])
            )

            for i in range(self.num_periods):
                x_start = x2 + i * period_dbu
                x_mid   = x_start + duty_len_dbu
                x_end   = x_start + period_dbu

                self.cell.shapes(self.layer).insert(
                    pya.Box.from_dbox(
                        pya.DBox(
                            x_start,
                            -w_wide / 2,
                            x_mid,
                            w_wide / 2
                        )
                    )
                )

                self.cell.shapes(self.layer).insert(
                    pya.Box.from_dbox(
                        pya.DBox(
                            x_mid,
                            -w_narrow / 2,
                            x_end,
                            w_narrow / 2
                        )
                    )
                )

            final_x_start = x2 + self.num_periods * period_dbu
            final_x_end   = final_x_start + duty_len_dbu

            self.cell.shapes(self.layer).insert(
                pya.Box.from_dbox(
                    pya.DBox(
                        final_x_start,
                        -w_wide / 2,
                        final_x_end,
                        w_wide / 2
                    )
                )
            )

            self.cell.shapes(self.layer).insert(
                pya.Polygon([
                    pya.Point.from_dpoint(pya.DPoint(x3, -w_taper_end / 2)),
                    pya.Point.from_dpoint(pya.DPoint(x4, -w_taper_start / 2)),
                    pya.Point.from_dpoint(pya.DPoint(x4,  w_taper_start / 2)),
                    pya.Point.from_dpoint(pya.DPoint(x3,  w_taper_end / 2)),
                ])
            )

            self.cell.shapes(self.layer).insert(
                pya.Box.from_dbox(
                    pya.DBox(
                        x4,
                        -w_taper_start / 2,
                        x5,
                        w_taper_start / 2
                    )
                )
            )

            if self.ports and self.layer in PORT_LAYER_MAP:
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.taper_start_width, layers["system.text"], PORT_LAYER_MAP[self.layer])
                add_port(self.cell, "2", pya.DPoint(total_len_dbu * dbu, 0), 0, self.taper_start_width, layers["system.text"], PORT_LAYER_MAP[self.layer])

            record_component(self, "WG_BraggGrating", [self.layer], ['wide_width', 'narrow_width', 'period', 'duty', 'num_periods', 'taper_start_width', 'taper_end_width', 'taper_length'], length=total_len_dbu * dbu,
                             traces={("1","2"): [line((0,0),(total_len_dbu,0))]})


    class WG_StraightRib(pya.PCellDeclarationHelper):
        """
        Rib waveguide.
        """
        def __init__(self):
            super().__init__()

            self.param("core_width", self.TypeDouble, "Core width (µm)", default=0.61)
            self.param("slab_width", self.TypeDouble, "Slab width (µm)", default=6.0)
            self.param("length", self.TypeDouble, "Length (µm)", default=10.0)
            self.param("core_layer", self.TypeLayer, "Core Layer", default=layers["WG0.core"])
            self.param("slab_layer", self.TypeLayer, "Slab Layer", default=layers.get("WG0.slab"))
            self.param("ports", self.TypeBoolean, "Add Ports", default=True)

        def display_text_impl(self):
            return f"Rib(L={self.length:.3f}, Core={self.core_width:.3f}, Slab={self.slab_width:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            l = self.length / dbu
            w_core = self.core_width / dbu
            w_slab = self.slab_width / dbu

            self.cell.shapes(self.core_layer).insert(pya.Box.from_dbox(pya.DBox(0, w_slab - 1000, l, - w_slab + 1000)))
            self.cell.shapes(self.slab_layer).insert(pya.Box.from_dbox(pya.DBox(-1000, -w_core / 2, l + 1000, - w_slab)))
            self.cell.shapes(self.slab_layer).insert(pya.Box.from_dbox(pya.DBox(-1000, w_core / 2, l + 1000,  + w_slab)))

            # Ports.
            if self.ports and self.core_layer in PORT_LAYER_MAP:
                add_port(self.cell, "1", pya.DPoint(0, 0), 180, self.core_width, layers["system.text"], PORT_LAYER_MAP[self.core_layer])
                add_port(self.cell, "2", pya.DPoint(self.length, 0), 0, self.core_width, layers["system.text"], PORT_LAYER_MAP[self.core_layer])

            record_component(self, "WG_StraightRib", [self.core_layer, self.slab_layer], ['core_width', 'slab_width', 'length'], length=self.length,
                             traces={("1","2"): [line((0,0),(l,0))]})


    class Elec_PNContact(pya.PCellDeclarationHelper):
        """
        Straight contact for a PN junction.
        """
        def __init__(self):
            super().__init__()
            self.param("length", self.TypeDouble, "Length", default=10)
            self.param("width", self.TypeDouble, "Width", default=4)

        def display_text_impl(self):
            return f"PNContact(Length={self.length}, Width={self.width:.3f})"

        def transformation_from_shape_impl(self):
            return pya.Trans(self.shape.bbox().center())

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            l = self.length / dbu
            w = self.width / dbu

            # Contact layer.
            self.cell.shapes(self.layout.layer(layers["WG_CONT.core"])).insert(pya.Box(0, -w / 2, l, w / 2))

            # Metal layer.
            self.cell.shapes(self.layout.layer(layers["MET0.core"])).insert(pya.Box(-1000, -w / 2 - 1000, l + 1000, w / 2 + 1000))


    class Elec_Resistor(pya.PCellDeclarationHelper):
        """
        Resistor.
        """
        def __init__(self):
            super().__init__()
            self.param("length", self.TypeDouble, "Length", default=20)
            self.param("width", self.TypeDouble, "Width", default=2)

        def display_text_impl(self):
            return f"Resistor(Length={self.length}, Width={self.width})"

        def transformation_from_shape_impl(self):
            return pya.Trans(self.shape.bbox().center())

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            l = self.length / dbu
            w = self.width / dbu

            # Constants.
            cont_w = 5000         # Contact width.
            cont_h = 5000         # Contact height.
            margin = 3000         # Margin between the contact and resistor.
            cont_pitch = cont_h + margin
            min_width = max(w, cont_pitch)

            tin1_layer = self.layout.layer(layers["RES.core"])
            cont_layer = self.layout.layer(layers["RES_CONT.core"])
            al_layer   = self.layout.layer(layers["MET0.core"])

            # TIN1 body.
            self.cell.shapes(tin1_layer).insert(pya.Box(0, -w / 2, l, w / 2))

            # Both ends of TIN1.
            self.cell.shapes(tin1_layer).insert(pya.Box(-cont_w - margin, -min_width / 2, 0, min_width / 2))
            self.cell.shapes(tin1_layer).insert(pya.Box(l, -min_width / 2, l + cont_w + margin, min_width / 2))

            # Aluminum layer.
            self.cell.shapes(al_layer).insert(pya.Box(-cont_w - margin, -min_width / 2, 0, min_width / 2))
            self.cell.shapes(al_layer).insert(pya.Box(l, -min_width / 2, l + cont_w + margin, min_width / 2))

            # Contacts.
            n_cont = int(w // cont_pitch) if w >= min_width else 1
            y0 = - (n_cont - 1) * cont_pitch / 2

            for i in range(n_cont):
                y = y0 + i * cont_pitch
                self.cell.shapes(cont_layer).insert(pya.Box(-cont_w - margin // 2, y - cont_h / 2, -margin // 2, y + cont_h / 2))
                self.cell.shapes(cont_layer).insert(pya.Box(l + margin // 2, y - cont_h / 2, l + cont_w + margin // 2, y + cont_h / 2))


    class Elec_CoplanarLine(pya.PCellDeclarationHelper):
        """
        Coplanar transmission line.
        """
        def __init__(self):
            super().__init__()
            self.param("length", self.TypeDouble, "Length", default=50)
            self.param("width", self.TypeDouble, "Signal Width", default=8)
            self.param("distance", self.TypeDouble, "Distance", default=6)
            self.param("gnd_width", self.TypeDouble, "Ground Width", default=12)
            self.param("no_dummy", self.TypeBoolean, "No Dummy", default=True)

        def display_text_impl(self):
            return f"CoplanarLine(Length={self.length}, Width={self.width}, Distance={self.distance}, NoDummy={self.no_dummy})"

        def transformation_from_shape_impl(self):
            return pya.Trans(self.shape.bbox().center())

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            l = self.length / dbu
            w = self.width / dbu
            d = self.distance / dbu
            gw = self.gnd_width / dbu

            # Center signal line.
            self.cell.shapes(self.layout.layer(layers["MET0.core"])).insert(pya.Box(0, -w / 2, l, w / 2))

            # Upper ground.
            self.cell.shapes(self.layout.layer(layers["MET0.core"])).insert(pya.Box(0, w / 2 + d, l, w / 2 + d + gw))

            # Lower ground.
            self.cell.shapes(self.layout.layer(layers["MET0.core"])).insert(pya.Box(0, -w / 2 - d - gw, l, -w / 2 - d))

            # No Dummy
            if self.no_dummy:
                self.cell.shapes(self.layout.layer(layers["system.nodmy"])).insert(pya.Box(0, -w / 2 - d, l, w / 2 + d))


    class Elec_PadArray(pya.PCellDeclarationHelper):
        def __init__(self):
            super().__init__()
            # Parameters.
            self.param("pad_width",  self.TypeDouble, "Pad Width (um)",  default=90.0)
            self.param("pad_length", self.TypeDouble, "Pad Length (um)", default=90.0)
            self.param("pitch",      self.TypeDouble, "Pad Pitch (um)",  default=100.0)
            self.param("n_pads",     self.TypeInt,    "Number of Pads",  default=3)
            self.param("pad_opening_margin", self.TypeDouble, "Pad Opening Margin (um)", default=5.0)

            self.param("metal_layer", self.TypeLayer, "Metal Layer", default=layers["MET0.core"])
            self.param("pad_layer",   self.TypeLayer, "Pad Opening Layer", default=layers["PAD.core"])

        def display_text_impl(self):
            return "PadArray"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w   = self.pad_width  / dbu
            l   = self.pad_length / dbu
            p   = self.pitch      / dbu
            n   = self.n_pads
            margin = self.pad_opening_margin / dbu

            metal_lyr = self.layout.layer(self.metal_layer)
            pad_lyr   = self.layout.layer(self.pad_layer)

            for i in range(n):
                y = i * p
                # Center the array on the x origin.
                x1 = -l/2
                x2 =  l/2
                y1 = y
                y2 = y + w

                box = pya.Box(int(x1), int(y1), int(x2), int(y2))

                # Metal rectangle.
                self.cell.shapes(metal_lyr).insert(box)

                # Pad opening, inset by the margin.
                pad_region = pya.Region(box).sized(-margin)
                self.cell.shapes(pad_lyr).insert(pad_region)


    class Elec_PadArrayOctagon(pya.PCellDeclarationHelper):
        def __init__(self):
            super().__init__()
            # Parameters.
            self.param("pad_width",  self.TypeDouble, "Pad Width (um)",  default=100.0)
            self.param("pad_length", self.TypeDouble, "Pad Length (um)", default=100.0)
            self.param("pitch",      self.TypeDouble, "Pad Pitch (um)",  default=150.0)
            self.param("n_pads",     self.TypeInt,    "Number of Pads",  default=5)
            self.param("pad_opening_margin", self.TypeDouble, "Pad Opening Margin (um)", default=5.0)

            self.param("metal_layer", self.TypeLayer, "Metal Layer", default=layers["MET0.core"])
            self.param("pad_layer",   self.TypeLayer, "Pad Opening Layer", default=layers["PAD.core"])

        def display_text_impl(self):
            return "PadArrayOctagon"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w   = self.pad_width  / dbu
            l   = self.pad_length / dbu
            p   = self.pitch      / dbu
            n   = self.n_pads
            margin = self.pad_opening_margin / dbu

            metal_lyr = self.layout.layer(self.metal_layer)
            pad_lyr   = self.layout.layer(self.pad_layer)

            cut = min(w, l) * 0.2  # Corner cut, set to 20% of the smaller dimension.

            for i in range(n):
                y = i * p
                x1 = -l/2
                x2 =  l/2
                y1 = y
                y2 = y + w

                # Octagon vertices: a rectangle with clipped corners.
                pts = [
                    pya.Point(int(x1 + cut), int(y1)),
                    pya.Point(int(x2 - cut), int(y1)),
                    pya.Point(int(x2),       int(y1 + cut)),
                    pya.Point(int(x2),       int(y2 - cut)),
                    pya.Point(int(x2 - cut), int(y2)),
                    pya.Point(int(x1 + cut), int(y2)),
                    pya.Point(int(x1),       int(y2 - cut)),
                    pya.Point(int(x1),       int(y1 + cut))
                ]

                poly = pya.Polygon(pts)

                # Metal octagon.
                self.cell.shapes(metal_lyr).insert(poly)

                # Pad opening, inset by the margin.
                pad_region = pya.Region(poly).sized(-margin)
                self.cell.shapes(pad_lyr).insert(pad_region)


    class Elec_GSGPad(pya.PCellDeclarationHelper):
        def __init__(self):
            super().__init__()
            self.param("signal_pad_size", self.TypeDouble, "Signal Pad Size (um)", default=60)
            self.param("ground_pad_size", self.TypeDouble, "Ground Pad Size (um)", default=100)
            self.param("pad_length", self.TypeDouble, "Pad Length (um)", default=80)
            self.param("pitch", self.TypeDouble, "Pad Pitch (um)", default=100) 
            self.param("signal_width", self.TypeDouble, "Signal Width (um)", default=8)
            self.param("gap", self.TypeDouble, "Distance (um)", default=3)
            self.param("gnd_width", self.TypeDouble, "Ground Width (um)", default=50)
            self.param("taper_length", self.TypeDouble, "Taper Length (um)", default=100)
            self.param("pad_opening_margin", self.TypeDouble, "Pad Opening Margin (um)", default=5)
            self.param("metal_layer", self.TypeLayer, "Metal Layer", default=layers["MET0.core"])
            self.param("pad_layer", self.TypeLayer, "Pad Opening Layer", default=layers["PAD.core"])

        def display_text_impl(self):
            return "GSGPad"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            sig_pad_size = self.signal_pad_size / dbu
            gnd_pad_size = self.ground_pad_size / dbu
            pad_len = self.pad_length / dbu
            pitch = self.pitch / dbu
            sw = self.signal_width / dbu
            gap = self.gap / dbu
            gw = self.gnd_width / dbu
            taper_len = self.taper_length / dbu
            margin = self.pad_opening_margin / dbu

            metal_lyr = self.layout.layer(self.metal_layer)
            pad_lyr   = self.layout.layer(self.pad_layer)

            y_sig = 0
            y_gnd_upper = pitch
            y_gnd_lower = -pitch

            # Metal pad.
            sig_box = pya.Box(0, y_sig - sig_pad_size / 2, pad_len, y_sig + sig_pad_size / 2)
            gnd_low_box = pya.Box(0, y_gnd_lower - gnd_pad_size / 2, pad_len, y_gnd_lower + gnd_pad_size / 2)
            gnd_up_box  = pya.Box(0, y_gnd_upper - gnd_pad_size / 2, pad_len, y_gnd_upper + gnd_pad_size / 2)

            self.cell.shapes(metal_lyr).insert(sig_box)
            self.cell.shapes(metal_lyr).insert(gnd_low_box)
            self.cell.shapes(metal_lyr).insert(gnd_up_box)

            # Pad opening, inset from the metal pad.
            self.cell.shapes(pad_lyr).insert(pya.Region(sig_box).sized(-margin))
            self.cell.shapes(pad_lyr).insert(pya.Region(gnd_low_box).sized(-margin))
            self.cell.shapes(pad_lyr).insert(pya.Region(gnd_up_box).sized(-margin))


            # Metal taper.
            self.cell.shapes(metal_lyr).insert(
                pya.Polygon([
                    pya.Point(int(pad_len), int(y_sig - sig_pad_size / 2)),
                    pya.Point(int(pad_len + taper_len), int(y_sig - sw / 2)),
                    pya.Point(int(pad_len + taper_len), int(y_sig + sw / 2)),
                    pya.Point(int(pad_len), int(y_sig + sig_pad_size / 2))
                ])
            )
            self.cell.shapes(metal_lyr).insert(
                pya.Polygon([
                    pya.Point(int(pad_len), int(y_gnd_lower - gnd_pad_size / 2)),
                    pya.Point(int(pad_len + taper_len), int(-sw / 2 - gap - gw)),
                    pya.Point(int(pad_len + taper_len), int(-sw / 2 - gap)),
                    pya.Point(int(pad_len), int(y_gnd_lower + gnd_pad_size / 2))
                ])
            )
            self.cell.shapes(metal_lyr).insert(
                pya.Polygon([
                    pya.Point(int(pad_len), int(y_gnd_upper - gnd_pad_size / 2)),
                    pya.Point(int(pad_len + taper_len), int(sw / 2 + gap)),
                    pya.Point(int(pad_len + taper_len), int(sw / 2 + gap + gw)),
                    pya.Point(int(pad_len), int(y_gnd_upper + gnd_pad_size / 2))
                ])
            )


    class Elec_GSGPad_S(pya.PCellDeclarationHelper):
        def __init__(self):
            super().__init__()
            self.param("signal_pad_size", self.TypeDouble, "Signal Pad Size (um)", default=60)
            self.param("ground_pad_size", self.TypeDouble, "Ground Pad Size (um)", default=100)
            self.param("pad_length", self.TypeDouble, "Pad Length (um)", default=80)
            self.param("pitch", self.TypeDouble, "Pad Pitch (um)", default=100)
            self.param("signal_width", self.TypeDouble, "Signal Width (um)", default=8)
            self.param("gap", self.TypeDouble, "Distance (um)", default=3)
            self.param("gnd_width", self.TypeDouble, "Ground Width (um)", default=50)
            self.param("taper_length", self.TypeDouble, "Taper Length (um)", default=100)
            self.param("num_points", self.TypeInt, "Number of points", default=32)
            self.param("pad_opening_margin", self.TypeDouble, "Pad Opening Margin (um)", default=2)  # Pad opening margin.
            self.param("metal_layer", self.TypeLayer, "Metal Layer", default=layers["MET0.core"])
            self.param("pad_layer", self.TypeLayer, "Pad Opening Layer", default=layers["PAD.core"])         # Pad opening layer.

        def display_text_impl(self):
            return "GSGPad_S"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            sig_pad_size = self.signal_pad_size / dbu
            gnd_pad_size = self.ground_pad_size / dbu
            pad_len = self.pad_length / dbu
            pitch = self.pitch / dbu
            sw = self.signal_width / dbu
            gap = self.gap / dbu
            gw = self.gnd_width / dbu
            taper_len = self.taper_length / dbu
            num_pts = self.num_points
            margin = self.pad_opening_margin / dbu  # ★

            metal_lyr = self.layout.layer(self.metal_layer)
            pad_lyr   = self.layout.layer(self.pad_layer)  # ★

            y_sig = 0
            y_gnd_upper = pitch
            y_gnd_lower = -pitch

            # Metal pad.
            sig_box = pya.Box(0, y_sig - sig_pad_size / 2, pad_len, y_sig + sig_pad_size / 2)
            gnd_low_box = pya.Box(0, y_gnd_lower - gnd_pad_size / 2, pad_len, y_gnd_lower + gnd_pad_size / 2)
            gnd_up_box  = pya.Box(0, y_gnd_upper - gnd_pad_size / 2, pad_len, y_gnd_upper + gnd_pad_size / 2)

            self.cell.shapes(metal_lyr).insert(sig_box)
            self.cell.shapes(metal_lyr).insert(gnd_low_box)
            self.cell.shapes(metal_lyr).insert(gnd_up_box)

            # Pad opening, inset from the metal pad.
            self.cell.shapes(pad_lyr).insert(pya.Region(sig_box).sized(-margin))
            self.cell.shapes(pad_lyr).insert(pya.Region(gnd_low_box).sized(-margin))
            self.cell.shapes(pad_lyr).insert(pya.Region(gnd_up_box).sized(-margin))

            # S-shaped taper function.
            def draw_s_taper_polygon(x0, x1, y0_top, y1_top, y0_bot, y1_bot):
                pts = []
                for i in range(num_pts + 1):
                    t = i / num_pts
                    x = x0 + (x1 - x0) * t
                    y_top = y0_top + (y1_top - y0_top) * (1 - math.cos(math.pi * t)) / 2
                    pts.append(pya.Point.from_dpoint(pya.DPoint(x, y_top)))
                for i in reversed(range(num_pts + 1)):
                    t = i / num_pts
                    x = x0 + (x1 - x0) * t
                    y_bot = y0_bot + (y1_bot - y0_bot) * (1 - math.cos(math.pi * t)) / 2
                    pts.append(pya.Point.from_dpoint(pya.DPoint(x, y_bot)))
                self.cell.shapes(metal_lyr).insert(pya.Polygon(pts))

            # Signal
            draw_s_taper_polygon(
                x0=pad_len,
                x1=pad_len + taper_len,
                y0_top=y_sig + sig_pad_size / 2,
                y1_top=y_sig + sw / 2,
                y0_bot=y_sig - sig_pad_size / 2,
                y1_bot=y_sig - sw / 2
            )

            # GND Lower
            draw_s_taper_polygon(
                x0=pad_len,
                x1=pad_len + taper_len,
                y0_top=y_gnd_lower + gnd_pad_size / 2,
                y1_top=-sw / 2 - gap,
                y0_bot=y_gnd_lower - gnd_pad_size / 2,
                y1_bot=-sw / 2 - gap - gw
            )

            # GND Upper
            draw_s_taper_polygon(
                x0=pad_len,
                x1=pad_len + taper_len,
                y0_top=y_gnd_upper + gnd_pad_size / 2,
                y1_top=sw / 2 + gap + gw,
                y0_bot=y_gnd_upper - gnd_pad_size / 2,
                y1_bot=sw / 2 + gap
            )


    class MARK_GlobalArea(pya.PCellDeclarationHelper):
        """
        Global area for electron-beam lithography.
        """
        def __init__(self):
            super().__init__()

            self.param("width", self.TypeDouble, "Width (um)", default=5000.0)
            self.param("length", self.TypeDouble, "Length (um)", default=5000.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["MET0.core"])

            # Enable/disable parameters.
            self.param("with_eb_marks", self.TypeBoolean, "EB Marks", default=True)
            self.param("with_ml_marks", self.TypeBoolean, "Maskless Marks", default=True)

        def display_text_impl(self):
            return f"EB_Global(L={self.length:.3f}, W={self.width:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w = self.width / dbu
            l = self.length / dbu
            w_mk = 3.0 / dbu
            l_mk = 200.0 / dbu
            margin = 150.0 / dbu
            w_ml = 25.0 / dbu
            l_ml = 250.0 / dbu
            margin_ml = 250.0 / dbu

            # Exposure area guides.
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(
                pya.Box.from_dbox(pya.DBox(-w/2, -l/2, w/2, l/2))
            )
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(
                pya.Box.from_dbox(pya.DBox(0, 0, w/2, l/2))
            )
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(
                pya.Box.from_dbox(pya.DBox(-w/2, -l/2, 0, 0))
            )

            # Global marks for electron-beam lithography.
            if self.with_eb_marks:
                # P
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-w/2 + margin, 0), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(w/2 - margin, 0), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-w/2 + margin, -l_mk), length=l_mk, width=w_mk)

                # Q
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-w/2 + margin, l_mk), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(w/2 - margin, l_mk), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(w/2 - margin, -l_mk), length=l_mk, width=w_mk)

                # R
                draw_cross_mark(self.cell, self.layer, pya.DPoint(0, l/2 - margin), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(l_mk, l/2 - margin), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-l_mk, l/2 - margin), length=l_mk, width=w_mk)

                # S
                draw_cross_mark(self.cell, self.layer, pya.DPoint(0, -l/2 + margin), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(l_mk, -l/2 + margin), length=l_mk, width=w_mk)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-l_mk, -l/2 + margin), length=l_mk, width=w_mk)

            # Global marks for maskless lithography.
            if self.with_ml_marks:
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-w/2 + margin + margin_ml, 0), length=l_ml, width=w_ml)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(w/2 - margin - margin_ml, 0), length=l_ml, width=w_ml)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(0, l/2 - margin - margin_ml), length=l_ml, width=w_ml)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(0, -l/2 + margin + margin_ml), length=l_ml, width=w_ml)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-w/2 + margin + margin_ml, l/2 - margin - margin_ml), length=l_ml, width=w_ml)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(-w/2 + margin + margin_ml, -l/2 + margin + margin_ml), length=l_ml, width=w_ml)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(w/2 - margin - margin_ml, l/2 - margin - margin_ml), length=l_ml, width=w_ml)
                draw_cross_mark(self.cell, self.layer, pya.DPoint(w/2 - margin - margin_ml, -l/2 + margin + margin_ml), length=l_ml, width=w_ml)


    class MARK_ChipArea(pya.PCellDeclarationHelper):
        """
        Chip area for electron-beam lithography.
        """
        def __init__(self):
            super().__init__()

            self.param("width", self.TypeDouble, "Width (um)", default=1000.0)
            self.param("length", self.TypeDouble, "Length (um)", default=1000.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["MET0.core"])

        def display_text_impl(self):
            return f"EB_Chip(L={self.length:.3f}, W={self.width:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            w = self.width / dbu
            l = self.length / dbu
            w_mk = 2.0 / dbu
            l_mk = 40.0 / dbu
            margin = 100.0 / dbu
            prohibit = 70.0 / dbu

            # Chip area guides.
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(pya.Box.from_dbox(pya.DBox(-w / 2, -l / 2, w / 2, l / 2)))
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(pya.Box.from_dbox(pya.DBox(0, 0, w / 2, l / 2)))
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(pya.Box.from_dbox(pya.DBox(-w / 2, -l / 2, 0, 0)))

            # Chip marks.
            draw_cross_mark(self.cell, self.layer, pya.DPoint(-w / 2 + margin, l / 2 - margin), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(-w / 2 + margin, l / 2 - margin - l_mk), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(-w / 2 + margin + l_mk, l / 2 - margin), length=l_mk, width=w_mk)
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(pya.Box.from_dbox(pya.DBox(-w / 2 + margin - prohibit, l / 2 - margin - prohibit, -w / 2 + margin + prohibit, l / 2 - margin + prohibit)))

            draw_cross_mark(self.cell, self.layer, pya.DPoint(-w / 2 + margin, -l / 2 + margin), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(-w / 2 + margin, -l / 2 + margin - l_mk), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(-w / 2 + margin + l_mk, -l / 2 + margin), length=l_mk, width=w_mk)
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(pya.Box.from_dbox(pya.DBox(-w / 2 + margin - prohibit, -l / 2 + margin - prohibit, -w / 2 + margin + prohibit, -l / 2 + margin + prohibit)))

            draw_cross_mark(self.cell, self.layer, pya.DPoint(w / 2 - margin, l / 2 - margin), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(w / 2 - margin, l / 2 - margin - l_mk), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(w / 2 - margin + l_mk, l / 2 - margin), length=l_mk, width=w_mk)
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(pya.Box.from_dbox(pya.DBox(w / 2 - margin - prohibit, l / 2 - margin - prohibit, w / 2 - margin + prohibit, l / 2 - margin + prohibit)))

            draw_cross_mark(self.cell, self.layer, pya.DPoint(w / 2 - margin, -l / 2 + margin), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(w / 2 - margin, -l / 2 + margin - l_mk), length=l_mk, width=w_mk)
            draw_cross_mark(self.cell, self.layer, pya.DPoint(w / 2 - margin + l_mk, -l / 2 + margin), length=l_mk, width=w_mk)
            self.cell.shapes(self.layout.layer(layers["system.floor"])).insert(pya.Box.from_dbox(pya.DBox(w / 2 - margin - prohibit, -l / 2 + margin - prohibit, w / 2 - margin + prohibit, -l / 2 + margin + prohibit)))


    class TEST_BarArray(pya.PCellDeclarationHelper):
        """
        General periodic bar structure with its origin at the lower left.
        """
        def __init__(self):
            super().__init__()

            self.param("bar_width",  self.TypeDouble, "Bar width (um)",   default=1)
            self.param("space", self.TypeDouble, "Space (um)", default=1)
            self.param("n_period", self.TypeInt, "Number of periods", default=20)
            self.param("length", self.TypeDouble, "Length (um)", default=40.0)
            self.param("layer", self.TypeLayer, "Layer", default=layers["MET0.core"])

        def display_text_impl(self):
            return f"TEST_BarArray(width={self.bar_width:.3f}, space={self.space:.3f}, N={self.n_period}, length={self.length:.3f},)"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            bw = self.bar_width / dbu
            sw = self.space / dbu
            L  = self.length / dbu
            N  = self.n_period

            pitch = bw + sw

            x0 = 0.0
            y0 = 0.0

            ly = self.layout.layer(self.layer)

            for i in range(N):
                x1 = x0 + i * pitch
                x2 = x1 + bw
                self.cell.shapes(ly).insert(
                    pya.Box.from_dbox(pya.DBox(x1, y0, x2, y0 + L))
                )


    class Elec_InterdigitCap(pya.PCellDeclarationHelper):
        """
        Interdigital Capacitor
        Use bar_width, space, n_period, and length as in TEST_BarArray.
        Alternate fingers between the electrodes connected to the lower and upper buses.
        The origin is at the lower left.
        """
        def __init__(self):
            super().__init__()

            self.param("fin_width",  self.TypeDouble, "Finger width (um)", default=1)
            self.param("gap",      self.TypeDouble, "Gap (um)",          default=1)
            self.param("lead_length",      self.TypeDouble, "Lead length (um)",       default=5)
            self.param("bus_width",      self.TypeDouble, "Bus width (um)",       default=5)
            self.param("n_period",   self.TypeInt,    "Number of fingers", default=20)
            self.param("length",     self.TypeDouble, "Finger length (um)", default=40.0)

            self.param("layer", self.TypeLayer, "Layer", default=layers["MET0.core"])

        def display_text_impl(self):
            return f"Elec_InterdigitCap(width={self.fin_width:.3f}, gap={self.gap:.3f}, lead={self.lead_length:.3f}, bus={self.bus_width:.3f}, N={self.n_period}, length={self.length:.3f})"

        def produce_impl(self):
            clear_port_metadata(self.cell)
            dbu = self.layout.dbu
            fw = self.fin_width / dbu
            sw = self.gap / dbu
            lead = self.lead_length / dbu
            bw = self.bus_width / dbu
            L_act = self.length / dbu
            N  = self.n_period

            pitch   = fw + sw
            total_w = N * pitch

            x0 = - total_w / 2
            y0 = bw            

            # Lower bus.
            self.cell.shapes(self.layout.layer(self.layer)).insert(
                pya.Box.from_dbox(pya.DBox(x0, y0 - bw, x0 + total_w, y0))
            )

            # Upper bus.
            self.cell.shapes(self.layout.layer(self.layer)).insert(
                pya.Box.from_dbox(pya.DBox(x0, y0 + L_act + 2 * lead, x0 + total_w, y0 + L_act + 2 * lead + bw))
            )

            # Fingers.
            for i in range(N):
                x1 = x0 + i * pitch
                x2 = x1 + fw

                if i % 2 == 0:
                    # Even index.
                    self.cell.shapes(self.layout.layer(self.layer)).insert(
                        pya.Box.from_dbox(pya.DBox(x1, y0, x2, y0 + lead + L_act))
                    )
                else:
                    # Odd index.
                    self.cell.shapes(self.layout.layer(self.layer)).insert(
                        pya.Box.from_dbox(pya.DBox(x1, y0 + lead, x2, y0 + lead + L_act + lead))
                    )


    # Grating couplers.
    layout.register_pcell("GC_Focusing", GC_Focusing())
    layout.register_pcell("GC_Focusing_Elliptic", GC_Focusing_Elliptic())
    # Waveguides.
    layout.register_pcell("WG_Straight", WG_Straight())
    layout.register_pcell("WG_Taper", WG_Taper())
    layout.register_pcell("WG_TaperExp", WG_TaperExp())
    layout.register_pcell("WG_Termination", WG_Termination())
    layout.register_pcell("WG_RectSpiral", WG_RectSpiral())
    layout.register_pcell("WG_EdgeCoupler", WG_EdgeCoupler())
    layout.register_pcell("WG_Bend90", WG_Bend90())
    layout.register_pcell("WG_SBend", WG_SBend())
    layout.register_pcell("WG_SBendCos", WG_SBendCos())
    layout.register_pcell("WG_DirectionalCoupler", WG_DirectionalCoupler())
    layout.register_pcell("WG_MMI2x2", WG_MMI2x2())
    layout.register_pcell("WG_MMI1x2", WG_MMI1x2())
    layout.register_pcell("WG_Microring", WG_Microring())
    layout.register_pcell("WG_Racetrack", WG_Racetrack())
    layout.register_pcell("WG_Cross", WG_Cross())
    layout.register_pcell("WG_BraggGrating", WG_BraggGrating())
    layout.register_pcell("WG_StraightRib", WG_StraightRib())
    # Electrical components.
    layout.register_pcell("Elec_Resistor", Elec_Resistor())
    layout.register_pcell("Elec_CoplanarLine", Elec_CoplanarLine())
    layout.register_pcell("Elec_PNContact", Elec_PNContact())
    layout.register_pcell("Elec_PadArray", Elec_PadArray())
    layout.register_pcell("Elec_PadArrayOctagon", Elec_PadArrayOctagon())
    layout.register_pcell("Elec_GSGPad", Elec_GSGPad())
    layout.register_pcell("Elec_GSGPad_S", Elec_GSGPad_S())
    layout.register_pcell("Elec_InterdigitCap", Elec_InterdigitCap())
    # Marks.
    layout.register_pcell("MARK_GlobalArea", MARK_GlobalArea())
    layout.register_pcell("MARK_ChipArea", MARK_ChipArea())
    layout.register_pcell("TEST_BarArray", TEST_BarArray())
