# SPDX-License-Identifier: MPL-2.0
"""Application registration of a process and its component implementation."""
from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import math
import importlib.util
import sys
import json
from .process import ProcessDefinition
from .technology import load_technology
from .process_loader import load_process, _object, _string, _unique_object, _reject_constant


@dataclass(frozen=True)
class WaveguideDefaults:
    """Initial PCell/routing dimensions in micrometres, not fabrication limits."""
    width_um: float
    bend_radius_um: float

    def __post_init__(self):
        for name in ("width_um", "bend_radius_um"):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("waveguide_defaults." + name + " must be a finite positive number")


@dataclass(frozen=True)
class PdkDefinition:
    process: ProcessDefinition
    pcell_file: Path
    technology_file: Path
    waveguide_defaults: WaveguideDefaults
    _technology: object = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        if not isinstance(self.process, ProcessDefinition):
            raise TypeError("PDK requires a ProcessDefinition")
        if not isinstance(self.waveguide_defaults, WaveguideDefaults):
            raise TypeError("PDK requires WaveguideDefaults")
        object.__setattr__(self, "pcell_file", Path(self.pcell_file).resolve())
        object.__setattr__(self, "technology_file", Path(self.technology_file).resolve())
        object.__setattr__(self, "_technology", load_technology(self.technology_file))

    @property
    def technology(self):
        return self._technology.name

    @property
    def dbu_um(self):
        return self._technology.dbu

    @property
    def key(self):
        return self.process.key

    @property
    def component_library(self):
        return self.technology + "_PCells"

    @property
    def routing_library(self):
        return self.technology + "_Routing"

    def setting_key(self, name):
        return "photonic_workbench." + self.technology + "." + name


def load_pdk(path):
    """Read PDK data and resolve its process/PCell paths without executing PCell code."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"),
                          object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        _object(data, "pdk", ("schema_version", "process", "pcells", "waveguide_defaults"), ())
        if type(data["schema_version"]) is not int or data["schema_version"] != 4:
            raise ValueError("Unsupported PDK schema_version; expected 4")
        for field in ("process", "pcells"):
            _string(data[field], field)
        defaults = data["waveguide_defaults"]
        _object(defaults, "waveguide_defaults", ("width_um", "bend_radius_um"))
        defaults = WaveguideDefaults(**defaults)
        process = load_process(path.parent / data["process"])
        pcells = (path.parent / data["pcells"]).resolve()
        if pcells.suffix != ".py" or not pcells.is_file():
            raise ValueError("PCell Python file not found: " + str(pcells))
        return PdkDefinition(process, pcells, path.with_name("tech.lyt"), defaults)
    except (ValueError, TypeError, OverflowError, OSError, RuntimeError) as exc:
        raise ValueError("Invalid PDK definition %s: %s" % (path, exc)) from exc


def load_pcells(path):
    """Import a PCell entry file in a path-isolated module, without a PDK __init__.py.

    Relative imports in that file resolve within its own directory. A loaded
    entry is reused until application restart, just like ordinary Python imports.
    """
    path = Path(path).resolve()
    if path.suffix != ".py" or not path.is_file():
        raise ValueError("PCell Python file not found: " + str(path))
    name = "_pwb_pcells_" + hashlib.sha256(str(path).encode("utf-8")).hexdigest()
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[str(path.parent)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
        if not callable(getattr(module, "register_pcells", None)):
            raise TypeError("PCell module requires register_pcells: " + str(path))
    except BaseException:
        for key in tuple(sys.modules):
            if key == name or key.startswith(name + "."):
                del sys.modules[key]
        raise
    return module
