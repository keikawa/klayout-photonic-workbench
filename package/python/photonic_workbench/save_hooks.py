# SPDX-License-Identifier: MPL-2.0
"""Attach metadata preparation to the existing native Save actions."""
import pya

_hooks = []


def uninstall():
    for action, handler in _hooks:
        action.on_triggered -= handler
    _hooks.clear()


def install(prepare_layout):
    uninstall()
    window = pya.Application.instance().main_window()
    if window is None:
        return

    def prepare(all_views):
        # Save may ask which cellview to save after this callback. Prepare every
        # cellview in that view; Save All visits every view. No active-PDK filter:
        # a layout can legitimately contain components from several libraries.
        views = ([window.view(i) for i in range(window.views())] if all_views
                 else [window.current_view()])
        seen = set()
        for view in views:
            if view is None:
                continue
            for index in range(view.cellviews()):
                layout = view.cellview(index).layout()
                if layout in seen:
                    continue
                seen.add(layout)
                try:
                    prepare_layout(layout)
                except (ValueError, RuntimeError) as error:
                    # The native Save action proceeds independently of this hook.
                    pya.MessageBox.warning("Workbench metadata",
                        "Metadata could not be updated before saving.\n" + str(error), pya.MessageBox.Ok)

    for name in ("save", "save_as", "save_all"):
        action = window.menu().action("file_menu." + name)
        handler = lambda all_views=(name == "save_all"): prepare(all_views)
        action.on_triggered += handler
        _hooks.append((action, handler))
