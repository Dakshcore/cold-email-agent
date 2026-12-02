from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://user:pass@localhost:5432/coldemail"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    # Empty means "not set": auth_service then uses a random secret that lasts until restart.
    jwt_secret: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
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
    # Inbox that replies arrive in. User and password fall back to the SMTP ones.
    imap_host: str = "imap.gmail.com"
    imap_user: str = ""
    imap_password: str = ""
    tracking_domain: str = "http://localhost:8000"
    # Sending is refused unless TRACKING_DOMAIN is a public https address. Set this to true only
    # for local development and tests, where mail never leaves your own machine.
    allow_insecure_tracking_domain: bool = False
    # The first account can always be created. After that, sign-up is closed unless this is true.
    allow_registration: bool = False
    frontend_origin: str = "http://localhost:3000"
    # Sender identity shown in every email footer. Sending is refused until both are set.
    company_name: str = ""
    company_address: str = ""
    calendly_url: str = ""
    # Look up the mail servers of a lead's domain when verifying an address.
    verify_mx: bool = True
    # Reads the LinkedIn profile of leads that have a linkedin_url. Set to false to turn it off.
    enable_linkedin_enrichment: bool = True
    # Comma-separated inboxes you own. Warmup sends only to these, and to nobody when empty.
    warmup_seed_addresses: str = ""
    max_emails_per_mailbox_per_day: int = 50
    min_delay_between_emails: int = 30
    max_delay_between_emails: int = 180

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()
