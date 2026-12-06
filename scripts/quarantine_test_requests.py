"""Inventory missing owners first. Apply only the exact reviewed set to a test database."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from opportunity_backup_validation import hashed, validate_test_quarantine


def inventory(db):
    return {key: json.loads(value) for key, value in db.execute("""
        SELECT id,payload FROM documents AS r WHERE namespace='market_opportunity_requests'
        AND NOT EXISTS (SELECT 1 FROM documents AS o WHERE o.namespace='market_opportunities'
                        AND o.id=json_extract(r.payload,'$.opportunity_id')) ORDER BY id""")}


def run(path, approval=None):
    uri = Path(path).resolve().as_uri() + ("?mode=rw" if approval else "?mode=ro")
    db = sqlite3.connect(uri, uri=True)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE" if approval else "BEGIN")
            rows = inventory(db)
            digest = hashed(rows)
            info = dict(requests=len(rows), owners=len({r["opportunity_id"] for r in rows.values()}),
                        fingerprint=digest, applied=False)
            if not approval:
                return info
            if not rows or digest != approval:
                raise ValueError("Inventory changed or empty")
            manifest = dict(reason="missing_test_owner", entries={k: hashed(v) for k, v in rows.items()})
            index = ("test_quarantine_manifest", "opportunity_requests_v1")
            target = "test_unresolved_opportunity_requests"
            validate_test_quarantine({index: manifest, **{(target, k): v for k, v in rows.items()}})
            stamp = datetime.now(timezone.utc).isoformat()
            db.execute("INSERT INTO documents VALUES(?,?,1,?,?,?)", (*index, json.dumps(manifest), stamp, stamp))
            db.executemany("UPDATE documents SET namespace=? WHERE namespace='market_opportunity_requests' AND id=?",
                           [(target, key) for key in rows])
            return dict(info, applied=True)
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("--apply-test-inventory")
    args = parser.parse_args()
    print(json.dumps(run(args.database, args.apply_test_inventory)))
