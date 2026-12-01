# SPDX-License-Identifier: MPL-2.0
"""Process identity and declared fabrication layers; no UI or library settings."""
from dataclasses import dataclass
from types import MappingProxyType
from .layer_conventions import ProcessLayer, DATATYPES, SYSTEM_LAYERS


@dataclass(frozen=True)
class ProcessDefinition:
    process_id: str
    version: str
    layers: tuple

    def __post_init__(self):
        for value in (self.process_id, self.version):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Process id and version must be non-empty strings")
        layers = tuple(self.layers)
        if not layers or any(not isinstance(layer, ProcessLayer) for layer in layers):
            raise ValueError("Process must declare layers")
        if len({layer.name for layer in layers}) != len(layers):
            raise ValueError("Duplicate layer name")
        if len({layer.number for layer in layers}) != len(layers):
            raise ValueError("Duplicate layer number")
        object.__setattr__(self, "layers", layers)

    @property
    def key(self):
        return (self.process_id, self.version)

    @property
    def waveguides(self):
        return tuple(layer for layer in self.layers if layer.kind == "waveguide")

    @property
    def layer_map(self):
        """Resolve Workbench purposes; this derived map is never user configuration."""
        result = dict(SYSTEM_LAYERS)
        for layer in self.layers:
            result.update({layer.name + "." + role: layer.pair(role) for role in DATATYPES[layer.kind]})
        return MappingProxyType(result)
