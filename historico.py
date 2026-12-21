"""
historico.py - Registro de CAMBIOS de valor (no de cada muestra).

El micro manda la misma variable una y otra vez aunque no cambie
(cada periodo_ms). Para saber "cuándo cambió", comparamos cada muestra
con el último valor REGISTRADO de esa variable y solo apuntamos un evento
si la diferencia supera el umbral de la variable.

¿Por qué comparar con el último registrado y no con la muestra anterior?
Con una deriva lenta (p. ej. +0.01 por muestra y umbral 0.5) la diferencia
entre dos muestras seguidas nunca supera 0.5 y el cambio no se vería nunca.
Comparando con el último registrado, en cuanto se acumulan 0.5 sale el evento.

No depende de Qt: se puede probar solo.
"""

import time
from dataclasses import dataclass


@dataclass
class Evento:
    t: float            # segundos desde la conexión
    hora: str           # hora del PC, "HH:MM:SS.mmm"
    var_id: int
    nombre: str
    anterior: str       # texto del valor anterior ("—" si es el primero)
    nuevo: str
    delta: float        # nuevo - anterior (0 en el primero)
    duro_s: float       # cuánto tiempo estuvo el valor anterior (NaN si es el primero)
    unidad: str = ""
    tipo: str = "Cambio"   # "Cambio", "ALARMA ALTA", "ALARMA BAJA", "Fin alarma"


class DetectorCambios:
    def __init__(self, max_eventos=50_000):
        self.max_eventos = max_eventos
        self.eventos = []
        self._ultimo = {}   # var_id -> (valor, texto, t)

    def limpiar(self):
        self.eventos.clear()
        self._ultimo.clear()

    def procesar(self, t, var, valor, txt):
        """Devuelve un Evento si la variable ha cambiado lo suficiente, o None."""
        if txt is None:
            txt = f"{valor:.{var.decimales}f}"
        previo = self._ultimo.get(var.id)

        if previo is None:                         # primera muestra: valor inicial
            ev = Evento(t, _hora(), var.id, var.nombre, "—", txt, 0.0, float("nan"), var.unidad)
        else:
            v_ant, txt_ant, t_ant = previo
            delta = valor - v_ant
            if delta == 0 or abs(delta) < var.umbral:
                return None
            ev = Evento(t, _hora(), var.id, var.nombre, txt_ant, txt, delta, t - t_ant, var.unidad)

        self._ultimo[var.id] = (valor, txt, t)
        self.agregar(ev)
        return ev

    def agregar(self, ev):
        """Añade un evento ya hecho (lo usan también las alarmas)."""
        self.eventos.append(ev)
        if len(self.eventos) > self.max_eventos * 1.2:   # recortar de golpe
            del self.eventos[: len(self.eventos) - self.max_eventos]


class DetectorAlarmas:
    """
    Alarma por límites mín/máx de cada variable (alarma_min / alarma_max del JSON).

    Histéresis: sin ella, una señal con ruido justo en el límite entraría y saldría
    de alarma en cada muestra. Con histéresis h y máx = 100, la alarma salta al pasar
    de 100, pero no se quita hasta bajar de 100 - h. Es lo mismo que un comparador
    Schmitt trigger en electrónica.
    """

    def __init__(self):
        self.activas = {}    # var_id -> (tipo, t_inicio)
        self.total = 0       # nº de alarmas que han saltado

    def limpiar(self):
        self.activas.clear()
        self.total = 0

    def procesar(self, t, var, valor, txt):
        lo, hi, h = var.alarma_min, var.alarma_max, var.histeresis
        if lo is None and hi is None:
            return None
        if txt is None:
            txt = f"{valor:.{var.decimales}f}"
        activa = self.activas.get(var.id)

        if activa is None:
            if hi is not None and valor > hi:
                tipo, lim = "ALARMA ALTA", hi
            elif lo is not None and valor < lo:
                tipo, lim = "ALARMA BAJA", lo
            else:
                return None
            self.activas[var.id] = (tipo, t)
            self.total += 1
            return Evento(t, _hora(), var.id, var.nombre, f"límite {lim:g}", txt,
                          valor - lim, float("nan"), var.unidad, tipo)

        dentro = (hi is None or valor <= hi - h) and (lo is None or valor >= lo + h)
        if not dentro:
            return None
        tipo, t_ini = self.activas.pop(var.id)
        return Evento(t, _hora(), var.id, var.nombre, tipo.lower(), txt,
                      0.0, t - t_ini, var.unidad, "Fin alarma")


def _hora():
    ahora = time.time()
    return time.strftime("%H:%M:%S", time.localtime(ahora)) + f".{int(ahora * 1000) % 1000:03d}"
