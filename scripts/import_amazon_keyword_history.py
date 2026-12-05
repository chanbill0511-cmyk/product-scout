"""Import the owner's locally verified Search Terms observations without raw copies."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.amazon_keyword_monitor import MONITOR_SCOPES, STRUCTURED_WEEKS, WEEKLY_BYTES, tag_report
from app.services.amazon_report_inbox import REPORTS, ReportInbox, digest, latest_ready_week, now
from app.services.amazon_report_parser import normalized


def read_verified(path):
    if path.stat().st_size > WEEKLY_BYTES:
        raise ValueError("验证快照超出导入大小")
    contents = path.read_bytes()
    value = json.loads(contents)
    if (value.get("source") != "seller_central_scoped_verification" or value.get("kind") != "search_terms"
            or value.get("filter_verified") is not True):
        raise ValueError("文件需要来自筛选周报验证")
    start = date.fromisoformat(value["period_start"])
    end = date.fromisoformat(value["period_end"])
    latest = date.fromisoformat(latest_ready_week()[1])
    if end.weekday() != 5 or end - start != timedelta(days=6) or not latest - timedelta(weeks=STRUCTURED_WEEKS) <= end <= latest:
        raise ValueError("验证快照的周次超出归档范围")
    raw_rows, valid_rows, matched = (value[key] for key in ("rows", "valid_rows", "matched_rows"))
    facts = value["facts"]
    phrases = value["phrases"]
    if (not 0 < value["size"] <= WEEKLY_BYTES or not 0 < len(facts) <= matched <= valid_rows <= raw_rows
            or not all(isinstance(word, str) and normalized(word) == word and word for word in phrases) or not phrases
            or matched / valid_rows < .9):
        raise ValueError("验证快照缺少有效筛选证据")
    for fact in facts:
        rank, row, term = fact["frequency_rank"], fact["row"], fact["keyword"]
        if (not isinstance(rank, int) or not rank > 0 or not isinstance(row, int) or row < 1 or not 1 <= len(term) <= 300
                or not any(word in normalized(term) for word in phrases)):
            raise ValueError("验证快照含无效搜索词")
        for product in fact["products"]:
            if not re.fullmatch(r"[A-Z0-9]{10}", product["asin"]):
                raise ValueError("验证快照含无效商品")
    return value, hashlib.sha256(contents).hexdigest()


def run(inbox, owner, verified):
    anchors = inbox.anchors(owner)
    stamp = now().isoformat()
    tagged = imported = 0
    with inbox.db.write() as tx:
        reports = tx.list_fields(REPORTS, ("$.categories",), where={"$.owner": owner}, limit=1024)
        for report_id, categories in reports:
            if categories is None:
                row = tx.get(REPORTS, report_id)
                tx.replace(REPORTS, row.id, tag_report(row.payload, anchors), expected_revision=row.revision,
                           updated_at=row.updated_at)
                tagged += 1
        for value, checksum in verified:
            identity = digest(owner, "verified-history", checksum)[:32]
            if tx.get(REPORTS, identity):
                continue
            record = tag_report(value, anchors)
            record.update(owner=owner, marketplace="US", report_id=identity, snapshot_sha256=checksum,
                          display_name=f"Search Terms · {value['period_end']} · 实测快照",
                          original_state="structured_only", retained=len(value["facts"]), imported_at=stamp)
            tx.insert(REPORTS, identity, record, created_at=stamp)
            imported += 1
    return tagged, imported


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auth-db", type=Path, required=True)
    parser.add_argument("--scope", choices=MONITOR_SCOPES)
    parser.add_argument("snapshots", type=Path, nargs="*")
    args = parser.parse_args()
    verified = [read_verified(path) for path in args.snapshots]
    with sqlite3.connect(args.auth_db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        (owner,) = [str(row[0]) for row in conn.execute("SELECT id FROM users WHERE is_owner=1 AND is_active=1")]
    inbox = ReportInbox()
    tagged, imported = run(inbox, owner, verified)
    if args.scope:
        settings = inbox.public_settings(owner)
        inbox.configure(owner, {**settings, "monitor_scope": args.scope, "api_weekly": False})
    print(json.dumps({"tagged_existing":tagged, "imported_history":imported, "monitor_scope":args.scope}))


if __name__ == "__main__":
    main()
