"""By-me Sync.

Allinea in Home Assistant lo stato dei carichi Vimar By-me che non hanno un
indirizzo di stato (relè dei comandi a muro, interfacce contatti), leggendolo
direttamente dal dispositivo come fa il web server Vimar.

Interroga:
  1. all'avvio di Home Assistant, quando il collegamento KNX è pronto;
  2. a ogni riconnessione del collegamento KNX;
  3. con l'azione byme_sync.aggiorna.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from importlib.metadata import version
import logging
from typing import Any

import voluptuous as vol
from xknx.core.connection_state import XknxConnectionState
from xknx.telegram import GroupAddress, IndividualAddress
from xknx.devices import Light as XknxLight, Switch as XknxSwitch
from xknx.remote_value import RemoteValueSwitch

from homeassistant.const import (
    ATTR_ENTITY_ID,
    __version__ as HA_VERSION,
    EVENT_HOMEASSISTANT_STARTED,
    EVENT_HOMEASSISTANT_STOP,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import (
    CoreState,
    Event,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.entity_platform import async_get_platforms
from homeassistant.helpers.typing import ConfigType

from .reader import ByMeReader, ByMeReadError, start_index, MODEL_WALL, MODEL_DIN

_LOGGER = logging.getLogger(__name__)

DOMAIN = "byme_sync"
KNX_DOMAIN = "knx"

CONF_LOADS = "carichi"
CONF_ENTITY = "entita"
CONF_ADDRESS = "indirizzo"
CONF_BLOCK = "blocco"
CONF_MODEL = "modello"
CONF_GROUP = "gruppo"
CONF_APPLY = "applica_locale"
LOCAL_REVISION = "01851-R1"
CONF_DELAY = "ritardo"
CONF_ALIGN = "allinea"
CONF_TIMEOUT = "timeout"
CONF_RETRIES = "tentativi"

SERVICE_REFRESH = "aggiorna"
SERVICE_READ = "leggi"

# ogni quanto controllare se l'integrazione KNX è stata ricaricata
WATCH_INTERVAL = timedelta(seconds=30)


def _individual_address(value: Any) -> str:
    try:
        return str(IndividualAddress(str(value)))
    except Exception as exc:  # noqa: BLE001
        raise vol.Invalid(f"indirizzo fisico non valido: {value}") from exc


BLOCK = vol.All(vol.Coerce(int), vol.Range(min=1, max=16))
MODEL = vol.In((MODEL_WALL, MODEL_DIN))


def _group_address(value: Any) -> str:
    try:
        return str(GroupAddress(str(value)))
    except Exception as exc:
        raise vol.Invalid(f"indirizzo di gruppo non valido: {value}") from exc


def _validate_loads(loads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    models = {}
    entities = set()
    for load in loads:
        addr, model = load[CONF_ADDRESS], load[CONF_MODEL]
        if addr in models and models[addr] != model:
            raise vol.Invalid(f"modelli discordanti per {addr}")
        models[addr] = model
        if load[CONF_ENTITY] in entities:
            raise vol.Invalid(f"entità duplicata: {load[CONF_ENTITY]}")
        entities.add(load[CONF_ENTITY])
        try:
            start_index(load[CONF_BLOCK], model)
        except ByMeReadError as exc:
            raise vol.Invalid(str(exc)) from exc
    return loads

LOAD_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ENTITY): cv.entity_domain(["switch", "light"]),
        vol.Required(CONF_ADDRESS): _individual_address,
        vol.Required(CONF_BLOCK): BLOCK,
        vol.Optional(CONF_MODEL, default=MODEL_WALL): MODEL,
        vol.Optional(CONF_GROUP): _group_address,
    }
)

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Optional(CONF_DELAY, default=10): vol.All(
                    vol.Coerce(float), vol.Range(min=0, max=600)
                ),
                vol.Optional(CONF_ALIGN, default=False): cv.boolean,
                vol.Optional(CONF_TIMEOUT, default=2.0): vol.All(
                    vol.Coerce(float), vol.Range(min=0.5, max=10)
                ),
                vol.Optional(CONF_RETRIES, default=2): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=5)
                ),
                vol.Required(CONF_LOADS): vol.All(cv.ensure_list, [LOAD_SCHEMA], _validate_loads),
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)

REFRESH_SCHEMA = vol.Schema({vol.Optional(ATTR_ENTITY_ID): cv.entity_ids, vol.Optional(CONF_APPLY, default=False): cv.boolean})
READ_SCHEMA = vol.Schema(
    {vol.Required(CONF_ADDRESS): _individual_address, vol.Required(CONF_BLOCK): BLOCK, vol.Optional(CONF_MODEL): MODEL}
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Avvia By-me Sync dalla configurazione YAML."""
    manager = ByMeSync(hass, config[DOMAIN])
    hass.data[DOMAIN] = manager
    _LOGGER.warning("By-me Sync estensione locale %s, allinea=%s", LOCAL_REVISION, manager.align)

    async def handle_refresh(call: ServiceCall) -> ServiceResponse:
        only = call.data.get(ATTR_ENTITY_ID)
        apply = call.data[CONF_APPLY]
        if apply and (not only or len(only) != 1):
            raise HomeAssistantError("applica_locale richiede una sola entità esplicita")
        if apply and only[0] not in {l[CONF_ENTITY] for l in manager.loads}:
            raise HomeAssistantError("entità non configurata in By-me Sync")
        result = await manager.async_sync("manuale", only, apply=apply)
        return result if call.return_response else None

    async def handle_read(call: ServiceCall) -> ServiceResponse:
        address = call.data[CONF_ADDRESS]
        block = call.data[CONF_BLOCK]
        reader = manager.reader
        if reader is None:
            raise HomeAssistantError("Integrazione KNX non pronta")
        model = call.data.get(CONF_MODEL)
        configured = {l[CONF_MODEL] for l in manager.loads if l[CONF_ADDRESS] == address}
        if configured and model is not None and model not in configured:
            raise HomeAssistantError("modello in conflitto con la configurazione")
        model = model or next(iter(configured), MODEL_WALL)
        try:
            value = await reader.read(address, block, model)
        except ByMeReadError as exc:
            raise HomeAssistantError(str(exc)) from exc
        return {
            "indirizzo": address,
            "blocco": block,
            "canale": start_index(block, model),
            "modello": model,
            "revisione": LOCAL_REVISION,
            "valore": value,
            "stato": STATE_ON if value else STATE_OFF,
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        handle_refresh,
        schema=REFRESH_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_READ,
        handle_read,
        schema=READ_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    if hass.state is CoreState.running:
        manager.start()
    else:

        @callback
        def _started(_event: Event) -> None:
            manager.start()

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _started)

    @callback
    def _stop(_event: Event) -> None:
        manager.stop()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)
    return True


class ByMeSync:
    """Segue il collegamento KNX e allinea i carichi configurati."""

    def __init__(self, hass: HomeAssistant, conf: dict[str, Any]) -> None:
        self.hass = hass
        self.loads: list[dict[str, Any]] = conf[CONF_LOADS]
        self.delay: float = conf[CONF_DELAY]
        self.align: bool = conf[CONF_ALIGN]
        self.timeout: float = conf[CONF_TIMEOUT]
        self.retries: int = conf[CONF_RETRIES]
        self.reader: ByMeReader | None = None
        self._xknx: Any = None
        self._unsub_conn: Any = None
        self._unsub_watch: Any = None
        self._pending: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    # --- collegamento all'integrazione KNX -------------------------------

    @callback
    def start(self) -> None:
        self._attach()
        self._unsub_watch = async_track_time_interval(
            self.hass, self._watch, WATCH_INTERVAL
        )

    @callback
    def stop(self) -> None:
        if self._unsub_watch:
            self._unsub_watch()
            self._unsub_watch = None
        self._detach()

    @callback
    def _watch(self, _now: Any) -> None:
        self._attach()

    def _current_xknx(self) -> Any:
        module = self.hass.data.get(KNX_DOMAIN)
        return getattr(module, "xknx", None)

    @callback
    def _attach(self) -> None:
        """Si aggancia all'istanza xknx attuale (cambia se l'integrazione KNX viene ricaricata)."""
        xknx = self._current_xknx()
        if xknx is self._xknx:
            return
        self._detach()
        if xknx is None:
            _LOGGER.debug("Integrazione KNX non ancora caricata")
            return
        self._xknx = xknx
        self.reader = ByMeReader(xknx, self.timeout, self.retries)
        self.reader.install()
        self._unsub_conn = xknx.connection_manager.register_connection_state_changed_cb(
            self._connection_changed
        )
        _LOGGER.debug("Agganciato al collegamento KNX")
        if xknx.connection_manager.state is XknxConnectionState.CONNECTED:
            self._schedule("avvio")

    @callback
    def _detach(self) -> None:
        self._cancel_pending()
        if self._unsub_conn:
            self._unsub_conn()
            self._unsub_conn = None
        if self.reader:
            self.reader.uninstall()
            self.reader = None
        self._xknx = None

    @callback
    def _connection_changed(self, state: XknxConnectionState) -> None:
        if state is XknxConnectionState.CONNECTED:
            self._schedule("riconnessione")
        else:
            self._cancel_pending()

    @callback
    def _schedule(self, reason: str) -> None:
        self._cancel_pending()
        self._pending = self.hass.async_create_background_task(
            self._delayed_sync(reason), f"{DOMAIN} {reason}"
        )

    @callback
    def _cancel_pending(self) -> None:
        if self._pending and not self._pending.done():
            self._pending.cancel()
        self._pending = None

    async def _delayed_sync(self, reason: str) -> None:
        await asyncio.sleep(self.delay)
        await self.async_sync(reason)

    # --- allineamento locale: nessun comando sul bus -----------------------

    def _local_target(self, load: dict[str, Any], reader: ByMeReader) -> Any:
        """Fail closed: verifica versione, piattaforma, dispositivo e gruppo reale."""
        if HA_VERSION != "2026.11.0" or version("xknx") != "4.1.0":
            raise ByMeReadError(f"versioni non qualificate per allineamento locale: HA={HA_VERSION}, XKNX={version('xknx')}")
        entity_id = load[CONF_ENTITY]
        group = load.get(CONF_GROUP)
        if not group:
            raise ByMeReadError("gruppo esplicito obbligatorio per allineamento locale")
        if self.reader is not reader or self._current_xknx() is not reader.xknx or not reader.connected:
            raise ByMeReadError("collegamento KNX cambiato durante la lettura")
        matches = [p.entities[entity_id] for p in async_get_platforms(self.hass, KNX_DOMAIN) if entity_id in p.entities]
        if len(matches) != 1:
            raise ByMeReadError("entità KNX attiva non identificata univocamente")
        entity = matches[0]
        device = getattr(entity, "_device", None)
        expected = XknxLight if entity_id.startswith("light.") else XknxSwitch
        if not isinstance(device, expected) or device.xknx is not reader.xknx or not entity.available:
            raise ByMeReadError("dispositivo KNX non compatibile o non disponibile")
        remote = device.switch
        if not isinstance(remote, RemoteValueSwitch) or remote.invert or remote.after_update_cb is None:
            raise ByMeReadError("canale switch non compatibile")
        if not isinstance(remote.group_address, GroupAddress) or remote.group_address.raw != GroupAddress(group).raw:
            raise ByMeReadError("gruppo KNX configurato diverso dal gruppo reale dell'entità")
        if any(rv is not remote and rv.initialized for rv in device._iter_remote_values()):
            raise ByMeReadError("dispositivo multifunzione/dimmer escluso dalla revisione R1")
        if isinstance(device, XknxSwitch) and (device.respond_to_read or device._reset_task is not None):
            raise ByMeReadError("switch con risposta a lettura o reset automatico escluso")
        return remote

    def _apply_local(self, load: dict[str, Any], reader: ByMeReader, value: int) -> None:
        remote = self._local_target(load, reader)
        # Il callback di XKNX scrive lo stato della vera entità HA, non un'ombra.
        remote.update_value(bool(value))
        state = self.hass.states.get(load[CONF_ENTITY])
        if state is None or state.state != (STATE_ON if value else STATE_OFF):
            raise ByMeReadError("callback locale non ha confermato lo stato HA")

    # --- allineamento -----------------------------------------------------

    async def async_sync(
        self, reason: str, only: list[str] | None = None, *, apply: bool = False
    ) -> dict[str, Any]:
        """Legge i carichi configurati e corregge le entità diverse dallo stato reale."""
        if self.reader is None:
            self._attach()
        reader = self.reader
        if reader is None or not reader.connected:
            _LOGGER.warning("Allineamento (%s) saltato: collegamento KNX non attivo", reason)
            return {"motivo": reason, "eseguito": False, "carichi": []}

        loads = [l for l in self.loads if not only or l[CONF_ENTITY] in only]
        results: list[dict[str, Any]] = []
        fixed = errors = 0

        async with self._lock:
            for load in loads:
                entity_id = load[CONF_ENTITY]
                address = load[CONF_ADDRESS]
                block = load[CONF_BLOCK]
                model = load[CONF_MODEL]
                item: dict[str, Any] = {
                    "entita": entity_id,
                    "indirizzo": address,
                    "blocco": block,
                    "modello": model,
                    "canale": start_index(block, model),
                }
                try:
                    value = await reader.read(address, block, model)
                except ByMeReadError as exc:
                    errors += 1
                    item["errore"] = str(exc)
                    _LOGGER.warning("%s (%s FB%s): %s", entity_id, address, block, exc)
                    results.append(item)
                    continue

                item["valore"] = value
                real = STATE_ON if value else STATE_OFF
                item["stato_reale"] = real
                state = self.hass.states.get(entity_id)
                item["stato_ha"] = state.state if state else None

                if state is None:
                    errors += 1
                    item["errore"] = "entità non trovata"
                    _LOGGER.warning("%s non esiste in Home Assistant", entity_id)
                elif self.align or apply:
                    try:
                        remote = self._local_target(load, reader)
                        if state.state != real or remote.value is not bool(value):
                            self._apply_local(load, reader, value)
                            fixed += 1
                            item["corretto"] = True
                        else:
                            item["corretto"] = False
                    except Exception as exc:
                        errors += 1
                        item["corretto"] = False
                        item["errore"] = f"allineamento locale non confermato: {exc}"
                        _LOGGER.warning("%s: %s", entity_id, item["errore"])
                elif state.state != real:
                    item["corretto"] = False
                final_state = self.hass.states.get(entity_id)
                item["stato_ha_finale"] = final_state.state if final_state else None
                results.append(item)

        _LOGGER.info(
            "Allineamento (%s): %s carichi letti, %s corretti, %s errori",
            reason, len(loads) - sum(1 for r in results if "stato_reale" not in r), fixed, errors,
        )
        return {
            "motivo": reason,
            "revisione": LOCAL_REVISION,
            "modalita": "locale" if self.align or apply else "sola_lettura",
            "versione_ha": HA_VERSION,
            "versione_xknx": version("xknx"),
            "eseguito": True,
            "corretti": fixed,
            "errori": errors,
            "carichi": results,
        }
