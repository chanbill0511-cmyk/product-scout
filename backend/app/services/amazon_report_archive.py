"""Authenticated streaming archive for original Amazon report bytes."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import hmac
import io
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.core.security import get_jwt_secret
from app.services.amazon_report_parser import ReportFormatError

CHUNK = 1024 * 1024
MAX_BYTES = 8 * 1024**3
RESERVE = 512 * CHUNK
MAGIC = b"PSAR\x01"
NONCE = 12
TAG = 16


def archive_key():
    # Use the persistent, backed-up secret with a separate derivation context.
    return hmac.digest(get_jwt_secret().encode(), b"ProductScout Amazon report archive v1", "sha256")


class EncryptedReport:
    def __init__(self, root: Path):
        root.mkdir(mode=0o700, exist_ok=True, parents=True)
        if shutil.disk_usage(root).free < RESERVE:
            raise ReportFormatError("可用磁盘空间不足，报表未归档")
        self.root = root
        self.path = root / f".{uuid4().hex}.partial"
        nonce = os.urandom(NONCE)
        self.cipher = Cipher(algorithms.AES(archive_key()), modes.GCM(nonce)).encryptor()
        self.file = os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")
        self.cipher.authenticate_additional_data(MAGIC)
        self.file.write(MAGIC + nonce)
        self.hash = hashlib.sha256()
        self.size = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.file.close()
        self.path.unlink(missing_ok=True)

    def write(self, chunk):
        self.size += len(chunk)
        if self.size > MAX_BYTES:
            raise ReportFormatError("报表超出后台文件容量限制")
        if self.size % (128 * CHUNK) < len(chunk) and shutil.disk_usage(self.root).free < RESERVE:
            raise ReportFormatError("可用磁盘空间不足，报表未归档")
        self.hash.update(chunk)
        self.file.write(self.cipher.update(chunk))

    def seal(self):
        if self.size == 0:
            raise ReportFormatError("空报表无法归档")
        self.file.write(self.cipher.finalize())
        self.file.write(self.cipher.tag)
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        return self.hash.hexdigest()

    def commit(self, checksum):
        target = self.root / f"{checksum}.gcm"
        # The name is content-addressed. Replacing it is safe because the same
        # plaintext was just validated, and also repairs an unreadable original.
        os.replace(self.path, target)
        return target


class DecryptedReport(io.RawIOBase):
    def __init__(self, file):
        self.file = file
        head = self.file.read(len(MAGIC) + NONCE)
        if not head.startswith(MAGIC) or len(head) != len(MAGIC) + NONCE:
            raise ReportFormatError("无法读取加密报表原件")
        end = self.file.seek(-TAG, os.SEEK_END)
        self.remaining = end - len(head)
        if self.remaining <= 0:
            raise ReportFormatError("加密报表原件不完整")
        tag = self.file.read(TAG)
        self.file.seek(len(head))
        self.cipher = Cipher(algorithms.AES(archive_key()), modes.GCM(head[len(MAGIC):], tag)).decryptor()
        self.cipher.authenticate_additional_data(MAGIC)

    def readable(self):
        return True

    def readinto(self, buffer):
        if not self.remaining:
            return 0
        data = self.file.read(min(len(buffer), self.remaining))
        if not data:
            raise ReportFormatError("加密报表原件不完整")
        self.remaining -= len(data)
        clear = self.cipher.update(data)
        if not self.remaining:
            self.cipher.finalize()
        buffer[:len(clear)] = clear
        return len(clear)


@contextmanager
def open_report(path):
    with path.open("rb") as file, io.BufferedReader(DecryptedReport(file), buffer_size=CHUNK) as stream:
        yield stream
        # Verify the tag even when a consumer stops before the end.
        while not stream.closed and stream.read(CHUNK):
            pass


def original_path(root, checksum):
    if not re.fullmatch(r"[0-9a-f]{64}", checksum or ""):
        raise ReportFormatError("无效的原件标识")
    return root / f"{checksum}.gcm"
