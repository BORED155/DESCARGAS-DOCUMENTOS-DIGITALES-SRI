"""Dónde y cómo se guardan los comprobantes descargados.

    <base>/<RUC> - <RAZÓN SOCIAL>/<AAAA>/<MM Mes>/
        CONTABILIDAD - ATS/
            recibidos/<tipo>/AAAA-MM-DD PROVEEDOR Tipo serie.xml
            emitidos/<tipo>/AAAA-MM-DD CLIENTE Tipo serie.xml  (o .pdf cuando el SRI ya no da el XML)
        PDF - IMPRIMIR/                (si se pidió el PDF: por grupo contable + consolidado)
        registro.json                  (lo descargado en ese mes)
        indice AAAA-MM RAZÓN SOCIAL.xlsx  (resumen para revisar)
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .clave import Clave

SECCIONES = ("recibidos", "emitidos")
MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre"]
CONTABILIDAD = "CONTABILIDAD - ATS"
IMPRIMIR = "PDF - IMPRIMIR"


def nombre_seguro(texto: str, largo: int = 80, puntos_al_final: bool = False) -> str:
    """Texto válido como nombre de archivo en Linux y Windows.

    Windows no admite nombres que terminen en punto; dentro de un nombre más
    largo (puntos_al_final=True) el punto de «S.A.» se conserva."""
    t = unicodedata.normalize("NFC", texto or "").strip()
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", t)
    t = re.sub(r"\s+", " ", t).strip(" " if puntos_al_final else " .")
    return t[:largo].strip() or "SIN NOMBRE"


def carpeta_empresa(base: Path, ruc: str, razon: str) -> Path:
    return Path(base) / nombre_seguro(f"{ruc} - {razon}" if razon else ruc)


def carpeta_mes(base_empresa: Path, anio: int, mes: int) -> Path:
    return Path(base_empresa) / f"{anio:04d}" / f"{mes:02d} {MESES[mes - 1]}"


TIPO_EN_NOMBRE = {
    "01": "Factura", "03": "Liquidación de compra", "04": "Nota de crédito",
    "05": "Nota de débito", "06": "Guía de remisión", "07": "Retención",
}


def carpeta_comprobante(base_empresa: Path, seccion: str, clave: Clave) -> Path:
    f = clave.fecha
    return carpeta_mes(base_empresa, f.year, f.month) / CONTABILIDAD / seccion / clave.carpeta_tipo


def ruta_comprobante(base_empresa: Path, seccion: str, clave: Clave, extension: str) -> Path:
    """Nombre antiguo (versiones anteriores): la clave de acceso."""
    return carpeta_comprobante(base_empresa, seccion, clave) / f"{clave.texto}{extension}"


def nombre_archivo(clave: Clave, contraparte: str, extension: str) -> str:
    """«AAAA-MM-DD PROVEEDOR Tipo 001-001-000000123.xml» (en emitidos, el cliente o retenido)."""
    tipo = TIPO_EN_NOMBRE.get(clave.tipo, clave.nombre_tipo)
    quien = nombre_seguro(contraparte or "SIN NOMBRE", 70, puntos_al_final=True)
    return f"{clave.fecha:%Y-%m-%d} {quien} {tipo} {clave.serie}{extension}"


# Carpeta «PDF - IMPRIMIR» (opciones con PDF): grupos contables, en el orden del consolidado.
#   (sección, código de tipo en la clave) -> nombre de la carpeta
GRUPOS_PDF: list[tuple[tuple[str, str], str]] = [
    (("recibidos", "01"), "Compras"),
    (("recibidos", "04"), "Notas de crédito compras"),
    (("recibidos", "05"), "Notas de débito compras"),
    (("emitidos", "07"), "Retenciones compras"),
    (("emitidos", "03"), "Liquidaciones de compra"),
    (("emitidos", "01"), "Ventas"),
    (("emitidos", "04"), "Notas de crédito ventas"),
    (("emitidos", "05"), "Notas de débito ventas"),
    (("recibidos", "07"), "Retenciones ventas"),
    (("recibidos", "03"), "Liquidaciones recibidas"),
    (("emitidos", "06"), "Guías de remisión"),
]
_GRUPO = dict(GRUPOS_PDF)
ORDEN_GRUPOS = [g for _, g in GRUPOS_PDF]


def grupo_pdf(seccion: str, clave: Clave) -> str:
    return _GRUPO.get((seccion, clave.tipo), f"Otros {seccion}")


def carpeta_pdf(base_empresa: Path, clave: Clave) -> Path:
    f = clave.fecha
    return carpeta_mes(base_empresa, f.year, f.month) / IMPRIMIR


def ruta_pdf_agrupada(base_empresa: Path, seccion: str, clave: Clave, contraparte: str) -> Path:
    return carpeta_pdf(base_empresa, clave) / grupo_pdf(seccion, clave) / nombre_archivo(clave, contraparte, ".pdf")


def consolidar_pdf(base_empresa: Path, reg: "RegistroMes", anio: int, mes: int
                  ) -> tuple[Path | None, int, int, int, list[str]]:
    """Une los PDF del mes en un solo archivo con marcadores.

    Orden: grupo contable, fecha, serie. Los anulados no entran.
    Devuelve (ruta, documentos unidos, páginas, anulados excluidos, PDF ilegibles omitidos)."""
    from pypdf import PdfReader, PdfWriter

    from .clave import leer_clave

    carpeta = carpeta_mes(base_empresa, anio, mes) / IMPRIMIR
    filas = []
    excluidos = 0
    for r in reg.datos.values():
        c = leer_clave(r.clave)
        if not c:
            continue
        # el de «PDF - IMPRIMIR» va primero (en emitidos antiguos puede haber otro en CONTABILIDAD)
        pdfs = sorted((Path(base_empresa) / a for a in r.archivos if a.lower().endswith(".pdf")),
                      key=lambda p: IMPRIMIR not in p.parts)
        pdfs = [p for p in pdfs if p.is_file()]
        if not pdfs:
            continue
        if r.anulado:
            excluidos += 1
            continue
        g = grupo_pdf(r.seccion, c)
        orden = ORDEN_GRUPOS.index(g) if g in ORDEN_GRUPOS else len(ORDEN_GRUPOS)
        filas.append((orden, g, c.fecha, c.serie, r, pdfs[0]))
    if not filas:
        return None, 0, 0, excluidos, []
    filas.sort(key=lambda x: (x[0], x[2], x[3]))
    w = PdfWriter()
    padres: dict[str, object] = {}
    unidos = 0
    omitidos: list[str] = []
    for _o, g, fecha, serie, r, ruta in filas:
        pagina = len(w.pages)
        try:
            w.append(PdfReader(str(ruta)))
        except Exception:
            omitidos.append(ruta.name)
            continue
        unidos += 1
        if g not in padres:
            padres[g] = w.add_outline_item(g, pagina)
        quien = r.razon_contraparte or ""
        w.add_outline_item(f"{fecha:%d/%m/%Y} {quien} {serie}".strip(), pagina, parent=padres[g])
    if not unidos:
        return None, 0, 0, excluidos, omitidos
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"Consolidado {anio:04d}-{mes:02d}.pdf"
    tmp = destino.with_name(destino.name + ".parcial")
    with open(tmp, "wb") as f:
        w.write(f)
    tmp.replace(destino)
    return destino, unidos, len(w.pages), excluidos, omitidos


def ruta_legible(base_empresa: Path, seccion: str, clave: Clave, contraparte: str, extension: str) -> Path:
    return carpeta_comprobante(base_empresa, seccion, clave) / nombre_archivo(clave, contraparte, extension)


@dataclass
class Registro:
    clave: str
    seccion: str
    tipo: str = ""
    serie: str = ""
    ruc_contraparte: str = ""
    razon_contraparte: str = ""
    fecha_emision: str = ""
    fecha_autorizacion: str = ""
    sin_impuestos: str = ""
    iva: str = ""
    total: str = ""
    archivos: list[str] = field(default_factory=list)
    origen: str = ""
    estado: str = ""
    anulado: bool = False


class RegistroMes:
    """registro.json de un mes: clave → Registro; se fusiona entre ejecuciones."""

    def __init__(self, carpeta: Path):
        self.carpeta = Path(carpeta)
        self.base = self.carpeta.parent.parent  # carpeta de la empresa: <empresa>/<AAAA>/<MM Mes>
        self.ruta = self.carpeta / "registro.json"
        self.datos: dict[str, Registro] = {}
        self.anulados: dict[str, dict] = {}
        self.comprobacion: dict[str, dict] = {}
        # días de emitidos ya consultados y completos: "tipo|aaaa-mm-dd" -> cantidad en el SRI
        self.dias_verificados: dict[str, int] = {}
        self.diferencias: list[dict] = []  # de la última revisión
        if self.ruta.is_file():
            try:
                crudo = json.loads(self.ruta.read_text(encoding="utf-8"))
                for k, v in crudo.get("comprobantes", {}).items():
                    self.datos[k] = Registro(**{c: v[c] for c in Registro.__dataclass_fields__ if c in v})
                self.anulados = crudo.get("anulados", {})
                self.comprobacion = crudo.get("comprobacion", {})
                self.dias_verificados = crudo.get("dias_verificados", {})
                self.diferencias = crudo.get("diferencias", [])
            except (ValueError, TypeError, KeyError):
                pass

    def poner(self, r: Registro) -> None:
        previo = self.datos.get(r.clave)
        if previo:
            # conservar archivos ya bajados (que sigan existiendo) y la marca de anulado
            base = self.base
            viejos = [x for x in previo.archivos if (base / x).is_file() or not base.is_dir()]
            r.archivos = sorted(set(viejos) | set(r.archivos))
            r.anulado = r.anulado or previo.anulado
        r.anulado = r.anulado or r.clave in self.anulados
        self.datos[r.clave] = r

    def poner_anulado(self, clave: str, info: dict) -> None:
        self.anulados[clave] = info
        if clave in self.datos:
            self.datos[clave].anulado = True

    def archivos_presentes(self, base_empresa: Path, reg: Registro) -> bool:
        return any((Path(base_empresa) / a).is_file() for a in reg.archivos)

    def inventario(self, base_empresa: Path) -> dict[tuple[str, str], int]:
        """(sección, tipo) -> comprobantes del mes cuyo archivo sigue en la carpeta."""
        out: dict[tuple[str, str], int] = {}
        for r in self.datos.values():
            if self.archivos_presentes(base_empresa, r):
                k = (r.seccion, r.tipo)
                out[k] = out.get(k, 0) + 1
        return out

    def guardar(self) -> None:
        self.carpeta.mkdir(parents=True, exist_ok=True)
        crudo = {
            "comprobantes": {k: asdict(v) for k, v in sorted(self.datos.items())},
            "anulados": dict(sorted(self.anulados.items())),
            "comprobacion": self.comprobacion,
            "dias_verificados": dict(sorted(self.dias_verificados.items())),
            "diferencias": self.diferencias,
        }
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(crudo, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.ruta)


def guardar_archivo(ruta: Path, contenido: bytes) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".parcial")
    tmp.write_bytes(contenido)
    tmp.replace(ruta)


def _numero(texto: str):
    t = (texto or "").strip().replace(" ", "")
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return texto


def _cero_vacio(n):
    """0 o ausente → celda vacía, para que el Excel se lea fácil."""
    return round(n, 2) if n else None


def _desglose_de(reg: "RegistroMes", r: Registro) -> dict | None:
    """Desglose leído del XML ya guardado (None si solo hay PDF o el XML no se lee)."""
    from . import xmlinfo

    base = reg.base
    for a in r.archivos:
        ruta = base / a
        if ruta.suffix.lower() == ".xml" and ruta.is_file():
            try:
                return xmlinfo.desglose(ruta.read_bytes())
            except Exception:
                return None
    return None


def escribir_indice(reg: RegistroMes, anio: int, mes: int) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    negrita = Font(bold=True)
    fondo = PatternFill("solid", fgColor="DDEBF7")
    rojo = PatternFill("solid", fgColor="F8D7DA")

    def hoja(titulo: str, cabecera: list[str], filas: list[list], anulado_col: int | None = None,
             totales: bool = False):
        ws = wb.create_sheet(titulo)
        ws.append(cabecera)
        for c in ws[1]:
            c.font = negrita
            c.fill = fondo
        for f in filas:
            ws.append(f)
            for c in ws[ws.max_row]:
                if isinstance(c.value, float):
                    c.number_format = "#,##0.00"
            if anulado_col is not None and f[anulado_col] == "Sí":
                for c in ws[ws.max_row]:
                    c.fill = rojo
        for i, _ in enumerate(cabecera, 1):
            largo = max((len(str(c.value or "")) for c in ws[get_column_letter(i)]), default=8)
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, largo + 2), 60)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        if totales and filas:
            # un total por tipo (en Ventas no se mezclan facturas con notas de crédito); sin anulados
            validas = [f for f in filas if anulado_col is None or f[anulado_col] != "Sí"]
            grupos = sorted({f[0] for f in validas}) if titulo in ("Compras", "Ventas") else [None]
            ws.append([])
            for g in grupos:
                gf = [f for f in validas if g is None or f[0] == g]
                fila = [round(sum(f[i] for f in gf if isinstance(f[i], (int, float))), 2)
                        if any(isinstance(f[i], (int, float)) for f in filas) else None
                        for i in range(len(cabecera))]
                fila[0] = f"TOTAL {g}" if g else "TOTAL"
                ws.append(fila)
                for c in ws[ws.max_row]:
                    c.font = negrita
                    if isinstance(c.value, float):
                        c.number_format = "#,##0.00"

    desg = {k: _desglose_de(reg, r) for k, r in reg.datos.items()}
    fijas = ("15%", "8%", "5%", "0%")  # siempre visibles; otras tarifas solo si aparecen
    orden = ("15%", "14%", "13%", "12%", "8%", "5%", "0%", "No objeto", "Exento")

    def tarifas(clave_dict: str, regs: list) -> list[str]:
        vistas = {t for r in regs if desg[r.clave] for t in desg[r.clave][clave_dict]}
        return [t for t in orden if t in fijas or t in vistas] + sorted(vistas - set(orden))

    for seccion, titulo, quien in (("recibidos", "Compras", "emisor"), ("emitidos", "Ventas", "receptor")):
        # las retenciones recibidas van solo en «Retenciones ventas», no en Compras
        regs = sorted((x for x in reg.datos.values() if x.seccion == seccion
                       and not (seccion == "recibidos" and "retenci" in x.tipo.lower())),
                      key=lambda x: (x.tipo, x.fecha_emision[6:10] + x.fecha_emision[3:5] + x.fecha_emision[:2], x.serie))
        t_base = tarifas("bases", regs)
        t_iva = [t for t in tarifas("iva", regs) if t not in ("0%", "No objeto", "Exento")]
        extras = [(k, n) for k, n in (("ice", "ICE"), ("irbpnr", "IRBPNR"), ("propina", "Propina"))
                  if any(desg[r.clave] and desg[r.clave][k] for r in regs)]
        hay_ret = any(desg[r.clave] and desg[r.clave]["retenciones"] for r in regs)
        cab = (["Tipo", "Serie", "Fecha emisión", f"RUC {quien}" if seccion == "recibidos" else "Identificación receptor",
                f"Razón social {quien}", "Doc. afectado", "Fecha doc. afectado"]
               + [f"Subtotal {t}" for t in t_base] + ["Subtotal sin impuestos", "Descuento"]
               + [f"IVA {t}" for t in t_iva] + ["IVA total"] + [n for _, n in extras] + ["Total"]
               + (["Ret. renta", "Ret. IVA"] if hay_ret else [])
               + ["Clave de acceso", "Origen", "Archivo", "Estado", "Anulado"])
        filas = []
        for r in regs:
            d = desg[r.clave]
            iva = sum(d["iva"].values()) if d and d["iva"] else _numero(r.iva)
            ret = d["retenciones"] if d else []
            filas.append(
                [r.tipo, r.serie, r.fecha_emision, r.ruc_contraparte, r.razon_contraparte,
                 d["doc_afectado"] if d else "", d["fecha_doc_afectado"] if d else ""]
                + [_cero_vacio(d["bases"].get(t)) if d else None for t in t_base]
                + [_numero(r.sin_impuestos), _cero_vacio(d["descuento"]) if d else None]
                + [_cero_vacio(d["iva"].get(t)) if d else None for t in t_iva]
                + [iva] + [_cero_vacio(d[k]) if d else None for k, _ in extras] + [_numero(r.total)]
                + ([_cero_vacio(sum(x["valor"] for x in ret if x["impuesto"] == "Renta")),
                    _cero_vacio(sum(x["valor"] for x in ret if x["impuesto"] == "IVA"))] if hay_ret else [])
                + [r.clave, r.origen, ", ".join(r.archivos), r.estado, "Sí" if r.anulado else ""])
        hoja(titulo, cab, filas, anulado_col=len(cab) - 1, totales=True)

    # Retenciones: una fila por documento afectado, con renta e IVA lado a lado.
    # recibidas = nos retuvieron (ventas); emitidas = retuvimos (compras)
    for seccion, titulo, quien in (("recibidos", "Retenciones ventas", "Agente de retención"),
                                   ("emitidos", "Retenciones compras", "Proveedor retenido")):
        filas = []
        for r in sorted((x for x in reg.datos.values() if x.seccion == seccion and desg[x.clave]
                         and desg[x.clave]["retenciones"]),
                        key=lambda x: (x.fecha_emision[6:10] + x.fecha_emision[3:5] + x.fecha_emision[:2], x.serie)):
            por_doc: dict[str, list[dict]] = {}
            for x in desg[r.clave]["retenciones"]:
                por_doc.setdefault(x["doc"], []).append(x)
            for doc, lineas in por_doc.items():
                def parte(imp: str):
                    ls = [x for x in lineas if x["impuesto"] == imp]
                    if not ls:
                        return [None, "", "", None]
                    return [round(sum(x["base"] for x in ls), 2),
                            " / ".join(f"{x['porcentaje']:g}%" for x in ls),
                            " / ".join(x["codigo"] for x in ls), round(sum(x["valor"] for x in ls), 2)]
                otros = [x for x in lineas if x["impuesto"] not in ("Renta", "IVA")]
                renta, iva = parte("Renta"), parte("IVA")
                filas.append([r.serie, r.fecha_emision, desg[r.clave].get("periodo_fiscal", ""),
                              r.ruc_contraparte, r.razon_contraparte, lineas[0]["tipo_doc"], doc,
                              lineas[0]["fecha_doc"], lineas[0]["sub_doc"], lineas[0]["iva_doc"],
                              lineas[0]["total_doc"], *renta, *iva,
                              _cero_vacio(round(sum(x["valor"] for x in otros), 2)),
                              round(sum(x["valor"] for x in lineas), 2), r.clave, "Sí" if r.anulado else ""])
        hoja(titulo, ["Serie retención", "Fecha emisión", "Periodo fiscal", "RUC", quien, "Tipo doc. afectado",
                      "Doc. afectado", "Fecha doc. afectado", "Subtotal doc.", "IVA doc.", "Total doc.",
                      "Base renta", "% renta", "Cód. renta", "Valor ret. renta",
                      "Base IVA", "% IVA", "Cód. IVA", "Valor ret. IVA", "Otras ret. (ISD)",
                      "Total retenido", "Clave de acceso", "Anulado"], filas, anulado_col=22, totales=True)

    hoja("Anulados", ["Lado", "Identificación", "Razón social", "Tipo", "Serie", "Clave de acceso"],
         [[v.get("lado", ""), v.get("identificacion", ""), v.get("razon", ""), v.get("tipo", ""),
           v.get("serie", ""), k] for k, v in reg.anulados.items()])

    comp = wb.create_sheet("Comprobación")
    comp.append(["Sección", "Tipo", "Según el SRI", "Leídos", "En la carpeta", "Pasos sin consultar", "Estado"])
    for c in comp[1]:
        c.font = negrita
        c.fill = fondo
    verde = PatternFill("solid", fgColor="D4EDDA")
    for k, v in reg.comprobacion.items():
        if "|" not in k:
            continue
        sec, tipo = k.split("|", 1)
        comp.append([sec.capitalize(), tipo, v.get("sri", 0), v.get("leidos", 0), v.get("guardados", 0),
                     ", ".join(v.get("fallidos", [])), "Completo" if v.get("completo") else "INCOMPLETO"])
        for c in comp[comp.max_row]:
            c.fill = verde if v.get("completo") else rojo
    for col, ancho in zip("ABCDEFG", (12, 28, 14, 10, 14, 24, 12)):
        comp.column_dimensions[col].width = ancho

    hoja("Diferencias", ["Fuente", "Sección", "Tipo", "Serie", "Fecha emisión", "Proveedor / cliente",
                         "Problema", "Clave de acceso"],
         [[d.get("fuente", ""), d.get("seccion", "").capitalize(), d.get("tipo", ""), d.get("serie", ""),
           d.get("fecha", ""), d.get("contraparte", ""), d.get("problema", ""), d.get("clave", "")]
          for d in reg.diferencias] or [["", "", "", "", "", "", "Sin diferencias: todo coincide", ""]])

    empresa = reg.base.name  # la carpeta de la empresa: «RUC - RAZÓN SOCIAL»
    resumen = wb.create_sheet("Resumen", 0)
    resumen.append(["Empresa", empresa])
    resumen.append(["Periodo", f"{anio:04d}-{mes:02d}"])
    resumen["A1"].font = resumen["B1"].font = negrita
    resumen.append([])
    resumen.append(["Sección", "Tipo", "Cantidad", "Total"])
    for c in resumen[4]:
        c.font = negrita
        c.fill = fondo
    grupos: dict[tuple[str, str], list[float]] = {}
    for r in reg.datos.values():
        if r.anulado:
            continue
        g = grupos.setdefault((r.seccion, r.tipo), [0, 0.0])
        g[0] += 1
        n = _numero(r.total)
        g[1] += n if isinstance(n, float) else 0.0
    for (s, t), (n, tot) in sorted(grupos.items()):
        if "retenci" in t.lower():
            hoja_r = "Retenciones ventas" if s == "recibidos" else "Retenciones compras"
        else:
            hoja_r = "Compras" if s == "recibidos" else "Ventas"
        resumen.append([hoja_r, t, n, round(tot, 2)])
    resumen.append([])
    resumen.append(["Anulados (no sumados)", "", len(reg.anulados)])
    revisado = (reg.comprobacion.get("_revisado") or {}).get("fecha", "")
    if revisado:
        resumen.append(["Última revisión con el SRI", revisado])
    for col, ancho in zip("ABCD", (22, 30, 10, 14)):
        resumen.column_dimensions[col].width = ancho

    for ws in wb.worksheets:  # al imprimir cualquier hoja sale de qué empresa es
        ws.oddHeader.center.text = f"{empresa} · {anio:04d}-{mes:02d}"
    reg.carpeta.mkdir(parents=True, exist_ok=True)
    razon = empresa.split(" - ", 1)[-1]  # el RUC ya está en el nombre de la carpeta
    ruta = reg.carpeta / f"indice {anio:04d}-{mes:02d} {razon}.xlsx"
    (reg.carpeta / f"indice {anio:04d}-{mes:02d}.xlsx").unlink(missing_ok=True)  # nombre de versiones anteriores
    wb.save(ruta)
    return ruta
