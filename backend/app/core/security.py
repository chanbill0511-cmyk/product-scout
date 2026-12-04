"""Owner JWTs with a persistent private secret and revocable token versions."""
import fcntl
import os
import secrets
from functools import lru_cache
from datetime import datetime,timedelta,timezone
from pathlib import Path
from typing import Optional
from jose import jwt,JWTError
import bcrypt
from app.config import settings
from app.services.credential_store import atomic_private_write

LEGACY_SECRET='dev-secret-key-change-in-production-min-32-chars!!'


def get_jwt_secret():
    path=Path(settings.JWT_SECRET_PATH).expanduser().absolute()
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.chmod(path.parent,0o700)
    lock_path=path.with_name(path.name+'.lock')
    fd=os.open(str(lock_path),os.O_CREAT|os.O_RDWR,0o600)
    try:
        os.fchmod(fd,0o600)
        fcntl.flock(fd,fcntl.LOCK_EX)
        if path.is_symlink():raise RuntimeError('JWT secret must not be a symlink')
        if path.exists():
            value=path.read_text().strip()
            if len(value.encode())<32 or value==LEGACY_SECRET:
                raise RuntimeError('Persisted JWT secret is invalid')
            os.chmod(path,0o600)
            return value
        candidate=settings.JWT_SECRET
        if candidate==LEGACY_SECRET:candidate=None
        if candidate is not None and len(candidate.encode())<32:
            raise RuntimeError('JWT secret bootstrap must contain at least 32 bytes')
        value=candidate or secrets.token_urlsafe(64)
        atomic_private_write(path,value+'\n')
        return value
    finally:
        fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)


def validate_new_password(password):
    if not isinstance(password,str) or len(password)<12 or len(password.encode('utf-8'))>72:
        raise ValueError('密码至少12个字符，且UTF-8不超过72字节')


def hash_password(password: str) -> str:
    if len(password.encode('utf-8'))>72:raise ValueError('Password exceeds bcrypt byte limit')
    return bcrypt.hashpw(password.encode('utf-8'),bcrypt.gensalt()).decode('utf-8')


def verify_password(plain: str,hashed: str) -> bool:
    try:
        if len(plain.encode('utf-8'))>72:return False
        return bcrypt.checkpw(plain.encode('utf-8'),hashed.encode('utf-8'))
    except (ValueError,TypeError):return False


@lru_cache(maxsize=128)
def _legacy_password_hash(hashed):
    return verify_password('admin123',hashed)


def setup_required(user):
    return _legacy_password_hash(user.password_hash)


def create_access_token(user_id: str,expires_delta:Optional[timedelta]=None,*,token_version:int=0) -> str:
    expire=datetime.now(timezone.utc)+(expires_delta or timedelta(minutes=settings.JWT_EXPIRE_MINUTES))
    return jwt.encode({'sub':str(user_id),'ver':token_version,'exp':expire},get_jwt_secret(),algorithm='HS256')


def decode_token_claims(token):
    try:
        payload=jwt.decode(token,get_jwt_secret(),algorithms=['HS256'])
        if not isinstance(payload.get('sub'),str) or type(payload.get('ver')) is not int:return None
        return payload
    except (JWTError,ValueError):return None


def decode_access_token(token: str) -> Optional[str]:
    payload=decode_token_claims(token)
    return payload['sub'] if payload else None
