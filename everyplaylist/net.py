"""Polite HTTP: per-host throttling, retries, and a plain on-disk cache."""
import hashlib
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = "everyPlaylist/0.1 (personal playlist script)"
ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"


class DiskCache:
    """Text cache keyed by a readable name or a URL hash. ttl=None means never expires."""

    def __init__(self, subdir, ttl=None):
        self.dir = CACHE_DIR / subdir
        self.ttl = ttl

    def _path(self, key):
        if not key.replace("-", "").replace("_", "").replace(".", "").isalnum() or len(key) > 120:
            key = hashlib.sha1(key.encode("utf-8")).hexdigest()[:24]
        return self.dir / key

    def get(self, key):
        p = self._path(key)
        if not p.exists():
            return None
        if self.ttl is not None and time.time() - p.stat().st_mtime > self.ttl:
            return None
        return p.read_text(encoding="utf-8")

    def put(self, key, text):
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


class Throttle:
    """Enforces a minimum delay between requests to one host."""

    def __init__(self, min_delay):
        self.min_delay = min_delay
        self._last = 0.0

    def wait(self):
        delay = self.min_delay - (time.monotonic() - self._last)
        if delay > 0:
            time.sleep(delay)
        self._last = time.monotonic()


def http_get(url, throttle, retries=4):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(retries):
        throttle.wait()
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise
