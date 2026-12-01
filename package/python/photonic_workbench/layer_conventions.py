# SPDX-License-Identifier: MPL-2.0
"""Workbench layer types and datatypes. These are conventions, not PDK settings."""
from dataclasses import dataclass
from types import MappingProxyType

_BASE = dict(core=0, port=1, path=2, etch=3, noetch=4)
DATATYPES = MappingProxyType({
    "waveguide": MappingProxyType(dict(_BASE, slab=6)),
    "general": MappingProxyType(dict(core=0)),
})
SYSTEM_LAYERS = MappingProxyType({
    "system.text": (100, 9), "system.floor": (101, 9),
    "system.nodmy": (102, 9), "system.prohibit": (103, 9),
    "system.comprec": (104, 9), "system.warning": (998, 9), "system.error": (999, 9),
})


@dataclass(frozen=True)
class ProcessLayer:
    name: str
    kind: str
    number: int

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name or "." in self.name:
            raise ValueError("Layer name must be non-empty and contain no dots")
        if self.kind not in DATATYPES:
            raise ValueError("Unknown layer type: " + str(self.kind))
        if type(self.number) is not int or not 0 <= self.number <= 65535:
            raise ValueError("Layer number must be an integer in 0..65535")
        if self.number in {pair[0] for pair in SYSTEM_LAYERS.values()}:
            raise ValueError("Layer number reserved by Workbench: " + str(self.number))

    def pair(self, purpose):
        return (self.number, DATATYPES[self.kind][purpose])
