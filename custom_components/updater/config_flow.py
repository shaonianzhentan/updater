"""Config and options flow for the updater integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult

from . import repo as repo_api
from .const import (
    CONF_BRANCH,
    CONF_COMPONENT,
    CONF_MIRROR,
    CONF_MIRROR_PREFIX,
    CONF_REPO_URL,
    CONNECT_TIMEOUT,
    DEFAULT_MIRROR,
    DOMAIN,
    MIRROR_CUSTOM,
    MIRROR_OPTIONS,
    NAME,
    TRANSFER_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

_REPO_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_REPO_URL): str,
        vol.Required(CONF_MIRROR, default=DEFAULT_MIRROR): vol.In(MIRROR_OPTIONS),
    }
)


class UpdaterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle adding a GitHub project."""

    VERSION = 1

    def __init__(self) -> None:
        self._owner = ""
        self._project = ""
        self._mirror = DEFAULT_MIRROR
        self._prefix = ""
        self._branches: list[str] = []
        self._default_branch = ""
        self._components: list[str] | None = None
        self._pending: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for the repository URL and the mirror."""
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_url = user_input.get(CONF_REPO_URL, "")
            mirror = user_input.get(CONF_MIRROR, DEFAULT_MIRROR)

            try:
                owner, project = repo_api.parse_repo_url(raw_url)
            except repo_api.InvalidRepoError:
                errors[CONF_REPO_URL] = "invalid_repo"
            else:
                self._owner = owner
                self._project = project
                self._mirror = mirror

                if mirror == MIRROR_CUSTOM:
                    return await self.async_step_mirror()

                try:
                    prefix = repo_api.resolve_mirror_prefix(mirror)
                except repo_api.InvalidMirrorError:
                    errors[CONF_MIRROR] = "invalid_mirror"
                else:
                    self._prefix = prefix
                    error = await self._async_validate(prefix)
                    if error is None:
                        return await self.async_step_branch()
                    errors["base"] = error

        schema = self.add_suggested_values_to_schema(
            _REPO_SCHEMA,
            user_input or {CONF_MIRROR: DEFAULT_MIRROR},
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={"name": NAME},
        )

    async def async_step_mirror(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for a custom mirror prefix."""
        errors: dict[str, str] = {}

        if user_input is not None:
            prefix = str(user_input.get(CONF_MIRROR_PREFIX, "")).strip()
            try:
                prefix = repo_api.resolve_mirror_prefix(MIRROR_CUSTOM, prefix)
            except repo_api.InvalidMirrorError:
                errors[CONF_MIRROR_PREFIX] = "invalid_mirror"
            else:
                self._prefix = prefix
                self._mirror = MIRROR_CUSTOM
                error = await self._async_validate(prefix)
                if error is None:
                    return await self.async_step_branch()
                errors["base"] = error

        return self.async_show_form(
            step_id="mirror",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_MIRROR_PREFIX,
                        default=(user_input or {}).get(CONF_MIRROR_PREFIX, ""),
                    ): str,
                }
            ),
            errors=errors,
            description_placeholders={
                "url": f"https://github.com/{self._owner}/{self._project}"
            },
        )

    async def _async_validate(self, prefix: str) -> str | None:
        """Check that the mirror can list branches and serve archives."""
        try:
            info = await self.hass.async_add_executor_job(
                repo_api.fetch_refs, prefix, self._owner, self._project, CONNECT_TIMEOUT
            )
        except repo_api.RepoNotFoundError:
            return "repo_not_found"
        except repo_api.InvalidMirrorError:
            return "invalid_mirror"
        except repo_api.CannotConnectError:
            return "cannot_connect"
        except repo_api.RepoError:
            return "cannot_connect"

        branch = info.default_branch
        if branch is None or branch not in info.branches:
            if not info.branches:
                return "no_branches"
            branch = info.branches[0]
        self._branches = info.branches
        self._default_branch = branch

        try:
            await self.hass.async_add_executor_job(
                repo_api.check_tarball,
                prefix,
                self._owner,
                self._project,
                branch,
                CONNECT_TIMEOUT,
            )
        except repo_api.RepoNotFoundError:
            return "repo_not_found"
        except repo_api.InvalidMirrorError:
            return "invalid_mirror"
        except repo_api.CannotConnectError:
            return "cannot_connect"
        except repo_api.RepoError:
            return "cannot_connect"
        return None

    async def async_step_branch(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Pick the branch to track during the initial setup."""
        errors: dict[str, str] = {}

        if user_input is not None:
            branch = str(user_input.get(CONF_BRANCH, "")).strip()
            if branch not in self._branches:
                errors[CONF_BRANCH] = "invalid_branch"
            else:
                try:
                    await self.hass.async_add_executor_job(
                        repo_api.check_tarball,
                        self._prefix,
                        self._owner,
                        self._project,
                        branch,
                        CONNECT_TIMEOUT,
                    )
                except repo_api.RepoNotFoundError:
                    errors["base"] = "repo_not_found"
                except repo_api.InvalidMirrorError:
                    errors["base"] = "invalid_mirror"
                except repo_api.CannotConnectError:
                    errors["base"] = "cannot_connect"
                except repo_api.RepoError:
                    errors["base"] = "cannot_connect"
                else:
                    self._pending = {
                        CONF_BRANCH: branch,
                        CONF_MIRROR: self._mirror,
                        CONF_MIRROR_PREFIX: (
                            self._prefix if self._mirror == MIRROR_CUSTOM else ""
                        ),
                    }
                    return await self.async_step_component()

        return self.async_show_form(
            step_id="branch",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_BRANCH, default=self._default_branch): vol.In(
                        self._branches
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "repo": f"{self._owner}/{self._project}",
            },
        )

    async def async_step_component(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Detect the component and finish the initial setup."""
        errors: dict[str, str] = {}

        if self._components is None:
            try:
                self._components = await self.hass.async_add_executor_job(
                    repo_api.probe_components,
                    self._pending.get(CONF_MIRROR_PREFIX, ""),
                    self._owner,
                    self._project,
                    self._pending[CONF_BRANCH],
                    TRANSFER_TIMEOUT,
                )
            except repo_api.RepoNotFoundError:
                errors["base"] = "repo_not_found"
            except repo_api.InvalidMirrorError:
                errors["base"] = "invalid_mirror"
            except repo_api.CannotConnectError:
                errors["base"] = "cannot_connect"
            except repo_api.ComponentError:
                errors["base"] = "component_not_found"
            except repo_api.RepoError:
                errors["base"] = "cannot_connect"

        components = self._components or []
        if not components and not errors:
            errors["base"] = "component_not_found"

        if not errors and len(components) == 1:
            return await self._async_create_entry(components[0])

        if user_input is not None and not errors:
            component = str(user_input.get(CONF_COMPONENT, ""))
            if component not in components:
                errors[CONF_COMPONENT] = "component_not_found"
            else:
                return await self._async_create_entry(component)

        fields: dict[Any, Any] = {}
        if components:
            fields[vol.Required(CONF_COMPONENT)] = vol.In(components)

        return self.async_show_form(
            step_id="component",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "repo": f"{self._owner}/{self._project}",
                "branch": self._pending.get(CONF_BRANCH, ""),
            },
        )

    async def _async_create_entry(self, component: str) -> FlowResult:
        """Create a fully configured entry after a successful probe."""
        await self.async_set_unique_id(f"{self._owner}/{self._project}".lower())
        self._abort_if_unique_id_configured()

        data: dict[str, Any] = {
            CONF_REPO_URL: f"https://github.com/{self._owner}/{self._project}",
            CONF_MIRROR: self._mirror,
        }
        if self._mirror == MIRROR_CUSTOM:
            data[CONF_MIRROR_PREFIX] = self._prefix

        return self.async_create_entry(
            title=self._project,
            data=data,
            options={
                **self._pending,
                CONF_COMPONENT: component,
            },
        )

    @classmethod
    @callback
    def async_get_options_flow(
        cls,
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the options flow."""
        return UpdaterOptionsFlow()


class UpdaterOptionsFlow(config_entries.OptionsFlow):
    """Pick the branch, the mirror and the component to install."""

    def __init__(self) -> None:
        self._owner = ""
        self._project = ""
        self._branches: list[str] | None = None
        self._default_branch: str | None = None
        self._components: list[str] | None = None
        self._pending: dict[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show branch and mirror selection."""
        entry = self.config_entry
        errors: dict[str, str] = {}

        try:
            self._owner, self._project = repo_api.parse_repo_url(
                entry.data.get(CONF_REPO_URL, "")
            )
        except repo_api.InvalidRepoError:
            return self.async_abort(reason="invalid_repo")

        current_mirror = entry.options.get(
            CONF_MIRROR, entry.data.get(CONF_MIRROR, DEFAULT_MIRROR)
        )
        current_prefix = entry.options.get(
            CONF_MIRROR_PREFIX, entry.data.get(CONF_MIRROR_PREFIX, "")
        )
        current_branch = entry.options.get(CONF_BRANCH, "")

        mirror = current_mirror
        custom_prefix = current_prefix
        branch = current_branch

        if user_input is not None:
            mirror = user_input.get(CONF_MIRROR, current_mirror)
            custom_prefix = user_input.get(CONF_MIRROR_PREFIX, current_prefix)
            branch = user_input.get(CONF_BRANCH, "")

        prefix: str | None = None
        try:
            prefix = repo_api.resolve_mirror_prefix(mirror, custom_prefix)
        except repo_api.InvalidMirrorError:
            errors[CONF_MIRROR] = "invalid_mirror"

        if prefix is not None:
            try:
                info = await self.hass.async_add_executor_job(
                    repo_api.fetch_refs,
                    prefix,
                    self._owner,
                    self._project,
                    CONNECT_TIMEOUT,
                )
            except repo_api.RepoNotFoundError:
                errors["base"] = "repo_not_found"
                self._branches = None
            except repo_api.InvalidMirrorError:
                errors["base"] = "invalid_mirror"
                self._branches = None
            except repo_api.CannotConnectError:
                errors["base"] = "cannot_connect"
                self._branches = None
            except repo_api.RepoError:
                errors["base"] = "cannot_connect"
                self._branches = None
            else:
                self._branches = info.branches
                self._default_branch = info.default_branch
                if not self._branches:
                    errors["base"] = "no_branches"

        if not errors and branch:
            if self._branches is None or branch not in self._branches:
                errors[CONF_BRANCH] = "invalid_branch"
            else:
                try:
                    await self.hass.async_add_executor_job(
                        repo_api.check_tarball,
                        prefix,
                        self._owner,
                        self._project,
                        branch,
                        CONNECT_TIMEOUT,
                    )
                except repo_api.RepoNotFoundError:
                    errors["base"] = "repo_not_found"
                except repo_api.InvalidMirrorError:
                    errors["base"] = "invalid_mirror"
                except repo_api.CannotConnectError:
                    errors["base"] = "cannot_connect"
                except repo_api.RepoError:
                    errors["base"] = "cannot_connect"
                else:
                    self._pending = {
                        CONF_BRANCH: branch,
                        CONF_MIRROR: mirror,
                        CONF_MIRROR_PREFIX: prefix if mirror == MIRROR_CUSTOM else "",
                    }
                    return await self.async_step_component()

        fields: dict[Any, Any] = {
            vol.Required(CONF_MIRROR, default=mirror): vol.In(MIRROR_OPTIONS),
            vol.Optional(CONF_MIRROR_PREFIX, default=custom_prefix): str,
        }

        if self._branches:
            default_branch = branch or self._default_branch
            if default_branch not in self._branches:
                default_branch = self._branches[0]
            fields[vol.Required(CONF_BRANCH, default=default_branch)] = vol.In(
                self._branches
            )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "repo": f"{self._owner}/{self._project}",
            },
        )

    async def async_step_component(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Detect the component inside the repository and save."""
        entry = self.config_entry
        errors: dict[str, str] = {}

        if self._components is None:
            try:
                self._components = await self.hass.async_add_executor_job(
                    repo_api.probe_components,
                    self._pending.get(CONF_MIRROR_PREFIX, ""),
                    self._owner,
                    self._project,
                    self._pending[CONF_BRANCH],
                    TRANSFER_TIMEOUT,
                )
            except repo_api.RepoNotFoundError:
                errors["base"] = "repo_not_found"
            except repo_api.InvalidMirrorError:
                errors["base"] = "invalid_mirror"
            except repo_api.CannotConnectError:
                errors["base"] = "cannot_connect"
            except repo_api.ComponentError:
                errors["base"] = "component_not_found"
            except repo_api.RepoError:
                errors["base"] = "cannot_connect"

        components = self._components or []
        if not components and not errors:
            errors["base"] = "component_not_found"

        if user_input is not None and not errors:
            current = entry.options.get(CONF_COMPONENT)
            component = user_input.get(CONF_COMPONENT) or (
                components[0] if len(components) == 1 else current
            )
            if component not in components:
                errors[CONF_COMPONENT] = "component_not_found"
            else:
                return self.async_create_entry(
                    title="",
                    data={
                        **self._pending,
                        CONF_COMPONENT: component,
                    },
                )

        fields: dict[Any, Any] = {}
        if components:
            if len(components) == 1:
                components_default = components[0]
                fields[vol.Optional(CONF_COMPONENT, default=components_default)] = vol.In(
                    components
                )
            else:
                fields[vol.Required(CONF_COMPONENT)] = vol.In(components)

        return self.async_show_form(
            step_id="component",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "repo": f"{self._owner}/{self._project}",
                "branch": self._pending.get(CONF_BRANCH, ""),
            },
        )
