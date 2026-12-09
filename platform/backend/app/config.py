from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://user:pass@localhost:5432/coldemail"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    # Empty means "not set": auth_service then uses a random secret that lasts until restart.
    jwt_secret: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-5"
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
    # Country rules (app/services/jurisdiction.py). A lead whose country cannot be worked out from the import,
    # their email domain or their timezone gets this one (two letters, e.g. US). Empty: such leads are refused.
    default_country: str = ""
    # A country with no rule set: "refuse" (default) unless consent is recorded, or "opt_out" to send with an
    # unsubscribe link only. Use opt_out only after checking the law of the countries concerned.
    unlisted_country_rule: str = "refuse"
    # Comma-separated inboxes you own. Warmup sends only to these, and to nobody when empty.
    warmup_seed_addresses: str = ""
    # Warmup ramp: emails on day one, daily growth, and the most warmup emails a mailbox sends per day.
    warmup_start_per_day: int = 5
    warmup_growth: float = 0.2
    warmup_max_per_day: int = 20
    # Warmup emails go out at random moments inside these hours, Monday to Friday.
    warmup_timezone: str = "UTC"
    warmup_hours: str = "9-17"
    # Share of warmup emails that the receiving inbox answers.
    warmup_reply_rate: float = 0.3
    # Health check, over the last 7 days. Above this bounce rate (percent) a mailbox is slowed
    # right down and its warmup paused. Below this open rate (percent) it is slowed down.
    max_bounce_rate: float = 3.0
    min_open_rate: float = 15.0
    # Research: posts older than this many days are not "recent" and are not used.
    research_max_age_days: int = 120
    # Research reads company websites. Addresses on private networks are refused unless this is true (local testing only).
    research_allow_private_hosts: bool = False
    # Smaller model that checks every written email against its sources and removes what they do not back.
    anthropic_check_model: str = "claude-3-5-haiku-latest"
    # At most this many emails (first emails and follow-ups) to people at one company in any 7 days.
    max_touches_per_company_per_week: int = 2
    # A/B tests: no winner before this many sends per variant, and only at this false-winner rate.
    ab_min_sample: int = 100
    ab_alpha: float = 0.05
    # The reply-rate difference the test is tuned to find (0.02 = two percentage points).
    ab_effect_size: float = 0.02
    # Review before sending. Every campaign email waits in the review queue, unless its campaign allows
    # auto-send and the mailbox it would go out from has proven itself: at least this many campaign emails
    # sent, and fewer bounces than this share among the most recent of them.
    auto_send_min_sends: int = 100
    auto_send_max_bounce_rate: float = 0.02
    # Honest analytics: a click this soon after the send, or a second link clicked this soon after the
    # first, is taken to be a mail security scanner, not a person.
    bot_click_seconds: int = 60
    bot_click_burst_seconds: int = 2
    max_emails_per_mailbox_per_day: int = 50
    min_delay_between_emails: int = 30
    max_delay_between_emails: int = 180

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()
