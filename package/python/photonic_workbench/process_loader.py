# SPDX-License-Identifier: MPL-2.0
"""Read and validate data-only process definitions. No code imports from JSON."""
import json
from pathlib import Path

from .process import ProcessDefinition
from .layer_conventions import ProcessLayer


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("Non-finite JSON number: " + value)


def _object(value, location, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError(location + " must be an object")
    missing = set(required) - set(value)
    unknown = set(value) - set(required) - set(optional)
    if missing:
        raise ValueError(location + ": missing " + ", ".join(sorted(missing)))
    if unknown:
        raise ValueError(location + ": unknown " + ", ".join(sorted(unknown)))
    return value


def _string(value, location):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(location + " must be a non-empty string")
    return value


def _definition(data):
    _object(data, "process", ("schema_version", "id", "version", "layers"))
    if type(data["schema_version"]) is not int or data["schema_version"] != 3:
        raise ValueError("Unsupported schema_version; expected 3")
    _string(data["id"], "id")
    _string(data["version"], "version")
    if not isinstance(data["layers"], dict) or not data["layers"]:
        raise ValueError("layers must be a non-empty object")
    layers = []
    for name, spec in data["layers"].items():
        _object(spec, "layers." + name, ("type", "layer"))
        _string(spec["type"], "type")
        layers.append(ProcessLayer(name, spec["type"], spec["layer"]))
    return ProcessDefinition(data["id"], data["version"], tuple(layers))


def load_process(path):
    """Load a UTF-8 JSON file and return an immutable, validated definition."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"),
                          object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant)
        return _definition(data)
    except (ValueError, TypeError, OverflowError, OSError) as exc:
        raise ValueError("Invalid process definition %s: %s" % (path, exc)) from exc
