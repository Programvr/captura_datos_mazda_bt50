"""Genera el informe tecnico del sistema OBD-II en PDF (salida: ~/Downloads).

Requiere fpdf2:  pip install fpdf2
Ejecutar:       .venv/Scripts/python.exe tools/informe_tecnico_pdf.py
"""

from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

OUT = Path.home() / "Downloads" / "informe_tecnico_obd2_bt50.pdf"


def _san(t: str) -> str:
    """Aplana caracteres fuera de cp1252 para las fuentes core de fpdf2."""
    rep = {
        "\u2192": "->", "\u2190": "<-", "\u2194": "<->",
        "\u2248": "~", "\u2265": ">=", "\u2264": "<=", "\u2260": "!=",
        "\u2014": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'",
        "\u201c": '"', "\u201d": '"', "\u2026": "...",
        "\u00d7": "x", "\u2500": "-", "\u2550": "=", "\u25cf": "*",
    }
    for k, v in rep.items():
        t = t.replace(k, v)
    return t


class Doc(FPDF):
    def header(self):
        if self.page_no() == 1:
            return
        self.set_font("helvetica", "I", 8)
        self.set_text_color(120)
        self.cell(0, 5, "Informe tecnico - Sistema de captura OBD-II (Mazda BT-50 2015) - IFAC AMEST 2027",
                  new_x="LMARGIN", new_y="NEXT")
        self.set_text_color(0)
        self.ln(1)

    def footer(self):
        self.set_y(-12)
        self.set_font("helvetica", "I", 8)
        self.set_text_color(120)
        self.cell(0, 8, f"Pagina {self.page_no()}/{{nb}}", align="C")
        self.set_text_color(0)


def h1(doc, txt):
    doc.ln(2)
    doc.set_font("helvetica", "B", 14)
    doc.set_fill_color(230, 236, 245)
    doc.multi_cell(0, 7, _san(txt), fill=True, new_x="LMARGIN", new_y="NEXT")
    doc.ln(1)


def h2(doc, txt):
    doc.ln(2)
    doc.set_font("helvetica", "B", 11)
    doc.set_text_color(30, 70, 140)
    doc.multi_cell(0, 6, _san(txt), new_x="LMARGIN", new_y="NEXT")
    doc.set_text_color(0)


def p(doc, txt):
    doc.set_font("helvetica", "", 9.5)
    doc.multi_cell(0, 4.6, _san(txt), new_x="LMARGIN", new_y="NEXT")
    doc.ln(0.5)


def bullets(doc, items):
    doc.set_font("helvetica", "", 9.5)
    for it in items:
        doc.multi_cell(0, 4.6, "  - " + _san(it), new_x="LMARGIN", new_y="NEXT")
    doc.ln(0.5)


def code(doc, txt):
    doc.set_font("courier", "", 8)
    doc.set_fill_color(245, 245, 245)
    doc.multi_cell(0, 4, _san(txt), fill=True, new_x="LMARGIN", new_y="NEXT")
    doc.ln(1)


def table(doc, header, rows, widths):
    doc.set_font("helvetica", "", 8)
    with doc.table(col_widths=widths, text_align="LEFT",
                   headings_style=FontFace(emphasis="BOLD",
                                           fill_color=(220, 228, 240))) as t:
        hr = t.row()
        for c in header:
            hr.cell(_san(c))
        for r in rows:
            tr = t.row()
            for c in r:
                tr.cell(_san(str(c)))
    doc.ln(1)


def build():
    doc = Doc()
    doc.set_auto_page_break(True, 15)
    doc.add_page()

    # ---- Portada -------------------------------------------------------
    doc.set_font("helvetica", "B", 20)
    doc.ln(30)
    doc.multi_cell(0, 10, "Informe Tecnico\nSistema de Captura OBD-II - Motor Diesel",
                   align="C")
    doc.ln(6)
    doc.set_font("helvetica", "", 12)
    doc.cell(0, 7, "Proyecto: IFAC AMEST 2027", align="C", new_x="LMARGIN", new_y="NEXT")
    doc.cell(0, 7, "Vehiculo: Mazda BT-50 2015 (diesel)", align="C", new_x="LMARGIN", new_y="NEXT")
    doc.cell(0, 7, "Fecha de auditoria: 23-nov-2026", align="C", new_x="LMARGIN", new_y="NEXT")
    doc.ln(8)
    p(doc, "Nota de auditoria: todo el contenido se verifico contra el estado real de los "
           "archivos al 23-nov-2026. Los puntos no confirmables aparecen marcados como "
           "[a confirmar] en lugar de inventarse.")

    # ---- 1. Contexto ---------------------------------------------------
    h1(doc, "1. CONTEXTO Y ALCANCE GLOBAL")
    h2(doc, "1.1 Objetivo del sistema")
    p(doc, "Adquisicion en tiempo casi real de variables dinamicas de un motor diesel "
           "mediante el puerto de diagnostico OBD-II de un Mazda BT-50 2015 "
           "(vehicle_id = mazda_bt50_2015), para alimentar un gemelo digital / modelo de "
           "reproduccion (FMI 2.0) destinado a la investigacion del paper IFAC AMEST 2027. "
           "El sistema cubre la cadena completa: captura -> persistencia -> visualizacion "
           "-> exportacion -> empaquetado FMU.")
    h2(doc, "1.2 Arquitectura general")
    code(doc,
         "Mazda BT-50 2015 (ECU diesel, CAN ISO 15765-4)\n"
         "      |  OBD-II Mode 01 (polling)\n"
         "      v\n"
         "Adaptador ELM327 (clon) -- BLE GATT (servicio fff0, UART virtual)\n"
         "      |  ble:// URL (handler pyserial propio)\n"
         "      v\n"
         "captura_datos_mazda_bt50:\n"
         "  OBDScanner -> CaptureService -> LocalReadingRepository\n"
         "       -> append data/readings_local.jsonl (espejo local)\n"
         "      | tail-read cada 0.5 s\n"
         "      v\n"
         "obd2_dashboard (Flet): RealtimeView + HistoryView\n"
         "  [CSV] -> Downloads/   [FMU btn] -> subprocess\n"
         "      v\n"
         "obd2_simulacion: build_fmu.py\n"
         "  JSONL -> CSV ancha -> modelDescription.xml -> zip\n"
         "  -> OBDReplay.fmu -> Downloads/ -> MATLAB/Simulink (FMI 2.0 CS)")
    bullets(doc, [
        "Hardware: laptop Windows + adaptador ELM327 BLE; vehiculo Mazda BT-50 2015 diesel "
        "[a confirmar: codigo exacto de motor].",
        "Software: Python 3.13 (venv), python-OBD 0.7.3, pyserial 3.5, bleak 0.22.3, "
        "Flet, matplotlib 3.11.2, grpcio 1.85.3, protobuf 7.36.2, fmpy 0.3.32.",
        "BD: MongoDB Atlas quedo OPCIONAL (MONGO_URI vacio = modo local). La fuente de "
        "verdad operativa es el JSONL local.",
        "Comunicacion: OBD-II sobre CAN 11-bit/500 kbps (protocolo '6' en el ciclo de "
        "autodeteccion), header 7DF broadcast.",
    ])
    h2(doc, "1.3 Modulos y archivos (inventario)")
    table(doc,
          ["Proyecto", "Archivo", "Funcion"],
          [
           ["captura", "src/main.py", "Entrada: load_settings() -> CaptureService.start()"],
           ["captura", "src/config/settings.py", "Dataclass Settings + parseo .env "
            "(OBD_PIDS, OBD_ONLY_PIDS, OBD_EXCLUDE_PIDS)"],
           ["captura", "src/obd/scanner.py", "Capa ELM327: conexion COM/BLE/K-line, "
            "descubrimiento de PIDs, polling por niveles, reconexion"],
           ["captura", "src/obd/serial_handlers.py", "Handler ble:// para "
            "serial_for_url (puente GATT->pyserial)"],
           ["captura", "src/obd/kline.py", "Transporte Arduino K-line ISO 9141-2 "
            "(vehiculos antiguos; no usado en el BT-50)"],
           ["captura", "src/models/reading.py", "OBDReading: documento de un ciclo "
            "(timestamp UTC + readings + units)"],
           ["captura", "src/repositories/local_repository.py", "Buffer -> append JSONL; "
            "flush, delete_all, count"],
           ["captura", "src/services/capture_service.py", "Orquestador: loop, reconexion, "
            "filtro de caidas, batch flush"],
           ["captura", "src/live_plots.py", "Graficador matplotlib incremental "
            "(PID/sesion seleccionables, rejilla multi-PID)"],
           ["captura", ".env / requirements.txt / README.md", "Configuracion y "
            "dependencias"],
           ["dashboard", "app/main.py", "Flet app: instancia repo + RealtimeView"],
           ["dashboard", "app/config.py", "Settings del dashboard (MONGO_URI opcional, "
            "LOCAL_DATA_FILE, POLL_SECONDS)"],
           ["dashboard", "app/repository.py", "Lectura Mongo o JSONL; _tail_line/"
            "_local_latest leen solo la cola del archivo"],
           ["dashboard", "app/views/realtime.py", "Tacometros en vivo, retencion de "
            "ultimo valor, filtro de dips, export CSV->Downloads, boton FMU"],
           ["dashboard", "app/views/history.py", "Grafica de linea por PID y ventana "
            "temporal"],
           ["dashboard", "app/pid_meta.py", "Metadatos de PID (nombre EN, unidad, "
            "rango, icono)"],
           ["dashboard", "matlab/", "Ruta alternativa heredada para generar FMU desde "
            "MATLAB [a confirmar vigencia]"],
           ["simulacion", "build_fmu.py", "CLI: JSONL/CSV -> OBDReplay.fmu (FMI 2.0 "
            "Co-Sim, backend UniFMU+Python)"],
           ["simulacion", "data_sources.py", "from_jsonl, write_wide_csv, csv_columns"],
           ["simulacion", "test_fmu.py", "Simula el FMU con fmpy"],
           ["simulacion", "fmu_work/obd_replay/", "Scaffold UniFMU (binarios + "
            "resources/model.py, obd.csv, launch.toml)"],
           ["simulacion", "matlab/", "build_obd_model.m / export_obd_fmu.m "
            "(ruta B: FMU nativo desde Simulink)"],
          ],
          [25, 55, 105])

    # ---- 2. Cronologia -------------------------------------------------
    h1(doc, "2. HISTORIAL CRONOLOGICO DE COLABORACION")
    p(doc, "Reconstruccion del trabajo realizado en sesion (el proyecto base -captura->"
           "JSONL, dashboard Flet, proyectos anteriores analogos- ya existia):")
    bullets(doc, [
        "1. Graficador offline: se creo src/live_plots.py (matplotlib, lectura "
        "incremental del JSONL, selector de PID y sesion, rejilla multi-PID) + "
        "matplotlib en requirements + documentacion en README.",
        "2. Dashboard desacoplado de Mongo: app/repository.py se rehizo para modo "
        "local - MONGO_URI vacio -> leer solo readings_local.jsonl; _local_latest "
        "optimizado con lectura de solo la cola del archivo para no reescanearlo cada "
        "0.5 s. app/config.py agrego LOCAL_DATA_FILE.",
        "3. Limpiezas de datos: el usuario pidio vaciar el JSONL para nuevas capturas "
        "en 6 ocasiones (198, 35, 18, 6, 129 y 185 lecturas eliminadas) via "
        "LocalReadingRepository.delete_all(), verificando count()==0.",
        "4. Caidas a cero en los relojes: lecturas falsas (rpm->0 por un ciclo) - "
        "reproducidas tambien en otros escaneres, o sea comportamiento del adaptador/"
        "ECU, no del codigo. Primera solucion: retencion de ultimo valor en el "
        "dashboard (los None ya no borran el dato mostrado).",
        "5. Glitches persistian en el archivo: se agrego el filtro de caida de un "
        "ciclo (_DIP_FRACTION, ajustado a 0.4) en DOS capas: capture_service.py (antes "
        "de escribir) y realtime.py (antes de mostrar). Una bajada >40% del ultimo "
        "valor se retiene un ciclo en _pending_dip; si el siguiente confirma el nivel "
        "bajo se acepta (caida real, 1 ciclo de retardo); si rebota, era glitch y se "
        "descarta. Verificado con secuencias simuladas (1331->None->1540).",
        "6. 'Capturar todos los PIDs': se desactivo OBD_ONLY_PIDS. Consecuencia: el "
        "ciclo subio a ~6-8 s (~30 consultas BLE a ~0.2 s c/u) y el dashboard se veia "
        "congelado.",
        "7. Umbral 'stale': se paso de ~10 s a _STALE_SECONDS = 120 s - el estado "
        "verde persiste mientras el ultimo doc tenga < 2 min.",
        "8. UI en ingles: pid_meta.py traducido (es->en, es_name()->display_name()), "
        "realtime.py, history.py y titulo de main.py.",
        "9. Recuperar velocidad sin perder variables: polling por niveles en "
        "read_all_supported(): (a) hot = OBD_PIDS cada ciclo; (b) bulk = respondidos "
        "no prioritarios rotando en ventanas de _BULK_CHUNK=5; (c) warm/cold = "
        "descubrimiento con presupuesto _MAX_PROBES=5. Simulacion con 32 PIDs: 12 "
        "consultas/ciclo, cobertura total del bulk en ~5 ciclos.",
        "10. Recorte deliberado: el usuario pidio quitar SPEED, FUEL_LEVEL y 'lo del "
        "kilometraje'. Se creo OBD_EXCLUDE_PIDS (nueva opcion en settings.py, filtrado "
        "en connect() con prioridad sobre only/priority) = SPEED, FUEL_LEVEL, "
        "FUEL_RATE, DISTANCE_SINCE_DTC_CLEAR, DISTANCE_WITH_MIL, TIME_SINCE_DTC_CLEAR.",
        "11. Set fijo de ~12 variables -> OBD_ONLY_PIDS reactivado; luego se "
        "eliminaron TIMING_ADVANCE, SHORT_FUEL_TRIM_1, RELATIVE_THROTTLE_POS, O2_B1S1; "
        "y 2 sustituciones pedidas (COMMANDED_EQUIV_RATIO -> FUEL_RAIL_PRESSURE_DIRECT "
        "PID 0x23; THROTTLE_POS -> INTAKE_TEMP PID 0x0F). Set final: 8 PIDs.",
        "12. Boton FMU en el dashboard: realtime.py gano _on_fmu/_build_fmu/"
        "_run_fmu_build (subprocess a obd2_simulacion/build_fmu.py, timeout 300 s) "
        "que copia OBDReplay.fmu a Downloads/; el export CSV tambien paso de exports/ "
        "a Downloads/. Verificado E2E: 244 lecturas -> FMU de 26 MB en Downloads.",
        "13. Bug - el FMU leia el proyecto equivocado: build_fmu.py tenia "
        "DEFAULT_JSONL apuntando a captura_datos_obd2 y el .env del dashboard no "
        "tenia LOCAL_DATA_FILE (-> no se pasaba --local). Correccion triple: "
        "LOCAL_DATA_FILE explicito en .env, DEFAULT_JSONL repuntado al Mazda, y "
        "_run_fmu_build pasa SIEMPRE --local con fallback a repo._local_mirror.",
        "14. Interprete del FMU: el venv del Mazda no tenia grpcio/protobuf (los "
        "necesita el backend del FMU en runtime via launch.toml). Se instalaron "
        "grpcio 1.85.3, protobuf 7.36.2, fmpy 0.3.32 en captura_datos_mazda_bt50/"
        ".venv, _FMU_PYTHON repuntado, FMU reconstruido - launch.toml quedo "
        "registrando el venv del Mazda; captura_datos_obd2 quedo fuera de la cadena.",
        "15. Viabilidad Raspberry Pi: analisis consultivo - recomendada Pi 5 4 GB "
        "(o Zero 2 W solo-captura); dashboard en modo web; riesgo de desgaste de "
        "microSD por escritura continua del JSONL.",
    ])
    p(doc, "Descartado en el camino: filtro de 'solo ceros exactos' (insuficiente: los "
           "glitches eran parciales), etiquetas en espanol, escritura a exports/, venv "
           "de captura_datos_obd2 como interprete del FMU, modo 'todos los PIDs cada "
           "ciclo' (demasiado lento por BLE).")

    # ---- 3. Codigo definitivo ------------------------------------------
    h1(doc, "3. EXPLICACION DEL CODIGO DEFINITIVO")
    h2(doc, "3.1 captura_datos_mazda_bt50/src/obd/scanner.py (601 lineas)")
    p(doc, "Proposito: encapsula el ELM327. El resto del sistema solo ve connect(), "
           "read_all_supported(), is_connected(), close(). Dependencias: obd==0.7.3, "
           "pyserial==3.5, bleak==0.22.3 (via handler ble://).")
    bullets(doc, [
        "L25-57 _EXTRA_PIDS (26 nombres): PIDs modo-01 consultados siempre aunque el "
        "bitmap 0100 falle - los gateways que no reportan bitmap igual responden "
        "consultas directas.",
        "L62-74 constantes de descubrimiento: _DISCOVERY_EVERY=3/_DISCOVERY_CHUNK=3 "
        "(sondeo frio cada 3 ciclos, de a 3), _WARM_CHUNK=4/_WARM_MAX_MISSES=8 "
        "(sondeo tibio por ciclo, degradacion tras 8 fallos), _MAX_PROBES=5 (tope: "
        "cada sonda muerta cuesta ~0.5-1 s).",
        "L82 _BULK_CHUNK=5: ventana de rotacion del nivel respondido-no-prioritario.",
        "L89-90 presupuesto temporal: _EMPTY_CYCLE_SECONDS=30/_MAX_CYCLE_SECONDS=60 - "
        "aborta el ciclo si el enlace quedo zombie (cada query muere en ~10 s).",
        "L95 _PID_CACHE (.pid_cache.json): persiste PIDs que respondieron entre "
        "corridas - la ECU contesta en rafagas cortas.",
        "L101-106 _SEED_WARM_PIDS (15): sondeados 'tibios' desde el arranque aunque "
        "nunca hayan respondido; no se escriben al cache.",
        "L109-110 UUIDs GATT fff1 (write/notify) del servicio fff0 tipico de clones "
        "ELM327 BLE.",
        "L117 _AUTO_PROTO_CYCLE=(None,'3','4','5','6'): rotacion de protocolo cuando "
        "OBD_PROTOCOL esta vacio - auto, ISO 9141-2, KWP2000 5-baud, KWP2000 fast, "
        "CAN 11/500. Cada reconexion prueba el siguiente.",
        "__init__ (L133-202): parametros port, baudrate, ble_addr, ble_write_uuid, "
        "ble_notify_uuid, protocol, header, priority_pids, only_pids, exclude_pids, "
        "transport. _exclude_pids tiene prioridad sobre priority/only. Estado: "
        "_responsive, _persistent, _warm_set, _warm_misses, punteros rotativos "
        "_discovery_pos/_warm_pos/_bulk_pos, _auto_proto_idx.",
        "connect() (~L220-348): _supported_commands = bitmap del vehiculo + "
        "prioritarios forzados + _EXTRA_PIDS; aplica exclusion (L285-296) y modo only "
        "(L298-315, siembra como respondidos). Despues, prueba de vida: 2 intentos de "
        "ELM_VOLTAGE (comando AT que responde el adaptador sin CAN); si ni eso "
        "contesta -> enlace zombie -> close() y False.",
        "_connect_kline() (L350-390): transporte alternativo Arduino K-line (5-baud "
        "init); arma lista sin bitmap y sin comandos AT.",
        "read_all_supported() (L407-547): (a) _WRITE_COMMANDS nunca se consultan "
        "(CLEAR_DTC) - seguridad; (b) divide en known (_responsive) y rest; (c) hot = "
        "known interseccion priority_pids, bulk = resto; (d) comandos AT primero, "
        "tibios primero en rest; (e) rotacion bulk de _BULK_CHUNK=5/ciclo con "
        "wrap-around; (f) warm rotativo _WARM_CHUNK y cold _DISCOVERY_CHUNK cada "
        "_DISCOVERY_EVERY ciclos, con budget = _MAX_PROBES - len(window) [el bulk "
        "tambien consume presupuesto]; (g) salida temprana: aborta con >=8 nulos "
        "seguidos, o >30 s sin respuestas, o >60 s totales; (h) query(command, "
        "force=True) para no usar el cache de python-OBD; (i) por respuesta valida: "
        "resetea _warm_misses, marca _responsive/_persistent, extrae magnitude/units "
        "del pint.Quantity.",
        "_resolve_portstr() (L549-567): BLE -> URL ble://MAC?w=uuid&n=uuid[&sh=header] "
        "registrando el handler en serial.protocol_handler_packages; sin BLE -> "
        "puerto COM.",
        "_get_vin() (L569-577): VIN best-effort para el log.",
        "close() (L582-589): persiste _persistent a .pid_cache.json y libera el "
        "puerto.",
    ])
    h2(doc, "3.2 src/services/capture_service.py (169 lineas)")
    bullets(doc, [
        "RECONNECT_DELAY=5 s; _DIP_FRACTION=0.4 con comentario que documenta el "
        "patron del glitch.",
        "__init__: cablea OBDScanner con los 9 parametros de settings + "
        "LocalReadingRepository(path=local_data_file); estado _last_values y "
        "_pending_dip por PID.",
        "start(): ping() de escritura, session_id = uuid4().hex[:12] (agrupa un "
        "viaje/ensayo), try/except KeyboardInterrupt -> _shutdown().",
        "_capture_loop(): si desconectado -> _try_reconnect() con pausa de 5 s. Cada "
        "ciclo construye la lectura; 2 ciclos vacios consecutivos -> scanner.close() "
        "(la sesion diagnostica murio aunque el status diga CAR_CONNECTED). "
        "buffer >= batch_size -> flush() (con BATCH_SIZE=1 = escritura inmediata). "
        "sleep(sample_interval=0.2 s) entre ciclos.",
        "_build_reading() (L130-159) - filtro de dips: solo sobre valores numericos "
        "positivos previos; si value <= last*(1-0.4) y no hay pendiente -> guarda en "
        "_pending_dip y continue (no se escribe); si habia pendiente -> el nivel se "
        "confirmo -> se acepta; en cualquier otro caso actualiza _last_values.",
    ])
    h2(doc, "3.3 src/models/reading.py (87 lineas)")
    p(doc, "Dataclass OBDReading: session_id, vehicle_id, timestamp (UTC, "
           "datetime.now(timezone.utc)), readings, units. add(): ignora None y "
           "no-numericos; clave en minusculas; float(value) (un 0.0 legitimo si se "
           "escribe - los ceros falsos se filtran antes). to_document(): dict listo "
           "para JSONL. is_empty(): sin readings.")
    h2(doc, "3.4 src/repositories/local_repository.py")
    p(doc, "Buffer en memoria -> append_many al JSONL en flush(); buffer_size(), "
           "delete_all() (vacia archivo), count(), close(). Una linea = un documento "
           "OBDReading.")
    h2(doc, "3.5 src/config/settings.py + .env definitivo")
    p(doc, "Dataclass Settings (frozen): transporte, conexion, protocolo, obd_pids "
           "(hot), obd_only_pids (modo exclusivo), obd_exclude_pids (blacklist), "
           "local_data_file, sample_interval, vehicle_id, batch_size. "
           "_parse_pid_list: 'A,B' -> tupla en mayusculas, None si vacia.")
    table(doc, ["Clave .env", "Valor"], [
        ["OBD_TRANSPORT", "obd"],
        ["OBD_PORT", "vacio (sin COM -> BLE)"],
        ["OBD_BAUDRATE", "38400"],
        ["OBD_BLE_ADDR", "81:23:45:67:89:BA [a confirmar MAC real del adaptador]"],
        ["OBD_BLE_WRITE/NOTIFY_UUID", "0000fff1-0000-1000-8000-00805f9b34fb"],
        ["OBD_PROTOCOL", "vacio -> rotacion _AUTO_PROTO_CYCLE"],
        ["OBD_HEADER", "vacio -> broadcast 7DF"],
        ["OBD_PIDS", "RPM,INTAKE_TEMP,ACCELERATOR_POS_D,INTAKE_PRESSURE,"
         "ENGINE_LOAD,MAF,FUEL_RAIL_PRESSURE_DIRECT,COOLANT_TEMP"],
        ["OBD_EXCLUDE_PIDS", "SPEED,FUEL_LEVEL,FUEL_RATE,DISTANCE_SINCE_DTC_CLEAR,"
         "DISTANCE_WITH_MIL,TIME_SINCE_DTC_CLEAR"],
        ["OBD_ONLY_PIDS", "ACTIVO = mismos 8 de OBD_PIDS"],
        ["MONGO_URI", "plantilla sin editar -> modo local"],
        ["MONGO_DB_NAME / MONGO_COLLECTION", "obd2_bt50 / readings"],
        ["SAMPLE_INTERVAL_SECONDS", "0.2"],
        ["VEHICLE_ID", "mazda_bt50_2015"],
        ["BATCH_SIZE", "1"],
    ], [70, 115])
    h2(doc, "3.6 src/live_plots.py")
    p(doc, "Graficador independiente: lee el JSONL incrementalmente, selector de "
           "session_id y PIDs, rejilla de subplots matplotlib.")
    h2(doc, "3.7 obd2_dashboard (Flet)")
    bullets(doc, [
        "config.py: MONGO_URI opcional (plantilla con 'xxxxx' -> None = local), "
        "LOCAL_DATA_FILE, POLL_SECONDS.",
        "repository.py: DEFAULT_LOCAL_MIRROR = JSONL del Mazda; ping(), "
        "get_history(minutes, limit), numeric_pids(), series(), _tail_line()/"
        "_local_latest() (parseo de la ultima linea completa leyendo el final del "
        "archivo).",
        "views/realtime.py: constantes _PID_PRIORITY, _RECENT_DOCS=500, "
        "_EXPORT_DOCS=5000, _STALE_SECONDS=120, _DIP_FRACTION=0.4, "
        "_DOWNLOADS=~/Downloads, _FMU_BUILD, _FMU_PYTHON (venv del Mazda), "
        "_FMU_TIMEOUT_S=300. _values/_units persisten; _pending_dip replica el "
        "filtro; _last_doc se conserva en fallos del repo. Tarjetas con opacidad "
        "0.45 si stale. Export CSV: obd_YYYYMMDD_HHMMSS.csv en Downloads + "
        "snackbar. Boton FMU (_run_fmu_build): subprocess [_FMU_PYTHON, "
        "build_fmu.py, --source local, --local <jsonl>], timeout 300 s, copia "
        "OBDReplay.fmu -> Downloads.",
        "views/history.py: dropdown de ventana (15 min - 24 h / ultimos 2000 docs), "
        "LineChart con ejes formateados, stats min/avg/max - en ingles.",
        "pid_meta.py: meta_for() clave 'en' + display_name(); iconos y rangos por "
        "PID.",
        "main.py: titulo 'Mazda BT-50 - Live Dashboard', tema oscuro, RealtimeView("
        "repo, poll_seconds, local_file=settings.local_data_file).",
    ])
    h2(doc, "3.8 obd2_simulacion")
    bullets(doc, [
        "build_fmu.py: stage_csv (--source local -> from_jsonl -> write_wide_csv -> "
        "copia a resources/obd.csv) -> write_model_description (un ScalarVariable "
        "Real output por columna PID, nuevo GUID) -> write_launch_toml (registra "
        "sys.executable del build) -> pack_fmu (zip OBDReplay.fmu).",
        "data_sources.py: from_jsonl (tolera lineas corruptas, parsea ISO), "
        "write_wide_csv (columnas ordenadas, timestamp 'YYYY-MM-DD HH:MM:SS'), "
        "csv_columns.",
        "fmu_work/obd_replay/: binarios UniFMU + resources/{model.py, obd.csv, "
        "launch.toml}; launch.toml registrado con el python del venv del Mazda.",
        "test_fmu.py: verificacion con fmpy.",
    ])

    # ---- 4. Protocolo --------------------------------------------------
    h1(doc, "4. PROTOCOLO DE COMUNICACION Y CAPTURA DE DATOS")
    p(doc, "Pila: OBD-II Modo 01 sobre CAN ISO 15765-4 11-bit/500 kbps (protocolo '6' "
           "del ciclo de autodeteccion; el BT-50 2015 es CAN, no K-line). Header "
           "funcional 7DF (broadcast). Transporte fisico: BLE GATT (servicio fff0, "
           "caracteristicas fff1 write/notify) emulando UART - adaptador clon ELM327.")
    p(doc, "Semantica de consulta: query(force=True) por PID; las respuestas llegan "
           "como pint.Quantity -> magnitude + units.")
    h2(doc, "Set de variables definitivo (modo only, 8 PIDs/ciclo)")
    table(doc, ["PID (python-OBD)", "PID hex", "Variable", "Unidad tipica"], [
        ["RPM", "0x0C", "Regimen cigueñal (= senal CKP)", "rpm"],
        ["ACCELERATOR_POS_D", "0x49", "Posicion pedal acelerador D", "%"],
        ["INTAKE_PRESSURE", "0x0B", "Presion colector (MAP)", "kPa"],
        ["INTAKE_TEMP", "0x0F", "Temperatura aire admision", "degC"],
        ["ENGINE_LOAD", "0x04", "Carga calculada", "%"],
        ["MAF", "0x10", "Flujo masico de aire", "g/s"],
        ["FUEL_RAIL_PRESSURE_DIRECT", "0x23", "Presion riel combustible (diesel, "
         "alta presion)", "MPa/kPa [a confirmar escala del decoder]"],
        ["COOLANT_TEMP", "0x05", "Temperatura refrigerante", "degC"],
    ], [55, 20, 80, 35])
    bullets(doc, [
        "Excluidas permanentemente: SPEED, FUEL_LEVEL, FUEL_RATE, "
        "DISTANCE_SINCE_DTC_CLEAR, DISTANCE_WITH_MIL, TIME_SINCE_DTC_CLEAR.",
        "CKP: no existe PID estandar; RPM es la senal derivada del CKP - documentado "
        "asi para el paper.",
        "Cadencia: sample_interval=0.2 s de pausa + tiempo de consultas (~1.5-2 s "
        "con 8 PIDs por BLE) -> ciclo efectivo ~1.7-2.2 s [estimado; medir para el "
        "paper]. BATCH_SIZE=1 -> cada ciclo persiste a disco.",
        "Timestamps: datetime.now(timezone.utc) del PC al construir la lectura; NO "
        "hay sincronizacion con reloj de ECU - las variables del mismo doc comparten "
        "timestamp aunque se consultaron en serie (sesgo ~0.2 s entre la primera y "
        "la ultima consulta del ciclo - declarar en metodologia).",
        "Esquema JSONL: {session_id(12 hex), vehicle_id, timestamp ISO8601, "
        "readings{pid: float}, units{pid: str}}.",
    ])

    # ---- 5. Decisiones -------------------------------------------------
    h1(doc, "5. DECISIONES TECNICAS Y JUSTIFICACIONES")
    table(doc, ["Decision", "Justificacion", "Trade-off"], [
        ["JSONL local como fuente de verdad", "Sin dependencia de internet en el "
         "carro; Mongo quedo opcional", "Sin BD central; el archivo crece sin "
         "limite"],
        ["BATCH_SIZE=1", "El dashboard lee el archivo casi en vivo; batch mayor "
         "metia latencia artificial", "Mas syscalls de escritura (despreciable)"],
        ["Polling por niveles (hot/bulk/warm/cold)", "Cada query BLE cuesta ~0.2 s; "
         "consultar ~30 PIDs tardaba 6-8 s", "Los PIDs lentos refrescan cada N "
         "ciclos - aceptable para variables cuasiestaticas"],
        ["OBD_ONLY_PIDS con 8 PIDs", "Priorizar latencia de las 8 variables clave "
         "sobre cobertura", "Se deja de capturar el resto mientras este activo - "
         "flag reversible"],
        ["OBD_EXCLUDE_PIDS", "Quitar variables sin interes (velocidad, combustible, "
         "kilometraje) en vez de recortar el hot-set", "Lista manual; si el paper "
         "necesita SPEED habra que reactivarlo"],
        ["Filtro _DIP_FRACTION=0.4 en 2 capas", "Los glitches ELM327 eran caidas "
         "parciales (1331->680->1540) no solo ceros", "Una caida real >40% entra "
         "con 1 ciclo de retardo"],
        ["_STALE_SECONDS=120", "Pedido del usuario: dashboard 'verde' salvo 2 min "
         "sin datos", "Un corte real tarda hasta 2 min en reflejarse"],
        ["force=True en query", "python-OBD cachea respuestas; sin force las "
         "lecturas podrian repetirse", "Ninguno apreciable"],
        ["Reconexion por 2 ciclos vacios + prueba AT", "El status puede decir "
         "CAR_CONNECTED con sesion muerta; AT responde el propio adaptador",
         "Reconexion cuesta unos segundos de datos perdidos"],
        ["Subprocess para el FMU + interprete del venv del capturador", "build_fmu."
         "py registra sys.executable en launch.toml; ese Python necesita grpcio/"
         "protobuf", "El FMU queda anclado a esa ruta de venv"],
        ["Tail-read del JSONL en dashboard", "'latest' cada 0.5 s sin reescanear el "
         "archivo", "Solo sirve para 'ultimo'; get_history si lee el archivo"],
        ["Handler ble:// propio", "pyserial no habla GATT; los clones BLE no crean "
         "puerto COM", "Dependencia del UUID fff1 especifico de clones"],
    ], [55, 75, 55])

    # ---- 6. Descartados / pendientes ------------------------------------
    h1(doc, "6. ELEMENTOS DESCARTADOS O PENDIENTES")
    h2(doc, "Descartados")
    bullets(doc, [
        "Filtro de 'solo ceros' -> insuficiente (glitches parciales).",
        "Captura de todos los PIDs cada ciclo -> demasiado lenta por BLE (se "
        "mantiene disponible comentando OBD_ONLY_PIDS).",
        "OBD_ONLY_PIDS con 12 PIDs -> el usuario recorto a 8.",
        "COMMANDED_EQUIV_RATIO y THROTTLE_POS -> sustituidos por "
        "FUEL_RAIL_PRESSURE_DIRECT e INTAKE_TEMP.",
        "Escritura CSV a exports/ -> ahora ~/Downloads.",
        "Venv de captura_datos_obd2 para el FMU -> migrado al venv del Mazda.",
        "Etiquetas en espanol -> ingles.",
    ])
    h2(doc, "Pendientes / deuda tecnica")
    bullets(doc, [
        "Rotacion del JSONL (propuesta, no implementada): el archivo crece ~1.5 MB/h "
        "sin limite - riesgo en despliegue Raspberry Pi.",
        "launch.toml anclado a ruta absoluta del venv - mover el proyecto rompe el "
        "runtime del FMU.",
        "Sesgo temporal intra-ciclo (~0.2 s entre la 1a y ultima query) - "
        "documentar, no corregido.",
        "obd2_dashboard/matlab/ y obd2_simulacion/matlab/ son rutas alternativas no "
        "auditadas en esta sesion.",
        "OBD_BLE_ADDR tiene forma de MAC plantilla [a confirmar].",
        "Despliegue en Raspberry Pi: analizado, no implementado.",
    ])
    h2(doc, "Riesgos para reproducibilidad")
    p(doc, "Latencia variable del clon ELM327 (timeouts intermitentes), dependencia "
           "del GATT fff1 especifico del adaptador, el filtro de dips altera "
           "levemente la senal (1 ciclo en caidas reales >40%), y el modo only deja "
           "de capturar variables que podrian necesitarse a posteriori.")

    # ---- 7. Trazabilidad -----------------------------------------------
    h1(doc, "7. TRAZABILIDAD PARA EL PAPER IFAC AMEST 2027")
    bullets(doc, [
        "Metodologia: el polling por niveles, el filtro de glitches de un ciclo con "
        "confirmacion, el esquema JSONL con session_id por ensayo y la arquitectura "
        "JSONL->CSV->FMU son describibles como 'cadena de adquisicion robusta sobre "
        "diagnostico vehicular estandar'.",
        "Figuras/tablas derivables: (a) tabla de los 8 PIDs con PID hex y unidades; "
        "(b) series RPM/MAP/acelerador/MAF vs tiempo desde live_plots.py o el CSV "
        "export; (c) diagrama de arquitectura (seccion 1.2); (d) tabla de latencias: "
        "ciclo ~2 s con 8 PIDs vs ~6-8 s con todos (medir para datos reales).",
        "A declarar: vehiculo Mazda BT-50 2015 [codigo de motor - a confirmar], "
        "adaptador ELM327 clon BLE, obd==0.7.3, pyserial==3.5, bleak==0.22.3, flet, "
        "matplotlib==3.11.2, grpcio==1.85.3, protobuf==7.36.2, fmpy==0.3.32, Python "
        "3.13, Windows; FMI 2.0 Co-Simulation (UniFMU backend Python-gRPC); "
        "protocolo CAN ISO 15765-4 11/500k, header 7DF.",
        "Reproducibilidad: fijar requirements.txt con versiones congeladas (hoy pin "
        "por rango - recomendado un pip freeze > requirements-freeze.txt); "
        "documentar .env completo (excepto credenciales); el session_id identifica "
        "cada ensayo; registrar hora UTC del PC; el FMU depende de launch.toml - "
        "documentar ruta del venv o regenerar en la maquina de simulacion.",
        "Advertencia metodologica honesta: el filtro de dips modifica el dataset "
        "(suprime caidas de 1 ciclo) - declararlo; alternativa: capturar sin filtro "
        "y aplicarlo en post-proceso si el paper requiere datos crudos.",
    ])

    # ---- 8. Resumen ----------------------------------------------------
    h1(doc, "8. RESUMEN CONSOLIDADO - QUE QUEDO DEFINITIVO")
    bullets(doc, [
        "Configuracion de captura activa (.env del capturador): transporte obd "
        "(BLE), 38400 baud, UUIDs fff1, protocolo/header auto, SAMPLE_INTERVAL=0.2 "
        "s, BATCH_SIZE=1, VEHICLE_ID=mazda_bt50_2015, OBD_ONLY_PIDS = 8 PIDs "
        "activos, OBD_EXCLUDE_PIDS = 6 PIDs vetados.",
        "Set de variables capturadas: RPM, INTAKE_TEMP, ACCELERATOR_POS_D, "
        "INTAKE_PRESSURE, ENGINE_LOAD, MAF, FUEL_RAIL_PRESSURE_DIRECT, COOLANT_TEMP "
        "- ~2 s/ciclo.",
        "Pipeline: ELM327 BLE -> OBDScanner (polling por niveles, reconexion, "
        "zombie-check AT) -> CaptureService (dip-filter 40%, session UUID) -> "
        "readings_local.jsonl -> dashboard Flet (tacometros, stale 120 s, "
        "CSV->Downloads) -> build_fmu.py -> OBDReplay.fmu (FMI 2.0) -> Downloads "
        "-> Simulink.",
        "Dependencias fijadas en el venv del capturador: obd 0.7.3, pyserial 3.5, "
        "bleak 0.22.3, python-dotenv 1.2.4, pymongo 4.20.1, matplotlib 3.11.2, "
        "grpcio 1.85.3, protobuf 7.36.2, fmpy 0.3.32.",
    ])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.output(str(OUT))
    print(f"PDF generado: {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    build()
