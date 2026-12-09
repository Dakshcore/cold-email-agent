import hashlib
from app.models.lead import Lead
from app.config import settings

class PersonalizedContent:
    @staticmethod
    async def generate_personalized_image(lead: Lead, template: str = "default") -> str:
        hash_key = hashlib.md5(f"{lead.id}{template}".encode()).hexdigest()
        return f"{settings.tracking_domain}/api/content/image/{hash_key}.png"

    @staticmethod
    async def generate_video_thumbnail(lead: Lead) -> str:
        hash_key = hashlib.md5(f"{lead.id}video".encode()).hexdigest()
        return f"{settings.tracking_domain}/api/content/thumbnail/{hash_key}.png"
