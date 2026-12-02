import asyncio, random, time, logging
from typing import Callable, Any
from dataclasses import dataclass

logger = logging.getLogger("cold_email_agent")

@dataclass
class CircuitBreaker:
    name: str; failure_threshold: int = 5; recovery_timeout: int = 60
    failure_count: int = 0; last_failure_time: float = 0; state: str = "closed"

    def call(self, func: Callable, *args, **kwargs) -> Any:
        if self.state == "open":
            if time.time() - self.last_failure_time > self.recovery_timeout: self.state = "half_open"
            else: raise CircuitBreakerOpenError(f"Circuit breaker '{self.name}' is open")
        try:
            result = func(*args, **kwargs)
            if self.state == "half_open": self.state = "closed"; self.failure_count = 0
            return result
        except Exception as e:
            self.failure_count += 1; self.last_failure_time = time.time()
            if self.failure_count >= self.failure_threshold: self.state = "open"
            raise e

class CircuitBreakerOpenError(Exception): pass

circuit_breakers = {
    "smtp": CircuitBreaker("smtp", failure_threshold=3, recovery_timeout=120),
    "linkedin": CircuitBreaker("linkedin", failure_threshold=5, recovery_timeout=300),
    "claude": CircuitBreaker("claude", failure_threshold=3, recovery_timeout=60),
    "firecrawl": CircuitBreaker("firecrawl", failure_threshold=5, recovery_timeout=120),
    "imap": CircuitBreaker("imap", failure_threshold=3, recovery_timeout=60),
}

class RetryConfig:
    def __init__(self, max_retries: int = 3, base_delay: float = 1.0, max_delay: float = 60.0, exponential: bool = True):
        self.max_retries = max_retries; self.base_delay = base_delay; self.max_delay = max_delay; self.exponential = exponential

def sync_retry(func: Callable, *args, retry_config: RetryConfig = None, circuit_breaker_name: str = None, retryable_exceptions: tuple = (Exception,), **kwargs) -> Any:
    config = retry_config or RetryConfig(); last_exception = None
    for attempt in range(config.max_retries + 1):
        try:
            if circuit_breaker_name and circuit_breaker_name in circuit_breakers:
                return circuit_breakers[circuit_breaker_name].call(func, *args, **kwargs)
            return func(*args, **kwargs)
        except retryable_exceptions as e:
            last_exception = e
            if attempt == config.max_retries: raise
            delay = min(config.base_delay * (2 ** attempt) if config.exponential else config.base_delay, config.max_delay)
            time.sleep(delay + random.uniform(0, delay * 0.3))
    raise last_exception
