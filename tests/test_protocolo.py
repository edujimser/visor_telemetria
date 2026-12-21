"""Pruebas del decodificador (sin Qt). Ejecutar: python -m pytest"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from protocolo import Decodificador, cargar_config, codificar_trama  # noqa: E402

CONFIG = os.path.join(os.path.dirname(__file__), "..", "config_telemetria.json")


def _cfg():
    cfg = cargar_config(CONFIG)
    return cfg, cfg.por_id()


def test_trama_completa_como_el_firmware():
    cfg, v = _cfg()
    t = codificar_trama([(v[0], 1234), (v[1], 3.14159), (v[2], -42), (v[3], True), (v[4], ord("A"))])
    # [A5][N=14] [00][d2 04] [01][float] [02][d6] [03][01] [04][41]
    assert t[:2] == bytes([0xA5, 14])
    tramas, textos = Decodificador(cfg).alimentar(t)
    assert len(tramas) == 1 and textos == []
    vals = {var.nombre: var.decodificar(c)[0] for var, c in tramas[0]}
    assert vals["data1"] == 1234
    assert math.isclose(vals["data2"], 3.14159, rel_tol=1e-6)
    assert vals["data3"] == -42 and vals["data4"] == 1.0 and vals["data5"] == 65


def test_texto_basura_y_trozos_aleatorios():
    cfg, v = _cfg()
    t1 = codificar_trama([(v[0], 1), (v[3], False)])
    t2 = codificar_trama([(v[1], -2.5)])
    flujo = b"[GEN] Arranque\r\n" + t1 + bytes([0xA5, 0x07, 0xEE]) + t2 + b"[GEN] hola\n" + t1
    for semilla in range(100):
        random.seed(semilla)
        d, tramas, textos, k = Decodificador(cfg), [], [], 0
        while k < len(flujo):
            m = random.randint(1, 7)
            a, b = d.alimentar(flujo[k:k + m]); tramas += a; textos += b; k += m
        assert len(tramas) == 3
        assert textos == ["[GEN] Arranque", "[GEN] hola"]
        assert d.tramas_mal == 1


def test_enganche_a_mitad_de_trama():
    cfg, v = _cfg()
    t = codificar_trama([(v[0], 0xA5A5), (v[1], 1.0)])     # valores que contienen 0xA5
    tramas, _ = Decodificador(cfg).alimentar(t[3:] + t + t)
    assert len(tramas) == 2


def test_id_desconocido_se_rechaza():
    cfg, _ = _cfg()
    tramas, _ = Decodificador(cfg).alimentar(bytes([0xA5, 2, 99, 0]))
    assert tramas == []
