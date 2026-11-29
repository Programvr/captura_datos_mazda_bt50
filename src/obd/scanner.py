"""
Capa de acceso al escáner ELM327.

Encapsula toda la comunicación con el adaptador usando la librería `python-OBD`.
El resto del sistema no conoce detalles del protocolo ni del puerto serie:
solo llama a `connect()`, `read_all_supported()` y `close()`.

El ELM327 Bluetooth se conecta en Windows como puerto serie virtual (COM).
"""

import json
import logging
import time
from pathlib import Path

import obd
import serial
from obd import OBDCommand, OBDStatus

logger = logging.getLogger(__name__)

# Registra el handler ble:// de pyserial la primera vez que se use el modo BLE
_BLE_HANDLER_PACKAGE = "src.obd.serial_handlers"

# PIDs modo-01 que se consultan SIEMPRE, aunque el bitmap 0100 falle.
# Algunos gateways no reportan el bitmap de soporte pero sí responden
# las consultas directas (como hace un escáner genérico por cable).
# Los PIDs que el vehículo ignore simplemente devuelven null y se omiten.
_EXTRA_PIDS: tuple[str, ...] = (
    "ENGINE_LOAD",            # 04  carga del motor %
    "COOLANT_TEMP",           # 05  temperatura refrigerante
    "SHORT_FUEL_TRIM_1",      # 06
    "LONG_FUEL_TRIM_1",       # 07
    "SHORT_FUEL_TRIM_2",      # 08
    "LONG_FUEL_TRIM_2",       # 09
    "FUEL_PRESSURE",          # 0A
    "INTAKE_PRESSURE",        # 0B  MAP
    "RPM",                    # 0C
    "SPEED",                  # 0D
    "TIMING_ADVANCE",         # 0E
    "INTAKE_TEMP",            # 0F  temperatura admisión
    "MAF",                    # 10  flujo de aire
    "THROTTLE_POS",           # 11  acelerador %
    "RUN_TIME",               # 1F  segundos desde arranque
    "BAROMETRIC_PRESSURE",    # 33
    "FUEL_LEVEL",             # 2F  nivel combustible %
    "AMBIANT_AIR_TEMP",       # 46  temperatura exterior
    "RELATIVE_THROTTLE_POS",  # 45
    "ABSOLUTE_LOAD",          # 43
    "COMMANDED_EQUIV_RATIO",  # 44  lambda
    "O2_B1S1",                # 14  sonda lambda banco 1 arriba
    "O2_B1S2",                # 15  sonda lambda banco 1 abajo
    "CONTROL_MODULE_VOLTAGE", # 42  voltaje ECU
    "ENGINE_OIL_TEMP",        # 5C
    "FUEL_RATE",              # 5E  consumo L/h
    "ELM_VOLTAGE",            # AT  voltaje del adaptador
)

# Descubrimiento: cada _DISCOVERY_EVERY ciclos se sondea una ventana de
# _DISCOVERY_CHUNK PIDs que nunca han respondido. Los demás ciclos solo
# leen los que sí responden → lecturas más seguidas a disco.
_DISCOVERY_EVERY = 3
_DISCOVERY_CHUNK = 3

# PIDs que respondieron en corridas anteriores se re-prueban en cada
# ciclo: la ECU contesta por ráfagas cortas y hay que atraparla
# despierta. Tras _WARM_MAX_MISSES fallos bajan a la rotación fría
# normal para no pagar su timeout en cada ciclo.
_WARM_CHUNK = 4
_WARM_MAX_MISSES = 8
# Tope total de sondeos por ciclo (tibios + fríos): cada consulta sin
# respuesta cuesta ~0.5-1s en el adaptador — sin tope el arranque se
# vuelve lento.
_MAX_PROBES = 5

# De los PIDs que ya responden, los de OBD_PIDS van "calientes": se
# consultan CADA ciclo (datos dinámicos: RPM, velocidad, acelerador).
# El resto rota en ventanas de _BULK_CHUNK por ciclo — así el ciclo
# queda en ~2s (≈tiempo real) sin quitar variables: los PIDs lentos
# (temperaturas, voltajes, trims) llegan cada pocos ciclos en vez de
# cada uno.
_BULK_CHUNK = 5

# Presupuesto de tiempo por ciclo: cuando el enlace queda zombie cada
# consulta tarda ~10s en morir, y sin esto detectar la sesión muerta
# (2 ciclos vacíos) toma >2 min. Un ciclo sin ninguna respuesta corta
# a los _EMPTY_CYCLE_SECONDS; con respuestas parciales, a lo sumo
# _MAX_CYCLE_SECONDS.
_EMPTY_CYCLE_SECONDS = 30
_MAX_CYCLE_SECONDS = 60

# Caché de PIDs que respondieron en corridas anteriores. La ECU de
# algunos vehículos contesta de forma intermitente: sin esto, cada
# corrida "pierde" PIDs que solo responden 1 de cada ~20 consultas.
_PID_CACHE = Path(__file__).resolve().parents[2] / ".pid_cache.json"

# PIDs valiosos que esta clase de ECU contesta solo en ráfagas cortas.
# Se tratan como "tibios" (sondeo rotativo en cada ciclo) aunque nunca
# hayan respondido, para no depender del caché ni del azar frío. No se
# escriben al caché: ahí solo entran respuestas reales.
_SEED_WARM_PIDS = frozenset({
    "RPM", "SPEED", "INTAKE_PRESSURE", "COOLANT_TEMP", "ENGINE_LOAD",
    "THROTTLE_POS", "RELATIVE_THROTTLE_POS", "INTAKE_TEMP",
    "AMBIANT_AIR_TEMP", "MAF", "TIMING_ADVANCE",
    "SHORT_FUEL_TRIM_1", "LONG_FUEL_TRIM_1", "O2_B1S1", "O2_B1S2",
})

# UUIDs por defecto del canal serie BLE (servicio fff0 en clones ELM327)
_DEFAULT_BLE_WRITE_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"
_DEFAULT_BLE_NOTIFY_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"

# Rotación de protocolos cuando OBD_PROTOCOL queda vacío: ATSP0 (auto)
# falla en muchos clones y casi siempre en carros K-line antiguos
# (ISO 9141-2 / KWP2000: Corsa, Fiesta, etc.). Cada reintento prueba el
# siguiente de la lista: auto, ISO 9141-2, KWP2000 5-baud, KWP2000 fast
# y CAN 11/500 (el más común en modernos).
_AUTO_PROTO_CYCLE = (None, "3", "4", "5", "6")


class OBDScanner:
    """
    Maneja la conexión y lectura del adaptador ELM327.

    Uso típico:

        scanner = OBDScanner(port="COM3", baudrate=38400)
        scanner.connect()
        for name, value, unit in scanner.read_all_supported():
            ...
        scanner.close()
    """

    def __init__(self, port: str | None = None, baudrate: int = 38400,
                 ble_addr: str | None = None,
                 ble_write_uuid: str = _DEFAULT_BLE_WRITE_UUID,
                 ble_notify_uuid: str = _DEFAULT_BLE_NOTIFY_UUID,
                 protocol: str | None = None,
                 header: str | None = None,
                 priority_pids: tuple[str, ...] | None = None,
                 only_pids: tuple[str, ...] | None = None,
                 exclude_pids: tuple[str, ...] | None = None,
                 transport: str = "obd"):
        """
        Args:
            port: puerto COM (p.ej. "COM3"). None = autodetección de python-OBD.
                Con transport='kline' es el COM del Arduino (p.ej. "COM7").
            baudrate: velocidad serie del adaptador (típicamente 38400).
            ble_addr: MAC del adaptador BLE (p.ej. "81:23:45:67:89:BA").
                Si se indica, se usa BLE en vez del puerto COM.
            ble_write_uuid: característica GATT para escribir comandos AT.
            ble_notify_uuid: característica GATT que notifica respuestas.
            protocol: protocolo OBD-II forzado (p.ej. '6' = CAN 11bit/500k).
                None = autodetección (ATSP0). Útil en clones cuyo auto falla.
            header: header CAN a fijar con ATSH (p.ej. '7E0' = ECU motor).
                None = broadcast estándar 7DF. Algunos vehículos solo
                responden a headers físicos y no al funcional 7DF.
            priority_pids: nombres de comandos (p.ej. ('RPM','SPEED'))
                que se agregan aunque el bitmap no los reporte y se
                consultan PRIMERO en cada ciclo. El resto del bitmap y
                _EXTRA_PIDS se siguen sondeando para descubrir PIDs nuevos.
                None = solo bitmap del vehículo + lista extendida.
            only_pids: si se define, el ciclo consulta SOLO estos
                comandos (sin bitmap, sin _EXTRA_PIDS, sin sondeo). Un
                set pequeño (4-6 PIDs) baja el ciclo a ~1s: sirve para
                validar cambios rápidos como RPM vs acelerador en vivo.
                None = comportamiento normal (todos los soportados).
            exclude_pids: nombres de comandos que NO se consultan
                nunca (ni calientes, ni rotativos, ni sondeo). Sirve
                para ahorrar tiempo de ciclo con variables que no
                interesan (p.ej. SPEED, kilometraje). Tiene prioridad
                sobre priority_pids/only_pids.
            transport: 'obd' = ELM327 vía python-OBD (default).
                'kline' = puente Arduino K-line (src/obd/kline.py):
                el init ISO 9141-2 lo hace el sketch y la lista de
                PIDs se arma sin bitmap (las ECUs viejas no siempre
                lo reportan) con _EXTRA_PIDS + _SEED_WARM_PIDS.
        """
        self._port = port
        self._baudrate = baudrate
        self._ble_addr = ble_addr
        self._ble_write_uuid = ble_write_uuid
        self._ble_notify_uuid = ble_notify_uuid
        self._protocol = protocol
        self._header = header
        self._priority_pids = priority_pids
        self._only_pids = set(only_pids) if only_pids else None
        self._exclude_pids = set(exclude_pids) if exclude_pids else set()
        # Selección dinámica (data/pids_select.json): cuando no es
        # None, el ciclo consulta SOLO estos PIDs. La cambia el
        # dashboard en caliente sin reiniciar la captura.
        self._wanted: set[str] | None = None
        self._transport = transport
        self._connection = None   # obd.OBD | kline.KLineSession
        self._auto_proto_idx = 0  # posición en _AUTO_PROTO_CYCLE
        self._supported_commands: list[OBDCommand] = []
        # PIDs que han respondido alguna vez: se consultan primero en cada
        # ciclo para cosecharlos antes de que el enlace pueda caerse.
        self._responsive: set[str] = set()
        self._cycle = 0          # conteo de ciclos para el descubrimiento
        self._discovery_pos = 0  # ventana rotativa sobre PIDs sin respuesta
        self._warm_pos = 0       # ventana rotativa sobre persistentes
        # Ventana rotativa sobre los respondidos NO prioritarios: se
        # reparten entre ciclos para que el set caliente sea el único
        # que se consulta completo cada vez.
        self._bulk_pos = 0
        # PIDs que respondieron en corridas anteriores + semilla fija
        # de intermitentes valiosos: se sondean "tibios" en cada ciclo.
        # La semilla NO se escribe al caché (solo respuestas reales).
        self._persistent: set[str] = self._load_pid_cache()
        self._warm_set: set[str] = self._persistent | _SEED_WARM_PIDS
        # Fallos de sondeo por PID: un persistente con muchos seguidos
        # se considera muerto en esta sesión y baja a la rotación fría.
        self._warm_misses: dict[str, int] = {}

    # ------------------------------------------------------------------
    # Conexión
    # ------------------------------------------------------------------
    def connect(self) -> bool:
        """
        Abre la conexión con el adaptador y detecta los PIDs soportados
        por el vehículo.

        Returns:
            True si el vehículo respondió correctamente.
        """
        if self._transport == "kline":
            return self._connect_kline()

        portstr = self._resolve_portstr()

        # Protocolo forzado siempre gana; si quedó vacío, cada intento
        # rota _AUTO_PROTO_CYCLE para cubrir ECUs K-line donde ATSP0
        # (auto) nunca engancha en clones baratos.
        if self._protocol is not None:
            protocol = self._protocol
        else:
            protocol = _AUTO_PROTO_CYCLE[
                self._auto_proto_idx % len(_AUTO_PROTO_CYCLE)]
            self._auto_proto_idx += 1
        logger.info("Conectando al ELM327 (transporte=%s, baud=%s, "
                    "protocolo=%s)...",
                    portstr or "auto", self._baudrate,
                    protocol or "auto")

        self._connection = obd.OBD(
            portstr=portstr,
            baudrate=self._baudrate,
            protocol=protocol,  # None = autodetección
            fast=False,      # False = más compatible con clones chinos de ELM327
            # 5s: las respuestas reales llegan en <1s; PIDs filtrados
            # por el gateway deben expirar rápido para no frenar el ciclo.
            timeout=5,
        )

        if self._connection.status() != OBDStatus.CAR_CONNECTED:
            logger.error(
                "No se pudo conectar. Estado: %s. "
                "Verifica: encendido del vehículo, emparejamiento Bluetooth "
                "y puerto COM correcto.",
                self._connection.status(),
            )
            return False

        self._supported_commands = list(self._connection.supported_commands)
        detected = {c.name for c in self._supported_commands}

        # Lista prioritaria (OBD_PIDS): se agrega aunque el bitmap no la
        # reporte y se marca como respondida para que cada ciclo la consulte
        # PRIMERO. El resto se sigue sondeando para descubrir PIDs nuevos.
        forced = []
        for name in self._priority_pids or ():
            cmd = getattr(obd.commands, name, None)
            if cmd is None:
                logger.warning("OBD_PIDS desconocido: %s", name)
                continue
            self._responsive.add(cmd.name)
            if cmd.name not in detected:
                forced.append(cmd)
        self._supported_commands = forced + self._supported_commands

        # Añade los PIDs extendidos que el bitmap no reportó.
        extra = []
        for name in _EXTRA_PIDS:
            cmd = getattr(obd.commands, name, None)
            if cmd is not None and cmd.name not in detected:
                extra.append(cmd)
        self._supported_commands += extra

        # Excluidos (OBD_EXCLUDE_PIDS): se quitan de la lista para que
        # ni el nivel caliente, ni el rotativo, ni el sondeo los
        # consulten — cada uno ahorra ~0.2-1s de ciclo.
        if self._exclude_pids:
            dropped = [c.name for c in self._supported_commands
                       if c.name in self._exclude_pids]
            self._supported_commands = [
                c for c in self._supported_commands
                if c.name not in self._exclude_pids]
            if dropped:
                logger.info("PIDs excluidos del ciclo: %s",
                            ", ".join(sorted(dropped)))

        # Modo captura rápida (OBD_ONLY_PIDS): se recorta la lista a los
        # PIDs pedidos y se marcan respondidos → cada ciclo es solo
        # esas consultas, sin ventanas de sondeo.
        if self._only_pids is not None:
            cmds = {}
            for name in self._only_pids:
                if name in self._exclude_pids:
                    continue
                cmd = getattr(obd.commands, name, None)
                if cmd is None:
                    logger.warning("OBD_ONLY_PIDS desconocido: %s", name)
                    continue
                cmds[cmd.name] = cmd
            self._supported_commands = [
                c for c in self._supported_commands
                if c.name in cmds] + [
                c for n, c in cmds.items()
                if c not in self._supported_commands]
            self._responsive = set(cmds)
            logger.info("Captura rápida: solo %d PIDs por ciclo (%s)",
                        len(self._supported_commands),
                        ", ".join(sorted(cmds)))

        # Prueba de vida: un comando AT lo responde el adaptador mismo,
        # sin pasar por el CAN. Si ni eso contesta, el enlace BLE quedó
        # "zombie" (conecta pero toda consulta muere en timeout ~10s) —
        # cortar aquí ahorra ~2min de ciclos vacíos hasta que el SO
        # tumbe el enlace por su cuenta. Dos intentos por ruido.
        alive = False
        for _ in range(2):
            if not self._connection.query(
                    obd.commands.ELM_VOLTAGE, force=True).is_null():
                alive = True
                break
        if not alive:
            logger.warning(
                "Enlace zombie tras conectar (sin respuesta ni a AT): "
                "cerrando para reconectar.")
            self.close()
            return False

        logger.info(
            "Conectado. VIN: %s | PIDs: %d "
            "(%d bitmap + %d prioritarios + %d extendidos)",
            self._get_vin(),
            len(self._supported_commands),
            len(detected),
            len(forced),
            len(extra),
        )
        return True

    def _connect_kline(self) -> bool:
        """Conexión por el puente Arduino K-line (sin bitmap ni AT)."""
        if not self._port:
            logger.error("OBD_TRANSPORT=kline requiere OBD_PORT "
                         "(p.ej. COM7) con el COM del Arduino.")
            return False
        from src.obd.kline import KLineSession
        session = KLineSession(port=self._port, baudrate=115200)
        logger.info("Iniciando K-line (ISO 9141-2, 5-baud init) en %s...",
                    self._port)
        if not session.init():
            logger.error(
                "Init K-line falló. Revisa: circuito de transistores, "
                "pin 7 del OBD, switch en ON y que el sketch tenga el "
                "comando 'I'.")
            session.close()
            return False
        self._connection = session

        # Sin bitmap garantizado: se arma la lista con prioritarios +
        # semilla tibia + extendidos, filtrando comandos AT que el
        # Arduino no entiende (ELM_VOLTAGE lo da el adaptador ELM327,
        # no la ECU).
        names: list[str] = []
        for n in (*(self._priority_pids or ()),
                  *sorted(_SEED_WARM_PIDS), *_EXTRA_PIDS):
            if n not in names:
                names.append(n)
        cmds = []
        for name in names:
            cmd = getattr(obd.commands, name, None)
            if cmd is None or getattr(
                    cmd, 'command', b'').startswith(b'AT'):
                continue
            cmds.append(cmd)
            if name in (self._priority_pids or ()):
                self._responsive.add(cmd.name)
        self._supported_commands = cmds
        logger.info("K-line conectada (key bytes %s). %d PIDs a sondear.",
                    session.key_bytes, len(cmds))
        return True

    def is_connected(self) -> bool:
        """True si la conexión con el vehículo sigue activa."""
        return (
            self._connection is not None
            and self._connection.status() == OBDStatus.CAR_CONNECTED
        )

    @property
    def supported_pids(self) -> list[str]:
        """Nombres de los PIDs que el vehículo reporta como soportados."""
        return [c.name for c in self._supported_commands]

    # ------------------------------------------------------------------
    # Lectura de datos
    # ------------------------------------------------------------------
    def read_all_supported(self) -> list[tuple[str, float | None, str]]:
        """
        Lee TODOS los PIDs que el vehículo reporta como soportados.

        Returns:
            Lista de tuplas (nombre_comando, valor_numerico, unidad).
            Los comandos que devuelven datos no numéricos o nulos llegan
            con valor None y el modelo decide si descartarlos.
        """
        if self._connection is None:
            return []

        results: list[tuple[str, float | None, str]] = []

        # Comandos que ESCRIBEN en el vehículo (borran DTCs, actuadores):
        # nunca se consultan en un ciclo de solo lectura.
        _WRITE_COMMANDS = {"CLEAR_DTC", "RESET_DTC", "CLEAR_DTCS"}

        # Los PIDs que ya respondieron se consultan TODOS cada ciclo
        # (incluye los de OBD_PIDS, que se sembraron como respondidos).
        # Los que nunca han respondido se rotan en ventanas pequeñas:
        # el descubrimiento sigue vivo pero no paga timeouts en cada
        # barrido → las lecturas llegan a disco mucho más seguido.
        known, rest = [], []
        for c in self._supported_commands:
            if c.name in _WRITE_COMMANDS:
                continue
            (known if c.name in self._responsive else rest).append(c)

        # Nivel 0 (caliente): OBD_PIDS responden cada ciclo — son los
        # datos que cambian rápido. El resto de respondidos rota en
        # ventanas: no se quitan del archivo, solo refrescan más lento.
        prio = set(self._priority_pids or ())
        hot = [c for c in known if c.name in prio]
        bulk = [c for c in known if c.name not in prio]

        # Los comandos AT (ELM_VOLTAGE: los responde el adaptador sin
        # pasar por el CAN) van primero en ambas listas: al arrancar
        # contestan de inmediato, llenan _responsive y su respuesta
        # resetea el contador de nulos antes de los PIDs muertos.
        at_first = (lambda c: 0
                    if getattr(c, 'command', b'').startswith(b'AT') else 1)
        hot.sort(key=at_first)
        bulk.sort(key=at_first)
        # En el sondeo rotativo van primero los que ya respondieron en
        # sesiones anteriores: se re-descubren rápido en vez de esperar
        # a que el azar de la rotación los alcance.
        rest.sort(key=lambda c: (
            0 if c.name in self._warm_set else 1, at_first(c)))

        self._cycle += 1
        window = []
        # Rotación del nivel respondido-no-prioritario: _BULK_CHUNK por
        # ciclo. Con ~30 respondidos cada PID llega cada ~6 ciclos
        # (~12-15s) — las variables lentas no se pierden, solo van con
        # más latencia que el set caliente.
        if self._only_pids is None:
            if len(bulk) <= _BULK_CHUNK:
                window += bulk
            else:
                start = self._bulk_pos % len(bulk)
                chunk = bulk[start:start + _BULK_CHUNK]
                chunk += bulk[:_BULK_CHUNK - len(chunk)]
                window += chunk
                self._bulk_pos += _BULK_CHUNK

        # Modo solo-prioritarios (OBD_ONLY_PIDS): ningún sondeo tibio
        # ni frío — el ciclo es solo las consultas del set fijo para
        # terminar lo antes posible (~1s con 4-6 PIDs por BLE).
        if self._only_pids is None:
            # Nivel 1 (tibio): PIDs que respondieron en corridas
            # anteriores pero aún no en esta — la ECU responde por
            # ráfagas, así que se prueban en CADA ciclo para atraparla
            # despierta.
            warm = [c for c in rest
                    if c.name in self._warm_set
                    and self._warm_misses.get(c.name, 0) < _WARM_MAX_MISSES]
            if len(warm) <= _WARM_CHUNK:
                window += warm
            else:
                # Rotación: cada ciclo avanza la ventana para que TODOS
                # los persistentes se sondeen en pocos ciclos (no solo
                # los 3 primeros, que podrían estar muertos esta sesión).
                start = self._warm_pos % len(warm)
                chunk = warm[start:start + _WARM_CHUNK]
                chunk += warm[:_WARM_CHUNK - len(chunk)]
                window += chunk
                self._warm_pos += _WARM_CHUNK

            # Nivel 2 (frío): los nunca-vistos rotan en ventanas; en
            # frío total (nada respondió aún) también se sondea cada
            # ciclo. Solo rellena hasta _MAX_PROBES: si el tibio ya usó
            # el presupuesto del ciclo, el frío espera.
            budget = _MAX_PROBES - len(window)
            if (budget > 0 and rest
                    and (not known or self._cycle % _DISCOVERY_EVERY == 0)):
                if len(rest) <= _DISCOVERY_CHUNK:
                    cold = rest
                else:
                    start = self._discovery_pos % len(rest)
                    cold = rest[start:start + _DISCOVERY_CHUNK]
                    cold += rest[:_DISCOVERY_CHUNK - len(cold)]
                    self._discovery_pos += _DISCOVERY_CHUNK
                seen = {c.name for c in window}
                window += [c for c in cold
                           if c.name not in seen][:budget]

        # Selección dinámica del dashboard (_wanted): reemplaza TODO
        # el ciclo — caliente, rotativo y sondeo — por solo los PIDs
        # elegidos. Incluye los que aún no respondieron: cada ciclo
        # los reintenta hasta que la ECU los suelte.
        if self._wanted is not None:
            wanted = [c for c in self._supported_commands
                      if c.name in self._wanted]
            if wanted:
                hot, window = wanted, []
            else:
                # Ninguno de los seleccionados está soportado (excluido
                # por OBD_ONLY/EXCLUDE_PIDS o la ECU no lo reporta): el
                # ciclo NO puede quedar vacío — un ciclo sin consultas
                # da lecturas vacías y el servicio reconecta en bucle,
                # cerrando la sesión RFCOMM cada pocos segundos.
                logger.warning(
                    "PIDs seleccionados sin soporte en la ECU; "
                    "se mantiene el ciclo normal. Selección: %s",
                    ", ".join(sorted(self._wanted)))

        # Silencio sostenido (no 'NO DATA', sino timeout de puerto) indica
        # que la sesión diagnóstica murió: corta el ciclo para reconectar.
        # El tope de tiempo evita que un enlace zombie (timeouts de ~10s
        # por consulta) retarde la reconexión minutos enteros.
        nulls = 0
        t0 = time.monotonic()
        for command in hot + window:
            response = self._connection.query(command, force=True)
            if response.is_null():
                nulls += 1
                self._warm_misses[command.name] = \
                    self._warm_misses.get(command.name, 0) + 1
                elapsed = time.monotonic() - t0
                if (nulls >= 8
                        or (not results and elapsed > _EMPTY_CYCLE_SECONDS)
                        or elapsed > _MAX_CYCLE_SECONDS):
                    logger.debug(
                        "Ciclo abortado: %d nulos, %.0fs transcurridos.",
                        nulls, elapsed)
                    break
                continue
            nulls = 0
            self._warm_misses[command.name] = 0
            self._responsive.add(command.name)
            self._persistent.add(command.name)

            value = response.value
            # Las respuestas vienen como pint.Quantity (valor + unidad)
            magnitude = getattr(value, "magnitude", value)
            unit = str(getattr(value, "units", ""))

            results.append((command.name, magnitude, unit))

        return results

    def set_wanted_pids(self, names: list[str] | None) -> None:
        """
        Restringe el ciclo a los PIDs listados (selección del
        dashboard). None o lista vacía = volver al ciclo normal.

        Args:
            names: nombres de comandos OBD (p.ej. ['RPM', 'SPEED']).
        """
        if names:
            new = {n.strip().upper() for n in names if n.strip()}
            if new and new != self._wanted:
                self._wanted = new
                logger.info("Selección de PIDs activa (%d): %s",
                            len(new), ", ".join(sorted(new)))
        elif self._wanted is not None:
            self._wanted = None
            logger.info("Selección de PIDs quitada: ciclo completo.")

    def _resolve_portstr(self) -> str | None:
        """
        Decide el transporte: BLE (URL ble://) o puerto COM.

        Returns:
            portstr para serial_for_url/obd.OBD, o None para autodetección.
        """
        if not self._ble_addr:
            return self._port

        # Registra el handler ble:// para que serial_for_url lo resuelva
        if _BLE_HANDLER_PACKAGE not in serial.protocol_handler_packages:
            serial.protocol_handler_packages.append(_BLE_HANDLER_PACKAGE)

        url = (f"ble://{self._ble_addr}"
               f"?w={self._ble_write_uuid}&n={self._ble_notify_uuid}")
        if self._header:
            url += f"&sh={self._header}"
        return url

    def _get_vin(self) -> str:
        """Intenta leer el VIN del vehículo (no todos los adaptadores lo soportan)."""
        try:
            response = self._connection.query(obd.commands.VIN)
            if not response.is_null() and response.value:
                return str(response.value)
        except Exception:
            pass
        return "desconocido"

    # ------------------------------------------------------------------
    # Cierre
    # ------------------------------------------------------------------
    def close(self) -> None:
        """Cierra el puerto serie y libera el adaptador Bluetooth."""
        if self._persistent:
            try:
                _PID_CACHE.write_text(
                    json.dumps(sorted(self._persistent)))
            except OSError:
                pass
        if self._connection is not None:
            self._connection.close()
            logger.info("Conexión OBD cerrada.")

    @staticmethod
    def _load_pid_cache() -> set[str]:
        """PIDs que respondieron en corridas anteriores (si hay caché)."""
        try:
            return set(json.loads(_PID_CACHE.read_text()))
        except Exception:
            return set()
