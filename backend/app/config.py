from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://user:pass@localhost:5432/coldemail"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    jwt_secret: str = "change-me-in-production-use-a-long-random-string"
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    firecrawl_api_key: str = ""
    proxycurl_api_key: str = ""
    hunter_api_key: str = ""
    deepl_api_key: str = ""
    cloudflare_api_token: str = ""
    cloudflare_zone_id: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    tracking_domain: str = "http://localhost:8000"
    max_emails_per_mailbox_per_day: int = 50
    min_delay_between_emails: int = 30
    max_delay_between_emails: int = 180

    class Config:
        env_file = ".env"

settings = Settings()
