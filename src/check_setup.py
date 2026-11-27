"""
Diagnóstico del sistema: prueba cada pieza por separado SIN capturar datos.

Ejecutar desde la raíz del proyecto:

    python -m src.check_setup            # prueba archivo local + ELM327
    python -m src.check_setup --local    # solo prueba el almacenamiento local
    python -m src.check_setup --obd      # solo prueba el adaptador

Sirve para detectar en segundos qué está fallando:
permisos de escritura en data/, puerto COM incorrecto,
vehículo apagado, adaptador no emparejado, etc.
"""

import argparse
import logging
import sys
import time

from src.config.settings import load_settings
from src.obd.scanner import OBDScanner
from src.repositories.local_repository import LocalReadingRepository

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("check_setup")


def check_local(path) -> bool:
    """Prueba que el archivo de datos local existe y es escribible."""
    logger.info("--- Probando almacenamiento local (%s) ---", path)
    repo = LocalReadingRepository(path)
    if not repo.ping():
        logger.error(
            "FALLO almacenamiento local. Revisa permisos de la carpeta "
            "o ajusta LOCAL_DATA_FILE en el .env."
        )
        repo.close()
        return False

    ok = repo.verify_write_access()
    if ok:
        logger.info("OK: escritura verificada. %d lecturas guardadas.",
                    repo.count())
    repo.close()
    return ok


def check_obd(port: str | None, baudrate: int,
              ble_addr: str | None = None,
              ble_write_uuid: str | None = None,
              ble_notify_uuid: str | None = None,
              protocol: str | None = None,
              header: str | None = None,
              transport: str = "obd") -> bool:
    """Prueba la conexión con el ELM327 y lista los PIDs soportados."""
    logger.info("--- Probando conexión %s (%s, protocolo=%s) ---",
                "Arduino K-line" if transport == "kline" else "al ELM327",
                f"BLE {ble_addr}" if ble_addr else f"puerto {port or 'auto'}",
                protocol or "auto")
    scanner = OBDScanner(
        port=port, baudrate=baudrate, ble_addr=ble_addr,
        ble_write_uuid=ble_write_uuid or
        "0000fff1-0000-1000-8000-00805f9b34fb",
        ble_notify_uuid=ble_notify_uuid or
        "0000fff1-0000-1000-8000-00805f9b34fb",
        protocol=protocol,
        header=header,
        transport=transport,
    )

    if not scanner.connect():
        logger.error(
            "FALLO OBD. Revisa: vehículo encendido, adaptador emparejado "
            "y puerto correcto (Windows: COMx / Linux-Pi: /dev/rfcomm0). "
            "Con transporte kline: circuito de transistores, pin 7 del "
            "OBD y sketch con comando 'I'.")
        scanner.close()
        return False

    pids = scanner.supported_pids
    logger.info("OK: %d PIDs soportados por el vehículo:", len(pids))
    for name in sorted(pids):
        print(f"    - {name}")

    # Una lectura de muestra para confirmar que responde con datos
    sample = scanner.read_all_supported()
    numeric = [s for s in sample if isinstance(s[1], (int, float))]
    logger.info("Lectura de prueba: %d PIDs respondieron con datos.", len(numeric))

    if transport == "kline" and numeric:
        _report_kline_rate(scanner, len(pids))

    scanner.close()
    return True


def _report_kline_rate(scanner: OBDScanner, n_pids: int,
                       cycles: int = 3) -> None:
    """
    Mide la tasa efectiva del enlace K-line (R3).

    Cronometra ``cycles`` lecturas completas del set configurado y reporta
    los Hz por señal (= ciclos/s, cada ciclo refresca todos los PIDs) y el
    tiempo medio por consulta. Indica el tamaño máximo del set prioritario
    que mantiene >=10 Hz, o el valor real a reportar en la Sección 4.
    """
    docs = 0
    t0 = time.monotonic()
    for _ in range(cycles):
        docs += len(scanner.read_all_supported())
    dt = time.monotonic() - t0
    if dt <= 0 or docs == 0:
        return
    cycle_hz = cycles / dt
    ms_per_query = dt / docs * 1000
    qps = docs / dt
    logger.info(
        "Tasa K-line medida: %.2f ciclos/s sobre %d PIDs "
        "(%.0f ms/consulta, %.1f consultas/s). "
        "Tasa efectiva por señal = %.2f Hz.",
        cycle_hz, n_pids, ms_per_query, qps, cycle_hz)
    if cycle_hz >= 10:
        logger.info("R3 CUMPLE: >=10 Hz con el set configurado (%d PIDs).",
                    n_pids)
    else:
        max_pids = max(1, int(qps / 10))
        logger.warning(
            "R3 NO CUMPLE con %d PIDs: %.1f Hz por señal. Opciones: "
            "(a) fija OBD_PIDS con máx %d PIDs prioritarios "
            "(p.ej. OBD_PIDS=010C,010D) para llegar a >=10 Hz, o "
            "(b) reporta %.1f Hz como valor experimental real en R3.",
            n_pids, cycle_hz, max_pids, cycle_hz)


def check_protocol_scan(port, baudrate, ble_addr,
                        ble_write_uuid, ble_notify_uuid) -> bool:
    """
    Prueba cada protocolo OBD-II (1-9) hasta que el vehículo responda.

    Los clones baratos del ELM327 suelen fallar la autodetección (ATSP0);
    este modo encuentra el protocolo real del carro para ponerlo en
    ``OBD_PROTOCOL`` del .env.
    """
    PROTOCOLS = ["1", "2", "3", "4", "5", "6", "7", "8", "9"]
    print("\nEscaneo de protocolos OBD-II (toma ~1-2 min)...\n")
    for proto in PROTOCOLS:
        print(f"  Probando protocolo {proto} ...", end=" ", flush=True)
        scanner = OBDScanner(
            port=port, baudrate=baudrate, ble_addr=ble_addr,
            ble_write_uuid=ble_write_uuid
            or "0000fff1-0000-1000-8000-00805f9b34fb",
            ble_notify_uuid=ble_notify_uuid
            or "0000fff1-0000-1000-8000-00805f9b34fb",
            protocol=proto,
        )
        try:
            if scanner.connect():
                print("¡CONECTO!")
                logger.info(
                    "Protocolo %s funciona. Pon OBD_PROTOCOL=%s en tu .env",
                    proto, proto)
                scanner.close()
                return True
            print("sin respuesta")
        finally:
            scanner.close()
    logger.error(
        "Ningún protocolo conectó. El adaptador puede ser solo BLE-dummy "
        "(conecta por Bluetooth pero no habla con la ECU), o el carro "
        "necesita el motor andando (no solo switch en ON).")
    return False


def check_ble_at(addr: str,
                 notify_uuid: str = "0000fff1-0000-1000-8000-00805f9b34fb",
                 wait: float = 4.0) -> bool:
    """
    Envía ``ATI`` al adaptador por cada vía posible y muestra lo que responde.

    Muchos clones ELM327 BLE declaran 'write' en fff1 pero en realidad
    escuchan comandos en fff2 (las respuestas siempre llegan por notify
    de fff1). Otros exigen write-with-response. Esta prueba detecta qué
    combinación usa el adaptador real.
    """
    try:
        import asyncio
        from bleak import BleakClient
    except ImportError:
        logger.error("Falta bleak. Instala con: pip install bleak")
        return False

    # (etiqueta, característica de escritura, write-with-response, byte-por-byte)
    # El modo byte-por-byte replica a python-OBD, que hace port.write() de
    # UN carácter a la vez; algunos puentes BLE-UART solo reenvían a la UART
    # el paquete GATT completo y con escrituras de 1 byte el comando se pierde.
    fff1 = "0000fff1-0000-1000-8000-00805f9b34fb"
    fff2 = "0000fff2-0000-1000-8000-00805f9b34fb"
    candidates = [
        ("fff1 write-completo (sin resp)", fff1, False, False),
        ("fff1 byte-por-byte  (sin resp)", fff1, False, True),
        ("fff1 write-completo (con resp)", fff1, True, False),
        ("fff1 byte-por-byte  (con resp)", fff1, True, True),
        ("fff2 write-completo (sin resp)", fff2, False, False),
        ("fff2 write-completo (con resp)", fff2, True, False),
    ]

    async def _test() -> bool:
        rx: list[bytes] = []

        def _on_notify(_char, data: bytearray):
            rx.append(bytes(data))

        logger.info("--- Probando respuesta AT de %s (notify=%s) ---",
                    addr, notify_uuid)
        any_reply = False
        async with BleakClient(addr, timeout=20) as client:
            await client.start_notify(notify_uuid, _on_notify)
            for label, write_uuid, with_response, bytewise in candidates:
                del rx[:]
                try:
                    if bytewise:
                        for byte in b"ATI\r":
                            await client.write_gatt_char(
                                write_uuid, bytes([byte]),
                                response=with_response)
                    else:
                        await client.write_gatt_char(
                            write_uuid, b"ATI\r", response=with_response)
                except Exception as exc:
                    print(f"  {label}: ERROR al escribir: {exc}")
                    continue
                await asyncio.sleep(wait)
                reply = b"".join(rx)
                print(f"  {label}: {reply!r}")
                any_reply |= bool(reply)
        return any_reply

    ok = asyncio.run(_test())
    if ok:
        logger.info(
            "El adaptador respondió. Ajusta OBD_BLE_WRITE_UUID en .env "
            "según la vía que funcionó (o avisa si solo funcionó "
            "write-completo / write-with-response)."
        )
    else:
        logger.error(
            "El adaptador no respondió por ninguna vía. Puede ser un "
            "BLE-dummy (anuncia pero no reenvía al chip ELM327) o que "
            "necesite pairing/bonding para aceptar escrituras GATT."
        )
    return ok


def check_ble_cmd(addr: str, commands: list[str],
                  write_uuid: str = "0000fff1-0000-1000-8000-00805f9b34fb",
                  notify_uuid: str = "0000fff1-0000-1000-8000-00805f9b34fb",
                  wait: float = 4.0) -> bool:
    """
    Envía comandos AT/OBD crudos al adaptador y muestra su respuesta real.

    Útil cuando la ECU no engancha por la vía normal: permite probar
    wake-ups KWP2000 (ATWM), leer la versión real del clon (ATI) o
    lanzar PIDs sueltos (0100) sin la secuencia de init de python-OBD.
    Los comandos se escriben byte-por-byte, como hace python-OBD.
    """
    try:
        import asyncio
        from bleak import BleakClient
    except ImportError:
        logger.error("Falta bleak. Instala con: pip install bleak")
        return False

    async def _run() -> bool:
        rx: list[bytes] = []

        def _on_notify(_char, data: bytearray):
            rx.append(bytes(data))

        any_reply = False
        async with BleakClient(addr, timeout=20) as client:
            await client.start_notify(notify_uuid, _on_notify)
            print(f"\n{len(commands)} comandos -> {addr} "
                  f"(espera {wait:.0f}s c/u)\n")
            for cmd in commands:
                del rx[:]
                for byte in cmd.strip().encode() + b"\r":
                    await client.write_gatt_char(
                        write_uuid, bytes([byte]), response=False)
                await asyncio.sleep(wait)
                reply = b"".join(rx)
                any_reply |= bool(reply)
                print(f"  {cmd:<28} -> {reply!r}")
        return any_reply

    try:
        ok = asyncio.run(_run())
    except Exception as exc:
        logger.error("No se pudo hablar con el adaptador: %s", exc)
        return False
    if not ok:
        logger.error("El adaptador no devolvió nada en %d comandos.",
                     len(commands))
    return ok


def check_ble_scan(timeout: int = 10, connect_name: str = "OBD",
                   target_addr: str | None = None) -> bool:
    """
    Escanea dispositivos BLE cercanos e intenta conectar al adaptador
    para listar sus servicios y características GATT.

    Sirve para confirmar si el adaptador es BLE y obtener los UUIDs
    necesarios para implementar un transporte BLE en el scanner.
    """
    try:
        import asyncio
        from bleak import BleakClient, BleakScanner
    except ImportError:
        logger.error("Falta bleak. Instala con: pip install bleak")
        return False

    async def _scan_and_inspect() -> bool:
        logger.info("--- Escaneando dispositivos BLE (%d s) ---", timeout)
        # bleak >= 3.x devuelve (device, advertisement) con return_adv=True;
        # versiones viejas devuelven solo BLEDevice. Soportamos ambos.
        found: list[tuple] = []
        try:
            adv_map = await BleakScanner.discover(
                timeout=timeout, return_adv=True)
            found = [(d, getattr(a, "rssi", None))
                     for d, a in adv_map.values()]
        except TypeError:
            devices = await BleakScanner.discover(timeout=timeout)
            found = [(d, getattr(d, "rssi", None)) for d in devices]

        if not found:
            logger.error("No se encontró NINGÚN dispositivo BLE. "
                         "¿El adaptador está conectado al carro con switch ON?")
            return False

        target = None
        print("\nDispositivos encontrados:")
        for d, rssi in found:
            marker = ""
            if target_addr and d.address.upper() == target_addr.upper():
                marker = "  <-- objetivo por --ble-addr"
                target = d
            elif d.name and connect_name.upper() in d.name.upper():
                marker = "  <-- posible adaptador OBD"
                target = target or d
            rssi_txt = rssi if rssi is not None else "N/A"
            print(f"    {d.address}  {d.name or '(sin nombre)'}  "
                  f"RSSI={rssi_txt}{marker}")
        print()

        if target is None and target_addr:
            # El objetivo puede no haber anunciado en esta ronda; intentar
            # conexión directa a la MAC de todos modos.
            from bleak import BLEDevice
            target = BLEDevice(target_addr.upper(), name=None,
                               details=None, rssi=0)
            logger.info("MAC %s no anunció; intentando conexión directa.",
                        target_addr)

        if target is None:
            logger.warning(
                "No se vio ningún dispositivo con nombre tipo '%s'. "
                "Si tu adaptador aparece con otro nombre, anota su MAC.",
                connect_name,
            )
            return False

        logger.info("Conectando a %s (%s) para leer servicios GATT...",
                    target.name, target.address)
        try:
            async with BleakClient(target.address, timeout=20) as client:
                print("\nServicios y características del adaptador:")
                for service in client.services:
                    print(f"\n  Service {service.uuid}  ({service.description})")
                    for char in service.characteristics:
                        props = ",".join(char.properties)
                        print(f"      Char {char.uuid}  [{props}]")
        except Exception as exc:
            logger.error("No se pudo conectar por BLE: %s", exc)
            return False

        logger.info(
            "Escaneo BLE OK. Guarda estos UUIDs: serviremos un transporte "
            "BLE usando la característica 'write' para enviar comandos AT "
            "y la 'notify' para recibir respuestas."
        )
        return True

    return asyncio.run(_scan_and_inspect())


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnóstico del sistema OBD2.")
    parser.add_argument("--local", action="store_true",
                        help="solo probar el almacenamiento local")
    parser.add_argument("--obd", action="store_true", help="solo probar el ELM327")
    parser.add_argument("--scan-ble", action="store_true",
                        help="escanear BLE e inspeccionar el adaptador (GATT)")
    parser.add_argument("--scan-protocols", action="store_true",
                        help="probar protocolos OBD 1-9 hasta conectar con la ECU")
    parser.add_argument("--ble-at", action="store_true",
                        help="enviar ATI al adaptador BLE por cada "
                             "característica y mostrar su respuesta")
    parser.add_argument("--ble-cmd", metavar='"CMD;CMD;..."',
                        help="enviar comandos AT/OBD crudos separados por "
                             "';' (p.ej. \"ATZ;ATI;ATSP4;0100\")")
    parser.add_argument("--ble-timeout", type=int, default=10,
                        help="segundos de escaneo BLE (default 10)")
    parser.add_argument("--ble-addr", default=None,
                        help="MAC del adaptador para inspección directa "
                             "(p.ej. A4:C1:38:E1:DD:40)")
    parser.add_argument("--kline", action="store_true",
                        help="probar el puente Arduino K-line: 5-baud "
                             "init + lectura de PIDs (usa OBD_PORT)")
    args = parser.parse_args()

    if args.kline:
        try:
            settings = load_settings()
        except ValueError as exc:
            logger.error("Error de configuración: %s", exc)
            return 1
        ok = check_obd(settings.obd_port, settings.obd_baudrate,
                       transport="kline")
        return 0 if ok else 1

    if args.scan_ble:
        ok = check_ble_scan(timeout=args.ble_timeout,
                            target_addr=args.ble_addr)
        return 0 if ok else 1

    try:
        settings = load_settings()
    except ValueError as exc:
        logger.error("Error de configuración: %s", exc)
        return 1

    if args.ble_at:
        addr = args.ble_addr or settings.obd_ble_addr
        if not addr:
            logger.error(
                "Indica la MAC con --ble-addr o configura OBD_BLE_ADDR "
                "en el .env."
            )
            return 1
        ok = check_ble_at(addr, settings.obd_ble_notify_uuid)
        return 0 if ok else 1

    if args.ble_cmd:
        addr = args.ble_addr or settings.obd_ble_addr
        if not addr:
            logger.error(
                "Indica la MAC con --ble-addr o configura OBD_BLE_ADDR "
                "en el .env")
            return 1
        cmds = [c for c in args.ble_cmd.split(";") if c.strip()]
        if not cmds:
            logger.error("--ble-cmd necesita al menos un comando.")
            return 1
        ok = check_ble_cmd(addr, cmds,
                           settings.obd_ble_write_uuid,
                           settings.obd_ble_notify_uuid)
        return 0 if ok else 1

    if args.scan_protocols:
        ok = check_protocol_scan(
            settings.obd_port, settings.obd_baudrate,
            settings.obd_ble_addr, settings.obd_ble_write_uuid,
            settings.obd_ble_notify_uuid)
        return 0 if ok else 1

    # Si no se especifica nada, se prueba todo
    test_all = not (args.local or args.obd)
    ok = True

    if test_all or args.local:
        ok &= check_local(settings.local_data_file)
    if test_all or args.obd:
        ok &= check_obd(settings.obd_port, settings.obd_baudrate,
                        settings.obd_ble_addr,
                        settings.obd_ble_write_uuid,
                        settings.obd_ble_notify_uuid,
                        protocol=settings.obd_protocol,
                        header=settings.obd_header,
                        transport=settings.obd_transport)

    logger.info("=== Diagnóstico: %s ===", "TODO OK" if ok else "HAY FALLOS")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
