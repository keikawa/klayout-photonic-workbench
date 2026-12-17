# SPDX-License-Identifier: MPL-2.0
"""Flattened exports preserve the editable source and remove helper geometry."""
from unittest.mock import patch
import pya
from photonic_workbench import commands
from photonic_workbench.ports import read_ports
from photonic_workbench.layer_conventions import SYSTEM_LAYERS
from check_geometry import shape_snapshot


def check_flatten_export(ns, output_dir):
    mw = pya.Application.instance().main_window()
    cv = mw.create_layout(ns.definition.technology, 1)
    view, layout = mw.current_view(), cv.layout()
    top = layout.create_cell('FLATTEN_SOURCE')
    cv.cell = top
    component = layout.create_cell('WG_MMI1x2', ns.definition.component_library, {})
    top.insert(pya.DCellInstArray(component.cell_index(), pya.DTrans(15., 20.)))
    # Legacy recognition text is stripped from flattened copies too.
    top.shapes(layout.layer(104, 9)).insert(pya.DText('{"component":"Legacy"}', pya.DTrans()))
    source = output_dir / 'flatten-source.gds'
    view.save_as(view.active_cellview_index, str(source), pya.SaveLayoutOptions())
    context = dict(main_window=mw, layout_view=view, layout=layout, top_cell=top)
    before, content = shape_snapshot(top), source.read_bytes()
    original_filename = cv.filename()
    for suffix in ('gds', 'oas'):
        target = output_dir / ('flatten-copy.' + suffix)
        commands.flatten(context, ns.definition, target)
        restored = pya.Layout()
        restored.read(str(target))
        flat = restored.top_cell()
        assert not any(flat.each_inst()) and not read_ports(flat)
        assert restored.cells() == 1
        core = pya.Region(top.begin_shapes_rec(layout.layer(0, 0)))
        exported = pya.Region(flat.begin_shapes_rec(restored.layer(0, 0)))
        assert (core ^ exported).is_empty()
        for pair in (*SYSTEM_LAYERS.values(), (104, 9), (0, 1), (0, 2)):
            index = restored.find_layer(*pair)
            assert index is None or flat.shapes(index).is_empty()
    # Cancel the save dialog; no export or source edit takes place.
    class CancelDialog:
        @staticmethod
        def getSaveFileName(*args):
            assert args[1] == 'Save Flattened Copy' and '_flat.gds' in args[2]
            return ''
    with patch.object(commands.pya, 'QFileDialog', CancelDialog):
        commands.flatten(context, ns.definition)
    try:
        commands.flatten(context, ns.definition, source)
    except ValueError:
        pass
    else:
        raise AssertionError('Source overwrite accepted')
    # Report the same refusal at the UI boundary instead of raising through Qt.
    with patch.object(pya, 'QFileDialog') as chooser, patch.object(pya, 'MessageBox') as box:
        chooser.getSaveFileName.return_value = str(source)
        mw.menu().action("tools_menu.photonic_workbench.flatten").trigger()
        box.warning.assert_called_once()
        assert 'different filename' in box.warning.call_args.args[1]
    # A failed write must leave the source editable as well.
    try:
        commands.flatten(context, ns.definition, output_dir/'missing-directory'/'copy.gds')
    except RuntimeError:
        pass
    else:
        raise AssertionError('Invalid destination accepted')
    assert shape_snapshot(top) == before and source.read_bytes() == content
    assert cv.filename() == original_filename and any(top.each_inst())
    return dict(status='passed', source_preserved=True, cancel=True, overwrite_rejected=True,
                write_failure=True, formats=['gds', 'oas'])
