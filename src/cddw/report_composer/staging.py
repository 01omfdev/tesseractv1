"""T5 — stage an outbound artefact, PII-scan it, then move it into place.

The temporary file keeps the target's suffix so the scanner reads it as the
format it will become, and it lives in the target directory so ``os.replace``
is one rename on the same filesystem. The scanner runs with no allowlist unless
the caller passes one; a finding deletes the temporary file and raises
``PiiBlocked`` before the caller's path exists.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from ..governance.pii import assert_clean


@contextmanager
def staged_export(out: Path, *, allow: tuple[str, ...] = ()) -> Iterator[Path]:
    """Yield a temporary path; scan and move it into ``out`` only on success."""
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.stem}.{uuid4().hex}.tmp{target.suffix}")
    try:
        yield temporary
        assert_clean(temporary, allow=allow)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)

# Staging area with diff tracking
STAGING_SHOW_DIFF = True
