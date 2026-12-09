import uuid
from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.auth_service import AuthService

security = HTTPBearer(auto_error=False)

async def get_current_workspace(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security), db: AsyncSession = Depends(get_db)) -> str:
    if not credentials: raise HTTPException(status_code=401, detail="Authentication required")
    token = credentials.credentials
    try:
        payload = AuthService.decode_token(token)
        if payload.get("type") == "access": return payload["workspace_id"]
    except ValueError: pass
    workspace = await AuthService.validate_api_key(token, db)
    if workspace: return str(workspace.id)
    raise HTTPException(status_code=401, detail="Invalid authentication")

async def workspace_id(workspace: str = Depends(get_current_workspace)) -> uuid.UUID:
    """The caller's workspace. Every data route filters on this, so one workspace never sees another's rows."""
    try: return uuid.UUID(str(workspace))
    except ValueError: raise HTTPException(status_code=401, detail="Invalid authentication")

async def get_current_user(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security), db: AsyncSession = Depends(get_db)) -> dict:
    if not credentials: raise HTTPException(status_code=401, detail="Authentication required")
    try:
        payload = AuthService.decode_token(credentials.credentials)
        return {"user_id":payload["sub"],"workspace_id":payload.get("workspace_id")}
    except ValueError: raise HTTPException(status_code=401, detail="Invalid token")
