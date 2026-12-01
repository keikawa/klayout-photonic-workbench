# SPDX-License-Identifier: MPL-2.0
import pya

DEFAULT_TRENCH_WIDTH_UM = 2.0
DEFAULT_NEW_LAYOUT_SIZE_UM = 100.0
_new_layout_action = None
_new_layout_timer = None
_new_layout_finish_timer = None


def _initialize_display(default_library):
    """Apply initial preferences once; later choices remain KLayout settings."""
    app = pya.Application.instance()
    if app.get_config("photonic_workbench.grid_initialized") != "1":
        app.set_config("grid-micron", "1")
        app.set_config("photonic_workbench.grid_initialized", "1")
    if app.get_config("photonic_workbench.grid_display_initialized") != "1":
        # Display styles from the reference KLayout profile, not its edit grid.
        for key, value in {
            "grid-visible": "true",
            "grid-show-ruler": "true",
            "grid-density": "4",
            "grid-style0": "dotted-lines",
            "grid-style1": "light-dotted-lines",
            "grid-style2": "light-dotted-lines",
        }.items():
            app.set_config(key, value)
        app.set_config("photonic_workbench.grid_display_initialized", "1")
    if app.get_config("photonic_workbench.view_defaults_initialized") != "1":
        app.set_config("initial-hier-depth", "999")
        app.set_config("full-hierarchy-new-cell", "true")
        app.set_config("current-lib-view", default_library)
        app.set_config("photonic_workbench.view_defaults_initialized", "1")
    app.commit_config()


def _set_new_layout_defaults():
    # KLayout 0.30 has no persistent config for this native dialog field.
    # Change its default before user input, letting KLayout create/zoom the view.
    dialog = pya.QApplication.activeModalWidget()
    if dialog is not None and dialog.objectName == "new_layout_properties_dialog":
        field = dialog.findChild("window_le")
        if field is not None:
            field.text = f"{DEFAULT_NEW_LAYOUT_SIZE_UM:g}"
        dialog.accepted += _on_new_layout_accepted


def _on_new_layout():
    # One-shot callbacks around the native dialog; no idle polling or view watcher.
    _new_layout_timer.start(0)


def _on_new_layout_accepted():
    # Native New Layout resets the depth to 1 after closing its dialog.
    _new_layout_finish_timer.start(0)


def _finish_new_layout():
    app = pya.Application.instance()
    view = app.main_window().current_view()
    if view is not None:
        view.max_hier_levels = int(app.get_config("initial-hier-depth"))


def install(default_library):
    global _new_layout_action, _new_layout_timer, _new_layout_finish_timer
    uninstall()
    _initialize_display(default_library)
    _new_layout_timer = pya.QTimer()
    _new_layout_timer.setSingleShot(True)
    _new_layout_timer.timeout = _set_new_layout_defaults
    _new_layout_finish_timer = pya.QTimer()
    _new_layout_finish_timer.setSingleShot(True)
    _new_layout_finish_timer.timeout = _finish_new_layout
    _new_layout_action = pya.Application.instance().main_window().menu().action("file_menu.new_layout")
    _new_layout_action.on_triggered += _on_new_layout


def uninstall():
    global _new_layout_action, _new_layout_timer, _new_layout_finish_timer
    if _new_layout_action is not None:
        _new_layout_action.on_triggered -= _on_new_layout
        _new_layout_action = None
    if _new_layout_timer is not None:
        _new_layout_timer.stop()
        _new_layout_timer = None
    if _new_layout_finish_timer is not None:
        _new_layout_finish_timer.stop()
        _new_layout_finish_timer = None


def read_float_config(key, default_value):
    app = pya.Application.instance()
    try:
        s = app.get_config(key)
        if s is None or s == '':
            return default_value
        return float(s)
    except Exception:
        return default_value


def write_float_config(key, value):
    app = pya.Application.instance()
    app.set_config(key, f'{float(value):.6f}')
