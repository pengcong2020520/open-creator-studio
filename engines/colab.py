"""Generate one execution cell so failures in any stage enter the cleanup path."""
from __future__ import annotations

import ast
from textwrap import indent


def protected_run(stages: list[str], *, auto_unassign: bool = True) -> str:
    pipeline = indent("\n\n".join(stage.strip("\n") for stage in stages), "    ")
    source = f"""import os
import sys

AUTO_UNASSIGN_AFTER_DONE = {auto_unassign!r}

def run_pipeline():
{pipeline}

try:
    run_pipeline()
finally:
    original_error = sys.exc_info()[1]
    cleanup_errors = []
    try:
        os.sync()
    except BaseException as exc:
        cleanup_errors.append(("sync", str(exc)))
    try:
        from google.colab import drive
        drive.flush_and_unmount()
    except BaseException as exc:
        cleanup_errors.append(("unmount Drive", str(exc)))
    if AUTO_UNASSIGN_AFTER_DONE:
        try:
            from google.colab import runtime
            runtime.unassign()
        except BaseException as exc:
            cleanup_errors.append(("disconnect runtime", str(exc)))
    if cleanup_errors:
        print("Check Drive and manually disconnect the runtime if necessary", cleanup_errors)
        if original_error is None:
            raise RuntimeError(f"Colab cleanup incomplete: {{cleanup_errors}}")
"""
    ast.parse(source)
    return source
