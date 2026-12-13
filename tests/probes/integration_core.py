"""Exercise setup, entities, options and unload with isolated Home Assistant Core."""

import asyncio
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from homeassistant import bootstrap, loader
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


async def run(config_dir):
    hass = HomeAssistant(config_dir)
    loader.async_setup(hass)
    hass.config.skip_pip = True
    config = {
        "homeassistant": {
            "name": "PumpSteer test",
            "latitude": 0,
            "longitude": 0,
            "elevation": 0,
            "time_zone": "Europe/Stockholm",
        },
        "http": {"server_host": "127.0.0.1", "server_port": 18123},
        "recorder": {},
    }
    assert await bootstrap.async_from_config_dict(config, hass) is hass
    try:
        await hass.async_start()
        data = {
            "indoor_temp_entity": ["sensor.inside"],
            "real_outdoor_entity": "sensor.outside",
            "electricity_price_entity": "sensor.today",
            "price_tomorrow_entity": "sensor.tomorrow",
        }
        for entity in (
            "sensor.inside",
            "sensor.outside",
            "sensor.today",
            "sensor.tomorrow",
        ):
            hass.states.async_set(entity, "10")
        hass.states.async_set("weather.local", "sunny")
        registry = er.async_get(hass)
        registry.async_get_or_create(
            "sensor", "other", "occupied", suggested_object_id="pumpsteer"
        )
        manager = hass.config_entries
        result = await manager.flow.async_init(
            "pumpsteer",
            context={"source": "user"},
            data={**data, "weather_entity": "weather.local"},
        )
        assert result["type"] == "create_entry", result
        entry = result["result"]
        await hass.async_block_till_done()
        assert entry.state.value == "loaded", entry.state
        registry = er.async_get(hass)
        from custom_components.pumpsteer.panel import _ENTITY_MAP

        for key, (domain, suffix) in _ENTITY_MAP.items():
            entity = registry.async_get_entity_id(
                domain, "pumpsteer", entry.entry_id + suffix
            )
            assert entity and hass.states.get(entity), key
        main = registry.async_get_entity_id("sensor", "pumpsteer", entry.entry_id)
        assert main != "sensor.pumpsteer"
        with patch(
            "custom_components.pumpsteer.notify.async_send_notification"
        ) as sent:
            hass.states.async_set(main, "10", {"mode": "braking"})
            await hass.async_block_till_done()
            sent.assert_awaited_once()
        hass.states.async_set(
            "sensor.pulse", "450", {"unit_of_measurement": "W", "device_class": "power"}
        )
        form = await manager.options.async_init(entry.entry_id)
        assert form["type"] == "form", form
        saved = await manager.options.async_configure(
            form["flow_id"],
            user_input={
                **data,
                "show_panel": True,
                "mpc_strategy": "modulating",
                "pulse_power_entity": "sensor.pulse",
                "compressor_step_w": 0,
                "minimum_spread_sek": 0.15,
            },
        )
        assert saved["type"] == "create_entry", saved
        await hass.async_block_till_done()
        assert entry.options["minimum_spread_sek"] == 0.15
        assert entry.options["compressor_step_w"] == 0
        assert not {**entry.data, **entry.options}.get("weather_entity")
        assert hass.data["pumpsteer_frontend"]["panel"]
        assert await manager.async_unload(entry.entry_id)
        assert entry.entry_id not in hass.data["pumpsteer"]
        assert not hass.data["pumpsteer_frontend"]["panel"]
        print("Entry, entities, options, panel and unload passed")
    finally:
        await hass.async_stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(run(directory))
