/* Ticketera: reportes de errores y mejoras para el equipo de TI.
 *
 * Dos usos, los dos con sesión:
 *   Ticketera.abrir({ token: () => _token, perfil: () => _perfil, acento: '#6366f1' })        → ventana para levantar un ticket (con pantallazos) y ver los propios. Cualquier persona con sesión.
 *   Ticketera.montarPanel(contenedor, { token: () => _token, alCambiar(resumen) })           → bandeja del owner: tickets pendientes / en revisión / resueltos, con su respuesta.
 *   Ticketera.resumen(token)                                                                  → { pendiente, en_revision, resuelto } (solo owner; sirve para el aviso del menú).
 * Los pantallazos se piden con la sesión y se muestran como imagen local (blob:): nunca hay un enlace público. Todo texto que viene del servidor se escribe con esc(); no hay manejadores en línea.
 */
(function () {
  'use strict'

  const MAX_ADJUNTOS = 5, MAX_BYTES = 5 * 1024 * 1024, MAX_DESC = 2000
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
  const fecha = iso => { try { return new Date(iso).toLocaleString('es-CL', { dateStyle: 'short', timeStyle: 'short' }) } catch (e) { return '' } }
  const ESTADOS = { pendiente: 'Pendiente', en_revision: 'En revisión', resuelto: 'Resuelto' }

  function estilos() {
    if (document.getElementById('tk-estilos')) return
    const st = document.createElement('style')
    st.id = 'tk-estilos'
    st.textContent = `
    .tk-raiz { --tk-fondo:#ffffff; --tk-texto:#1e293b; --tk-suave:#64748b; --tk-borde:#cbd5e1; --tk-tenue:#f1f5f9; --tk-error:#b91c1c; --tk-ok:#15803d; --tk-aviso:#b45309; --tk-acento:#6366f1; color:var(--tk-texto); font-size:14px; }
    html.dark .tk-raiz { --tk-fondo:#111c2e; --tk-texto:#e2e8f0; --tk-suave:#94a3b8; --tk-borde:#334155; --tk-tenue:#1b2740; --tk-error:#f87171; --tk-ok:#4ade80; --tk-aviso:#fbbf24; }
    #tk-modal { position:fixed; inset:0; z-index:80; display:flex; align-items:center; justify-content:center; padding:16px; background:rgba(15,23,42,.6); }
    #tk-modal .tk-caja { width:100%; max-width:640px; max-height:92vh; display:flex; flex-direction:column; border-radius:16px; background:var(--tk-fondo); border:1px solid var(--tk-borde); box-shadow:0 20px 50px rgba(0,0,0,.35); }
    .tk-raiz header { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; padding:18px 22px 10px; }
    .tk-raiz h2 { margin:0; font-size:18px; font-weight:700; }
    .tk-raiz .tk-sub { margin:2px 0 0; font-size:12px; color:var(--tk-suave); }
    .tk-raiz .tk-x { background:none; border:0; font-size:20px; line-height:1; color:var(--tk-suave); cursor:pointer; padding:2px 6px; }
    .tk-raiz .tk-tabs { display:flex; gap:6px; padding:0 22px 10px; border-bottom:1px solid var(--tk-borde); }
    .tk-raiz .tk-tab { font-size:13px; font-weight:600; padding:6px 12px; border-radius:8px; border:1px solid transparent; background:none; color:var(--tk-suave); cursor:pointer; }
    .tk-raiz .tk-tab[aria-selected=true] { background:var(--tk-tenue); color:var(--tk-texto); border-color:var(--tk-borde); }
    .tk-raiz .tk-cuerpo { padding:16px 22px; overflow-y:auto; display:flex; flex-direction:column; gap:12px; }
    .tk-raiz label.tk-et { display:block; font-size:12px; color:var(--tk-suave); margin-bottom:4px; }
    .tk-raiz input[type=text], .tk-raiz input[type=email], .tk-raiz textarea { width:100%; box-sizing:border-box; border:1px solid var(--tk-borde); border-radius:8px; padding:8px 10px; font-size:14px; background:var(--tk-fondo); color:var(--tk-texto); font-family:inherit; }
    .tk-raiz textarea { min-height:110px; resize:vertical; }
    .tk-raiz .tk-ayuda { font-size:12px; color:var(--tk-suave); margin:4px 0 0; }
    .tk-raiz .tk-cont { text-align:right; font-size:12px; color:var(--tk-suave); }
    .tk-raiz .tk-error { font-size:13px; color:var(--tk-error); background:rgba(239,68,68,.10); border:1px solid rgba(239,68,68,.35); border-radius:8px; padding:8px 10px; }
    .tk-raiz .tk-btn { padding:9px 14px; border-radius:10px; font-size:14px; font-weight:600; border:1px solid var(--tk-borde); background:transparent; color:var(--tk-texto); cursor:pointer; }
    .tk-raiz .tk-btn.tk-prim { background:var(--tk-acento); border-color:var(--tk-acento); color:#fff; }
    .tk-raiz .tk-btn:disabled { opacity:.5; cursor:not-allowed; }
    .tk-raiz .tk-mini { font-size:12px; padding:5px 10px; border-radius:8px; border:1px solid var(--tk-borde); background:transparent; color:var(--tk-texto); cursor:pointer; font-weight:600; }
    .tk-raiz .tk-mini[aria-pressed=true] { background:var(--tk-tenue); border-color:var(--tk-acento); }
    .tk-raiz .tk-zona { border:2px dashed var(--tk-borde); border-radius:10px; padding:12px; text-align:center; font-size:13px; color:var(--tk-suave); cursor:pointer; }
    .tk-raiz .tk-zona:focus, .tk-raiz .tk-zona:hover { border-color:var(--tk-acento); outline:none; }
    .tk-raiz .tk-miniaturas { display:flex; flex-wrap:wrap; gap:8px; }
    .tk-raiz .tk-mn { position:relative; width:84px; height:64px; border-radius:8px; overflow:hidden; border:1px solid var(--tk-borde); background:var(--tk-tenue); }
    .tk-raiz .tk-mn img { width:100%; height:100%; object-fit:cover; display:block; cursor:zoom-in; }
    .tk-raiz .tk-mn button { position:absolute; top:2px; right:2px; width:20px; height:20px; border-radius:50%; border:0; background:rgba(15,23,42,.8); color:#fff; font-size:12px; cursor:pointer; line-height:1; }
    .tk-raiz .tk-card { border:1px solid var(--tk-borde); border-radius:12px; padding:12px 14px; background:var(--tk-fondo); display:flex; flex-direction:column; gap:8px; }
    .tk-raiz .tk-fila { display:flex; justify-content:space-between; gap:10px; align-items:center; flex-wrap:wrap; }
    .tk-raiz .tk-meta { font-size:12px; color:var(--tk-suave); }
    .tk-raiz .tk-desc { white-space:pre-wrap; word-break:break-word; margin:0; }
    .tk-raiz .tk-estado { font-size:11px; font-weight:700; padding:2px 8px; border-radius:999px; border:1px solid var(--tk-borde); background:var(--tk-tenue); }
    .tk-raiz .tk-estado.tk-pendiente { color:var(--tk-aviso); border-color:var(--tk-aviso); }
    .tk-raiz .tk-estado.tk-en_revision { color:var(--tk-acento); border-color:var(--tk-acento); }
    .tk-raiz .tk-estado.tk-resuelto { color:var(--tk-ok); border-color:var(--tk-ok); }
    .tk-raiz .tk-resp { background:var(--tk-tenue); border-radius:8px; padding:8px 10px; font-size:13px; white-space:pre-wrap; word-break:break-word; }
    .tk-raiz .tk-vacio { text-align:center; color:var(--tk-suave); padding:24px 0; }
    `
    document.head.appendChild(st)
  }

  async function pedir(token, metodo, ruta, cuerpo) {
    const cab = { Authorization: `Bearer ${token()}` }
    const init = { method: metodo, headers: cab }
    if (cuerpo instanceof FormData) init.body = cuerpo
    else if (cuerpo !== undefined) { cab['Content-Type'] = 'application/json'; init.body = JSON.stringify(cuerpo) }
    const res = await fetch(ruta, init)
    if (!res.ok) throw new Error((await res.text()) || `Error ${res.status}`)
    return res.json()
  }

  // Un pantallazo del servidor como imagen local (con la sesión del que mira)
  async function cargarImagen(token, img, ticketId, n) {
    try {
      const res = await fetch(`/api/tickets/${ticketId}/adjuntos/${n}`, { headers: { Authorization: `Bearer ${token()}` } })
      if (!res.ok) throw new Error('no disponible')
      const url = URL.createObjectURL(await res.blob())
      img.src = url
      img.dataset.blob = url
    } catch (e) { img.alt = 'No se pudo cargar la imagen' }
  }
  function miniaturasServidor(token, cont, ticket) {
    ;(ticket.adjuntos || []).forEach(a => {
      const mn = document.createElement('div'), img = document.createElement('img')
      mn.className = 'tk-mn'; img.alt = a.nombre || 'Pantallazo'; img.title = a.nombre || ''
      img.addEventListener('click', () => { if (img.dataset.blob) window.open(img.dataset.blob, '_blank', 'noopener') })
      mn.appendChild(img); cont.appendChild(mn)
      cargarImagen(token, img, ticket.id, a.n)
    })
  }

  function tarjetaTicket(token, t, conAutor) {
    const card = document.createElement('div')
    card.className = 'tk-card'
    card.innerHTML = `<div class="tk-fila"><span class="tk-estado tk-${esc(t.estado)}">${esc(ESTADOS[t.estado] || t.estado)}</span><span class="tk-meta">#${esc(t.id)} · ${esc(fecha(t.creado_en))}</span></div>
      ${conAutor ? `<div class="tk-meta"><b>${esc(t.usuario_nombre || 'Sin nombre')}</b> (${esc(t.usuario_rol || '—')}) · ${esc(t.inmobiliaria)} · ${esc(t.correo)}${t.cliente_ref ? ` · Cliente: <b>${esc(t.cliente_ref)}</b>` : ''}</div>` : (t.cliente_ref ? `<div class="tk-meta">Cliente: <b>${esc(t.cliente_ref)}</b></div>` : '')}
      <p class="tk-desc">${esc(t.descripcion)}</p>
      <div class="tk-miniaturas"></div>
      ${t.respuesta ? `<div class="tk-resp"><b>Respuesta${t.resuelto_por_nombre ? ' de ' + esc(t.resuelto_por_nombre) : ''}:</b><br>${esc(t.respuesta)}</div>` : ''}`
    miniaturasServidor(token, card.querySelector('.tk-miniaturas'), t)
    return card
  }

  // ── Ventana para levantar un ticket y ver los propios ─────────────────────────────────────────
  function abrir(opts) {
    estilos()
    cerrar()
    const token = opts.token, perfil = (opts.perfil && opts.perfil()) || {}
    let adjuntos = [], enviando = false
    const raiz = document.createElement('div')
    raiz.id = 'tk-modal'; raiz.className = 'tk-raiz'; raiz.style.setProperty('--tk-acento', opts.acento || '#6366f1')
    raiz.innerHTML = `<div class="tk-caja" role="dialog" aria-modal="true" aria-labelledby="tk-titulo">
      <header><div><h2 id="tk-titulo">Levanta un ticket de ayuda</h2><p class="tk-sub">Para reportar errores o pedir mejoras de la plataforma. Lo revisa el equipo de TI.</p></div><button type="button" class="tk-x" data-tk="cerrar" aria-label="Cerrar">✕</button></header>
      <div class="tk-tabs" role="tablist"><button type="button" class="tk-tab" role="tab" data-tk="tab-nuevo" aria-selected="true">Nuevo ticket</button><button type="button" class="tk-tab" role="tab" data-tk="tab-mios" aria-selected="false">Mis tickets</button></div>
      <div class="tk-cuerpo" id="tk-cuerpo"></div></div>`
    document.body.appendChild(raiz)
    const cuerpo = raiz.querySelector('#tk-cuerpo')

    function pestana(cual) {
      raiz.querySelectorAll('.tk-tab').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tk === 'tab-' + cual)))
      if (cual === 'nuevo') dibujarForm(); else dibujarMios()
    }

    function miniaturasLocales() {
      const cont = cuerpo.querySelector('#tk-mini-locales')
      if (!cont) return
      cont.innerHTML = ''
      adjuntos.forEach((a, i) => {
        const mn = document.createElement('div'), img = document.createElement('img'), x = document.createElement('button')
        img.src = a.url; img.alt = a.file.name || 'Pantallazo'
        x.type = 'button'; x.textContent = '✕'; x.setAttribute('aria-label', 'Quitar imagen'); x.addEventListener('click', () => { URL.revokeObjectURL(a.url); adjuntos.splice(i, 1); miniaturasLocales() })
        mn.className = 'tk-mn'; mn.append(img, x); cont.appendChild(mn)
      })
      const z = cuerpo.querySelector('#tk-zona'); if (z) z.hidden = adjuntos.length >= MAX_ADJUNTOS
    }
    function agregar(archivos) {
      const err = cuerpo.querySelector('#tk-error')
      for (const f of archivos) {
        if (!/^image\/(png|jpe?g|webp|gif)$/.test(f.type)) { mostrarError('Solo se aceptan imágenes (PNG, JPG, WEBP o GIF).'); continue }
        if (f.size > MAX_BYTES) { mostrarError(`«${f.name || 'imagen'}» pesa más de 5 MB.`); continue }
        if (adjuntos.length >= MAX_ADJUNTOS) { mostrarError(`Puedes adjuntar hasta ${MAX_ADJUNTOS} imágenes.`); break }
        adjuntos.push({ file: f, url: URL.createObjectURL(f) }); if (err) err.hidden = true
      }
      miniaturasLocales()
    }
    function mostrarError(msg) { const e = cuerpo.querySelector('#tk-error'); if (e) { e.textContent = msg; e.hidden = false } }

    function dibujarForm() {
      cuerpo.innerHTML = `
        <div><label class="tk-et" for="tk-inmo">Nombre de la inmobiliaria *</label><input id="tk-inmo" type="text" maxlength="255" autocomplete="organization" value="${esc((opts.inmobiliaria && opts.inmobiliaria()) || '')}"><p class="tk-ayuda">Para identificar desde dónde nos escribes.</p></div>
        <div><label class="tk-et" for="tk-correo">Tu correo *</label><input id="tk-correo" type="email" maxlength="200" autocomplete="email" value="${esc(perfil.correo || '')}"><p class="tk-ayuda">Es solo para contactarte; la respuesta la verás aquí, en «Mis tickets».</p></div>
        <div><label class="tk-et" for="tk-desc">¿Qué necesitas que solucionemos? *</label><textarea id="tk-desc" maxlength="${MAX_DESC}" placeholder="Describe el problema y la solución que esperas. Mientras más específico, mejor."></textarea><div class="tk-cont" id="tk-cont">0/${MAX_DESC}</div></div>
        <div><label class="tk-et" for="tk-ref">Si es por un cliente en específico, déjanos su ID (opcional)</label><input id="tk-ref" type="text" maxlength="60"></div>
        <div><label class="tk-et">Pantallazos (opcional, hasta ${MAX_ADJUNTOS} imágenes de 5 MB)</label>
          <div class="tk-zona" id="tk-zona" tabindex="0" role="button" aria-label="Agregar imágenes">Haz clic para elegir imágenes o pega un pantallazo con Ctrl+V (⌘+V)</div>
          <input id="tk-archivos" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple hidden>
          <div class="tk-miniaturas" id="tk-mini-locales" style="margin-top:8px"></div></div>
        <div class="tk-error" id="tk-error" role="alert" hidden></div>
        <div class="tk-fila" style="justify-content:flex-end"><button type="button" class="tk-btn" data-tk="cerrar">Cancelar</button><button type="button" class="tk-btn tk-prim" id="tk-enviar" data-tk="enviar">Enviar ticket</button></div>`
      miniaturasLocales()
    }

    async function dibujarMios() {
      cuerpo.innerHTML = '<p class="tk-vacio">Cargando…</p>'
      try {
        const lista = await pedir(token, 'GET', '/api/tickets/mios')
        cuerpo.innerHTML = ''
        if (!lista.length) { cuerpo.innerHTML = '<p class="tk-vacio">Aún no has levantado tickets.</p>'; return }
        lista.forEach(t => cuerpo.appendChild(tarjetaTicket(token, t, false)))
      } catch (e) { cuerpo.innerHTML = `<div class="tk-error">${esc(e.message)}</div>` }
    }

    async function enviar() {
      if (enviando) return
      const v = id => (cuerpo.querySelector(id)?.value || '').trim()
      if (!v('#tk-inmo')) return mostrarError('Escribe el nombre de la inmobiliaria.')
      if (!v('#tk-correo')) return mostrarError('Escribe tu correo.')
      if (v('#tk-desc').length < 10) return mostrarError('Cuéntanos un poco más: la descripción es muy corta.')
      const fd = new FormData()
      fd.append('inmobiliaria', v('#tk-inmo')); fd.append('correo', v('#tk-correo')); fd.append('descripcion', v('#tk-desc')); fd.append('cliente_ref', v('#tk-ref'))
      adjuntos.forEach(a => fd.append('adjuntos', a.file, a.file.name || 'pantallazo.png'))
      enviando = true
      const btn = cuerpo.querySelector('#tk-enviar'); if (btn) { btn.disabled = true; btn.textContent = 'Enviando…' }
      try {
        await pedir(token, 'POST', '/api/tickets', fd)
        adjuntos.forEach(a => URL.revokeObjectURL(a.url)); adjuntos = []
        if (opts.toast) opts.toast('✅ Ticket enviado. El equipo de TI lo revisará.', 'success')
        pestana('mios')
      } catch (e) {
        mostrarError(e.message)
        if (btn) { btn.disabled = false; btn.textContent = 'Enviar ticket' }
      }
      enviando = false
    }

    raiz.addEventListener('click', e => {
      if (e.target === raiz) return cerrar()
      const a = e.target.closest('[data-tk], #tk-zona'); if (!a) return
      const k = a.dataset.tk
      if (k === 'cerrar') cerrar()
      else if (k === 'tab-nuevo') pestana('nuevo')
      else if (k === 'tab-mios') pestana('mios')
      else if (k === 'enviar') enviar()
      else if (a.id === 'tk-zona') cuerpo.querySelector('#tk-archivos').click()
    })
    raiz.addEventListener('input', e => { if (e.target.id === 'tk-desc') cuerpo.querySelector('#tk-cont').textContent = `${e.target.value.length}/${MAX_DESC}` })
    raiz.addEventListener('change', e => { if (e.target.id === 'tk-archivos') { agregar([...e.target.files]); e.target.value = '' } })
    raiz.addEventListener('keydown', e => { if (e.key === 'Escape') cerrar(); if ((e.key === 'Enter' || e.key === ' ') && e.target.id === 'tk-zona') { e.preventDefault(); cuerpo.querySelector('#tk-archivos').click() } })
    raiz.addEventListener('paste', e => {
      const imgs = [...(e.clipboardData?.items || [])].filter(i => i.kind === 'file' && i.type.startsWith('image/')).map(i => i.getAsFile()).filter(Boolean)
      if (imgs.length && cuerpo.querySelector('#tk-zona')) { e.preventDefault(); agregar(imgs) }
    })
    pestana('nuevo')
    setTimeout(() => raiz.querySelector('#tk-inmo, #tk-correo')?.focus(), 0)
  }

  function cerrar() {
    const m = document.getElementById('tk-modal')
    if (!m) return
    m.querySelectorAll('img').forEach(i => { if (i.dataset.blob) URL.revokeObjectURL(i.dataset.blob); else if (i.src.startsWith('blob:')) URL.revokeObjectURL(i.src) })
    m.remove()
  }

  // ── Bandeja del owner ─────────────────────────────────────────────────────────────────────────
  function montarPanel(contenedor, opts) {
    estilos()
    contenedor.classList.add('tk-raiz')
    const token = opts.token
    let filtro = 'pendiente'
    contenedor.innerHTML = `<div class="tk-fila" style="margin-bottom:12px"><div class="tk-fila" style="gap:6px" id="tk-filtros"></div><button type="button" class="tk-mini" data-tk="actualizar">Actualizar</button></div><div class="tk-cuerpo" style="padding:0" id="tk-lista"></div>`
    const lista = contenedor.querySelector('#tk-lista'), filtros = contenedor.querySelector('#tk-filtros')
    const FILTROS = [['pendiente', 'Pendientes'], ['en_revision', 'En revisión'], ['resuelto', 'Resueltos'], ['todos', 'Todos']]

    function pintarFiltros() { filtros.innerHTML = FILTROS.map(([k, n]) => `<button type="button" class="tk-mini" data-tk="filtro" data-valor="${k}" aria-pressed="${filtro === k}">${n}</button>`).join('') }

    async function cargar() {
      pintarFiltros()
      lista.innerHTML = '<p class="tk-vacio">Cargando…</p>'
      try {
        const tickets = await pedir(token, 'GET', `/api/tickets?estado=${encodeURIComponent(filtro)}&limite=100`)
        lista.innerHTML = ''
        if (!tickets.length) lista.innerHTML = `<p class="tk-vacio">${filtro === 'pendiente' ? 'No hay tickets pendientes. 🎉' : 'No hay tickets en esta vista.'}</p>`
        tickets.forEach(t => lista.appendChild(tarjetaOwner(t)))
        if (opts.alCambiar) pedir(token, 'GET', '/api/tickets/resumen').then(opts.alCambiar).catch(() => {})
      } catch (e) { lista.innerHTML = `<div class="tk-error">${esc(e.message)}</div>` }
    }

    function tarjetaOwner(t) {
      const card = tarjetaTicket(token, t, true)
      const caja = document.createElement('div')
      caja.innerHTML = `<label class="tk-et">Respuesta para quien lo levantó (opcional)</label><textarea maxlength="2000" style="min-height:64px">${esc(t.respuesta || '')}</textarea>
        <div class="tk-fila" style="justify-content:flex-start;margin-top:6px"><div class="tk-error" hidden style="flex:1"></div>
          ${t.estado !== 'en_revision' ? '<button type="button" class="tk-mini" data-e="en_revision">Marcar en revisión</button>' : ''}
          ${t.estado !== 'resuelto' ? '<button type="button" class="tk-mini" data-e="resuelto">Resolver</button>' : '<button type="button" class="tk-mini" data-e="pendiente">Reabrir</button>'}
          ${t.estado === 'resuelto' ? '<button type="button" class="tk-mini" data-e="resuelto">Guardar respuesta</button>' : ''}</div>`
      caja.addEventListener('click', async e => {
        const b = e.target.closest('[data-e]'); if (!b) return
        const err = caja.querySelector('.tk-error'); err.hidden = true
        b.disabled = true
        try {
          await pedir(token, 'PATCH', `/api/tickets/${t.id}`, { estado: b.dataset.e, respuesta: caja.querySelector('textarea').value.trim() || null })
          cargar()
        } catch (ex) { err.textContent = ex.message; err.hidden = false; b.disabled = false }
      })
      card.appendChild(caja)
      return card
    }

    contenedor.addEventListener('click', e => {
      const b = e.target.closest('[data-tk]'); if (!b) return
      if (b.dataset.tk === 'filtro') { filtro = b.dataset.valor; cargar() } else if (b.dataset.tk === 'actualizar') cargar()
    })
    cargar()
    return { recargar: cargar }
  }

  async function resumen(token) { return pedir(token, 'GET', '/api/tickets/resumen') }

  window.Ticketera = { abrir, cerrar, montarPanel, resumen }
})()
