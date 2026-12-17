# SPDX-License-Identifier: MPL-2.0
"""Process-bound libraries and GUI command dispatch using ordinary Python imports."""
import pya

from .layout_helpers import get_active_context
from .pdk import load_pcells
from .technology import prepare_technology
from . import trench, commands, router, extractor, ports, save_hooks, component_records

_runtimes = {}
_default = None


class PdkRuntime:
    def __init__(self, definition, accept_unassigned=False):
        self.definition = definition
        self.accept_unassigned = accept_unassigned
        self.provider = load_pcells(definition.pcell_file)
        declared = {layer.name: layer.kind for layer in definition.process.layers}
        missing = [name for name, kind in getattr(self.provider, "REQUIRED_LAYERS", {}).items()
                   if declared.get(name) != kind]
        if missing:
            raise ValueError("Component library requires layer types: " + ", ".join(missing))
        self.layers = {role: pya.LayerInfo(*pair) for role, pair in definition.process.layer_map.items()}
        self.pcell_library = None
        self.router = None
        self.extractor = None

    def accepts(self, technology):
        return technology == self.definition.technology or (not technology and self.accept_unassigned)

    def active_context(self):
        return get_active_context(self.accepts)

    def start(self):
        library = pya.Library()
        library.description = self.definition.process.process_id
        library.layout().dbu = self.definition.dbu_um
        self.provider.register_pcells(library.layout(), self.definition.process, self.layers,
                                      self.definition.waveguide_defaults)
        library.register(self.definition.component_library)
        self.pcell_library = library
        self.router = router.create_router(self.definition, self.active_context)
        if not self.accept_unassigned:
            for library in (self.pcell_library, self.router.library):
                library.add_technology(self.definition.technology)
        self.extractor = extractor.Extractor(self.definition.process, self.active_context)

    def stop(self):
        if self.router is not None:
            self.router.watcher.timer.stop()


def register_pdk(definition, *, accept_unassigned=False):
    if definition.key in _runtimes:
        existing = _runtimes[definition.key]
        if existing.definition != definition or existing.accept_unassigned != accept_unassigned:
            raise ValueError("Process identity already registered with a different definition")
        return existing
    for existing in _runtimes.values():
        other = existing.definition
        if definition.technology == other.technology:
            raise ValueError("Technology already assigned to another process")
        if accept_unassigned and existing.accept_unassigned:
            raise ValueError("Only one process may accept unassigned layouts")
    for name in (definition.component_library, definition.routing_library):
        if name in pya.Library.library_names():
            raise ValueError("Library name already registered: " + name)
    # Accept the source Technology and our persisted, resolved layer display path.
    existing = (pya.Technology.technology_by_name(definition.technology)
                if definition.technology in pya.Technology.technology_names() else None)
    tech = prepare_technology(definition)
    if existing is not None and existing.to_xml() not in (definition._technology.to_xml(), tech.to_xml()):
        raise ValueError("Registered Technology differs from " + str(definition.technology_file))
    runtime = PdkRuntime(definition, accept_unassigned)
    if existing is None:
        pya.Technology.register_technology(tech)
    else:
        existing.assign(tech)
    runtime.start()
    _runtimes[definition.key] = runtime
    return runtime


def current_runtime():
    window = pya.Application.instance().main_window()
    view = window.current_view() if window is not None else None
    if view is None:
        return _default
    cv = view.active_cellview()
    if cv is None or not cv.is_valid():
        return _default
    for runtime in _runtimes.values():
        if runtime.accepts(cv.technology):
            return runtime
    choices = " or ".join(rt.definition.technology for rt in _runtimes.values())
    raise ValueError(f"Unsupported Technology: {cv.technology}. Select {choices}.")


def run_command(name):
    try:
        runtime = current_runtime()
        context = runtime.active_context() if runtime else None
        if context is None:
            raise ValueError("Open a layout with a Workbench PDK.")
        if name == "extract":
            return runtime.extractor.run()
        handlers = {"trench": trench.run, "flatten": commands.flatten}
        return handlers[name](context, runtime.definition)
    except (ValueError, RuntimeError, OSError) as error:
        pya.MessageBox.warning("KLayout Photonic Workbench", str(error), pya.MessageBox.Ok)


def prepare_save(layout):
    """Also call this before Layout.write from Workbench-aware scripts."""
    libraries = [library for runtime in _runtimes.values()
                 for library in (runtime.pcell_library, runtime.router.library)]
    ports.synchronize_layout(layout, libraries)
    component_records.synchronize_layout(layout, libraries)


def install(default_definition):
    global _default
    if _default is None:
        _default = register_pdk(default_definition, accept_unassigned=True)
    save_hooks.install(prepare_save)
    for runtime in _runtimes.values():
        runtime.router.watcher.timer.start(500)


def stop():
    save_hooks.uninstall()
    for runtime in _runtimes.values():
        runtime.stop()
    # Registered libraries remain available to open layouts.
