"""Path identity checks shared by CLI preflights."""
from pathlib import Path
from typing import Iterable


def protect_inputs(outputs: Iterable[Path], inputs: Iterable[Path], *, readonly_dirs=()) -> None:
    """Reject output aliases, including hard links, before creating any files."""
    protected = [p.resolve() for p in inputs if p is not None]
    roots = [p.resolve() for p in readonly_dirs if p is not None]
    for output in outputs:
        resolved = output.resolve()
        if output.is_symlink() or any(resolved.is_relative_to(p) for p in roots):
            raise ValueError(f"Read-only or linked output: {output.name}")
        if any(resolved == p or (resolved.exists() and p.exists() and resolved.samefile(p))
               for p in protected):
            raise ValueError(f"Output must not overwrite an input or another output: {output.name}")
        protected.append(resolved)
