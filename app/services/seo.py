"""SEO técnico del sitio público: el contenido de ``/sitemap.xml`` y de ``/robots.txt``.

* sitemap.xml: las páginas públicas (incluidas las tres legales) y la ficha de cada proyecto **nuevo** activo. Las fichas de semi-nuevos no van (llevan noindex), ni las
  páginas privadas (CRM, login, API).
* robots.txt: deja pasar todo salvo lo privado y apunta al sitemap. Las fichas de semi-nuevos NO se bloquean aquí a propósito: para que
  un buscador respete su noindex tiene que poder leer la página. Se deja pasar ``/api/proyectos-landing`` porque /viviendas arma sus
  tarjetas (y los enlaces a las fichas) con esa llamada y un buscador que no pueda hacerla vería la página vacía.
  robots.txt no protege nada: es una indicación para buscadores; lo privado se protege con sesión.
"""
from typing import Any, Dict, Iterable, List, Optional
from xml.sax.saxutils import escape

SITIO_URL = "https://quesubsidio.cl"          # el mismo que usan canonical y og:url (frontend/partials/_head.html)
PAGINAS_PUBLICAS = ("/", "/como-funciona", "/subsidios", "/viviendas", "/blog", "/calculadora", "/encuentra-tu-proyecto", "/terminos", "/privacidad", "/cookies")
API_PUBLICA = ("/api/proyectos-landing",)
RUTAS_PRIVADAS = ("/api/", "/panel", "/admin.html", "/index.html", "/login.html", "/reset-password", "/webhook", "/prospectos/")


def construir_sitemap(rutas: Iterable[str]) -> str:
    """Sitemap XML (protocolo sitemaps.org) con una URL absoluta por ruta, sin repetidas y en el orden recibido."""
    vistas, urls = set(), []
    for ruta in rutas:
        if ruta not in vistas:
            vistas.add(ruta)
            urls.append(f"  <url><loc>{escape(SITIO_URL + ruta)}</loc></url>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(urls) + "\n</urlset>\n")


def construir_robots() -> str:
    # Sin «Allow: /»: permitir es lo normal, y esa línea (la primera que coincide con todo) haría que los lectores que toman la primera
    # coincidencia, en vez de la más específica como Google, dejaran pasar también lo bloqueado.
    lineas = ["User-agent: *"]
    lineas += [f"Allow: {r}" for r in API_PUBLICA]          # antes de los Disallow: los lectores que toman la primera coincidencia la ven primero
    lineas += [f"Disallow: {r}" for r in RUTAS_PRIVADAS]
    lineas += ["", f"Sitemap: {SITIO_URL}/sitemap.xml", ""]
    return "\n".join(lineas)


def titulo_corto(base: str, marca: str = "QueSubsidio", maximo: int = 60) -> str:
    """El título de la página (lo que se ve en Google): «base — marca» si cabe en ~60 caracteres; si no, sin la marca. Nunca se corta a la mitad: un título largo se deja entero
    (Google lo acorta solo) en vez de dejar una frase rota."""
    base = " ".join(str(base or "").split())
    con_marca = f"{base} — {marca}"
    return con_marca if len(con_marca) <= maximo else base


def json_ld_pagina(tipo: str, nombre: str, ruta: str, descripcion: str, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Datos estructurados (schema.org) de una página: su tipo (``WebPage``, ``CollectionPage``, ``Blog``…) y su ruta de migas. Solo lo que la página muestra de verdad."""
    pagina = {"@type": tipo, "name": nombre, "url": f"{SITIO_URL}{ruta}", "description": descripcion, "inLanguage": "es-CL", **(extra or {})}
    migas = {"@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "position": 1, "name": "Inicio", "item": f"{SITIO_URL}/"},
                                                              {"@type": "ListItem", "position": 2, "name": nombre, "item": f"{SITIO_URL}{ruta}"}]}
    return {"@context": "https://schema.org", "@graph": [pagina, migas]}


def construir_llms(subsidios: List[Dict[str, Any]], guias: List[Dict[str, Any]]) -> str:
    """``/llms.txt`` (convención llmstxt.org: Markdown con título, un resumen en cita y secciones de enlaces con una línea de descripción) para que los buscadores con IA entiendan qué es
    QueSubsidio y dónde está lo importante. Habla de lo que SÍ somos (proyecto social e inmobiliario, informativo) y de lo que NO (no somos el MINVU ni un banco). ``subsidios`` y ``guias``: las
    fichas y guías publicadas (``nombre``/``ruta``/``resumen`` o ``titulo``/``ruta``/``resumen``); vacías si no se pudieron leer."""
    def linea(titulo: str, ruta: str, detalle: str = "") -> str:
        detalle = " ".join(str(detalle or "").split())
        detalle = detalle if len(detalle) <= 160 else detalle[:160].rsplit(" ", 1)[0].rstrip(",;: ") + "…"
        return f"- [{titulo}]({SITIO_URL}{ruta})" + (f": {detalle}" if detalle else "")
    partes = [
        "# QueSubsidio",
        "",
        "> QueSubsidio (quesubsidio.cl) es un proyecto social e inmobiliario chileno, de JASC SpA, que ayuda a las familias a entender y prepararse para postular a subsidios habitacionales "
        "(DS1, DS19, DS49 y otros) y a encontrar proyectos de vivienda donde pueden usarlos. Es un sitio informativo: no es el MINVU ni un banco, no entrega subsidios ni créditos y no puede garantizar que una "
        "familia obtenga uno. Las cifras de cada subsidio se contrastan con fuentes oficiales (MINVU y ChileAtiende) y llevan su fecha de revisión.",
        "",
        "Qué hacemos, en dos partes:",
        "",
        "- **Proyecto social:** educar y preparar a las familias con fichas de subsidios, guías gratuitas, un glosario, una calculadora de ahorro y pie y un cuestionario que orienta a qué subsidio podrían acceder.",
        "- **Proyecto inmobiliario:** mostrar proyectos nuevos y viviendas semi-nuevas de distintas inmobiliarias, con el subsidio que aceptan, y conectar a la familia con la inmobiliaria.",
        "",
        "Los valores en UF son los que informa cada inmobiliaria y cambian sin aviso. Todo en español de Chile; las fichas citan su fuente oficial.",
        "",
        "## Herramientas",
        "",
        linea("Calculadora de ahorro y pie", "/calculadora", "cuánto falta ahorrar para un subsidio y un proyecto concretos; el cálculo ocurre en el navegador y no se guarda"),
        linea("Encuentra tu proyecto", "/encuentra-tu-proyecto", "recomienda proyectos según sueldo, ahorro, subsidio y ubicación, y explica por qué con cifras (referencial)"),
        linea("Mi Camino", "/perfil", "cuestionario corto, con una cuenta gratuita, que orienta a qué subsidios podría acceder una persona"),
        linea("Viviendas", "/viviendas", "proyectos nuevos y viviendas semi-nuevas disponibles, con filtros por comuna y precio"),
        "",
    ]
    if subsidios:
        partes += ["## Subsidios (fichas verificadas con fuente oficial)", ""] + [linea(s.get("nombre") or s.get("titulo") or "Subsidio", s["ruta"], s.get("resumen") or "") for s in subsidios] + [""]
    else:
        partes += ["## Subsidios", "", linea("Subsidios habitacionales", "/subsidios", "qué es cada subsidio, quién puede recibirlo y cómo postular"), ""]
    if guias:
        partes += ["## Guías", ""] + [linea(g.get("titulo") or "Guía", g["ruta"], g.get("resumen") or "") for g in guias] + [linea("Glosario", "/glosario", "términos de subsidios y vivienda explicados con fuente"), ""]
    partes += [
        "## Información de la empresa",
        "",
        linea("Cómo funciona", "/como-funciona", "el proceso para postular a un subsidio con ayuda de QueSubsidio"),
        linea("Términos de uso", "/terminos"),
        linea("Política de privacidad", "/privacidad"),
        linea("Política de cookies", "/cookies"),
        "",
        "## Optional",
        "",
        linea("Blog", "/blog", "novedades y guías sobre subsidios de vivienda"),
        "",
        "Contacto: hola@quesubsidio.cl",
        "",
    ]
    return "\n".join(partes)
