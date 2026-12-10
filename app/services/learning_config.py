import os
from dotenv import load_dotenv

load_dotenv()
from dataclasses import dataclass
from urllib.parse import urlsplit


def bounded(name, default, minimum, maximum):
    try: return max(minimum, min(maximum, int(os.getenv(name, str(default)))))
    except ValueError: return default


def enabled(name, default=False):
    return os.getenv(name, str(default)).lower() in ("true", "1", "yes", "on")


@dataclass(frozen=True)
class LearningConfig:
    base_url: str
    model: str
    username: str = ""
    password: str = ""
    timeout: int = 180
    lookback_days: int = 28
    min_peers: int = 5
    context_chars: int = 50000
    worker_enabled: bool = False
    weekly_enabled: bool = True
    weekly_day: int = 0
    weekly_hour: int = 6

    @property
    def configured(self):
        try: parts = urlsplit(self.base_url)
        except ValueError: return False
        return bool(self.model and parts.scheme in ("http", "https") and parts.hostname and not parts.query and not parts.fragment and not parts.username and bool(self.username) == bool(self.password))

    @classmethod
    def load(cls):
        base = os.getenv("OLLAMA_BASE_URL", "").rstrip("/")
        try:
            if base and not urlsplit(base).path.rstrip("/"):base += "/v1"
        except ValueError:pass
        return cls(base_url=base, model=os.getenv("OLLAMA_MODEL", ""), username=os.getenv("OLLAMA_USERNAME", ""), password=os.getenv("OLLAMA_PASSWORD", ""),
            timeout=bounded("OLLAMA_TIMEOUT_SECONDS",180,30,600),lookback_days=bounded("AI_LOOKBACK_DAYS",28,7,365),
            min_peers=bounded("AI_MIN_COMPARISON_STUDENTS",5,3,100),context_chars=bounded("AI_MAX_CONTEXT_CHARS",50000,10000,200000),
            worker_enabled=enabled("AI_WORKER_ENABLED"),weekly_enabled=enabled("AI_WEEKLY_ENABLED",True),
            weekly_day=bounded("AI_WEEKLY_DAY",0,0,6),weekly_hour=bounded("AI_WEEKLY_HOUR",6,0,23))
