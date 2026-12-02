"""Constants for the updater integration."""
from __future__ import annotations

DOMAIN = "updater"
NAME = "项目更新器"

PLATFORMS = ["update"]

# Config / options keys
CONF_REPO_URL = "repo_url"
CONF_BRANCH = "branch"
CONF_MIRROR = "mirror"
CONF_MIRROR_PREFIX = "mirror_prefix"
CONF_COMPONENT = "component"

# Mirror selection. The labels are used directly in the UI and stored as is,
# the mapped value is the prefix that gets prepended to every GitHub URL.
MIRROR_CUSTOM = "自定义"
DEFAULT_MIRROR = "直连（GitHub 官方）"

MIRROR_PREFIXES: dict[str, str | None] = {
    DEFAULT_MIRROR: "",
    "ghfast.top": "https://ghfast.top/",
    "ghproxy.net": "https://ghproxy.net/",
    "gh-proxy.com": "https://gh-proxy.com/",
    MIRROR_CUSTOM: None,
}

MIRROR_OPTIONS = {label: label for label in MIRROR_PREFIXES}

# Network timeouts
CONNECT_TIMEOUT = 10
TRANSFER_TIMEOUT = 90

# Storage
STORAGE_VERSION = 1

# Safety limits for archive extraction
MAX_EXTRACT_BYTES = 512 * 1024 * 1024
