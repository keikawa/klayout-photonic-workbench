# SPDX-License-Identifier: MPL-2.0
"""Resolve native route/guide selections and edit one placed route atomically."""
import pya
from .route_editing import route_state
from .route_geometry import centerline
from .layout_helpers import edit_transaction
from . import route_links
from .route_planner import ROUTE_MODES


def selected_route(selected, runtime, context):
    if selected.cv_index != context['cell_view'].index() or selected.path_length() != 1:
        return None
    reference = next(selected.each_inst()).inst()
    inst = next((i for i in context['top_cell'].each_inst() if i == reference), None)
    if inst is None:
        return None
    cell = inst.cell
    if (not cell.is_library_cell() or cell.library().id() != runtime.router.library.id()
            or route_state(inst) is None):
        return None
    if not selected.is_cell_inst():
        params = inst.pcell_parameters_by_name()
        if (context['layout'].get_info(selected.layer) != params['guide_layer'] or
                not any(s.is_path() and s == selected.shape for s in cell.shapes(selected.layer).each())):
            return None
    return inst


def edit_route(runtime, context, inst, field, value, guide=False):
    if field == 'mode':
        if value not in ROUTE_MODES:
            raise ValueError('Unknown routing mode.')
        data = route_links.record(inst)
        if data.get('mode', 'manhattan') != value:
            route_links.validate_write(inst)
            data['mode'] = value
            with edit_transaction(context['layout_view'], 'Change waveguide routing mode'):
                route_links.write(inst, data)
            restore_selection(context,inst,guide)
        return
    params = inst.pcell_parameters_by_name()
    params['path_obj'] = params['path_obj'].dup()
    scale = inst.dcplx_trans.mag
    if field == 'width':
        params['path_obj'].width = value / scale
    elif field == 'radius':
        params['radius'] = value / scale
    elif field == 'layer':
        if not 0 <= value < len(runtime.definition.process.waveguides):
            raise ValueError('Choose a waveguide layer.')
        target = runtime.definition.process.waveguides[value]
        for parameter, role in (('target_layer','core'),('port_layer','port'),('guide_layer','path')):
            params[parameter] = pya.LayerInfo(*target.pair(role))
    else:
        raise ValueError('Unknown route property.')
    path, radius = params['path_obj'], params['radius']
    if path.width <= 0 or radius <= path.width / 2:
        raise ValueError('Width must be positive and radius must exceed half the width.')
    centerline(tuple((p.x,p.y) for p in path.each_point()),radius)
    if params == inst.pcell_parameters_by_name():
        return
    view = context['layout_view']
    with edit_transaction(view, 'Edit waveguide '+field):
        inst.change_pcell_parameters(params)
        view.add_missing_layers()
    restore_selection(context,inst,guide)


def restore_selection(context,inst,guide):
    view = context['layout_view']
    params = inst.pcell_parameters_by_name()
    # The old guide shape belongs to the previous PCell variant. Replace that
    # selection so subsequent edits still address this same placed instance.
    selection = pya.ObjectInstPath()
    selection.cv_index = context['cell_view'].index()
    selection.append_path(pya.InstElement(inst))
    if guide:
        selection.layer = context['layout'].layer(params['guide_layer'])
        selection.shape = next(s for s in inst.cell.shapes(selection.layer).each() if s.is_path())
    view.object_selection = [selection]
