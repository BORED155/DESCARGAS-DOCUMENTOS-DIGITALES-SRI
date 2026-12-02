from __future__ import annotations

import base64
import json
import re
from datetime import date
from pathlib import Path

import pytest

from descargasri import almacen, portal, soap, tareas, xmlinfo
from descargasri.clave import buscar_clave, digito_modulo11, leer_clave

from fabrica import (RUC_CLIENTE, RUC_EMPRESA, RUC_PROVEEDOR, autorizacion, clave, factura_xml,
                     respuesta_soap, ride_pdf)


# --- clave -----------------------------------------------------------------

def test_clave_partes_y_verificador():
    cl = clave(date(2026, 3, 2), "01", RUC_PROVEEDOR, "002", "010", 4567)
    c = leer_clave(cl)
    assert c is not None
    assert c.fecha == date(2026, 3, 2)
    assert c.tipo == "01" and c.nombre_tipo == "Factura" and c.carpeta_tipo == "facturas"
    assert c.ruc_emisor == RUC_PROVEEDOR
    assert c.serie == "002-010-000004567"
    assert c.verificador_ok


def test_modulo11_casos_especiales():
    # 11 → 0 y 10 → 1, según la ficha técnica
    for base in ("0" * 48, "1" * 48, "2602202601" + "9" * 38):
        d = digito_modulo11(base)
        assert 0 <= d <= 9


def test_buscar_clave_en_texto():
    cl = clave(date(2026, 10, 2), "07", RUC_PROVEEDOR)
    assert buscar_clave(f"Retención 001-001 {cl} 02/10/2026").texto == cl
    assert buscar_clave("123") is None
    assert leer_clave("9" * 49) is None  # fecha imposible


# --- servicio web --------------------------------------------------------------

def test_soap_autorizado_arma_xml_como_el_portal():
    cl = clave(date(2026, 10, 2), "01", RUC_EMPRESA)
    comp = factura_xml(cl, RUC_EMPRESA, "EMPRESA FICTICIA S.A.", RUC_CLIENTE, "CLIENTE & CIA", date(2026, 10, 2))
    r = soap.interpretar(respuesta_soap(cl, comp))
    assert r.autorizado
    assert xmlinfo.es_autorizacion(r.xml)
    info = xmlinfo.leer(r.xml)
    assert info.clave == cl
    assert info.razon_receptor == "CLIENTE & CIA"
    assert info.total == "115.00"


def test_soap_fuera_de_rango():
    cl = clave(date(2026, 3, 2), "01", RUC_EMPRESA)
    r = soap.interpretar(respuesta_soap(cl, None, "RECHAZADA",
                                        "No es posible validar la clave de acceso ya que la fecha de emision esta fuera del rango permitido."))
    assert not r.autorizado and soap.fuera_de_rango(r)
    r2 = soap.interpretar(respuesta_soap(cl, None))
    assert r2.estado == "SIN_RESULTADO" and soap.fuera_de_rango(r2)


def test_es_autorizacion_rechaza_html():
    assert not xmlinfo.es_autorizacion(b"<!DOCTYPE html><html><body>autorizacion</body></html>")
    assert not xmlinfo.es_autorizacion(b"%PDF-1.4")


# --- almacén ------------------------------------------------------------------------

def test_registro_fusiona_y_marca_anulados(tmp_path: Path):
    cl = clave(date(2026, 3, 5), "01", RUC_PROVEEDOR)
    for n in ("a.xml", "a.pdf"):
        (tmp_path / n).write_text("x")
    reg = almacen.RegistroMes(almacen.carpeta_mes(tmp_path, 2026, 3))
    reg.poner(almacen.Registro(clave=cl, seccion="recibidos", tipo="Factura", total="10,50", archivos=["a.xml"]))
    reg.poner_anulado(cl, {"lado": "recibidos"})
    reg.guardar()
    otra = almacen.RegistroMes(almacen.carpeta_mes(tmp_path, 2026, 3))
    otra.poner(almacen.Registro(clave=cl, seccion="recibidos", tipo="Factura", archivos=["a.pdf"]))
    assert otra.datos[cl].anulado
    assert otra.datos[cl].archivos == ["a.pdf", "a.xml"]
    ruta = almacen.escribir_indice(otra, 2026, 3)
    from openpyxl import load_workbook
    wb = load_workbook(ruta)
    assert wb.sheetnames == ["Resumen", "Compras", "Ventas", "Retenciones ventas", "Retenciones compras",
                             "Anulados", "Comprobación", "Diferencias"]
    ws = wb["Compras"]
    assert ws.cell(2, ws.max_column).value == "Sí"
    assert [c.value for c in wb["Resumen"][1]][:2] == ["Empresa", tmp_path.name]
    assert tmp_path.name in ws.oddHeader.center.text


def _xml_aut(cuerpo: str) -> bytes:
    return f"<autorizacion><estado>AUTORIZADO</estado><comprobante><![CDATA[{cuerpo}]]></comprobante></autorizacion>".encode()


def test_indice_desglosa_tarifas_y_retenciones(tmp_path: Path):
    imp = "<totalImpuesto><codigo>2</codigo><codigoPorcentaje>{}</codigoPorcentaje><baseImponible>{}</baseImponible><valor>{}</valor></totalImpuesto>"
    fac = ("<factura><infoTributaria><estab>001</estab><ptoEmi>001</ptoEmi><secuencial>000000010</secuencial></infoTributaria>"
           "<infoFactura><fechaEmision>02/03/2026</fechaEmision><totalSinImpuestos>300</totalSinImpuestos>"
           "<totalConImpuestos>" + imp.format(4, 100, 15) + imp.format(8, 50, 4) + imp.format(5, 20, 1)
           + imp.format(0, 130, 0) + "</totalConImpuestos><importeTotal>320</importeTotal></infoFactura></factura>")
    nc = ("<notaCredito><infoNotaCredito><fechaEmision>05/03/2026</fechaEmision><codDocModificado>01</codDocModificado>"
          "<numDocModificado>001-001-000000010</numDocModificado><fechaEmisionDocSustento>02/03/2026</fechaEmisionDocSustento>"
          "<totalSinImpuestos>10</totalSinImpuestos><valorModificacion>11.5</valorModificacion>"
          "<totalConImpuestos>" + imp.format(4, 10, 1.5) + "</totalConImpuestos><motivo>Devolución</motivo></infoNotaCredito></notaCredito>")
    ret_v2 = ("<comprobanteRetencion version=\"2.0.0\"><infoCompRetencion><fechaEmision>06/03/2026</fechaEmision>"
              "<periodoFiscal>03/2026</periodoFiscal></infoCompRetencion><docsSustento><docSustento>"
              "<codDocSustento>01</codDocSustento><numDocSustento>001001000000010</numDocSustento>"
              "<fechaEmisionDocSustento>02/03/2026</fechaEmisionDocSustento><totalSinImpuestos>300</totalSinImpuestos>"
              "<importeTotal>320</importeTotal><impuestosDocSustento><impuestoDocSustento><codImpuestoDocSustento>2"
              "</codImpuestoDocSustento><valorImpuesto>20</valorImpuesto></impuestoDocSustento></impuestosDocSustento>"
              "<retenciones><retencion><codigo>1</codigo><codigoRetencion>312</codigoRetencion><baseImponible>300</baseImponible>"
              "<porcentajeRetener>1.75</porcentajeRetener><valorRetenido>5.25</valorRetenido></retencion>"
              "<retencion><codigo>2</codigo><codigoRetencion>1</codigoRetencion><baseImponible>20</baseImponible>"
              "<porcentajeRetener>30</porcentajeRetener><valorRetenido>6</valorRetenido></retencion></retenciones>"
              "</docSustento></docsSustento></comprobanteRetencion>")
    ret_v1 = ("<comprobanteRetencion><infoCompRetencion><fechaEmision>07/03/2026</fechaEmision></infoCompRetencion>"
              "<impuestos><impuesto><codigo>1</codigo><codigoRetencion>303</codigoRetencion><baseImponible>100</baseImponible>"
              "<porcentajeRetener>10</porcentajeRetener><valorRetenido>10</valorRetenido><codDocSustento>01</codDocSustento>"
              "<numDocSustento>002001000000099</numDocSustento><fechaEmisionDocSustento>01/03/2026</fechaEmisionDocSustento>"
              "</impuesto></impuestos></comprobanteRetencion>")
    reg = almacen.RegistroMes(almacen.carpeta_mes(tmp_path, 2026, 3))
    for i, (sec, tipo, xml) in enumerate((("emitidos", "Factura", fac), ("emitidos", "Nota de crédito", nc),
                                          ("recibidos", "Comprobante de retención", ret_v2),
                                          ("emitidos", "Comprobante de retención", ret_v1))):
        (tmp_path / f"{i}.xml").write_bytes(_xml_aut(xml))
        reg.poner(almacen.Registro(clave=f"c{i}", seccion=sec, tipo=tipo, serie=f"s{i}", archivos=[f"{i}.xml"]))
    from openpyxl import load_workbook
    wb = load_workbook(almacen.escribir_indice(reg, 2026, 3))

    def filas(nombre):
        ws = wb[nombre]
        cab = [c.value for c in ws[1]]
        todas = [dict(zip(cab, (c.value for c in fila))) for fila in ws.iter_rows(min_row=2)]
        return [f for f in todas if any(f.values()) and not str(f[cab[0]]).startswith("TOTAL")]

    def totales(nombre):
        ws = wb[nombre]
        cab = [c.value for c in ws[1]]
        return {fila[0].value: dict(zip(cab, (c.value for c in fila))) for fila in ws.iter_rows(min_row=2)
                if str(fila[0].value or "").startswith("TOTAL")}

    em = {f["Tipo"]: f for f in filas("Ventas")}
    f = em["Factura"]
    assert (f["Subtotal 15%"], f["Subtotal 8%"], f["Subtotal 5%"], f["Subtotal 0%"]) == (100, 50, 20, 130)
    assert (f["IVA 15%"], f["IVA 8%"], f["IVA 5%"], f["IVA total"]) == (15, 4, 1, 20)
    assert em["Nota de crédito"]["Doc. afectado"] == "001-001-000000010"
    assert em["Comprobante de retención"]["Ret. renta"] == 10
    assert filas("Compras") == []  # la retención recibida solo sale en «Retenciones ventas»
    tv = totales("Ventas")  # un total por tipo: la nota de crédito no se suma a las facturas
    assert tv["TOTAL Factura"]["Subtotal 15%"] == 100 and tv["TOTAL Nota de crédito"]["Subtotal 15%"] == 10
    assert totales("Retenciones ventas")["TOTAL"]["Total retenido"] == 11.25
    (v,) = filas("Retenciones ventas")
    assert v["Doc. afectado"] == "001-001-000000010" and v["Subtotal doc."] == 300 and v["IVA doc."] == 20
    assert (v["Base renta"], v["% renta"], v["Valor ret. renta"]) == (300, "1.75%", 5.25)
    assert (v["Base IVA"], v["% IVA"], v["Valor ret. IVA"], v["Total retenido"]) == (20, "30%", 6, 11.25)
    (c,) = filas("Retenciones compras")
    assert c["Doc. afectado"] == "002-001-000000099" and c["Valor ret. renta"] == 10 and c["Valor ret. IVA"] is None


def test_nombre_seguro():
    assert almacen.nombre_seguro('EMPRESA: "X/Y" S.A.') == "EMPRESA X Y S.A"


# --- tareas con un portal simulado ------------------------------------------------------

class PortalFalso:
    """Imita las respuestas del portal del SRI a las órdenes de las tareas."""

    def __init__(self, recibidos: dict, emitidos: dict, anulados: list, por_pagina=50):
        self.recibidos = recibidos  # (mes, tipo) -> [(clave, xml bytes)]
        self.emitidos = emitidos    # (fecha, tipo) -> [clave]
        self.anulados = anulados    # [(lado, clave)]
        self.pagina = ""
        self.filas: list = []
        self.por_pagina = por_pagina
        self.pag = 0
        self.seccion = ""
        self.consultas = 0
        self.rechazos = 0       # cuántas consultas de recibidos responden «Captcha incorrecta»
        self.rechazado = False

    def js(self, codigo: str):
        t = codigo[len(portal.LIB):] if codigo.startswith(portal.LIB) else codigo
        if "D.empresa()" in t:
            return {"url": "x", "emp": {"ruc": RUC_EMPRESA, "razon": "EMPRESA FICTICIA S.A."}, "login": False}
        if "g('btnBuscar').click()" in t:
            mes = int(re.search(r"D\.elegir\(g\('mes'\), '(\d+)'\)", t).group(1))
            tipo = re.search(r"cmbTipoComprobante'\), '(\d)'\)", t).group(1)
            self._poner([(c, x) for c, x in self.recibidos.get((mes, tipo), [])], "rec")
            self.rechazado = self.rechazos > 0
            if self.rechazado:
                self.rechazos -= 1
            return {"ok": True}
        if "filtros: true" in t:
            return {"ok": True}
        if t.strip().startswith("const D = window.__dds; D.marcar(); return true;") or "D.marcar(); return true;" in t:
            self.marcado_manual = getattr(self, "marcado_manual", 0) + 1
            self.rechazado = False  # el usuario pulsa Consultar
            return True
        if "g('btnConsultar').click()" in t:
            f = re.search(r"c\.value = '([\d/]+)'", t).group(1)
            tipo = re.search(r"cmbTipoComprobante'\), '(\d)'\)", t).group(1)
            self._poner([(c, None) for c in self.emitidos.get((f, tipo), [])], "emi")
            return {"ok": True}
        if "D.estado(" in t:
            if self.rechazado:
                return {"libre": True, "captcha": False, "filas": -1, "mensajes": "Captcha incorrecta"}
            n = len(self._visibles())
            return {"libre": True, "captcha": False, "filas": n,
                    "mensajes": "" if n else "No existen datos para los parámetros ingresados"}
        if "D.total(" in t:
            return {"total": len(self.filas), "porPagina": self.por_pagina,
                    "paginas": max(1, -(-len(self.filas) // self.por_pagina)), "pagina": self.pag}
        if "setRowsPerPage" in t:
            self.por_pagina = 500
            self.pag = 0
            return {"ok": True}
        if "setPage(" in t:
            self.pag = int(re.search(r"setPage\((\d+)\)", t).group(1))
            return {"ok": True}
        if "D.leer(" in t:
            if self.seccion == "rec":
                cols = ["Nro", "RUC y Razón social emisor", "Tipo y serie de comprobante",
                        "Clave de acceso / Nro. Autorización", "Fecha y hora de autorización", "Fecha emisión",
                        "Valor sin impuestos", "IVA", "Importe Total", "Documento", "RIDE", "Documentos relacionados"]
            else:
                cols = ["Nro", "Tipo y serie de comprobante", "Clave de acceso / Nro. Autorización",
                        "Fecha y hora de autorización", "Fecha emisión", "Valor sin impuestos", "IVA",
                        "Importe Total", "RIDE", "Documentos Relacionados"]
            filas = []
            base = self.pag * self.por_pagina
            for i, (c, _x) in enumerate(self._visibles()):
                k = base + i
                cel = [str(k + 1)]
                if self.seccion == "rec":
                    cel.append(f"{RUC_PROVEEDOR} PROVEEDOR FICTICIO")
                cel += ["Factura " + c[24:27] + "-" + c[27:30] + "-" + c[30:39], c, "02/03/2026 10:00:00",
                        f"{c[0:2]}/{c[2:4]}/{c[4:8]}", "100.00", "15.00", "115.00"]
                cel += ["", "", ""] if self.seccion == "rec" else ["", ""]
                filas.append({"celdas": cel,
                              "xml": f"frmPrincipal:tablaCompRecibidos:{k}:lnkXml" if self.seccion == "rec" else None,
                              "pdf": f"frmPrincipal:tabla:{k}:lnkPdf"})
            return {"cols": cols, "filas": filas}
        if "btnBuscar')" in t and "click" not in t:
            return self.pagina == "rec"
        if "Comprobantes electrónicos emitidos'" in t and "some(" in t:
            return self.pagina == "consultas"
        if "D.clicTexto(" in t:
            self.pagina = "emi" if "emitidos" in t else "anu"
            return True
        if "calendarFechaDesde_input')" in t:
            return self.pagina == "emi"
        if "Consulta comprobantes anulados'" in t:
            return self.pagina == "anulacion"
        if "enero" in t and "select option" in t:
            return self.pagina == "anu"
        if "No encontré los filtros" in t:
            return {"ok": True}
        if "nuevas:" in t:
            return {"libre": True, "nuevas": 2, "total": 2, "mensajes": ""}
        if "rf-ds-btn-next');\n      if (!sig" in t:
            return False
        if "const out = []" in t:
            out = []
            for lado in ("emitidos", "recibidos"):
                filas = [["0000000000001", "X", "Factura", c[24:27] + "-" + c[27:30] + "-" + c[30:39], c]
                         for l, c in self.anulados if l == lado]
                out.append({"id": lado, "lado": lado,
                            "cols": ["Identificación receptor" if lado == "emitidos" else "RUC Emisor",
                                     "Razón social", "Tipo de comprobante", "Serie de comprobante", "Clave de acceso"],
                            "filas": filas, "hay_siguiente": False})
            return out
        raise AssertionError("JS no esperado: " + t[:200])

    def _poner(self, filas, seccion):
        self.filas = filas
        self.seccion = seccion
        self.por_pagina = 50
        self.pag = 0
        self.consultas += 1

    def _visibles(self):
        a = self.pag * self.por_pagina
        return self.filas[a:a + self.por_pagina]

    def bajar(self, codigo: str):
        link = re.search(r'D\.bajar\("([^"]+)"\)', codigo).group(1)
        k = int(link.split(":")[2])
        visibles = range(self.pag * self.por_pagina, self.pag * self.por_pagina + len(self._visibles()))
        if k not in visibles:  # como el portal real: solo filas visibles
            cont, tipo = b"<!DOCTYPE html><html></html>", "text/html"
        elif link.endswith("lnkXml"):
            cont, tipo = self.filas[k][1], "text/xml"
        else:
            c = self.filas[k][0]
            cont, tipo = ride_pdf(c, "CLIENTE " + c[30:39]), "application/pdf"
        return {"ok": True, "v": {"status": 200, "tipo": tipo, "b64": base64.b64encode(cont).decode()}}

    def navegar(self, url: str):
        self.pagina = {portal.URL_RECIBIDOS: "rec", portal.URL_CONSULTAS: "consultas",
                       portal.URL_ANULACION: "anulacion"}[url]


def ejecutar(gen, falso: PortalFalso, avisos: list):
    valor = None
    while True:
        try:
            orden = gen.send(valor)
        except StopIteration as fin:
            return fin.value
        valor = None
        if isinstance(orden, tareas.Js):
            valor = json.loads(json.dumps(falso.js(orden.codigo)))
        elif isinstance(orden, tareas.JsAsync):
            valor = falso.bajar(orden.codigo)
        elif isinstance(orden, tareas.Navegar):
            falso.navegar(orden.url)
            valor = True
        elif isinstance(orden, tareas.Python):
            valor = orden.funcion(*orden.args)
        elif isinstance(orden, tareas.Aviso):
            avisos.append(orden.texto)


@pytest.fixture
def escenario(tmp_path, monkeypatch):
    rec = []
    for i in range(53):  # 53 facturas: dos páginas de 50, como marzo
        cl = clave(date(2026, 3, 1 + i % 28), "01", RUC_PROVEEDOR, sec=i + 1)
        rec.append((cl, autorizacion(cl, factura_xml(cl, RUC_PROVEEDOR, "PROVEEDOR FICTICIO", RUC_EMPRESA,
                                                         "EMPRESA FICTICIA S.A.", date(2026, 3, 1)))))
    emi_reciente = clave(date(2026, 3, 2), "01", RUC_EMPRESA, "001", "002", 454)
    emi_viejo = clave(date(2026, 3, 2), "01", RUC_EMPRESA, "001", "002", 455)
    ret = clave(date(2026, 3, 3), "07", RUC_EMPRESA, "001", "002", 12)
    falso = PortalFalso(
        recibidos={(3, "1"): rec},
        emitidos={("02/03/2026", "1"): [emi_reciente, emi_viejo], ("03/03/2026", "6"): [ret]},
        anulados=[("recibidos", rec[0][0])],
    )

    def soap_falso(cl, timeout=30.0):
        if cl == emi_reciente:
            comp = factura_xml(cl, RUC_EMPRESA, "EMPRESA FICTICIA S.A.", RUC_CLIENTE, "CLIENTE FICTICIO", date(2026, 3, 2))
            return soap.interpretar(respuesta_soap(cl, comp))
        return soap.interpretar(respuesta_soap(cl, None, "RECHAZADA", "fecha de emision esta fuera del rango permitido"))

    monkeypatch.setattr(soap, "consultar", soap_falso)
    op = tareas.Opciones(base=tmp_path, ruc=RUC_EMPRESA, razon="EMPRESA FICTICIA S.A.", anio=2026, meses=[3],
                         tipos_recibidos=["1"], tipos_emitidos=["1", "6"], pausa_ms=(0, 0), hoy=date(2026, 3, 4))
    return falso, op, rec, emi_reciente, emi_viejo, ret


def test_descarga_completa_simulada(escenario):
    falso, op, rec, emi_reciente, emi_viejo, ret = escenario
    avisos: list = []
    res = ejecutar(tareas.descargar(op), falso, avisos)
    assert res.xml_portal == 53            # las dos páginas (se pide 500 por página)
    assert res.errores == 0
    mes = almacen.carpeta_mes(op.carpeta, 2026, 3)
    assert len(list((mes / almacen.CONTABILIDAD / "recibidos" / "facturas").glob("*.xml"))) == 53
    # emitido reciente: XML del servicio web; el que el SRI ya no da: PDF
    assert (mes / almacen.CONTABILIDAD / "emitidos" / "facturas" / "2026-03-02 CLIENTE FICTICIO Factura 001-002-000000454.xml").is_file()
    assert (mes / almacen.CONTABILIDAD / "emitidos" / "facturas" / "2026-03-02 CLIENTE 000000455 Factura 001-002-000000455.pdf").is_file()
    assert (mes / almacen.CONTABILIDAD / "emitidos" / "retenciones" / "2026-03-03 CLIENTE 000000012 Retención 001-002-000000012.pdf").is_file()
    assert (mes / almacen.CONTABILIDAD / "recibidos" / "facturas" / "2026-03-01 PROVEEDOR FICTICIO Factura 001-001-000000001.xml").is_file()
    assert res.xml_servicio == 1 and res.anulados == 1
    datos = json.loads((mes / "registro.json").read_text(encoding="utf-8"))
    assert datos["comprobantes"][rec[0][0]]["anulado"] is True
    assert datos["comprobantes"][emi_reciente]["razon_contraparte"] == "CLIENTE FICTICIO"
    assert (mes / "indice 2026-03 EMPRESA FICTICIA S.A.xlsx").is_file()
    assert res.completo
    assert any(a.startswith("COMPLETO") for a in avisos)
    assert any("✔ Recibidos · Factura: SRI 53 · en carpeta 53" in a for a in avisos)
    assert datos["comprobacion"]["recibidos|Factura"]["completo"] is True

    # segunda vez: nada se vuelve a bajar
    res2 = ejecutar(tareas.descargar(op), PortalFalso(falso.recibidos, falso.emitidos, falso.anulados), [])
    assert res2.nuevos == 0 and res2.existentes == 56


def test_sesion_de_otra_empresa(escenario):
    falso, op, *_ = escenario
    op.ruc = "0999999999001"
    with pytest.raises(tareas.Falla):
        ejecutar(tareas.descargar(op), falso, [])


def test_dias_del_mes_hasta_ayer():
    assert len(tareas.dias_del_mes(2026, 2, date(2026, 11, 5))) == 28
    dias = tareas.dias_del_mes(2026, 11, date(2026, 11, 5))
    assert dias[0] == date(2026, 11, 1) and dias[-1] == date(2026, 11, 4)   # hoy no: el SRI no lo acepta
    assert tareas.dias_del_mes(2026, 11, date(2026, 11, 1)) == []           # día 1: aún nada


def test_mensaje_fecha_futura_no_se_reintenta():
    assert tareas.sin_resultados({"filas": -1, "mensajes": "La fecha ingresada debe ser menor a la fecha actual"})


def test_columnas_por_titulo():
    pos = tareas.columnas(["Nro", "RUC y Razón social emisor", "Tipo y serie de comprobante",
                           "Clave de acceso / Nro. Autorización", "Fecha y hora de autorización", "Fecha emisión",
                           "Valor sin impuestos", "IVA", "Importe Total"])
    assert pos == {"emisor": 1, "tipo_serie": 2, "clave": 3, "fecha_aut": 4, "fecha_emi": 5,
                   "sin_imp": 6, "iva": 7, "total": 8}


def test_captcha_rechazado_reintenta_y_pide_al_usuario(escenario):
    falso, op, rec, *_ = escenario
    op.emitidos = op.anulados = False
    falso.rechazos = 3  # 1 consulta + 2 reintentos rechazados → se pide al usuario
    avisos: list = []
    capt: list = []
    gen = tareas.descargar(op)
    valor = None
    while True:
        try:
            orden = gen.send(valor)
        except StopIteration as fin:
            res = fin.value
            break
        valor = None
        if isinstance(orden, tareas.Js):
            valor = json.loads(json.dumps(falso.js(orden.codigo)))
        elif isinstance(orden, tareas.JsAsync):
            valor = falso.bajar(orden.codigo)
        elif isinstance(orden, tareas.Navegar):
            falso.navegar(orden.url)
        elif isinstance(orden, tareas.Aviso):
            avisos.append(orden.texto)
        elif isinstance(orden, tareas.Captcha):
            capt.append(orden.visible)
    assert res.xml_portal == 53
    assert capt == [True, False]
    assert sum("reintento" in a for a in avisos) == 2
    assert any("botón azul «Consultar»" in a for a in avisos)


# --- ingreso al SRI -------------------------------------------------------------

class LoginFalso:
    def __init__(self, sesion_ruc: str | None, clave_ok: str = "buena"):
        self.sesion_ruc = sesion_ruc
        self.clave_ok = clave_ok
        self.en_login = sesion_ruc is None
        self.error = ""
        self.borrados = 0
        self.ingresos = []

    def js(self, codigo: str):
        t = codigo[len(portal.LIB):] if codigo.startswith(portal.LIB) else codigo
        if "error: [...new Set" in t:
            return {"login": self.en_login, "url": "x", "error": self.error}
        if "kc-form-login'), url" in t:
            return {"login": self.en_login, "url": "x"}
        if "poner('usuario'" in t:
            usuario = re.search(r"poner\('usuario', \"(\d+)\"\)", t).group(1)
            clave = re.search(r"poner\('password', \"([^\"]*)\"\)", t).group(1)
            self.ingresos.append(usuario)
            if clave == self.clave_ok:
                self.sesion_ruc, self.en_login = (usuario if len(usuario) == 13 else usuario + "001"), False
            else:
                self.error = "Usuario o clave incorrectos"
            return {"ok": True}
        if "D.empresa()" in t:
            return {"url": "x", "emp": {"ruc": self.sesion_ruc, "razon": "EMPRESA " + self.sesion_ruc[-4:]} if self.sesion_ruc else None,
                    "login": self.en_login}
        if "btnBuscar')" in t:
            return not self.en_login
        if "kc-form-login')" in t:
            return self.en_login
        raise AssertionError("JS no esperado: " + t[:120])


def correr_login(falso: LoginFalso, cred):
    gen = tareas.iniciar_sesion(cred)
    valor = None
    while True:
        try:
            orden = gen.send(valor)
        except StopIteration as fin:
            return fin.value
        valor = None
        if isinstance(orden, tareas.Js):
            valor = falso.js(orden.codigo)
        elif isinstance(orden, tareas.BorrarSesion):
            falso.borrados += 1
            falso.sesion_ruc, falso.en_login = None, True


def test_login_reutiliza_sesion_del_mismo_ruc():
    f = LoginFalso(RUC_EMPRESA)
    emp = correr_login(f, tareas.Credenciales(RUC_EMPRESA, ""))
    assert emp["ruc"] == RUC_EMPRESA and f.ingresos == [] and f.borrados == 0


def test_login_cambia_de_empresa():
    f = LoginFalso(RUC_PROVEEDOR)
    emp = correr_login(f, tareas.Credenciales(RUC_EMPRESA, "buena"))
    assert f.borrados == 1 and f.ingresos == [RUC_EMPRESA] and emp["ruc"] == RUC_EMPRESA


def test_login_con_cedula_y_clave_incorrecta():
    f = LoginFalso(None)
    with pytest.raises(tareas.Falla, match="Usuario o clave incorrectos"):
        correr_login(f, tareas.Credenciales("1700000003", "mala"))
    f2 = LoginFalso(None)
    emp = correr_login(f2, tareas.Credenciales("1700000003", "buena"))
    assert emp["ruc"] == "1700000003001"


class LoginCaducado(LoginFalso):
    """Sesión caducada: la página de recibidos carga y luego redirige al ingreso."""
    def __init__(self):
        super().__init__(None)
        self.vista = 0

    def js(self, codigo: str):
        t = codigo[len(portal.LIB):] if codigo.startswith(portal.LIB) else codigo
        if self.vista == 0 and "btnBuscar')" in t:
            self.vista = 1
            return True
        if self.vista < 2 and "kc-form-login'), url" in t:
            return {"login": False, "url": "x"}
        if self.vista == 1 and "D.empresa()" in t:
            self.vista = 2
            return {"url": "x/openid-connect/auth", "emp": None, "login": True}
        return super().js(codigo)


def test_login_con_sesion_caducada_entra_sin_error():
    f = LoginCaducado()
    emp = correr_login(f, tareas.Credenciales(RUC_EMPRESA, "buena"))
    assert f.ingresos == [RUC_EMPRESA] and emp["ruc"] == RUC_EMPRESA


def test_credenciales_no_muestran_la_clave():
    assert "secreta" not in repr(tareas.Credenciales(RUC_EMPRESA, "secreta"))


class PortalQueFalla(PortalFalso):
    """Portal que corta la sesión tras unas descargas o miente en el total."""

    def __init__(self, *a, cortar_tras=None, total_falso=None, **k):
        super().__init__(*a, **k)
        self.cortar_tras = cortar_tras
        self.total_falso = total_falso
        self.descargas = 0
        self.sesion = True
        self.reingresos = 0

    def js(self, codigo):
        t = codigo[len(portal.LIB):] if codigo.startswith(portal.LIB) else codigo
        if "kc-form-login'), url" in t and "error:" not in t:
            return {"login": not self.sesion, "url": "x"}
        if "error: [...new Set" in t:
            return {"login": not self.sesion, "url": "x", "error": ""}
        if "poner('usuario'" in t:
            self.sesion = True
            self.reingresos += 1
            return {"ok": True}
        if not self.sesion and "D.empresa()" in t:
            return {"url": "x", "emp": None, "login": True}
        if not self.sesion and "btnBuscar')" in t:
            return False
        if self.total_falso and "D.total(" in t:
            v = super().js(codigo)
            v["total"] = self.total_falso
            return v
        return super().js(codigo)

    def bajar(self, codigo):
        self.descargas += 1
        if self.cortar_tras and self.descargas == self.cortar_tras and self.sesion:
            self.sesion = False
        if not self.sesion:
            return {"ok": True, "v": {"status": 200, "tipo": "text/html",
                                      "b64": base64.b64encode(b"<html>login</html>").decode()}}
        return super().bajar(codigo)

    def navegar(self, url):
        if not self.sesion:
            self.pagina = "login"
            return
        super().navegar(url)


def _solo_recibidos(op):
    op.emitidos = op.anulados = False
    return op


def test_sesion_cortada_vuelve_a_entrar_y_completa(escenario):
    falso, op, *_ = escenario
    p = PortalQueFalla(falso.recibidos, falso.emitidos, falso.anulados, cortar_tras=10)
    avisos: list = []
    cred = tareas.Credenciales(RUC_EMPRESA, "clave-de-prueba")
    gen = tareas.descargar(_solo_recibidos(op), cred)
    res = _correr(gen, p, avisos)
    assert p.reingresos == 1
    assert res.completo and res.xml_portal == 53
    assert any("Se volvió a entrar" in a for a in avisos)
    assert cred.clave == ""  # se borra al terminar


def test_total_inconsistente_queda_incompleto(escenario):
    falso, op, *_ = escenario
    p = PortalQueFalla(falso.recibidos, falso.emitidos, falso.anulados, total_falso=60)
    avisos: list = []
    res = _correr(tareas.descargar(_solo_recibidos(op)), p, avisos)
    assert not res.completo
    assert any(a.startswith("INCOMPLETO") for a in avisos)
    assert any("✘ Recibidos · Factura" in a for a in avisos)


def _correr(gen, falso, avisos):
    valor, error = None, None
    while True:
        try:
            orden = gen.throw(error) if error is not None else gen.send(valor)
        except StopIteration as fin:
            return fin.value
        valor, error = None, None
        if isinstance(orden, tareas.Js):
            valor = json.loads(json.dumps(falso.js(orden.codigo)))
        elif isinstance(orden, tareas.JsAsync):
            valor = falso.bajar(orden.codigo)
        elif isinstance(orden, tareas.Navegar):
            falso.navegar(orden.url)
        elif isinstance(orden, tareas.Python):
            try:  # como el motor: el error de la función se lanza dentro de la tarea
                valor = orden.funcion(*orden.args)
            except Exception as e:
                error = e
        elif isinstance(orden, tareas.Aviso):
            avisos.append(orden.texto)


def test_segunda_vez_no_vuelve_a_consultar_dias_verificados(escenario):
    falso, op, rec, emi_reciente, emi_viejo, ret = escenario
    op.hoy = date(2026, 4, 30)  # marzo ya cerrado
    res1 = _correr(tareas.descargar(op), falso, [])
    assert res1.completo
    consultas_1 = falso.consultas
    assert consultas_1 >= 31 * 2  # 31 días × 2 tipos de emitidos + recibidos

    p2 = PortalFalso(falso.recibidos, falso.emitidos, falso.anulados)
    avisos: list = []
    res2 = _correr(tareas.descargar(op), p2, avisos)
    assert res2.completo and res2.nuevos == 0
    assert p2.consultas == 1  # solo la consulta de recibidos (facturas)
    assert any(a.startswith("En la carpeta ya hay (03/2026)") for a in avisos)
    assert any("día(s) ya verificados" in a for a in avisos)

    # si se borra un archivo emitido, ese día se vuelve a consultar y se baja solo ese
    (almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "emitidos" / "facturas" / "2026-03-02 CLIENTE 000000455 Factura 001-002-000000455.pdf").unlink()
    p3 = PortalFalso(falso.recibidos, falso.emitidos, falso.anulados)
    res3 = _correr(tareas.descargar(op), p3, [])
    assert res3.completo and res3.nuevos == 1 and p3.consultas == 2

    # «Volver a revisar todo» consulta todos los días otra vez
    op.revisar_todo = True
    p4 = PortalFalso(falso.recibidos, falso.emitidos, falso.anulados)
    _correr(tareas.descargar(op), p4, [])
    assert p4.consultas == consultas_1


def test_archivos_con_nombre_antiguo_se_renombran_sin_bajar(escenario):
    falso, op, rec, *_ = escenario
    op.emitidos = op.anulados = False
    carpeta = almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "recibidos" / "facturas"
    carpeta.mkdir(parents=True)
    for cl, xml in rec[:5]:  # 5 ya bajados con la versión anterior (nombre = clave)
        (carpeta / f"{cl}.xml").write_bytes(xml)
    res = _correr(tareas.descargar(op), PortalFalso(falso.recibidos, {}, []), [])
    assert res.completo and res.existentes == 5 and res.xml_portal == 48
    nombres = sorted(x.name for x in carpeta.iterdir())
    assert len(nombres) == 53 and not any(n.startswith("0") for n in nombres)
    assert "2026-03-01 PROVEEDOR FICTICIO Factura 001-001-000000001.xml" in nombres


def test_nombre_archivo_legible():
    from descargasri.clave import leer_clave
    c = leer_clave(clave(date(2026, 3, 31), "07", RUC_PROVEEDOR, "001", "102", 17002))
    assert almacen.nombre_archivo(c, 'SUPER/LIQUORS: "S.A."', ".xml") == \
        "2026-03-31 SUPER LIQUORS S.A. Retención 001-102-000017002.xml"


def test_clave_nueva_se_comprueba_aunque_haya_sesion():
    f = LoginFalso(RUC_EMPRESA)
    emp = correr_login(f, tareas.Credenciales(RUC_EMPRESA, "buena", verificar=True))
    assert f.borrados == 1 and f.ingresos == [RUC_EMPRESA] and emp["ruc"] == RUC_EMPRESA
    f2 = LoginFalso(RUC_EMPRESA)
    with pytest.raises(tareas.Falla, match="no aceptó"):
        correr_login(f2, tareas.Credenciales(RUC_EMPRESA, "mala", verificar=True))


def test_revision_detecta_archivo_cambiado(escenario):
    falso, op, rec, *_ = escenario
    op.emitidos = op.anulados = False
    _correr(tareas.descargar(op), falso, [])
    carpeta = almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "recibidos" / "facturas"
    a, b = sorted(carpeta.iterdir())[:2]
    a.write_bytes(b.read_bytes())          # un XML reemplazado por otro comprobante
    sorted(carpeta.iterdir())[5].write_text("<html>error</html>")  # otro dañado
    avisos: list = []
    op.reparados = []
    res = _correr(tareas.descargar(op), PortalFalso(falso.recibidos, {}, []), avisos)
    # se apartan los dos archivos malos y se vuelven a bajar: queda completo
    assert res.completo and res.xml_portal == 2
    assert any("2 archivo(s) dañados o cambiados" in x for x in avisos)
    assert len(list(carpeta.glob("*.dañado"))) == 2
    assert len(list(carpeta.glob("*.xml"))) == 53
    datos = json.loads((almacen.carpeta_mes(op.carpeta, 2026, 3) / "registro.json").read_text(encoding="utf-8"))
    assert datos["diferencias"] == []


def test_revision_marca_archivo_que_falta_sin_volver_a_consultar(escenario, tmp_path):
    from descargasri import verificacion
    falso, op, rec, *_ = escenario
    op.emitidos = op.anulados = False
    _correr(tareas.descargar(op), falso, [])
    rmes = almacen.RegistroMes(almacen.carpeta_mes(op.carpeta, 2026, 3))
    primero = sorted((almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "recibidos" / "facturas").iterdir())[0]
    primero.unlink()
    revisados, difs = verificacion.revisar_archivos(op.carpeta, rmes)
    assert revisados == 53 and len(difs) == 1 and difs[0].problema == "no hay archivo en la carpeta"


def test_lector_de_ride():
    from descargasri import xmlinfo
    i = xmlinfo.leer_ride(ride_pdf("1" * 49, "CLIENTE DE PRUEBA S.A."))
    assert i.razon_receptor == "CLIENTE DE PRUEBA S.A." and i.id_receptor == "1700000003001"
    assert i.total == "115.00"


def test_dia_verificado_con_archivo_danado_se_repara(escenario):
    falso, op, rec, emi_reciente, emi_viejo, ret = escenario
    op.hoy = date(2026, 4, 30)
    op.recibidos = op.anulados = False
    _correr(tareas.descargar(op), falso, [])
    pdf = almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "emitidos" / "facturas" / "2026-03-02 CLIENTE 000000455 Factura 001-002-000000455.pdf"
    pdf.write_bytes(b"%PDF-1.4 roto")
    # 2.ª vez: ese día ya no cuenta como verificado; se consulta, se aparta el dañado y se baja otra vez
    p2 = PortalFalso({}, falso.emitidos, [])
    r2 = _correr(tareas.descargar(op), p2, [])
    assert r2.completo and p2.consultas == 1 and pdf.is_file()
    assert (pdf.parent / (pdf.name + ".dañado")).is_file()


def test_recordatorio_de_repaso(escenario):
    falso, op, *_ = escenario
    op.emitidos = op.anulados = False
    op.hoy = date(2026, 4, 5)
    avisos: list = []
    _correr(tareas.descargar(op), falso, avisos)
    assert any("vuelve a pulsar Descargar desde el 11/04/2026" in a for a in avisos)
    op.hoy = date(2026, 4, 20)
    avisos2: list = []
    _correr(tareas.descargar(op), PortalFalso(falso.recibidos, {}, []), avisos2)
    assert not any(a.startswith("Recordatorio") for a in avisos2)


def test_rechazo_manual_avisa_y_recarga_la_pagina(escenario):
    falso, op, *_ = escenario
    op.emitidos = op.anulados = False
    pulsadas = {"n": 0}

    class Rechaza(PortalFalso):
        navegaciones = 0

        def navegar(self, url):
            Rechaza.navegaciones += 1
            super().navegar(url)

        def js(self, codigo):
            if "D.marcar(); return true;" in codigo and "filtros: true" not in codigo:
                pulsadas["n"] += 1
                self.pulsada = pulsadas["n"]
                # 1.ª pulsación: el SRI vuelve a rechazar; 2.ª: acepta
                self.rechazado = pulsadas["n"] == 1
                return True
            return super().js(codigo)

    p = Rechaza(falso.recibidos, {}, [])
    p.rechazos = 3
    avisos: list = []
    res = _correr(tareas.descargar(op), p, avisos)
    assert res.completo and pulsadas["n"] == 2
    assert any("volvió a responder" in a for a in avisos)
    assert any("botón azul" in a for a in avisos)
    assert Rechaza.navegaciones >= 5  # inicio + 2 reintentos + 2 páginas para el usuario


def test_navegador_cerrado_se_reabre_y_sigue(escenario):
    falso, op, rec, *_ = escenario
    op.emitidos = op.anulados = False
    p = PortalQueFalla(falso.recibidos, {}, [])
    p.rechazos = 3  # la consulta y sus 2 reintentos sin ventana son rechazados
    avisos: list = []
    capt: list = []
    reaperturas = []
    gen = tareas.descargar(op, tareas.Credenciales(RUC_EMPRESA, "clave-de-prueba"))
    valor = None
    while True:
        try:
            orden = gen.send(valor)
        except StopIteration as fin:
            res = fin.value
            break
        valor = None
        if isinstance(orden, tareas.Js):
            valor = json.loads(json.dumps(p.js(orden.codigo)))
        elif isinstance(orden, tareas.JsAsync):
            valor = p.bajar(orden.codigo)
        elif isinstance(orden, tareas.Navegar):
            p.navegar(orden.url)
        elif isinstance(orden, tareas.MostrarNavegador):
            reaperturas.append(1)
            p.sesion = False  # reabrir el navegador pierde la sesión
            valor = True
        elif isinstance(orden, tareas.Aviso):
            avisos.append(orden.texto)
        elif isinstance(orden, tareas.Captcha):
            capt.append(orden.visible)
    assert reaperturas == [1] and p.reingresos == 1
    assert res.completo and res.xml_portal == 53
    assert capt == []  # no hizo falta pedir nada al usuario


def test_solo_pdf(escenario):
    from pypdf import PdfReader
    falso, op, rec, emi_reciente, emi_viejo, ret = escenario
    op.solo_pdf = True
    avisos: list = []
    res = _correr(tareas.descargar(op), falso, avisos)
    pdf = almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.IMPRIMIR
    assert res.completo
    assert len(list((pdf / "Compras").glob("*.pdf"))) == 53
    assert (pdf / "Ventas" / "2026-03-02 CLIENTE 000000454 Factura 001-002-000000454.pdf").is_file()
    assert (pdf / "Retenciones compras" / "2026-03-03 CLIENTE 000000012 Retención 001-002-000000012.pdf").is_file()
    assert not list((almacen.carpeta_mes(op.carpeta, 2026, 3)).rglob("*.xml"))   # ningún XML
    assert not (almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "recibidos").exists()  # todo va a la carpeta PDF
    # consolidado: 53 compras + 2 ventas + 1 retención, menos 1 anulado (rec[0])
    cons = pdf / "Consolidado 2026-03.pdf"
    lector = PdfReader(str(cons))
    assert len(lector.pages) == 55
    grupos = [o.title for o in lector.outline if not isinstance(o, list)]
    assert grupos == ["Compras", "Retenciones compras", "Ventas"]
    assert any("55 documento(s), 55 página(s); se dejaron fuera 1 anulado(s)" in a for a in avisos)


def test_completa_crea_las_dos_carpetas(escenario):
    from pypdf import PdfReader
    falso, op, *_ = escenario
    op.con_pdf = True
    avisos: list = []
    res = _correr(tareas.descargar(op), falso, avisos)
    mes = almacen.carpeta_mes(op.carpeta, 2026, 3)
    assert res.completo
    assert len(list((mes / almacen.CONTABILIDAD / "recibidos" / "facturas").glob("*.xml"))) == 53
    assert not list((mes / almacen.CONTABILIDAD / "recibidos").rglob("*.pdf"))  # los PDF van a imprimir
    assert len(list((mes / almacen.IMPRIMIR / "Compras").glob("*.pdf"))) == 53
    assert len(PdfReader(str(mes / almacen.IMPRIMIR / "Consolidado 2026-03.pdf")).pages) == 55
    assert any("55 documento(s), 55 página(s); se dejaron fuera 1 anulado(s)" in a for a in avisos)


def test_solo_pdf_despues_de_completa_reusa_y_baja_lo_que_falta(escenario):
    falso, op, rec, *_ = escenario
    op.emitidos = op.anulados = False
    op.con_pdf = True
    _correr(tareas.descargar(op), falso, [])            # primero la completa (XML y PDF)
    (almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.IMPRIMIR / "Compras").joinpath(
        "2026-03-01 PROVEEDOR FICTICIO Factura 001-001-000000001.pdf").unlink()
    op.con_pdf, op.solo_pdf = False, True
    p2 = PortalFalso(falso.recibidos, {}, [])
    res = _correr(tareas.descargar(op), p2, [])
    compras = almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.IMPRIMIR / "Compras"
    assert res.completo and len(list(compras.glob("*.pdf"))) == 53
    assert res.pdf == 1   # solo se bajó el que faltaba; los otros 52 ya estaban
    assert len(list((almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "recibidos" / "facturas").glob("*.xml"))) == 53


def test_solo_se_reconoce_el_navegador_del_perfil(tmp_path):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from descargasri.navegador import ARCHIVO_PUERTO, Navegador

    class Otro(BaseHTTPRequestHandler):
        def do_GET(self):
            cuerpo = json.dumps({"webSocketDebuggerUrl": "ws://127.0.0.1/devtools/browser/propio"}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Otro)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    p = srv.server_address[1]
    nav = Navegador(tmp_path)
    try:
        assert not nav.disponible()  # sin archivo en el perfil, nada es nuestro
        (tmp_path / ARCHIVO_PUERTO).write_text(f"{p}\n/devtools/browser/otro\n")
        assert not nav.disponible()  # responde otro programa
        (tmp_path / ARCHIVO_PUERTO).write_text(f"{p}\n/devtools/browser/propio\n")
        assert nav.disponible() and nav.puerto == p
    finally:
        srv.shutdown()
        srv.server_close()


def _soap_todo_autorizado(cl, timeout=30.0):
    comp = factura_xml(cl, RUC_EMPRESA, "EMPRESA FICTICIA S.A.", RUC_CLIENTE, "CLIENTE FICTICIO", date(2026, 3, 2))
    return soap.interpretar(respuesta_soap(cl, comp))


def _solo_emitidos(op, hoy=date(2026, 4, 30)):
    op.recibidos = op.anulados = False
    op.hoy = hoy
    return op


def _nuevo(falso):
    return PortalFalso(falso.recibidos, falso.emitidos, falso.anulados)


def test_cambiar_de_solo_pdf_a_xml_baja_los_xml(escenario, monkeypatch):
    falso, op, *_ = escenario
    monkeypatch.setattr(soap, "consultar", _soap_todo_autorizado)
    _solo_emitidos(op).solo_pdf = True
    _correr(tareas.descargar(op), falso, [])
    op.solo_pdf = False
    p = _nuevo(falso)
    res = _correr(tareas.descargar(op), p, [])
    assert p.consultas > 0 and res.xml_servicio == 3
    assert len(list((almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.CONTABILIDAD / "emitidos").rglob("*.xml"))) == 3


def test_cambiar_de_xml_y_pdf_a_solo_pdf_llena_la_carpeta_pdf(escenario):
    falso, op, *_ = escenario
    _solo_emitidos(op).con_pdf = True
    _correr(tareas.descargar(op), falso, [])
    op.con_pdf, op.solo_pdf = False, True
    res = _correr(tareas.descargar(op), _nuevo(falso), [])
    pdf = almacen.carpeta_mes(op.carpeta, 2026, 3) / almacen.IMPRIMIR
    assert res.completo and len(list((pdf / "Ventas").glob("*.pdf"))) == 2
    assert (pdf / "Consolidado 2026-03.pdf").is_file()


def test_repaso_encuentra_emitidos_autorizados_con_atraso(escenario):
    falso, op, *_ = escenario
    _solo_emitidos(op, date(2026, 4, 5))
    _correr(tareas.descargar(op), falso, [])
    tardio = clave(date(2026, 3, 15), "01", RUC_EMPRESA, "001", "002", 999)
    falso.emitidos[("15/03/2026", "1")] = [tardio]
    op.hoy = date(2026, 4, 20)  # pasado el repaso, como pide el recordatorio
    res = _correr(tareas.descargar(op), _nuevo(falso), [])
    assert res.nuevos == 1
    # y ya pasado el repaso, esos días sí quedan guardados como revisados
    p = _nuevo(falso)
    _correr(tareas.descargar(op), p, [])
    assert p.consultas == 0


def test_caida_del_servicio_no_marca_los_dias_y_luego_baja_el_xml(escenario, monkeypatch):
    from urllib.error import URLError
    falso, op, *_ = escenario
    def caido(cl, timeout=30.0):
        raise URLError("caído")
    monkeypatch.setattr(soap, "consultar", caido)
    r1 = _correr(tareas.descargar(_solo_emitidos(op)), falso, [])
    assert r1.pdf == 3 and r1.xml_servicio == 0
    monkeypatch.setattr(soap, "consultar", _soap_todo_autorizado)
    r2 = _correr(tareas.descargar(op), _nuevo(falso), [])
    assert r2.xml_servicio == 3


def test_indice_bloqueado_no_detiene_la_descarga(escenario, monkeypatch):
    falso, op, *_ = escenario
    def bloqueado(reg, a, m):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(almacen, "escribir_indice", bloqueado)
    avisos: list = []
    res = _correr(tareas.descargar(op), falso, avisos)
    assert res.completo and (almacen.carpeta_mes(op.carpeta, 2026, 3) / "registro.json").is_file()
    assert any("No se pudo actualizar el Excel índice de 03/2026" in a for a in avisos)


def test_una_sola_copia_de_la_app(tmp_path):
    from descargasri.__main__ import candado_unico
    primero = candado_unico(tmp_path / "x" / "app.lock")
    assert primero is not None and candado_unico(tmp_path / "x" / "app.lock") is None
    primero.unlock()
    assert candado_unico(tmp_path / "x" / "app.lock") is not None


def test_falla_al_reingresar_cuenta_como_intento(escenario, monkeypatch):
    falso, op, *_ = escenario
    def falla_sesion(o):
        raise tareas.Falla("El portal no respondió a tiempo.")
        yield
    monkeypatch.setattr(tareas, "asegurar_sesion", falla_sesion)
    def paso():
        raise tareas.Falla("sin respuesta")
        yield
    avisos: list = []
    assert _correr(tareas.unidad(op, "Paso", paso), falso, avisos) is None
    assert any("no se pudo completar" in a for a in avisos)


def test_xml_antiguo_con_autorizacion_de_37_digitos_es_valido(tmp_path):
    from descargasri import verificacion
    cl = clave(date(2016, 3, 2), "01", RUC_EMPRESA)
    xml = autorizacion(cl, factura_xml(cl, RUC_EMPRESA, "E", RUC_CLIENTE, "C", date(2016, 3, 2)))
    r = tmp_path / "a.xml"
    r.write_bytes(xml.replace(f"<numeroAutorizacion>{cl}".encode(), b"<numeroAutorizacion>" + b"1" * 37))
    assert verificacion.archivo_valido(r, cl)
    otra = clave(date(2016, 3, 2), "01", RUC_EMPRESA, sec=2)
    assert not verificacion.archivo_valido(r, otra)


def test_consolidado_informa_los_pdf_ilegibles(tmp_path):
    reg = almacen.RegistroMes(almacen.carpeta_mes(tmp_path, 2026, 3))
    for i in range(3):
        cl = clave(date(2026, 3, 2), "01", RUC_EMPRESA, sec=i + 1)
        rel = f"2026/03 Marzo/{almacen.IMPRIMIR}/Ventas/{i}.pdf"
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(ride_pdf(cl, "C") if i else b"%PDF-1.4 roto")
        reg.poner(almacen.Registro(clave=cl, seccion="emitidos", archivos=[rel]))
    ruta, docs, pags, excl, omitidos = almacen.consolidar_pdf(tmp_path, reg, 2026, 3)
    assert ruta is not None and (docs, pags, excl) == (2, 2, 0) and omitidos == ["0.pdf"]


def test_aviso_mes_en_curso(escenario):
    falso, op, *_ = escenario
    op.emitidos = op.anulados = False
    op.hoy = date(2026, 3, 20)
    avisos: list = []
    _correr(tareas.descargar(op), falso, avisos)
    assert any(a.startswith("Mes en curso: lo descargado de 03/2026 llega hasta el 19/03/2026") for a in avisos)
    assert any("desde el 11/04/2026" in a for a in avisos)
