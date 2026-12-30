"""Set up Calm."""

from collections.abc import Mapping
from dataclasses import dataclass

from calm_client import CalmClient, Credentials
from calm_client.exceptions import CalmAPIError, CalmAuthError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.httpx_client import get_async_client
from httpx import HTTPError

from .const import CONF_CREDENTIALS, DOMAIN, HOME_FEED


@dataclass
class CalmRuntimeData:
    """A client and the entry data it was built from."""

    client: CalmClient
    entry_data: Mapping[str, object]

    def is_current(self, entry: CalmConfigEntry) -> bool:
        """Check whether this client still owns the entry's credentials."""
        return self is entry.runtime_data and self.entry_data is entry.data


type CalmConfigEntry = ConfigEntry[CalmRuntimeData]


@callback
def async_store_credentials(
    hass: HomeAssistant, entry: CalmConfigEntry, runtime: CalmRuntimeData
) -> None:
    """Persist rotated tokens only while the entry still uses the original sign-in."""
    if not runtime.is_current(entry):
        return
    credentials = runtime.client.credentials.model_dump(mode="json")
    if credentials != entry.data[CONF_CREDENTIALS]:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_CREDENTIALS: credentials}
        )
        runtime.entry_data = entry.data


async def async_setup_entry(hass: HomeAssistant, entry: CalmConfigEntry) -> bool:
    """Validate the saved Calm session."""
    previous_data = entry.data
    client = CalmClient(
        Credentials.model_validate(previous_data[CONF_CREDENTIALS]),
        client=get_async_client(hass),
    )
    runtime = entry.runtime_data = CalmRuntimeData(client, previous_data)
    try:
        await client.get_category_feed(HOME_FEED)
    except CalmAuthError:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="signin_expired"
        ) from None
    except CalmAPIError, HTTPError, TimeoutError:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="cannot_connect"
        ) from None
    finally:
        async_store_credentials(hass, entry, runtime)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CalmConfigEntry) -> bool:
    """Unload Calm; Home Assistant owns the shared HTTP client."""
    return True
