# SPDX-License-Identifier: MPL-2.0
"""Component metadata updates, native saves, and text-free file readback."""
import json
from pathlib import Path
import pya
from photonic_workbench import runtime
from photonic_workbench.component_records import RECORD_KEY, read_records, add_component_record
from photonic_workbench.process_operations import cleanup_cell


def check_component_metadata(output_dir):
    rt = runtime.current_runtime()
    assert (104, 9) not in rt.definition.process.layer_map.values()
    for library in (rt.pcell_library, rt.router.library):
        assert library.layout().find_layer(104, 9) is None
    style = Path(pya.Technology.technology_by_name(rt.definition.technology).eff_layer_properties_file()).read_text(encoding='utf-8')
    assert 'COMPREC' not in style and '104/9' not in style
    mw = pya.Application.instance().main_window()
    cv = mw.create_layout(rt.definition.technology, 1)
    view, ly = mw.current_view(), cv.layout()
    top = ly.create_cell('METADATA_TOP')
    device = ly.create_cell('WG_Straight', rt.definition.component_library, dict(length=10.))
    top.insert(pya.DCellInstArray(device.cell_index(), pya.DTrans()))
    index = ly.find_layer(104, 9)
    assert index is None
    for suffix in ('gds', 'oas'):
        file = Path(output_dir)/('component-metadata.'+suffix)
        options = pya.SaveLayoutOptions()
        options.set_format_from_filename(str(file))
        runtime.prepare_save(ly)
        view.save_as(cv.index(), str(file), options)
        for length in (24., 37.):
            next(top.each_inst()).change_pcell_parameters({'length': length})
            mw.menu().action('file_menu.save').trigger()
            restored = pya.Layout()
            load = pya.LoadLayoutOptions()
            load.enable_text_objects = False
            restored.read(str(file), load)
            # Inspect local entries directly, without resolving the live library.
            records = [json.loads(c.meta_info_value(RECORD_KEY)) for c in restored.each_cell()
                       if c.meta_info_value(RECORD_KEY) is not None]
            assert len(records) == 1 and records[0]['params']['length'] == length
            assert records[0]['paths'][0]['length_um'] == length
    # Repeated production replaces one declaration rather than accumulating it.
    static = ly.create_cell('STATIC_RECORD')
    for length in (10., 20.):
        add_component_record(static, 'Test', ['WG0'], {'length': length})
    assert len(read_records(static)) == 1
    assert json.loads(read_records(static)[0])['params']['length'] == 20.
    legacy = static.meta_info_value(RECORD_KEY)
    static.remove_meta_info(RECORD_KEY)
    static.shapes(ly.layer(104, 9)).insert(pya.DText(legacy, pya.DTrans(5., 7.)))
    assert read_records(static) == [legacy]
    cleanup_cell(static, ly, rt.definition.process, 'helpers')
    assert not read_records(static)
    # Native Flatten removes child identity along with child hierarchy.
    flat = ly.create_cell('NATIVE_FLATTEN')
    flat.copy_tree(top)
    flat.flatten(True)
    assert not read_records(flat)
    return dict(status='passed', native_save=True, text_free_readback=True,
                updated_parameters=True, native_flatten=True)
