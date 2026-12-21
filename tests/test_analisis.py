"""Alarmas, periodo real, espectro y lectura de CSV (sin Qt)."""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from analisis import espectro, estadisticas  # noqa: E402
from historico import DetectorAlarmas  # noqa: E402
from protocolo import Variable  # noqa: E402
from reproductor import leer_csv  # noqa: E402


def test_alarma_con_histeresis():
    v = Variable(id=0, nombre="x", tipo="U16", alarma_max=100, histeresis=5, decimales=0)
    d = DetectorAlarmas()
    tipos = [e.tipo if (e := d.procesar(t, v, val, None)) else None
             for t, val in enumerate([90, 101, 99, 101, 96, 94])]
    # 99 y 96 no quitan la alarma (hay que bajar de 95); 94 sí
    assert tipos == [None, "ALARMA ALTA", None, None, None, "Fin alarma"]
    assert d.total == 1 and not d.activas


def test_periodo_real_y_perdidas():
    t = np.array([0, 0.5, 1.0, 2.0, 2.5])            # falta la muestra de t = 1.5
    r = estadisticas(t, np.ones(5), periodo_cfg_ms=500)
    assert math.isclose(r["periodo"], 625) and r["hueco"] == 1000 and r["perdidas"] == 1


def test_espectro_encuentra_la_frecuencia():
    rng = np.random.default_rng(0)
    t = np.arange(0, 60, 0.1) + rng.normal(0, 0.003, 600)   # 10 Hz con jitter del PC
    y = 2.0 * np.sin(2 * np.pi * 0.7 * t) + 5
    f, amp, fs = espectro(t, y)
    k = int(np.argmax(amp[1:])) + 1
    assert abs(f[k] - 0.7) < 0.03 and abs(amp[k] - 2.0) < 0.3 and abs(fs - 10) < 0.1


def test_leer_csv_formato_del_visor(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("\ufefft_s;id;nombre;valor;unidad\n0,5000;1;data2;3,14;\n0,0000;0;data1;1234;\n",
                 encoding="utf-8")
    assert leer_csv(str(p)) == [(0.0, 0, 1234.0), (0.5, 1, 3.14)]
