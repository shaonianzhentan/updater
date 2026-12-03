"""GitHub repository helpers that avoid the API and the git binary.

Everything in this module talks plain HTTPS:

* branches and commit hashes come from the git ``info/refs`` advertisement
* source archives come from ``codeload.github.com``

No GitHub API token, no rate limit, no git executable required.
"""
from __future__ import annotations

import gzip
import http.client
import json
import logging
import os
import re
import shutil
import socket
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .const import (
    CONNECT_TIMEOUT,
    MAX_EXTRACT_BYTES,
    MIRROR_CUSTOM,
    MIRROR_PREFIXES,
    TRANSFER_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

_USER_AGENT = "HomeAssistant-Updater/2.0"

_REPO_URL = re.compile(
    r"^https://github\.com/"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9_.-]*)"
    r"/"
    r"(?P<repo>[A-Za-z0-9][A-Za-z0-9_.-]*?)"
    r"(?:\.git)?"
    r"/?$"
)

_COMPONENT_DOMAIN = re.compile(r"^[a-z0-9_]+$")

_REF_HEADS = "refs/heads/"

# Direct GitHub connections occasionally drop mid-transfer; retry those before
# surfacing an error. 404/401/403 are never retried.
_HTTP_ATTEMPTS = 3


def _pause(attempt: int) -> None:
    """Small growing backoff between retries."""
    time.sleep(0.4 * attempt)


class RepoError(Exception):
    """Base class for errors that are safe to show to the user."""


class InvalidRepoError(RepoError):
    """The repository URL is not a full https://github.com/<owner>/<repo> URL."""


class RepoNotFoundError(RepoError):
    """The repository does not exist, is private, or the branch is gone."""


class CannotConnectError(RepoError):
    """The host (or mirror) could not be reached."""


_TRANSIENT_ERRORS: tuple[type[BaseException], ...] = (
    CannotConnectError,
    ConnectionError,
    TimeoutError,
    socket.timeout,
    http.client.HTTPException,
)


class InvalidMirrorError(RepoError):
    """The mirror prefix is malformed or returns something unusable."""


class BranchNotFoundError(RepoError):
    """The requested branch does not exist."""


class ComponentError(RepoError):
    """The archive does not contain a usable custom component."""


@dataclass
class RefsInfo:
    """Result of the git reference advertisement."""

    refs: dict[str, str] = field(default_factory=dict)
    default_branch: str | None = None

    @property
    def branches(self) -> list[str]:
        """Return every branch name, sorted."""
        return sorted(
            name[len(_REF_HEADS):] for name in self.refs if name.startswith(_REF_HEADS)
        )

    def head(self, branch: str) -> str | None:
        """Return the commit hash of a branch."""
        return self.refs.get(f"{_REF_HEADS}{branch}")


def parse_repo_url(url: str) -> tuple[str, str]:
    """Parse and validate a full GitHub repository URL.

    Only ``https://github.com/<owner>/<repo>`` (optionally ``.git`` or a
    trailing slash) is accepted.
    """
    match = _REPO_URL.match((url or "").strip())
    if match is None:
        raise InvalidRepoError(
            "请填写完整地址，例如 https://github.com/shaonianzhentan/updater"
        )
    return match.group("owner"), match.group("repo")


def resolve_mirror_prefix(mirror: str, custom_prefix: str = "") -> str:
    """Return the URL prefix for the chosen mirror (empty string for direct)."""
    if mirror == MIRROR_CUSTOM:
        prefix = (custom_prefix or "").strip()
        if not prefix:
            raise InvalidMirrorError("自定义镜像前缀不能为空")
        if not prefix.startswith(("http://", "https://")):
            raise InvalidMirrorError("镜像前缀必须以 http:// 或 https:// 开头")
        return prefix if prefix.endswith("/") else f"{prefix}/"

    if mirror not in MIRROR_PREFIXES:
        raise InvalidMirrorError("未知的镜像源")
    return MIRROR_PREFIXES[mirror] or ""


def repo_page_url(prefix: str, owner: str, repo: str) -> str:
    """Return the git advertisement URL."""
    return f"{prefix}https://github.com/{owner}/{repo}.git/info/refs?service=git-upload-pack"


def tarball_url(prefix: str, owner: str, repo: str, ref: str) -> str:
    """Return the codeload archive URL for a commit hash or branch."""
    safe_ref = urllib.parse.quote(ref, safe="/")
    return f"{prefix}https://codeload.github.com/{owner}/{repo}/tar.gz/{safe_ref}"


def _open(url: str, timeout: float, headers: dict[str, str] | None = None):
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, **(headers or {})}
    )
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as err:
        if err.code in (401, 403, 404):
            raise RepoNotFoundError(
                "仓库不存在、是私有库，或分支已删除"
            ) from err
        raise CannotConnectError(f"请求失败：HTTP {err.code}") from err
    except urllib.error.URLError as err:
        raise CannotConnectError(f"无法连接到服务器：{err.reason}") from err
    except (TimeoutError, socket.timeout) as err:
        raise CannotConnectError("连接超时") from err


def _read(url: str, timeout: float, headers: dict[str, str] | None = None) -> bytes:
    for attempt in range(1, _HTTP_ATTEMPTS + 1):
        try:
            with _open(url, timeout, headers) as response:
                data = response.read()
                if response.headers.get("Content-Encoding") == "gzip" and data:
                    data = gzip.decompress(data)
                return data
        except RepoNotFoundError:
            raise
        except _TRANSIENT_ERRORS as err:
            if attempt >= _HTTP_ATTEMPTS:
                raise CannotConnectError(f"下载失败：{err}") from err
            _pause(attempt)
    raise CannotConnectError("下载失败")


def _parse_pkt_lines(payload: bytes) -> list[bytes]:
    """Split a pkt-line stream into its payloads."""
    lines: list[bytes] = []
    position = 0
    length = len(payload)
    while position + 4 <= length:
        try:
            size = int(payload[position:position + 4].decode("ascii"), 16)
        except ValueError:
            break
        if size == 0:
            position += 4
            continue
        if size < 4 or position + size > length:
            break
        lines.append(payload[position + 4:position + size])
        position += size
    return lines


def parse_refs_payload(payload: bytes) -> RefsInfo:
    """Parse the ``info/refs`` advertisement into branches and HEAD."""
    info = RefsInfo()
    for line in _parse_pkt_lines(payload):
        text = line.rstrip(b"\n")
        if not text or text.startswith(b"#"):
            continue

        capabilities = b""
        if b"\x00" in text:
            text, capabilities = text.split(b"\x00", 1)

        parts = text.split(b" ", 1)
        if len(parts) != 2:
            continue

        sha, name = parts[0].decode("ascii", "ignore"), parts[1].decode("utf-8", "replace")
        info.refs[name] = sha

        for capability in capabilities.split(b" "):
            if capability.startswith(b"symref=HEAD:"):
                info.default_branch = capability.split(b":", 1)[1].decode("utf-8", "replace")[len(_REF_HEADS):]

    if info.default_branch is None:
        for candidate in ("main", "master"):
            if f"{_REF_HEADS}{candidate}" in info.refs:
                info.default_branch = candidate
                break
    return info


def fetch_refs(
    prefix: str, owner: str, repo: str, timeout: float = CONNECT_TIMEOUT
) -> RefsInfo:
    """Return branches and the default branch of a repository."""
    payload = _read(repo_page_url(prefix, owner, repo), timeout)
    info = parse_refs_payload(payload)
    if not info.branches:
        raise RepoNotFoundError("仓库里没有任何分支")
    return info


def check_tarball(
    prefix: str,
    owner: str,
    repo: str,
    ref: str,
    timeout: float = CONNECT_TIMEOUT,
) -> None:
    """Verify that the archive URL really serves a gzip archive.

    Only the first kilobyte is requested, so this is cheap even for big repos.
    """
    url = tarball_url(prefix, owner, repo, ref)
    with _open(url, timeout, {"Range": "bytes=0-1023"}) as response:
        data = response.read(2048)
    if not data:
        raise RepoNotFoundError("压缩包下载返回了空内容")
    if not data.startswith(b"\x1f\x8b"):
        raise InvalidMirrorError("该镜像返回的不是压缩包，请换一个镜像源")


def download_tarball(
    prefix: str,
    owner: str,
    repo: str,
    ref: str,
    destination: str,
    timeout: float = TRANSFER_TIMEOUT,
) -> None:
    """Download the archive for a commit hash or branch to disk."""
    url = tarball_url(prefix, owner, repo, ref)
    for attempt in range(1, _HTTP_ATTEMPTS + 1):
        try:
            with _open(url, timeout) as response:
                with open(destination, "wb") as handle:
                    shutil.copyfileobj(response, handle)
            break
        except RepoNotFoundError:
            raise
        except _TRANSIENT_ERRORS as err:
            if attempt >= _HTTP_ATTEMPTS:
                raise CannotConnectError(f"压缩包下载失败：{err}") from err
            _pause(attempt)
    if os.path.getsize(destination) == 0:
        raise RepoNotFoundError("压缩包为空")
    with open(destination, "rb") as handle:
        if handle.read(2) != b"\x1f\x8b":
            raise InvalidMirrorError("该镜像返回的不是压缩包，请换一个镜像源")


def list_components(tar_path: str) -> list[str]:
    """Return every ``custom_components/<domain>`` found in the archive."""
    domains: set[str] = set()
    try:
        with tarfile.open(tar_path, "r:gz") as archive:
            for member in archive:
                parts = member.name.split("/")
                if (
                    len(parts) == 4
                    and parts[1] == "custom_components"
                    and parts[3] == "manifest.json"
                ):
                    domains.add(parts[2])
    except tarfile.TarError as err:
        raise ComponentError(f"压缩包无法解析：{err}") from err
    return sorted(domains)


def extract_component(tar_path: str, destination: str, domain: str) -> str:
    """Extract a single component directory and return its local path."""
    if not _COMPONENT_DOMAIN.match(domain or ""):
        raise ComponentError(f"组件域名不合法：{domain}")

    target_dir = os.path.join(destination, domain)
    destination_abs = os.path.abspath(destination)
    extracted = 0
    found = False

    try:
        archive = tarfile.open(tar_path, "r:gz")
    except tarfile.TarError as err:
        raise ComponentError(f"压缩包无法解析：{err}") from err

    with archive:
        members = archive.getmembers()
        prefixes = {
            f"{member.name.split('/')[0]}/custom_components/{domain}/"
            for member in members
            if "/custom_components/" in member.name
        }
        prefixes = {prefix for prefix in prefixes if prefix.count("/") == 3}
        if not prefixes:
            raise ComponentError(
                f"压缩包里没有 custom_components/{domain}，请检查组件域名"
            )

        selected = prefixes.pop()

        for member in members:
            if not member.name.startswith(selected):
                continue
            relative = member.name[len(selected):]
            if not relative:
                continue

            target = os.path.abspath(os.path.join(target_dir, relative))
            if not target.startswith(target_dir + os.sep):
                raise ComponentError("压缩包里包含非法路径，已中止")

            if member.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            if not member.isfile():
                # Skip symlinks and special files on purpose.
                continue

            source = archive.extractfile(member)
            if source is None:
                continue
            extracted += member.size
            if extracted > MAX_EXTRACT_BYTES:
                raise ComponentError("组件体积超过限制，已中止")

            os.makedirs(os.path.dirname(target), exist_ok=True)
            with source, open(target, "wb") as handle:
                shutil.copyfileobj(source, handle)
            found = True

    if not found:
        raise ComponentError(f"没有从压缩包里提取到 {domain} 的文件")
    return target_dir


def read_manifest(component_dir: str) -> dict:
    """Load and validate ``manifest.json`` of an extracted component."""
    path = os.path.join(component_dir, "manifest.json")
    if not os.path.isfile(path):
        raise ComponentError("组件缺少 manifest.json")
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as err:
        raise ComponentError(f"manifest.json 无法读取：{err}") from err
    if not isinstance(data, dict):
        raise ComponentError("manifest.json 格式不正确")
    for key in ("domain", "name", "version"):
        if not data.get(key):
            raise ComponentError(f"manifest.json 缺少 {key}")
    return data


def validate_component(component_dir: str, domain: str) -> dict:
    """Validate the extracted component and return its manifest."""
    manifest = read_manifest(component_dir)
    if manifest.get("domain") != domain:
        raise ComponentError(
            f"manifest.json 里的 domain（{manifest.get('domain')}）与目录名（{domain}）不一致"
        )
    return manifest


def install_component(source_dir: str, target_dir: str) -> None:
    """Replace the installed component with the freshly extracted one."""
    try:
        if os.path.isdir(target_dir):
            shutil.rmtree(target_dir)
        elif os.path.exists(target_dir):
            os.remove(target_dir)
        shutil.copytree(source_dir, target_dir)
    except OSError as err:
        raise ComponentError(f"复制组件失败：{err}") from err
    _remove_pycache(target_dir)


def _remove_pycache(directory: str) -> None:
    for root, dirs, _files in os.walk(directory):
        for name in list(dirs):
            if name == "__pycache__":
                shutil.rmtree(os.path.join(root, name), ignore_errors=True)
                dirs.remove(name)


def probe_components(
    prefix: str,
    owner: str,
    repo: str,
    branch: str,
    timeout: float = TRANSFER_TIMEOUT,
) -> list[str]:
    """Download the branch head once and list the components inside."""
    with tempfile.TemporaryDirectory(prefix="updater-probe-") as workdir:
        archive = os.path.join(workdir, "source.tar.gz")
        download_tarball(
            prefix, owner, repo, f"{_REF_HEADS}{branch}", archive, timeout
        )
        return list_components(archive)
