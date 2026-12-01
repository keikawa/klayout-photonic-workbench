# SPDX-License-Identifier: MPL-2.0
"""Read-only layout overlays shared by routing, measurement and Check."""
import pya


def clear_markers(markers):
    for marker in markers:
        if not marker._destroyed():
            marker._destroy()
    markers.clear()


def screen_scale(view):
    """Canvas pixels per micrometer, including the native widget scaling."""
    widget = view.widget().findChild("canvas")
    return view.viewport_trans().mag * widget.width / max(1, view.viewport_width())


def add_marker(view, shape, color, markers, line_width=2):
    marker = pya.Marker(view)
    marker.color, marker.line_width = color, line_width
    marker.set(shape)
    markers.append(marker)


def box_marker(context, point, color, pixels, markers):
    """Mark a cell-local point with a square of fixed on-screen half-width."""
    view = context["layout_view"]
    center = context["cell_view"].context_dtrans() * point
    half = pixels / screen_scale(view)
    add_marker(view, pya.DBox(center.x-half, center.y-half, center.x+half, center.y+half), color, markers)
