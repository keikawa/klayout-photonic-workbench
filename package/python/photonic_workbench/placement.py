# SPDX-License-Identifier: MPL-2.0
"""Apply the selected waveguide layer at the start of native PCell placement."""
import pya
from .layer_conventions import DATATYPES

_hook = None


def _layer_parameters(text, changes):
    """Replace only named fields in KLayout's parameter config, preserving all
    other values verbatim (including quoted strings and nested shape/list data).
    """
    text = text.strip().removeprefix("!")
    fields, start, stack, quote, escaped = [], 0, [], "", False
    for i, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char in "([{":
            stack.append(char)
        elif char in ")]}":
            if not stack or stack.pop() != dict(zip(")]}", "([{"))[char]:
                raise ValueError("Invalid native PCell parameter configuration.")
        elif char == ";" and not stack:
            fields.append(text[start:i])
            start = i + 1
    if quote or stack:
        raise ValueError("Incomplete native PCell parameter configuration.")
    fields.append(text[start:])
    result = [field for field in fields if field.strip()
              and field.partition(":")[0].strip().strip("\"'") not in changes]
    result.extend('%s:[layer:%s]' % (name, info.to_s()) for name, info in changes.items())
    return "!" + ";".join(result) + ";"


def placement_layers(declaration, process, selected):
    """A single-waveguide PCell follows that waveguide's selected family.
    Multi-waveguide or fixed/general-layer devices have no unambiguous remap.
    """
    if selected not in {wg.pair("core") for wg in process.waveguides}:
        return {}
    waveguide_numbers = {wg.number for wg in process.waveguides}
    fields = {p.name: p.default for p in declaration.get_parameters()
              if p.type == pya.PCellParameterDeclaration.TypeLayer
              and isinstance(p.default, pya.LayerInfo) and p.default.layer in waveguide_numbers
              and p.default.datatype in DATATYPES["waveguide"].values()}
    if len({v.layer for v in fields.values()}) != 1 or not any(v.datatype == 0 for v in fields.values()):
        return {}
    return {name: pya.LayerInfo(selected[0], info.datatype) for name, info in fields.items()}


class PlacementHook(pya.EditorHooks):
    def __init__(self, current_runtime):
        super().__init__()
        self.current_runtime = current_runtime
        self.updating = False
        self.register("photonic_workbench_pcell_placement")

    def begin_create_instances(self, cellview):
        if self.updating:
            return
        try:
            rt = self.current_runtime()
        except ValueError:
            return
        if rt is None or not rt.accepts(cellview.technology):
            return
        view = cellview.view()
        if view.get_config("edit-inst-lib-name") != rt.definition.component_library:
            return
        name = view.get_config("edit-inst-cell-name")
        library = rt.pcell_library.layout()
        if name not in library.pcell_names():
            return
        selected = view.current_layer
        if selected.is_null():
            return
        layer = selected.current()
        if layer.has_children() or layer.source_cellview not in (-1, cellview.index()):
            return
        changes = placement_layers(library.pcell_declaration(name), rt.definition.process,
                                   (layer.source_layer, layer.source_datatype))
        if not changes:
            return
        value = _layer_parameters(view.get_config("edit-inst-pcell-parameters") or "!", changes)
        self.updating = True
        try:
            view.set_config("edit-inst-pcell-parameters", value)
            view.commit_config()
        finally:
            self.updating = False


def install(current_runtime):
    global _hook
    uninstall()
    _hook = PlacementHook(current_runtime)


def uninstall():
    global _hook
    if _hook is not None:
        _hook._destroy()
        _hook = None
