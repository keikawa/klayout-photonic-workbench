# SPDX-License-Identifier: MPL-2.0
"""Layout operations following Workbench layer-type conventions."""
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


def generate_trenches(cell, layout, process, width_um):
    offset_dbu = max(int(round(width_um / layout.dbu)), 1)
    for layer in process.waveguides:
        core = layout.layer(*layer.pair("core"))
        etch = layout.layer(*layer.pair("etch"))
        noetch = layout.layer(*layer.pair("noetch"))
        core_region = pya.Region(cell.shapes(core))
        noetch_region = pya.Region(cell.shapes(noetch))
        trench_region = core_region.sized(offset_dbu) - core_region - noetch_region
        if not trench_region.is_empty():
            cell.shapes(etch).insert(trench_region)
        cell.shapes(core).clear()
        cell.shapes(noetch).clear()
