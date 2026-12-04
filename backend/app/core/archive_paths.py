"""Resolve archived originals without rewriting frozen evidence on restore.

Only an explicit, verified recovery receipt activates relocation. This module
has no application/config imports and never reads a credential file.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Iterable, Optional


class ArchivePathError(ValueError):
    pass


def _digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _within(path: Path, roots: Iterable[Path]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def _safe_file(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise ArchivePathError("恢复条目路径无效")
    path = root / rel
    cursor = root
    for part in rel.parts:
        cursor /= part
        if cursor.is_symlink():
            raise ArchivePathError("原件路径不能经过符号链接")
    if not _within(path.resolve(), [root.resolve()]) or not path.is_file():
        raise ArchivePathError("恢复原件不存在或超出恢复目录")
    return path


def resolve_archive_path(stored_path: str | Path, *, allowed_roots: Iterable[Path],
                         restore_manifest: Optional[Path] = None) -> Path:
    provided = Path(stored_path).absolute()
    if provided.is_symlink():
        raise ArchivePathError("原件不能是符号链接")
    original = provided.resolve()
    roots = [Path(root).absolute().resolve() for root in allowed_roots]
    configured = restore_manifest or os.getenv("PRODUCTSCOUT_RESTORE_MANIFEST")
    if not configured:
        if original.is_symlink() or not original.is_file() or not _within(original.resolve(), roots):
            raise ArchivePathError("原件不存在或超出允许目录")
        return original.resolve()
    receipt_path = Path(configured).absolute()
    if receipt_path.is_symlink():
        raise ArchivePathError("恢复清单不能是符号链接")
    root = receipt_path.parent
    try:
        receipt = json.loads(receipt_path.read_text())
        if receipt.get("format") != "productscout-workspace-restore-v1":
            raise ArchivePathError("恢复清单格式无效")
        manifest_path = _safe_file(root, receipt["backup_manifest"])
        if _digest(manifest_path) != receipt["backup_manifest_sha256"]:
            raise ArchivePathError("恢复清单摘要不匹配")
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("format") != "productscout-workspace-backup-v1":
            raise ArchivePathError("备份清单格式无效")
        matches = [item for item in manifest["files"] if item.get("original_path") == str(original)]
        if len(matches) != 1 or matches[0].get("kind") != "artifact":
            raise ArchivePathError("此原件不在已验证恢复清单内")
        entry = matches[0]
        restored = _safe_file(root, entry["path"])
        if not (_within(original.resolve(), roots) or _within(restored.resolve(), roots)):
            raise ArchivePathError("原件不属于允许的归档目录")
        if _digest(restored) != entry["sha256"]:
            raise ArchivePathError("恢复原件校验和不匹配")
        return restored.resolve()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, ArchivePathError):
            raise
        raise ArchivePathError("无法验证恢复原件") from exc
