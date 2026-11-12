"""Punto de entrada: abre la ventana con el navegador del SRI."""

from __future__ import annotations

import sys
from pathlib import Path


def candado_unico(ruta: Path):
    """Candado de esta copia, o None si la app ya está abierta (compartirían el navegador)."""
    from PySide6.QtCore import QLockFile

    ruta.parent.mkdir(parents=True, exist_ok=True)
    candado = QLockFile(str(ruta))
    candado.setStaleLockTime(0)  # solo se considera abandonado si su proceso murió
    return candado if candado.tryLock(0) else None


def main() -> int:
    from PySide6.QtCore import QCoreApplication, QStandardPaths, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("Descargas Documentos Digitales SRI")
    app.setOrganizationName("Leninsodu")
    app.setDesktopFileName("descargas-sri")
    from PySide6.QtGui import QIcon
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "ui" / "icono.png")))
    datos = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    candado = candado_unico(datos / "app.lock")  # se conserva mientras la app corre
    if candado is None:
        QMessageBox.information(None, app.applicationName(), "La aplicación ya está abierta.")
        return 0
    from .ui.ventana import Ventana

    v = Ventana()
    v.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
