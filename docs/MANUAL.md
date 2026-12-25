# Manual del Visor de telemetría STM32

[← Volver al README](../README.md)

## 1. Arrancarlo

### Opción A: el ejecutable (sin instalar nada)

Descarga de la [última release](https://github.com/edujimser/visor_telemetria/releases/latest):

- **`VisorTelemetria-vX.Y.Z.exe`**: un solo archivo. Doble clic y listo. Tarda unos segundos en abrirse
  porque se descomprime cada vez. Trae dentro un `config_telemetria.json` de ejemplo; para usar el tuyo,
  ponlo **en la misma carpeta que el .exe** o ábrelo con "Abrir configuración…".
- **`VisorTelemetria-vX.Y.Z-windows.zip`**: descomprímelo y ejecuta `VisorTelemetria.exe` de dentro.
  Arranca más rápido y trae el JSON de ejemplo al lado para editarlo.

Windows SmartScreen puede avisar de que el programa "no es de un editor conocido" porque el .exe no está
firmado con un certificado de pago. Pulsa "Más información" → "Ejecutar de todas formas".

### Opción B: desde el código fuente (Python)


1. Instala Python 3.10 o superior desde python.org. En el instalador, marca **"Add python.exe to PATH"**.
2. Copia la carpeta `visor_telemetria` donde quieras.
3. Haz doble clic en **`arrancar_visor.bat`**.
   - La primera vez crea un entorno virtual (`.venv`) e instala `pyserial`, `PySide6`, `pyqtgraph` y `numpy`. Tarda 1 o 2 minutos.
   - Las veces siguientes arranca directamente.

Desde una terminal también vale:

```bat
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python visor_telemetria.py config_telemetria.json
```

Para probarlo **sin la placa**, elige el puerto **"SIMULADOR (sin placa)"** y pulsa Conectar.
El simulador genera los mismos bytes que el firmware, con algún `[GEN] ...` y algo de basura.

## 2. Archivo de configuración (`config_telemetria.json`)

```json
{
  "serie":   { "puerto": "COM4", "baudios": 1500000, "bytesize": 8, "paridad": "N", "stopbits": 1 },
  "protocolo": { "cabecera": true, "sync": "A5", "longitud": "u8", "longitud_incluye_cabecera": false,
                 "contador": false, "crc16": false },
  "visualizacion": { "ventana_s": 30, "max_muestras": 200000 },
  "variables": [
    { "id": 0, "nombre": "data1", "tipo": "T_U16", "escala": 1.0, "offset": 0, "unidad": "", "periodo_ms": 1000,
      "decimales": 0, "umbral": 0, "alarma_min": 1050, "alarma_max": 1400, "histeresis": 10 }
  ]
}
```

| Campo | Qué es |
|---|---|
| `id` | El byte `[ID]` que manda el micro. Es el campo `.id` de `TELEM_VAR_TABLE` (con tu enum, `TELEM_ID_DATA1` = 0, `DATA2` = 1, …). |
| `tipo` | Igual que en el firmware: `T_BOOL`, `T_CHAR`, `T_U8`, `T_I8`, `T_U16`, `T_I16`, `T_U32`, `T_I32`, `T_F32`. **Es lo más importante**: dice cuántos bytes ocupa el valor. |
| `escala`, `offset` | Valor físico = bruto × escala + offset. Ejemplo: `g_temp_decimas` → `"escala": 0.1, "unidad": "°C"`. |
| `unidad`, `decimales`, `color` | Solo para mostrar. `color` es opcional (`"#FF8800"`). |
| `umbral` | Histórico: cambio mínimo para apuntarlo (0 = cualquier cambio). Ver sección 5. |
| `periodo_ms` | Periodo con el que el firmware manda la variable. El visor lo compara con el periodo real (columnas Periodo ms y Perdidas). |
| `alarma_min`, `alarma_max` | Opcionales. Si el valor físico sale de este rango, salta una alarma (sección 6). Los límites de `data1` del ejemplo son solo para verlo funcionar con el simulador; ajústalos o bórralos. |
| `histeresis` | Margen para salir de la alarma (sección 6). |

### Bloque `protocolo` (formato de trama)

También se cambia en el panel **Protocolo** de la ventana; se aplica al conectar y se guarda con "Guardar puerto en la config".

| Campo | Valores | Qué es |
|---|---|---|
| `cabecera` | `true` / `false` | `false`: el micro manda solo pares `[ID][valor]` seguidos, sin sync ni tamaño. |
| `sync` | `"A5"`, `"AA 55"`… | Byte(s) fijos de inicio, en hex. Pueden ser varios. |
| `longitud` | `"u8"`, `"u16"`, `"ninguna"` | Campo N detrás del sync: 1 byte, 2 bytes little-endian o sin campo. |
| `longitud_incluye_cabecera` | `true` / `false` | `true` si N cuenta también el sync y el propio N (no es tu caso). |
| `contador` | `true` / `false` | `true` si detrás de N va el contador de trama (`SEQ`, 1 byte). |
| `crc16` | `true` / `false` | `true` si la cabecera termina con un CRC de 16 bits (2 bytes, primero el bajo). |

`contador` y `crc16` necesitan campo de tamaño. Si faltan en el JSON valen `false` (trama antigua).

El repositorio trae dos configuraciones, con las mismas variables de ejemplo:

| Archivo | Trama |
|---|---|
| `config_telemetria.json` | `[A5][N][ID][valor]…` |
| `config_telemetria_crc16.json` | `[A5][N][SEQ][CRC bajo][CRC alto][ID][valor]…` |

Para usar la segunda, pulsa "Abrir configuración…" y elígela. El visor la recuerda la próxima vez.

Los tres modos y cómo sabe dónde acaba cada trama:

| Modo | Ejemplo | Fin de trama |
|---|---|---|
| Sync + tamaño (**el tuyo**) | `[A5][N][ID][valor]…` | Exactamente a los N bytes. Es el más robusto: el visor comprueba que N encaja. |
| Sync sin tamaño | `[A5][ID][valor]…` | Al llegar un byte que no es un ID, o el siguiente sync. |
| Sin cabecera | `[ID][valor][ID][valor]…` | No hay tramas, solo pares. Los ID **no deben coincidir** con bytes del texto ASCII (usa ID < 9 o > 127) o no mezcles texto. |

El puerto y los baudios que pongas en la ventana mandan sobre los del archivo.
"Guardar puerto en la config" los escribe en el JSON.

**Regla de oro:** cada vez que cambies `TELEM_VAR_TABLE` en el firmware, cambia el JSON igual.
Si no coinciden, el contador **Tramas mal** sube sin parar.

## 3. Cómo decodifica (el porqué)

La trama básica es `[0xA5][N][ID][valor][ID][valor]...`, sin CRC. ¿Cómo sabe el PC
si un `0xA5` es el inicio de una trama o es un byte de un valor (por ejemplo, parte de un `float`)?

Comprueba que la trama **encaja** con la configuración:

1. Lee `N`. Si es imposible (menor que un par o mayor que todas las variables juntas) o el primer ID no existe, lo descarta al momento sin esperar.
2. Espera a tener los `N` bytes.
3. Recorre los pares: cada `ID` debe existir en el JSON y no repetirse, y con el tipo de ese ID salta 1 + tamaño bytes.
4. Al final debe caer **exactamente** en `N`.

Si algo falla, ese `0xA5` era basura: descarta **un solo byte** y busca el siguiente `0xA5`. Así se
resincroniza solo, por ejemplo cuando te conectas a mitad de una trama. Unas pocas "Tramas mal" al conectar son normales.

El texto ASCII (`[GEN] ...`) nunca contiene `0xA5`, así que todo lo que queda fuera de una trama se junta
hasta el `\n` y sale en la pestaña **Consola**.

### Contador de trama y CRC (`contador` y `crc16`)

La comprobación anterior tiene un punto débil: si el ruido cambia un bit de un *valor* (no de un ID), la trama
sigue encajando y se acepta como buena. Con `"contador": true` y `"crc16": true` la cabecera pasa a tener 5 bytes:

```
[0xA5][N][SEQ][CRC bajo][CRC alto][ID][valor]...
```

- **N** sigue contando solo los datos `[ID][valor]`.
- **SEQ** sube 1 en cada trama y pasa de 255 a 0. Si llega la 7 y luego la 9, falta la 8.
- **CRC** es CRC-16/CCITT-FALSE (polinomio 0x1021, inicial 0xFFFF; `"123456789"` da `0x29B1`). Se calcula desde N
  hasta el último dato, **con los dos bytes del CRC a 0**. El sync no entra.

¿Por qué a 0? El CRC está dentro de la zona que él mismo protege, y al calcularlo todavía no se conoce.
El micro y el PC tienen que poner ahí el mismo valor provisional para obtener el mismo resultado.

El panel **Indicadores** muestra:

| Indicador | Qué cuenta |
|---|---|
| **Contador** | SEQ de la última trama buena. |
| **Tamaño trama** | Bytes totales de la última trama buena y, entre paréntesis, su N. |
| **CRC-16** | Si la trama lleva CRC y cuántas han llegado mal: tramas que encajaban con la configuración pero tenían algún byte dañado. Se descartan enteras. Si **todas** salen mal, el micro y el PC no calculan el CRC igual. |
| **Tramas perdidas** | Las que faltan según los saltos de SEQ, y su porcentaje. Incluye las dañadas y las que el micro numeró pero no pudo enviar. |
| **Último salto** | SEQ de la última trama buena → SEQ de la siguiente que llegó. |

Dos límites: un reinicio de la placa también hace saltar SEQ (normalmente a 0) y se cuenta como pérdida, y si se pierden
256 tramas seguidas SEQ da la vuelta completa y el salto no se ve.

Con `contador`, el simulador pierde alguna trama a propósito, y con `crc16` daña alguna. En la Consola, "Mostrar cada
trama decodificada" enseña también el SEQ y el N de cada una.

El **tiempo** de cada muestra es el del PC al recibirla, porque la trama no lleva marca de tiempo del micro.
Tiene un error de unos pocos milisegundos (USB + Windows): se ve en la columna **Jitter ms**.

## 4. Pantalla

- **Tabla (arriba)**: valor actual y estadísticas de la ventana de tiempo (por defecto, los últimos 30 s).
  - **Graf.**: la variable sale en la pestaña Gráficas.
  - **Comp.**: la variable sale en la pestaña Comparar.
- **Gráficas**: una gráfica por variable, todas con el mismo eje de tiempo. Rueda del ratón = zoom; clic derecho → "View All".
  Marca "Pausar gráficas" para hacer zoom tranquilo (los datos se siguen guardando).
- **Comparar**: superpone variables. Como `data1` vale ~1234 y `data2` ~3.14, en valores reales una se ve plana.
  Por eso viene marcado **Normalizar**: z = (x − media) / σ pone todas en la misma escala y se compara la *forma*.
  Abajo sale la **correlación** de las dos primeras (+1 se mueven igual, −1 al revés, 0 sin relación).
- **Estabilidad**: eliges una variable y ves la señal con la media (blanca), ±1σ (verde), ±2σ (roja) y los límites
  de alarma (naranja), más el histograma y el **espectro** (sección 6).
- **Histórico**: registro de cambios de valor (ver sección 5).
- **Consola**: líneas `[GEN]`, conexión y errores. "Mostrar cada trama decodificada" sirve para depurar.
- **Grabación CSV**: guarda `t_s;id;nombre;valor;unidad` con `;` y coma decimal, para abrirlo directamente en Excel en español.
- **Reproducir CSV grabado**: carga una grabación y la "reproduce" como si llegara del puerto, con todas las pestañas
  (estadísticas, espectro, histórico, alarmas). Velocidad x1, x2, x5, x10, x50 o **Instantáneo**, que lo carga todo
  y ajusta la ventana para ver la sesión entera. "Desconectar" la detiene. Los IDs del CSV que no estén en el JSON se ignoran.

## 5. Histórico de cambios

![Histórico](img/historico.png)

El micro manda cada variable cada `periodo_ms` **aunque no haya cambiado**. El histórico solo
apunta una fila cuando el valor **cambia**:

| Columna | Qué es |
|---|---|
| Hora PC | Hora real del PC con milisegundos. |
| t (s) | Segundos desde que conectaste (el mismo eje que las gráficas). |
| Tipo | `Cambio`, `ALARMA ALTA` / `ALARMA BAJA` (rojo) o `Fin alarma` (verde). |
| Anterior → Nuevo, Δ | El salto (verde si sube, rojo si baja). En una alarma: el límite superado y cuánto se pasa. |
| Duró (s) | Cuánto tiempo estuvo el valor anterior antes de cambiar. |

- **Filtro por variable** arriba a la izquierda, y **Solo alarmas**.
- **Umbral**: en señales con ruido (un `float`, un ADC) cada muestra es distinta y el histórico se llenaría.
  Con un umbral solo se apunta cuando el valor se aleja al menos esa cantidad **del último valor apuntado**
  (no de la muestra anterior). Así una deriva lenta también aparece en cuanto se acumula el umbral.
  Se edita eligiendo la variable en el filtro, y se guarda en el JSON con "Guardar puerto en la config".
- **Doble clic** en una fila: va a Gráficas, las pausa, centra ese instante y lo marca con una línea amarilla.
- **Exportar CSV…** guarda lo que ves (respeta el filtro).
- Guarda hasta 50 000 cambios; los más antiguos se descartan.

## 6. Qué significa cada estadística

![Estabilidad](img/estabilidad.png)


| Medida | Qué te dice |
|---|---|
| **Media** | Nivel medio de la señal. |
| **σ (desviación típica)** | Cuánto se aleja, de media, cada muestra de la media. Incluye ruido **y** variaciones lentas. |
| **Mín / Máx / Pico-pico** | Extremos. Pico-pico = Máx − Mín. Sensible a un solo pico raro. |
| **Ruido** | σ de las diferencias entre muestras consecutivas, dividida por √2. Solo ve los cambios rápidos: una rampa lenta no le afecta. |
| **Deriva /s** | Pendiente de la recta que mejor se ajusta: cuánto sube o baja por segundo (temperatura que se calienta, batería que se descarga…). |
| **CV %** | σ / \|media\| × 100. Ruido relativo: sirve para comparar variables de distinta magnitud. |
| **Periodo ms** | Tiempo medio real entre muestras y, entre paréntesis, el `periodo_ms` del JSON. En naranja si se desvía más de un 10 %. |
| **Jitter ms** | Cuánto varía ese periodo (σ). Incluye el jitter del USB y de Windows: unos pocos ms son normales. |
| **Hueco máx ms** | El mayor tiempo sin recibir la variable. |
| **Perdidas** | Muestras que no llegaron: en cada hueco de 1,5 periodos o más faltan round(hueco / periodo) − 1. En naranja si hay alguna. Si aparecen, mira `TelemTimer_Descartados` en el micro (cola llena o sin heap). |
| **Dentro de ±2σ** | Con ruido "normal" (gaussiano), cerca del 95 %. Si sale mucho menos, hay picos o saltos. |

**Truco para diagnosticar:**
- Si σ ≈ Ruido, la señal es estable y lo que ves es ruido blanco (por ejemplo, el ADC).
- Si σ ≫ Ruido, la señal se mueve despacio (deriva u oscilación), no es ruido.

### Espectro (FFT)

Descompone la señal en senoides y enseña la amplitud de cada frecuencia. Un pico claro significa que la señal
oscila con ese ritmo; un espectro plano es ruido blanco. Debajo se indica la frecuencia del pico y su periodo.

- Hacen falta al menos 16 muestras en la ventana: para una variable a 1 Hz, sube la ventana a 30 s o más.
- Como la FFT necesita muestras equiespaciadas y el reloj del PC tiene jitter, primero se remuestrea la señal en una rejilla uniforme.
- **Nyquist**: si la variable llega a 10 Hz, solo se ven frecuencias hasta 5 Hz. Algo más rápido (los 50 Hz de la red, una conmutación)
  **no desaparece**: aparece "doblado" en una frecuencia más baja (aliasing). Si sospechas de 50 Hz, el periodo de la variable
  tiene que ser bastante menor de 10 ms, o filtrar antes en el micro.

### Alarmas

- Saltan cuando el valor físico pasa de `alarma_max` o baja de `alarma_min`.
- La celda **Valor** se pone en rojo, sale un aviso en la barra de estado y en la Consola, el contador **Alarmas** del panel
  sube y se apunta en el **Histórico** (`ALARMA ALTA/BAJA` y luego `Fin alarma`, con lo que duró). Opcional: pitido.
- **Histéresis**: con ruido justo en el límite, la alarma entraría y saldría en cada muestra. Con `alarma_max` = 1400 y
  `histeresis` = 10 salta al pasar de 1400, pero no se quita hasta bajar de 1390. Es un Schmitt trigger por software.

