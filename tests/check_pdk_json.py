# SPDX-License-Identifier: MPL-2.0
"""PDK manifests: validation and file-relative process/PCell resolution."""
import json
from dataclasses import replace
from photonic_workbench import BUNDLED_PDK_FILE
from photonic_workbench.pdk import load_pdk, load_pcells
from photonic_workbench import runtime
from pdk_fixture import write_technology
import pya


def check_pdk_json(output_dir):
    folder = output_dir / "pdk validation"
    folder.mkdir()
    (folder / "process.json").write_bytes(BUNDLED_PDK_FILE.with_name("process.json").read_bytes())
    (folder / "pcells.py").write_text("raise RuntimeError('test import failure')\n", encoding="utf-8")
    write_technology(folder, "PWB_Failing", dbu=0.002)
    valid = json.loads(BUNDLED_PDK_FILE.read_text(encoding="utf-8"))
    cases = [
        (dict(valid, schema_version=True), "schema_version"),
        (dict(valid, pcells=""), "pcells"),
        (dict(valid, process="missing.json"), "missing.json"),
        (dict(valid, process=3), "process"),
        (dict(valid, dbu_um=0), "dbu_um"),
        (dict(valid, technology="OldName"), "technology"),
        (dict(valid, unexpected=True), "unexpected"),
        ({key: value for key, value in valid.items() if key != "pcells"}, "pcells"),
    ]
    cases.extend([
        (dict(valid, schema_version=2), "schema_version"),
        (dict(valid, schema_version=3), "schema_version"),
        (dict(valid, pcells="missing.py"), "PCell Python file not found"),
        (dict(valid, pcells="process.json"), "PCell Python file not found"),
    ])
    for value in (None, [], {}, {"width_um": .5}, {"width_um": .5, "bend_radius_um": 5, "extra": 1}):
        cases.append((dict(valid, waveguide_defaults=value), "waveguide_defaults"))
    cases.append(({k: v for k, v in valid.items() if k != "waveguide_defaults"}, "waveguide_defaults"))
    for key in ("width_um", "bend_radius_um"):
        for value in (0, -1, True, "5", None, float('inf')):
            defaults = dict(valid["waveguide_defaults"], **{key: value})
            cases.append((dict(valid, waveguide_defaults=defaults), "Invalid"))
    manifest = folder / "pdk.json"
    for data, expected in cases:
        manifest.write_text(json.dumps(data), encoding="utf-8")
        try:
            load_pdk(manifest)
        except ValueError as exc:
            assert str(manifest) in str(exc) and expected in str(exc), str(exc)
        else:
            raise AssertionError("Invalid PDK manifest accepted")
    manifest.write_text(json.dumps(valid), encoding="utf-8")
    assert load_pdk(manifest).dbu_um == 0.002
    # Loading metadata must not execute Python; registration does execute the explicit entry.
    definition = load_pdk(manifest)
    definition = replace(definition,
        process=replace(definition.process, process_id="failing-pdk"))
    before = set(pya.Technology.technology_names()), set(pya.Library.library_names())
    try:
        runtime.register_pdk(definition)
    except RuntimeError as exc:
        assert "test import failure" in str(exc)
    else:
        raise AssertionError("Broken PCell file was not executed")
    assert before == (set(pya.Technology.technology_names()), set(pya.Library.library_names()))
    # Old PDK entry points must not silently bypass the new registration boundary.
    (folder / "pcells.py").write_text("def create_library(pdk, layers):\n    pass\n", encoding="utf-8")
    try:
        load_pcells(definition.pcell_file)
    except TypeError as exc:
        assert "register_pcells" in str(exc)
    else:
        raise AssertionError("Obsolete PDK entry accepted")
    # A failed import must not poison the cache; a corrected entry can be imported.
    (folder / "pcells.py").write_text("def register_pcells(layout, process, layers, defaults):\n    return 'corrected entry'\n", encoding="utf-8")
    assert load_pcells(definition.pcell_file).register_pcells(None, None, None, None) == "corrected entry"
    # Identical filenames and relative helper names in different folders must stay separate.
    modules = []
    for label in ("first", "second"):
        directory = folder / label
        directory.mkdir()
        (directory / "values.py").write_text("LABEL = " + repr(label) + "\n", encoding="utf-8")
        (directory / "pcells.py").write_text("from .values import LABEL\ndef register_pcells(layout, process, layers, defaults):\n    return LABEL\n", encoding="utf-8")
        module = load_pcells(directory / "pcells.py")
        assert module.register_pcells(None, None, None, None) == label
        assert load_pcells(directory / "pcells.py") is module
        modules.append(module)
    assert modules[0] is not modules[1]
    # Sharing a PCell file through a relative path requires no registration by a global ID.
    shared = dict(valid, pcells="first/../second/pcells.py")
    manifest.write_text(json.dumps(shared), encoding="utf-8")
    assert load_pcells(load_pdk(manifest).pcell_file) is modules[1]
    assert not list(folder.rglob("__init__.py"))
    return dict(status="passed", invalid_inputs_rejected=len(cases),
                isolated_local_imports=True, failed_import_recovery=True, shared_relative_reference=True)
