import uuid, hashlib, logging, secrets
from datetime import datetime, timedelta, timezone
import jwt
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.models.user import User, Workspace, ApiKey
from app.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
logger = logging.getLogger("cold_email_agent")

def _jwt_secret() -> str:
    # No built-in default: a secret that ships in the source code lets anyone forge a login.
    if len(settings.jwt_secret) >= 32: return settings.jwt_secret
    if settings.jwt_secret: logger.warning("JWT_SECRET is shorter than 32 characters. Use a long random string.")
    else: logger.warning("JWT_SECRET is not set. Using a random secret: logins stop working when the server restarts.")
    return settings.jwt_secret or secrets.token_urlsafe(48)

class RegistrationClosed(Exception):
    """Sign-up is closed: an account already exists and ALLOW_REGISTRATION is not true."""

class AuthService:
    JWT_SECRET = _jwt_secret(); JWT_ALGORITHM = "HS256"
    ACCESS_TOKEN_EXPIRE = 60 * 24; REFRESH_TOKEN_EXPIRE = 60 * 24 * 30

    @staticmethod
    def hash_password(password: str) -> str: return pwd_context.hash(password)
    @staticmethod
    def verify_password(plain: str, hashed: str) -> bool: return pwd_context.verify(plain, hashed)

    @staticmethod
    def create_access_token(user_id: str, workspace_id: str) -> str:
        payload = {"sub":user_id,"workspace_id":workspace_id,"exp":datetime.now(timezone.utc)+timedelta(minutes=AuthService.ACCESS_TOKEN_EXPIRE),"iat":datetime.now(timezone.utc),"type":"access"}
        return jwt.encode(payload, AuthService.JWT_SECRET, algorithm=AuthService.JWT_ALGORITHM)

    @staticmethod
    def create_refresh_token(user_id: str) -> str:
        payload = {"sub":user_id,"exp":datetime.now(timezone.utc)+timedelta(minutes=AuthService.REFRESH_TOKEN_EXPIRE),"type":"refresh"}
        return jwt.encode(payload, AuthService.JWT_SECRET, algorithm=AuthService.JWT_ALGORITHM)

    @staticmethod
    def decode_token(token: str) -> dict:
        try: return jwt.decode(token, AuthService.JWT_SECRET, algorithms=[AuthService.JWT_ALGORITHM])
        except jwt.ExpiredSignatureError: raise ValueError("Token expired")
        except jwt.InvalidTokenError: raise ValueError("Invalid token")

    @staticmethod
    async def register(email: str, password: str, full_name: str, workspace_name: str, db: AsyncSession) -> dict:
        # The first account sets the install up. After that an open sign-up page would let
        # any stranger create a workspace and send mail through this server.
        if not settings.allow_registration and (await db.execute(select(func.count(User.id)))).scalar():
            raise RegistrationClosed("Sign-up is closed on this server. Ask its owner, or set ALLOW_REGISTRATION=true.")
        existing = await db.execute(select(User).where(User.email == email))
        if existing.scalar_one_or_none(): raise ValueError("Email already registered")
        workspace = Workspace(name=workspace_name); db.add(workspace); await db.flush()
        user = User(email=email, hashed_password=AuthService.hash_password(password), full_name=full_name, workspace_id=workspace.id, role="admin")
        db.add(user); await db.commit()
        return {"user_id":str(user.id),"workspace_id":str(workspace.id),"access_token":AuthService.create_access_token(str(user.id),str(workspace.id)),"refresh_token":AuthService.create_refresh_token(str(user.id))}

    @staticmethod
    async def login(email: str, password: str, db: AsyncSession) -> dict:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if not user or not AuthService.verify_password(password, user.hashed_password): raise ValueError("Invalid credentials")
        if not user.is_active: raise ValueError("Account disabled")
        user.last_login = datetime.now(timezone.utc); await db.commit()
        return {"user_id":str(user.id),"workspace_id":str(user.workspace_id),"access_token":AuthService.create_access_token(str(user.id),str(user.workspace_id)),"refresh_token":AuthService.create_refresh_token(str(user.id))}

    @staticmethod
    async def create_api_key(workspace_id: uuid.UUID, name: str, db: AsyncSession) -> dict:
        raw_key = f"cea_{secrets.token_hex(24)}"; key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        api_key = ApiKey(workspace_id=workspace_id, name=name, key_hash=key_hash, key_prefix=raw_key[:10])
        db.add(api_key); await db.commit()
        return {"api_key":raw_key,"prefix":raw_key[:10],"id":str(api_key.id)}

    @staticmethod
    async def validate_api_key(raw_key: str, db: AsyncSession) -> Workspace | None:
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        result = await db.execute(select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active == True))
        api_key = result.scalar_one_or_none()
        if api_key: api_key.last_used = datetime.now(timezone.utc); await db.commit(); return await db.get(Workspace, api_key.workspace_id)
        return None
