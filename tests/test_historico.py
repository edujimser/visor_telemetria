"""Pruebas del registro de cambios (sin Qt). Ejecutar: python -m pytest"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from historico import DetectorCambios  # noqa: E402
from protocolo import Variable  # noqa: E402


def test_solo_registra_cambios():
    v = Variable(id=0, nombre="x", tipo="U16", decimales=0)
    d = DetectorCambios()
    eventos = [d.procesar(t, v, val, None) for t, val in enumerate([5, 5, 5, 7, 7, 5])]
    reg = [e for e in eventos if e]
    assert [(e.anterior, e.nuevo) for e in reg] == [("—", "5"), ("5", "7"), ("7", "5")]
    assert reg[1].duro_s == 3 and reg[1].delta == 2


def test_umbral_acumula_deriva_lenta():
    v = Variable(id=1, nombre="y", tipo="F32", umbral=0.5, decimales=2)
    d = DetectorCambios()
    # Sube 0.125 por muestra (exacto en binario): ninguna diferencia entre muestras seguidas supera 0.5,
    # pero cada 4 muestras se acumula 0.5 y debe salir un evento.
    reg = [e for i in range(11) if (e := d.procesar(i, v, i * 0.125, None))]
    assert len(reg) == 3
