"""Single-owner bootstrap, login and password rotation."""
from fastapi import APIRouter,Depends,HTTPException
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from pydantic import BaseModel,EmailStr,Field,ConfigDict
from sqlalchemy import select,text,func,update,and_,not_
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.candidate_timing import measure_candidate_stage
from app.core.database import get_db
from app.core.security import (hash_password,verify_password,create_access_token,
    decode_token_claims,validate_new_password,setup_required)
from app.models.user import User

router=APIRouter()
security=HTTPBearer(auto_error=False)

class RegisterRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    email:EmailStr
    password:str
    display_name:str=Field(default='',max_length=100)

class LoginRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    email:EmailStr
    password:str

class ChangePasswordRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    current_password:str
    new_password:str


def user_payload(user):
    return dict(id=user.id,email=user.email,display_name=user.display_name,
                is_owner=user.is_owner,setup_required=setup_required(user))


def login_payload(user):
    value=user_payload(user)
    return dict(success=True,data=dict(access_token=create_access_token(user.id,token_version=user.token_version),
        token_type='bearer',setup_required=value['setup_required'],user=value))


def validate_password(password):
    try:validate_new_password(password)
    except ValueError as exc:raise HTTPException(422,detail={'code':'PASSWORD_REQUIREMENTS','message':str(exc)}) from exc


def bootstrap_user_filter():
    """Only the exact disabled migration principal is not a real registration."""
    return not_(and_(User.id == 'local', User.email == 'legacy-local@productscout.invalid',
                     User.is_active.is_(False), User.is_owner.is_(False)))


@router.get('/status')
async def status(db:AsyncSession=Depends(get_db)):
    initialized=bool(await db.scalar(select(func.count()).select_from(User).where(bootstrap_user_filter())))
    return {'success':True,'data':{'initialized':initialized,'registration_allowed':not initialized}}


@router.post('/register')
async def register(req:RegisterRequest,db:AsyncSession=Depends(get_db)):
    validate_password(req.password)
    # Serialize the empty-table check and owner creation. An empty SELECT FOR UPDATE
    # cannot protect first registration because it locks no row.
    dialect=db.bind.dialect.name
    if dialect=='sqlite':await db.execute(text('BEGIN IMMEDIATE'))
    elif dialect=='postgresql':await db.execute(text('LOCK TABLE users IN EXCLUSIVE MODE'))
    else:raise HTTPException(503,detail={'code':'AUTH_STORAGE_UNSUPPORTED'})
    if await db.scalar(select(func.count()).select_from(User).where(bootstrap_user_filter())):
        raise HTTPException(409,detail={'code':'REGISTRATION_CLOSED'})
    user=User(email=str(req.email).lower(),password_hash=hash_password(req.password),
        display_name=req.display_name or str(req.email).split('@')[0],is_owner=True,token_version=0)
    db.add(user);await db.flush();await db.commit()
    return login_payload(user)


@router.post('/login')
async def login(req:LoginRequest,db:AsyncSession=Depends(get_db)):
    user=await db.scalar(select(User).where(func.lower(User.email)==str(req.email).lower()))
    if not user or not user.is_active or not verify_password(req.password,user.password_hash):
        raise HTTPException(401,detail={'code':'INVALID_CREDENTIALS','message':'邮箱或密码错误'})
    return login_payload(user)


async def get_current_user(credentials:HTTPAuthorizationCredentials=Depends(security),db:AsyncSession=Depends(get_db)):
    if not credentials or credentials.scheme.lower()!='bearer':return None
    with measure_candidate_stage("token_verify"):
        claims=decode_token_claims(credentials.credentials)
    if not claims:return None
    with measure_candidate_stage("account_db"):
        user=await db.scalar(select(User).where(User.id==claims['sub']))
    if not user or not user.is_active or user.token_version!=claims['ver']:return None
    return user


async def authenticated_user(user:User=Depends(get_current_user)):
    if user is None:raise HTTPException(401,detail={'code':'AUTHENTICATION_REQUIRED'},headers={'WWW-Authenticate':'Bearer'})
    return user


async def require_owner(user:User=Depends(authenticated_user)):
    if not user.is_owner:raise HTTPException(403,detail={'code':'OWNER_REQUIRED'})
    with measure_candidate_stage("owner_policy"):
        needs_setup=setup_required(user)
    if needs_setup:raise HTTPException(403,detail={'code':'PASSWORD_CHANGE_REQUIRED'})
    return user


@router.get('/me')
async def get_me(user:User=Depends(authenticated_user)):
    return {'success':True,'data':user_payload(user)}


@router.post('/change-password')
async def change_password(req:ChangePasswordRequest,user:User=Depends(authenticated_user),db:AsyncSession=Depends(get_db)):
    validate_password(req.new_password)
    if not verify_password(req.current_password,user.password_hash):
        raise HTTPException(401,detail={'code':'INVALID_CURRENT_PASSWORD'})
    if verify_password(req.new_password,user.password_hash):
        raise HTTPException(422,detail={'code':'PASSWORD_UNCHANGED'})
    # CAS protects simultaneous rotations: only one request can consume this token version.
    previous=user.token_version
    changed=await db.execute(update(User).where(User.id==user.id,User.token_version==previous).values(
        password_hash=hash_password(req.new_password),token_version=previous+1))
    if changed.rowcount!=1:
        raise HTTPException(409,detail={'code':'AUTH_VERSION_CONFLICT'})
    await db.commit();await db.refresh(user)
    return login_payload(user)
