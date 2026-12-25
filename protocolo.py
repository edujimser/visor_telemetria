"""
protocolo.py - Configuración y decodificador de la telemetría del STM32.

Formato de trama por defecto (TelemUart.c):

    [0xA5][N][ID][valor][ID][valor]...
     sync  N = nº de bytes de datos (solo los pares [ID][valor])

Con "contador" y "crc16" activados, la cabecera pasa a tener 5 bytes:

    [0xA5][N][SEQ][CRC bajo][CRC alto][ID][valor]...
     SEQ = número de trama (0..255 y vuelve a 0); CRC = ver crc_trama()
     Cada campo se puede activar por separado.

El formato es configurable (bloque "protocolo" del JSON o panel Protocolo):
  - Con cabecera: sync de 1 o más bytes fijos (A5, AA 55...) y, opcionalmente,
    un campo de tamaño de 1 o 2 bytes (little-endian) que puede contar solo
    los datos o también la cabecera.
  - Sin cabecera: solo pares [ID][valor] seguidos.

- Cada [valor] va en little-endian (Cortex-M) y su tamaño depende del tipo
  de la variable en TELEM_VAR_TABLE. Por eso el PC necesita el archivo de
  configuración: sin saber el tipo de cada ID no sabe cuántos bytes leer.
- Solo viajan las variables cuyo periodo ha vencido en ese disparo.
- Por el mismo puerto pueden llegar líneas de texto ASCII ("[GEN] ...\\n").

Este módulo NO depende de Qt: se puede probar solo (ver pruebas al final).
"""

import binascii
import json
import struct
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Tipos: nombre en el firmware -> (formato struct, tamaño en bytes)
# '<' = little-endian. Debe coincidir con TELEM_TYPE_SIZE del firmware.
# ---------------------------------------------------------------------------
TIPOS = {
    "BOOL": ("<?", 1),
    "CHAR": ("<c", 1),
    "U8":   ("<B", 1),
    "I8":   ("<b", 1),
    "U16":  ("<H", 2),
    "I16":  ("<h", 2),
    "U32":  ("<I", 4),
    "I32":  ("<i", 4),
    "F32":  ("<f", 4),
}


def normalizar_tipo(t: str) -> str:
    """Acepta 'T_U16', 'u16', 'U16'... y devuelve 'U16'."""
    t = t.strip().upper()
    if t.startswith("T_"):
        t = t[2:]
    if t not in TIPOS:
        raise ValueError(f"Tipo desconocido '{t}'. Válidos: {', '.join(TIPOS)}")
    return t


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
@dataclass
class Variable:
    id: int
    nombre: str
    tipo: str
    escala: float = 1.0      # valor_fisico = bruto * escala + offset
    offset: float = 0.0
    unidad: str = ""
    periodo_ms: int = 0      # solo informativo (y para el simulador)
    color: str = ""          # "#RRGGBB" opcional
    decimales: int = 3
    umbral: float = 0.0      # histórico: cambio mínimo para registrarlo (0 = cualquier cambio)
    alarma_min: float = None # alarma si valor < alarma_min (None = sin límite)
    alarma_max: float = None # alarma si valor > alarma_max
    histeresis: float = 0.0  # para salir de alarma hay que volver dentro con este margen

    @property
    def tam(self) -> int:
        return TIPOS[self.tipo][1]

    def decodificar(self, datos: bytes):
        """bytes crudos -> (valor numérico para graficar, texto para mostrar)."""
        (bruto,) = struct.unpack(TIPOS[self.tipo][0], datos)
        if self.tipo == "CHAR":
            codigo = bruto[0]
            txt = chr(codigo) if 32 <= codigo < 127 else f"\\x{codigo:02X}"
            return float(codigo), f"'{txt}' ({codigo})"
        if self.tipo == "BOOL":
            v = 1.0 if bruto else 0.0
            return v, "true" if bruto else "false"
        v = bruto * self.escala + self.offset
        return v, None

    def texto(self, valor):
        """Texto a mostrar a partir del valor numérico (para BOOL y CHAR; None en el resto)."""
        if self.tipo == "BOOL":
            return "true" if valor else "false"
        if self.tipo == "CHAR":
            c = int(valor)
            return f"'{chr(c)}' ({c})" if 32 <= c < 127 else f"'\\x{c:02X}' ({c})"
        return None


@dataclass
class Protocolo:
    """
    Formato de la trama. Tres modos:
      A) sync + tamaño   [A5][N][ID][valor]...   (el de TelemUart.c)
      B) sync sin tamaño [A5][ID][valor]...      los pares acaban al llegar un byte
                                                 que no es un ID (o el siguiente sync)
      C) sin cabecera    [ID][valor][ID][valor]...
    El modo A admite además detrás de N un contador de trama y un CRC de 16 bits.
    """
    cabecera: bool = True
    sync: bytes = b"\xA5"
    longitud: str = "u8"              # "u8", "u16" (little-endian) o "ninguna"
    incluye_cabecera: bool = False    # True si N cuenta también los bytes de la cabecera
    contador: bool = False            # True: [SEQ] (1 byte) detrás de N
    crc16: bool = False               # True: [CRC bajo][CRC alto] detrás de N (y de SEQ, si lo hay)

    @property
    def tam_long(self) -> int:
        return {"u8": 1, "u16": 2}.get(self.longitud, 0) if self.cabecera else 0

    @property
    def tam_seq(self) -> int:
        return 1 if self.contador and self.tam_long else 0

    @property
    def tam_crc(self) -> int:
        return 2 if self.crc16 and self.tam_long else 0

    @property
    def tam_cabecera(self) -> int:
        return (len(self.sync) + self.tam_long + self.tam_seq + self.tam_crc) if self.cabecera else 0

    def describir(self) -> str:
        if not self.cabecera:
            return "[ID][valor][ID][valor]…  (sin cabecera)"
        partes = "".join(f"[{b:02X}]" for b in self.sync)
        if self.tam_long:
            n = "N u8" if self.tam_long == 1 else "N u16 LE"
            partes += f"[{n}{' incl. cabecera' if self.incluye_cabecera else ''}]"
        if self.tam_seq:
            partes += "[SEQ]"
        if self.tam_crc:
            partes += "[CRC u16 LE]"
        return partes + "[ID][valor]…"


class Trama(list):
    """Los pares [(Variable, bytes_valor), ...] de una trama, más los datos de su cabecera."""
    n = None        # bytes de datos (None si el formato no lleva campo de tamaño)
    seq = None      # contador de trama (None si no lo lleva)


def crc_trama(cab: bytes, datos: bytes) -> int:
    """
    cab = la cabecera sin sync ni CRC: N y, si lo hay, SEQ.
    CRC-16/CCITT-FALSE (polinomio 0x1021, inicial 0xFFFF) desde N hasta el último
    dato, con los dos bytes del propio CRC puestos a 0. El sync no entra.
    """
    return binascii.crc_hqx(cab + b"\0\0" + datos, 0xFFFF)


def sync_desde_texto(txt) -> bytes:
    """'A5', '0xA5', 'AA 55', ['0xAA', '0x55'], 165 -> bytes."""
    if isinstance(txt, int):
        return bytes([txt])
    if isinstance(txt, (list, tuple)):
        return bytes(_a_int(x) if isinstance(x, str) and x.lower().startswith("0x") else
                     (int(x, 16) if isinstance(x, str) else int(x)) for x in txt)
    trozos = str(txt).replace(",", " ").split()
    try:
        out = bytes(int(t, 16) for t in (t[2:] if t.lower().startswith("0x") else t for t in trozos))
    except ValueError:
        raise ValueError(f"Sync no válido: '{txt}'. Escribe bytes en hex separados por espacios, p. ej. A5 o AA 55")
    return out


def sync_a_texto(b: bytes) -> str:
    return " ".join(f"{x:02X}" for x in b)


@dataclass
class Config:
    puerto: str = ""
    baudios: int = 115200
    bytesize: int = 8
    paridad: str = "N"        # N, E, O, M, S
    stopbits: float = 1
    proto: Protocolo = field(default_factory=Protocolo)
    ventana_s: float = 30.0   # ventana de tiempo de gráficas y estadísticas
    max_muestras: int = 200_000
    variables: list = field(default_factory=list)

    def por_id(self) -> dict:
        return {v.id: v for v in self.variables}


def _a_int(x):
    """Permite escribir IDs en decimal (5) o en texto hex ("0xA5")."""
    return int(x, 0) if isinstance(x, str) else int(x)


def validar_protocolo(p: Protocolo):
    if p.longitud not in ("u8", "u16", "ninguna"):
        raise ValueError("protocolo.longitud debe ser \"u8\", \"u16\" o \"ninguna\"")
    if p.cabecera and not p.sync:
        raise ValueError("Con cabecera hace falta al menos un byte de sync")
    if (p.contador or p.crc16) and not p.tam_long:
        raise ValueError("protocolo.contador y protocolo.crc16 necesitan cabecera y campo de tamaño (\"u8\" o \"u16\")")


def cargar_config(ruta: str) -> Config:
    with open(ruta, "r", encoding="utf-8") as f:
        d = json.load(f)

    serie = d.get("serie", {})
    vis = d.get("visualizacion", {})
    pr = d.get("protocolo", {})
    proto = Protocolo(
        cabecera=bool(pr.get("cabecera", True)),
        sync=sync_desde_texto(pr.get("sync", "A5")),
        longitud=str(pr.get("longitud", "u8")).lower(),
        incluye_cabecera=bool(pr.get("longitud_incluye_cabecera", False)),
        contador=bool(pr.get("contador", False)),
        crc16=bool(pr.get("crc16", False)),
    )
    validar_protocolo(proto)
    cfg = Config(
        puerto=serie.get("puerto", ""),
        baudios=int(serie.get("baudios", 115200)),
        bytesize=int(serie.get("bytesize", 8)),
        paridad=str(serie.get("paridad", "N")).upper()[:1],
        stopbits=float(serie.get("stopbits", 1)),
        proto=proto,
        ventana_s=float(vis.get("ventana_s", 30)),
        max_muestras=int(vis.get("max_muestras", 200_000)),
    )
    vistos = set()
    for i, v in enumerate(d.get("variables", [])):
        var = Variable(
            id=_a_int(v["id"]),
            nombre=str(v.get("nombre", f"ID{v['id']}")),
            tipo=normalizar_tipo(v["tipo"]),
            escala=float(v.get("escala", 1.0)),
            offset=float(v.get("offset", 0.0)),
            unidad=str(v.get("unidad", "")),
            periodo_ms=int(v.get("periodo_ms", 0)),
            color=str(v.get("color", "")),
            decimales=int(v.get("decimales", 3)),
            umbral=float(v.get("umbral", 0.0)),
            alarma_min=None if v.get("alarma_min") is None else float(v["alarma_min"]),
            alarma_max=None if v.get("alarma_max") is None else float(v["alarma_max"]),
            histeresis=float(v.get("histeresis", 0.0)),
        )
        # Las mismas comprobaciones que hace TelemUart_Init() en el micro
        if not 0 <= var.id <= 255:
            raise ValueError(f"Variable #{i} '{var.nombre}': el ID debe caber en 1 byte (0..255)")
        if (var.alarma_min is not None and var.alarma_max is not None
                and var.alarma_min >= var.alarma_max):
            raise ValueError(f"'{var.nombre}': alarma_min debe ser menor que alarma_max")
        if var.id in vistos:
            raise ValueError(f"ID {var.id} duplicado en el archivo de configuración")
        vistos.add(var.id)
        cfg.variables.append(var)

    if not cfg.variables:
        raise ValueError("El archivo de configuración no tiene variables")
    return cfg


def guardar_config(cfg: Config, ruta: str):
    d = {
        "serie": {"puerto": cfg.puerto, "baudios": cfg.baudios, "bytesize": cfg.bytesize,
                  "paridad": cfg.paridad, "stopbits": cfg.stopbits},
        "protocolo": {"cabecera": cfg.proto.cabecera, "sync": sync_a_texto(cfg.proto.sync),
                      "longitud": cfg.proto.longitud,
                      "longitud_incluye_cabecera": cfg.proto.incluye_cabecera,
                      "contador": cfg.proto.contador, "crc16": cfg.proto.crc16},
        "visualizacion": {"ventana_s": cfg.ventana_s, "max_muestras": cfg.max_muestras},
        "variables": [
            {"id": v.id, "nombre": v.nombre, "tipo": v.tipo, "escala": v.escala,
             "offset": v.offset, "unidad": v.unidad, "periodo_ms": v.periodo_ms,
             "color": v.color, "decimales": v.decimales, "umbral": v.umbral,
             "alarma_min": v.alarma_min, "alarma_max": v.alarma_max, "histeresis": v.histeresis}
            for v in cfg.variables
        ],
    }
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Decodificador (máquina de estados sobre un buffer de bytes)
# ---------------------------------------------------------------------------
class Decodificador:
    """
    Se le dan bytes tal como llegan del puerto (en trozos de cualquier tamaño)
    y devuelve las muestras y las líneas de texto completas.

    Idea clave: una trama solo se acepta si su contenido "encaja"
    exactamente con la configuración:
      - todos los ID existen,
      - ningún ID se repite en la misma trama,
      - (con campo de tamaño) la suma de (1 + tamaño) de cada par da exactamente N,
      - (con crc16) el CRC calculado aquí coincide con el recibido.
    Si no encaja, ese sync era basura: se descarta UN byte y se vuelve a
    buscar el siguiente sync (resincronización).
    """

    MAX_LINEA = 1024   # una línea de texto sin '\n' más larga que esto se corta

    def __init__(self, cfg: Config):
        self.vars = cfg.por_id()
        p = cfg.proto
        self.sync = p.sync if p.cabecera else b""
        self.tl = p.tam_long                                 # bytes del campo tamaño (0, 1, 2)
        self.ts, self.tc = p.tam_seq, p.tam_crc              # bytes de SEQ (0, 1) y de CRC (0, 2)
        self.tam_cab = p.tam_cabecera
        self.ajuste_n = p.tam_cabecera if p.incluye_cabecera else 0
        # Límites de N: el firmware nunca manda menos de un par ni más que todos a la vez.
        # Rechazar N imposibles AL MOMENTO evita quedarse esperando 255 bytes por un
        # sync falso (p. ej. un 0xA5 dentro de un valor), lo que retrasaría las tramas buenas.
        self.n_min = min(1 + v.tam for v in cfg.variables)
        self.n_max = sum(1 + v.tam for v in cfg.variables)
        self.buf = bytearray()
        self.linea = bytearray()
        self.en_pares = not self.sync      # modo C: siempre leyendo pares
        self.actual = []                   # pares de la trama en curso (modos B y C)
        # Contadores (para la barra de estado)
        self.tramas_ok = 0
        self.tramas_mal = 0
        self.bytes_rx = 0
        self.lineas_txt = 0
        self.bytes_basura = 0
        self.crc_mal = 0                   # encajaban con la configuración, pero con el CRC mal
        self.perdidas = 0                  # tramas que faltan según los saltos de SEQ
        self.ultimo_n = None               # N de la última trama buena
        self.ultimo_seq = None
        self.ultimo_salto = None           # (SEQ anterior, SEQ recibido)

    def _anotar_seq(self, seq):
        """Cuenta las tramas que faltan entre la última válida y esta."""
        if self.ultimo_seq is not None:
            # & 0xFF: la resta da la vuelta igual que el contador del micro (255 -> 0)
            faltan = (seq - self.ultimo_seq - 1) & 0xFF
            if faltan:
                self.perdidas += faltan
                self.ultimo_salto = (self.ultimo_seq, seq)
        self.ultimo_seq = seq

    def _parsear_datos(self, datos: bytes):
        """Devuelve la Trama con sus pares o None si no encaja."""
        pares, vistos, j, n = Trama(), set(), 0, len(datos)
        while j < n:
            var = self.vars.get(datos[j])
            if var is None or var.id in vistos:
                return None
            if j + 1 + var.tam > n:
                return None
            pares.append((var, bytes(datos[j + 1: j + 1 + var.tam])))
            vistos.add(var.id)
            j += 1 + var.tam
        return pares

    def _sync_en(self, b, i, L):
        """¿Empieza el sync en b[i]? -> 'si', 'no' o 'falta' (no hay bytes suficientes)."""
        S = self.sync
        trozo = b[i:i + len(S)]
        if trozo == S:
            return "si"
        if len(trozo) < len(S) and S.startswith(trozo):
            return "falta"
        return "no"

    def _descartar_texto(self):
        # Texto y tramas salen del micro como mensajes enteros por la cola de
        # Task_UartTx: una trama nunca cae a mitad de una línea. Si había texto
        # a medias, eran restos binarios (p. ej. al engancharse a mitad de trama).
        if self.linea:
            self.bytes_basura += len(self.linea)
            self.linea.clear()

    def _cerrar_trama(self, tramas):
        if self.actual:
            tramas.append(self.actual)
            self.actual = []

    def alimentar(self, datos: bytes):
        """
        Devuelve (tramas, textos):
          tramas = lista de [(Variable, bytes_valor), ...]  (una lista por trama;
                   con campo de tamaño es una Trama, que añade .n y .seq)
          textos = lista de str (líneas ASCII completas, sin '\\n')
        """
        self.bytes_rx += len(datos)
        self.buf += datos
        tramas, textos = [], []
        b, i, L = self.buf, 0, len(self.buf)
        ls, tl = len(self.sync), self.tl

        while i < L:
            # 1) ¿Empieza una cabecera aquí?
            if ls:
                m = self._sync_en(b, i, L)
                if m == "falta":
                    break                                    # esperar más bytes
                if m == "si" and tl:                         # --- modo A: sync + tamaño
                    if L - i < ls + tl:
                        break
                    n = int.from_bytes(b[i + ls: i + ls + tl], "little") - self.ajuste_n
                    ini = i + self.tam_cab
                    if not self.n_min <= n <= self.n_max or (L > ini and b[ini] not in self.vars):
                        self.tramas_mal += 1                 # N imposible o primer ID desconocido
                        i += 1
                        continue
                    if L - ini < n:
                        break                                # trama incompleta: esperar
                    pares = self._parsear_datos(b[ini: ini + n])
                    if pares is None:
                        self.tramas_mal += 1                 # no encaja -> basura, resincronizar
                        i += 1
                        continue
                    if self.tc:
                        crc_rx = int.from_bytes(b[ini - 2: ini], "little")
                        if crc_trama(bytes(b[i + ls: ini - 2]), bytes(b[ini: ini + n])) != crc_rx:
                            # Se descarta 1 byte y no toda la trama: el byte dañado podría ser N
                            self.crc_mal += 1
                            i += 1
                            continue
                    if self.ts:
                        pares.seq = b[i + ls + tl]
                        self._anotar_seq(pares.seq)
                    pares.n = self.ultimo_n = n
                    self._descartar_texto()
                    tramas.append(pares)
                    self.tramas_ok += 1
                    i = ini + n
                    continue
                if m == "si":                                # --- modo B: sync sin tamaño
                    if L - i < ls + 1:
                        break
                    if b[i + ls] not in self.vars:
                        self.tramas_mal += 1
                        i += 1
                        continue
                    self._cerrar_trama(tramas)
                    self._descartar_texto()
                    self.en_pares = True
                    self.tramas_ok += 1
                    i += ls
                    continue

            # 2) Dentro de un flujo de pares (modo B tras el sync, o modo C siempre)
            if self.en_pares:
                var = self.vars.get(b[i])
                if var is not None:
                    if L - i < 1 + var.tam:
                        break                                # esperar el valor
                    if not ls:
                        self.tramas_ok += 1                  # modo C: se cuentan pares
                    self.actual.append((var, bytes(b[i + 1: i + 1 + var.tam])))
                    i += 1 + var.tam
                    continue
                if ls:                                       # modo B: byte que no es ID -> fin
                    self._cerrar_trama(tramas)
                    self.en_pares = False

            # 3) Byte fuera de trama -> pertenece a una línea de texto
            c = b[i]
            if c == 0x0A:                                    # '\n' cierra la línea
                self._cerrar_linea(textos)
            elif c != 0x0D:                                  # '\r' se ignora
                self.linea.append(c)
                if len(self.linea) >= self.MAX_LINEA:
                    self._cerrar_linea(textos)
            i += 1

        del b[:i]                                            # quitar lo ya procesado
        self._cerrar_trama(tramas)                           # entregar ya los pares leídos
        return tramas, textos

    def _cerrar_linea(self, textos):
        if self.linea:
            txt = self.linea.decode("utf-8", errors="replace")
            # Quitar caracteres de control y bytes no válidos (restos de tramas rotas)
            txt = "".join(ch for ch in txt if (ch >= " " or ch == "\t") and ch != "\ufffd").strip()
            if txt:
                textos.append(txt)
                self.lineas_txt += 1
            self.linea.clear()


# ---------------------------------------------------------------------------
# Codificador: genera tramas igual que TelemTimer_Callback (lo usan el simulador y las pruebas)
# ---------------------------------------------------------------------------
def codificar_trama(pares, proto: Protocolo = None, seq: int = 0) -> bytes:
    """
    pares = [(Variable, valor_bruto), ...] -> bytes de la trama con el formato de proto.
    seq = número de trama; solo se usa con contador y se queda en su byte bajo.
    """
    proto = proto or Protocolo()
    datos = bytearray()
    for var, bruto in pares:
        datos.append(var.id)
        if var.tipo == "CHAR":
            bruto = bytes([int(bruto) & 0xFF])
        datos += struct.pack(TIPOS[var.tipo][0], bruto)
    if not proto.cabecera:
        return bytes(datos)
    out = bytearray(proto.sync)
    if proto.tam_long:
        n = len(datos) + (proto.tam_cabecera if proto.incluye_cabecera else 0)
        if n >= 1 << (8 * proto.tam_long):
            raise ValueError("N no cabe en el campo de tamaño")
        cab = n.to_bytes(proto.tam_long, "little")
        if proto.tam_seq:
            cab += bytes([seq & 0xFF])
        out += cab
        if proto.tam_crc:
            out += crc_trama(cab, bytes(datos)).to_bytes(2, "little")
    return bytes(out + datos)
