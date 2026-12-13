"""Archivos estáticos del frontend, sin las plantillas internas (Fase 7b, grupo 2).

El sitio público se arma con plantillas Jinja (``home``, ``blog``, ``como-funciona``, ``subsidios``, ``viviendas``) y fragmentos en
``partials/``. Solo deben verse ya renderizadas desde sus rutas; servidas como archivo suelto mostrarían las etiquetas ``{% %}`` crudas.
Todo lo demás del frontend (CRM, panel, login, imágenes…) se sirve igual que antes.
"""
import posixpath

from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles

PAGINAS_JINJA = frozenset({"home.html", "blog.html", "como-funciona.html", "subsidios.html", "subsidio.html", "guias.html", "guia.html", "glosario.html", "viviendas.html", "calculadora.html"})
CARPETA_DE_FRAGMENTOS = "partials"


def es_interna(ruta: str) -> bool:
    """True si la ruta (relativa a ``frontend/``) es una plantilla interna. No distingue mayúsculas ni ``..``/``//``."""
    limpia = posixpath.normpath("/" + ruta.replace("\\", "/")).lstrip("/").lower()
    return limpia in PAGINAS_JINJA or limpia == CARPETA_DE_FRAGMENTOS or limpia.startswith(CARPETA_DE_FRAGMENTOS + "/")


REVALIDAR = (".html", ".js", ".css")


def hay_que_revalidar(ruta: str) -> bool:
    """Páginas, scripts y estilos: cambian con cada publicación, así que el navegador debe revisar si hay una versión nueva antes de usar su copia (sin esto, Chrome puede seguir mostrando
    horas la copia vieja de una página sin preguntar). Las imágenes y demás archivos siguen como siempre."""
    return ruta == "" or ruta.endswith("/") or ruta.lower().endswith(REVALIDAR)


class FrontendEstatico(StaticFiles):
    async def get_response(self, path, scope):
        if es_interna(path):
            raise HTTPException(status_code=404)
        respuesta = await super().get_response(path, scope)
        if hay_que_revalidar(path):
            respuesta.headers["Cache-Control"] = "no-cache"          # «no-cache» = guardar la copia pero preguntar siempre; con el ETag, si no cambió el servidor responde 304 sin reenviarla
        return respuesta
