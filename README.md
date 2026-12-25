# Visor de telemetría STM32

<img src="assets/icono.png" width="72" align="right" alt="icono">

Programa de PC (Windows) para ver en directo la telemetría binaria que manda un microcontrolador por el puerto serie
(STM32 + FreeRTOS, módulo `TelemUart`). Decodifica las tramas según un archivo de configuración JSON, separa los
mensajes de texto `[GEN] ...` y analiza cada variable.

[![Pruebas](https://github.com/edujimser/visor_telemetria/actions/workflows/pruebas.yml/badge.svg)](https://github.com/edujimser/visor_telemetria/actions/workflows/pruebas.yml)
[![Release](https://img.shields.io/github/v/release/edujimser/visor_telemetria)](https://github.com/edujimser/visor_telemetria/releases/latest)

![Gráficas en vivo](docs/img/graficas.png)

## Descargar

👉 **[Última versión para Windows](https://github.com/edujimser/visor_telemetria/releases/latest)**: descarga
`VisorTelemetria-vX.Y.Z.exe` y ábrelo. No hace falta instalar Python. Para probarlo sin placa, elige el puerto
**SIMULADOR** y pulsa Conectar.

## Qué hace

| | |
|---|---|
| **Valores en vivo** | Tabla con el valor de cada variable y sus estadísticas en una ventana de tiempo ajustable. |
| **Gráficas** | Una por variable, con el eje de tiempo compartido, zoom y pausa. |
| **Comparar** | Superpone variables, normalizadas para comparar su forma, y calcula su correlación. |
| **Estabilidad** | Media, σ, ruido, deriva, pico-pico, CV, histograma y **espectro FFT**. |
| **Periodo real** | Periodo medio, jitter, hueco máximo y **muestras perdidas** frente al `periodo_ms` configurado. |
| **Alarmas** | Límites mín/máx por variable con histéresis: celda en rojo, aviso, pitido opcional. |
| **Histórico** | Registro de **cuándo cambia** cada variable (con umbral) y de las alarmas; exportable a CSV. |
| **Grabar y reproducir** | Graba en CSV (listo para Excel en español) y reproduce la sesión después con todas las pestañas. |
| **Formato configurable** | Con o sin cabecera, sync de 1 o más bytes, campo de tamaño u8/u16 o sin él. |
| **Integridad** | Opcional: CRC-16 y número de trama para descartar tramas dañadas y contar las perdidas. |

<table>
<tr><td><img src="docs/img/estabilidad.png" alt="Estabilidad"></td><td><img src="docs/img/historico.png" alt="Histórico"></td></tr>
<tr><td align="center">Estabilidad: bandas ±σ, histograma y espectro</td><td align="center">Histórico de cambios y alarmas</td></tr>
<tr><td><img src="docs/img/comparar.png" alt="Comparar"></td><td><img src="docs/img/consola.png" alt="Consola"></td></tr>
<tr><td align="center">Comparar variables normalizadas</td><td align="center">Consola con los mensajes [GEN]</td></tr>
</table>

## Formato de trama (por defecto)

```
[0xA5][N][ID][valor][ID][valor]...
 sync  N = bytes de datos       valor en little-endian, tamaño según el tipo
```

Con `"contador": true` y `"crc16": true` (ya puestos en `config_telemetria_crc16.json`) la cabecera lleva además
contador de trama y CRC de 16 bits:
`[0xA5][N][SEQ][CRC bajo][CRC alto][ID][valor]...` (detalles en el [Manual](docs/MANUAL.md)).

Solo viajan las variables cuyo periodo ha vencido. Los tipos y los IDs se describen en `config_telemetria.json`:

```json
{ "id": 1, "nombre": "data2", "tipo": "T_F32", "escala": 1.0, "unidad": "V", "periodo_ms": 500,
  "alarma_min": 2.0, "alarma_max": 4.5, "histeresis": 0.05 }
```

Todo explicado paso a paso, incluido el porqué de cada estadística, en el **[Manual](docs/MANUAL.md)**.
Los cambios de cada versión están en el [CHANGELOG](CHANGELOG.md).

## Ejecutar desde el código

```bat
git clone https://github.com/edujimser/visor_telemetria.git
cd visor_telemetria
arrancar_visor.bat
```

`arrancar_visor.bat` crea un entorno virtual la primera vez e instala `pyserial`, `PySide6`, `pyqtgraph` y `numpy`.

## Publicar una versión nueva

1. Sube `VERSION` en `visor_telemetria.py` y añade la versión a `CHANGELOG.md` y a `docs/releases/vX.Y.Z.md`.
2. En GitHub: **Releases → Draft a new release**, etiqueta `vX.Y.Z`, título y las notas de `docs/releases/vX.Y.Z.md`. Pulsa **Publish release**.
3. GitHub Actions ejecuta las pruebas, compila el `.exe` con PyInstaller y lo añade a la release (unos 5 minutos).

## Estructura del código

| Archivo | Qué hace |
|---|---|
| `visor_telemetria.py` | Ventana (Qt), hilo lector del puerto, tablas, gráficas y estadísticas. |
| `protocolo.py` | Carga del JSON y decodificador de tramas. No depende de Qt. |
| `historico.py` | Detector de cambios con umbral y detector de alarmas con histéresis. No depende de Qt. |
| `analisis.py` | Estadísticas, periodo real y espectro (FFT). No depende de Qt. |
| `reproductor.py` | Lee un CSV grabado y lo entrega al ritmo original. No depende de Qt. |
| `tests/` | Pruebas automáticas (`pytest`): formatos de trama, histórico, alarmas, periodo, FFT y CSV. |
| `.github/workflows/pruebas.yml` | GitHub ejecuta las pruebas en Windows en cada `push`. |
| `docs/` | Manual, notas de cada versión y capturas. |
| `assets/` | Icono del programa. |
| `.github/workflows/release.yml` | Al publicar una release, compila el .exe y lo añade. |
| `simulador.py` | Imita al STM32 (mismo algoritmo que `TelemTimer_Callback`). |
| `config_telemetria.json` | Tus 5 variables de ejemplo (`data1` … `data5`). |
| `config_telemetria_crc16.json` | Las mismas variables con la cabecera de 5 bytes (contador y CRC-16). |
| `arrancar_visor.bat` | Instala la primera vez y arranca. |
| `requirements.txt` | Dependencias de Python. `requirements-dev.txt` añade `pytest`. |

## Pruebas

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -v
```

Comprueban, sin puerto ni ventana, que una trama igual a la del firmware se decodifica bien
(y también con los otros formatos: sync de 2 bytes, N de 16 bits, sin tamaño, sin cabecera),
que el texto `[GEN]` se separa, que se resincroniza tras basura o al engancharse a mitad de trama
(incluso con valores que contienen `0xA5`), que el histórico respeta el umbral, que la alarma respeta
la histéresis, que se cuentan las muestras perdidas, que la FFT encuentra la frecuencia y que se lee el CSV.

## Licencia

MIT (ver `LICENSE`).
