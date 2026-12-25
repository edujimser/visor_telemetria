"""Formatos de trama configurables: con o sin cabecera, sync de varios bytes, N de 1 o 2 bytes."""
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from protocolo import (Decodificador, Protocolo, cargar_config, codificar_trama,  # noqa: E402
                       sync_desde_texto)

CONFIG = os.path.join(os.path.dirname(__file__), "..", "config_telemetria.json")

FORMATOS = [
    Protocolo(),                                                    # [A5][N u8]
    Protocolo(sync=b"\xAA\x55", longitud="u16"),                    # [AA 55][N u16]
    Protocolo(sync=b"\x7E", longitud="u8", incluye_cabecera=True),  # N cuenta la cabecera
    Protocolo(sync=b"\xA5", longitud="ninguna"),                    # sync sin tamaño
    Protocolo(contador=True, crc16=True),                           # [A5][N][SEQ][CRC]
    Protocolo(contador=True),                                       # solo contador
    Protocolo(crc16=True),                                          # solo CRC
    Protocolo(sync=b"\xAA\x55", longitud="u16", incluye_cabecera=True,
              contador=True, crc16=True),
    Protocolo(cabecera=False),                                      # solo pares
]


@pytest.mark.parametrize("proto", FORMATOS, ids=lambda p: p.describir())
def test_formato(proto):
    cfg = cargar_config(CONFIG)
    cfg.proto = proto
    v = cfg.por_id()
    t1 = codificar_trama([(v[0], 1234), (v[1], 2.5), (v[3], True)], proto)
    t2 = codificar_trama([(v[2], -7)], proto)
    flujo = b"[GEN] uno\r\n" + t1 + t2 + b"[GEN] dos\n" + t1
    for semilla in range(30):
        random.seed(semilla)
        d, pares, textos, k = Decodificador(cfg), [], [], 0
        while k < len(flujo):
            m = random.randint(1, 6)
            a, b = d.alimentar(flujo[k:k + m])
            pares += [p for tr in a for p in tr]; textos += b; k += m
        nombres = [var.nombre for var, _ in pares]
        assert nombres == ["data1", "data2", "data4", "data3", "data1", "data2", "data4"]
        assert textos == ["[GEN] uno", "[GEN] dos"]
        assert v[2].decodificar(pares[3][1])[0] == -7


def test_sync_desde_texto():
    assert sync_desde_texto("A5") == b"\xA5"
    assert sync_desde_texto("0xAA 0x55") == b"\xAA\x55"
    assert sync_desde_texto(["0xAA", "55"]) == b"\xAA\x55"
    with pytest.raises(ValueError):
        sync_desde_texto("ZZ")
