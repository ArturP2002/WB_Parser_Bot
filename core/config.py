"""Модуль для загрузки переменных окружения"""
import os
from pathlib import Path
from typing import Optional, List
from dotenv import load_dotenv
from infrastructure.http.proxy_loader import load_proxies_from_file, normalize_proxy_line

# Load environment variables from .env file
load_dotenv()

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_proxy_list() -> List[str]:
    """Load proxies from file; fall back to PROXY_LIST in .env if file is missing/empty."""
    scheme = os.getenv("PROXY_SCHEME", "socks5")
    proxy_file = os.getenv("PROXY_FILE", str(_PROJECT_ROOT / "proxies.txt"))
    proxies = load_proxies_from_file(proxy_file, default_scheme=scheme)
    if proxies:
        return proxies

    env_list = os.getenv("PROXY_LIST", "").strip()
    if not env_list:
        return []
    return [
        normalized
        for part in env_list.split(",")
        if (normalized := normalize_proxy_line(part.strip(), default_scheme=scheme))
    ]


class Config:
    """Конфигурация приложения"""
    
    # База данных
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://user:password@localhost:5432/wb_parser_bot"
    )
    
    # Redis (для кеширования)
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    
    # Telegram Bot (токен для бота)
    TELEGRAM_BOT_TOKEN: Optional[str] = os.getenv("TELEGRAM_BOT_TOKEN")
    TELEGRAM_API_ID: Optional[str] = os.getenv("TELEGRAM_API_ID")  # ID для API Telegram
    TELEGRAM_API_HASH: Optional[str] = os.getenv("TELEGRAM_API_HASH")  # Хеш для API Telegram
    
    # Настройки парсера
    MIN_PRICE_CHANGE: int = int(os.getenv("MIN_PRICE_CHANGE", "200"))
    PARSER_SEMAPHORE_LIMIT: int = int(os.getenv("PARSER_SEMAPHORE_LIMIT", "100"))
    # Hot cycle: parallel page-1 fetch for all bootstrapped categories
    HOT_FETCH_CONCURRENCY: int = int(os.getenv("HOT_FETCH_CONCURRENCY", "100"))
    HOT_PROCESS_CONCURRENCY: int = int(os.getenv("HOT_PROCESS_CONCURRENCY", "20"))
    HOT_CYCLE_TARGET_SECONDS: float = float(os.getenv("HOT_CYCLE_TARGET_SECONDS", "2.0"))
    HOT_MAX_PAGES: int = int(os.getenv("HOT_MAX_PAGES", "1"))
    # Fast seed: page-1 only so first Telegram events arrive within ~2s.
    SEED_MAX_CONCURRENT: int = int(os.getenv("SEED_MAX_CONCURRENT", "5"))
    # Stream matching page-1 products immediately; this caps initial chat spam
    # without delaying hot readiness on very large WB responses.
    SEED_NOTIFICATION_MAX_PRODUCTS: int = int(
        os.getenv("SEED_NOTIFICATION_MAX_PRODUCTS", "20")
    )
    # Deep scan (pages 2..N) runs in background and must not block hot cycles.
    BOOTSTRAP_MAX_PAGES: int = int(os.getenv("BOOTSTRAP_MAX_PAGES", os.getenv("WB_API_MAX_PAGES", "10")))
    BOOTSTRAP_MAX_CONCURRENT: int = int(os.getenv("BOOTSTRAP_MAX_CONCURRENT", "1"))
    BOOTSTRAP_DEEP_ENABLED: bool = os.getenv("BOOTSTRAP_DEEP_ENABLED", "true").lower() in {
        "1",
        "true",
        "yes",
    }
    PROXY_RATE_LIMIT_PER_SEC: float = float(os.getenv("PROXY_RATE_LIMIT_PER_SEC", "5"))
    # AI relevance filter settings (local sentence-transformers model)
    RELEVANCE_AI_ENABLED: bool = os.getenv("RELEVANCE_AI_ENABLED", "true").lower() in {"1", "true", "yes"}
    RELEVANCE_AI_MODEL_NAME: str = os.getenv("RELEVANCE_AI_MODEL_NAME", "intfloat/multilingual-e5-small")
    # Lowered from 0.72 -> 0.60: previous value discarded ~7/8 of valid matches
    # on queries like "Айфон 17 512 ГБ" because e5-small scores dilute when the
    # product title carries long extra suffixes ("Смартфон Apple ... Черный титан").
    # Hybrid logic (lexical strong-match override) protects against false positives.
    RELEVANCE_AI_THRESHOLD: float = float(os.getenv("RELEVANCE_AI_THRESHOLD", "0.60"))
    RELEVANCE_AI_BATCH_SIZE: int = int(os.getenv("RELEVANCE_AI_BATCH_SIZE", "64"))
    # Hybrid override: if lexical match ratio >= this, product passes relevance
    # even when AI score is below the threshold. Protects against e5-small noise
    # on numeric/storage tokens like "512gb".
    RELEVANCE_LEXICAL_STRONG_RATIO: float = float(os.getenv("RELEVANCE_LEXICAL_STRONG_RATIO", "0.8"))
    # Parser loop controls
    # By default parser runs continuously; set PARSER_TEST_MODE=true for local debugging.
    PARSER_TEST_MODE: bool = os.getenv("PARSER_TEST_MODE", "false").lower() in {"1", "true", "yes"}
    PARSER_TEST_MAX_TASKS: int = int(os.getenv("PARSER_TEST_MAX_TASKS", "1"))
    PARSER_TEST_MAX_PRODUCTS: int = int(os.getenv("PARSER_TEST_MAX_PRODUCTS", "5"))
    PARSER_CYCLE_SLEEP: float = float(os.getenv("PARSER_CYCLE_SLEEP", "1.0"))
    # Fallback poll when Redis wake is missed; wake path is preferred for ~2s SLA.
    TASK_LOADER_INTERVAL: int = int(os.getenv("TASK_LOADER_INTERVAL", "2"))
    SCHEDULER_INTERVAL: int = int(os.getenv("SCHEDULER_INTERVAL", "3"))
    
    # Логирование
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    
    # WB API settings
    # Используем u-search.wb.ru для v18+ (новый endpoint с лучшими данными о цене)
    # Если нет v18, используем search.wb.ru
    # Используем u-search.wb.ru для v18+ (новый endpoint с лучшими данными о цене)
    # Если нет v18, используем search.wb.ru
    WB_API_BASE_URL: str = os.getenv("WB_API_BASE_URL", "https://search.wb.ru")
    WB_API_VERSION: str = os.getenv("WB_API_VERSION", "v5")  # v4, v5, or v18
    WB_API_TIMEOUT: int = int(os.getenv("WB_API_TIMEOUT", "20"))
    WB_API_RETRIES: int = int(os.getenv("WB_API_RETRIES", "5"))
    WB_API_RETRY_BASE_DELAY: float = float(os.getenv("WB_API_RETRY_BASE_DELAY", "0.5"))
    WB_API_RETRY_MAX_DELAY: float = float(os.getenv("WB_API_RETRY_MAX_DELAY", "8.0"))
    WB_API_RETRY_JITTER: float = float(os.getenv("WB_API_RETRY_JITTER", "0.5"))
    WB_API_MAX_PAGES: int = int(os.getenv("WB_API_MAX_PAGES", "10"))  # Max pages to fetch (1-10, 100 products per page)
    
    # WB Cards API settings (для получения цен)
    WB_CARDS_API_BASE_URL: str = "https://card.wb.ru"
    WB_CARDS_API_ENDPOINT: str = "/cards/v4/detail"
    WB_CARDS_API_BATCH_SIZE: int = int(os.getenv("WB_CARDS_API_BATCH_SIZE", "30"))
    
    # WB API additional parameters
    WB_API_DEST: str = os.getenv("WB_API_DEST", "-1257786")  # Москва по умолчанию
    WB_API_REGIONS: str = os.getenv(
        "WB_API_REGIONS", 
        "80,64,38,4,115,83,33,68,70,30,86,75,69,1,66,110,22,48,71,31,54,114"
    )  # Основные регионы России
    WB_API_APPTYPE: str = os.getenv("WB_API_APPTYPE", "1")  # 1 = веб
    WB_API_CURR: str = os.getenv("WB_API_CURR", "rub")
    WB_API_LANG: str = os.getenv("WB_API_LANG", "ru")
    WB_API_LOCALE: str = os.getenv("WB_API_LOCALE", "ru")
    WB_API_SPP: int = int(os.getenv("WB_API_SPP", "30"))  # Discount percentage used by WB frontend
    # Test / stub mode for WB API (do not call real WB, return fake data)
    WB_STUB_MODE: bool = os.getenv("WB_STUB_MODE", "false").lower() in {"1", "true", "yes"}
    
    @property
    def WB_API_SEARCH_ENDPOINT(self) -> str:
        """Get search endpoint based on API version."""
        # For v18+, use the newer endpoint structure
        if self.WB_API_VERSION in ("v18", "18"):
            return "/exactmatch/ru/common/v18/search"
        return f"/exactmatch/ru/common/{self.WB_API_VERSION}/search"
    
    # HTTP client settings
    HTTP_MAX_CONNECTIONS: int = 100
    HTTP_MAX_KEEPALIVE_CONNECTIONS: int = 50
    HTTP_CONNECT_TIMEOUT: int = int(os.getenv("HTTP_CONNECT_TIMEOUT", "20"))
    
    # Request throttling (seconds) — target ~3 req/sec
    WB_REQUEST_DELAY_MIN: float = float(os.getenv("WB_REQUEST_DELAY_MIN", "0.3"))
    WB_REQUEST_DELAY_MAX: float = float(os.getenv("WB_REQUEST_DELAY_MAX", "0.5"))

    # Circuit breaker for WB API (used by infrastructure/http/http_client.py).
    # Referenced by http_client but previously not defined — first run of
    # _circuit_on_failure would AttributeError and kill the parser cycle.
    WB_API_CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = int(
        os.getenv("WB_API_CIRCUIT_BREAKER_FAILURE_THRESHOLD", "10")
    )
    WB_API_CIRCUIT_BREAKER_RECOVERY_TIMEOUT: float = float(
        os.getenv("WB_API_CIRCUIT_BREAKER_RECOVERY_TIMEOUT", "60")
    )
    WB_API_CIRCUIT_BREAKER_HALF_OPEN_MAX_CALLS: int = int(
        os.getenv("WB_API_CIRCUIT_BREAKER_HALF_OPEN_MAX_CALLS", "3")
    )

    # DeepSeek / OpenRouter relevance filter (optional, runs after local AI).
    # Re-checks borderline products (those near the AI threshold) for smarter
    # name/exclude-word matching. Disabled by default — enable via env.
    DEEPSEEK_ENABLED: bool = os.getenv("DEEPSEEK_ENABLED", "false").lower() in {"1", "true", "yes"}
    DEEPSEEK_API_KEY: Optional[str] = os.getenv("OPENROUTER_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
    DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://openrouter.ai/api/v1")
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek/deepseek-chat")
    DEEPSEEK_BATCH_SIZE: int = int(os.getenv("DEEPSEEK_BATCH_SIZE", "20"))
    DEEPSEEK_TIMEOUT: float = float(os.getenv("DEEPSEEK_TIMEOUT", "15"))
    DEEPSEEK_CACHE_SIZE: int = int(os.getenv("DEEPSEEK_CACHE_SIZE", "10000"))
    # Margin around RELEVANCE_AI_THRESHOLD: products with AI score in
    # [threshold - margin, threshold + margin] are re-checked by DeepSeek.
    # Products clearly above stay in, clearly below stay out — saves tokens.
    DEEPSEEK_BORDERLINE_MARGIN: float = float(os.getenv("DEEPSEEK_BORDERLINE_MARGIN", "0.15"))
    
    # Notification settings
    # Up from 20: a single parser cycle on a popular query can emit 30-50
    # legitimate events (new products + price drops across all sellers).
    NOTIFICATION_LIMIT_PER_MINUTE: int = int(os.getenv("NOTIFICATION_LIMIT_PER_MINUTE", "60"))
    NOTIFICATION_BOOTSTRAP_LIMIT_PER_MINUTE: int = int(
        os.getenv("NOTIFICATION_BOOTSTRAP_LIMIT_PER_MINUTE", "300")
    )
    NOTIFICATION_DEDUP_TTL: int = 43200  # 12 hours in seconds
    EVENT_DEDUP_TTL: int = 300  # 5 minutes in seconds
    
    # Proxy settings (default: proxies.txt in project root)
    PROXY_SCHEME: str = os.getenv("PROXY_SCHEME", "socks5")
    PROXY_FILE: str = os.getenv("PROXY_FILE", str(_PROJECT_ROOT / "proxies.txt"))
    PROXY_LIST: List[str] = _load_proxy_list()
    
    @classmethod
    def validate(cls) -> None:
        """Validate required configuration values."""
        if not cls.TELEGRAM_BOT_TOKEN:
            raise ValueError("TELEGRAM_BOT_TOKEN is required")
        if not cls.DATABASE_URL:
            raise ValueError("DATABASE_URL is required")
        if not cls.REDIS_URL:
            raise ValueError("REDIS_URL is required")


# Global config instance
config = Config()
