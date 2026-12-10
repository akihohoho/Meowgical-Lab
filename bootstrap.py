import base64
import gzip
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from sim import analyse


db = Path(os.environ["LAB_DB_PATH"])
if not os.path.ismount(db.parent):
    raise SystemExit(f"Persistent volume is missing at {db.parent}")

if not db.exists():
    seed = os.environ.get("LAB_DB_SEED")
    if not seed:
        raise SystemExit("Original database is required for the first boot")

    with TemporaryDirectory(dir=db.parent) as tmp:
        pending = Path(tmp) / db.name
        pending.write_bytes(gzip.decompress(base64.b64decode(seed, validate=True)))
        with sqlite3.connect(f"{pending.as_uri()}?mode=ro") as conn:
            if conn.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise SystemExit("Original SQLite database failed integrity check")
            count = conn.execute("SELECT count(*) FROM tests").fetchone()[0]
            level, source = conn.execute(
                "SELECT level, source FROM tests WHERE source IS NOT NULL ORDER BY id LIMIT 1"
            ).fetchone()
        fixture = Path(tmp) / "level.json"
        fixture.write_text(source, encoding="utf-8")
        result = analyse(str(fixture), runs=1, cap=60000, seconds=15)
        if result["levelNumber"] != level or result["solvable"] != "SOLVABLE":
            raise SystemExit("Original simulator did not solve the migration test level")
        try:
            os.link(pending, db)
        except FileExistsError:
            pass
        else:
            print(f"Imported {count} original test records and verified the bot on L{level}.", flush=True)

with sqlite3.connect(f"{db.as_uri()}?mode=ro") as conn:
    count = conn.execute("SELECT count(*) FROM tests").fetchone()[0]
print(f"Persistent SQLite database ready with {count} test records.", flush=True)
