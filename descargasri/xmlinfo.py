"""Lectura mínima de un XML <autorizacion> para completar el índice."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass


@dataclass
class Info:
    estado: str = ""
    clave: str = ""
    clave_acceso: str = ""  # la del comprobante; en los antiguos difiere de numeroAutorizacion
    fecha_autorizacion: str = ""
    tipo_doc: str = ""
    serie: str = ""
    fecha_emision: str = ""
    ruc_emisor: str = ""
    razon_emisor: str = ""
    id_receptor: str = ""
    razon_receptor: str = ""
    sin_impuestos: str = ""
    total: str = ""


# raíz del comprobante → (nodo info, id receptor, razón receptor, sin impuestos, total)
_CAMPOS = {
    "factura": ("infoFactura", "identificacionComprador", "razonSocialComprador", "totalSinImpuestos", "importeTotal"),
    "notaCredito": ("infoNotaCredito", "identificacionComprador", "razonSocialComprador", "totalSinImpuestos", "valorModificacion"),
    "notaDebito": ("infoNotaDebito", "identificacionComprador", "razonSocialComprador", "totalSinImpuestos", "valorTotal"),
    "liquidacionCompra": ("infoLiquidacionCompra", "identificacionProveedor", "razonSocialProveedor", "totalSinImpuestos", "importeTotal"),
    "comprobanteRetencion": ("infoCompRetencion", "identificacionSujetoRetenido", "razonSocialSujetoRetenido", "", ""),
    "guiaRemision": ("infoGuiaRemision", "", "", "", ""),
}


def es_autorizacion(contenido: bytes) -> bool:
    """True si el contenido es un XML con <autorizacion> (y no una página HTML del portal)."""
    cabeza = contenido[:4000].lstrip()
    if not cabeza.startswith(b"<"):
        return False
    bajo = cabeza.lower()
    if b"<html" in bajo or b"<!doctype html" in bajo:
        return False
    return b"<autorizacion" in bajo


def leer(contenido: bytes) -> Info:
    info = Info()
    raiz = ET.fromstring(contenido)
    if raiz.tag.rsplit("}", 1)[-1] != "autorizacion":
        raiz = next((n for n in raiz.iter() if n.tag.rsplit("}", 1)[-1] == "autorizacion"), raiz)
    info.estado = (raiz.findtext("estado") or "").strip()
    info.clave = (raiz.findtext("numeroAutorizacion") or "").strip()
    info.fecha_autorizacion = (raiz.findtext("fechaAutorizacion") or "").strip()
    texto = raiz.findtext("comprobante") or ""
    if not texto.strip():
        return info
    comp = ET.fromstring(texto.strip().encode("utf-8"))
    info.tipo_doc = comp.tag
    it = comp.find("infoTributaria")
    if it is not None:
        info.clave_acceso = it.findtext("claveAcceso") or ""
        info.clave = info.clave or info.clave_acceso
        info.ruc_emisor = it.findtext("ruc") or ""
        info.razon_emisor = it.findtext("razonSocial") or ""
        info.serie = f"{it.findtext('estab') or ''}-{it.findtext('ptoEmi') or ''}-{it.findtext('secuencial') or ''}"
    campos = _CAMPOS.get(comp.tag)
    if campos:
        nodo = comp.find(campos[0])
        if nodo is not None:
            info.fecha_emision = nodo.findtext("fechaEmision") or ""
            if campos[1]:
                info.id_receptor = nodo.findtext(campos[1]) or ""
                info.razon_receptor = nodo.findtext(campos[2]) or ""
            if campos[3]:
                info.sin_impuestos = nodo.findtext(campos[3]) or ""
            if campos[4]:
                info.total = nodo.findtext(campos[4]) or ""
    return info


# --- RIDE (PDF) ------------------------------------------------------------------
# El texto del RIDE del SRI trae primero las etiquetas y luego los valores:
#   Razón Social / Nombres y Apellidos:
#   Identificación
#   Fecha Guía
#   CLIENTE S.A.
#   1790000000001
#   02/03/2026

_ETIQUETAS_RIDE = re.compile(
    r"^(identificaci[oó]n|fecha|gu[ií]a|fecha gu[ií]a|fecha emisi[oó]n|fecha de emisi[oó]n|"
    r"ejercicio fiscal|placa|direcci[oó]n|r\.?u\.?c\.?|tel[eé]fono|email)\b.*$", re.IGNORECASE)


def leer_ride(contenido: bytes) -> Info:
    """Datos básicos del receptor desde el PDF (RIDE) que entrega el portal."""
    from io import BytesIO

    from pypdf import PdfReader

    info = Info()
    texto = "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(contenido)).pages)
    lineas = [l.strip() for l in texto.splitlines() if l.strip()]
    for i, l in enumerate(lineas):
        if l.lower().startswith("razón social / nombres y apellidos") or \
                l.lower().startswith("razon social / nombres y apellidos"):
            resto = l.split(":", 1)[1].strip() if ":" in l else ""
            candidatos = ([resto] if resto else []) + lineas[i + 1:i + 8]
            for c in candidatos:
                if _ETIQUETAS_RIDE.match(c) or c.endswith(":"):
                    continue
                if re.fullmatch(r"[\d/\-\s.]+", c):
                    continue
                info.razon_receptor = c
                j = lineas.index(c, i) if c in lineas[i:] else i
                for d in lineas[j + 1:j + 3]:
                    if re.fullmatch(r"\d{10,13}|[A-Z0-9]{5,20}", d):
                        info.id_receptor = d
                        break
                break
            break
    m = re.search(r"([\d.,]+)\s*VALOR TOTAL\b", texto)
    if m:
        info.total = m.group(1)
    return info


# --- desglose de valores para el Excel ----------------------------------------------

# codigoPorcentaje del IVA (tabla 17 de la ficha técnica del SRI)
TARIFAS_IVA = {"0": "0%", "2": "12%", "3": "14%", "4": "15%", "5": "5%", "6": "No objeto",
               "7": "Exento", "8": "8%", "10": "13%"}
IMPUESTO_RET = {"1": "Renta", "2": "IVA", "6": "ISD"}
TIPO_DOC_SRI = {"01": "Factura", "03": "Liquidación de compra", "04": "Nota de crédito",
                "05": "Nota de débito", "12": "Doc. inst. financieras"}


def _f(texto) -> float:
    try:
        return float((texto or "0").strip())
    except ValueError:
        return 0.0


def _num_doc(texto: str) -> str:
    """«001001000000123» → «001-001-000000123» (el SRI lo da con o sin guiones)."""
    t = (texto or "").strip()
    return f"{t[:3]}-{t[3:6]}-{t[6:]}" if len(t) == 15 and t.isdigit() else t


def _suma_impuestos(nodos, codigo_tag: str, valor_tag: str, d: dict) -> None:
    for n in nodos:
        cod, pct = n.findtext(codigo_tag) or "", n.findtext("codigoPorcentaje") or ""
        if cod == "2":
            tarifa = TARIFAS_IVA.get(pct, f"cód. {pct}")
            d["bases"][tarifa] = d["bases"].get(tarifa, 0.0) + _f(n.findtext("baseImponible"))
            d["iva"][tarifa] = d["iva"].get(tarifa, 0.0) + _f(n.findtext(valor_tag))
        elif cod == "3":
            d["ice"] += _f(n.findtext(valor_tag))
        elif cod == "5":
            d["irbpnr"] += _f(n.findtext(valor_tag))


def desglose(contenido: bytes) -> dict | None:
    """Subtotales e IVA por tarifa, documento afectado y retenciones de un XML <autorizacion>.

    retenciones: una fila por línea retenida, con el documento de sustento al que afecta."""
    raiz = ET.fromstring(contenido)
    if raiz.tag.rsplit("}", 1)[-1] != "autorizacion":
        raiz = next((n for n in raiz.iter() if n.tag.rsplit("}", 1)[-1] == "autorizacion"), raiz)
    texto = (raiz.findtext("comprobante") or "").strip()
    if not texto:
        return None
    comp = ET.fromstring(texto.encode("utf-8"))
    d = {"bases": {}, "iva": {}, "ice": 0.0, "irbpnr": 0.0, "descuento": 0.0, "propina": 0.0,
         "doc_afectado": "", "fecha_doc_afectado": "", "motivo": "", "retenciones": []}
    campos = _CAMPOS.get(comp.tag)
    info = comp.find(campos[0]) if campos else None
    if info is None:
        return d
    if comp.tag in ("factura", "liquidacionCompra", "notaCredito"):
        _suma_impuestos(info.findall("totalConImpuestos/totalImpuesto"), "codigo", "valor", d)
        d["descuento"] = _f(info.findtext("totalDescuento"))
        d["propina"] = _f(info.findtext("propina"))
    elif comp.tag == "notaDebito":
        _suma_impuestos(info.findall("impuestos/impuesto"), "codigo", "valor", d)
    if comp.tag in ("notaCredito", "notaDebito"):
        d["doc_afectado"] = _num_doc(info.findtext("numDocModificado") or "")
        d["fecha_doc_afectado"] = info.findtext("fechaEmisionDocSustento") or ""
        d["motivo"] = (info.findtext("motivo") or "") if comp.tag == "notaCredito" else \
            "; ".join(m.findtext("razon") or "" for m in comp.findall("motivos/motivo"))
    if comp.tag == "comprobanteRetencion":
        d["periodo_fiscal"] = info.findtext("periodoFiscal") or ""
        # versión 1.0: impuestos/impuesto, cada línea trae su documento de sustento
        for n in comp.findall("impuestos/impuesto"):
            d["retenciones"].append({
                "doc": _num_doc(n.findtext("numDocSustento") or ""),
                "tipo_doc": TIPO_DOC_SRI.get(n.findtext("codDocSustento") or "", n.findtext("codDocSustento") or ""),
                "fecha_doc": n.findtext("fechaEmisionDocSustento") or "",
                "impuesto": IMPUESTO_RET.get(n.findtext("codigo") or "", n.findtext("codigo") or ""),
                "codigo": n.findtext("codigoRetencion") or "",
                "base": _f(n.findtext("baseImponible")), "porcentaje": _f(n.findtext("porcentajeRetener")),
                "valor": _f(n.findtext("valorRetenido")), "sub_doc": None, "iva_doc": None, "total_doc": None})
        # versión 2.0: docsSustento/docSustento con sus retenciones y los valores de la factura
        for s in comp.findall("docsSustento/docSustento"):
            iva_doc = sum(_f(i.findtext("valorImpuesto")) for i in s.findall("impuestosDocSustento/impuestoDocSustento")
                          if (i.findtext("codImpuestoDocSustento") or "") == "2")
            comunes = {"doc": _num_doc(s.findtext("numDocSustento") or ""),
                       "tipo_doc": TIPO_DOC_SRI.get(s.findtext("codDocSustento") or "", s.findtext("codDocSustento") or ""),
                       "fecha_doc": s.findtext("fechaEmisionDocSustento") or "",
                       "sub_doc": _f(s.findtext("totalSinImpuestos")), "iva_doc": iva_doc,
                       "total_doc": _f(s.findtext("importeTotal"))}
            for n in s.findall("retenciones/retencion"):
                d["retenciones"].append({**comunes,
                    "impuesto": IMPUESTO_RET.get(n.findtext("codigo") or "", n.findtext("codigo") or ""),
                    "codigo": n.findtext("codigoRetencion") or "",
                    "base": _f(n.findtext("baseImponible")), "porcentaje": _f(n.findtext("porcentajeRetener")),
                    "valor": _f(n.findtext("valorRetenido"))})
        d["doc_afectado"] = ", ".join(dict.fromkeys(r["doc"] for r in d["retenciones"] if r["doc"]))
    return d
