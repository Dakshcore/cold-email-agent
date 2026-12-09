from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.tracking_service import TrackingService

router = APIRouter()

@router.get("/open/{tracking_id}")
async def track_open(tracking_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    await TrackingService.record_open(tracking_id, db, request.headers.get("user-agent"))
    transparent_gif = b"\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00\x21\xf9\x04\x00\x00\x00\x00\x00\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b"
    return Response(content=transparent_gif, media_type="image/gif")

@router.get("/click/{tracking_id}")
async def track_click(tracking_id: str, url: str, request: Request, db: AsyncSession = Depends(get_db)):
    # Redirect only to a link that was really in that email. Anything else would make this an open redirect.
    if not await TrackingService.record_click(tracking_id, url, db, request.headers.get("user-agent")): raise HTTPException(status_code=404, detail="Unknown link")
    return RedirectResponse(url=url)
