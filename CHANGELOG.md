# Registro de cambios

## [1.2.0] - 2026-12-25

### Añadido
- **Contador de trama y CRC-16** opcionales en la cabecera (`"contador"` y `"crc16"`, o sus casillas en el panel *Protocolo*):
  `[A5][N][SEQ][CRC bajo][CRC alto][ID][valor]...`. Las tramas dañadas se descartan y se cuentan las perdidas.
  Sin la opción, el visor sigue leyendo la trama antigua.
- Indicadores **Contador**, **Tamaño trama**, **CRC-16**, **Tramas perdidas** y **Último salto**.
- Archivo de configuración `config_telemetria_crc16.json`, listo para la cabecera de 5 bytes.

## [1.1.0] - 2026-12-21

### Añadido
- **Formato de trama configurable**: con o sin cabecera, sync de uno o varios bytes, campo de tamaño
  `u8`, `u16` (little-endian) o sin él, y opción de que N cuente la cabecera. Panel *Protocolo* en la ventana.
- **Alarmas** por límites `alarma_min` / `alarma_max` con `histeresis`: valor en rojo, aviso, pitido opcional
  y entradas `ALARMA` / `Fin alarma` en el histórico.
- **Espectro (FFT)** en la pestaña Estabilidad, con la frecuencia dominante y el aviso de Nyquist.
- **Reproducir un CSV grabado** como si llegara del puerto (x1 … x50 o instantáneo).
- **Periodo real** de cada variable: periodo medio, jitter, hueco máximo y muestras perdidas.
- **Histórico de cambios** con umbral por variable, filtro, exportación a CSV y doble clic para ir a la gráfica.
- Ejecutable de Windows (`.exe`) generado automáticamente en cada release.

### Cambiado
- El decodificador descarta al momento un sync falso con N imposible, en vez de esperar a tener N bytes.
- Al desconectar, el eje de tiempo se queda quieto.

## [1.0.0] - 2026-12-21

### Añadido
- Primera versión: lectura del puerto serie, decodificación de tramas `[0xA5][N][ID][valor]...`,
  tabla de valores en vivo, gráficas, comparación, estadísticas de estabilidad, consola de texto `[GEN]`,
  grabación CSV y simulador sin placa.
