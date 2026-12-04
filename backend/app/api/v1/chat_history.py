"""聊天历史管理 API"""
import json
import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from app.core.database import get_db
from app.models.chat_history import ChatHistory
from app.models.user import User
from app.api.v1.auth import require_owner
from app.schemas.common import APIResponse

router = APIRouter()


class SaveChatRequest(BaseModel):
    conversation_id: str = Field(default="")
    title: str = Field(default="新对话")
    model: str = Field(default="")
    messages: list = Field(default_factory=list)


class DeleteChatRequest(BaseModel):
    conversation_id: str


@router.get("")
async def list_conversations(db: AsyncSession = Depends(get_db), owner: User = Depends(require_owner)):
    """获取所有对话列表"""
    result = await db.execute(
        select(ChatHistory)
        .order_by(desc(ChatHistory.updated_at))
        .limit(50)
    )
    conversations = result.scalars().all()
    return APIResponse(data={
        "conversations": [
            {
                "id": c.id,
                "read_only": c.user_id != owner.id,
                "legacy_archive": c.user_id == "local",
                "conversation_id": c.conversation_id,
                "title": c.title,
                "model": c.model,
                "message_count": len(json.loads(c.messages)) if c.messages else 0,
                "created_at": c.created_at.isoformat(),
                "updated_at": c.updated_at.isoformat(),
            }
            for c in conversations
        ]
    })


@router.post("/save")
async def save_conversation(req: SaveChatRequest, db: AsyncSession = Depends(get_db), owner: User = Depends(require_owner)):
    """保存对话"""
    conv_id = req.conversation_id or str(uuid.uuid4())

    # 查找已有对话
    result = await db.execute(
        select(ChatHistory).where(ChatHistory.conversation_id == conv_id)
    )
    existing = result.scalar_one_or_none()
    if existing and existing.user_id != owner.id:
        raise HTTPException(409, detail={"code": "CHAT_READ_ONLY", "message": "历史归档保持原件；请另建对话保存"})

    # 自动截取标题
    title = req.title
    if title == "新对话" and req.messages:
        first_msg = req.messages[0].get("content", "") if req.messages else ""
        title = first_msg[:50] + ("..." if len(first_msg) > 50 else "")

    messages_json = json.dumps(req.messages, ensure_ascii=False)

    if existing:
        existing.title = title
        existing.model = req.model
        existing.messages = messages_json
    else:
        chat = ChatHistory(
            id=str(uuid.uuid4()),
            user_id=owner.id,
            conversation_id=conv_id,
            title=title,
            model=req.model,
            messages=messages_json,
        )
        db.add(chat)

    await db.commit()
    return APIResponse(data={"conversation_id": conv_id}, message="已保存")


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: str, db: AsyncSession = Depends(get_db), owner: User = Depends(require_owner)):
    """获取单个对话"""
    result = await db.execute(
        select(ChatHistory).where(ChatHistory.conversation_id == conversation_id)
    )
    chat = result.scalar_one_or_none()
    if not chat:
        raise HTTPException(404, "对话不存在")

    return APIResponse(data={
        "id": chat.id,
        "read_only": chat.user_id != owner.id,
        "legacy_archive": chat.user_id == "local",
        "conversation_id": chat.conversation_id,
        "title": chat.title,
        "model": chat.model,
        "messages": json.loads(chat.messages) if chat.messages else [],
        "created_at": chat.created_at.isoformat(),
        "updated_at": chat.updated_at.isoformat(),
    })


@router.delete("/{conversation_id}")
async def delete_conversation(conversation_id: str, db: AsyncSession = Depends(get_db), owner: User = Depends(require_owner)):
    """删除对话"""
    result = await db.execute(
        select(ChatHistory).where(ChatHistory.conversation_id == conversation_id)
    )
    chat = result.scalar_one_or_none()
    if chat and chat.user_id != owner.id:
        raise HTTPException(409, detail={"code": "CHAT_READ_ONLY", "message": "历史归档保持原件"})
    if chat:
        await db.delete(chat)
        await db.commit()
    return APIResponse(message="已删除")