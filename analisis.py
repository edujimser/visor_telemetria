"""
analisis.py - Cálculos sobre las muestras de una variable (sin Qt).

  estadisticas() -> media, σ, ruido, deriva... y el PERIODO REAL de llegada
  espectro()     -> FFT: qué frecuencias tiene la señal
"""

import numpy as np


def estadisticas(t, v, periodo_cfg_ms=0):
    """
    Estabilidad de la señal en la ventana:
      media    -> nivel medio
      sigma    -> desviación típica: cuánto se aparta de la media (ruido + variación lenta)
      min/max, pp (pico a pico)
      ruido    -> desviación de las diferencias entre muestras consecutivas / sqrt(2).
                  Ignora la variación lenta (deriva, una rampa) y se queda con el ruido rápido.
      deriva   -> pendiente de la recta de mejor ajuste (unidades por segundo)
      cv       -> coeficiente de variación = sigma / |media| en %
      hz       -> muestras por segundo reales que llegan
    Periodo real (tiempo entre muestras consecutivas, en ms):
      periodo  -> media; compárala con periodo_ms del JSON
      jitter   -> desviación típica del periodo (incluye el jitter del USB y de Windows)
      hueco    -> el mayor tiempo sin recibir la variable
      perdidas -> estimación de muestras perdidas: en cada hueco caben
                  round(hueco / periodo_cfg) - 1 muestras que no llegaron
    """
    n = len(v)
    if n == 0:
        return None
    r = {"n": n, "media": float(v.mean()), "min": float(v.min()), "max": float(v.max())}
    r["pp"] = r["max"] - r["min"]
    r["sigma"] = float(v.std(ddof=1)) if n > 1 else 0.0
    r["ruido"] = float(np.diff(v).std(ddof=1) / np.sqrt(2)) if n > 2 else 0.0
    dur = float(t[-1] - t[0]) if n > 1 else 0.0
    r["hz"] = (n - 1) / dur if dur > 0 else 0.0
    r["deriva"] = float(np.polyfit(t - t[0], v, 1)[0]) if n > 2 and dur > 0 else 0.0
    r["cv"] = r["sigma"] / abs(r["media"]) * 100 if r["media"] != 0 else float("nan")

    if n > 1:
        dt = np.diff(t) * 1000.0
        r["periodo"] = float(dt.mean())
        r["jitter"] = float(dt.std(ddof=1)) if n > 2 else 0.0
        r["hueco"] = float(dt.max())
        if periodo_cfg_ms > 0:
            # Un hueco de 1,5 periodos o más = al menos una muestra que no llegó
            faltan = np.round(dt / periodo_cfg_ms) - 1
            r["perdidas"] = int(faltan[dt >= 1.5 * periodo_cfg_ms].sum())
        else:
            r["perdidas"] = 0
    else:
        r["periodo"] = r["jitter"] = r["hueco"] = float("nan")
        r["perdidas"] = 0
    return r


def espectro(t, v, min_muestras=16):
    """
    Espectro de amplitud de la señal (FFT).

    La FFT necesita muestras equiespaciadas, pero nuestras marcas de tiempo
    (las del PC) tienen jitter. Por eso primero se remuestrea la señal en una
    rejilla uniforme con interpolación lineal.

    Pasos: quitar la media (si no, el pico en 0 Hz lo tapa todo), ventana de
    Hann (reduce las "fugas" entre frecuencias), FFT y escalar para que la
    altura del pico sea la amplitud de la senoide.

    Devuelve (frecuencias_Hz, amplitudes, fs) o None si hay pocas muestras.
    Solo se ven frecuencias hasta fs/2 (Nyquist). Lo que oscile más rápido
    aparece "doblado" en una frecuencia más baja (aliasing).
    """
    n = len(v)
    if n < min_muestras or t[-1] <= t[0]:
        return None
    fs = (n - 1) / (t[-1] - t[0])
    tu = np.linspace(t[0], t[-1], n)
    vu = np.interp(tu, t, v)
    vu = vu - vu.mean()
    w = np.hanning(n)
    amp = np.abs(np.fft.rfft(vu * w)) * 2 / w.sum()
    f = np.fft.rfftfreq(n, 1 / fs)
    return f, amp, fs
