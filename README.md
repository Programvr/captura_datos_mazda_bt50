# Captura de Datos OBD-II → Archivo local (JSONL)

Sistema en Python que lee **todos los PIDs soportados** por tu vehículo a través
de un escáner **ELM327 Bluetooth** y los guarda en un archivo local
`data/readings_local.jsonl` (JSON Lines: una lectura por línea), con formato
listo para que otro programa los grafique.

## Arquitectura

```
captura_datos_obd2/
├── .env                    # Tu configuración (NO se sube a git)
├── .env.example            # Plantilla de configuración
├── requirements.txt
├── src/
│   ├── main.py             # Punto de entrada: python -m src.main
│   ├── config/settings.py  # Lee el .env y valida configuración
│   ├── models/reading.py   # Modelo OBDReading (documento JSONL)
│   ├── obd/scanner.py      # Comunicación con el ELM327 (python-OBD)
│   ├── repositories/
│   │   ├── local_store.py       # Escritura del archivo JSONL
│   │   └── local_repository.py  # Única clase que habla con el disco
│   └── services/
│       └── capture_service.py   # Loop principal + reconexión
```

Flujo por capas:

```
ELM327 ──> OBDScanner ──> OBDReading ──> LocalReadingRepository ──> JSONL
              │                                  ▲
              └─────── CaptureService ───────────┘   (orquesta todo)
```

Cada capa tiene una sola responsabilidad. Para cambiar de formato de
almacenamiento solo reescribes `local_repository.py`; para agregar
comandos manuales solo tocas `scanner.py`.

---

## Paso a paso (lo que debes hacer tú)

### 1. Emparejar el ELM327 por Bluetooth en Windows

1. Enciende el vehículo (o pon el switch en ACC/ON) con el adaptador conectado
   al puerto OBD-II (debajo del tablero, lado del conductor).
2. En Windows: **Configuración → Bluetooth → Agregar dispositivo**.
3. Selecciona el adaptador (suele llamarse "OBDII", "V-LINK" o similar).
4. PIN típico: **1234** o **0000**.

### 2. Encontrar el puerto COM

1. Abre el **Administrador de dispositivos** (`Win+X` → Administrador de
   dispositivos).
2. Expande **Puertos (COM y LPT)**.
3. Busca algo como "Standard Serial over Bluetooth link (COM5)".
4. Pon ese número en `.env` como `OBD_PORT=COM5`.
   (Si dejas `OBD_PORT=` vacío, python-OBD intenta autodetectar.)

### 3. Instalar dependencias y configurar

```powershell
# En la raíz del proyecto, con el .venv activado
pip install -r requirements.txt

# Copia la plantilla y edítala con tus datos
copy .env.example .env
```

Edita `.env` con: `OBD_PORT` y `VEHICLE_ID`. Opcional: `LOCAL_DATA_FILE`
si quieres guardar en otra ruta (default `data/readings_local.jsonl`).

### 4. Ejecutar

```powershell
python -m src.main
```

Verás logs como:

```
2026-11-03 12:55:00 | INFO    | Conectado. VIN: 1HGCM82633A... | PIDs soportados: 47
2026-11-03 12:55:01 | INFO    | Lectura #1 | 18 PIDs | {'rpm': 812.0, 'speed': 0.0, ...}
```

Detén con `Ctrl+C` — el programa hace flush de datos pendientes y cierra limpio.
Los datos quedan en `data/readings_local.jsonl`.

---

## Cómo probar el sistema (orden recomendado)

Usa el script de diagnóstico para probar cada pieza por separado antes de
lanzar la captura completa:

```powershell
python -m src.check_setup           # prueba archivo local + ELM327
python -m src.check_setup --local   # solo almacenamiento (no necesitas el carro)
python -m src.check_setup --obd     # solo el adaptador ELM327
```

**Orden ideal de prueba:**

1. **`--local` primero** (desde tu PC, sin carro): valida que `data/` existe
   y es escribible, y te dice cuántas lecturas hay guardadas.
2. **`--obd` después** (con el carro encendido): valida el puerto, el
   emparejamiento Bluetooth y lista todos los PIDs que tu vehículo soporta.
3. **`python -m src.main`**: captura real. Verifica que crece el archivo
   `data/readings_local.jsonl`.

Para ver un resumen de lo capturado o exportarlo a CSV:

```powershell
python -m src.sync_local                 # resumen: sesiones, lecturas, PIDs
python -m src.sync_local --csv salida.csv  # exporta a CSV ancho
```

### Gráficas en tiempo real

En otra terminal (con la captura corriendo, o sobre un archivo ya
guardado):

```powershell
python -m src.live_plots                       # rpm, speed, coolant_temp, ...
python -m src.live_plots --pids rpm,maf,intake_temp   # PIDs a elegir
python -m src.live_plots --window 300          # últimos 5 minutos en pantalla
python -m src.live_plots --list                # lista los PIDs disponibles
```

Abre una ventana matplotlib con un subplot por PID que se refresca cada
segundo leyendo solo las líneas nuevas del JSONL (tail incremental).

Si `--obd` falla con `ELM327 Connected` (pero no `Car Connected`), el
adaptador responde pero el carro está apagado o en ACC — pon switch en ON.

---

## Despliegue en Raspberry Pi 5

El **mismo código corre sin cambios** en la Pi 5. Solo cambia la forma de
conectar el Bluetooth (en Linux el ELM327 se expone como `/dev/rfcomm0`).

### 1. Preparar la Pi 5

```bash
# Instala Raspberry Pi OS 64-bit y actualiza
sudo apt update && sudo apt install -y python3-venv bluetooth bluez

# Clona/copia el proyecto a la Pi y crea el entorno
cd captura_datos_obd2
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Copia tu `.env` a la Pi y ajusta el puerto:

```
OBD_PORT=/dev/rfcomm0
```

### 2. Emparejar el ELM327 por Bluetooth (una sola vez)

```bash
bluetoothctl
> power on
> agent on
> scan on          # espera a que aparezca el OBDII, anota su MAC
> scan off
> pair XX:XX:XX:XX:XX:XX     # PIN: 1234 o 0000
> trust XX:XX:XX:XX:XX:XX
> quit
```

### 3. Crear el puerto serie virtual

```bash
sudo rfcomm bind 0 XX:XX:XX:XX:XX:XX 1
# Esto crea /dev/rfcomm0  (verifica con: ls -l /dev/rfcomm0)
```

### 4. Probar y ejecutar

```bash
python -m src.check_setup --obd    # debe listar los PIDs
python -m src.main                 # captura completa
```

### 5. Auto-arranque al encender la Pi (systemd)

Crea el servicio de rfcomm primero (re-crea el puerto en cada boot):

```bash
sudo tee /etc/systemd/system/rfcomm.service > /dev/null <<'EOF'
[Unit]
Description=Bind ELM327 to /dev/rfcomm0
After=bluetooth.target

[Service]
ExecStart=/usr/bin/rfcomm bind 0 XX:XX:XX:XX:XX:XX 1
ExecStop=/usr/bin/rfcomm release 0
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
```

Luego el servicio de captura:

```bash
sudo tee /etc/systemd/system/obd2-capture.service > /dev/null <<'EOF'
[Unit]
Description=Captura OBD-II -> archivo local
After=rfcomm.service

[Service]
Type=simple
User=TU_USUARIO
WorkingDirectory=/home/TU_USUARIO/captura_datos_obd2
ExecStart=/home/TU_USUARIO/captura_datos_obd2/.venv/bin/python -m src.main
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now rfcomm obd2-capture
```

Ver logs en vivo: `journalctl -u obd2-capture -f`

### Notas para la Pi 5

- **Sin internet = sin problema**: todo se guarda local en
  `data/readings_local.jsonl`. Solo necesitas sacar el archivo de la Pi
  (SCP/USB) para graficarlo en tu PC.
- **Apagado seguro**: si la Pi se alimenta del carro, el corte de corriente
  puede corromper la SD. El flush por lotes (BATCH_SIZE=10) minimiza la
  pérdida de datos, pero considera un HAT con batería o apagado por GPIO.

---

## Formato de los datos (para tu programa graficador)

Cada ciclo de lectura genera una línea JSON en `data/readings_local.jsonl`:

```json
{
  "session_id": "a1b2c3d4e5f6",
  "vehicle_id": "mi_vehiculo",
  "timestamp": "2026-11-03T17:55:01.123456+00:00",
  "readings": {
    "rpm": 2500.0,
    "speed": 80.0,
    "coolant_temp": 92.0,
    "throttle_pos": 25.5,
    "engine_load": 34.1
  },
  "units": {
    "rpm": "rpm",
    "speed": "kph",
    "coolant_temp": "degC",
    "throttle_pos": "percent",
    "engine_load": "percent"
  }
}
```

Decisiones de diseño pensadas para graficar:

- **`timestamp` ISO 8601 en UTC**: se parsea directo a datetime y sirve
  como eje X; filtrar rangos es comparar strings/fechas.
- **Valores planos en `readings.<pid>`**: son float puros, sin unidades
  mezcladas. Graficas `readings.rpm` vs `timestamp` sin transformar nada.
- **`units` separado**: el graficador lee la unidad solo para etiquetar el eje Y.
- **`session_id`**: cada ejecución del programa = un "viaje". Filtrar una
  sesión te da una serie temporal limpia.
- **`vehicle_id`**: si capturas de varios vehículos, separas los datos.

### Lectura ejemplo desde otro programa

```python
import json
from datetime import datetime

docs = []
with open("data/readings_local.jsonl", encoding="utf-8") as fh:
    for line in fh:
        d = json.loads(line)
        if d["session_id"] == "a1b2c3d4e5f6":
            docs.append(d)

docs.sort(key=lambda d: d["timestamp"])
x = [datetime.fromisoformat(d["timestamp"]) for d in docs]
y = [d["readings"].get("rpm") for d in docs]  # listo para matplotlib/plotly
```

O expórtalo a CSV con `python -m src.sync_local --csv salida.csv` y ábrelo
en Excel/pandas/MATLAB.

---

## Solución de problemas

| Problema | Solución |
|---|---|
| `OBDStatus: ELM327 Connected` (sin carro) | Enciende el vehículo o pon switch en ON |
| `OBDStatus: Not Connected` | Revisa el COM en `.env`; re-empareja Bluetooth |
| `No se puede escribir el archivo de datos` | Revisa permisos de `data/` o cambia `LOCAL_DATA_FILE` |
| Lecturas vacías | Algunos clones ELM327 son lentos: sube `SAMPLE_INTERVAL_SECONDS` a 1 |
| Pocos PIDs | Es normal: depende del vehículo. El sistema captura solo los soportados |
