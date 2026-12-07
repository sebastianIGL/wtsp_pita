"""Escritor mínimo de libros de Excel (.xlsx), sin librerías: texto, números y FÓRMULAS (con su valor ya calculado, para que se vean también en visores que no recalculan; Excel las recalcula al abrir),
estilos (negrita, colores, bordes, formatos), celdas combinadas, validación de datos y protección de la hoja (las celdas «desbloqueadas» se pueden editar).

Uso: ``libro = Libro(); h = libro.hoja("Nombre"); h.texto(1, 1, "Hola", libro.estilo(negrita=True)); h.formula(2, 1, "A1*2", 4); datos = libro.bytes()``. Filas y columnas desde 1.
"""
import io
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_FORMATOS_INCORPORADOS = {"General": 0, "0": 1, "0.00": 2, "#,##0": 3, "#,##0.00": 4, "0%": 9, "0.00%": 10}


def letra(col: int) -> str:
    s = ""
    while col:
        col, r = divmod(col - 1, 26)
        s = chr(65 + r) + s
    return s


def ref(fila: int, col: int) -> str:
    return f"{letra(col)}{fila}"


def _texto_xml(v: Any) -> str:
    """Sin caracteres de control (un .xlsx con uno no abre) y con lo que XML exige escapado."""
    return _xml("".join(ch for ch in str(v) if ch in "\t\n\r" or ord(ch) >= 32), {'"': "&quot;"})


def _num(v: float) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() and abs(f) < 1e15 else repr(f)


class Hoja:
    def __init__(self, nombre: str):
        self.nombre = nombre[:31]
        self.celdas: Dict[Tuple[int, int], Tuple[str, Any, Optional[Any], int]] = {}
        self.anchos: Dict[int, float] = {}
        self.alturas: Dict[int, float] = {}
        self.combinadas: List[str] = []
        self.validaciones: List[Tuple[str, str, str, str, str]] = []     # (rango, tipo, operador, mínimo, mensaje)
        self.congelar: Optional[str] = None
        self.protegida = False
        self.horizontal = False

    def texto(self, fila: int, col: int, valor: Any, estilo: int = 0) -> None:
        self.celdas[(fila, col)] = ("t", valor, None, estilo)

    def numero(self, fila: int, col: int, valor: float, estilo: int = 0) -> None:
        self.celdas[(fila, col)] = ("n", valor, None, estilo)

    def formula(self, fila: int, col: int, formula: str, valor: Optional[float], estilo: int = 0) -> None:
        """``formula`` sin el «=»; ``valor`` es lo que da (se guarda para los visores que no calculan)."""
        self.celdas[(fila, col)] = ("f", valor, formula, estilo)

    def vacia(self, fila: int, col: int, estilo: int = 0) -> None:
        self.celdas[(fila, col)] = ("v", None, None, estilo)

    def xml(self) -> str:
        filas: Dict[int, List[Tuple[int, Tuple[str, Any, Optional[Any], int]]]] = {}
        for (f, c), celda in self.celdas.items():
            filas.setdefault(f, []).append((c, celda))
        cuerpo = []
        for f in sorted(set(filas) | set(self.alturas)):
            alto = f' ht="{self.alturas[f]}" customHeight="1"' if f in self.alturas else ""
            celdas = []
            for c, (tipo, valor, formula, estilo) in sorted(filas.get(f, []), key=lambda x: x[0]):
                s = f' s="{estilo}"' if estilo else ""
                r = ref(f, c)
                if tipo == "t" and valor not in (None, ""):
                    celdas.append(f'<c r="{r}" t="inlineStr"{s}><is><t xml:space="preserve">{_texto_xml(valor)}</t></is></c>')
                elif tipo == "n" and valor is not None:
                    celdas.append(f'<c r="{r}"{s}><v>{_num(valor)}</v></c>')
                elif tipo == "f":
                    celdas.append(f'<c r="{r}"{s}><f>{_texto_xml(formula)}</f>{"" if valor is None else f"<v>{_num(valor)}</v>"}</c>')
                else:
                    celdas.append(f'<c r="{r}"{s}/>')
            cuerpo.append(f'<row r="{f}"{alto}>{"".join(celdas)}</row>')
        maxf = max((f for f, _ in self.celdas), default=1)
        maxc = max((c for _, c in self.celdas), default=1)
        columnas = "".join(f'<col min="{c}" max="{c}" width="{a}" customWidth="1"/>' for c, a in sorted(self.anchos.items()))
        vista = '<sheetViews><sheetView workbookViewId="0" showGridLines="0"' + (">" if not self.congelar else f'><pane ySplit="{int("".join(ch for ch in self.congelar if ch.isdigit())) - 1}" topLeftCell="{self.congelar}" activePane="bottomLeft" state="frozen"/>') + "</sheetView></sheetViews>"
        partes = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{_NS}">',
                  '<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>', f'<dimension ref="A1:{ref(maxf, maxc)}"/>', vista, '<sheetFormatPr defaultRowHeight="15"/>',
                  f"<cols>{columnas}</cols>" if columnas else "", f'<sheetData>{"".join(cuerpo)}</sheetData>']
        if self.protegida:
            partes.append('<sheetProtection sheet="1" objects="1" scenarios="1" formatColumns="0" formatRows="0"/>')
        if self.combinadas:
            partes.append(f'<mergeCells count="{len(self.combinadas)}">{"".join(f"<mergeCell ref=\"{m}\"/>" for m in self.combinadas)}</mergeCells>')
        if self.validaciones:
            partes.append(f'<dataValidations count="{len(self.validaciones)}">' + "".join(
                f'<dataValidation type="{tipo}" operator="{op}" allowBlank="1" showErrorMessage="1" errorTitle="Dato no válido" error="{_texto_xml(msg)}" sqref="{rango}"><formula1>{minimo}</formula1></dataValidation>'
                for rango, tipo, op, minimo, msg in self.validaciones) + "</dataValidations>")
        partes.append('<pageMargins left="0.5" right="0.5" top="0.6" bottom="0.6" header="0.3" footer="0.3"/>')
        partes.append(f'<pageSetup paperSize="9" orientation="{"landscape" if self.horizontal else "portrait"}" fitToWidth="1" fitToHeight="0"/>')
        partes.append("</worksheet>")
        return "".join(partes)


class Libro:
    def __init__(self) -> None:
        self.hojas: List[Hoja] = []
        self._estilos: List[Dict[str, Any]] = [{}]                      # el 0 es el estilo normal

    def hoja(self, nombre: str) -> Hoja:
        h = Hoja(nombre)
        self.hojas.append(h)
        return h

    def estilo(self, *, negrita: bool = False, cursiva: bool = False, tam: float = 11, color: str = "000000", relleno: Optional[str] = None, borde: bool = False, formato: str = "General",
               horizontal: Optional[str] = None, vertical: str = "center", ajustar: bool = False, bloqueada: bool = True) -> int:
        """El número del estilo (se reutiliza si ya existe). ``bloqueada=False`` deja editar esa celda aunque la hoja esté protegida."""
        spec = dict(negrita=negrita, cursiva=cursiva, tam=tam, color=color, relleno=relleno, borde=borde, formato=formato, horizontal=horizontal, vertical=vertical, ajustar=ajustar, bloqueada=bloqueada)
        if spec in self._estilos:
            return self._estilos.index(spec)
        self._estilos.append(spec)
        return len(self._estilos) - 1

    def _hoja_de_estilos(self) -> str:
        fuentes: List[Tuple[Any, ...]] = [(False, False, 11, "000000")]
        rellenos: List[Optional[str]] = [None, "gris125"]
        formatos: List[str] = []
        xfs = []
        for e in self._estilos:
            if not e:
                xfs.append('<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>')
                continue
            fuente = (e["negrita"], e["cursiva"], e["tam"], e["color"])
            if fuente not in fuentes:
                fuentes.append(fuente)
            if e["relleno"] and e["relleno"] not in rellenos:
                rellenos.append(e["relleno"])
            fmt = e["formato"]
            if fmt in _FORMATOS_INCORPORADOS:
                nid = _FORMATOS_INCORPORADOS[fmt]
            else:
                if fmt not in formatos:
                    formatos.append(fmt)
                nid = 164 + formatos.index(fmt)
            alinea = f'<alignment{f" horizontal=\"{e["horizontal"]}\"" if e["horizontal"] else ""} vertical="{e["vertical"]}"{" wrapText=\"1\"" if e["ajustar"] else ""}/>'
            proteccion = "" if e["bloqueada"] else '<protection locked="0"/>'
            xfs.append(f'<xf numFmtId="{nid}" fontId="{fuentes.index(fuente)}" fillId="{rellenos.index(e["relleno"]) if e["relleno"] else 0}" borderId="{1 if e["borde"] else 0}" xfId="0" '
                       f'applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1" applyProtection="1">{alinea}{proteccion}</xf>')
        fuentes_xml = "".join(f'<font>{"<b/>" if n else ""}{"<i/>" if c else ""}<sz val="{t}"/><color rgb="FF{col}"/><name val="Calibri"/></font>' for n, c, t, col in fuentes)
        rellenos_xml = "".join('<fill><patternFill patternType="none"/></fill>' if r is None else ('<fill><patternFill patternType="gray125"/></fill>' if r == "gris125" else
                               f'<fill><patternFill patternType="solid"><fgColor rgb="FF{r}"/><bgColor indexed="64"/></patternFill></fill>') for r in rellenos)
        lado = lambda n: f'<{n} style="thin"><color rgb="FFBFBFBF"/></{n}>'
        bordes = f'<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border>{lado("left")}{lado("right")}{lado("top")}{lado("bottom")}<diagonal/></border></borders>'
        fmt_xml = f'<numFmts count="{len(formatos)}">' + "".join(f'<numFmt numFmtId="{164 + i}" formatCode="{_texto_xml(f)}"/>' for i, f in enumerate(formatos)) + "</numFmts>" if formatos else ""
        return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{_NS}">{fmt_xml}<fonts count="{len(fuentes)}">{fuentes_xml}</fonts>'
                f'<fills count="{len(rellenos)}">{rellenos_xml}</fills>{bordes}<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                f'<cellXfs count="{len(xfs)}">{"".join(xfs)}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')

    def bytes(self) -> bytes:
        n = len(self.hojas)
        tipos = "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, n + 1))
        relaciones = "".join(f'<Relationship Id="rId{i}" Type="{_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, n + 1))
        partes = {
            "[Content_Types].xml": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                                    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                                    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                                    f'{tipos}<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>'),
            "_rels/.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                            f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
            "xl/workbook.xml": (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{_NS}" xmlns:r="{_REL}"><bookViews><workbookView/></bookViews><sheets>'
                                + "".join(f'<sheet name="{_texto_xml(h.nombre)}" sheetId="{i}" r:id="rId{i}"/>' for i, h in enumerate(self.hojas, 1)) + '</sheets><calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>'),
            "xl/_rels/workbook.xml.rels": ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                           f'{relaciones}<Relationship Id="rId{n + 1}" Type="{_REL}/styles" Target="styles.xml"/></Relationships>'),
            "xl/styles.xml": self._hoja_de_estilos()}
        for i, h in enumerate(self.hojas, 1):
            partes[f"xl/worksheets/sheet{i}.xml"] = h.xml()
        sal = io.BytesIO()
        with zipfile.ZipFile(sal, "w", zipfile.ZIP_DEFLATED) as z:
            for nombre, contenido in partes.items():
                z.writestr(nombre, contenido)
        return sal.getvalue()
