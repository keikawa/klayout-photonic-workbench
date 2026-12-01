# SPDX-License-Identifier: MPL-2.0
"""Verify automatic startup from the configuration saved by the integration run."""
import json
from pathlib import Path
import sys
import pya

assert 'photonic_workbench' in sys.modules, 'Workbench startup macro did not run'
pwb = sys.modules['photonic_workbench']
app = pya.Application.instance()
assert app.main_window().menu().is_valid(pwb.MENU_PATH), 'Workbench initialization failed'
for name in ('route', 'measure', 'check', 'extract'):
    assert app.main_window().menu().is_valid('@toolbar.photonic_workbench_' + name), name
assert {'GeneralPhotonics_PCells', 'GeneralPhotonics_Routing'} <= set(pya.Library.library_names())
assert pwb._routing_toolbar.route_mode(pwb.runtime.current_runtime()) == 'shortest'
pwb._routing_toolbar.refresh()
assert pwb._routing_toolbar.mode_selector.currentText == 'Shortest'
layout = pya.Layout()
cell = layout.create_cell('WG_Straight', 'GeneralPhotonics_PCells', {'length': 20.})
assert cell is not None and not cell.bbox().empty()
Path(report_path).with_name('restart.json').write_text(
    json.dumps(dict(status='passed', klayout_version=app.version())), encoding='utf-8')
