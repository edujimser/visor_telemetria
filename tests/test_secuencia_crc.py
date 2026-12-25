"""Cabecera de 5 bytes: [A5][N][SEQ][CRC bajo][CRC alto][ID][valor]..."""
import binascii
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from protocolo import (Decodificador, Protocolo, cargar_config, codificar_trama,  # noqa: E402
                       guardar_config)

CONFIG = os.path.join(os.path.dirname(__file__), "..", "config_telemetria.json")
CONFIG_CRC = os.path.join(os.path.dirname(__file__), "..", "config_telemetria_crc16.json")
NUEVO = Protocolo(contador=True, crc16=True)


@pytest.fixture
def cfg():
    c = cargar_config(CONFIG)
    c.proto = NUEVO
    return c


def _trama(cfg, seq, valor=1234):
    v = cfg.por_id()
    return codificar_trama([(v[0], valor), (v[3], True)], NUEVO, seq)


def test_vector_conocido_del_crc():
    assert binascii.crc_hqx(b"123456789", 0xFFFF) == 0x29B1


def test_bytes_de_la_trama(cfg):
    # Trama calculada con la función en C del firmware (bit a bit), CRC a 0 durante el cálculo
    assert _trama(cfg, 7) == bytes.fromhex("A5 05 07 7F 74 00 D2 04 03 01")


def test_cuenta_perdidas_y_da_la_vuelta(cfg):
    d = Decodificador(cfg)
    for seq in (253, 254, 255, 0, 1):
        d.alimentar(_trama(cfg, seq))
    assert (d.tramas_ok, d.perdidas, d.ultimo_salto) == (5, 0, None)
    d.alimentar(_trama(cfg, 4))                       # faltan la 2 y la 3
    assert (d.perdidas, d.ultimo_salto) == (2, (1, 4))
    d.alimentar(_trama(cfg, 254) + _trama(cfg, 1))    # 5..253 y luego 255 y 0
    assert d.perdidas == 2 + 249 + 2


def test_la_trama_trae_contador_y_tamano(cfg):
    (trama,), _ = Decodificador(cfg).alimentar(_trama(cfg, 42))
    assert (trama.seq, trama.n) == (42, 5)


def test_la_primera_trama_no_cuenta_como_perdida(cfg):
    d = Decodificador(cfg)
    d.alimentar(_trama(cfg, 100))
    assert d.perdidas == 0


def test_cualquier_bit_danado_se_descarta(cfg):
    buena = _trama(cfg, 11)
    for bit in range(8, 8 * len(buena)):              # todos menos los del sync
        mala = bytearray(_trama(cfg, 10))
        mala[bit // 8] ^= 1 << (bit % 8)
        d = Decodificador(cfg)
        # Detrás van tramas de sobra para que un N dañado no se quede esperando bytes
        tramas, _ = d.alimentar(_trama(cfg, 9) + bytes(mala) + buena + _trama(cfg, 12) + _trama(cfg, 13))
        assert len(tramas) == 4, f"bit {bit}"
        assert d.perdidas == 1


def test_valor_danado_cuenta_como_crc_mal(cfg):
    mala = bytearray(_trama(cfg, 0))
    mala[6] ^= 0x10                                   # byte bajo de data1: IDs y N siguen encajando
    d = Decodificador(cfg)
    assert d.alimentar(bytes(mala))[0] == []
    assert (d.crc_mal, d.tramas_ok) == (1, 0)


def test_opcion_en_el_json(cfg, tmp_path):
    assert cargar_config(CONFIG).proto == Protocolo()
    assert cargar_config(CONFIG_CRC).proto == NUEVO
    ruta = tmp_path / "c.json"
    guardar_config(cfg, str(ruta))
    assert cargar_config(str(ruta)).proto == NUEVO

    d = json.loads(ruta.read_text(encoding="utf-8"))
    del d["protocolo"]["contador"], d["protocolo"]["crc16"]    # JSON de la v1.1.0
    ruta.write_text(json.dumps(d), encoding="utf-8")
    assert cargar_config(str(ruta)).proto == Protocolo()

    d["protocolo"].update(crc16=True, longitud="ninguna")
    ruta.write_text(json.dumps(d), encoding="utf-8")
    with pytest.raises(ValueError):
        cargar_config(str(ruta))
