# SPDX-License-Identifier: MPL-2.0
"""Invalid user-edited definitions must fail before registration."""
from copy import deepcopy
import json
from pathlib import Path

from photonic_workbench import BUNDLED_PDK_FILE
from photonic_workbench.process_loader import load_process

PROCESS_FILE = BUNDLED_PDK_FILE.with_name("process.json")


def check_process_json(output_dir):
    original = json.loads(PROCESS_FILE.read_text(encoding="utf-8"))
    cases = []
    def add(name, edit, expected):
        data = deepcopy(original)
        edit(data)
        cases.append((name, json.dumps(data), expected))
    add("future_schema", lambda d: d.update(schema_version=99), "schema_version")
    add("old_schema", lambda d: d.update(schema_version=2), "schema_version")
    add("boolean_schema", lambda d: d.update(schema_version=True), "schema_version")
    add("missing_layers", lambda d: d.pop("layers"), "layers")
    add("empty_layers", lambda d: d.update(layers={}), "layers")
    add("wrong_layers", lambda d: d.update(layers=[]), "layers")
    for removed_type in ("mask", "generic", "metal", "resistor"):
        add("removed_" + removed_type, lambda d, kind=removed_type: d["layers"]["RES"].update(type=kind), "Unknown layer type")
    add("unknown_type", lambda d: d["layers"]["WG0"].update(type="unknown"), "Unknown layer type")
    add("missing_type", lambda d: d["layers"]["WG0"].pop("type"), "type")
    add("boolean_number", lambda d: d["layers"]["WG0"].update(layer=True), "Layer number")
    add("negative_number", lambda d: d["layers"]["WG0"].update(layer=-1), "Layer number")
    add("large_number", lambda d: d["layers"]["WG0"].update(layer=65536), "Layer number")
    add("fractional_number", lambda d: d["layers"]["WG0"].update(layer=0.5), "Layer number")
    add("duplicate_number", lambda d: d["layers"]["WG1"].update(layer=0), "Duplicate layer number")
    add("reserved_number", lambda d: d["layers"]["WG0"].update(layer=100), "reserved")
    add("empty_id", lambda d: d.update(id=""), "id")
    add("datatype_override", lambda d: d["layers"]["WG0"].update(datatype=7), "datatype")
    for field in ("routing", "annotations", "cleanup", "mask_steps", "defaults", "technology", "recipe_family"):
        add("obsolete_" + field, lambda d, field=field: d.update({field: {}}), field)
    cases.append(("duplicate_key", '{"schema_version":3,"schema_version":3}', "Duplicate"))
    cases.append(("malformed_json", '{"schema_version":', "Expecting"))
    cases.append(("wrong_root", "[]", "object"))
    for name, contents, expected in cases:
        path = output_dir / ("invalid-" + name + ".json")
        path.write_text(contents, encoding="utf-8")
        try:
            load_process(path)
        except ValueError as exc:
            assert str(path) in str(exc) and expected in str(exc), str(exc)
        else:
            raise AssertionError("Invalid definition accepted: " + name)
    return {"status": "passed", "invalid_inputs_rejected": len(cases)}
