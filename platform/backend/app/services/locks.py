"""Short locks in Redis so the same job cannot run twice at once.
If Redis cannot be reached the lock raises and the job does not run: better no email than two."""
from contextlib import contextmanager
import redis
from redis.exceptions import LockError
from app.config import settings

class Busy(Exception):
    """Another worker holds this lock."""

_client = None
def _redis():
    global _client
    if _client is None: _client = redis.Redis.from_url(settings.redis_url)
    return _client

def lock_ttl() -> int:
    # Long enough for one email, with its pause, to go out between two renewals.
    return max(900, settings.max_delay_between_emails * 3)

@contextmanager
def exclusive(name: str):
    lock = _redis().lock(f"lock:{name}", timeout=lock_ttl())
    if not lock.acquire(blocking=False): raise Busy(name)
    try: yield lock
    finally:
        try: lock.release()
        except LockError: pass

def still_held(lock) -> bool:
    """Renew the lock. False means it ran out and another worker may have started, so stop."""
    if lock is None: return True
    try: lock.reacquire(); return True
    except LockError: return False
