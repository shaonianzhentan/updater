"""Update entity that syncs one GitHub project into custom_components."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.components.update import (
    UpdateDeviceClass,
    UpdateEntity,
    UpdateEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from . import repo as repo_api
from .const import (
    CONF_BRANCH,
    CONF_COMPONENT,
    CONF_MIRROR,
    CONF_MIRROR_PREFIX,
    CONF_REPO_URL,
    DEFAULT_MIRROR,
    DOMAIN,
    STORAGE_VERSION,
    TRANSFER_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

_SHORT_COMMIT = 7
# 每隔多久比一次远端分支 head，只读 info/refs，不动实体状态
_CHECK_INTERVAL = timedelta(hours=6)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create the update entity for one repository entry."""
    store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    stored = await store.async_load() or {}

    locks = hass.data.setdefault(DOMAIN, {}).setdefault("locks", {})
    locks.setdefault(entry.entry_id, asyncio.Lock())

    domain = entry.options.get(CONF_COMPONENT, "")
    installed_version = await hass.async_add_executor_job(
        _read_installed_version, hass.config.config_dir, domain
    )

    async_add_entities(
        [UpdaterUpdateEntity(hass, entry, store, stored, installed_version)]
    )


def _read_installed_version(config_dir: str, domain: str) -> str:
    """Read the on-disk version in an executor, never in the event loop."""
    if not domain:
        return ""
    component_dir = os.path.join(config_dir, "custom_components", domain)
    try:
        return str(repo_api.read_manifest(component_dir).get("version", ""))
    except repo_api.RepoError:
        return ""


class UpdaterUpdateEntity(UpdateEntity):
    """One repository, one entity, one manual sync button."""

    _attr_should_poll = False
    _attr_has_entity_name = False
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL
        | UpdateEntityFeature.PROGRESS
        | UpdateEntityFeature.RELEASE_NOTES
    )

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        store: Store,
        stored: dict[str, Any],
        installed_version: str = "",
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._store = store

        self._repo_url: str = entry.data[CONF_REPO_URL]
        self._owner, self._project = repo_api.parse_repo_url(self._repo_url)
        self._domain: str = entry.options.get(CONF_COMPONENT, "")

        self._installed_commit: str = stored.get("commit", "")
        self._installed_manifest_version: str = installed_version or stored.get(
            "version", ""
        )
        self._installed_at: str | None = stored.get("installed_at")
        self._previous_version: str = stored.get("previous_version", "")
        self._last_error: str = ""
        self._attr_restart_required = False

        # 远端比对结果：只在启动时、安装完成后各查一次，不轮询
        self._remote_commit: str = ""
        self._checked_at: str | None = None
        self._check_error: str = ""
        self._checking: bool = False
        self._unsub_timer: Any = None

        self._attr_unique_id = entry.entry_id
        self._attr_name = self._domain or self._project
        self._attr_title = self._project
        self._attr_in_progress = False

    # ------------------------------------------------------------------
    # configuration helpers
    # ------------------------------------------------------------------
    @property
    def _branch(self) -> str:
        return self._entry.options.get(CONF_BRANCH, "")

    @property
    def _mirror(self) -> str:
        return self._entry.options.get(
            CONF_MIRROR, self._entry.data.get(CONF_MIRROR, DEFAULT_MIRROR)
        )

    @property
    def _custom_prefix(self) -> str:
        return self._entry.options.get(
            CONF_MIRROR_PREFIX, self._entry.data.get(CONF_MIRROR_PREFIX, "")
        )

    @property
    def _configured(self) -> bool:
        return bool(self._domain and self._branch)

    # ------------------------------------------------------------------
    # update entity API
    # ------------------------------------------------------------------
    @property
    def in_progress(self) -> bool:
        """Return True while a sync is running."""
        return self._attr_in_progress

    @property
    def installed_version(self) -> str | None:
        """Return the installed version, or a placeholder before first install.

        Home Assistant hides the install button while ``installed_version`` is
        ``None``, so a fresh entry needs a non-empty placeholder to count as
        "update available".
        """
        return (
            self._installed_manifest_version
            or self._installed_commit[:_SHORT_COMMIT]
            or "未安装"
        )

    @property
    def latest_version(self) -> str | None:
        """Return the branch; the button always syncs to its head."""
        return self._branch or None

    @property
    def release_url(self) -> str | None:
        """Link the card to the GitHub repository."""
        return self._repo_url

    @property
    def _installed_version_text(self) -> str:
        """Version shown to the user, commit hash when the manifest is missing."""
        return self._installed_manifest_version or (
            self._installed_commit[:_SHORT_COMMIT] if self._installed_commit else ""
        )

    @property
    def _is_latest(self) -> bool:
        """True when the installed commit is exactly the branch head."""
        return bool(
            self._remote_commit
            and self._installed_commit
            and self._remote_commit == self._installed_commit
        )

    @property
    def _status_text(self) -> str:
        """Whether the installed code is the branch head, one line, no labels."""
        if not self._configured:
            return "未选择分支和组件"
        if not self._installed_version_text:
            return "未安装"
        if self._check_error:
            return "检查失败"
        if not self._remote_commit:
            return "尚未检查"
        if self._is_latest:
            return f"已是最新（{self._branch} {self._remote_commit[:_SHORT_COMMIT]}）"
        installed = self._installed_commit[:_SHORT_COMMIT] or "未知"
        return f"有新提交 {installed} → {self._remote_commit[:_SHORT_COMMIT]}"

    @property
    def release_summary(self) -> str | None:
        """Show the version before and after the last install."""
        if not self._configured:
            return "未选择分支和组件"

        current = self._installed_version_text
        if not current:
            return "未安装"

        previous = self._previous_version
        if previous and previous != current:
            return f"{previous} → {current}"
        return current

    def release_notes(self) -> str | None:
        """Two lines: whether it is the branch head, then the version change."""
        if not self._configured:
            return "未选择分支或组件，请在集成选项里配置。"
        if not self._installed_version_text:
            return "未安装"

        current = self._installed_version_text
        previous = self._previous_version
        change = f"{previous} → {current}" if previous and previous != current else current
        return f"{self._status_text}\n{change}"

    @property
    def restart_required(self) -> bool:
        """Use the standard update flag so HA prompts for a restart."""
        return self._attr_restart_required

    @property
    def device_info(self) -> dict[str, Any]:
        """Group the entity under one device per repository."""
        return {
            "identifiers": {(DOMAIN, self._entry.entry_id)},
            "name": self._project,
            "manufacturer": "GitHub",
            "model": f"{self._owner}/{self._project}",
            "sw_version": self._installed_manifest_version or None,
        }

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose only the details the standard update attributes cannot carry."""
        return {
            "commit": self._installed_commit,
            "installed_at": self._installed_at,
            "last_error": self._last_error,
            "remote_commit": self._remote_commit,
            "checked_at": self._checked_at,
            "check_error": self._check_error,
        }

    async def async_added_to_hass(self) -> None:
        """Check once on startup, then every few hours; the entity itself never polls."""
        if not self._configured:
            _LOGGER.info(
                "%s 还没有选择分支或组件，请先在集成选项里完成配置",
                self._project,
            )
            return

        self.hass.async_create_background_task(
            self._async_check_remote(), f"{DOMAIN} 检查 {self._project}"
        )
        self._unsub_timer = async_track_time_interval(
            self.hass, self._async_periodic_check, _CHECK_INTERVAL
        )

    async def async_will_remove_from_hass(self) -> None:
        """Drop the timer when the entry is unloaded or removed."""
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

    async def _async_periodic_check(self, now: datetime) -> None:
        """Timer callback: only asks the branch head, never changes the state."""
        await self._async_check_remote()

    async def _async_check_remote(self) -> None:
        """Read the branch head once so the text can say whether it is latest."""
        if self._checking:
            return
        self._checking = True
        try:
            commit = await self.hass.async_add_executor_job(self._probe_remote)
        except repo_api.RepoError as err:
            self._check_error = str(err) or "连接失败"
            _LOGGER.debug("%s 检查远端失败：%s", self._project, err)
        except Exception as err:  # noqa: BLE001 - 文字上要能看到失败
            self._check_error = f"未预期的错误：{err}"
            _LOGGER.debug("%s 检查远端出错", self._project, exc_info=True)
        else:
            self._remote_commit = commit
            self._check_error = ""
        finally:
            self._checked_at = datetime.now().strftime("%Y-%m-%d %H:%M")
            self._checking = False
            self._write_state_safely()

    def _write_state_safely(self) -> None:
        """Ignore writes that arrive after the entity went away."""
        try:
            self.async_write_ha_state()
        except (RuntimeError, AttributeError):  # entity already removed
            pass

    def _probe_remote(self) -> str:
        """Return the branch head commit. Runs in an executor."""
        prefix = repo_api.resolve_mirror_prefix(self._mirror, self._custom_prefix)
        info = repo_api.fetch_refs(
            prefix, self._owner, self._project, TRANSFER_TIMEOUT
        )
        commit = info.head(self._branch)
        if commit is None:
            raise repo_api.BranchNotFoundError(f"分支 {self._branch} 不存在")
        return commit

    async def async_install(
        self,
        version: str | None = None,
        backup: bool = False,
        **kwargs: Any,
    ) -> None:
        """Pull the selected branch and replace the installed component."""
        if not self._configured:
            raise HomeAssistantError("请先在集成选项里选择分支和组件")

        lock: asyncio.Lock = self.hass.data[DOMAIN]["locks"][self._entry.entry_id]

        previous_version = await self.hass.async_add_executor_job(
            _read_installed_version, self.hass.config.config_dir, self._domain
        )
        previous_version = (
            previous_version or self._installed_manifest_version or "未安装"
        )

        self._attr_in_progress = True
        self._last_error = ""
        self.async_write_ha_state()

        record: dict[str, Any] | None = None
        error: str | None = None
        try:
            async with lock:
                record = await self.hass.async_add_executor_job(self._sync)
        except repo_api.RepoError as err:
            error = str(err)
        except Exception as err:  # noqa: BLE001 - surface everything to the UI
            _LOGGER.exception("同步 %s 时出现未预期的错误", self._project)
            error = f"未预期的错误：{err}"
        finally:
            self._attr_in_progress = False
            self.async_write_ha_state()

        if error is not None or record is None:
            self._last_error = error or "同步失败"
            self.async_write_ha_state()
            raise HomeAssistantError(f"{self._project} 同步失败：{self._last_error}")

        record["previous_version"] = previous_version
        await self._store.async_save(record)

        self._previous_version = previous_version
        self._installed_commit = record["commit"]
        self._installed_manifest_version = record["version"]
        self._installed_at = record["installed_at"]
        # 安装时已经取过分支 head，直接记下就是刚装完的提交，无需再请求一次
        self._remote_commit = record["commit"]
        self._checked_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        self._check_error = ""
        self._attr_restart_required = True
        self._last_error = ""
        self.async_write_ha_state()

        component = record.get("name") or self._domain or self._project
        persistent_notification.async_create(
            self.hass,
            f"{previous_version} → {record['version']}，重启后生效",
            title=f"{component} 已更新",
            notification_id=f"{DOMAIN}_{self._entry.entry_id}",
        )

    # ------------------------------------------------------------------
    # blocking work
    # ------------------------------------------------------------------
    def _sync(self) -> dict[str, Any]:
        """Download and install the branch head. Runs in an executor."""
        prefix = repo_api.resolve_mirror_prefix(self._mirror, self._custom_prefix)

        info = repo_api.fetch_refs(
            prefix, self._owner, self._project, TRANSFER_TIMEOUT
        )
        commit = info.head(self._branch)
        if commit is None:
            raise repo_api.BranchNotFoundError(f"分支 {self._branch} 不存在")

        workdir = tempfile.mkdtemp(prefix="updater-")
        try:
            archive = os.path.join(workdir, "source.tar.gz")
            repo_api.download_tarball(
                prefix, self._owner, self._project, commit, archive
            )

            domains = repo_api.list_components(archive)
            if self._domain not in domains:
                available = "、".join(domains) if domains else "无"
                raise repo_api.ComponentError(
                    f"压缩包里没有组件 {self._domain}，当前可用的组件：{available}"
                )

            extracted = repo_api.extract_component(archive, workdir, self._domain)
            manifest = repo_api.validate_component(extracted, self._domain)

            custom_root = os.path.join(self.hass.config.config_dir, "custom_components")
            os.makedirs(custom_root, exist_ok=True)
            repo_api.install_component(
                extracted, os.path.join(custom_root, self._domain)
            )

            return {
                "repo": self._repo_url,
                "branch": self._branch,
                "mirror": self._mirror,
                "component": self._domain,
                "name": str(manifest.get("name") or self._domain),
                "commit": commit,
                "version": str(manifest.get("version", "")),
                "installed_at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
            }
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
