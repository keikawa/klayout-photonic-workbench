# SPDX-License-Identifier: MPL-2.0
"""Trench export with explicit pdk, layout context and optional output path."""
from pathlib import Path
from datetime import datetime
import math
import pya
from .process_operations import generate_trenches, cleanup_cell
from .settings import read_float_config, write_float_config, DEFAULT_TRENCH_WIDTH_UM


def read_trench_width_um(pdk):
    width = read_float_config(pdk.setting_key('trench_width_um'), DEFAULT_TRENCH_WIDTH_UM)
    return width if math.isfinite(width) and width > 0 else DEFAULT_TRENCH_WIDTH_UM


def read_corner_radius_um(pdk, width_um):
    radius = read_float_config(pdk.setting_key('trench_corner_radius_um'), width_um / 2)
    return min(max(radius, 0), width_um) if math.isfinite(radius) else width_um / 2


def sanitize_filename_part(text):
    s = ''.join(ch if (ch.isalnum() or ch in ('-', '_', '.')) else '_' for ch in str(text))
    s = s.strip('._')
    return s or 'layout'


def build_output_path(src_cv, top_cell):
    src_filename = src_cv.filename() if src_cv is not None else ''

    if src_filename:
        p = Path(src_filename)
        suffixes = ''.join(p.suffixes)
        ext = suffixes if suffixes else '.gds'
        base = p.name[:-len(ext)] if ext else p.stem
        base = sanitize_filename_part(base)
        out_dir = p.parent
    else:
        ext = '.gds'
        base = sanitize_filename_part(top_cell.name)
        out_dir = Path.home()

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    out_name = f'{base}_trenches_{timestamp}{ext}'
    return str(out_dir / out_name)


def generate_trench_copy(context, trench_width_um, pdk, output_path=None, *, corner_radius_um=None):
    layout = context['layout']
    top = context['top_cell']
    mw = context['main_window']

    src_cv = context['layout_view'].active_cellview()
    out_path = str(output_path) if output_path is not None else build_output_path(src_cv, top)
    options = pya.SaveLayoutOptions()
    options.set_format_from_filename(out_path)
    title = "Generating Trench"
    progress = pya.RelativeProgress(title, 100, 1)

    def update(layer, fraction):
        progress.desc = f"{title} · {layer}"
        progress.value = 5 + round(90 * fraction)

    try:
        work_layout = pya.Layout()
        work_layout.dbu = layout.dbu
        work_top = work_layout.create_cell(top.name)
        work_top.copy_tree(top)
        progress.value = 2
        work_top.flatten(True)
        cleanup_cell(work_top, work_layout, pdk.process, 'helpers')
        generate_trenches(work_top, work_layout, pdk.process, trench_width_um,
                          corner_radius_um, progress=update)
        progress.desc = title
        progress.value = 95
        work_layout.write(out_path, options)
    finally:
        progress._destroy()

    mw.message(f'Saved trench layout: {out_path}', 10000)


def run(context, pdk):
    dialog = pya.QDialog(context['main_window'])
    dialog.setWindowTitle('Generate Trench Copy')
    form = pya.QFormLayout(dialog)
    width = pya.QDoubleSpinBox(dialog)
    width.setObjectName('trench_width_um')
    width.setDecimals(3)
    width.setRange(0.001, 1.0e6)
    width.setValue(read_trench_width_um(pdk))
    form.addRow('Trench width [µm]:', width)
    radius = pya.QDoubleSpinBox(dialog)
    radius.setObjectName('trench_corner_radius_um')
    radius.setDecimals(3)
    radius.setRange(0, width.value)
    radius.setSingleStep(0.1)
    radius.setValue(read_corner_radius_um(pdk, width.value))
    width.valueChanged = lambda value: radius.setMaximum(value)
    form.addRow('Outer boundary radius [µm]:', radius)
    buttons = pya.QDialogButtonBox(pya.Qt.Horizontal, dialog)
    buttons.setStandardButtons(pya.QDialogButtonBox.Ok | pya.QDialogButtonBox.Cancel)
    buttons.accepted = dialog.accept
    buttons.rejected = dialog.reject
    form.addRow(buttons)
    try:
        if not dialog.exec_():
            return
        width_um, radius_um = width.value, radius.value
    finally:
        dialog._destroy()

    try:
        generate_trench_copy(context, width_um, pdk, corner_radius_um=radius_um)
    except RuntimeError as error:
        # KLayout reports the native progress bar's Cancel action as a RuntimeError.
        if not str(error).startswith("Operation cancelled in RelativeProgress"):
            raise
        context['main_window'].message("Trench generation cancelled", 5000)
        return
    write_float_config(pdk.setting_key('trench_width_um'), width_um)
    write_float_config(pdk.setting_key('trench_corner_radius_um'), radius_um)
    pya.Application.instance().commit_config()
