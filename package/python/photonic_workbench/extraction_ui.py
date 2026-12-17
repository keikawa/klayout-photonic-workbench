# SPDX-License-Identifier: MPL-2.0
"""One extraction result, with component inventory, connections and diagnostics."""
import json
import pya
from .netlist import write_export


def create_dialog(result, parent):
    dialog = pya.QDialog(parent)
    dialog.setObjectName("photonic_workbench_extract")
    dialog.setWindowTitle("Extract — " + result["top_cell"])
    dialog.resize(900, 550)
    box = pya.QVBoxLayout(dialog)
    errors = sum(i["severity"] == "error" for i in result["diagnostics"])
    warnings = sum(i["severity"] == "warning" for i in result["diagnostics"])
    summary = pya.QLabel("%d components · %d connections · %d open ports · %d errors · %d warnings" %
        (len(result["components"]), len(result["nets"]), len(result["open_ports"]), errors, warnings), dialog)
    box.addWidget(summary)
    tabs = pya.QTabWidget(dialog)
    box.addWidget(tabs)

    def page(title, lines):
        text = pya.QPlainTextEdit(dialog)
        text.setReadOnly(True)
        text.setLineWrapMode(pya.QPlainTextEdit.NoWrap)
        text.setPlainText("\n".join(lines) if lines else "None")
        tabs.addTab(text, title)

    def parameters(values):
        return ", ".join(k + "=" + (format(v, ".9g") if isinstance(v, float) else json.dumps(v, ensure_ascii=False))
                         for k, v in values.items()) or "none"

    page("Components", ["%s\n  %s · cell=%s\n  params: %s\n  ports: %s\n" %
        (c["component_id"], c["component"], c["cell"], parameters(c["params"]),
         ", ".join(p["name"] for p in c["ports"]) or "none") for c in result["components"]])

    def endpoint(ref):
        return ref["component"] + " : " + ref["port"]

    page("Connections", [n["name"] + "   " + " ↔ ".join(endpoint(r) for r in n["ports"]) for n in result["nets"]]
        + ["", "External ports:"] + [p["name"] + " → " + (endpoint(p["connection"]) if p["connection"] else "unresolved") for p in result["external_ports"]]
        + ["", "Open ports (not automatically inputs/outputs):"] + [endpoint(p) for p in result["open_ports"]])
    page("Diagnostics", [i["severity"].upper() + " · " + i["code"] + "\n  " + i["message"] + "\n  "
        + (i.get("component") or ", ".join(endpoint(p) for p in i.get("ports", []))) + "\n" for i in result["diagnostics"]])
    if errors:
        tabs.setCurrentIndex(2)
    box.addWidget(pya.QLabel("Optical port connectivity only. Waveguides retain their parameters. Open ports are listed separately.", dialog))
    row = pya.QHBoxLayout()
    box.addLayout(row)
    selector = pya.QComboBox(dialog)
    selector.addItems(["Netlist JSON", "Component list CSV", "Extraction report JSON"])
    row.addWidget(selector)
    save = pya.QPushButton("Export…", dialog)
    save.setObjectName("export_extraction")
    row.addWidget(save)
    close = pya.QPushButton("Close", dialog)
    close.setObjectName("close_extraction")
    row.addWidget(close)
    # Let Qt discard clicked(bool)'s argument before calling the zero-argument slot.
    pya.QObject.connect(close, "2clicked(bool)", dialog, "1accept()")
    status = pya.QLabel("", dialog)
    box.addWidget(status)

    def update(*args):
        valid = result["valid"] or selector.currentIndex != 0
        save.setEnabled(valid)
        status.setText("Resolve errors before exporting a netlist. The report and component list remain available." if not valid else "")

    selector.currentIndexChanged = update
    update()

    def export(*args):
        kind, suffix, pattern = [("netlist", ".netlist.json", "JSON (*.json)"),
            ("components", ".components.csv", "CSV (*.csv)"), ("report", ".extraction.json", "JSON (*.json)")][selector.currentIndex]
        try:
            filename = pya.FileDialog.ask_save_file_name("Export " + selector.currentText, "layout" + suffix, pattern)
            if not filename:
                return
            write_export(result, filename, kind)
            status.setText("Saved: " + filename)
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            pya.MessageBox.warning("Export failed", str(error), pya.MessageBox.Ok)

    save.clicked = export
    return dialog


def show_extraction(extractor):
    window = pya.Application.instance().main_window()
    try:
        result = extractor.netlist()
        dialog = create_dialog(result, window)
        try:
            dialog.exec_()
        finally:
            dialog._destroy()
        return result
    except (ValueError, RuntimeError) as error:
        pya.MessageBox.warning("Extract", str(error), pya.MessageBox.Ok)
        return None
