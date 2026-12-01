# SPDX-License-Identifier: MPL-2.0
"""Explicit layout-editing commands; no work is performed at import time."""
import pya

from .process_operations import cleanup_cell


def flatten(context, pdk):
    mw, lv = context["main_window"], context["layout_view"]
    layout, top = context["layout"], context["top_cell"]
    result = pya.QMessageBox.warning(
        mw, "Flatten Instances", "全インスタンスをフラット化します。実行しますか？",
        pya.QMessageBox.Yes | pya.QMessageBox.No,
    )
    if result == pya.QMessageBox.Yes:
        lv.transaction("Flatten Instances")
        try:
            top.flatten(True)
            cleanup_cell(top, layout, pdk.process, "helpers")
        finally:
            lv.commit()
