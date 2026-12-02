"""Ventana principal: navegador del SRI + panel de descarga."""

from __future__ import annotations

import html
from datetime import date
from pathlib import Path

import threading

from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSpinBox, QTextEdit,
                               QToolButton, QVBoxLayout, QWidget)

from .. import __version__, almacen, portal
from ..motor import Motor
from ..navegador import Navegador, NavegadorError, buscar_ejecutable
from .. import credenciales
from ..tareas import Credenciales, Opciones, descargar

NOMBRE_APP = "Descargas Documentos Digitales SRI"
MESES = almacen.MESES
COLORES = {"info": "#333333", "ok": "#1b7a2e", "alerta": "#b26a00", "error": "#c62828"}

# Tema de toda la app (también lo hereda la ventana de Configuración)
TEMA = """
QWidget { font-size:10pt; color:#1f2937; }
QMainWindow, QDialog, QScrollArea, QScrollArea > QWidget > QWidget { background:#f3f5f9; }
QToolTip { background:#111827; color:white; border:none; padding:6px 8px; border-radius:6px; }

QLabel#cabecera { font-size:16pt; font-weight:600; color:#0f172a; }
QLabel#subtitulo { color:#64748b; }

QGroupBox { background:white; border:1px solid #e2e8f0; border-radius:12px;
            margin-top:22px; padding:6px 10px 8px 10px; }
QGroupBox::title { subcontrol-origin:margin; subcontrol-position:top left; left:4px; top:4px;
                   color:#475569; font-weight:600; }

QLineEdit, QComboBox, QSpinBox { background:white; border:1px solid #cbd5e1; border-radius:8px;
                                 padding:5px 8px; selection-background-color:#2563eb; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover { border-color:#94a3b8; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border:1px solid #2563eb; }
QLineEdit:disabled { background:#f1f5f9; color:#94a3b8; }
QComboBox::drop-down { border:none; width:26px; }
QComboBox::down-arrow, QSpinBox::down-arrow { image:url("@ABAJO@"); width:10px; height:10px; }
QSpinBox::up-arrow { image:url("@ARRIBA@"); width:10px; height:10px; }
QSpinBox { padding-right:24px; }
QSpinBox::up-button, QSpinBox::down-button { border:none; background:transparent; width:22px; }
QSpinBox::up-button { subcontrol-position:top right; margin-top:3px; }
QSpinBox::down-button { subcontrol-position:bottom right; margin-bottom:3px; }
QComboBox QAbstractItemView { background:white; border:1px solid #e2e8f0; border-radius:8px;
                              selection-background-color:#eff6ff; selection-color:#1d4ed8; padding:4px; }

QPushButton, QToolButton { background:white; border:1px solid #cbd5e1; border-radius:8px;
                           padding:5px 14px; font-weight:500; }
QPushButton:hover, QToolButton:hover { background:#f8fafc; border-color:#94a3b8; }
QPushButton:pressed, QToolButton:pressed, QToolButton:checked { background:#e2e8f0; }
QPushButton:disabled { color:#94a3b8; background:#f8fafc; border-color:#e2e8f0; }

QPushButton#descargar { background:#16a34a; border:none; color:white; font-size:11pt;
                        font-weight:600; padding:10px; }
QPushButton#descargar:hover { background:#15803d; }
QPushButton#descargar:disabled { background:#bbf7d0; color:white; }
QPushButton#detener { background:white; border:1px solid #fca5a5; color:#dc2626; font-size:11pt;
                      font-weight:600; padding:10px; }
QPushButton#detener:hover { background:#fef2f2; }
QPushButton#detener:disabled { border-color:#e2e8f0; color:#cbd5e1; }
QPushButton#sesion { background:#0f172a; border:none; color:white; }
QPushButton#sesion:hover { background:#1e293b; }

QCheckBox { spacing:8px; }
QCheckBox:disabled { color:#94a3b8; }

QProgressBar { background:#e2e8f0; border:none; border-radius:5px; height:10px;
               max-height:10px; text-align:center; color:transparent; }
QProgressBar::chunk { background:#2563eb; border-radius:5px; }

QTextEdit#registro { background:white; border:1px solid #e2e8f0; border-radius:12px; padding:8px; }

QLabel#captcha { background:#fffbeb; color:#92400e; border:1px solid #fcd34d; border-radius:10px;
                 padding:10px; font-weight:600; }
QLabel#empresa { background:#eff6ff; color:#1e3a8a; border-radius:10px; padding:10px 12px;
                 font-size:11pt; font-weight:600; }
QLabel#ayuda, QLabel#pie { color:#64748b; }
QLabel#paso { color:#475569; }

QScrollBar:vertical { background:transparent; width:10px; margin:2px; }
QScrollBar::handle:vertical { background:#cbd5e1; border-radius:4px; min-height:30px; }
QScrollBar::handle:vertical:hover { background:#94a3b8; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
"""


def aplicar_tema(app: QApplication) -> None:
    from PySide6.QtGui import QColor, QPalette

    app.setStyle("Fusion")
    pal = app.palette()
    pal.setColor(QPalette.Highlight, QColor("#2563eb"))  # casillas marcadas y selección
    pal.setColor(QPalette.Window, QColor("#f3f5f9"))
    pal.setColor(QPalette.Base, QColor("white"))
    pal.setColor(QPalette.Text, QColor("#1f2937"))
    pal.setColor(QPalette.WindowText, QColor("#1f2937"))
    pal.setColor(QPalette.ButtonText, QColor("#1f2937"))
    app.setPalette(pal)
    # flechas como SVG en la carpeta de datos: así no dependen de cómo se empaquete la app
    carpeta = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    flechas = {}
    for nombre, puntos in (("ABAJO", "1,3 5,7 9,3"), ("ARRIBA", "1,7 5,3 9,7")):
        ruta = carpeta / f"flecha-{nombre.lower()}.svg"
        try:
            carpeta.mkdir(parents=True, exist_ok=True)
            ruta.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><polyline '
                            f'points="{puntos}" fill="none" stroke="#64748b" stroke-width="1.6" '
                            'stroke-linecap="round" stroke-linejoin="round"/></svg>', encoding="utf-8")
        except OSError:
            pass  # sin flechas dibujadas, pero la lista sigue funcionando
        flechas[nombre] = ruta.as_posix()
    app.setStyleSheet(TEMA.replace("@ABAJO@", flechas["ABAJO"]).replace("@ARRIBA@", flechas["ARRIBA"]))


class _SenalDetector(QObject):
    listo = Signal(object)
    mensaje = Signal(str, str)


class Ventana(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(NOMBRE_APP)
        self.lbl_version = QLabel(f"v{__version__}")  # versión en la esquina superior izquierda
        self.lbl_version.setStyleSheet("color: #94a3b8; font-size: 8pt; padding: 3px 10px 0 10px;")
        self.setMenuWidget(self.lbl_version)
        self.ajustes = QSettings("Leninsodu", "DescargasSRI")
        self.empresa: dict | None = None
        self._abierto_por_app = False
        self._cerrar_al_terminar = False

        datos = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        self.nav = Navegador(datos / "perfil-navegador")

        self.motor = Motor(self.nav, self)
        self.motor.aviso.connect(self._log)
        self.motor.progreso.connect(self._progreso)
        self.motor.captcha.connect(self._captcha)
        self.motor.terminado.connect(self._terminado)
        self.motor.ingreso.connect(self._ingreso_correcto)
        self._pendiente: tuple[str, str, str] | None = None
        self._detectando = False
        self._senal_detector = _SenalDetector()
        self._senal_detector.listo.connect(self._empresa_detectada)
        self._senal_detector.mensaje.connect(self._log)

        panel = self._panel()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        self.setCentralWidget(scroll)
        aplicar_tema(QApplication.instance())
        # abrir con todo a la vista (medido ya con el tema), sin pasar del espacio libre de la pantalla
        necesita = panel.sizeHint()
        libre = QApplication.primaryScreen().availableGeometry()
        self.resize(min(max(1080, necesita.width() + 24), libre.width()),
                    min(necesita.height() + self.lbl_version.sizeHint().height() + 60, libre.height() - 40))

        self._reloj = QTimer(self)
        self._reloj.timeout.connect(self._detectar_empresa)
        self._reloj.start(3000)
        self._actualizar_botones()
        QTimer.singleShot(0, self._primera_vez)

    def _primera_vez(self):
        if self.ajustes.value("configurado", "") != "si":
            self._configurar()
        self._mostrar_navegador()

    def _configurar(self):
        from .asistente import Asistente

        antes = self._modo_navegador()
        if Asistente(self.ajustes, self).exec():
            self.carpeta.setText(str(self.ajustes.value("carpeta")))
            self._mostrar_navegador()
            if self._modo_navegador() != antes and self.nav.disponible() and not self.motor.ocupado:
                self.nav.cerrar_navegador()  # se abrirá en el modo nuevo al descargar
                self.empresa = None
                self.lbl_empresa.setText("Empresa: sin sesión")

    def _mostrar_navegador(self):
        from ..navegador import nombre_navegador

        exe = str(self.ajustes.value("navegador", "") or "") or buscar_ejecutable()
        if exe and Path(exe).is_file() or (exe and not Path(exe).is_absolute()):
            modo = self._modo_navegador()
            self.lbl_navegador.setText(f"Navegador: {nombre_navegador(exe)} ({modo})")
        else:
            self.lbl_navegador.setText("Navegador: ninguno — pulsa Configuración")

    # --- panel ---------------------------------------------------------------

    def _panel(self) -> QWidget:
        """Dos columnas: a la izquierda qué y cómo bajar; a la derecha destino, avance y registro."""
        p = QWidget()
        columnas = QHBoxLayout(p)
        izquierda = QWidget()
        izquierda.setMinimumWidth(430)
        izquierda.setMaximumWidth(560)
        derecha = QWidget()
        derecha.setMinimumWidth(420)
        columnas.addWidget(izquierda, 0)
        columnas.addWidget(derecha, 1)
        columnas.setContentsMargins(18, 14, 18, 14)
        columnas.setSpacing(18)
        lay = QVBoxLayout(izquierda)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        cab = QLabel("Descargas SRI")
        cab.setObjectName("cabecera")
        sub = QLabel("Comprobantes electrónicos del mes, listos para contabilidad y ATS")
        sub.setObjectName("subtitulo")
        lay.addWidget(cab)
        lay.addWidget(sub)

        g = QGroupBox("Ingreso al SRI en línea")
        gl = QGridLayout(g)
        self.cmb_empresas = QComboBox()
        self.cmb_empresas.setToolTip("Empresas con las que ya entraste en este equipo")
        self.cmb_empresas.activated.connect(self._elegir_empresa)
        self.btn_olvidar = QPushButton("Olvidar")
        self.btn_olvidar.setToolTip("Quitar esta empresa de la lista y borrar su clave guardada")
        self.btn_olvidar.clicked.connect(self._olvidar_empresa)
        self.usuario = QLineEdit()
        self.usuario.setPlaceholderText("RUC o cédula")
        self.usuario.setMaxLength(13)
        self.ci_adicional = QLineEdit()
        self.ci_adicional.setPlaceholderText("Solo si eres usuario adicional")
        self.ci_adicional.setMaxLength(10)
        self.clave = QLineEdit()
        self.clave.setEchoMode(QLineEdit.Password)
        self.clave.setPlaceholderText("Clave del SRI")
        self.clave.returnPressed.connect(self._descargar)
        ver = QToolButton()
        ver.setText("👁")
        ver.setCheckable(True)
        ver.setToolTip("Mostrar u ocultar la clave")
        ver.toggled.connect(lambda v: self.clave.setEchoMode(QLineEdit.Normal if v else QLineEdit.Password))
        self.chk_guardar_clave = QCheckBox("Guardar la clave en este equipo")
        if credenciales.llavero_disponible():
            self.chk_guardar_clave.setToolTip(
                "Se guarda cifrada en el llavero del sistema (Llavero de GNOME / Administrador de "
                "credenciales de Windows), solo después de que el SRI la acepte.")
            self.chk_guardar_clave.setChecked(self.ajustes.value("guardar_clave", "false") == "true")
        else:
            self.chk_guardar_clave.setEnabled(False)
            self.chk_guardar_clave.setText("Guardar la clave (no disponible: el sistema no tiene llavero)")
        gl.addWidget(QLabel("Empresa"), 0, 0)
        gl.addWidget(self.cmb_empresas, 0, 1)
        gl.addWidget(self.btn_olvidar, 0, 2)
        gl.addWidget(QLabel("RUC / C.I."), 1, 0)
        gl.addWidget(self.usuario, 1, 1, 1, 2)
        gl.addWidget(QLabel("C.I. adicional"), 2, 0)
        gl.addWidget(self.ci_adicional, 2, 1, 1, 2)
        gl.addWidget(QLabel("Clave"), 3, 0)
        gl.addWidget(self.clave, 3, 1)
        gl.addWidget(ver, 3, 2)
        gl.addWidget(self.chk_guardar_clave, 4, 0, 1, 3)
        self._cargar_empresas()
        lay.addWidget(g)

        self.lbl_empresa = QLabel("Empresa: sin sesión")
        self.lbl_empresa.setObjectName("empresa")
        self.lbl_empresa.setWordWrap(True)
        lay.addWidget(self.lbl_empresa)

        g = QGroupBox("Periodo")
        gl = QGridLayout(g)
        hoy = date.today()
        self.anio = QSpinBox()
        self.anio.setRange(2012, hoy.year)
        self.anio.setValue(int(self.ajustes.value("anio", hoy.year)))
        self.mes = QComboBox()
        self.mes.addItems(MESES)
        previo = hoy.month - 2 if hoy.month > 1 else 0
        self.mes.setCurrentIndex(int(self.ajustes.value("mes", previo)))
        gl.addWidget(QLabel("Mes"), 0, 0)
        gl.addWidget(self.mes, 0, 1)
        gl.addWidget(QLabel("Año"), 0, 2)
        gl.addWidget(self.anio, 0, 3)
        lay.addWidget(g)

        g = QGroupBox("Qué descargar")
        gl = QGridLayout(g)
        self.chk_rec = QCheckBox("Recibidos (compras)")
        self.chk_emi = QCheckBox("Emitidos (ventas y retenciones hechas)")
        self.chk_anu = QCheckBox("Anulados – lista")
        for i, c in enumerate((self.chk_rec, self.chk_emi, self.chk_anu)):
            c.setChecked(self.ajustes.value(f"sec{i}", "true") == "true")
            gl.addWidget(c, i, 0, 1, 2)
        lay.addWidget(g)

        g = QGroupBox("Tipos de comprobante")
        gl = QGridLayout(g)
        self.chk_tipos: dict[str, QCheckBox] = {}
        for i, (cod, nombre) in enumerate(portal.TIPOS_PORTAL.items()):
            c = QCheckBox(nombre + (" (solo emitidos)" if cod == "5" else ""))
            c.setChecked(self.ajustes.value(f"tipo{cod}", "false" if cod == "5" else "true") == "true")
            self.chk_tipos[cod] = c
            gl.addWidget(c, i // 2, i % 2)
        self.chk_revisar = QCheckBox("Volver a revisar todo en el SRI (más lento)")
        self.chk_revisar.setToolTip("Consulta otra vez los días de emitidos que ya se verificaron completos")
        gl.addWidget(self.chk_revisar, 5, 0, 1, 2)
        fila_formato = QHBoxLayout()
        fila_formato.addWidget(QLabel("¿Para qué lo vas a usar?"))
        self.cmb_formato = QComboBox()
        ayudas = {
            "xml": "Baja los XML a la carpeta «CONTABILIDAD - ATS»: sirven para el editor de ATS y el Excel "
                   "sale con todos los valores (subtotales e IVA por tarifa, retenciones).",
            "pdf": "Baja los PDF a la carpeta «PDF - IMPRIMIR», ordenados por grupo y unidos en un consolidado "
                   "listo para imprimir. NO sirve para el ATS y el Excel sale sin el detalle de valores.",
            "ambos": "Las dos anteriores juntas: crea «CONTABILIDAD - ATS» y «PDF - IMPRIMIR». Tarda más.",
        }
        self.cmb_formato.addItem("1. Contabilidad - ATS (Recomendado)", "xml")
        self.cmb_formato.addItem("2. PDF (Solo para imprimir)", "pdf")
        self.cmb_formato.addItem("3. Contabilidad - ATS + PDF (Completa)", "ambos")
        for i in range(self.cmb_formato.count()):
            self.cmb_formato.setItemData(i, ayudas[self.cmb_formato.itemData(i)], Qt.ToolTipRole)
        guardado = str(self.ajustes.value("formato", "") or ("ambos" if self.ajustes.value("pdf", "false") == "true"
                                                             else "xml"))
        self.cmb_formato.setCurrentIndex(max(0, self.cmb_formato.findData(guardado)))
        fila_formato.addWidget(self.cmb_formato, 1)
        gl.addLayout(fila_formato, 3, 0, 1, 2)
        ayuda_formato = QLabel()
        ayuda_formato.setWordWrap(True)
        ayuda_formato.setObjectName("ayuda")
        mostrar = lambda: ayuda_formato.setText(ayudas[self.cmb_formato.currentData()])
        self.cmb_formato.currentIndexChanged.connect(mostrar)
        mostrar()
        gl.addWidget(ayuda_formato, 4, 0, 1, 2)
        lay.addWidget(g)

        lay.addStretch(1)
        lay = QVBoxLayout(derecha)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        g = QGroupBox("Carpeta de destino")
        gl = QHBoxLayout(g)
        defecto = Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)) / "Descargas SRI"
        self.carpeta = QLineEdit(str(self.ajustes.value("carpeta", str(defecto))))
        b = QPushButton("Cambiar…")
        b.clicked.connect(self._elegir_carpeta)
        b2 = QPushButton("Abrir")
        b2.clicked.connect(self._abrir_carpeta)
        gl.addWidget(self.carpeta, 1)
        gl.addWidget(b)
        gl.addWidget(b2)
        lay.addWidget(g)

        fila = QHBoxLayout()
        self.btn_descargar = QPushButton("Descargar")
        self.btn_descargar.setObjectName("descargar")
        self.btn_descargar.clicked.connect(self._descargar)
        self.btn_detener = QPushButton("Detener")
        self.btn_detener.setObjectName("detener")
        self.btn_detener.clicked.connect(self.motor.detener)
        fila.addWidget(self.btn_descargar, 2)
        fila.addWidget(self.btn_detener, 1)
        lay.addLayout(fila)

        self.lbl_captcha = QLabel("El SRI pide una acción en la ventana del navegador.\n"
                                  "Si ves imágenes, resuélvelas; si no, pulsa el botón azul «Consultar». "
                                  "La descarga sigue sola.")
        self.lbl_captcha.setObjectName("captcha")
        self.lbl_captcha.setWordWrap(True)
        self.lbl_captcha.hide()
        lay.addWidget(self.lbl_captcha)

        self.barra = QProgressBar()
        self.barra.setFormat("%p%")
        lay.addWidget(self.barra)
        self.lbl_paso = QLabel("")
        self.lbl_paso.setObjectName("paso")
        self.lbl_paso.setWordWrap(True)
        lay.addWidget(self.lbl_paso)

        self.registro = QTextEdit()
        self.registro.setReadOnly(True)
        self.registro.setObjectName("registro")
        self.registro.setPlaceholderText("Aquí verás el avance de la descarga.")
        self.registro.setFont(QFont("Monospace", 9))
        self.registro.setMinimumHeight(220)
        lay.addWidget(self.registro, 1)

        fila = QHBoxLayout()
        self.btn_ver = QPushButton("Ver navegador")
        self.btn_ver.setToolTip("Muestra u oculta (minimiza) la ventana del navegador que usa la app.\n"
                                "Es distinta de tu navegador personal: no la cierres mientras descargas.")
        self.btn_ver.clicked.connect(self._ver_navegador)
        fila.addWidget(self.btn_ver)
        lay.addLayout(fila)

        b = QPushButton("Configuración")
        b.setToolTip("Navegador y carpeta de destino")
        b.clicked.connect(self._configurar)
        fila.addWidget(b)

        self.btn_sesion = QPushButton("Cerrar sesión del SRI")
        self.btn_sesion.setObjectName("sesion")
        self.btn_sesion.clicked.connect(self._cerrar_sesion)
        fila.addWidget(self.btn_sesion)
        self.lbl_navegador = QLabel("")
        self.lbl_navegador.setObjectName("pie")
        lay.addWidget(self.lbl_navegador)
        return p

    # --- acciones ----------------------------------------------------------------

    def _elegir_carpeta(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de destino", self.carpeta.text())
        if d:
            self.carpeta.setText(d)

    def _abrir_carpeta(self):
        ruta = Path(self.carpeta.text())
        if self.empresa:
            from ..almacen import carpeta_empresa
            c = carpeta_empresa(ruta, self.empresa["ruc"], self.empresa.get("razon", ""))
            if c.is_dir():
                ruta = c
        ruta.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(ruta)))

    def _asegurar_navegador(self) -> bool:
        if self.nav.disponible():
            return True
        exe = str(self.ajustes.value("navegador", "") or "") or None
        if exe and not Path(exe).is_file():
            exe = None
        modo = self._modo_navegador()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.nav.abrir(portal.INICIO, exe)
        except NavegadorError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, NOMBRE_APP, str(e))
            return False
        QApplication.restoreOverrideCursor()
        self._abierto_por_app = True
        self.motor.ocultar_navegador = modo != "visible"
        if modo == "minimizado":
            self.nav.minimizar()
            self.btn_ver.setText("Ver navegador")
            self.raise_()
            self.activateWindow()
        return True

    def _modo_navegador(self) -> str:
        m = str(self.ajustes.value("modo_navegador", "minimizado") or "minimizado")
        return m if m in ("minimizado", "visible") else "minimizado"  # «oculto» ya no existe

    # --- empresas guardadas -------------------------------------------------------

    def _empresas(self) -> list[dict]:
        import json
        try:
            lista = json.loads(str(self.ajustes.value("empresas", "[]")))
        except ValueError:
            lista = []
        # versiones anteriores guardaban solo un RUC
        viejo = str(self.ajustes.value("usuario", "") or "")
        if viejo and not any(e.get("usuario") == viejo for e in lista):
            lista.append({"usuario": viejo, "ci": str(self.ajustes.value("ci_adicional", "") or ""), "razon": ""})
            self.ajustes.remove("usuario")
            self.ajustes.remove("ci_adicional")
            self._guardar_empresas(lista)
        return lista

    def _guardar_empresas(self, lista: list[dict]) -> None:
        import json
        self.ajustes.setValue("empresas", json.dumps(lista, ensure_ascii=False))

    def _cargar_empresas(self, elegir: tuple[str, str] | None = None):
        lista = self._empresas()
        self.cmb_empresas.clear()
        self.cmb_empresas.addItem("— Nueva empresa —", None)
        for e in lista:
            llave = " 🔑" if credenciales.leer(e["usuario"], e.get("ci", "")) else ""
            nombre = f"{e.get('razon') or 'sin nombre'} · {e['usuario']}" + (f" ({e['ci']})" if e.get("ci") else "")
            self.cmb_empresas.addItem(nombre + llave, (e["usuario"], e.get("ci", "")))
        ultima = str(self.ajustes.value("ultima_empresa", "") or "")
        objetivo = elegir or (tuple(ultima.split("|", 1)) if ultima else None)
        if objetivo:
            for i in range(1, self.cmb_empresas.count()):
                if tuple(self.cmb_empresas.itemData(i)) == tuple(objetivo):
                    self.cmb_empresas.setCurrentIndex(i)
                    self._elegir_empresa(i)
                    break
        self.btn_olvidar.setEnabled(self.cmb_empresas.currentIndex() > 0)

    def _elegir_empresa(self, i: int):
        dato = self.cmb_empresas.itemData(i)
        self.btn_olvidar.setEnabled(dato is not None)
        if not dato:
            self.usuario.clear()
            self.ci_adicional.clear()
            self.clave.clear()
            self.usuario.setFocus()
            return
        usuario, ci = dato
        self.usuario.setText(usuario)
        self.ci_adicional.setText(ci)
        guardada = credenciales.leer(usuario, ci)
        self.clave.setText(guardada or "")
        if guardada:
            self.chk_guardar_clave.setChecked(True)
        else:
            self.clave.setFocus()
        self.ajustes.setValue("ultima_empresa", f"{usuario}|{ci}")

    def _olvidar_empresa(self):
        dato = self.cmb_empresas.currentData()
        if not dato:
            return
        usuario, ci = dato
        if QMessageBox.question(self, NOMBRE_APP, f"¿Quitar {usuario} de la lista y borrar su clave guardada?") \
                != QMessageBox.Yes:
            return
        credenciales.borrar(usuario, ci)
        self._guardar_empresas([e for e in self._empresas()
                                if (e["usuario"], e.get("ci", "")) != (usuario, ci)])
        self.ajustes.remove("ultima_empresa")
        self._cargar_empresas()
        self._elegir_empresa(0)
        self._log(f"Se olvidó {usuario} y su clave guardada.", "info")

    def _ingreso_correcto(self, ruc: str, razon: str):
        """El SRI aceptó la clave: recordar la empresa y, si se pidió, guardar la clave."""
        if not self._pendiente:
            return
        usuario, ci, clave = self._pendiente
        lista = [e for e in self._empresas() if (e["usuario"], e.get("ci", "")) != (usuario, ci)]
        lista.insert(0, {"usuario": usuario, "ci": ci, "razon": razon})
        self._guardar_empresas(lista)
        self.ajustes.setValue("ultima_empresa", f"{usuario}|{ci}")
        if clave:
            if credenciales.guardar(usuario, ci, clave):
                self._log("Clave guardada en el llavero del sistema.", "ok")
            else:
                self._log("No se pudo guardar la clave en el llavero del sistema.", "alerta")
        self._pendiente = (usuario, ci, "")
        self._cargar_empresas((usuario, ci))

    def _ver_navegador(self):
        """Alterna: si la ventana del navegador está a la vista la minimiza; si no, la muestra."""
        if self.nav.disponible() and not self.nav.minimizado():
            self.nav.minimizar()
            self.btn_ver.setText("Ver navegador")
            return
        if not self.nav.disponible():
            exe = str(self.ajustes.value("navegador", "") or "") or None
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self.nav.abrir(portal.INICIO, exe if exe and Path(exe).is_file() else None)
            except NavegadorError as e:
                QApplication.restoreOverrideCursor()
                QMessageBox.warning(self, NOMBRE_APP, str(e))
                return
            QApplication.restoreOverrideCursor()
            self._abierto_por_app = True
        self.nav.mostrar()
        self.btn_ver.setText("Ocultar navegador")

    def _cerrar_sesion(self):
        if self.motor.ocupado or not self.empresa:
            return
        if QMessageBox.question(self, NOMBRE_APP, "¿Cerrar la sesión del SRI?") != QMessageBox.Yes:
            return
        self.empresa = None
        self.lbl_empresa.setText("Empresa: sin sesión")
        self._actualizar_botones()

        def trabajo():
            try:
                self.nav.borrar_cookies()
                self.nav.navegar(portal.INICIO, 30)
                msg = ("Sesión del SRI cerrada.", "info")
            except Exception as e:
                msg = (f"No se pudo cerrar la sesión: {e}", "error")
            self._senal_detector.mensaje.emit(*msg)

        threading.Thread(target=trabajo, daemon=True).start()

    def _detectar_empresa(self):
        """Lee en segundo plano qué empresa tiene la sesión abierta (nunca bloquea la ventana)."""
        if self.motor.ocupado or self._detectando:
            return
        self._detectando = True

        def trabajo():
            res = {"abierto": False, "emp": None}
            try:
                if self.nav.disponible():
                    res["abierto"] = True
                    v = self.nav.evaluar(portal.empresa(), 3)
                    if isinstance(v, dict) and not v.get("login"):
                        res["emp"] = v.get("emp")
            except Exception:
                pass
            self._senal_detector.listo.emit(res)

        threading.Thread(target=trabajo, daemon=True).start()

    def _empresa_detectada(self, res: dict):
        self._detectando = False
        emp = res.get("emp")
        if not res.get("abierto") or not emp:
            if self.empresa and not res.get("abierto"):
                self.empresa = None
                self.lbl_empresa.setText("Empresa: sin sesión")
                self._actualizar_botones()
            return
        if not self.empresa or emp["ruc"] != self.empresa["ruc"]:
            self.empresa = emp
            self.lbl_empresa.setText(f"Sesión abierta: {emp['ruc']}\n{emp.get('razon', '')}")
            self._actualizar_botones()

    def _actualizar_botones(self):
        ocupado = self.motor.ocupado
        self.btn_descargar.setEnabled(not ocupado)
        self.btn_detener.setEnabled(ocupado)
        self.btn_sesion.setEnabled(not ocupado and self.empresa is not None)
        for w in (self.usuario, self.ci_adicional, self.clave, self.mes, self.anio, self.cmb_empresas,
                  self.btn_olvidar, self.chk_guardar_clave):
            w.setEnabled(not ocupado)

    def _guardar_ajustes(self):
        a = self.ajustes
        a.setValue("anio", self.anio.value())
        a.setValue("mes", self.mes.currentIndex())
        a.setValue("guardar_clave", "true" if self.chk_guardar_clave.isChecked() else "false")
        for i, c in enumerate((self.chk_rec, self.chk_emi, self.chk_anu)):
            a.setValue(f"sec{i}", "true" if c.isChecked() else "false")
        for cod, c in self.chk_tipos.items():
            a.setValue(f"tipo{cod}", "true" if c.isChecked() else "false")
        a.setValue("formato", self.cmb_formato.currentData())
        a.setValue("carpeta", self.carpeta.text())

    def _descargar(self):
        if self.motor.ocupado:
            return
        usuario = self.usuario.text().strip()
        if not (usuario.isdigit() and len(usuario) in (10, 13)):
            QMessageBox.warning(self, NOMBRE_APP, "Escribe el RUC (13 dígitos) o la cédula (10 dígitos).")
            self.usuario.setFocus()
            return
        sesion_activa = self.empresa is not None and Credenciales(usuario, "").corresponde(self.empresa["ruc"])
        if not self.clave.text() and not sesion_activa:
            QMessageBox.warning(self, NOMBRE_APP, "Escribe la clave del SRI.")
            self.clave.setFocus()
            return
        tipos = [c for c, chk in self.chk_tipos.items() if chk.isChecked()]
        if not tipos and (self.chk_rec.isChecked() or self.chk_emi.isChecked()):
            QMessageBox.warning(self, NOMBRE_APP, "Elige al menos un tipo de comprobante.")
            return
        if not (self.chk_rec.isChecked() or self.chk_emi.isChecked() or self.chk_anu.isChecked()):
            QMessageBox.warning(self, NOMBRE_APP, "Elige qué descargar.")
            return
        if not self._asegurar_navegador():
            return
        self._guardar_ajustes()
        ci = self.ci_adicional.text().strip()
        clave = self.clave.text()
        guardada = credenciales.leer(usuario, ci) if self.chk_guardar_clave.isChecked() else None
        quiere_guardar = self.chk_guardar_clave.isChecked() and bool(clave)
        # una clave nueva se comprueba con el SRI antes de guardarla
        cred = Credenciales(usuario, clave, ci, verificar=quiere_guardar and clave != guardada)
        self._pendiente = (usuario, ci, clave if quiere_guardar else "")
        if not self.chk_guardar_clave.isChecked():
            self.clave.clear()  # sin guardar: la clave solo vive mientras dura la descarga
        op = Opciones(
            base=Path(self.carpeta.text()),
            ruc=usuario,
            razon="",
            anio=self.anio.value(),
            meses=[self.mes.currentIndex() + 1],
            recibidos=self.chk_rec.isChecked(),
            emitidos=self.chk_emi.isChecked(),
            anulados=self.chk_anu.isChecked(),
            tipos_recibidos=[t for t in tipos if t in portal.TIPOS_RECIBIDOS],
            tipos_emitidos=[t for t in tipos if t in portal.TIPOS_EMITIDOS],
            con_pdf=self.cmb_formato.currentData() == "ambos",
            solo_pdf=self.cmb_formato.currentData() == "pdf",
            revisar_todo=self.chk_revisar.isChecked(),
        )
        self.registro.clear()
        self.barra.setValue(0)
        self.motor.iniciar(descargar(op, cred))
        self._actualizar_botones()

    # --- señales del motor ------------------------------------------------------

    def _log(self, texto: str, nivel: str = "info"):
        color = COLORES.get(nivel, "#333")
        self.registro.append(f'<span style="color:{color}">{html.escape(texto)}</span>')
        self._log_archivo(texto, nivel)

    def _progreso(self, hecho: int, total: int, texto: str):
        self.barra.setMaximum(max(total, 1))
        self.barra.setValue(hecho)
        self.lbl_paso.setText(texto)
        if hecho % 10 == 0 or hecho == total:
            self._log_archivo(f"progreso {hecho}/{total} {texto}")

    def _log_archivo(self, texto: str, nivel: str = "paso"):
        try:
            from datetime import datetime
            ruta = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "registro.log"
            ruta.parent.mkdir(parents=True, exist_ok=True)
            with ruta.open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} [{nivel}] {texto}\n")
        except OSError:
            pass

    def _captcha(self, visible: bool):
        self.lbl_captcha.setVisible(visible)
        if visible:
            self.btn_ver.setText("Ocultar navegador")  # el motor lo pone a la vista para que pulses ahí
            self.raise_()
            self.activateWindow()

    def _terminado(self, ok: bool, msg: str):
        self.motor.esperar_fin()  # la señal llega un instante antes de que el hilo acabe
        if self._cerrar_al_terminar:
            self.close()
            return
        pendiente, self._pendiente = self._pendiente, None
        if not ok and "no aceptó el ingreso" in msg and pendiente:
            usuario, ci, _ = pendiente
            if credenciales.leer(usuario, ci) and QMessageBox.question(
                    self, NOMBRE_APP, "El SRI no aceptó la clave guardada (¿la cambiaste en el SRI?).\n"
                    "¿Borrar la clave guardada para escribir la nueva?") == QMessageBox.Yes:
                credenciales.borrar(usuario, ci)
                self.clave.clear()
                self._cargar_empresas((usuario, ci))
        self.empresa = None  # se vuelve a leer de la cabecera
        self._detectar_empresa()
        primera = msg.split("\n", 1)[0]
        self._log(primera, "ok" if ok else "error")
        self.lbl_paso.setText(primera)
        self._actualizar_botones()
        if ok:
            QMessageBox.information(self, NOMBRE_APP, msg)
        else:
            QMessageBox.warning(self, NOMBRE_APP, msg)

    def closeEvent(self, e):
        if self.motor.ocupado:
            e.ignore()  # se cierra desde _terminado: destruir un hilo en marcha rompe la app
            if not self._cerrar_al_terminar and QMessageBox.question(
                    self, NOMBRE_APP, "Hay una descarga en curso. ¿Detenerla y salir?") == QMessageBox.Yes:
                self._cerrar_al_terminar = True
                self.motor.detener()
                self._log("Deteniendo la descarga; la app se cerrará enseguida.", "info")
            return
        self._guardar_ajustes()
        if self._abierto_por_app:
            try:  # cerrar el Brave que abrió la app (termina la sesión del SRI)
                self.nav._llamar_navegador("Browser.close", {})
            except Exception:
                pass
        self.nav.cerrar()
        super().closeEvent(e)
