# SPDX-License-Identifier: MPL-2.0
from contextlib import contextmanager
import pya

def get_active_context(accepts):
    app = pya.Application.instance()
    if app is None:
        return None

    mw = app.main_window()
    if mw is None:
        return None

    lv = mw.current_view()
    if lv is None:
        return None

    cv = lv.active_cellview()
    if cv is None or not cv.is_valid() or cv.cell is None:
        return None
    if not accepts(cv.technology):
        return None

    return {
        'main_window': mw,
        'layout_view': lv,
        'cell_view': cv,
        'layout': cv.layout(),
        'top_cell': cv.cell,
    }


def discard_destroyed_plugins(plugins):
    # Changing another factory can recreate tools while their views stay open.
    # The old Python callbacks and event filters are still attached to the view.
    for plugin in plugins[:]:
        if plugin._destroyed():
            if not plugin.canvas._destroyed():
                plugin.close()
            plugins.remove(plugin)


def layer_info_keys(layer_infos):
    return {(info.layer, info.datatype) for info in layer_infos}


def iter_matching_shapes(cell, layout, layer_infos):
    target_keys = layer_info_keys(layer_infos)
    for layer_index in layout.layer_indexes():
        info = layout.get_info(layer_index)
        if (info.layer, info.datatype) not in target_keys:
            continue
        for shape in cell.shapes(layer_index).each():
            yield layer_index, info, shape


@contextmanager
def edit_transaction(view, description):
    """Commit a synchronous edit, or undo only this edit on failure.

    KLayout discards empty transactions. Distinguish this description from the
    preceding undo entry so an early failure cannot undo the user's last edit.
    Expected input errors should be checked before entering: starting any native
    transaction discards the redo branch. Do not nest or process events inside.
    """
    if view.is_transacting():
        raise RuntimeError("Cannot start a Workbench edit inside another transaction.")
    manager = pya.Application.instance().main_window().manager()
    previous = manager.transaction_for_undo() if manager.has_undo() else None
    name = description + " (2)" if previous == description else description
    view.transaction(name)
    try:
        yield
    except BaseException:
        view.commit()
        if manager.has_undo() and manager.transaction_for_undo() == name:
            manager.undo()
            # A failed partial edit must not be available through Redo.
            manager.transaction("Discard failed edit")
            manager.commit()
        raise
    else:
        view.commit()
