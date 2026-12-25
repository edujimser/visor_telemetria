"""
visor_telemetria.py - Visor de telemetría serie para el STM32 (TelemUart).

Uso:
    python visor_telemetria.py [config_telemetria.json]

Arquitectura (3 piezas, cada una en su hilo):

  [Puerto serie o Simulador]  --bytes-->  [Decodificador]  --muestras-->  cola
        (hilo lector)                     (mismo hilo)                     |
                                                                           v
                                         [GUI Qt, temporizador 25 Hz]: vacía la cola,
                                          guarda las muestras, pinta tabla y gráficas.

Regla de oro de Qt: los widgets solo se tocan desde el hilo de la GUI. Por eso
el hilo lector no pinta nada: deja las muestras en una queue.Queue (segura
entre hilos) y la GUI las recoge. Es lo mismo que haces en el micro con
la cola de FreeRTOS entre el callback del timer y Task_UartTx.
"""

import bisect
import csv
import os
import queue
import sys
import threading
import time

import numpy as np
import pyqtgraph as pg
import serial
import serial.tools.list_ports
from PySide6 import QtCore, QtGui, QtWidgets

from analisis import espectro, estadisticas
from historico import DetectorAlarmas, DetectorCambios
from protocolo import (Config, Decodificador, Protocolo, cargar_config, guardar_config,
                       sync_a_texto, sync_desde_texto, validar_protocolo)
from reproductor import Reproductor, leer_csv
from simulador import Simulador

VERSION = "1.2.0"
SIMULADOR = "SIMULADOR (sin placa)"
COLORES = ["#4FC3F7", "#FFB74D", "#81C784", "#E57373", "#BA68C8",
           "#FFF176", "#4DB6AC", "#F06292", "#A1887F", "#90A4AE"]
BAUDIOS = ["9600", "57600", "115200", "230400", "460800", "921600", "1000000", "1500000", "2000000"]


def recurso(rel):
    """Ruta a un archivo del programa, tanto en el .py como dentro del .exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def config_por_defecto():
    """
    Busca config_telemetria.json:
      1) junto al .exe (o junto a este .py), para que el usuario pueda editarlo;
      2) dentro del .exe (PyInstaller lo descomprime en sys._MEIPASS), como ejemplo.
    """
    if getattr(sys, "frozen", False):                 # ejecutable de PyInstaller
        carpetas = [os.path.dirname(sys.executable), getattr(sys, "_MEIPASS", "")]
    else:
        carpetas = [os.path.dirname(os.path.abspath(__file__))]
    for c in carpetas:
        ruta = os.path.join(c, "config_telemetria.json")
        if c and os.path.exists(ruta):
            return ruta
    return ""


# ===========================================================================
# Almacén de datos de una variable
# ===========================================================================
class Serie:
    def __init__(self, var, maximo):
        self.var = var
        self.maximo = maximo
        self.t = []          # segundos desde que se conectó (reloj del PC)
        self.v = []          # valor físico (bruto * escala + offset)
        self.ultimo_txt = "—"
        self.total = 0

    def agregar(self, t, valor, txt):
        self.t.append(t)
        self.v.append(valor)
        self.total += 1
        self.ultimo_txt = txt if txt is not None else f"{valor:.{self.var.decimales}f}"
        if len(self.t) > self.maximo * 1.2:          # recortar de golpe (más barato)
            corte = len(self.t) - self.maximo
            del self.t[:corte]
            del self.v[:corte]

    def ventana(self, desde):
        """Arrays numpy con las muestras de t >= desde (búsqueda binaria)."""
        i = bisect.bisect_left(self.t, desde)
        return np.asarray(self.t[i:], dtype=float), np.asarray(self.v[i:], dtype=float)

    def limpiar(self):
        self.t.clear(); self.v.clear(); self.total = 0; self.ultimo_txt = "—"


# ===========================================================================
# Modelo de la tabla del histórico (Qt Model/View)
# Un QTableWidget crea un objeto por celda: con 50 000 eventos iría lento.
# Un modelo solo entrega a la vista las celdas que se ven en pantalla.
# ===========================================================================
class ModeloHistorico(QtCore.QAbstractTableModel):
    COLS = ["Hora PC", "t (s)", "Tipo", "ID", "Variable", "Anterior", "Nuevo", "Δ", "Duró (s)"]

    def __init__(self, detector):
        super().__init__()
        self.det = detector
        self.filtro = None          # None = todas, o un var_id
        self.solo_alarmas = False
        self.vista = []             # eventos que pasan el filtro (orden cronológico)
        self.colores = {}

    def pasa(self, e):
        return ((self.filtro is None or e.var_id == self.filtro)
                and (not self.solo_alarmas or e.tipo != "Cambio"))

    def refiltrar(self):
        self.beginResetModel()
        self.vista = [e for e in self.det.eventos if self.pasa(e)]
        self.endResetModel()

    def nuevos(self, eventos):
        eventos = [e for e in eventos if self.pasa(e)]
        if not eventos:
            return
        # Lo más nuevo arriba: se insertan filas al principio
        self.beginInsertRows(QtCore.QModelIndex(), 0, len(eventos) - 1)
        self.vista.extend(eventos)
        self.endInsertRows()
        if len(self.vista) > self.det.max_eventos * 1.2:
            self.refiltrar()

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.vista)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return len(self.COLS)

    def evento(self, fila):
        return self.vista[len(self.vista) - 1 - fila]

    def data(self, idx, rol=QtCore.Qt.DisplayRole):
        if not idx.isValid():
            return None
        e = self.evento(idx.row())
        c = idx.column()
        if rol == QtCore.Qt.DisplayRole:
            if c == 0: return e.hora
            if c == 1: return f"{e.t:.3f}"
            if c == 2: return e.tipo
            if c == 3: return str(e.var_id)
            if c == 4: return e.nombre
            if c == 5: return e.anterior
            if c == 6: return f"{e.nuevo} {e.unidad}".strip()
            if c == 7: return "" if e.anterior == "—" or e.tipo == "Fin alarma" else f"{e.delta:+.6g}"
            if c == 8: return "" if e.duro_s != e.duro_s else f"{e.duro_s:.3f}"   # NaN != NaN
        elif rol == QtCore.Qt.ForegroundRole:
            if c == 2 and e.tipo.startswith("ALARMA"):
                return QtGui.QColor("#FFFFFF")
            if c == 4 and e.var_id in self.colores:
                return QtGui.QColor(self.colores[e.var_id])
            if c == 7 and e.anterior != "—" and e.tipo == "Cambio":
                return QtGui.QColor("#2E7D32" if e.delta > 0 else "#C62828")
        elif rol == QtCore.Qt.BackgroundRole and c == 2:
            if e.tipo.startswith("ALARMA"):
                return QtGui.QColor("#C62828")
            if e.tipo == "Fin alarma":
                return QtGui.QColor("#C8E6C9")
        elif rol == QtCore.Qt.TextAlignmentRole and c not in (0, 2, 4):
            return int(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        return None

    def headerData(self, sec, orient, rol=QtCore.Qt.DisplayRole):
        if rol == QtCore.Qt.DisplayRole and orient == QtCore.Qt.Horizontal:
            return self.COLS[sec]
        return None


# ===========================================================================
# Hilo lector del puerto serie
# ===========================================================================
class LectorSerie:
    def __init__(self, ajustes, entrada, error):
        self.ajustes = ajustes            # dict para serial.Serial(...)
        self.entrada = entrada            # función(bytes)
        self.error = error                # función(str)
        self._parar = threading.Event()
        self._hilo = None
        self.ser = None

    def iniciar(self):
        self.ser = serial.Serial(timeout=0.05, **self.ajustes)   # lanza excepción si no abre
        self._parar.clear()
        self._hilo = threading.Thread(target=self._bucle, daemon=True, name="LectorSerie")
        self._hilo.start()

    def detener(self):
        self._parar.set()
        if self._hilo:
            self._hilo.join(timeout=1)
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass

    def _bucle(self):
        while not self._parar.is_set():
            try:
                datos = self.ser.read(self.ser.in_waiting or 1)
            except Exception as e:                 # cable desconectado, etc.
                self.error(f"Error leyendo el puerto: {e}")
                return
            if datos:
                self.entrada(datos)


# ===========================================================================
# Ventana principal
# ===========================================================================
class Visor(QtWidgets.QMainWindow):
    def __init__(self, ruta_config=None):
        super().__init__()
        self.cfg = Config()
        self.ruta_config = None
        self.series = {}               # id -> Serie
        self.detector = DetectorCambios()
        self.alarmas = DetectorAlarmas()
        self.reproductor = None        # Reproductor de CSV (si se está reproduciendo)
        self.t_fin = None              # reloj congelado al desconectar
        self.eventos_nuevos = []       # eventos aún no enviados a la tabla del histórico
        self.cola = queue.Queue()      # hilo lector -> GUI
        self.fuente = None             # LectorSerie o Simulador
        self.deco = None
        self.t0 = None
        self.csv_f = None
        self.csv_w = None
        self.rx_ultimo = 0.0
        self.ultimo_bytes = 0
        self.ultimo_ok = 0
        self.ultimo_t_tasa = time.perf_counter()

        self.setWindowTitle(f"Visor de telemetría STM32 v{VERSION}")
        self.resize(1500, 900)
        pg.setConfigOptions(antialias=True)
        self._construir_ui()

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._refrescar)
        self.timer.start(40)           # 25 Hz
        self._cont_refresco = 0

        ajustes = QtCore.QSettings("TelemetriaSerial", "Visor")
        ruta = ruta_config or ajustes.value("ultima_config", "")
        if not ruta:
            ruta = config_por_defecto()
        if ruta and os.path.exists(ruta):
            self._abrir_config(ruta)

    # ------------------------------------------------------------------ UI
    def _construir_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        lay = QtWidgets.QHBoxLayout(central)

        # ---- Panel izquierdo
        izq = QtWidgets.QWidget()
        li = QtWidgets.QVBoxLayout(izq); li.setContentsMargins(0, 0, 4, 0)

        g = QtWidgets.QGroupBox("Configuración"); f = QtWidgets.QVBoxLayout(g)
        self.lbl_cfg = QtWidgets.QLabel("Sin archivo"); self.lbl_cfg.setWordWrap(True)
        b_abrir = QtWidgets.QPushButton("Abrir configuración…"); b_abrir.clicked.connect(self._dialogo_abrir)
        b_recargar = QtWidgets.QPushButton("Recargar"); b_recargar.clicked.connect(
            lambda: self.ruta_config and self._abrir_config(self.ruta_config))
        b_guardar = QtWidgets.QPushButton("Guardar puerto en la config"); b_guardar.clicked.connect(self._guardar_config)
        for w in (self.lbl_cfg, b_abrir, b_recargar, b_guardar):
            f.addWidget(w)
        li.addWidget(g)

        g = QtWidgets.QGroupBox("Conexión"); f = QtWidgets.QFormLayout(g)
        fila = QtWidgets.QHBoxLayout()
        self.cb_puerto = QtWidgets.QComboBox(); self.cb_puerto.setMinimumWidth(150)
        b_ref = QtWidgets.QToolButton(); b_ref.setText("⟳"); b_ref.setToolTip("Buscar puertos")
        b_ref.clicked.connect(self._listar_puertos)
        fila.addWidget(self.cb_puerto, 1); fila.addWidget(b_ref)
        f.addRow("Puerto", fila)
        self.cb_baud = QtWidgets.QComboBox(); self.cb_baud.setEditable(True); self.cb_baud.addItems(BAUDIOS)
        f.addRow("Baudios", self.cb_baud)
        self.cb_bits = QtWidgets.QComboBox(); self.cb_bits.addItems(["8", "7"])
        f.addRow("Bytesize", self.cb_bits)
        self.cb_par = QtWidgets.QComboBox(); self.cb_par.addItems(["None", "Even", "Odd"])
        f.addRow("Paridad", self.cb_par)
        self.cb_stop = QtWidgets.QComboBox(); self.cb_stop.addItems(["1", "2"])
        f.addRow("Bits de parada", self.cb_stop)
        self.b_con = QtWidgets.QPushButton("Conectar"); self.b_con.clicked.connect(self._conectar)
        self.b_des = QtWidgets.QPushButton("Desconectar"); self.b_des.clicked.connect(self._desconectar)
        self.b_des.setEnabled(False)
        f.addRow(self.b_con); f.addRow(self.b_des)
        li.addWidget(g)

        g = QtWidgets.QGroupBox("Indicadores"); f = QtWidgets.QFormLayout(g)
        self.led_rx = QtWidgets.QLabel("●"); self.led_estado = QtWidgets.QLabel("●")
        fila = QtWidgets.QHBoxLayout(); fila.addWidget(QtWidgets.QLabel("RX")); fila.addWidget(self.led_rx)
        fila.addSpacing(20); fila.addWidget(QtWidgets.QLabel("Estado")); fila.addWidget(self.led_estado); fila.addStretch()
        f.addRow(fila)
        self.lbl_ok = QtWidgets.QLabel("0"); self.lbl_mal = QtWidgets.QLabel("0")
        self.lbl_tps = QtWidgets.QLabel("0"); self.lbl_bytes = QtWidgets.QLabel("0")
        self.lbl_txt = QtWidgets.QLabel("0")
        self.lbl_mal.setToolTip("Bytes 0xA5 cuyo contenido no encajaba con la configuración.\n"
                                "Unos pocos al conectar es normal (te enganchas a mitad de trama).\n"
                                "Si suben sin parar: baudios mal o la config no coincide con el firmware.")
        f.addRow("Tramas OK", self.lbl_ok); f.addRow("Tramas mal", self.lbl_mal)
        self.lbl_seq = QtWidgets.QLabel("—"); self.lbl_tam = QtWidgets.QLabel("—")
        self.lbl_seq.setToolTip("Contador (SEQ) de la última trama buena: 0..255 y vuelve a 0.")
        self.lbl_tam.setToolTip("Bytes de la última trama buena, con cabecera. N = solo los datos [ID][valor].")
        f.addRow("Contador", self.lbl_seq); f.addRow("Tamaño trama", self.lbl_tam)
        self.lbl_crc = QtWidgets.QLabel("—"); self.lbl_perd = QtWidgets.QLabel("—")
        self.lbl_salto = QtWidgets.QLabel("—")
        self.lbl_crc.setToolTip("«sí»: la trama lleva CRC de 16 bits (2 bytes) y se comprueba.\n"
                                "«mal»: tramas con buen aspecto pero con algún byte dañado: se descartan enteras.")
        self.lbl_perd.setToolTip("Tramas que faltan según los saltos del número de trama (SEQ).\n"
                                 "Incluye las dañadas y las que el micro preparó pero no pudo enviar.\n"
                                 "Un reinicio de la placa también provoca un salto.")
        self.lbl_salto.setToolTip("SEQ de la última trama buena → SEQ de la siguiente que llegó.\n"
                                  "Si salta a 0, lo más probable es que se haya reiniciado la placa.")
        f.addRow("CRC-16", self.lbl_crc); f.addRow("Tramas perdidas", self.lbl_perd)
        f.addRow("Último salto", self.lbl_salto)
        f.addRow("Tramas/s", self.lbl_tps); f.addRow("Bytes RX", self.lbl_bytes)
        f.addRow("Líneas texto", self.lbl_txt)
        self.lbl_alarmas = QtWidgets.QLabel("0 activas")
        f.addRow("Alarmas", self.lbl_alarmas)
        self.chk_pitido = QtWidgets.QCheckBox("Pitido al saltar una alarma")
        f.addRow(self.chk_pitido)
        li.addWidget(g)
        g = QtWidgets.QGroupBox("Protocolo (formato de trama)"); f = QtWidgets.QFormLayout(g)
        self.chk_cab = QtWidgets.QCheckBox("Trama con cabecera")
        self.chk_cab.setToolTip("Desmárcalo si el micro manda solo pares [ID][valor] seguidos, sin sync ni tamaño")
        f.addRow(self.chk_cab)
        self.le_sync = QtWidgets.QLineEdit("A5")
        self.le_sync.setToolTip("Byte(s) fijos de inicio en hexadecimal, separados por espacios: A5 · AA 55 · 7E")
        f.addRow("Sync (hex)", self.le_sync)
        self.cb_long = QtWidgets.QComboBox()
        for txt, val in (("1 byte (uint8)", "u8"), ("2 bytes (uint16 LE)", "u16"), ("Sin campo de tamaño", "ninguna")):
            self.cb_long.addItem(txt, val)
        self.cb_long.setToolTip("Campo N detrás del sync con el nº de bytes de datos")
        f.addRow("Tamaño", self.cb_long)
        self.chk_incl = QtWidgets.QCheckBox("N cuenta también la cabecera")
        f.addRow(self.chk_incl)
        self.chk_seq = QtWidgets.QCheckBox("Lleva contador de trama (1 byte)")
        self.chk_seq.setToolTip("Márcalo si detrás de N va [SEQ]")
        f.addRow(self.chk_seq)
        self.chk_crc = QtWidgets.QCheckBox("Lleva CRC de 16 bits (2 bytes)")
        self.chk_crc.setToolTip("Márcalo si la cabecera termina en [CRC bajo][CRC alto]")
        f.addRow(self.chk_crc)
        self.lbl_formato = QtWidgets.QLabel(""); self.lbl_formato.setWordWrap(True)
        self.lbl_formato.setStyleSheet("font-family:Consolas,monospace; color:#1565C0;")
        f.addRow(self.lbl_formato)
        for w in (self.chk_cab, self.chk_incl, self.chk_seq, self.chk_crc):
            w.toggled.connect(self._proto_cambiado)
        self.le_sync.textChanged.connect(self._proto_cambiado)
        self.cb_long.currentIndexChanged.connect(self._proto_cambiado)
        li.addWidget(g)

        g = QtWidgets.QGroupBox("Visualización"); f = QtWidgets.QFormLayout(g)
        self.sp_ventana = QtWidgets.QDoubleSpinBox(); self.sp_ventana.setRange(1, 3600)
        self.sp_ventana.setSuffix(" s"); self.sp_ventana.setValue(30)
        self.sp_ventana.setToolTip("Las gráficas y las estadísticas usan solo los últimos N segundos")
        f.addRow("Ventana", self.sp_ventana)
        self.chk_pausa = QtWidgets.QCheckBox("Pausar gráficas")
        self.chk_pausa.setToolTip("Congela el dibujo para hacer zoom; los datos se siguen guardando")
        f.addRow(self.chk_pausa)
        b_limpiar = QtWidgets.QPushButton("Limpiar datos"); b_limpiar.clicked.connect(self._limpiar)
        f.addRow(b_limpiar)
        li.addWidget(g)

        g = QtWidgets.QGroupBox("Grabación CSV"); f = QtWidgets.QVBoxLayout(g)
        self.b_grabar = QtWidgets.QPushButton("Iniciar grabación…"); self.b_grabar.clicked.connect(self._grabar)
        self.lbl_grab = QtWidgets.QLabel("Sin grabar"); self.lbl_grab.setWordWrap(True)
        f.addWidget(self.b_grabar); f.addWidget(self.lbl_grab)
        li.addWidget(g)

        g = QtWidgets.QGroupBox("Reproducir CSV grabado"); f = QtWidgets.QFormLayout(g)
        self.cb_vel = QtWidgets.QComboBox()
        for txt, vel in (("x1 (tiempo real)", 1), ("x2", 2), ("x5", 5), ("x10", 10), ("x50", 50),
                         ("Instantáneo (todo de golpe)", 0)):
            self.cb_vel.addItem(txt, vel)
        self.cb_vel.setToolTip("Instantáneo carga toda la sesión y ajusta la ventana para verla entera")
        f.addRow("Velocidad", self.cb_vel)
        b_rep = QtWidgets.QPushButton("Reproducir CSV…"); b_rep.clicked.connect(self._reproducir)
        f.addRow(b_rep)
        self.lbl_rep = QtWidgets.QLabel(""); self.lbl_rep.setWordWrap(True)
        f.addRow(self.lbl_rep)
        li.addWidget(g)

        li.addStretch()
        self._led(self.led_rx, "#444"); self._led(self.led_estado, "#444")
        scroll = QtWidgets.QScrollArea(); scroll.setWidget(izq); scroll.setWidgetResizable(True)
        scroll.setFixedWidth(300); scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        lay.addWidget(scroll)

        # ---- Zona central: tabla arriba, pestañas abajo
        split = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        lay.addWidget(split, 1)

        self.COLS = ["Graf.", "Comp.", "ID", "Nombre", "Tipo", "Valor", "Unidad", "Muestras",
                     "Periodo ms", "Jitter ms", "Hueco máx ms", "Perdidas",
                     "Media", "σ", "Mín", "Máx", "Pico-pico", "Ruido", "Deriva /s", "CV %"]
        self.tabla = QtWidgets.QTableWidget(0, len(self.COLS))
        self.tabla.setHorizontalHeaderLabels(self.COLS)
        self.tabla.verticalHeader().setVisible(False)
        self.tabla.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tabla.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        cab = self.tabla.horizontalHeader()
        cab.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        cab.setStretchLastSection(False)
        ayudas = {
            "Graf.": "Mostrar en la pestaña Gráficas", "Comp.": "Superponer en la pestaña Comparar",
            "Periodo ms": "Periodo REAL medio entre muestras y, entre paréntesis, el periodo_ms del JSON.\n"
                          "Naranja si se desvía más de un 10 % o si se pierden muestras.",
            "Jitter ms": "Variación del periodo (σ). Incluye el jitter del USB y de Windows (unos ms)",
            "Hueco máx ms": "El mayor tiempo sin recibir esta variable en la ventana",
            "Perdidas": "Muestras que deberían haber llegado y no llegaron (huecos ≥ 1,5 periodos)",
            "Valor": "Fondo rojo = la variable está en alarma (fuera de alarma_min / alarma_max)",
            "σ": "Desviación típica en la ventana: cuánto se aleja la señal de su media",
            "Ruido": "Ruido rápido: σ de las diferencias entre muestras / √2. No le afecta la deriva lenta",
            "Deriva /s": "Pendiente de la recta de ajuste: cuánto sube o baja por segundo",
            "CV %": "Coeficiente de variación: σ / |media| × 100",
            "Pico-pico": "Máx − Mín en la ventana",
        }
        for i, c in enumerate(self.COLS):
            if c in ayudas:
                self.tabla.horizontalHeaderItem(i).setToolTip(ayudas[c])
        self.tabla.itemChanged.connect(self._check_cambiado)
        split.addWidget(self.tabla)

        self.tabs = QtWidgets.QTabWidget()
        split.addWidget(self.tabs)
        split.setSizes([260, 640])

        # Pestaña Gráficas: una gráfica por variable marcada, eje X enlazado
        self.glw = pg.GraphicsLayoutWidget()
        self.tabs.addTab(self.glw, "Gráficas")
        self.plots = {}   # id -> (PlotItem, curva)

        # Pestaña Comparar: todas en la misma gráfica
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        fila = QtWidgets.QHBoxLayout()
        self.rb_crudo = QtWidgets.QRadioButton("Valores reales")
        self.rb_media = QtWidgets.QRadioButton("Restar la media (ver solo variaciones)")
        self.rb_z = QtWidgets.QRadioButton("Normalizar (z = (x − media) / σ)")
        self.rb_z.setToolTip("Pone todas las señales en la misma escala para comparar su forma,\n"
                             "aunque una valga 1234 y otra 3.14")
        self.rb_z.setChecked(True)
        for rb in (self.rb_crudo, self.rb_media, self.rb_z):
            fila.addWidget(rb)
        fila.addStretch()
        l.addLayout(fila)
        self.pw_comp = pg.PlotWidget(); self.pw_comp.showGrid(x=True, y=True, alpha=0.3)
        self.pw_comp.addLegend(); self.pw_comp.setLabel("bottom", "tiempo", "s")
        l.addWidget(self.pw_comp)
        self.lbl_corr = QtWidgets.QLabel("")
        l.addWidget(self.lbl_corr)
        self.curvas_comp = {}
        self.tabs.addTab(w, "Comparar")

        # Pestaña Estabilidad: señal con media y bandas ±σ, histograma y resumen
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        fila = QtWidgets.QHBoxLayout()
        fila.addWidget(QtWidgets.QLabel("Variable:"))
        self.cb_est = QtWidgets.QComboBox(); self.cb_est.setMinimumWidth(200)
        fila.addWidget(self.cb_est)
        fila.addStretch()
        l.addLayout(fila)
        h = QtWidgets.QHBoxLayout()
        self.pw_est = pg.PlotWidget(); self.pw_est.showGrid(x=True, y=True, alpha=0.3)
        self.pw_est.setLabel("bottom", "tiempo", "s")
        self.c_est = self.pw_est.plot(pen=pg.mkPen("#4FC3F7", width=1.5))
        self.l_media = pg.InfiniteLine(angle=0, pen=pg.mkPen("#FFFFFF", width=1.5))
        self.l_s1 = [pg.InfiniteLine(angle=0, pen=pg.mkPen("#81C784", style=QtCore.Qt.DashLine)) for _ in range(2)]
        self.l_s2 = [pg.InfiniteLine(angle=0, pen=pg.mkPen("#E57373", style=QtCore.Qt.DotLine)) for _ in range(2)]
        # Límites de alarma (naranja); ocultos si la variable no tiene
        self.l_alarma = [pg.InfiniteLine(angle=0, pen=pg.mkPen("#FF9800", width=2)) for _ in range(2)]
        for it in [self.l_media] + self.l_s1 + self.l_s2 + self.l_alarma:
            self.pw_est.addItem(it)
        h.addWidget(self.pw_est, 3)
        der = QtWidgets.QVBoxLayout()
        self.pw_hist = pg.PlotWidget(title="Histograma"); self.pw_hist.setLabel("bottom", "valor")
        self.pw_hist.setLabel("left", "nº muestras")
        self.hist = pg.BarGraphItem(x=[], height=[], width=1, brush="#4FC3F7")
        self.pw_hist.addItem(self.hist)
        der.addWidget(self.pw_hist)
        self.pw_fft = pg.PlotWidget(title="Espectro (FFT)"); self.pw_fft.showGrid(x=True, y=True, alpha=0.3)
        self.pw_fft.setLabel("bottom", "frecuencia", "Hz"); self.pw_fft.setLabel("left", "amplitud")
        self.c_fft = self.pw_fft.plot(pen=pg.mkPen("#4FC3F7", width=1.5), fillLevel=0,
                                      brush=pg.mkBrush(79, 195, 247, 60))
        self.l_fft = pg.InfiniteLine(angle=90, pen=pg.mkPen("#FFEB3B", style=QtCore.Qt.DashLine))
        self.pw_fft.addItem(self.l_fft)
        der.addWidget(self.pw_fft)
        h.addLayout(der, 2)
        l.addLayout(h, 1)
        self.lbl_est = QtWidgets.QLabel("—"); self.lbl_est.setTextFormat(QtCore.Qt.RichText)
        self.lbl_est.setWordWrap(True)
        l.addWidget(self.lbl_est)
        self.tabs.addTab(w, "Estabilidad")

        # Pestaña Histórico: registro de cambios de valor
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        fila = QtWidgets.QHBoxLayout()
        fila.addWidget(QtWidgets.QLabel("Variable:"))
        self.cb_hist = QtWidgets.QComboBox(); self.cb_hist.setMinimumWidth(180)
        self.cb_hist.currentIndexChanged.connect(self._filtro_hist)
        fila.addWidget(self.cb_hist)
        fila.addSpacing(15)
        fila.addWidget(QtWidgets.QLabel("Umbral:"))
        self.sp_umbral = QtWidgets.QDoubleSpinBox(); self.sp_umbral.setDecimals(4)
        self.sp_umbral.setRange(0, 1e9); self.sp_umbral.setEnabled(False)
        self.sp_umbral.setToolTip("Cambio mínimo (en unidades físicas) para apuntar un evento.\n"
                                  "0 = cualquier cambio. Súbelo en señales con ruido (F32, ADC)\n"
                                  "o el histórico se llenará con cada muestra.\n"
                                  "Elige una variable concreta para editarlo; se guarda con «Guardar puerto en la config».")
        self.sp_umbral.valueChanged.connect(self._umbral_cambiado)
        fila.addWidget(self.sp_umbral)
        fila.addSpacing(15)
        self.chk_solo_alarmas = QtWidgets.QCheckBox("Solo alarmas")
        self.chk_solo_alarmas.toggled.connect(self._filtro_hist)
        fila.addWidget(self.chk_solo_alarmas)
        fila.addStretch()
        self.lbl_hist = QtWidgets.QLabel("0 eventos")
        fila.addWidget(self.lbl_hist)
        b_exp = QtWidgets.QPushButton("Exportar CSV…"); b_exp.clicked.connect(self._exportar_hist)
        b_lim = QtWidgets.QPushButton("Limpiar"); b_lim.clicked.connect(self._limpiar_hist)
        fila.addWidget(b_exp); fila.addWidget(b_lim)
        l.addLayout(fila)
        self.modelo_hist = ModeloHistorico(self.detector)
        self.tv_hist = QtWidgets.QTableView(); self.tv_hist.setModel(self.modelo_hist)
        self.tv_hist.verticalHeader().setVisible(False)
        self.tv_hist.verticalHeader().setDefaultSectionSize(22)
        self.tv_hist.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.tv_hist.setAlternatingRowColors(True)
        self.tv_hist.horizontalHeader().setStretchLastSection(True)
        for c, ancho in enumerate([110, 80, 95, 40, 120, 130, 130, 100]):
            self.tv_hist.setColumnWidth(c, ancho)
        self.tv_hist.doubleClicked.connect(self._ir_a_evento)
        l.addWidget(self.tv_hist)
        l.addWidget(QtWidgets.QLabel("<span style='color:#888'>Solo se apunta cuando el valor cambia (más que el umbral). "
                                     "«Duró» = tiempo que estuvo el valor anterior. "
                                     "Doble clic en un evento = verlo en Gráficas (se pausan).</span>"))
        self.tabs.addTab(w, "Histórico")

        # Pestaña Consola: líneas de texto [GEN]... y depuración de tramas
        w = QtWidgets.QWidget(); l = QtWidgets.QVBoxLayout(w)
        fila = QtWidgets.QHBoxLayout()
        self.chk_hora = QtWidgets.QCheckBox("Marcas de tiempo"); self.chk_hora.setChecked(True)
        self.chk_hex = QtWidgets.QCheckBox("Mostrar cada trama decodificada (depuración)")
        b = QtWidgets.QPushButton("Limpiar"); fila.addWidget(self.chk_hora); fila.addWidget(self.chk_hex)
        fila.addStretch(); fila.addWidget(b)
        l.addLayout(fila)
        self.consola = QtWidgets.QPlainTextEdit(); self.consola.setReadOnly(True)
        self.consola.setMaximumBlockCount(5000)
        self.consola.setStyleSheet("background:#111; color:#ddd; font-family:Consolas,monospace;")
        b.clicked.connect(self.consola.clear)
        l.addWidget(self.consola)
        self.tabs.addTab(w, "Consola")

        self._proto_a_ui(Protocolo())
        self.statusBar().showMessage("Abre un archivo de configuración para empezar")
        self._listar_puertos()

    @staticmethod
    def _led(lbl, color):
        lbl.setStyleSheet(f"color:{color}; font-size:18px;")

    # ------------------------------------------------------------ config
    def _dialogo_abrir(self):
        ruta, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Abrir configuración", "", "JSON (*.json)")
        if ruta:
            self._abrir_config(ruta)

    def _abrir_config(self, ruta):
        if self.fuente:
            self._desconectar()
        try:
            cfg = cargar_config(ruta)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Error en la configuración", f"{ruta}\n\n{e}")
            return
        self.cfg, self.ruta_config = cfg, ruta
        QtCore.QSettings("TelemetriaSerial", "Visor").setValue("ultima_config", ruta)
        self.lbl_cfg.setText(f"{os.path.basename(ruta)}\n{len(cfg.variables)} variables")
        self.lbl_cfg.setToolTip(ruta)

        # Ajustes del puerto desde el archivo (se pueden cambiar a mano en la GUI)
        if cfg.puerto:
            i = self.cb_puerto.findData(cfg.puerto)
            if i < 0:
                self.cb_puerto.addItem(f"{cfg.puerto} (no encontrado)", cfg.puerto)
                i = self.cb_puerto.count() - 1
            self.cb_puerto.setCurrentIndex(i)
        self.cb_baud.setCurrentText(str(cfg.baudios))
        self.cb_bits.setCurrentText(str(cfg.bytesize))
        self.cb_par.setCurrentIndex({"N": 0, "E": 1, "O": 2}.get(cfg.paridad, 0))
        self.cb_stop.setCurrentText(str(int(cfg.stopbits)))
        self.sp_ventana.setValue(cfg.ventana_s)
        self._proto_a_ui(cfg.proto)

        for i, v in enumerate(cfg.variables):
            if not v.color:
                v.color = COLORES[i % len(COLORES)]
        self.series = {v.id: Serie(v, cfg.max_muestras) for v in cfg.variables}
        self._rellenar_tabla()
        self.cb_est.clear()
        for v in cfg.variables:
            self.cb_est.addItem(f"{v.id}: {v.nombre}", v.id)
        self.cb_hist.blockSignals(True)
        self.cb_hist.clear()
        self.cb_hist.addItem("Todas", None)
        for v in cfg.variables:
            self.cb_hist.addItem(f"{v.id}: {v.nombre}", v.id)
        self.cb_hist.blockSignals(False)
        self.modelo_hist.colores = {v.id: v.color for v in cfg.variables}
        self._limpiar_hist()
        self._filtro_hist()
        self._reconstruir_graficas()
        self._reconstruir_comparar()
        self.statusBar().showMessage(f"Configuración cargada: {ruta}")

    def _guardar_config(self):
        if not self.ruta_config:
            return
        self.cfg.puerto = self.cb_puerto.currentData() or ""
        if self.cfg.puerto == SIMULADOR:
            self.cfg.puerto = ""
        self.cfg.baudios = int(self.cb_baud.currentText())
        self.cfg.bytesize = int(self.cb_bits.currentText())
        self.cfg.paridad = "NEO"[self.cb_par.currentIndex()]
        self.cfg.stopbits = float(self.cb_stop.currentText())
        self.cfg.ventana_s = self.sp_ventana.value()
        try:
            self.cfg.proto = self._proto_desde_ui()
        except ValueError as e:
            QtWidgets.QMessageBox.critical(self, "Protocolo", str(e)); return
        guardar_config(self.cfg, self.ruta_config)
        self.statusBar().showMessage(f"Guardado en {self.ruta_config}")

    def _rellenar_tabla(self):
        self.tabla.blockSignals(True)
        self.tabla.setRowCount(len(self.cfg.variables))
        for fila, v in enumerate(self.cfg.variables):
            for col in (0, 1):
                it = QtWidgets.QTableWidgetItem()
                it.setFlags(QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsEnabled)
                it.setCheckState(QtCore.Qt.Checked if col == 0 else QtCore.Qt.Unchecked)
                it.setData(QtCore.Qt.UserRole, v.id)
                self.tabla.setItem(fila, col, it)
            textos = [str(v.id), v.nombre, v.tipo, "—", v.unidad] + [""] * (len(self.COLS) - 7)
            for k, txt in enumerate(textos):
                it = QtWidgets.QTableWidgetItem(txt)
                if k >= 3:
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                self.tabla.setItem(fila, 2 + k, it)
            self.tabla.item(fila, 3).setForeground(QtGui.QColor(v.color))
            f = self.tabla.item(fila, 5).font(); f.setBold(True); self.tabla.item(fila, 5).setFont(f)
        self.tabla.blockSignals(False)

    def _marcadas(self, col):
        ids = []
        for fila in range(self.tabla.rowCount()):
            it = self.tabla.item(fila, col)
            if it and it.checkState() == QtCore.Qt.Checked:
                ids.append(it.data(QtCore.Qt.UserRole))
        return ids

    def _check_cambiado(self, it):
        if it.column() == 0:
            self._reconstruir_graficas()
        elif it.column() == 1:
            self._reconstruir_comparar()

    def _reconstruir_graficas(self):
        self.glw.clear()
        self.plots = {}
        primero = None
        for vid in self._marcadas(0):
            v = self.series[vid].var
            p = self.glw.addPlot(title=f"{v.nombre} [{v.unidad}]" if v.unidad else v.nombre)
            p.showGrid(x=True, y=True, alpha=0.3)
            if primero is None:
                primero = p
            else:
                p.setXLink(primero)
            curva = p.plot(pen=pg.mkPen(v.color, width=1.5),
                           stepMode="right" if v.tipo == "BOOL" else None)
            for lim in (v.alarma_min, v.alarma_max):
                if lim is not None:
                    p.addItem(pg.InfiniteLine(lim, angle=0, pen=pg.mkPen("#FF9800", width=1, style=QtCore.Qt.DashLine)))
            self.plots[vid] = (p, curva)
            self.glw.nextRow()
        if self.plots:
            list(self.plots.values())[-1][0].setLabel("bottom", "tiempo", "s")

    def _reconstruir_comparar(self):
        self.pw_comp.clear()
        if self.pw_comp.plotItem.legend:
            self.pw_comp.plotItem.legend.clear()
        self.curvas_comp = {}
        for vid in self._marcadas(1):
            v = self.series[vid].var
            self.curvas_comp[vid] = self.pw_comp.plot(pen=pg.mkPen(v.color, width=1.5), name=v.nombre)

    # ----------------------------------------------------------- conexión
    def _listar_puertos(self):
        actual = self.cb_puerto.currentData()
        self.cb_puerto.clear()
        for p in sorted(serial.tools.list_ports.comports(), key=lambda p: p.device):
            self.cb_puerto.addItem(f"{p.device} — {p.description}", p.device)
        self.cb_puerto.addItem(SIMULADOR, SIMULADOR)
        i = self.cb_puerto.findData(actual or self.cfg.puerto)
        if i >= 0:
            self.cb_puerto.setCurrentIndex(i)

    def _entrada(self, datos):
        """Se ejecuta en el hilo lector: decodifica y deja el resultado en la cola."""
        t = time.perf_counter()
        tramas, textos = self.deco.alimentar(datos)
        if tramas or textos:
            self.cola.put((t, tramas, textos))
        self.rx_ultimo = t

    def _error_hilo(self, msg):
        self.cola.put(("ERROR", msg))

    def _conectar(self):
        if not self.cfg.variables:
            QtWidgets.QMessageBox.warning(self, "Falta configuración", "Abre primero un archivo de configuración.")
            return
        try:
            self.cfg.proto = self._proto_desde_ui()
        except ValueError as e:
            QtWidgets.QMessageBox.critical(self, "Protocolo", str(e)); return
        self._desconectar()
        self.deco = Decodificador(self.cfg)
        self.t0 = time.perf_counter()
        self.t_fin = None
        for s in self.series.values():
            s.limpiar()
        self._limpiar_hist()
        puerto = self.cb_puerto.currentData()
        try:
            if puerto == SIMULADOR:
                self.fuente = Simulador(self.cfg, self._entrada)
                desc = "Simulador"
            else:
                ajustes = dict(port=puerto, baudrate=int(self.cb_baud.currentText()),
                               bytesize=int(self.cb_bits.currentText()),
                               parity="NEO"[self.cb_par.currentIndex()],
                               stopbits=float(self.cb_stop.currentText()))
                self.fuente = LectorSerie(ajustes, self._entrada, self._error_hilo)
                desc = f"{puerto} · {ajustes['baudrate']} baudios"
            self.fuente.iniciar()
        except Exception as e:
            self.fuente = None
            QtWidgets.QMessageBox.critical(self, "No se pudo conectar", str(e))
            return
        self.b_con.setEnabled(False); self.b_des.setEnabled(True)
        self._led(self.led_estado, "#00E000")
        self.setWindowTitle(f"{desc} — Visor de telemetría STM32 v{VERSION}")
        self._log(f"--- Conectado: {desc} · formato {self.cfg.proto.describir()}")

    def _desconectar(self):
        if self.fuente or self.reproductor:
            self.t_fin = self._reloj()            # congelar el eje de tiempo donde estaba
        if self.fuente:
            self.fuente.detener()
            self.fuente = None
            self._log("--- Desconectado")
        if self.reproductor:
            self.reproductor.detener()
            self.reproductor = None
            self._log("--- Reproducción detenida")
            self.lbl_rep.setText("Detenida")
        self.b_con.setEnabled(True); self.b_des.setEnabled(False)
        self._led(self.led_estado, "#444"); self._led(self.led_rx, "#444")

    # ----------------------------------------------------------- protocolo
    def _proto_a_ui(self, p):
        for w in (self.chk_cab, self.le_sync, self.cb_long, self.chk_incl, self.chk_seq,
                  self.chk_crc):
            w.blockSignals(True)
        self.chk_cab.setChecked(p.cabecera)
        self.le_sync.setText(sync_a_texto(p.sync))
        self.cb_long.setCurrentIndex(max(0, self.cb_long.findData(p.longitud)))
        self.chk_incl.setChecked(p.incluye_cabecera)
        self.chk_seq.setChecked(p.contador); self.chk_crc.setChecked(p.crc16)
        for w in (self.chk_cab, self.le_sync, self.cb_long, self.chk_incl, self.chk_seq,
                  self.chk_crc):
            w.blockSignals(False)
        self._proto_cambiado()

    def _proto_desde_ui(self):
        con_tam = self.chk_cab.isChecked() and self.cb_long.currentData() != "ninguna"
        p = Protocolo(cabecera=self.chk_cab.isChecked(),
                      sync=sync_desde_texto(self.le_sync.text()) if self.chk_cab.isChecked() else b"",
                      longitud=self.cb_long.currentData(),
                      incluye_cabecera=self.chk_incl.isChecked(),
                      contador=con_tam and self.chk_seq.isChecked(),
                      crc16=con_tam and self.chk_crc.isChecked())
        validar_protocolo(p)
        return p

    def _proto_cambiado(self, *_):
        cab = self.chk_cab.isChecked()
        self.le_sync.setEnabled(cab); self.cb_long.setEnabled(cab)
        con_tam = cab and self.cb_long.currentData() != "ninguna"
        self.chk_incl.setEnabled(con_tam); self.chk_seq.setEnabled(con_tam); self.chk_crc.setEnabled(con_tam)
        try:
            p = self._proto_desde_ui()
            txt = p.describir()
            if not cab:
                txt += "\nOjo: los ID no deben coincidir con bytes del texto ASCII"
            elif p.tam_long == 0:
                txt += "\nLa trama acaba al llegar un byte que no es un ID"
            if self.fuente:
                txt += "\n(se aplica al volver a conectar)"
            self.lbl_formato.setText(txt)
            self.lbl_formato.setStyleSheet("font-family:Consolas,monospace; color:#1565C0;")
        except ValueError as e:
            self.lbl_formato.setText(str(e))
            self.lbl_formato.setStyleSheet("color:#C62828;")

    def _reloj(self):
        """Segundos «actuales» en el eje de tiempo de las gráficas."""
        if self.reproductor:
            return self.reproductor.t_actual      # el tiempo del CSV que se está reproduciendo
        if self.t_fin is not None:
            return self.t_fin                     # desconectado: el eje se queda quieto
        if self.t0 is None:
            return 0.0
        return time.perf_counter() - self.t0

    def _limpiar(self):
        for s in self.series.values():
            s.limpiar()
        self._limpiar_hist()
        if self.t_fin is None and not self.reproductor:
            self.t0 = time.perf_counter()

    # ----------------------------------------------------------- reproducción
    def _reproducir(self):
        if not self.cfg.variables:
            QtWidgets.QMessageBox.warning(self, "Falta configuración", "Abre primero un archivo de configuración.")
            return
        ruta, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Reproducir CSV grabado", "", "CSV (*.csv)")
        if not ruta:
            return
        try:
            muestras = leer_csv(ruta)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "CSV no válido", f"{ruta}\n\n{e}")
            return
        self._desconectar()
        if self.csv_f:
            self._grabar()                        # no grabar lo que se reproduce
        ids_csv = {m[1] for m in muestras}
        desconocidos = ids_csv - set(self.series)
        if desconocidos:
            self._log(f"Aviso: el CSV tiene IDs que no están en la configuración: {sorted(desconocidos)} (se ignoran)")
            muestras = [m for m in muestras if m[1] in self.series]
            if not muestras:
                QtWidgets.QMessageBox.warning(self, "Reproducir", "Ningún ID del CSV está en la configuración.")
                return
        for s in self.series.values():
            s.limpiar()
        self._limpiar_hist()
        self.deco = None
        self.t_fin = None
        vel = self.cb_vel.currentData()
        dur = muestras[-1][0] - muestras[0][0]
        if vel == 0:
            self.sp_ventana.setValue(min(3600, max(1, dur * 1.02)))   # ver la sesión entera
        self.reproductor = Reproductor(muestras, vel,
                                       lambda lote: self.cola.put(("MUESTRAS", lote)),
                                       lambda: self.cola.put(("FIN",)))
        self.reproductor.iniciar()
        self.b_con.setEnabled(False); self.b_des.setEnabled(True)
        self._led(self.led_estado, "#4FC3F7")
        nombre = os.path.basename(ruta)
        self.lbl_rep.setText(f"{nombre}\n{len(muestras)} muestras · {dur:.1f} s")
        self.setWindowTitle(f"Reproduciendo {nombre} — Visor de telemetría STM32 v{VERSION}")
        self._log(f"--- Reproduciendo {ruta} ({len(muestras)} muestras, {dur:.1f} s, "
                  f"velocidad {self.cb_vel.currentText()})")

    # ----------------------------------------------------------- histórico
    def _limpiar_hist(self):
        self.detector.limpiar()
        self.alarmas.limpiar()
        self.eventos_nuevos.clear()
        self.modelo_hist.refiltrar()
        self.lbl_hist.setText("0 eventos")

    def _filtro_hist(self):
        vid = self.cb_hist.currentData()
        self.modelo_hist.filtro = vid
        self.modelo_hist.solo_alarmas = self.chk_solo_alarmas.isChecked()
        self.modelo_hist.refiltrar()
        self.sp_umbral.blockSignals(True)
        if vid is None or vid not in self.series:
            self.sp_umbral.setEnabled(False); self.sp_umbral.setValue(0)
        else:
            self.sp_umbral.setEnabled(True); self.sp_umbral.setValue(self.series[vid].var.umbral)
        self.sp_umbral.blockSignals(False)

    def _umbral_cambiado(self, valor):
        vid = self.cb_hist.currentData()
        if vid in self.series:
            self.series[vid].var.umbral = valor

    def _ir_a_evento(self, idx):
        e = self.modelo_hist.evento(idx.row())
        self.chk_pausa.setChecked(True)
        self.tabs.setCurrentIndex(0)
        margen = max(2.0, self.sp_ventana.value() / 6)
        for p, _ in self.plots.values():
            # Línea vertical amarilla en el instante del cambio (quita la marca anterior)
            for it in [it for it in p.items if getattr(it, "es_marca", False)]:
                p.removeItem(it)
            marca = pg.InfiniteLine(e.t, angle=90, pen=pg.mkPen("#FFEB3B", width=1, style=QtCore.Qt.DashLine))
            marca.es_marca = True
            p.addItem(marca)
            p.setXRange(e.t - margen, e.t + margen, padding=0)
            p.enableAutoRange(axis="y")

    def _exportar_hist(self):
        nombre = time.strftime("historico_%Y%m%d_%H%M%S.csv")
        ruta, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Exportar histórico", nombre, "CSV (*.csv)")
        if not ruta:
            return
        coma = lambda x: x.replace(".", ",")
        with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["hora_pc", "t_s", "tipo", "id", "variable", "anterior", "nuevo", "delta", "duro_s", "unidad"])
            for e in self.modelo_hist.vista:          # lo que se ve (respeta el filtro), en orden cronológico
                w.writerow([e.hora, coma(f"{e.t:.3f}"), e.tipo, e.var_id, e.nombre, e.anterior, e.nuevo,
                            "" if e.anterior == "—" or e.tipo == "Fin alarma" else coma(f"{e.delta:.6g}"),
                            "" if e.duro_s != e.duro_s else coma(f"{e.duro_s:.3f}"), e.unidad])
        self.statusBar().showMessage(f"Histórico exportado: {ruta}")

    # ----------------------------------------------------------- grabación
    def _grabar(self):
        if self.csv_f:
            self.csv_f.close(); self.csv_f = self.csv_w = None
            self.b_grabar.setText("Iniciar grabación…"); self.lbl_grab.setText("Sin grabar")
            return
        nombre = time.strftime("telemetria_%Y%m%d_%H%M%S.csv")
        ruta, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Guardar CSV", nombre, "CSV (*.csv)")
        if not ruta:
            return
        # newline='' evita líneas en blanco extra en Windows; ';' para Excel en español
        self.csv_f = open(ruta, "w", newline="", encoding="utf-8-sig")
        self.csv_w = csv.writer(self.csv_f, delimiter=";")
        self.csv_w.writerow(["t_s", "id", "nombre", "valor", "unidad"])
        self.b_grabar.setText("Detener grabación"); self.lbl_grab.setText(f"Grabando en\n{ruta}")

    # ----------------------------------------------------------- refresco
    def _log(self, txt):
        if self.chk_hora.isChecked():
            txt = time.strftime("%H:%M:%S ") + txt
        self.consola.appendPlainText(txt)

    def _refrescar(self):
        """Temporizador de la GUI (25 Hz): vacía la cola y repinta."""
        hay_datos = False
        while True:
            try:
                item = self.cola.get_nowait()
            except queue.Empty:
                break
            if item[0] == "ERROR":
                self._log(item[1]); self._desconectar()
                QtWidgets.QMessageBox.critical(self, "Puerto", item[1])
                break
            if item[0] == "MUESTRAS":                       # del reproductor de CSV
                for t, vid, valor in item[1]:
                    var = self.series[vid].var
                    self._procesar_muestra(t, var, valor, var.texto(valor))
                hay_datos = True
                continue
            if item[0] == "FIN":
                self._log("--- Fin de la reproducción")
                self.lbl_rep.setText(self.lbl_rep.text().split("\n")[0] + "\nTerminada")
                self.t_fin = self.reproductor.t_actual if self.reproductor else self.t_fin
                self.reproductor = None
                self._desconectar()
                continue
            t_abs, tramas, textos = item
            t = t_abs - self.t0
            for txt in textos:
                self._log(txt)
            for pares in tramas:
                partes = []
                for var, crudo in pares:
                    valor, txt = var.decodificar(crudo)
                    if var.id not in self.series:
                        continue
                    self._procesar_muestra(t, var, valor, txt)
                    hay_datos = True
                    if self.chk_hex.isChecked():
                        partes.append(f"{var.nombre}={self.series[var.id].ultimo_txt}")
                if self.chk_hex.isChecked():
                    cab = ""
                    if getattr(pares, "seq", None) is not None:
                        cab += f"SEQ={pares.seq} "
                    if getattr(pares, "n", None) is not None:
                        cab += f"N={pares.n} "
                    self._log(f"TRAMA {cab}" + "  ".join(partes))

        ahora = time.perf_counter()
        if self.fuente:
            self._led(self.led_rx, "#00E000" if ahora - self.rx_ultimo < 0.3 else "#444")
        if not self.series or (self.t0 is None and not self.reproductor and self.t_fin is None):
            return

        tnow = self._reloj()
        desde = tnow - self.sp_ventana.value()
        self._cont_refresco += 1
        lento = self._cont_refresco % 5 == 0      # tabla y estadísticas a 5 Hz

        if lento:
            if self.eventos_nuevos:
                self.modelo_hist.nuevos(self.eventos_nuevos)
                self.eventos_nuevos = []
                self.lbl_hist.setText(f"{len(self.detector.eventos)} eventos")
            self._actualizar_tabla(desde)
            self._actualizar_contadores(ahora)
        if self.chk_pausa.isChecked():
            return
        self._actualizar_graficas(desde, tnow)
        self._actualizar_comparar(desde, tnow)
        if lento or hay_datos:
            self._actualizar_estabilidad(desde, tnow)

    def _procesar_muestra(self, t, var, valor, txt):
        """Una muestra decodificada (del puerto, del simulador o del CSV)."""
        s = self.series[var.id]
        s.agregar(t, valor, txt)
        ev = self.detector.procesar(t, var, valor, txt)
        if ev:
            self.eventos_nuevos.append(ev)
        ev = self.alarmas.procesar(t, var, valor, txt)
        if ev:
            self.detector.agregar(ev)
            self.eventos_nuevos.append(ev)
            if ev.tipo.startswith("ALARMA"):
                self._log(f"⚠ {ev.tipo}: {var.nombre} = {s.ultimo_txt} {var.unidad} ({ev.anterior})")
                self.statusBar().showMessage(f"⚠ {ev.tipo}: {var.nombre} = {s.ultimo_txt} {var.unidad}", 5000)
                if self.chk_pitido.isChecked():
                    QtWidgets.QApplication.beep()
            else:
                self._log(f"✓ Fin de alarma: {var.nombre} = {s.ultimo_txt} {var.unidad} (duró {ev.duro_s:.1f} s)")
        if self.csv_w and not self.reproductor:
            self.csv_w.writerow([f"{t:.4f}".replace(".", ","), var.id, var.nombre,
                                 f"{valor:.6g}".replace(".", ","), var.unidad])

    def _actualizar_contadores(self, ahora):
        n_act = len(self.alarmas.activas)
        self.lbl_alarmas.setText(f"{n_act} activas · {self.alarmas.total} en total")
        self.lbl_alarmas.setStyleSheet("color:#C62828; font-weight:bold;" if n_act else "")
        if not self.deco:
            return
        d = self.deco
        dt = ahora - self.ultimo_t_tasa
        if dt >= 1.0:
            self.lbl_tps.setText(f"{(d.tramas_ok - self.ultimo_ok) / dt:.1f}")
            self.ultimo_ok, self.ultimo_t_tasa = d.tramas_ok, ahora
        self.lbl_ok.setText(str(d.tramas_ok)); self.lbl_mal.setText(str(d.tramas_mal))
        self.lbl_bytes.setText(f"{d.bytes_rx / 1024:.1f} kB"); self.lbl_txt.setText(str(d.lineas_txt))
        self.lbl_mal.setStyleSheet("color:#E57373;" if d.tramas_mal > 10 else "")
        self.lbl_tam.setText("—" if d.ultimo_n is None else f"{d.tam_cab + d.ultimo_n} bytes (N = {d.ultimo_n})")
        self.lbl_crc.setText(f"sí · {d.crc_mal} mal" if d.tc else "no lleva")
        if d.ts:
            self.lbl_seq.setText("—" if d.ultimo_seq is None else str(d.ultimo_seq))
            total = d.tramas_ok + d.perdidas
            pct = 100 * d.perdidas / total if total else 0.0
            self.lbl_perd.setText(f"{d.perdidas} ({pct:.2f} %)")
            self.lbl_salto.setText("{} → {}".format(*d.ultimo_salto) if d.ultimo_salto else "ninguno")
        else:                                     # sin contador no se puede saber cuántas faltan
            self.lbl_seq.setText("no lleva")
            self.lbl_perd.setText("—"); self.lbl_salto.setText("—")
        self.lbl_crc.setStyleSheet("color:#E57373;" if d.crc_mal else "")
        self.lbl_perd.setStyleSheet("color:#E57373;" if d.perdidas else "")

    def _actualizar_tabla(self, desde):
        for fila, v in enumerate(self.cfg.variables):
            s = self.series[v.id]
            t, y = s.ventana(desde)
            st = estadisticas(t, y, v.periodo_ms)
            dec = v.decimales
            vals = [s.ultimo_txt, None, str(s.total)]
            cfg_ms = f" ({v.periodo_ms})" if v.periodo_ms else ""
            raro = False
            if st:
                if st["n"] > 1:
                    vals += [f"{st['periodo']:.1f}{cfg_ms}", f"{st['jitter']:.1f}",
                             f"{st['hueco']:.0f}", str(st["perdidas"])]
                    raro = st["perdidas"] > 0 or (v.periodo_ms > 0 and st["n"] > 3 and
                                                  abs(st["periodo"] - v.periodo_ms) > 0.1 * v.periodo_ms)
                else:
                    vals += ["", "", "", ""]
                vals += [f"{st['media']:.{dec}f}", f"{st['sigma']:.{dec}f}",
                         f"{st['min']:.{dec}f}", f"{st['max']:.{dec}f}", f"{st['pp']:.{dec}f}",
                         f"{st['ruido']:.{dec}f}", f"{st['deriva']:+.{dec}f}",
                         "—" if np.isnan(st['cv']) else f"{st['cv']:.2f}"]
            else:
                vals += [""] * 12
            for k, txt in enumerate(vals):
                if txt is not None:
                    self.tabla.item(fila, 5 + k).setText(txt)

            # Colores: alarma -> fondo rojo en el valor; periodo raro -> naranja
            alarma = v.id in self.alarmas.activas
            it = self.tabla.item(fila, 5)
            it.setBackground(QtGui.QColor("#C62828") if alarma else QtGui.QBrush())
            it.setForeground(QtGui.QColor("#FFFFFF") if alarma else QtGui.QBrush())
            for c in (8, 11):
                self.tabla.item(fila, c).setBackground(QtGui.QColor("#FFE0B2") if raro else QtGui.QBrush())

    def _actualizar_graficas(self, desde, tnow):
        for vid, (p, curva) in self.plots.items():
            t, y = self.series[vid].ventana(desde)
            curva.setData(t, y)
            p.setXRange(max(0, desde), max(tnow, 1), padding=0)

    def _actualizar_comparar(self, desde, tnow):
        if not self.curvas_comp:
            self.lbl_corr.setText("Marca la columna «Comp.» de la tabla para superponer variables aquí.")
            return
        datos = {}
        for vid, curva in self.curvas_comp.items():
            t, y = self.series[vid].ventana(desde)
            if len(y) and not self.rb_crudo.isChecked():
                y = y - y.mean()
                if self.rb_z.isChecked():
                    sd = y.std()
                    y = y / sd if sd > 0 else y
            curva.setData(t, y)
            datos[vid] = (t, y)
        self.pw_comp.setXRange(max(0, desde), max(tnow, 1), padding=0)

        # Correlación entre las dos primeras: ¿se mueven juntas? (+1 igual, −1 al revés, 0 nada)
        if len(datos) >= 2:
            (ia, (ta, ya)), (ib, (tb, yb)) = list(datos.items())[:2]
            if len(ta) > 3 and len(tb) > 3:
                yb_i = np.interp(ta, tb, yb)        # remuestrear b en los instantes de a
                if ya.std() > 0 and yb_i.std() > 0:
                    r = float(np.corrcoef(ya, yb_i)[0, 1])
                    na, nb = self.series[ia].var.nombre, self.series[ib].var.nombre
                    self.lbl_corr.setText(f"Correlación {na} ↔ {nb}: r = {r:+.3f}   "
                                          "(+1 se mueven igual, −1 al revés, 0 sin relación)")
                    return
        self.lbl_corr.setText("")

    def _actualizar_estabilidad(self, desde, tnow):
        vid = self.cb_est.currentData()
        if vid is None or vid not in self.series:
            return
        s = self.series[vid]
        v = s.var
        t, y = s.ventana(desde)
        self.c_est.setData(t, y)
        self.c_est.setPen(pg.mkPen(v.color, width=1.5))
        self.pw_est.setXRange(max(0, desde), max(tnow, 1), padding=0)
        for ln, lim in zip(self.l_alarma, (v.alarma_min, v.alarma_max)):
            ln.setVisible(lim is not None)
            if lim is not None:
                ln.setValue(lim)
        st = estadisticas(t, y, v.periodo_ms)
        if not st:
            self.lbl_est.setText("Sin datos todavía"); return
        m, sd = st["media"], st["sigma"]
        self.l_media.setValue(m)
        for ln, sg in zip(self.l_s1, (1, -1)):
            ln.setValue(m + sg * sd)
        for ln, sg in zip(self.l_s2, (2, -2)):
            ln.setValue(m + sg * 2 * sd)

        # Histograma: si la señal es estable y el ruido es blanco, sale una campana
        if st["pp"] > 0:
            nb = int(min(60, max(5, np.sqrt(len(y)))))
            cuenta, bordes = np.histogram(y, bins=nb)
            centros = (bordes[:-1] + bordes[1:]) / 2
            self.hist.setOpts(x=centros, height=cuenta, width=(bordes[1] - bordes[0]) * 0.9,
                              brush=v.color)
        else:
            self.hist.setOpts(x=[m], height=[len(y)], width=1, brush=v.color)

        # Espectro: ¿el ruido/oscilación tiene una frecuencia concreta?
        txt_fft = "Espectro: hacen falta al menos 16 muestras en la ventana."
        esp = espectro(t, y)
        if esp:
            f, amp, fs = esp
            self.c_fft.setData(f, amp)
            self.c_fft.setPen(pg.mkPen(v.color, width=1.5))
            if len(amp) > 2 and amp[1:].max() > 0:
                k = int(np.argmax(amp[1:])) + 1
                self.l_fft.setValue(f[k]); self.l_fft.setVisible(True)
                txt_fft = (f"Espectro: pico en <b>{f[k]:.3f} Hz</b> (periodo {1 / f[k]:.2f} s), "
                           f"amplitud {amp[k]:.{v.decimales}f}{f' {v.unidad}' if v.unidad else ''}. "
                           f"Se muestrea a {fs:.2f} Hz → solo se ven frecuencias hasta <b>{fs / 2:.2f} Hz</b> "
                           f"(Nyquist); algo más rápido (p. ej. 50 Hz de red) aparece «doblado» más abajo (aliasing).")
        else:
            self.c_fft.setData([], []); self.l_fft.setVisible(False)

        dentro = float(np.mean(np.abs(y - m) <= 2 * sd) * 100) if sd > 0 else 100.0
        d, u = v.decimales, f" {v.unidad}" if v.unidad else ""
        cv = "—" if np.isnan(st["cv"]) else f"{st['cv']:.2f} %"
        self.lbl_est.setText(
            f"<b>{v.nombre}</b> · {st['n']} muestras (ventana {self.sp_ventana.value():.0f} s) · {st['hz']:.2f} Hz<br>"
            f"Media <b>{m:.{d}f}{u}</b> · σ <b>{sd:.{d}f}{u}</b> · Ruido <b>{st['ruido']:.{d}f}{u}</b> · "
            f"Pico-pico <b>{st['pp']:.{d}f}{u}</b> (mín {st['min']:.{d}f}, máx {st['max']:.{d}f}) · "
            f"Deriva <b>{st['deriva']:+.{d}f}{u}/s</b> · CV <b>{cv}</b> · "
            f"Dentro de ±2σ: <b>{dentro:.1f} %</b> (≈95 % si el ruido es normal)<br>"
            f"{txt_fft}<br>"
            f"<span style='color:#888'>Línea blanca = media · verde discontinua = ±1σ · roja punteada = ±2σ · "
            f"naranja = límites de alarma. "
            f"Si σ es mucho mayor que el Ruido, la señal tiene variación lenta (deriva u oscilación), no solo ruido.</span>")

    def closeEvent(self, e):
        self._desconectar()
        if self.csv_f:
            self.csv_f.close()
        super().closeEvent(e)


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    icono = recurso(os.path.join("assets", "icono.png"))
    if os.path.exists(icono):
        app.setWindowIcon(QtGui.QIcon(icono))
    w = Visor(sys.argv[1] if len(sys.argv) > 1 else None)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
