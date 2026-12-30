"""Resolve today's Daily Calm through Home Assistant's media browser."""

import asyncio

from calm_client import is_available
from calm_client.exceptions import CalmAPIError, CalmAuthError
from homeassistant.components.media_player import BrowseError, MediaClass
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant
from httpx import HTTPError

from . import CalmConfigEntry, async_store_credentials
from .const import DOMAIN, HOME_FEED

DAILY_MEDIA_ID = "daily"


async def async_get_media_source(hass: HomeAssistant) -> CalmMediaSource:
    """Return the Calm media source."""
    return CalmMediaSource(hass)


class CalmMediaSource(MediaSource):
    """Expose a stable identifier for the changing daily session."""

    name = "Calm"

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialise the media source."""
        super().__init__(DOMAIN)
        self.hass = hass
        self._lock = asyncio.Lock()

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """Offer Daily Calm in the media picker."""
        if item.identifier:
            raise BrowseError(
                translation_domain=DOMAIN, translation_key="unknown_folder"
            )
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=None,
            media_class=MediaClass.APP,
            media_content_type="",
            title=self.name,
            can_play=False,
            can_expand=True,
            children=[
                BrowseMediaSource(
                    domain=DOMAIN,
                    identifier=DAILY_MEDIA_ID,
                    media_class=MediaClass.TRACK,
                    media_content_type="audio/mp4",
                    title="Daily Calm",
                    can_play=True,
                    can_expand=False,
                )
            ],
        )

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Fetch the latest session and resolve its audio at playback time."""
        if item.identifier != DAILY_MEDIA_ID:
            raise Unresolvable(
                translation_domain=DOMAIN, translation_key="unknown_media"
            )
        async with self._lock:
            entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
            if not entries:
                raise Unresolvable(
                    translation_domain=DOMAIN, translation_key="not_set_up"
                )
            entry: CalmConfigEntry = entries[0]
            runtime = entry.runtime_data
            if not runtime.is_current(entry):
                raise Unresolvable(
                    translation_domain=DOMAIN, translation_key="signin_updating"
                )
            client = runtime.client
            try:
                feed = await client.get_category_feed(HOME_FEED)
                daily = next(
                    (
                        guide
                        for pack in feed.packs
                        if pack.pack_class == "todays-daily-calm"
                        for guide in pack.items
                        if guide.guide_id
                    ),
                    None,
                )
                if daily is None:
                    raise Unresolvable(
                        translation_domain=DOMAIN, translation_key="daily_unavailable"
                    )
                if not is_available(daily):
                    raise Unresolvable(
                        translation_domain=DOMAIN, translation_key="daily_locked"
                    )
                guide, program = await client.get_guide(daily.guide_id)
                if not is_available(guide, program):
                    raise Unresolvable(
                        translation_domain=DOMAIN, translation_key="daily_locked"
                    )
                asset = guide.audio_asset
                if asset is None:
                    raise Unresolvable(
                        translation_domain=DOMAIN, translation_key="no_audio"
                    )
                return PlayMedia(asset.url, asset.content_type)
            except CalmAuthError:
                if not runtime.is_current(entry):
                    raise Unresolvable(
                        translation_domain=DOMAIN, translation_key="signin_updated"
                    ) from None
                entry.async_start_reauth(self.hass)
                raise Unresolvable(
                    translation_domain=DOMAIN, translation_key="signin_required"
                ) from None
            except CalmAPIError, HTTPError, TimeoutError:
                raise Unresolvable(
                    translation_domain=DOMAIN, translation_key="cannot_connect"
                ) from None
            finally:
                async_store_credentials(self.hass, entry, runtime)
