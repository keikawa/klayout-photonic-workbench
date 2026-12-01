# SPDX-License-Identifier: MPL-2.0
"""KLayout technology settings and process-derived layer display sources."""
from pathlib import Path
from .layer_conventions import SYSTEM_LAYERS
import math
import re
import xml.etree.ElementTree as ET
import pya


def load_technology(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError("Technology file not found: " + str(path))
    tech = pya.Technology()
    tech.load(str(path))
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", tech.name):
        raise ValueError("Invalid Technology name in " + str(path))
    if not math.isfinite(tech.dbu) or tech.dbu <= 0:
        raise ValueError("Technology dbu must be finite and positive: " + str(path))
    return tech


def layer_display_xml(process, style_file):
    """Keep .lyp appearance; resolve symbolic sources from the process convention."""
    root = ET.parse(style_file).getroot() if style_file else ET.Element("layer-properties")
    if root.tag != "layer-properties":
        raise ValueError("Expected a single layer-properties list: " + str(style_file))
    layers = process.layer_map
    used = set()
    for node in root.iter():
        if node.tag not in ("properties", "group-members") or node.find("group-members") is not None:
            continue
        source = node.find("source")
        role = source.text.strip() if source is not None and source.text else ""
        if role not in layers:
            raise ValueError("Unknown layer display source %r in %s" % (role, style_file))
        source.text = "%d/%d" % layers[role]
        used.add(role)
    # New process layers are usable without first defining their appearance.
    for role, pair in layers.items():
        if role not in used:
            node = ET.SubElement(root, "properties")
            name, purpose = role.rsplit(".", 1)
            label = name if purpose == "core" else purpose.upper() if role in SYSTEM_LAYERS else name + "_" + purpose.upper()
            ET.SubElement(node, "name").text = label
            ET.SubElement(node, "source").text = "%d/%d" % pair
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def prepare_technology(definition):
    """Resolve display sources into the writable profile, leaving the PDK unchanged."""
    tech = definition._technology.dup()
    xml = layer_display_xml(definition.process, tech.eff_layer_properties_file())
    folder = Path(pya.Application.instance().application_data_path()) / "photonic_workbench" / "layers"
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / (tech.name + ".lyp")
    if not output.exists() or output.read_bytes() != xml:
        output.write_bytes(xml)
    tech.layer_properties_file = str(output)
    return tech
