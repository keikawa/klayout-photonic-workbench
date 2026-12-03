# SPDX-License-Identifier: MPL-2.0
"""Read-only core overlaps between the extractor's atomic components."""
from collections import defaultdict
import pya


def component_overlaps(layout, result, waveguides):
    """Report positive-area intersections, excluding valid port junctions.

    Component interiors are opaque. Local geometry is merged once per cell and
    layer; a bounding-box sweep limits exact intersections to nearby placements.
    """
    dbu = layout.dbu
    components = {c['component_id']: c for c in result['components']}
    ports = {(c['component_id'], p['name']): p
             for c in components.values() for p in c['ports']}
    junctions = defaultdict(pya.Region)
    for net in result['nets']:
        a, b = net['ports']
        pa, pb = (ports[(p['component'], p['port'])] for p in (a, b))
        pair = pa['layer']['layer'], pa['layer']['datatype']
        ids = tuple(sorted((a['component'], b['component'])))
        x, y = ((pa['center'][axis] + pb['center'][axis]) / 2 for axis in ('x', 'y'))
        # Only a thin interface strip: a valid connection must not exempt
        # overlap elsewhere between the same two components.
        half_width = max(pa['width'], pb['width']) / 2 + 2 * dbu
        face = pya.DPolygon(pya.DBox(-2*dbu, -half_width, 2*dbu, half_width))
        face.transform(pya.DCplxTrans(1, pa['angle_deg'], False, x, y))
        junctions[(pair, ids)].insert(face.to_itype(dbu))

    overlaps = []
    for wg in waveguides:
        pair = wg.pair('core')
        index = layout.find_layer(pya.LayerInfo(*pair))
        if index is None:
            continue
        local, placed = {}, []
        for identity, component in components.items():
            cell = layout.cell(component['cell'])
            if cell.cell_index() not in local:
                local[cell.cell_index()] = pya.Region(cell.begin_shapes_rec(index)).merged()
            region = local[cell.cell_index()]
            if region.is_empty():
                continue
            p = component['placement']
            transform = pya.DCplxTrans(p['magnification'], p['angle_deg'], p['mirror'], p['x'], p['y'])
            # Round once, after the full transform. Rounding the displacement
            # first creates artificial slivers between rotated components.
            region = pya.Region([polygon.to_dtype(dbu).transformed(transform).to_itype(dbu)
                                 for polygon in region.each()])
            placed.append((region.bbox(), identity, region))
        active = []
        for box, identity, region in sorted(placed, key=lambda entry: (entry[0].left, entry[1])):
            active = [entry for entry in active if entry[0].right > box.left]
            for other_box, other_id, other_region in active:
                if other_box.top <= box.bottom or box.top <= other_box.bottom:
                    continue
                ids = tuple(sorted((identity, other_id)))
                intersection = region & other_region
                if intersection.is_empty():
                    continue
                exempt = junctions.get((pair, ids))
                if exempt is not None:
                    intersection -= exempt
                # Independently rounded edges can leave sub-grid slivers.
                # Use one DBU as numerical tolerance, not a process clearance.
                polygons = sorted(p.to_dtype(dbu).to_s() for p in intersection.each()
                                  if p.area() > 0 and not pya.Region(p).sized(-1).is_empty())
                if polygons:
                    overlaps.append(dict(components=list(ids), layer=list(pair), polygons=polygons))
            active.append((box, identity, region))
    return sorted(overlaps, key=lambda item: (item['components'], item['layer']))
