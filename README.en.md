# STM32 Telemetry Viewer

[Español](README.md) | **English**

<img src="assets/icono.png" width="72" align="right" alt="icon">

A PC program (Windows) that shows, live, the binary telemetry a microcontroller sends over the serial port
(STM32 + FreeRTOS). It decodes the frames according to a JSON configuration file, **checks their CRC**, **counts lost
frames**, separates the `[GEN] ...` text messages and analyses each variable.

[![Tests](https://github.com/edujimser/visor_telemetria/actions/workflows/pruebas.yml/badge.svg)](https://github.com/edujimser/visor_telemetria/actions/workflows/pruebas.yml)
[![Release](https://img.shields.io/github/v/release/edujimser/visor_telemetria)](https://github.com/edujimser/visor_telemetria/releases/latest)

![Live plots](docs/img/graficas.png)

> The program's interface, the manual and the changelog are in Spanish. Button and tab names appear here as they do on
> screen, with their translation.

## What's new in v1.2.0

- Optional **5-byte header**, with a frame counter and a 16-bit CRC.
- Damaged frames **are discarded**, and jumps in the counter tell **how many were lost**.
- New indicators: counter, frame size, CRC-16, lost frames and last jump.
- `config_telemetria_crc16.json` file, ready for that header.
- The old frame format is still read as before.

The full history is in the [CHANGELOG](CHANGELOG.md) (Spanish).

## Getting started

1. Download `VisorTelemetria-vX.Y.Z-windows.zip` from the
   **[latest release](https://github.com/edujimser/visor_telemetria/releases/latest)** and unzip it.
   You don't need to install Python.
2. Open `VisorTelemetria.exe`. To try it without a board, choose the **SIMULADOR** (simulator) port and press
   **Conectar** (Connect).
3. For your board, press **Abrir configuración…** (Open configuration) and choose the JSON that matches your frame
   (table below).
4. Copy your variables into that JSON: `id` and `tipo` (type) must be the same as in the firmware.

There is also a standalone `VisorTelemetria-vX.Y.Z.exe`, without the configuration files next to it.
If Windows SmartScreen shows a warning, it is because the program is not signed: "More info" → "Run anyway".

## Frame format

| Configuration file | Frame |
|---|---|
| `config_telemetria_crc16.json` | `[A5][N][SEQ][CRC low][CRC high][ID][value][ID][value]...` |
| `config_telemetria.json` | `[A5][N][ID][value][ID][value]...` |

| Field | Bytes | What it is |
|---|---|---|
| `A5` | 1 | Sync: marks the start of the frame. |
| `N` | 1 | Data bytes: only the `[ID][value]` pairs, without the header. |
| `SEQ` | 1 | Frame counter: goes up by 1 on each frame and wraps from 255 to 0. |
| `CRC` | 2 | CRC-16/CCITT-FALSE (polynomial 0x1021, initial value 0xFFFF), low byte first. |
| `ID` | 1 | Which variable it is. |
| `value` | 1, 2 or 4 | Little-endian. Its size depends on the type. |

The CRC is calculated from `N` to the last data byte, **with the two bytes of the CRC itself set to 0**. The sync is
not included.

Example frame to check your firmware, with SEQ = 7, `data1` (`T_U16`) = 1234 and `data4` (`T_BOOL`) = true:

```
A5 05 07 7F 74 00 D2 04 03 01
```

Only the variables whose period has elapsed are sent. The format can also be changed in the **Protocolo** (Protocol)
panel: counter and CRC separately, a sync of one or more bytes, a 1- or 2-byte N, or no header.

## Configuration

Each firmware variable is one line of the JSON:

```json
{ "id": 1, "nombre": "data2", "tipo": "T_F32", "escala": 1.0, "unidad": "V", "periodo_ms": 500,
  "alarma_min": 2.0, "alarma_max": 4.5, "histeresis": 0.05 }
```

| Field | Meaning |
|---|---|
| `id` | The ID byte the microcontroller sends. |
| `nombre`, `unidad` | Name and unit shown on screen. |
| `tipo` | Type: `T_BOOL`, `T_CHAR`, `T_U8`, `T_I8`, `T_U16`, `T_I16`, `T_U32`, `T_I32` or `T_F32`. |
| `escala` | Scale factor applied to the received value. |
| `periodo_ms` | How often the firmware sends it. |
| `alarma_min`, `alarma_max`, `histeresis` | Alarm limits, and the margin needed to clear the alarm. |

And the `protocolo` block describes the frame:

```json
"protocolo": { "cabecera": true, "sync": "A5", "longitud": "u8", "longitud_incluye_cabecera": false,
               "contador": true, "crc16": true }
```

| Field | Meaning |
|---|---|
| `cabecera` | Whether the frame has a header. |
| `sync` | Start byte(s), in hexadecimal. |
| `longitud` | Size of the N field: `"u8"`, `"u16"` or `"ninguna"` (none). |
| `longitud_incluye_cabecera` | Whether N also counts the header. |
| `contador` | Whether the frame counter (`SEQ`) follows N. |
| `crc16` | Whether the header ends with the 16-bit CRC. |

Every field is explained in the **[Manual](docs/MANUAL.md)** (Spanish), including the reasoning behind each statistic.

## What it does

| | |
|---|---|
| **Live values** | Table with the value of each variable and its statistics over an adjustable time window. |
| **Integrity** | Checks the CRC-16, discards damaged frames and counts lost ones. |
| **Plots** (Gráficas) | One per variable, with a shared time axis, zoom and pause. |
| **Compare** (Comparar) | Overlays variables, normalised to compare their shape, and calculates their correlation. |
| **Stability** (Estabilidad) | Mean, σ, noise, drift, peak-to-peak, CV, histogram and **FFT spectrum**. |
| **Real period** | Mean period, jitter, longest gap and **lost samples** against the configured `periodo_ms`. |
| **Alarms** | Min/max limits per variable with hysteresis: red cell, warning, optional beep. |
| **History** (Histórico) | Log of **when each variable changes** (with a threshold) and of the alarms; can be exported to CSV. |
| **Console** (Consola) | `[GEN]` messages from the microcontroller and, if you want, each frame with its counter and size. |
| **Record and replay** | Records to CSV (`;` separator and decimal comma, as Excel in Spanish expects) and replays the session later. |

<table>
<tr><td><img src="docs/img/estabilidad.png" alt="Stability"></td><td><img src="docs/img/historico.png" alt="History"></td></tr>
<tr><td align="center">Stability: ±σ bands, histogram and spectrum</td><td align="center">History of changes and alarms</td></tr>
<tr><td><img src="docs/img/comparar.png" alt="Compare"></td><td><img src="docs/img/consola.png" alt="Console"></td></tr>
<tr><td align="center">Comparing normalised variables</td><td align="center">Console with the [GEN] messages and the frames</td></tr>
</table>

## If something goes wrong

| What you see | What to check |
|---|---|
| **RX** is off | Port, cable, and that the firmware is sending. |
| **Tramas mal** (bad frames) keeps rising | Baud rate, frame format, and the `id` and `tipo` values in the JSON. |
| **CRC-16** counts every frame as bad | That the firmware sets the two CRC bytes to 0 before calculating it. |
| **Tramas perdidas** (lost frames) rises but the CRC count doesn't | The microcontroller numbers frames it never manages to send (queue full or out of memory). |

A board reset also makes the counter jump, and is counted as lost frames.

## Running from source

```bat
git clone https://github.com/edujimser/visor_telemetria.git
cd visor_telemetria
arrancar_visor.bat
```

The first time, `arrancar_visor.bat` creates a virtual environment and installs `pyserial`, `PySide6`, `pyqtgraph` and
`numpy`.

### Tests

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -v
```

Without needing a port or a window, they check the frame formats, the CRC (damaging each bit one at a time), the lost
frame count, resynchronisation after garbage, the history, the alarms, the period, the FFT and CSV reading.

### Code structure

| File | What it does |
|---|---|
| `visor_telemetria.py` | Window (Qt), port reader thread, tables, plots and statistics. |
| `protocolo.py` | JSON loading, frame decoder and CRC. Does not depend on Qt. |
| `historico.py` | Change detector with threshold and alarm detector with hysteresis. Does not depend on Qt. |
| `analisis.py` | Statistics, real period and spectrum (FFT). Does not depend on Qt. |
| `reproductor.py` | Reads a recorded CSV and delivers it at the original pace. Does not depend on Qt. |
| `simulador.py` | Imitates the STM32. With the counter and CRC enabled, it loses and damages some frames on purpose. |
| `config_telemetria_crc16.json` | Example configuration for the 5-byte header. |
| `config_telemetria.json` | The same variables with the old frame. |
| `arrancar_visor.bat` | Installs everything the first time and starts the program. |
| `tests/` | Automated tests (`pytest`). |
| `docs/` | Manual, notes for each version and screenshots. |
| `.github/workflows/` | Tests on every `push` and `.exe` build on every release. |

### Publishing a new version

1. Raise `VERSION` in `visor_telemetria.py` and add the version to `CHANGELOG.md` and to `docs/releases/vX.Y.Z.md`.
2. On GitHub: **Releases → Draft a new release**, tag `vX.Y.Z`, title, and the notes from `docs/releases/vX.Y.Z.md`. Press **Publish release**.
3. GitHub Actions runs the tests, builds the `.exe` and the `.zip` and adds them to the release (about 5 minutes).

## License

MIT (see [`LICENSE`](LICENSE)).
