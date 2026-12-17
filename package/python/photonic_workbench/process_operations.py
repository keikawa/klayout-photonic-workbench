# SPDX-License-Identifier: MPL-2.0
"""Layout operations following Workbench layer-type conventions."""
import math
import pya
from .ports import remove_port_metadata
from .component_records import RECORD_KEY, LEGACY_RECORD_LAYER
from .layer_conventions import DATATYPES, SYSTEM_LAYERS


def cleanup_cell(cell, layout, process, kind):
    purposes = {"ports": ("port",), "helpers": ("port", "path")}[kind]
    targets = {layer.pair(purpose) for layer in process.layers for purpose in purposes
               if purpose in DATATYPES[layer.kind]}
    if kind == "helpers":
        cell.remove_meta_info(RECORD_KEY)
        targets.update(SYSTEM_LAYERS.values())
        targets.add(LEGACY_RECORD_LAYER)
    remove_port_metadata(cell)
    cleared = []
    for index in layout.layer_indexes():
        info = layout.get_info(index)
        pair = (info.layer, info.datatype)
        if pair in targets:
            cell.shapes(index).clear()
            cleared.append(pair)
    return cleared


def _disk_sweeps(radius):
    """Decompose a centrally symmetric convex disk into half its edge vectors."""
    if not radius:
        return []
    disk = pya.Polygon.ellipse(pya.Box(-radius, -radius, radius, radius), 32)
    disk.compress(True)  # Remove coincident vertices before sweeping short edges.
    if not disk.is_convex():
        # Very small radii can snap to a non-convex contour on the DBU grid.
        return [disk]
    points = list(disk.each_point_hull())
    # Start the first sweep at the first vertex so the sum stays centered.
    sweeps = [pya.Edge(points[0], points[1])]
    for i in range(1, len(points) // 2):
        delta = points[i+1] - points[i]
        sweeps.append(pya.Edge(0, 0, delta.x, delta.y))
    return sweeps


def generate_trenches(cell, layout, process, width_um, corner_radius_um=None, *, progress=None):
    if corner_radius_um is None:
        corner_radius_um = width_um / 2
    if not math.isfinite(width_um) or width_um <= 0:
        raise ValueError("Trench width must be positive and finite.")
    if not math.isfinite(corner_radius_um) or not 0 <= corner_radius_um <= width_um:
        raise ValueError("Outer boundary radius must be between zero and the trench width.")
    offset_dbu = max(int(round(width_um / layout.dbu)), 1)
    radius_dbu = int(round(corner_radius_um / layout.dbu))
    sweeps = _disk_sweeps(radius_dbu)
    layers = [wg for wg in process.waveguides
              if not cell.shapes(layout.layer(*wg.pair("core"))).is_empty()]
    steps = 2 + 2 * len(sweeps)
    for index, layer in enumerate(layers):
        def report(step):
            if progress:
                progress(layer.name, (index + step / steps) / len(layers))

        def grow(region, start):
            for i, sweep in enumerate(sweeps):
                report(start + i)
                region = region.minkowski_sum(sweep).merged()
            return region

        report(0)
        core = layout.layer(*layer.pair("core"))
        etch = layout.layer(*layer.pair("etch"))
        noetch = layout.layer(*layer.pair("noetch"))
        core_region = pya.Region(cell.shapes(core))
        noetch_region = pya.Region(cell.shapes(noetch))
        # Round the merged envelope, including notches where trenches meet.
        # Subtract protected geometry afterwards so optical boundaries stay exact.
        envelope = core_region.sized(offset_dbu).merged()
        if radius_dbu and not envelope.is_empty():
            envelope = envelope.smoothed(1).rounded_corners(0, radius_dbu, 64)
            # Disk closing removes narrow exterior notches even on sampled curves.
            grown = grow(envelope, 1)
            frame = pya.Region(grown.bbox().enlarged(2 * radius_dbu))
            envelope = (frame - grow(frame - grown, 1 + len(sweeps))).smoothed(1)
        report(steps - 1)
        trench_region = envelope - core_region - noetch_region
        if not trench_region.is_empty():
            cell.shapes(etch).insert(trench_region)
        cell.shapes(core).clear()
    for layer in process.waveguides:
        cell.shapes(layout.layer(*layer.pair("noetch"))).clear()
