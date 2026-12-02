from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from app.database import get_db
from app.services.auth_service import AuthService, RegistrationClosed
from app.middleware.auth import get_current_user
import uuid

router = APIRouter()

class RegisterRequest(BaseModel): email: str; password: str; full_name: str; workspace_name: str
class LoginRequest(BaseModel): email: str; password: str
class ApiKeyRequest(BaseModel): name: str

@router.post("/register")
async def register(data: RegisterRequest, db: AsyncSession = Depends(get_db)):
    try: return await AuthService.register(data.email, data.password, data.full_name, data.workspace_name, db)
    except RegistrationClosed as e: raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e: raise HTTPException(status_code=400, detail=str(e))

@router.post("/login")
async def login(data: LoginRequest, db: AsyncSession = Depends(get_db)):
    try: return await AuthService.login(data.email, data.password, db)
    except ValueError as e: raise HTTPException(status_code=401, detail=str(e))

@router.post("/api-keys")
async def create_api_key(data: ApiKeyRequest, user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await AuthService.create_api_key(uuid.UUID(user["workspace_id"]), data.name, db)

@router.get("/me")
async def me(user: dict = Depends(get_current_user)): return user
