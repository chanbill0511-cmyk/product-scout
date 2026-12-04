from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app.core.selection_db import DocumentTransaction
from app.services.fee_version_service import BUILTIN_VERSION, FeeVersionStore


def fee(name, active=False):
    return {"fee_version": name, "effective_date": "2026-11-08", "marketplace": "US",
            "currency": "USD", "source": "explicit test reference", "active": active}


def test_two_connections_activate_one_version_without_touching_other_documents(tmp_path):
    path = tmp_path / "selection.sqlite3"
    first, second = FeeVersionStore(path), FeeVersionStore(path)
    first.create(fee("A"))
    second.create(fee("B"))
    with first.db.write() as tx:
        tx.insert("candidates", "p1", {"name": "preserved"}, created_at="now")
    barrier = Barrier(2)

    def activate(store, identity):
        barrier.wait()
        return store.activate(identity)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(activate, first, "A"), executor.submit(activate, second, "B")]
        for future in futures:
            assert future.result()["active"] is True
    active = [record for record in first.list_versions() if record["active"]]
    assert len(active) == 1
    assert active[0]["fee_version"] in {"A", "B"}
    with first.db.read() as tx:
        assert tx.get("candidates", "p1").payload == {"name": "preserved"}
        assert tx.get("candidates", "p1").revision == 1


def test_failed_new_active_version_rolls_back_previous_deactivation(tmp_path, monkeypatch):
    store = FeeVersionStore(tmp_path / "selection.sqlite3")
    original = store.create(fee("A", active=True))
    insert = DocumentTransaction.insert

    def fail_new_version(self, namespace, identity, payload, **kwargs):
        if namespace == "fee_versions" and identity == "B":
            raise RuntimeError("injected failure after deactivation")
        return insert(self, namespace, identity, payload, **kwargs)

    monkeypatch.setattr(DocumentTransaction, "insert", fail_new_version)
    with pytest.raises(RuntimeError):
        store.create(fee("B", active=True))
    assert store.get("A")["active"] is True
    assert store.get("A")["revision"] == original["revision"]
    assert store.get("B") is None


def test_builtin_activation_is_exclusive_and_idempotent(tmp_path):
    store = FeeVersionStore(tmp_path / "selection.sqlite3")
    store.create(fee("custom", active=True))
    first = store.activate(BUILTIN_VERSION["fee_version"])
    second = store.activate(BUILTIN_VERSION["fee_version"])
    assert second["revision"] == first["revision"]
    assert store.get("custom")["active"] is False
    assert len([record for record in store.list_versions() if record["active"]]) == 1


def test_fee_contents_cannot_be_overwritten_by_reusing_a_version(tmp_path):
    store = FeeVersionStore(tmp_path / "selection.sqlite3")
    original = store.create(fee("immutable"))
    with pytest.raises(ValueError, match="already exists"):
        store.create({**fee("immutable"), "source": "changed"})
    assert store.get("immutable") == original
