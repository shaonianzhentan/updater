"""Update entity that syncs one GitHub project into custom_components."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone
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
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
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
        self._last_error: str = ""
        self._restart_required = bool(stored.get("restart_required", False))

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
        """Expose the details the UI cannot show on its own."""
        return {
            "repository": self._repo_url,
            "branch": self._branch,
            "component": self._domain,
            "commit": self._installed_commit,
            "installed_at": self._installed_at,
            "configured": self._configured,
            "last_error": self._last_error,
            "restart_required": self._restart_required,
        }

    async def async_added_to_hass(self) -> None:
        """Tell the user when the entry is not configured yet."""
        if not self._configured:
            _LOGGER.info(
                "%s 还没有选择分支或组件，请先在集成选项里完成配置",
                self._project,
            )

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

        await self._store.async_save(record)

        self._installed_commit = record["commit"]
        self._installed_manifest_version = record["version"]
        self._installed_at = record["installed_at"]
        self._restart_required = True
        self._last_error = ""
        self.async_write_ha_state()

        persistent_notification.async_create(
            self.hass,
            (
                f"{self._domain} 已同步到 {record['branch']} 分支"
                f"（{record['commit'][:_SHORT_COMMIT]}），"
                "请重启 Home Assistant 后生效。"
            ),
            title="项目更新器",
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
                "commit": commit,
                "version": str(manifest.get("version", "")),
                "installed_at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
                "restart_required": True,
            }
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
