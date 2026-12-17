# SPDX-License-Identifier: MPL-2.0
"""Read-only, two-click port ruler with an explicit path breakdown."""
from pathlib import Path
import math
import pya
from .layout_helpers import discard_destroyed_plugins
from .path_length import PathGraph, measurement
from .path_traces import trace_points
from .view_markers import clear_markers, screen_scale, add_marker, box_marker

MODE = "photonic_workbench_measure"


def format_length(length):
    return "—" if length is None else "%.1f µm" % length


class MeasureTool(pya.Plugin):
    def __init__(self, owner, view):
        super().__init__()
        self.owner, self.canvas = owner, view
        self.active = False
        self.graph = self.start = self.end = None
        self.paths = []
        self.port_markers, self.path_markers = [], []
        self._changed, self._viewport = self.changed, self.show_ports
        view.on_cellview_changed += self._changed
        view.on_active_cellview_changed += self._changed
        view.on_viewport_changed += self._viewport

    def context(self):
        runtime = self.owner.current_runtime()
        context = runtime.active_context() if runtime else None
        if context is None or context["layout_view"] != self.canvas:
            raise ValueError("Open a layout with a Workbench PDK.")
        return runtime, context

    def say(self, text):
        self.owner.status.setText(text)
        self.owner.status.setVisible(bool(text))

    def load(self):
        runtime, context = self.context()
        self.graph = PathGraph(runtime.extractor.netlist(context["layout"], context["top_cell"]))
        return context

    def reset(self, *args):
        self.start = self.end = None
        self.paths = []
        clear_markers(self.path_markers)
        self.owner.selector.clear()
        self.owner.clear_result()
        self.graph = None
        try:
            self.load()
            self.show_ports()
            self.say("Select start port")
        except (ValueError, RuntimeError) as error:
            clear_markers(self.port_markers)
            self.say(str(error))

    def activated(self):
        self.active = True
        self.owner.panel.show()
        self.reset()

    def deactivated(self):
        self.active = False
        clear_markers(self.port_markers)
        clear_markers(self.path_markers)
        self.graph = self.start = self.end = None
        self.paths = []
        self.owner.panel.hide()

    def changed(self, *args):
        if self.active:
            self.reset()

    def marker(self, node, color, pixels, markers, context):
        point = self.graph.ports[node]["center"]
        box_marker(context, pya.DPoint(point["x"], point["y"]), color, pixels, markers)

    def show_ports(self, *args):
        clear_markers(self.port_markers)
        if not self.active or self.graph is None or self.end is not None:
            return
        try:
            _, context = self.context()
            box = context["cell_view"].context_dtrans().inverted() * self.canvas.box()
            for node, port in self.graph.ports.items():
                if box.contains(pya.DPoint(port["center"]["x"], port["center"]["y"])):
                    self.marker(node, 0x008fba, 4, self.port_markers, context)
        except (ValueError, RuntimeError) as error:
            self.say(str(error))

    def pick(self, position, context):
        inverse = context["cell_view"].context_dtrans().inverted()
        point = inverse * position
        radius = 12 / screen_scale(self.canvas) * inverse.mag
        distances = sorted((math.hypot(p["center"]["x"]-point.x, p["center"]["y"]-point.y), node)
                           for node, p in self.graph.ports.items())
        if not distances or distances[0][0] > radius:
            return None
        if len(distances) > 1 and abs(distances[1][0]-distances[0][0]) < context["layout"].dbu / 2:
            raise ValueError("More than one unconnected port is equally close. Choose an unambiguous endpoint.")
        return distances[0][1]

    def mouse_moved_event(self, position, buttons, prio):
        if prio and self.active:
            self.set_cursor(pya.Cursor.Cross)
        return False

    def mouse_click_event(self, position, buttons, prio):
        if not prio or not self.active:
            return False
        if buttons & pya.ButtonState.RightButton:
            self.reset()
            return True
        if not buttons & pya.ButtonState.LeftButton:
            return False
        try:
            # Re-extract on each click, never on mouse motion. Do not measure
            # stale PCell parameters or connections after an intervening edit.
            context = self.load()
            node = self.pick(position, context)
            if node is None:
                self.say("Click a highlighted port.")
                return True
            if self.start is None or self.end is not None:
                self.start, self.end = node, None
                self.show_ports()
                self.paths = []
                clear_markers(self.path_markers)
                self.owner.selector.clear()
                self.owner.clear_result()
                self.marker(node, 0x00a060, 7, self.path_markers, context)
                self.say("Select end port")
            else:
                self.end = node
                self.paths, limited = self.graph.paths_between(self.start, self.end)
                self.owner.selector.clear()
                if not self.paths:
                    self.end = None
                    self.say("No defined path connects these ports." +
                             (" Search limit reached; use closer endpoints." if limited else "") +
                             (" Cells without internal path definitions: " + ", ".join(self.graph.undefined) if self.graph.undefined else ""))
                    return True
                multiple = len(self.paths) > 1 or limited
                self.owner.selector.blockSignals(True)
                if multiple:
                    self.owner.selector.addItem("Choose a path")
                for i, path in enumerate(self.paths):
                    result = measurement(path)
                    self.owner.selector.addItem("Path %d · %s" % (i+1, format_length(result["length_um"])))
                self.choice_offset = 1 if multiple else 0
                self.owner.selector.setCurrentIndex(0)
                self.owner.selector.setVisible(multiple)
                self.owner.selector.blockSignals(False)
                self.say("Search limit reached" if limited else "")
                self.select_path(0)
        except (ValueError, RuntimeError) as error:
            self.graph = self.start = self.end = None
            self.paths = []
            clear_markers(self.path_markers)
            clear_markers(self.port_markers)
            self.owner.selector.clear()
            self.owner.clear_result()
            self.say(str(error))
        return True

    def select_path(self, index):
        self.show_ports()
        clear_markers(self.path_markers)
        self.owner.clear_result()
        if not self.active or self.graph is None or self.start is None:
            return
        try:
            _, context = self.context()
            for node, color in ((self.start, 0x00a060), (self.end, 0xd06020)):
                if node in self.graph.ports:
                    self.marker(node, color, 7, self.path_markers, context)
            index -= getattr(self, "choice_offset", 0)
            if not 0 <= index < len(self.paths):
                return
            path = self.paths[index]
            self.owner.show_result(self.graph, path)
            for edge in path:
                if "trace" not in edge:
                    continue
                comp = self.graph.components[edge["component"]]
                p = comp["placement"]
                trans = context["cell_view"].context_dtrans() * pya.DCplxTrans(p["magnification"], p["angle_deg"], p["mirror"], p["x"], p["y"])
                color = 0x008fba if edge["length_um"] is not None else 0xc08020
                points = [trans * pya.DPoint(*point) for point in trace_points(edge["trace"])]
                add_marker(self.canvas, pya.DPath(points, 0), color, self.path_markers, 3)
        except (ValueError, RuntimeError) as error:
            self.say(str(error))

    def shortcut_override_event(self, key, buttons):
        return self.active and key == pya.Qt.Key_Escape.to_i()

    def key_event(self, key, buttons):
        if self.shortcut_override_event(key, buttons):
            if self.start is None:
                self.canvas.switch_mode("select")
            else:
                self.reset()
            return True
        return False

    def close(self):
        self.deactivated()
        self.canvas.on_cellview_changed -= self._changed
        self.canvas.on_active_cellview_changed -= self._changed
        self.canvas.on_viewport_changed -= self._viewport


class MeasureFactory(pya.PluginFactory):
    def __init__(self, owner):
        super().__init__()
        self.owner, self.plugins = owner, []
        self.register(100001, MODE, "Length", str(Path(__file__).with_name("measure.svg")))

    def create_plugin(self, manager, dispatcher, view):
        discard_destroyed_plugins(self.plugins)
        tool = MeasureTool(self.owner, view)
        self.plugins.append(tool)
        return tool


class MeasurementUI:
    def __init__(self, current_runtime):
        self.current_runtime = current_runtime
        self.window = pya.Application.instance().main_window()
        self.panel = pya.QDockWidget("Path Length", self.window)
        self.panel.setObjectName("photonic_workbench_measurement")
        self.panel.setMinimumWidth(360)
        self.panel.setMinimumHeight(340)
        body = pya.QWidget(self.panel)
        box = pya.QVBoxLayout(body)
        caption = pya.QLabel("Total length", body)
        box.addWidget(caption)
        self.total = pya.QLabel("—", body)
        self.total.setStyleSheet("font-size: 24px; font-weight: bold; padding-bottom: 6px;")
        box.addWidget(self.total)
        self.selector = pya.QComboBox(body)
        self.selector.hide()
        box.addWidget(self.selector)
        self.status = pya.QLabel("Select start port", body)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self.details = pya.QTableWidget(0, 3, body)
        self.details.setHorizontalHeaderLabels(["Component", "Ports", "Length [µm]"])
        self.details.verticalHeader.hide()
        self.details.setEditTriggers(pya.QAbstractItemView.NoEditTriggers)
        self.details.setSelectionBehavior(pya.QAbstractItemView.SelectRows)
        self.details.setSelectionMode(pya.QAbstractItemView.SingleSelection)
        self.details.setAlternatingRowColors(True)
        self.details.setShowGrid(False)
        header = self.details.horizontalHeader
        header.setSectionResizeMode(0, pya.QHeaderView.Stretch)
        header.setSectionResizeMode(1, pya.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, pya.QHeaderView.ResizeToContents)
        self.details.setMinimumHeight(150)
        box.addWidget(self.details)
        reset = pya.QPushButton("New measurement", body)
        box.addWidget(reset)
        reset.clicked = self.reset
        self.panel.setWidget(body)
        self.window.addDockWidget(pya.Qt.RightDockWidgetArea, self.panel)
        self.panel.hide()
        self.factory = MeasureFactory(self)
        self.selector.currentIndexChanged = self.select_path
        self.panel.visibilityChanged = self.visibility

    def clear_result(self):
        self.total.setText("—")
        self.details.setRowCount(0)
        self.selector.setVisible(self.selector.count > 1)

    def show_result(self, graph, path):
        self.total.setText(format_length(measurement(path)["length_um"]))
        self.details.setRowCount(len(path))
        for row, edge in enumerate(path):
            comp = graph.components[edge["component"]]
            values = [comp["component"], " → ".join(edge["ports"]),
                      "—" if edge["length_um"] is None else "%.1f" % edge["length_um"]]
            for column, value in enumerate(values):
                item = pya.QTableWidgetItem(value)
                if column == 0:
                    item.setToolTip(edge["component"])
                elif column == 2:
                    item.setTextAlignment(pya.Qt.AlignRight.to_i() | pya.Qt.AlignVCenter.to_i())
                self.details.setItem(row, column, item)

    def active_tool(self):
        return next((p for p in self.factory.plugins if not p._destroyed() and p.active
                     and p.canvas == self.window.current_view()), None)

    def reset(self, *args):
        tool = self.active_tool()
        if tool:
            tool.reset()

    def select_path(self, index):
        tool = self.active_tool()
        if tool:
            tool.select_path(index)

    def visibility(self, visible):
        tool = self.active_tool()
        if not visible and tool:
            tool.canvas.switch_mode("select")

    def activate(self):
        view = self.window.current_view()
        if view:
            view.switch_mode(MODE)

    def close(self):
        for tool in self.factory.plugins:
            if not tool._destroyed():
                if tool.canvas.mode_name() == MODE:
                    tool.canvas.switch_mode("select")
                tool.close()
        self.factory._destroy()
        self.window.removeDockWidget(self.panel)
        self.panel._destroy()
