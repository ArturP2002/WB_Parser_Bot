"""Load and normalize proxy entries from a file or raw lines."""
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlsplit


def normalize_proxy_line(
    line: str,
    *,
    default_scheme: str = "socks5",
) -> Optional[str]:
    """Normalize a single proxy line to ``scheme://user:pass@host:port``.

    Supported input formats:
    - ``socks5://user:pass@host:port`` (and other URL schemes)
    - ``host:port@user:pass`` (proxy.market export)
    - ``host:port:user:pass`` (CSV-style export)
    - ``host:port`` (credentials omitted)
  """
    line = line.strip()
    if not line or line.startswith("#"):
        return None

    if "://" in line:
        parts = urlsplit(line)
        if not parts.scheme or not parts.hostname or not parts.port:
            return None
        url = f"{parts.scheme}://{parts.hostname}:{parts.port}"
        if parts.username and parts.password:
            return f"{parts.scheme}://{parts.username}:{parts.password}@{parts.hostname}:{parts.port}"
        return url

    if "@" in line:
        endpoint, creds = line.split("@", 1)
        cred_parts = creds.split(":", 1)
        if len(cred_parts) != 2:
            return None
        user, password = cred_parts
        host, port = endpoint.rsplit(":", 1)
        if not host or not port:
            return None
        return f"{default_scheme}://{user}:{password}@{host}:{port}"

    colon_parts = line.split(":")
    if len(colon_parts) == 4:
        host, port, user, password = colon_parts
        return f"{default_scheme}://{user}:{password}@{host}:{port}"
    if len(colon_parts) == 2:
        host, port = colon_parts
        return f"{default_scheme}://{host}:{port}"

    return None


def load_proxies_from_file(
    path: str | Path,
    *,
    default_scheme: str = "socks5",
) -> List[str]:
    """Read proxy lines from a text file (one proxy per line)."""
    file_path = Path(path)
    if not file_path.is_file():
        return []

    proxies: List[str] = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        normalized = normalize_proxy_line(line, default_scheme=default_scheme)
        if normalized:
            proxies.append(normalized)
    return proxies
