# Visor de telemetría STM32

**Español** | [English](README.en.md)

<img src="assets/icono.png" width="72" align="right" alt="icono">

Programa de PC (Windows) para ver en directo la telemetría binaria que manda un microcontrolador por el puerto serie
(STM32 + FreeRTOS). Decodifica las tramas según un archivo de configuración JSON, **comprueba su CRC**, **cuenta las
tramas perdidas**, separa los mensajes de texto `[GEN] ...` y analiza cada variable.

[![Pruebas](https://github.com/edujimser/visor_telemetria/actions/workflows/pruebas.yml/badge.svg)](https://github.com/edujimser/visor_telemetria/actions/workflows/pruebas.yml)
[![Release](https://img.shields.io/github/v/release/edujimser/visor_telemetria)](https://github.com/edujimser/visor_telemetria/releases/latest)

![Gráficas en vivo](docs/img/graficas.png)

## Novedades de la v1.2.0

- **Cabecera de 5 bytes** opcional, con contador de trama y CRC de 16 bits.
- Las tramas dañadas **se descartan**, y los saltos del contador dicen **cuántas se han perdido**.
- Indicadores nuevos: contador, tamaño de trama, CRC-16, tramas perdidas y último salto.
- Archivo `config_telemetria_crc16.json`, listo para esa cabecera.
- La trama antigua se sigue leyendo igual.

El historial completo está en el [CHANGELOG](CHANGELOG.md).

## Empezar

1. Descarga `VisorTelemetria-vX.Y.Z-windows.zip` de la
   **[última versión](https://github.com/edujimser/visor_telemetria/releases/latest)** y descomprímelo.
   No hace falta instalar Python.
2. Abre `VisorTelemetria.exe`. Para probarlo sin placa, elige el puerto **SIMULADOR** y pulsa **Conectar**.
3. Para tu placa, pulsa **Abrir configuración…** y elige el JSON que corresponda a tu trama (tabla de abajo).
4. Copia en ese JSON tus variables: el `id` y el `tipo` deben ser los mismos que en el firmware.

También hay un `VisorTelemetria-vX.Y.Z.exe` suelto, sin los archivos de configuración al lado.
Si Windows SmartScreen avisa, es porque el programa no está firmado: "Más información" → "Ejecutar de todas formas".

## Formato de trama

| Archivo de configuración | Trama |
|---|---|
| `config_telemetria_crc16.json` | `[A5][N][SEQ][CRC bajo][CRC alto][ID][valor][ID][valor]...` |
| `config_telemetria.json` | `[A5][N][ID][valor][ID][valor]...` |

| Campo | Bytes | Qué es |
|---|---|---|
| `A5` | 1 | Sync: marca el inicio de la trama. |
| `N` | 1 | Bytes de datos: solo los pares `[ID][valor]`, sin la cabecera. |
| `SEQ` | 1 | Contador de trama: sube 1 en cada una y pasa de 255 a 0. |
| `CRC` | 2 | CRC-16/CCITT-FALSE (polinomio 0x1021, inicial 0xFFFF), primero el byte bajo. |
| `ID` | 1 | Qué variable es. |
| `valor` | 1, 2 o 4 | En little-endian. Su tamaño depende del tipo. |

El CRC se calcula desde `N` hasta el último dato, **con los dos bytes del propio CRC puestos a 0**. El sync no entra.

Trama de ejemplo para comprobar el firmware, con SEQ = 7, `data1` (`T_U16`) = 1234 y `data4` (`T_BOOL`) = true:

```
A5 05 07 7F 74 00 D2 04 03 01
```

Solo viajan las variables cuyo periodo ha vencido. El formato también se puede cambiar en el panel **Protocolo**:
contador y CRC por separado, sync de uno o varios bytes, N de 1 o 2 bytes, o sin cabecera.

## Configuración

Cada variable del firmware es una línea del JSON:

```json
{ "id": 1, "nombre": "data2", "tipo": "T_F32", "escala": 1.0, "unidad": "V", "periodo_ms": 500,
  "alarma_min": 2.0, "alarma_max": 4.5, "histeresis": 0.05 }
```

Y el bloque `protocolo` describe la trama:

```json
"protocolo": { "cabecera": true, "sync": "A5", "longitud": "u8", "longitud_incluye_cabecera": false,
               "contador": true, "crc16": true }
```

Todos los campos están explicados en el **[Manual](docs/MANUAL.md)**, incluido el porqué de cada estadística.

## Qué hace

| | |
|---|---|
| **Valores en vivo** | Tabla con el valor de cada variable y sus estadísticas en una ventana de tiempo ajustable. |
| **Integridad** | Comprueba el CRC-16, descarta las tramas dañadas y cuenta las perdidas. |
| **Gráficas** | Una por variable, con el eje de tiempo compartido, zoom y pausa. |
| **Comparar** | Superpone variables, normalizadas para comparar su forma, y calcula su correlación. |
| **Estabilidad** | Media, σ, ruido, deriva, pico-pico, CV, histograma y **espectro FFT**. |
| **Periodo real** | Periodo medio, jitter, hueco máximo y **muestras perdidas** frente al `periodo_ms` configurado. |
| **Alarmas** | Límites mín/máx por variable con histéresis: celda en rojo, aviso, pitido opcional. |
| **Histórico** | Registro de **cuándo cambia** cada variable (con umbral) y de las alarmas; exportable a CSV. |
| **Consola** | Mensajes `[GEN]` del micro y, si quieres, cada trama con su contador y su tamaño. |
| **Grabar y reproducir** | Graba en CSV (listo para Excel en español) y reproduce la sesión después. |

<table>
<tr><td><img src="docs/img/estabilidad.png" alt="Estabilidad"></td><td><img src="docs/img/historico.png" alt="Histórico"></td></tr>
<tr><td align="center">Estabilidad: bandas ±σ, histograma y espectro</td><td align="center">Histórico de cambios y alarmas</td></tr>
<tr><td><img src="docs/img/comparar.png" alt="Comparar"></td><td><img src="docs/img/consola.png" alt="Consola"></td></tr>
<tr><td align="center">Comparar variables normalizadas</td><td align="center">Consola con los mensajes [GEN] y las tramas</td></tr>
</table>

## Si algo no va bien

| Lo que ves | Qué revisar |
|---|---|
| **RX** apagado | Puerto, cable y que el firmware esté enviando. |
| **Tramas mal** sube sin parar | Baudios, formato de trama, y los `id` y `tipo` del JSON. |
| **CRC-16** cuenta todas como malas | Que el firmware ponga a 0 los dos bytes del CRC antes de calcularlo. |
| **Tramas perdidas** sube y el CRC no | El micro numera tramas que no llega a enviar (cola llena o sin memoria). |

Un reinicio de la placa también hace saltar el contador y se cuenta como pérdida.

## Ejecutar desde el código

```bat
git clone https://github.com/edujimser/visor_telemetria.git
cd visor_telemetria
arrancar_visor.bat
```

`arrancar_visor.bat` crea un entorno virtual la primera vez e instala `pyserial`, `PySide6`, `pyqtgraph` y `numpy`.

### Pruebas

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -v
```

Comprueban, sin puerto ni ventana, los formatos de trama, el CRC (con cada bit dañado de uno en uno), la cuenta de
tramas perdidas, la resincronización tras basura, el histórico, las alarmas, el periodo, la FFT y la lectura del CSV.

### Estructura del código

| Archivo | Qué hace |
|---|---|
| `visor_telemetria.py` | Ventana (Qt), hilo lector del puerto, tablas, gráficas y estadísticas. |
| `protocolo.py` | Carga del JSON, decodificador de tramas y CRC. No depende de Qt. |
| `historico.py` | Detector de cambios con umbral y detector de alarmas con histéresis. No depende de Qt. |
| `analisis.py` | Estadísticas, periodo real y espectro (FFT). No depende de Qt. |
| `reproductor.py` | Lee un CSV grabado y lo entrega al ritmo original. No depende de Qt. |
| `simulador.py` | Imita al STM32. Con contador y CRC activados, pierde y daña alguna trama a propósito. |
| `config_telemetria_crc16.json` | Configuración de ejemplo para la cabecera de 5 bytes. |
| `config_telemetria.json` | Las mismas variables con la trama antigua. |
| `arrancar_visor.bat` | Instala la primera vez y arranca. |
| `tests/` | Pruebas automáticas (`pytest`). |
| `docs/` | Manual, notas de cada versión y capturas. |
| `.github/workflows/` | Pruebas en cada `push` y compilación del `.exe` en cada release. |

### Publicar una versión nueva

1. Sube `VERSION` en `visor_telemetria.py` y añade la versión a `CHANGELOG.md` y a `docs/releases/vX.Y.Z.md`.
2. En GitHub: **Releases → Draft a new release**, etiqueta `vX.Y.Z`, título y las notas de `docs/releases/vX.Y.Z.md`. Pulsa **Publish release**.
3. GitHub Actions ejecuta las pruebas, compila el `.exe` y el `.zip` y los añade a la release (unos 5 minutos).

## Licencia

MIT (ver [`LICENSE`](LICENSE)).
