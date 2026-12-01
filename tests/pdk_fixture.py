# SPDX-License-Identifier: MPL-2.0
"""Build actual KLayout Technology fixtures alongside PDK data."""
from pathlib import Path
import xml.etree.ElementTree as ET
from photonic_workbench import BUNDLED_PDK_FILE


def write_technology(folder, name, dbu=0.001, styled=True):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    tree = ET.parse(BUNDLED_PDK_FILE.with_name("tech.lyt"))
    tree.find("name").text = name
    tree.find("dbu").text = str(dbu)
    if styled:
        style_name = tree.findtext("layer-properties_file")
        (folder / style_name).write_bytes(BUNDLED_PDK_FILE.with_name(style_name).read_bytes())
    else:
        tree.find("layer-properties_file").text = ""
    path = folder / "tech.lyt"
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return path
