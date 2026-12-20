"""Delete stored files that nothing points at any more.

Trip documents (data/trip_documents/) and boarding pass images
(data/boarding_passes/) live on disk, their rows in the database. Deleting a
document removes its file, but rows also go away by cascade (a flight, a trip
merged into another, a user deleted by the admin), and those left their files
behind: personal papers nobody could open any more, kept forever. This sweep,
run at every start (the nightly backup restarts the app), deletes a file when
no row and no trash entry mentions it.

A file younger than an hour is left alone: an upload writes its file before its
row, and a sweep must never race one.
"""

import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_DIRS = ("trip_documents", "boarding_passes")
_MIN_AGE_SECONDS = 3600


def _referenced_names(conn) -> tuple[set[str], list[str]]:
    names: set[str] = set()
    for sql in (
        "SELECT file_path FROM trip_documents WHERE file_path IS NOT NULL",
        "SELECT image_path FROM boarding_passes WHERE image_path IS NOT NULL",
    ):
        names.update(Path(row[0]).name for row in conn.execute(sql))
    # The trash keeps snapshots that restore rows pointing at these files.
    payloads = [row[0] or "" for row in conn.execute("SELECT payload FROM trash")]
    return names, payloads


def sweep_orphan_files(min_age_seconds: int = _MIN_AGE_SECONDS) -> int:
    """Delete unreferenced files in the storage folders; returns how many."""
    from .config import settings
    from .database import db_conn

    base = Path(settings.DB_PATH).parent
    with db_conn() as conn:
        # One read transaction, so both queries see the same snapshot: a trash
        # restore committing between them would otherwise move a file's
        # reference from the trash to a row unseen by either, and the file
        # would be deleted under the row that just came back.
        conn.execute("BEGIN")
        try:
            names, payloads = _referenced_names(conn)
        finally:
            conn.execute("ROLLBACK")

    now = time.time()
    removed = 0
    for folder in _DIRS:
        directory = base / folder
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            if not path.is_file() or path.name in names:
                continue
            if any(path.name in payload for payload in payloads):
                continue
            try:
                if now - path.stat().st_mtime < min_age_seconds:
                    continue
                path.unlink()
                removed += 1
            except OSError as e:
                logger.warning("Could not delete orphan file %s: %s", path, e)
    if removed:
        logger.info("Deleted %d stored file(s) no row or trash entry referenced", removed)
    return removed
