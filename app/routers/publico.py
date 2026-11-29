"""Rutas públicas del sitio (sin sesión): la vitrina de proyectos de la landing (con caché de 5 minutos), el formulario de
contacto y la suscripción al newsletter. Contacto y newsletter tienen límite de peticiones por IP.

Movido desde main.py (Fase 6, tramo 3). Lo único que cambia del código de cada ruta es el decorador (@app → @router).
"""
import json
import random
import time
import logging
from html import escape as html_escape
from app.clients.gmail import _gmail_send
from app.clients.supabase import _supabase_request
from app.core import interruptores
from app.core.cache_proyectos import _CACHE_TTL, _cache_proyectos
from app.core.config import get_settings
from app.core.rate_limit import _rate_limit_ok, ip_cliente
from app.services import calculadora, mi_camino
from app.services import seminuevos as sn
from app.services.consentimientos import registrar_consentimiento
from app.services.ficha_proyecto import asignar_slugs, es_publico, slugs_por_id
from fastapi import APIRouter, Request, Response
from typing import Any, Dict, List

logger = logging.getLogger("wtsp_pita")

router = APIRouter()


@router.get("/api/mi-camino/subsidios")
async def api_mi_camino_subsidios():
    """Datos públicos de solo lectura para «Mi Camino»: el ahorro mínimo y el tope del RSH de las fichas publicadas y verificadas, y las guías publicadas
    (ver app/services/mi_camino.py). Si la base falla responde listas vacías: la página muestra su lista general."""
    return Response(content=json.dumps(await mi_camino.datos(), ensure_ascii=False), media_type="application/json", headers={"Cache-Control": "public, max-age=300"})


@router.get("/api/calculadora/subsidios")
async def api_calculadora_subsidios():
    """Datos públicos de solo lectura para la calculadora de ahorro y pie: los subsidios de compra publicados y al día con su ahorro mínimo y precio máximo, y la UF de hoy
    (ver app/services/calculadora.py). Si el directorio falla responde la lista vacía y la página lo explica."""
    return Response(content=json.dumps(await calculadora.subsidios(), ensure_ascii=False), media_type="application/json", headers={"Cache-Control": "public, max-age=300"})


@router.get("/api/calculadora/proyectos/{slug}")
async def api_calculadora_proyecto(slug: str):
    """Datos de un proyecto público para la calculadora (404 si no existe, no está activo o está oculto del sitio; 503 si la base falla)."""
    try:
        datos = await calculadora.proyecto(slug)
    except Exception as e:
        logger.warning("Calculadora | no se pudo leer el proyecto (%s)", type(e).__name__)
        return Response(content="Servicio no disponible", status_code=503, media_type="text/plain", headers={"Retry-After": "60"})
    if datos is None:
        return Response(content="Proyecto no encontrado", status_code=404, media_type="text/plain")
    return Response(content=json.dumps(datos, ensure_ascii=False), media_type="application/json", headers={"Cache-Control": "public, max-age=300"})


@router.get("/api/proyectos-landing")
async def api_proyectos_landing(limite: int = 12):
    """Proyectos públicos para la vitrina (sin autenticación): activos, nuevos primero y luego
    semi-nuevos (los con fotos antes que los sin fotos). Con límite menor al total, los semi-nuevos con fotos se muestrean al azar (así el carrusel de la portada no muestra tarjetas vacías)."""
    limite = max(1, min(int(limite), 500))
    now = time.time()
    if not (_cache_proyectos["data"] and now - _cache_proyectos["ts"] < _CACHE_TTL):
        rows = await _supabase_request("GET", "/Proyecto", params={
            "select": "id,nombre,imagen_url,imagenes,ubicacion,activo,condicion_propiedad,fuente_externo_id,datos_externos,"
                      "Inmobiliaria(nombre,Empresa(nombre)),Tipologia(valor_uf,dormitorios,banos,superficie_util_m2)",
            "order": "nombre.asc",
            "limit": "1000",
        }) or []
        try:
            slugs = await slugs_por_id()      # los slugs guardados: el mismo enlace que abre la ficha (/viviendas/{slug}) y que no cambia
        except Exception as e:
            logger.warning("Vitrina | no se pudieron leer los slugs guardados (%s); se calculan desde el nombre", type(e).__name__)
            slugs = asignar_slugs(rows)
        nuevos: List[Dict[str, Any]] = []
        semi: List[Dict[str, Any]] = []
        for r in rows:
            if not es_publico(r):             # sin nombre, desactivado u oculto del sitio por el dueño (interruptores.py)
                continue
            condicion = r.get("condicion_propiedad") or "nueva"
            imagenes = [u for u in (r.get("imagenes") or []) if isinstance(u, str)]
            if r.get("imagen_url") and r["imagen_url"] not in imagenes:
                imagenes.insert(0, r["imagen_url"])
            item = {
                "id":        r.get("id"),
                "nombre":    r.get("nombre") or "Proyecto",
                "imagen":    imagenes[0] if imagenes else None,
                "imagenes":  imagenes,
                "ubicacion": r.get("ubicacion") or "",
                "condicion": condicion,
                "slug":      slugs.get(str(r.get("id"))),
                "uso":       sn.uso(r),                    # para los filtros de la vitrina: «vivir», «invertir» o sin dato
                "comuna":    sn.comuna(r) if condicion != "nueva" else sn.comuna_de_direccion(r.get("ubicacion")) or (r.get("ubicacion") or "").strip() or None,
            }
            if condicion == "nueva":
                precios = [t.get("valor_uf") for t in (r.get("Tipologia") or []) if isinstance(t.get("valor_uf"), (int, float))]
                item["precio_desde"] = min(precios) if precios else None
                nuevos.append(item)
            else:
                tip = (r.get("Tipologia") or [None])[0] or {}
                item.update({
                    "precio_uf":   tip.get("valor_uf"),
                    "dormitorios": tip.get("dormitorios"),
                    "banos":       tip.get("banos"),
                    "m2":          tip.get("superficie_util_m2"),
                })
                semi.append(item)
        _cache_proyectos["data"] = {"nuevos": nuevos, "semi": semi}
        _cache_proyectos["ts"] = now

    nuevos = _cache_proyectos["data"]["nuevos"]
    semi = _cache_proyectos["data"]["semi"]
    cupo = max(0, limite - len(nuevos))
    con_fotos = [x for x in semi if x["imagen"]]
    sin_fotos = [x for x in semi if not x["imagen"]]
    elegidos_semi = (con_fotos if cupo >= len(con_fotos) else random.sample(con_fotos, cupo)) + sin_fotos
    return {"proyectos": (nuevos + elegidos_semi)[:limite], "total": len(nuevos) + len(semi)}


@router.post("/api/contacto")
async def api_contacto(request: Request):
    """Recibe formulario de contacto de la landing y notifica por email. Cerrada (404) mientras la sección esté oculta (interruptores.py)."""
    if not interruptores.CONTACTO_EMPRESAS:
        return Response(content="No disponible", status_code=404)
    ip = ip_cliente(request)
    if not _rate_limit_ok(f"contacto:{ip}", max_req=5, window=60):
        return Response(content="Demasiadas solicitudes, intenta en un minuto", status_code=429)

    body = await request.json()
    nombre   = (body.get("nombre")   or "").strip()
    correo   = (body.get("correo")   or "").strip()
    telefono = (body.get("telefono") or "").strip()
    empresa  = (body.get("empresa")  or "").strip()
    mensaje  = (body.get("mensaje")  or "").strip()

    if not nombre or not correo:
        return Response(content="nombre y correo son requeridos", status_code=422)
    if body.get("acepta_privacidad") is not True:
        return Response(content="Necesitamos tu autorización para usar estos datos", status_code=422)

    logger.info("📩 Contacto landing | %s | %s | %s", nombre, correo, empresa)
    await registrar_consentimiento("contacto", correo=correo)

    destino = get_settings().email_admin
    if destino:
        try:
            cuerpo = f"""<h2>Nuevo contacto desde la landing</h2>
<p><b>Nombre:</b> {html_escape(nombre)}<br>
<b>Correo:</b> {html_escape(correo)}<br>
<b>Teléfono:</b> {html_escape(telefono or '—')}<br>
<b>Empresa:</b> {html_escape(empresa or '—')}</p>
<p><b>Mensaje:</b><br>{html_escape(mensaje or '—')}</p>"""
            await _gmail_send(
                from_addr=(get_settings().email_admin or ""),
                to=[destino],
                subject=f"[QueSubsidio] Contacto desde la landing — {nombre}",
                html=cuerpo,
            )
        except Exception as exc:
            logger.warning("No se pudo enviar email de contacto: %s", exc)

    return {"ok": True}


@router.post("/api/newsletter")
async def api_newsletter(request: Request):
    """Guarda suscripción al blog/newsletter en Supabase. Cerrada (404) mientras el newsletter esté oculto (interruptores.py)."""
    if not interruptores.NEWSLETTER:
        return Response(content="No disponible", status_code=404)
    ip = ip_cliente(request)
    if not _rate_limit_ok(f"newsletter:{ip}", max_req=3, window=60):
        return Response(content="Demasiadas solicitudes, intenta en un minuto", status_code=429)

    body = await request.json()
    email = (body.get("email") or "").strip().lower()

    if not email or "@" not in email:
        return Response(content="email inválido", status_code=422)
    if body.get("acepta") is not True:
        return Response(content="Marca la casilla para suscribirte", status_code=422)

    logger.info("📧 Newsletter suscripción: %s", email)

    # Guardar en Supabase (upsert para evitar duplicados)
    try:
        await _supabase_request(
            "POST", "/newsletter",
            json={"email": email},
            extra_headers={"Prefer": "resolution=ignore-duplicates,return=minimal"},
        )
        await registrar_consentimiento("newsletter", correo=email)
    except Exception as exc:
        logger.warning("No se pudo guardar newsletter en Supabase: %s", exc)

    return {"ok": True}
