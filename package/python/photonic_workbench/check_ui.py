# SPDX-License-Identifier: MPL-2.0
"""Manual port connectivity and inter-component core-overlap checks."""
from urllib.parse import unquote
import pya
from .view_markers import clear_markers, add_marker
from .overlap_check import component_overlaps


CONNECTION_ISSUES = {
    "width_mismatch": "Width mismatch",
    "direction_mismatch": "Connection mismatch",
    "ambiguous_connection": "Multiple connections",
    "self_connection": "Overlapping ports",
}
COLORS = {"mismatch": 0xc13e36, "overlap": 0xc17b12, "open": 0x26728c, "unchecked": 0x777777}


def check_items(result):
    """Present each suspect junction once; ordinary open ends are not errors."""
    ports = {}
    for comp in result["components"]:
        for port in comp["ports"]:
            ports.setdefault((comp["component_id"], port["name"]), []).append(port)
    items, covered, unchecked_components = [], set(), set()
    for issue in result["diagnostics"]:
        if issue["severity"] != "error":
            continue
        refs = [(p["component"], p["port"]) for p in issue.get("ports", [])]
        covered.update(refs)
        kind = "mismatch" if issue["code"] in CONNECTION_ISSUES else "unchecked"
        component = issue.get("component", "")
        if kind == "unchecked" and component:
            unchecked_components.add(component)
        points = [(p["center"]["x"], p["center"]["y"], p["width"])
                  for ref in refs for p in ports.get(ref, [])]
        items.append(dict(kind=kind, title=CONNECTION_ISSUES.get(issue["code"], "Not checked"),
                          refs=refs, component=component, points=points, detail=issue["message"]))
    for ref in result["open_ports"]:
        key = ref["component"], ref["port"]
        if key in covered or key[0] in unchecked_components:
            continue
        for port in ports.get(key, []):
            if port["port_type"] == "optical" and port["source"] == "metadata":
                items.append(dict(kind="open", title="Open port", refs=[key], component="",
                    points=[(port["center"]["x"], port["center"]["y"], port["width"])],
                    detail="Unconnected optical port"))
    for overlap in result.get('overlaps', []):
        items.append(dict(kind='overlap', title='Overlap', refs=[], component='', points=[],
            components=overlap['components'], polygons=overlap['polygons'],
            detail='Waveguide cores overlap on %d/%d. Review this placement.' % tuple(overlap['layer'])))
    return sorted(items, key=lambda item: (list(COLORS).index(item["kind"]), item["refs"],
                                          item.get('components', []), item["component"]))


def check_result(runtime, context):
    result = runtime.extractor.netlist(context['layout'], context['top_cell'])
    result['overlaps'] = component_overlaps(context['layout'], result, runtime.definition.process.waveguides)
    return result


class CheckUI:
    def __init__(self, current_runtime):
        self.current_runtime = current_runtime
        self.window = pya.Application.instance().main_window()
        self.context = self.result = None
        self.items, self.markers = [], []
        self.panel = pya.QDockWidget("Check", self.window)
        self.panel.setObjectName("photonic_workbench_check")
        self.panel.setMinimumWidth(390)
        self.panel.setMinimumHeight(300)
        body = pya.QWidget(self.panel)
        box = pya.QVBoxLayout(body)
        self.summary = pya.QLabel("", body)
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.table = pya.QTableWidget(0, 3, body)
        self.table.setHorizontalHeaderLabels(["Check", "Component", "Port"])
        self.table.verticalHeader.hide()
        self.table.setEditTriggers(pya.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(pya.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(pya.QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        for column in (0, 2):
            self.table.horizontalHeader.setSectionResizeMode(column, pya.QHeaderView.ResizeToContents)
        self.table.horizontalHeader.setSectionResizeMode(1, pya.QHeaderView.Stretch)
        box.addWidget(self.table)
        buttons = pya.QHBoxLayout()
        box.addLayout(buttons)
        self.all_button = pya.QPushButton("Highlight all", body)
        self.all_button.setEnabled(False)
        buttons.addWidget(self.all_button)
        self.button = pya.QPushButton("Check again", body)
        buttons.addWidget(self.button)
        self.panel.setWidget(body)
        self.window.addDockWidget(pya.Qt.RightDockWidgetArea, self.panel)
        self.panel.hide()
        self.button.clicked = self.run
        self.all_button.clicked = self.highlight_all
        self.table.currentCellChanged = self.locate
        self.panel.visibilityChanged = self.visibility
        self._changed = self.invalidate
        self.window.on_current_view_changed += self._changed
        # Results are snapshots. Retire them when an editing command starts;
        # KLayout does not expose database-change events to Python. Watching
        # native actions also covers toolbar buttons and keyboard shortcuts,
        # without repeatedly extracting geometry while the user works.
        menu = self.window.menu()
        edit_paths = ["edit_menu." + name for name in (
            "undo", "redo", "undo_list", "redo_list", "delete", "show_properties",
            "cut", "paste", "duplicate", "search_replace_editor")]
        for group in ("layout_menu", "cell_menu", "layer_menu", "selection_menu", "utils_menu", "mode_menu"):
            edit_paths.extend(menu.items("edit_menu." + group))
        read_only = {"select", "ruler", "photonic_workbench_measure", "area_perimeter"}
        self.edit_actions = [menu.action(path) for path in dict.fromkeys(edit_paths)
                             if path.rsplit(".", 1)[-1] not in read_only
                             and not menu.action(path).is_separator()]
        for action in self.edit_actions:
            action.on_triggered += self._changed

    def detach(self):
        if self.context:
            view = self.context["layout_view"]
            if not view._destroyed():
                view.on_cellview_changed -= self._changed
                view.on_active_cellview_changed -= self._changed
                view.on_close -= self._changed
        self.context = self.result = None

    def invalidate(self, *args):
        clear_markers(self.markers)
        self.detach()
        self.items = []
        self.all_button.setEnabled(False)
        self.table.setRowCount(0)
        self.summary.setText("Run Check again")

    def visibility(self, visible):
        if not visible:
            self.invalidate()

    def run(self, *args):
        self.invalidate()
        self.panel.show()
        try:
            runtime = self.current_runtime()
            context = runtime.active_context() if runtime else None
            if context is None:
                raise ValueError("Open a layout with a Workbench PDK.")
            view = context["layout_view"]
            view.switch_mode("select")
            result = check_result(runtime, context)
            self.items = check_items(result)
            self.context, self.result = context, result
            view.on_cellview_changed += self._changed
            view.on_active_cellview_changed += self._changed
            view.on_close += self._changed
            counts = {kind: sum(i["kind"] == kind for i in self.items) for kind in COLORS}
            summary = "%d mismatch%s · %d open port%s" % (counts["mismatch"],
                "" if counts["mismatch"] == 1 else "es", counts["open"], "" if counts["open"] == 1 else "s")
            if counts['overlap']:
                summary += ' · %d overlap%s' % (counts['overlap'], '' if counts['overlap'] == 1 else 's')
            if counts["unchecked"]:
                summary += " · %d not checked" % counts["unchecked"]
            elif not counts['overlap'] and not any(p["port_type"] == "optical" for c in result["components"] for p in c["ports"]):
                summary = "No optical ports to check"
            self.summary.setText(summary)
            self.table.blockSignals(True)
            self.table.setRowCount(len(self.items))
            for row, item in enumerate(self.items):
                refs = item["refs"]
                paths = item.get('components') or list(dict.fromkeys(ref[0] for ref in refs)) or [item["component"]]
                names = ", ".join(unquote(path.rsplit("/", 1)[-1]) for path in paths)
                values = [item["title"], names, ", ".join(ref[1] for ref in refs)]
                detail = item["detail"] + "\n" + "\n".join(p + " : " + n for p, n in refs)
                if not refs:
                    detail += '\n'.join(paths)
                for column, value in enumerate(values):
                    cell = pya.QTableWidgetItem(value)
                    cell.setToolTip(detail)
                    if column == 0:
                        cell.setForeground(pya.QBrush(pya.QColor(COLORS[item["kind"]])))
                    self.table.setItem(row, column, cell)
            self.table.blockSignals(False)
            self.table.clearSelection()
            self.all_button.setEnabled(any(item["points"] or item.get('polygons') for item in self.items))
            self.draw(self.items, context)
        except (ValueError, RuntimeError) as error:
            self.invalidate()
            self.summary.setText(str(error))
        finally:
            self.table.blockSignals(False)

    def highlight_all(self, *args):
        self.table.blockSignals(True)
        self.table.setCurrentCell(-1, -1)
        self.table.clearSelection()
        self.table.blockSignals(False)
        self.locate(None)

    def locate(self, row, *args):
        clear_markers(self.markers)
        if self.context is None or (row is not None and not 0 <= row < len(self.items)):
            return
        try:
            runtime = self.current_runtime()
            context = runtime.active_context() if runtime else None
            if (context is None or context["layout_view"] != self.context["layout_view"]
                    or context["top_cell"] != self.context["top_cell"]
                    or context["layout"] != self.context["layout"]):
                self.invalidate()
                return
            # Manual results are snapshots. Never navigate using stale port
            # positions after an intervening Move, PCell edit, Undo or Redo.
            if check_result(runtime, context) != self.result:
                self.invalidate()
                return
            self.draw(self.items if row is None else [self.items[row]], context)
        except (ValueError, RuntimeError) as error:
            self.invalidate()
            self.summary.setText(str(error))

    def draw(self, items, context):
        clear_markers(self.markers)
        view, transform = context["layout_view"], context["cell_view"].context_dtrans()
        total = pya.DBox()
        for item in items:
            bounds = pya.DBox()
            for encoded in item.get('polygons', []):
                polygon = transform * pya.DPolygon.from_s(encoded)
                add_marker(view, polygon, COLORS[item['kind']], self.markers, 3)
                bounds += polygon.bbox()
            if item.get('polygons'):
                total += bounds
                continue
            if not item['points']:
                continue
            for x, y, width in item["points"]:
                center = transform * pya.DPoint(x, y)
                half = max(.5, width * transform.mag)
                bounds += pya.DBox(center.x-half, center.y-half, center.x+half, center.y+half)
            add_marker(view, bounds, COLORS[item["kind"]], self.markers, 3)
            total += bounds
        if self.markers:
            view.zoom_box(total.enlarged(5))

    def close(self):
        self.invalidate()
        for action in self.edit_actions:
            action.on_triggered -= self._changed
        self.window.on_current_view_changed -= self._changed
        self.window.removeDockWidget(self.panel)
        self.panel._destroy()
