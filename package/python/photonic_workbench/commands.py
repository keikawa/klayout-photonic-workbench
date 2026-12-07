# SPDX-License-Identifier: MPL-2.0
"""Explicit layout export commands."""
from pathlib import Path
import pya

from .process_operations import cleanup_cell


def flatten(context, pdk, output_path=None):
    mw = context["main_window"]
    layout, top = context["layout"], context["top_cell"]
    source = context["layout_view"].active_cellview().filename()
    if output_path is None:
        path = Path(source) if source else Path.home() / (top.name + ".gds")
        suffix = ''.join(path.suffixes) or '.gds'
        stem = path.name[:-len(suffix)] if path.suffix else path.name
        suggested = str(path.with_name(stem + "_flat" + suffix))
        output_path = pya.QFileDialog.getSaveFileName(
            mw, "Save Flattened Copy", suggested,
            "Layout files (*.gds *.oas *.gds.gz *.oas.gz)")
        if not output_path:
            return
    target = Path(output_path)
    if not target.suffix:
        target = target.with_suffix('.gds')
    if source:
        original = Path(source)
        if (target.resolve() == original.resolve()
                or (target.exists() and original.exists() and target.samefile(original))):
            raise ValueError("Choose a different filename to preserve the source layout.")

    work_layout = pya.Layout()
    work_layout.dbu = layout.dbu
    work_top = work_layout.create_cell(top.name)
    work_top.copy_tree(top)
    work_top.flatten(True)
    cleanup_cell(work_top, work_layout, pdk.process, "helpers")
    options = pya.SaveLayoutOptions()
    options.set_format_from_filename(str(target))
    work_layout.write(str(target), options)
    mw.message(f"Saved flattened copy: {target}", 10000)
