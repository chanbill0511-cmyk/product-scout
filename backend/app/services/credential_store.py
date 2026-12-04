"""Private atomic credentials. SP-API selects one complete source as a group."""
from __future__ import annotations
import json
import os
import stat
import re
import tempfile
from pathlib import Path
from app.config import settings


class CredentialStoreError(RuntimeError):
    pass


def credential_path():
    return Path(settings.CREDENTIAL_STORE_PATH).expanduser().absolute()


def read_credentials(path=None):
    path=Path(path).expanduser().absolute() if path is not None else credential_path()
    if path.is_symlink():
        raise CredentialStoreError('Credential file must not be a symlink')
    if not path.exists():
        return {}
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError,UnicodeError) as exc:
        raise CredentialStoreError('Credential store cannot be read') from exc
    if not isinstance(value,dict) or any(not isinstance(v,dict) for v in value.values()):
        raise CredentialStoreError('Credential store must contain provider objects')
    return value


def atomic_private_write(path, data):
    path=Path(path).expanduser().absolute()
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.chmod(path.parent,0o700)
    fd,name=tempfile.mkstemp(prefix='.'+path.name+'.',suffix='.tmp',dir=path.parent)
    try:
        os.fchmod(fd,0o600)  # Set before any secret bytes are written.
        with os.fdopen(fd,'w',encoding='utf-8') as output:
            output.write(data)
            output.flush();os.fsync(output.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def write_credentials(value,path=None):
    if not isinstance(value,dict):raise CredentialStoreError('Invalid credential store')
    atomic_private_write(Path(path) if path is not None else credential_path(),json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def sp_credentials_status(path=None):
    providers=read_credentials(path)
    if 'amazon_sp' in providers:
        record=providers['amazon_sp']
        if record.get('disabled') is True:
            return dict(source='disabled',configured=False,credentials=('','',''))
        values=tuple(str(record.get(key) or '').strip() for key in ('client_id','client_secret','refresh_token'))
        return dict(source='file',configured=all(values),credentials=values)
    values=tuple(str(value or '').strip() for value in (
        settings.SP_API_CLIENT_ID,settings.SP_API_CLIENT_SECRET,settings.SP_API_REFRESH_TOKEN))
    return dict(source='environment',configured=all(values),credentials=values)


def load_sp_credentials():
    return sp_credentials_status()['credentials']


def load_sp_account_settings(path=None):
    """Account metadata follows the same authoritative group as LWA credentials."""
    providers = read_credentials(path)
    if 'amazon_sp' in providers:
        record = providers['amazon_sp']
        value = None if record.get('disabled') is True else record.get('seller_id')
    else:
        value = settings.SP_API_SELLER_ID
    seller_id = str(value or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9]{1,64}', seller_id):
        seller_id = None
    return {'seller_id': seller_id, 'marketplace': 'US', 'currency': 'USD'}
