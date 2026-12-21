"""
reproductor.py - Reproduce un CSV grabado por el visor como si llegara del puerto.

Formato (el de "Iniciar grabación"):  t_s;id;nombre;valor;unidad
con ';' como separador y coma decimal.

El hilo va entregando las muestras al ritmo original (o más rápido) para
que todas las pestañas funcionen igual que en directo. Con velocidad 0
(instantáneo) lo entrega todo de golpe, para analizar la sesión completa.
"""

import csv
import threading
import time


def _num(txt):
    return float(txt.strip().replace(",", "."))


def leer_csv(ruta):
    """Devuelve [(t, id, valor), ...] ordenado por t."""
    muestras = []
    with open(ruta, "r", encoding="utf-8-sig", newline="") as f:
        muestra = f.read(2048)
        f.seek(0)
        delim = ";" if muestra.count(";") >= muestra.count(",") else ","
        lector = csv.reader(f, delimiter=delim)
        cab = [c.strip().lower() for c in next(lector)]
        try:
            it, iid, ival = cab.index("t_s"), cab.index("id"), cab.index("valor")
        except ValueError:
            raise ValueError("El CSV debe tener las columnas t_s, id y valor "
                             "(el formato de «Iniciar grabación»)")
        for n, fila in enumerate(lector, start=2):
            if not fila:
                continue
            try:
                muestras.append((_num(fila[it]), int(fila[iid]), _num(fila[ival])))
            except (ValueError, IndexError):
                raise ValueError(f"Línea {n} del CSV no válida: {fila}")
    muestras.sort(key=lambda m: m[0])
    if not muestras:
        raise ValueError("El CSV no tiene muestras")
    return muestras


class Reproductor:
    def __init__(self, muestras, velocidad, entregar, fin):
        self.muestras = muestras
        self.velocidad = velocidad        # 1 = tiempo real, 10 = 10 veces más rápido, 0 = instantáneo
        self.entregar = entregar          # función(lista de (t, id, valor))
        self.fin = fin                    # función() al terminar
        self.t_actual = muestras[0][0]    # "reloj" de la reproducción (segundos del CSV)
        self._parar = threading.Event()
        self._hilo = None

    def iniciar(self):
        self._hilo = threading.Thread(target=self._bucle, daemon=True, name="Reproductor")
        self._hilo.start()

    def detener(self):
        self._parar.set()
        if self._hilo:
            self._hilo.join(timeout=1)

    def _bucle(self):
        m = self.muestras
        if self.velocidad <= 0:
            for i in range(0, len(m), 5000):
                if self._parar.is_set():
                    return
                self.entregar(m[i:i + 5000])
            self.t_actual = m[-1][0]
            self.fin()
            return

        t_csv0, t_real0, i = m[0][0], time.perf_counter(), 0
        while i < len(m) and not self._parar.is_set():
            ahora = t_csv0 + (time.perf_counter() - t_real0) * self.velocidad
            j = i
            while j < len(m) and m[j][0] <= ahora:
                j += 1
            if j > i:
                self.entregar(m[i:j])
                i = j
            self.t_actual = min(ahora, m[-1][0])
            self._parar.wait(0.02)
        if not self._parar.is_set():
            self.fin()
