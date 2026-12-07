"""Create a NEW local workspace from a verified restore. Never upgrade a test DB in place."""
from pathlib import Path
import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from uuid import uuid4

from workspace_backup import verify_workspace_identity, digest, RESTORE_MANIFEST, _safe_path


def readonly(path):
    return sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)


def catalogs(data):
    from app.services.amazon_official_normalizer import content_hash
    from app.services.market_opportunity_service import opportunity_research_scope, scoped_catalog
    scope = opportunity_research_scope(data)
    for row in data["research_results"]:
        if (row.get("operation") != "catalog_search" or row.get("scope") != scope
                or row.get("schema") != "amazon_market_research.v1"):
            continue
        valid = {}
        for key, part in row["components"].items():
            if key != "catalog_search" and not key.startswith("catalog_search_page_"):
                continue
            obs = part.get("last_success") or {}
            if (part.get("marketplace") == "US" and part.get("status") == "available"
                    and obs.get("source_type") == "OBSERVED" and obs.get("observed_at")
                    and obs.get("source_evidence_id") and obs.get("payload")
                    and content_hash(obs["payload"]) == obs.get("payload_hash")):
                valid[key] = part
        if "catalog_search" not in valid:
            continue
        snapshot = scoped_catalog({**row,"components":valid}, scope)
        snapshot["reference_asins"] = [r["asin"] for r in snapshot["references"]]
        snapshot["result_count"] = len(snapshot["references"])
        snapshot["is_demand_evidence"] = False
        if snapshot["references"]:
            yield snapshot


def checked_report_hashes(root, rows):
    from app.services.amazon_report_archive import open_report, original_path, CHUNK
    checked = set()
    for _, doc in rows:
        checksum = doc.get("sha256")
        if not checksum or checksum in checked or doc.get("encrypted_original") != checksum + ".gcm":
            continue
        path = original_path(root/"backend/data/import_archives/amazon-keyword-reports", checksum)
        if not path.is_file() or path.is_symlink():
            continue
        digest = hashlib.sha256()
        with open_report(path) as stream:
            while block := stream.read(CHUNK):
                digest.update(block)
        if digest.hexdigest() != checksum:
            raise ValueError("Report checksum mismatch")
        checked.add(checksum)
    return checked


def provision(source, dest):
    source = source.resolve(strict=True)
    dest = dest.absolute()
    receipt = json.loads((source/".productscout-restore.json").read_text())
    if (receipt.get("format") != "productscout-workspace-restore-v1" or dest.exists()
            or dest.is_symlink() or source in dest.parents or (source/"backend/data/workspace.binding").exists()):
        raise ValueError("Require a separate verified test restore and unused destination")
    manifest = source/RESTORE_MANIFEST
    if manifest.is_symlink() or digest(manifest) != receipt["backup_manifest_sha256"]:
        raise ValueError("Restore manifest changed")
    for entry in json.loads(manifest.read_text())["files"]:
        if digest(_safe_path(source, entry["path"])) != entry["sha256"]:
            raise ValueError("Restored input changed")
    verify_workspace_identity(source)
    with readonly(source/"backend/product_scout.db") as conn:
        conn.row_factory = sqlite3.Row
        owners = conn.execute("SELECT * FROM users WHERE is_owner=1 AND is_active=1").fetchall()
        if len(owners) != 1:
            raise ValueError("Expected a single active owner")
        owner = dict(owners[0])
    with readonly(source/"backend/data/selection.sqlite3") as conn:
        def rows(ns):
            return [(key,json.loads(raw)) for key, raw in conn.execute(
                "SELECT id,payload FROM documents WHERE namespace=? AND json_type(payload,'$._trashed_at') IS NULL",(ns,))]
        reports = rows("amazon_keyword_report_snapshots")
        opportunities = rows("market_opportunities")
    # Use only the restored key to authenticate old archives. New workspace gets a fresh JWT.
    os.environ.update(JWT_SECRET_PATH=str(source/"backend/data/private/jwt_secret"),
        DATABASE_URL="sqlite+aiosqlite:///"+str(dest/"backend/product_scout.db"),
        SELECTION_DB_PATH=str(dest/"backend/data/selection.sqlite3"),
        CREDENTIAL_STORE_PATH=str(dest/"backend/data/private/api_keys.json"),
        PRODUCTSCOUT_NEW_WORKSPACE="production", PRODUCTSCOUT_EXPECTED_WORKSPACE="production")
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
    from app.config import settings
    from app.core.database import init_db
    from app.core.selection_db import SelectionDB
    from app.services.market_opportunity_service import MarketOpportunityStore, opportunity_research_scope, _hash
    checked = checked_report_hashes(source, reports)
    dest.mkdir(mode=0o700)
    (dest/"data").mkdir()
    (dest/"backend/data/private").mkdir(parents=True)
    (dest/"backend/.env").touch(mode=0o600)
    settings.JWT_SECRET = None
    settings.JWT_SECRET_PATH = str(dest/"backend/data/private/jwt_secret")
    asyncio.run(init_db())
    verify_workspace_identity(dest)
    with sqlite3.connect(dest/"backend/product_scout.db") as conn:
        keys = ("id","email","password_hash","display_name","plan","is_active","created_at","updated_at","is_owner","token_version")
        conn.execute(f"INSERT INTO users ({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",[owner[k] for k in keys])
    credentials = source/"backend/data/private/api_keys.json"
    if credentials.is_file() and not credentials.is_symlink():
        shutil.copyfile(credentials, settings.CREDENTIAL_STORE_PATH)
    now = datetime.now(timezone.utc).isoformat()
    log = dict(created_at=now, source_manifest=receipt["backup_manifest_sha256"], reports=[], opportunities={}, held=[])
    with SelectionDB().write() as tx:
        for key, doc in reports:
            if (doc.get("owner") != owner["id"] or doc.get("marketplace") != "US"
                    or doc.get("sha256") not in checked or doc.get("source") not in {"downloads","browser_poe","browser_weekly"}):
                continue
            # Original bytes remain in the test archive. Do not copy its encryption key.
            doc.update(original_state="structured_only", encrypted_original=None, original_expires_at=None)
            tx.insert("amazon_keyword_report_snapshots", key, doc, created_at=now)
            log["reports"].append(key)
        for key, old in opportunities:
            snapshots = list(catalogs(old)) if old.get("marketplace")=="US" and old.get("status")!="archived" else []
            if not snapshots:
                log["held"].append(key)
                continue
            fresh = {k:old[k] for k in ("schema","marketplace","keyword","category","opportunity_id","scope_version")}
            fresh.update(user_scenario="",budget_usd=None,target_price_min=None,target_price_max=None,fulfillment="UNKNOWN",
                status="watch", references=[],concepts=[],sourcing_matches=[],demand_evidence=[],research_results=snapshots,conversions=[])
            scope = opportunity_research_scope(fresh)
            selected = {r["asin"] for r in old["references"] if r["scope"]==scope and r.get("role")!="excluded"}
            for snap in reversed(snapshots):
                for ref in snap["references"]:
                    if ref["asin"] in selected:
                        fresh["references"].append(MarketOpportunityStore._reference_record(fresh,
                            dict(research_result_id=snap["snapshot_id"],role="direct"),ref["asin"],scope,str(uuid4())))
                        selected.remove(ref["asin"])
            tx.insert("market_opportunities",key,fresh,created_at=now)
            # Index this import as our own create/reference operations, never replay old decisions.
            def index(operation, inputs, entity=None):
                request_id = "migration-"+str(uuid4())
                parts = [operation, request_id] if operation == "create" else [key, operation, request_id]
                tx.insert("market_opportunity_requests", _hash(parts), dict(opportunity_id=key,
                    request_id=request_id, operation=operation, input=inputs, signature=_hash(inputs),
                    based_on_revision=1, entity_id=entity, migration="initial"), created_at=now)
            index("create", {k:fresh[k] for k in ("keyword","marketplace","category","user_scenario","fulfillment")})
            for ref in fresh["references"]:
                index("reference", {k:ref[k] for k in ("asin","role","research_result_id")}, ref["reference_id"])
            log["opportunities"][key] = len(snapshots)
        tx.insert("workspace_migrations","initial",log,created_at=now)
    verify_workspace_identity(dest)
    print(json.dumps({k:len(log[k]) for k in ("reports","opportunities","held")}))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    opts = parser.parse_args()
    provision(opts.source, opts.destination)
