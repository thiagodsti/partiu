"""Tests for backend.storage_sweep: files left behind by deleted rows."""

import os
import sqlite3
import time
from pathlib import Path


def _old(path: Path) -> Path:
    past = time.time() - 7200
    os.utime(path, (past, past))
    return path


def _dirs(test_db: str) -> tuple[Path, Path]:
    base = Path(test_db).parent
    docs, bps = base / "trip_documents", base / "boarding_passes"
    docs.mkdir(exist_ok=True)
    bps.mkdir(exist_ok=True)
    return docs, bps


def _seed_rows(test_db: str, doc_name: str, bp_name: str) -> None:
    conn = sqlite3.connect(test_db)
    conn.execute("PRAGMA foreign_keys=OFF")
    conn.execute(
        "INSERT INTO trip_documents (id, trip_id, filename, file_path, mime_type, file_size)"
        " VALUES ('d1', 't1', 'a.pdf', ?, 'application/pdf', 1)",
        (f"data/trip_documents/{doc_name}",),
    )
    conn.execute(
        "INSERT INTO boarding_passes (id, flight_id, image_path, created_at)"
        " VALUES ('b1', 'f1', ?, '2026-01-01')",
        (f"data/boarding_passes/{bp_name}",),
    )
    conn.commit()
    conn.close()


class TestStorageSweep:
    """Files no row or trash entry references are deleted, nothing else."""

    def test_deletes_only_unreferenced_old_files(self, test_db):
        from backend.storage_sweep import sweep_orphan_files

        docs, bps = _dirs(test_db)
        kept_doc = docs / "kept.pdf"
        kept_doc.write_bytes(b"x")
        _old(kept_doc)
        kept_bp = bps / "kept.png"
        kept_bp.write_bytes(b"x")
        _old(kept_bp)
        orphan_doc = docs / "orphan.pdf"
        orphan_doc.write_bytes(b"x")
        _old(orphan_doc)
        orphan_bp = bps / "orphan.png"
        orphan_bp.write_bytes(b"x")
        _old(orphan_bp)
        fresh = docs / "uploading.pdf"
        fresh.write_bytes(b"x")  # written a moment ago: its row may not exist yet
        _seed_rows(test_db, "kept.pdf", "kept.png")

        assert sweep_orphan_files() == 2
        assert kept_doc.exists() and kept_bp.exists() and fresh.exists()
        assert not orphan_doc.exists() and not orphan_bp.exists()

    def test_keeps_files_a_trash_entry_can_restore(self, test_db):
        from backend.storage_sweep import sweep_orphan_files

        docs, _ = _dirs(test_db)
        trashed = docs / "in-trash.pdf"
        trashed.write_bytes(b"x")
        _old(trashed)
        conn = sqlite3.connect(test_db)
        conn.execute(
            "INSERT INTO trash (user_id, kind, entity_id, label, summary, payload, deleted_at)"
            " VALUES (1, 'trip', 't1', 'Trip', '', ?, '2026-01-01')",
            ('{"trip_documents": [{"file_path": "data/trip_documents/in-trash.pdf"}]}',),
        )
        conn.commit()
        conn.close()

        assert sweep_orphan_files() == 0
        assert trashed.exists()

    def test_no_folders_is_fine(self, test_db):
        from backend.storage_sweep import sweep_orphan_files

        assert sweep_orphan_files() == 0
