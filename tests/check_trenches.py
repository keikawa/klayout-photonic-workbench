# SPDX-License-Identifier: MPL-2.0
"""Trench exterior rounding without changing protected optical boundaries."""
import math
import pya
from photonic_workbench.process_operations import _disk_sweeps, generate_trenches


def _smallest_angle(region):
    angles = []
    for polygon in region.merged().each():
        contours = [list(polygon.each_point_hull())]
        contours += [list(polygon.each_point_hole(i)) for i in range(polygon.holes())]
        for points in contours:
            for i, point in enumerate(points):
                a, b = points[i-1]-point, points[(i+1) % len(points)]-point
                cosine = (a.x*b.x+a.y*b.y)/(math.hypot(a.x,a.y)*math.hypot(b.x,b.y))
                angles.append(math.degrees(math.acos(max(-1., min(1., cosine)))))
    return min(angles)


def check_trenches(runtime, output_dir):
    process = runtime.definition.process
    waveguide = process.waveguides[0]
    # Include sub-grid polygon edges, where consecutive vertices can coincide.
    for r in (1, 2, 3, 10, 200, 1000):
        disk = pya.Polygon.ellipse(pya.Box(-r, -r, r, r), 32)
        grown = pya.Region(pya.Box(0, 0, 20000, 5000))
        expected = grown.minkowski_sum(disk).merged()
        for sweep in _disk_sweeps(r):
            grown = grown.minkowski_sum(sweep).merged()
        assert (grown ^ expected).is_empty(), r
    examples = [
        [[(0,0),(10,0),(10,2),(0,2)]],
        [[(0,-1),(15,0),(0,1)]],
        [[(0,-.22),(15,-.22),(15,.22),(0,.22)],
         [(0,-.22),(15,5.78),(15,6.22),(0,.22)]],
        [[(0,0),(10,0),(10,2),(0,2)],[(12,3),(22,3),(22,5),(12,5)]],
    ]
    angles = []
    for dbu in (.001, .005):
        for example in examples:
            layout = pya.Layout()
            layout.dbu = dbu
            cell = layout.create_cell('TRENCH')
            core_index = layout.layer(*waveguide.pair('core'))
            etch_index = layout.layer(*waveguide.pair('etch'))
            core = pya.Region()
            for points in example:
                core.insert(pya.DPolygon([pya.DPoint(*p) for p in points]).to_itype(dbu))
            cell.shapes(core_index).insert(core)
            generate_trenches(cell, layout, process, 2.)
            etched = pya.Region(cell.shapes(etch_index))
            assert (etched & core).is_empty()
            assert cell.shapes(core_index).is_empty()
            angle = _smallest_angle(etched | core)
            assert angle > 90., angle
            angles.append(angle)
            # Radius zero reproduces the original sizing exactly.
            cell.shapes(etch_index).clear()
            cell.shapes(core_index).insert(core)
            generate_trenches(cell, layout, process, 2., 0.)
            old = core.sized(round(2./dbu))-core
            assert (pya.Region(cell.shapes(etch_index)) ^ old).is_empty()
    # Sampled curves at real MMI branches must lose their exterior cusp too.
    for name in ('WG_MMI1x2', 'WG_MMI2x2'):
        layout = pya.Layout()
        layout.dbu = .001
        device = layout.create_cell(name, runtime.definition.component_library, {})
        cell = layout.create_cell('MMI_TRENCH')
        core_index = layout.layer(*waveguide.pair('core'))
        etch_index = layout.layer(*waveguide.pair('etch'))
        core = pya.Region(device.begin_shapes_rec(core_index)).merged()
        cell.shapes(core_index).insert(core)
        generate_trenches(cell, layout, process, 2., 1.)
        etched = pya.Region(cell.shapes(etch_index))
        assert (etched & core).is_empty()
        assert _smallest_angle(etched | core) > 90., name
    layout = pya.Layout()
    layout.dbu = .001
    cell = layout.create_cell('PROTECTED')
    core_index = layout.layer(*waveguide.pair('core'))
    etch_index = layout.layer(*waveguide.pair('etch'))
    noetch_index = layout.layer(*waveguide.pair('noetch'))
    core = pya.Region(pya.Box(0,0,10000,2000))
    noetch = pya.Region(pya.Box(4000,-3000,6000,5000))
    manual = pya.Region(pya.Box(30000,0,31000,1000))
    cell.shapes(core_index).insert(core)
    cell.shapes(noetch_index).insert(noetch)
    cell.shapes(etch_index).insert(manual)
    for width, radius in ((-1,0), (2,-1), (2,3), (float('nan'),1)):
        try:
            generate_trenches(cell, layout, process, width, radius)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid trench settings accepted')
        assert (pya.Region(cell.shapes(core_index)) ^ core).is_empty()
    second = process.waveguides[1]
    cell.shapes(layout.layer(*second.pair("core"))).insert(core)
    unused = layout.layer(*process.waveguides[2].pair("noetch"))
    cell.shapes(unused).insert(noetch)
    updates = []
    generate_trenches(cell, layout, process, 2., 1.,
                      progress=lambda label, value: updates.append((label, value)))
    assert cell.shapes(unused).is_empty()
    assert not cell.shapes(layout.layer(*second.pair("etch"))).is_empty()
    assert all(a[1] < b[1] for a, b in zip(updates, updates[1:]))
    for layer in (waveguide, second):
        assert sum(label == layer.name for label, _ in updates) > 2
    etched = pya.Region(cell.shapes(etch_index))
    assert (etched & (core | noetch)).is_empty()
    assert (manual-etched).is_empty()
    # Straight portions retain the requested width on each side.
    strip = pya.Region(pya.Box(2000,-3000,3000,5000))
    expected = pya.Region(pya.Box(2000,-2000,3000,4000))-core
    assert ((etched & strip) ^ expected).is_empty()
    return dict(status='passed', exterior_min_angle_deg=min(angles), zero_radius=True,
                protected_geometry=True, straight_width=True, manual_etch=True)
