"""Test settings. Set before the app is imported, so no test reads a real .env value,
looks anything up over the network or waits between emails."""
import os

os.environ.update(
    JWT_SECRET="test-secret-test-secret-test-secret-1234",
    ANTHROPIC_API_KEY="",
    COMPANY_NAME="Test Sender Ltd",
    COMPANY_ADDRESS="1 Test Street, Testville",
    CALENDLY_URL="https://calendly.com/test-sender/15min",
    TRACKING_DOMAIN="http://localhost:8000",
    ALLOW_INSECURE_TRACKING_DOMAIN="true",
    VERIFY_MX="false",
    MIN_DELAY_BETWEEN_EMAILS="0",
    MAX_DELAY_BETWEEN_EMAILS="0",
)
