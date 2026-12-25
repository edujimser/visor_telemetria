"""
simulador.py - Fuente de datos falsa que imita al STM32.

Genera exactamente el mismo flujo de bytes que TelemTimer_Callback:
un "timer" de 100 ms que mete en la trama solo las variables vencidas,
más alguna línea "[GEN] ..." y algún byte basura para probar que el
decodificador se resincroniza. Con "secuencia_crc" activado, también pierde
y daña alguna trama a propósito para ver moverse los contadores. Sirve para probar el visor sin la placa.
"""

import math
import random
import threading
import time

from protocolo import codificar_trama

PERIODO_BASE_MS = 100   # igual que TELEM_PERIODO_BASE_MS


class Simulador:
    def __init__(self, cfg, al_recibir):
        self.cfg = cfg
        self.al_recibir = al_recibir      # función(bytes): como si llegaran por el puerto
        self._parar = threading.Event()
        self._hilo = None

    def iniciar(self):
        self._parar.clear()
        self._hilo = threading.Thread(target=self._bucle, daemon=True, name="Simulador")
        self._hilo.start()

    def detener(self):
        self._parar.set()
        if self._hilo:
            self._hilo.join(timeout=1)

    def _valor_bruto(self, var, t):
        """Señal de prueba distinta según el tipo: seno + ruido, rampas, etc."""
        f = 0.1 + 0.05 * (var.id % 5)          # frecuencia distinta por variable
        s = math.sin(2 * math.pi * f * t)
        ruido = random.gauss(0, 1)
        tp = var.tipo
        if tp == "BOOL":
            return s > 0
        if tp == "CHAR":
            return ord("A") + int(t) % 26
        if tp == "F32":
            return 3.14159 + 0.5 * s + 0.02 * ruido
        if tp == "U8":
            return max(0, min(255, int(128 + 60 * s + 2 * ruido)))
        if tp == "I8":
            return max(-128, min(127, int(-42 + 20 * s + 1.5 * ruido)))
        if tp == "U16":
            return max(0, min(65535, int(1234 + 200 * s + 5 * ruido)))
        if tp == "I16":
            return max(-32768, min(32767, int(500 * s + 10 * ruido)))
        if tp == "U32":
            return int(t * 10) & 0xFFFFFFFF   # contador creciente
        if tp == "I32":
            return int(10000 * s + 50 * ruido)
        return 0

    def _bucle(self):
        t0 = time.perf_counter()
        marcas = {v.id: -10**9 for v in self.cfg.variables}   # todas salen en el 1er disparo
        siguiente = t0
        disparo = 0
        seq = 0                                # como Telem_prepared: sube 1 por trama
        while not self._parar.is_set():
            # Igual que el micro: el tiempo avanza en pasos exactos del timer (ticks),
            # aunque el PC despierte este hilo con unos ms de retraso.
            ahora_ms = disparo * PERIODO_BASE_MS
            t = ahora_ms / 1000
            pares = []
            for v in self.cfg.variables:
                periodo = v.periodo_ms or PERIODO_BASE_MS
                if ahora_ms - marcas[v.id] >= periodo:
                    marcas[v.id] = ahora_ms
                    pares.append((v, self._valor_bruto(v, t)))
            salida = bytearray()
            if pares:
                trama = bytearray(codificar_trama(pares, self.cfg.proto, seq))
                seq += 1
                if self.cfg.proto.tam_seq_crc:
                    if seq % 100 == 0:
                        trama.clear()          # trama perdida: SEQ ha subido, pero no llega
                    elif seq % 130 == 0:
                        trama[-1] ^= 0x01      # un bit dañado en el último valor
                salida += trama
            disparo += 1
            if disparo % 50 == 0:
                salida += f"[GEN] Simulador vivo, t={t:.1f} s\r\n".encode()
            if disparo % 137 == 0:
                # basura: un sync falso seguido de bytes sin sentido; debe resincronizar
                salida += (self.cfg.proto.sync if self.cfg.proto.cabecera else b"") + bytes([0x07, 0xEE])
            if salida:
                # Entregar en trozos aleatorios, como hace un puerto real
                k = 0
                while k < len(salida):
                    m = random.randint(1, 16)
                    self.al_recibir(bytes(salida[k:k + m]))
                    k += m
            siguiente += PERIODO_BASE_MS / 1000
            self._parar.wait(max(0.0, siguiente - time.perf_counter()))
