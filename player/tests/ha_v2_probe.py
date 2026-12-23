"""Test-only Home Assistant integration installed in a disposable configuration."""

import asyncio
from pathlib import Path

from homeassistant.helpers import entity_registry

DOMAIN = "player_probe"


async def async_setup(hass, config):
    async def exercise():
        registry = entity_registry.async_get(hass)
        device = config[DOMAIN]["device"]
        result = Path(hass.config.path("probe-result"))

        async def wait_for(expected):
            for _ in range(120):
                sensor = registry.async_get_entity_id(
                    "sensor", "mqtt", device + "_state"
                )
                state = sensor and hass.states.get(sensor)
                if state and state.state == expected:
                    return
                await asyncio.sleep(0.5)
            raise TimeoutError(expected)

        stage = "discovery"
        try:
            await wait_for("stopped")
            for action, expected in (
                ("play", "playing"),
                ("pause", "paused"),
                ("resume", "playing"),
                ("stop", "stopped"),
            ):
                stage = action
                button = registry.async_get_entity_id(
                    "button", "mqtt", device + "_" + action
                )
                if not button:
                    raise LookupError(action)
                await hass.services.async_call(
                    "button", "press", {"entity_id": button}, blocking=True
                )
                await wait_for(expected)
            outcome = "PASS"
        except Exception as exc:
            outcome = f"FAIL {stage} {type(exc).__name__}"
        await hass.async_add_executor_job(result.write_text, outcome)

    hass.async_create_background_task(exercise(), "player probe")
    return True
