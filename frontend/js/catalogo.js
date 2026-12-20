/* Catálogo del panel de administración (pestaña «Inmobiliarias»): inmobiliarias → proyectos → ficha con tipologías, etapas y condiciones.
   Es el único lugar donde se editan (el Panel Comercial quedó solo para clientes). Aquí no hay nada de clientes.
   Las propiedades semi-nuevas las trae Buydepa: solo se consultan.
   Todo texto que viene de la base pasa por ``esc`` y los botones usan data-atributos (nada de datos dentro de un onclick). */
;(function () {
  'use strict'
  let C = null                                   // { el, token(), toast(mensaje, tipo) }
  const D = { empresas: [], inm: [], pro: [], tip: [], eta: [] }
  let cargado = false, cargando = null
  let busqueda = '', busquedaSemi = '', paginaSemi = 1, conDs1 = false
  let industrias = null
  const POR_PAGINA = 24
  const SUBSIDIOS = [['ds19', 'DS19'], ['ds1_t23', 'Solo DS1 T2/T3'], ['ambos', 'DS19 y DS1'], ['ninguno', 'Sin especificar']]
  const ESTADOS = [['activo', 'Disponible', 'v'], ['agotado', 'Agotado', 'r'], ['inactivo', 'Oculto', 'g']]
  const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']

  // ── Utilidades ────────────────────────────────────────────────────────────
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
  const num = v => (v === '' || v == null || Number.isNaN(Number(v))) ? null : Number(v)
  const uf = v => num(v) == null ? '—' : num(v).toLocaleString('es-CL') + ' UF'
  const clp = v => num(v) == null ? '—' : '$' + num(v).toLocaleString('es-CL')
  const esFecha = s => /^\d{4}-\d{2}-\d{2}$/.test(s || '')
  const fecha = s => { if (!esFecha(s)) return s || 'Por confirmar'; const [a, m] = s.split('-'); return `${MESES[Number(m) - 1]} ${a}` }
  const slug = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9\s-]/g, '').trim().replace(/\s+/g, '-')
  const sinTildes = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

  async function api(metodo, ruta, cuerpo) {
    const r = await fetch(ruta, { method: metodo, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${C.token()}` }, body: cuerpo ? JSON.stringify(cuerpo) : undefined })
    if (!r.ok) throw new Error((await r.text()) || `Error ${r.status}`)
    return r.json()
  }

  // ── Datos ─────────────────────────────────────────────────────────────────
  async function cargar() {
    if (cargando) return cargando
    cargando = (async () => {
      const [empresas, inm, pro, tip, eta] = await Promise.all([
        api('GET', '/api/empresas'), api('GET', '/api/inmobiliarias'), api('GET', '/api/proyectos'), api('GET', '/api/tipologias'), api('GET', '/api/etapas'),
      ])
      Object.assign(D, { empresas, inm, pro, tip, eta })
      cargado = true
    })()
    try { await cargando } finally { cargando = null }
  }
  const proyectosDe = id => D.pro.filter(p => String(p.inmobiliaria_id) === String(id))
  const tipsDe = id => D.tip.filter(t => t.proyecto_id === id).sort((a, b) => a.id - b.id)
  const etapasDe = id => D.eta.filter(e => e.proyecto_id === id).sort((a, b) => a.id - b.id)
  const esSemi = p => p.condicion_propiedad === 'semi-nueva'
  const inmSemi = i => { const ps = proyectosDe(i.id); return ps.length > 0 && ps.every(esSemi) }
  const vinculos = t => t.EtapaTipologia || []
  const stockTotal = t => vinculos(t).reduce((n, v) => n + (v.stock || 0), 0)
  // La misma regla que usa el bot (app/services/tipologias_venta.py): activa y con unidades; la que nunca se vinculó a una etapa se mantiene
  const aLaVenta = t => (t.estado || 'activo') === 'activo' && (!vinculos(t).length || stockTotal(t) > 0)
  function ofrecidas(p, tieneDs1) {
    const lista = tipsDe(p.id).filter(aLaVenta)
    if (!p.acepta_ds19 || tieneDs1) return lista
    const generales = lista.filter(t => t.tipo_subsidio !== 'ds1_t23')
    return generales.length ? generales : lista
  }
  const empresaDe = i => D.empresas.find(e => String(e.id) === String(i.empresa_id)) || {}
  const nombreEmpresa = i => empresaDe(i).nombre || i.Empresa?.nombre || ''

  // ── Navegación (con la dirección, para que «atrás» funcione) ───────────────
  const ruta = () => {
    const partes = location.hash.replace(/^#/, '').split('/')
    return partes[0] !== 'inmobiliarias' ? { vista: 'inicio' } : partes[1] === 'i' ? { vista: 'inm', id: partes[2] } : partes[1] === 'p' ? { vista: 'pro', id: partes[2] } : { vista: 'inicio' }
  }
  function ir(destino) {
    const nueva = '#inmobiliarias' + (destino ? '/' + destino : '')
    if (location.hash === nueva) pintar()
    else location.hash = nueva
  }
  const visible = () => C && !C.el.closest('.hidden')

  async function mostrar() {
    if (!location.hash.startsWith('#inmobiliarias')) history.replaceState(null, '', '#inmobiliarias')
    if (!cargado) C.el.innerHTML = '<p class="cat-vacio">Cargando…</p>'
    try { await cargar() } catch (e) { C.el.innerHTML = `<p class="cat-vacio">No se pudo cargar: ${esc(e.message)}</p>`; return }
    pintar()
  }
  function pintar() {
    if (!cargado || !visible()) return
    const r = ruta()
    if (r.vista === 'inm' && D.inm.some(i => String(i.id) === r.id)) return pintarInmobiliaria(D.inm.find(i => String(i.id) === r.id))
    if (r.vista === 'pro' && D.pro.some(p => p.id === r.id)) return pintarProyecto(D.pro.find(p => p.id === r.id))
    pintarInicio()
  }
  function repintar() { const y = window.scrollY; pintar(); window.scrollTo(0, y) }

  // ── Piezas ────────────────────────────────────────────────────────────────
  const logo = i => {
    const e = empresaDe(i), letra = String(i.nombre || '?').replace(/^Inmobiliaria\s+/i, '').charAt(0).toUpperCase()
    return `<span class="cat-logo" style="background:${/^#[0-9a-f]{3,8}$/i.test(e.color_marca || '') ? e.color_marca : '#7c3aed'}">${esc(letra)}</span>`
  }
  const foto = (p, clase = 'cat-foto') => `<div class="${clase}">${p.imagen_url ? `<img src="${esc(p.imagen_url)}" alt="" loading="lazy" onerror="this.remove()">` : '<span>Sin foto</span>'}</div>`
  const chip = (texto, color = '') => `<span class="cat-chip ${color}">${esc(texto)}</span>`
  const migas = (...partes) => `<nav class="cat-migas">${partes.map(([texto, destino]) => destino == null ? `<span>${esc(texto)}</span>` : `<button type="button" data-ir="${esc(destino)}">${esc(texto)}</button>`).join(' / ')}</nav>`
  const boton = (accion, texto, clase = '', datos = '') => `<button type="button" class="cat-btn ${clase}" data-accion="${accion}" ${datos}>${esc(texto)}</button>`

  // ── Vista 1: inmobiliarias ────────────────────────────────────────────────
  function tarjetaInmobiliaria(i) {
    const ps = proyectosDe(i.id)
    let cuerpo
    if (inmSemi(i)) {
      cuerpo = `<div class="cat-cifras"><div><b>${ps.length}</b><span>propiedades</span></div><div><b>${ps.filter(p => p.activo !== false).length}</b><span>publicadas</span></div></div>
        <div class="cat-chips">${chip('Se actualizan solas desde Buydepa', 'gris')}</div>`
    } else {
      const ts = ps.flatMap(p => tipsDe(p.id)), sinFoto = ps.filter(p => !p.imagen_url).length
      const sinUnidades = ps.filter(p => tipsDe(p.id).length && !tipsDe(p.id).some(aLaVenta)).length
      cuerpo = `<div class="cat-cifras"><div><b>${ps.length}</b><span>proyectos</span></div><div><b>${ts.filter(aLaVenta).length}</b><span>tipologías a la venta</span></div></div>
        <div class="cat-chips">${!ps.length ? chip('Sin proyectos', 'gris') : ''}${sinFoto ? chip(`${sinFoto} sin foto`, 'ambar') : ''}${sinUnidades ? chip(`${sinUnidades} sin unidades`, 'rojo') : ''}${ps.length && !sinFoto && !sinUnidades ? chip('Todo al día', 'verde') : ''}</div>`
    }
    return `<button type="button" class="cat-carta cat-pulsable" data-ir="i/${esc(i.id)}"><div class="cat-dentro">
      <div class="cat-encabezado">${logo(i)}<div><h3>${esc(i.nombre)}</h3><p>${esc(nombreEmpresa(i))}</p></div></div>${cuerpo}</div></button>`
  }
  function resultados() {
    const q = sinTildes(busqueda.trim())
    const inms = D.inm.filter(i => !q || sinTildes(`${i.nombre} ${nombreEmpresa(i)} ${proyectosDe(i.id).map(p => p.nombre).join(' ')}`).includes(q))
      .sort((a, b) => inmSemi(a) - inmSemi(b) || (proyectosDe(b.id).length > 0) - (proyectosDe(a.id).length > 0) || a.nombre.localeCompare(b.nombre, 'es'))
    const pros = q ? D.pro.filter(p => sinTildes(`${p.nombre} ${p.ubicacion || ''}`).includes(q)).slice(0, 12) : []
    return `${pros.length ? `<p class="cat-subtitulo">Proyectos que coinciden</p><div class="cat-chips">${pros.map(p => `<button type="button" class="cat-btn" data-ir="p/${esc(p.id)}">${esc(p.nombre)}</button>`).join('')}</div>` : ''}
      <div class="cat-rejilla">${inms.map(tarjetaInmobiliaria).join('') || '<p class="cat-vacio">Nada coincide con la búsqueda.</p>'}</div>`
  }
  function pintarInicio() {
    C.el.innerHTML = `<div class="cat-barra"><h2>Inmobiliarias</h2><div class="cat-acciones">
        <input class="cat-buscar" type="search" data-buscar="inicio" placeholder="Buscar inmobiliaria o proyecto…" value="${esc(busqueda)}" aria-label="Buscar inmobiliaria o proyecto">
        ${boton('actualizar', 'Actualizar')}${boton('nueva-empresa', '+ Empresa')}${boton('nueva-inm', '+ Nueva inmobiliaria', 'p')}</div></div>
      <div id="cat-resultados">${resultados()}</div>`
  }

  // ── Vista 2: proyectos de una inmobiliaria ────────────────────────────────
  function tarjetaProyecto(p) {
    const ts = tipsDe(p.id), venta = ts.filter(aLaVenta), e = etapasDe(p.id)[0]
    const entrega = e?.fecha_entrega ? (/entrega/i.test(e.fecha_entrega) ? e.fecha_entrega : `Entrega ${fecha(e.fecha_entrega)}`) : ''
    return `<button type="button" class="cat-carta cat-pulsable" data-ir="p/${esc(p.id)}">${foto(p)}<div class="cat-dentro">
      <div class="cat-titulo-linea"><h3>${esc(p.nombre)}</h3>${p.activo === false ? chip('Oculto', 'gris') : chip('Activo', 'verde')}</div>
      <p>${esc(p.ubicacion || 'Sin dirección')}</p>
      <div class="cat-chips">${p.acepta_ds19 ? chip('DS19') : ''}${p.acepta_ds1_t23 ? chip('DS1 T2/T3') : ''}${chip(`${venta.length} de ${ts.length} tipologías a la venta`, venta.length || !ts.length ? 'gris' : 'rojo')}${entrega ? chip(entrega, 'gris') : ''}</div>
    </div></button>`
  }
  function listaSemi(i) {
    const q = sinTildes(busquedaSemi.trim())
    const ps = proyectosDe(i.id).filter(p => !q || sinTildes(`${p.nombre} ${p.ubicacion || ''}`).includes(q))
    const paginas = Math.max(1, Math.ceil(ps.length / POR_PAGINA))
    paginaSemi = Math.min(paginaSemi, paginas)
    return `<div class="cat-rejilla">${ps.slice((paginaSemi - 1) * POR_PAGINA, paginaSemi * POR_PAGINA).map(tarjetaProyecto).join('') || '<p class="cat-vacio">Nada coincide con la búsqueda.</p>'}</div>
      <div class="cat-paginas">${boton('pagina', '← Anterior', '', `data-paso="-1" ${paginaSemi <= 1 ? 'disabled' : ''}`)}<span>Página ${paginaSemi} de ${paginas} · ${ps.length} propiedades</span>${boton('pagina', 'Siguiente →', '', `data-paso="1" ${paginaSemi >= paginas ? 'disabled' : ''}`)}</div>`
  }
  function pintarInmobiliaria(i) {
    const semi = inmSemi(i), ps = proyectosDe(i.id)
    C.el.innerHTML = `${migas(['Inmobiliarias', ''], [i.nombre, null])}
      <div class="cat-barra"><div class="cat-encabezado">${logo(i)}<div><h2>${esc(i.nombre)}</h2><p>${esc(nombreEmpresa(i))}</p></div></div>
        <div class="cat-acciones">${semi ? `<input class="cat-buscar" type="search" data-buscar="semi" placeholder="Buscar propiedad por nombre o comuna…" value="${esc(busquedaSemi)}" aria-label="Buscar propiedad">`
          : `${boton('editar-inm', 'Editar inmobiliaria', '', `data-id="${esc(i.id)}"`)}${boton('nuevo-proyecto', '+ Nuevo proyecto', 'p', `data-id="${esc(i.id)}"`)}`}</div></div>
      ${semi ? '<p class="cat-nota">Estas propiedades las trae Buydepa y se actualizan solas: aquí son solo de consulta.</p><div id="cat-resultados">' + listaSemi(i) + '</div>'
        : `<div class="cat-rejilla">${ps.map(tarjetaProyecto).join('') || '<p class="cat-vacio">Todavía no tiene proyectos. Crea el primero con «+ Nuevo proyecto».</p>'}</div>`}`
  }

  // ── Vista 3: ficha del proyecto ───────────────────────────────────────────
  function filaTipologia(t, etapas, soloLectura) {
    const estado = t.estado || 'activo'
    const celdas = etapas.map(e => {
      const v = vinculos(t).find(x => String(x.Etapa?.id) === String(e.id))
      if (soloLectura) return `<td>${v ? v.stock : '—'}</td>`
      return `<td><span class="cat-paso">
        <button type="button" data-accion="stock" data-tip="${esc(t.id)}" data-eta="${esc(e.id)}" data-paso="-1" aria-label="Quitar una unidad">−</button>
        <input type="number" min="0" inputmode="numeric" data-campo="stock" data-tip="${esc(t.id)}" data-eta="${esc(e.id)}" value="${v ? esc(v.stock) : ''}" placeholder="—" aria-label="Unidades de ${esc(t.nombre)} en ${esc(e.nombre)}">
        <button type="button" data-accion="stock" data-tip="${esc(t.id)}" data-eta="${esc(e.id)}" data-paso="1" aria-label="Sumar una unidad">+</button></span></td>`
    }).join('')
    const distribucion = `${t.dormitorios ?? '—'}D / ${t.banos ?? '—'}B${t.superficie_util_m2 ? ` · ${String(t.superficie_util_m2).replace('.', ',')} m²` : ''}`
    if (soloLectura) return `<tr><td><b>${esc(t.nombre)}</b></td><td>${esc(distribucion)}</td><td>${esc(uf(t.valor_uf))}</td><td>—</td>${celdas}<td>${esc((ESTADOS.find(x => x[0] === estado) || ['', estado])[1])}</td><td></td></tr>`
    return `<tr class="${aLaVenta(t) ? '' : 'apagada'}">
      <td><b>${esc(t.nombre)}</b></td><td>${esc(distribucion)}</td>
      <td><input class="cat-n" type="number" step="0.1" min="0" data-campo="valor_uf" data-tip="${esc(t.id)}" value="${esc(t.valor_uf ?? '')}" aria-label="Precio en UF de ${esc(t.nombre)}"></td>
      <td><select data-campo="tipo_subsidio" data-tip="${esc(t.id)}" aria-label="Subsidio de ${esc(t.nombre)}">${SUBSIDIOS.map(([v, n]) => `<option value="${v}"${(t.tipo_subsidio || 'ninguno') === v ? ' selected' : ''}>${n}</option>`).join('')}</select></td>
      ${celdas}
      <td><span class="cat-tramo">${ESTADOS.map(([v, n, c]) => `<button type="button" data-accion="estado" data-tip="${esc(t.id)}" data-valor="${v}" class="${estado === v ? 'on ' + c : ''}" aria-pressed="${estado === v}">${n}</button>`).join('')}</span></td>
      <td>${boton('editar-tip', 'Editar', 'chico', `data-tip="${esc(t.id)}"`)}</td></tr>`
  }
  function globoBot(p) {
    const lista = ofrecidas(p, conDs1)
    return lista.length ? lista.map(t => `<div>• ${esc(t.nombre)} → ${esc(t.dormitorios ?? '?')}D/${esc(t.banos ?? '?')}B · ${esc(uf(t.valor_uf))}</div>`).join('') : 'No hay unidades a la venta: el bot no ofrece precios.'
  }
  function pintarProyecto(p) {
    const i = D.inm.find(x => String(x.id) === String(p.inmobiliaria_id)) || { id: '', nombre: 'Sin inmobiliaria' }
    const ro = esSemi(p), ts = tipsDe(p.id), es = etapasDe(p.id)
    const dato = (nombre, valor) => `<div class="cat-campo"><span>${esc(nombre)}</span><b>${esc(valor)}</b></div>`
    C.el.innerHTML = `${migas(['Inmobiliarias', ''], [i.nombre, i.id === '' ? null : `i/${i.id}`], [p.nombre, null])}
      <div class="cat-barra"><div class="cat-encabezado">${foto(p, 'cat-mini')}<div><h2>${esc(p.nombre)}</h2><p>${esc(p.ubicacion || 'Sin dirección')}</p></div></div>
        <div class="cat-acciones">${p.activo === false ? chip('Oculto', 'gris') : chip('Activo', 'verde')}${ro ? chip('Solo consulta', 'ambar') : `${boton('foto', 'Cambiar foto')}<input type="file" accept="image/*" data-campo="foto" class="cat-oculto">${boton('editar-proyecto', 'Editar datos del proyecto', 'p')}`}</div></div>
      ${ro ? '<p class="cat-nota">Esta propiedad la trae Buydepa y se actualiza sola.</p>' : ''}
      <section class="cat-carta"><div class="cat-dentro cat-titulo-linea"><div><h3>Tipologías y stock</h3><p>${ro ? '' : 'Precio, subsidio, unidades y estado se guardan al cambiarlos.'}</p></div>${ro ? '' : boton('nueva-tip', '+ Tipología')}</div>
        ${ts.length ? `<div class="cat-scroll"><table><thead><tr><th>Tipología</th><th>Distribución</th><th>Precio (UF)</th><th>Subsidio</th>${es.map(e => `<th>Unidades · ${esc(e.nombre)}</th>`).join('')}<th>Estado</th><th></th></tr></thead>
          <tbody>${ts.map(t => filaTipologia(t, es, ro)).join('')}</tbody></table></div>` : '<p class="cat-vacio">Sin tipologías todavía.</p>'}
        ${ts.length && !es.length && !ro ? '<p class="cat-nota cat-dentro">Crea una etapa para poder cargar las unidades.</p>' : ''}</section>
      <div class="cat-dos"><div>
        <div class="cat-titulo-linea"><h3>Etapas</h3>${ro ? '' : boton('nueva-etapa', '+ Etapa')}</div>
        <div class="cat-rejilla chica">${es.map(e => `<div class="cat-carta"><div class="cat-dentro"><div class="cat-titulo-linea"><h3>${esc(e.nombre || 'Etapa')}</h3>${ro ? '' : boton('editar-etapa', 'Editar', 'chico', `data-eta="${esc(e.id)}"`)}</div>
          ${dato('Entrega', fecha(e.fecha_entrega))}${dato('Tipo', e.estado === 'entrega_inmediata' ? 'Entrega inmediata' : 'Entrega futura')}${dato('Ahorro', e.tipo_ahorro === 'cuotas' && e.num_cuotas ? `${e.num_cuotas} cuotas` : 'Pago único')}</div></div>`).join('') || '<p class="cat-vacio">Sin etapas todavía.</p>'}</div>
        <div class="cat-carta"><div class="cat-dentro"><div class="cat-titulo-linea"><h3>Condiciones</h3>${ro ? '' : boton('editar-proyecto', 'Editar', 'chico')}</div>
          ${dato('Subsidios', [p.acepta_ds19 && 'DS19', p.acepta_ds1_t23 && 'DS1 T2/T3'].filter(Boolean).join(' y ') || 'No acepta')}
          ${dato('Ahorro mínimo', uf(p.ahorro_minimo_uf))}${dato('Reserva', p.valor_reserva_clp ? clp(p.valor_reserva_clp) : uf(p.valor_reserva_uf))}
          ${dato('Estacionamiento', uf(p.valor_estacionamiento_uf) + (p.estacionamiento_obligatorio ? ' (obligatorio)' : ''))}
          ${'valor_bodega_uf' in p ? dato('Bodega', uf(p.valor_bodega_uf)) : ''}${dato('Sala piloto', p.tiene_piloto ? 'Sí' : 'No')}
          <p class="cat-subtitulo">Notas (las lee el bot)</p><p class="cat-notas">${esc(p.notas || 'Sin notas')}</p></div></div>
      </div>
      <div class="cat-carta"><div class="cat-dentro"><h3>Así lo ofrece el bot</h3><p>Cambia al instante según lo que edites.</p>
        ${p.acepta_ds19 ? `<span class="cat-tramo"><button type="button" data-accion="bot" data-valor="no" class="${conDs1 ? '' : 'on g'}">Cliente sin DS1</button><button type="button" data-accion="bot" data-valor="si" class="${conDs1 ? 'on g' : ''}">Cliente con DS1</button></span>` : ''}
        <div class="cat-globo">${globoBot(p)}</div></div></div></div>`
  }

  // ── Guardar cambios en línea ──────────────────────────────────────────────
  // Una cola por dato: los cambios seguidos llegan a la base en orden y el último es el que queda.
  const colas = new Map()
  function enCola(clave, tarea) {
    const sigue = (colas.get(clave) || Promise.resolve()).then(tarea)
    colas.set(clave, sigue.catch(() => {}))
    return sigue
  }
  async function cambiarTipologia(id, campo, valor) {
    const t = D.tip.find(x => String(x.id) === String(id))
    if (!t) return
    const antes = t[campo]
    t[campo] = valor
    repintar()
    try { await enCola(`t${id}.${campo}`, () => api('PATCH', `/api/tipologias/${t.id}`, { [campo]: valor })); C.toast('Guardado') }
    catch (e) { t[campo] = antes; repintar(); C.toast('No se pudo guardar: ' + e.message, 'error') }
  }
  // Las unidades nunca se borran al llegar a 0: sin el dato de stock el bot volvería a ofrecer el departamento
  async function cambiarStock(tipId, etaId, valor) {
    const t = D.tip.find(x => String(x.id) === String(tipId)), etapa = D.eta.find(x => String(x.id) === String(etaId))
    if (!t || !etapa) return
    valor = Math.max(0, Math.floor(Number(valor) || 0))
    t.EtapaTipologia = vinculos(t)
    let v = t.EtapaTipologia.find(x => String(x.Etapa?.id) === String(etaId))
    const antes = v ? v.stock : null
    if (!v) { v = { id: null, stock: valor, Etapa: { id: etapa.id, nombre: etapa.nombre } }; t.EtapaTipologia.push(v) }
    v.stock = valor
    repintar()
    try {
      await enCola(`s${tipId}.${etaId}`, async () => {
        if (v.id) return api('PATCH', `/api/etapa-tipologia/${v.id}`, { stock: v.stock })
        const creado = await api('POST', '/api/etapa-tipologia', { etapa_id: etapa.id, tipologia_id: t.id, stock: v.stock })
        v.id = creado.id
      })
      C.toast('Guardado')
    } catch (e) {
      if (antes == null) t.EtapaTipologia = t.EtapaTipologia.filter(x => x !== v)
      else v.stock = antes
      repintar()
      C.toast('No se pudo guardar: ' + e.message, 'error')
    }
  }

  // ── Formularios ───────────────────────────────────────────────────────────
  function cerrarFormulario() { document.getElementById('cat-modal')?.remove() }
  /* campos: {id, etiqueta, tipo: text|number|select|checkbox|textarea|date|file|color|titulo, valor, opciones, ayuda, ancho} */
  function formulario({ titulo, campos, textoGuardar = 'Guardar', alGuardar, eliminar, alMontar }) {
    cerrarFormulario()
    const control = f => {
      const comun = `id="cat-f-${f.id}" data-f="${f.id}"`
      if (f.tipo === 'select') return `<select ${comun}>${f.opciones.map(([v, n]) => `<option value="${esc(v)}"${String(f.valor ?? '') === String(v) ? ' selected' : ''}>${esc(n)}</option>`).join('')}</select>`
      if (f.tipo === 'textarea') return `<textarea ${comun} rows="5">${esc(f.valor || '')}</textarea>`
      if (f.tipo === 'file') return `<input ${comun} type="file" accept="image/*">`
      const paso = f.tipo === 'number' ? ' step="any" min="0"' : ''
      return `<input ${comun} type="${f.tipo || 'text'}"${paso} value="${esc(f.valor ?? '')}" placeholder="${esc(f.ejemplo || '')}">`
    }
    const caja = document.createElement('div')
    caja.id = 'cat-modal'
    caja.innerHTML = `<div class="cat-ventana" role="dialog" aria-modal="true" aria-label="${esc(titulo)}">
      <header><h3>${esc(titulo)}</h3><button type="button" data-cerrar aria-label="Cerrar">✕</button></header>
      <form>${campos.map(f => f.tipo === 'titulo' ? `<p class="cat-subtitulo ancho">${esc(f.etiqueta)}</p>`
        : f.tipo === 'checkbox' ? `<label class="cat-marca"><input type="checkbox" id="cat-f-${f.id}" data-f="${f.id}"${f.valor ? ' checked' : ''}> ${esc(f.etiqueta)}</label>`
        : `<label class="${f.ancho ? 'ancho' : ''}"><span>${esc(f.etiqueta)}</span>${control(f)}${f.ayuda ? `<small>${esc(f.ayuda)}</small>` : ''}</label>`).join('')}
        <p class="cat-error cat-oculto ancho" role="alert"></p></form>
      <footer>${eliminar ? '<button type="button" class="cat-btn peligro" data-eliminar>Eliminar</button>' : ''}<span></span><button type="button" class="cat-btn" data-cerrar>Cancelar</button><button type="button" class="cat-btn p" data-guardar>${esc(textoGuardar)}</button></footer></div>`
    C.el.appendChild(caja)
    const form = caja.querySelector('form'), error = caja.querySelector('.cat-error'), guardar = caja.querySelector('[data-guardar]')
    const leer = () => Object.fromEntries([...form.querySelectorAll('[data-f]')].map(x => [x.dataset.f, x.type === 'checkbox' ? x.checked : x.type === 'file' ? x.files[0] || null : x.value]))
    const fallar = m => { error.textContent = m; error.classList.remove('cat-oculto') }
    caja.addEventListener('click', ev => {
      if (ev.target === caja || ev.target.closest('[data-cerrar]')) cerrarFormulario()
      else if (ev.target.closest('[data-guardar]')) enviar()
      else if (ev.target.closest('[data-eliminar]')) eliminar()
    })
    form.addEventListener('submit', ev => { ev.preventDefault(); enviar() })
    async function enviar() {
      if (guardar.disabled) return
      guardar.disabled = true; guardar.textContent = 'Guardando…'
      try { await alGuardar(leer(), fallar) } catch (e) { fallar(e.message) }
      guardar.disabled = false; guardar.textContent = textoGuardar
    }
    alMontar?.(form)
    form.querySelector('input:not([type=checkbox]):not([type=file]), select, textarea')?.focus()
  }
  async function guardado(mensaje) { cerrarFormulario(); await cargar(); pintar(); C.toast(mensaje) }

  async function formEmpresa() {
    if (!industrias) { try { industrias = await api('GET', '/api/industrias') } catch (e) { industrias = [] } }
    formulario({
      titulo: 'Nueva empresa', textoGuardar: 'Crear empresa',
      campos: [{ id: 'nombre', etiqueta: 'Nombre *', ancho: true }, { id: 'slug', etiqueta: 'Identificador único', ancho: true },
        { id: 'industria_id', etiqueta: 'Industria', tipo: 'select', opciones: [['', 'Sin especificar'], ...industrias.map(x => [x.id, x.nombre])] },
        { id: 'color_marca', etiqueta: 'Color', tipo: 'color', valor: '#7c3aed' }, { id: 'logo_url', etiqueta: 'Logo (dirección, opcional)', ancho: true }],
      alMontar: form => { let tocado = false; const n = form.querySelector('[data-f=nombre]'), s = form.querySelector('[data-f=slug]'); s.addEventListener('input', () => { tocado = true }); n.addEventListener('input', () => { if (!tocado) s.value = slug(n.value) }) },
      alGuardar: async (v, fallar) => {
        if (!v.nombre.trim()) return fallar('El nombre es obligatorio')
        await api('POST', '/api/empresas', { ...v, nombre: v.nombre.trim(), industria_id: v.industria_id || null, logo_url: v.logo_url.trim() })
        await guardado('Empresa creada')
      },
    })
  }
  function formInmobiliaria(i) {
    formulario({
      titulo: i ? 'Editar inmobiliaria' : 'Nueva inmobiliaria',
      campos: [{ id: 'nombre', etiqueta: 'Nombre *', valor: i?.nombre, ancho: true },
        ...(i ? [] : [{ id: 'empresa_id', etiqueta: 'Empresa *', tipo: 'select', ancho: true, opciones: [['', 'Elige la empresa…'], ...D.empresas.map(e => [e.id, e.nombre])] }])],
      alGuardar: async (v, fallar) => {
        if (!v.nombre.trim()) return fallar('El nombre es obligatorio')
        if (i) await api('PATCH', `/api/inmobiliarias/${i.id}`, { nombre: v.nombre.trim() })
        else {
          if (!v.empresa_id) return fallar('Elige la empresa')
          await api('POST', '/api/inmobiliarias', { nombre: v.nombre.trim(), empresa_id: v.empresa_id })
        }
        await guardado(i ? 'Inmobiliaria actualizada' : 'Inmobiliaria creada')
      },
    })
  }
  async function subirImagen(archivo) {
    if (archivo.size > 3 * 1024 * 1024) throw new Error('La imagen debe pesar menos de 3 MB')
    const cuerpo = new FormData()
    cuerpo.append('file', archivo)
    const r = await fetch('/api/proyectos/upload-imagen', { method: 'POST', headers: { Authorization: `Bearer ${C.token()}` }, body: cuerpo })
    if (!r.ok) throw new Error(await r.text())
    return (await r.json()).imagen_url
  }
  function formProyecto(p, inmobiliariaId) {
    const conBodega = D.pro.some(x => 'valor_bodega_uf' in x)          // la columna puede no existir todavía en la base
    const n = (id, etiqueta, ejemplo) => ({ id, etiqueta, ejemplo, tipo: 'number', valor: p?.[id] })
    formulario({
      titulo: p ? 'Editar datos del proyecto' : 'Nuevo proyecto', textoGuardar: p ? 'Guardar' : 'Crear proyecto',
      campos: [{ id: 'nombre', etiqueta: 'Nombre *', valor: p?.nombre, ancho: true }, { id: 'codigo', etiqueta: 'Código *', valor: p?.codigo }, { id: 'ubicacion', etiqueta: 'Ubicación', valor: p?.ubicacion, ejemplo: 'Calle, comuna, región' },
        ...(p ? [] : [{ id: 'imagen', etiqueta: 'Foto (máx. 3 MB)', tipo: 'file', ancho: true }]),
        { tipo: 'titulo', etiqueta: 'Subsidios' }, { id: 'acepta_ds19', etiqueta: 'Acepta DS19', tipo: 'checkbox', valor: p?.acepta_ds19 }, { id: 'acepta_ds1_t23', etiqueta: 'Acepta DS1 Tramo 2 y 3', tipo: 'checkbox', valor: p?.acepta_ds1_t23 },
        { tipo: 'titulo', etiqueta: 'Valores' }, n('ahorro_minimo_uf', 'Ahorro mínimo (UF)', '50'), n('valor_reserva_clp', 'Reserva (pesos)', '500000'), n('valor_reserva_uf', 'Reserva (UF)'), n('valor_estacionamiento_uf', 'Estacionamiento (UF)'),
        ...(conBodega ? [n('valor_bodega_uf', 'Bodega (UF)', 'Vacío = sin bodega')] : []),
        { id: 'estacionamiento_obligatorio', etiqueta: 'Estacionamiento obligatorio', tipo: 'checkbox', valor: p?.estacionamiento_obligatorio }, { id: 'tiene_piloto', etiqueta: 'Sala piloto', tipo: 'checkbox', valor: p?.tiene_piloto },
        { id: 'notas', etiqueta: 'Notas internas (las lee el bot)', tipo: 'textarea', valor: p?.notas, ancho: true }],
      alMontar: form => { if (p) return; const nombre = form.querySelector('[data-f=nombre]'), codigo = form.querySelector('[data-f=codigo]'); nombre.addEventListener('input', () => { codigo.value = slug(nombre.value) }) },
      alGuardar: async (v, fallar) => {
        if (!v.nombre.trim() || !v.codigo.trim()) return fallar('El nombre y el código son obligatorios')
        const { imagen, ...datos } = v
        for (const k of ['ahorro_minimo_uf', 'valor_reserva_clp', 'valor_reserva_uf', 'valor_estacionamiento_uf', 'valor_bodega_uf']) if (k in datos) datos[k] = num(datos[k])
        Object.assign(datos, { nombre: datos.nombre.trim(), codigo: datos.codigo.trim(), ubicacion: datos.ubicacion.trim(), notas: datos.notas.trim() || null })
        if (p) { await api('PATCH', `/api/proyectos/${p.id}`, datos); await guardado('Proyecto actualizado'); return }
        if (imagen) datos.imagen_url = await subirImagen(imagen)
        const creado = await api('POST', '/api/proyectos', { ...datos, inmobiliaria_id: Number(inmobiliariaId) })
        await guardado('Proyecto creado: agrega su etapa y sus tipologías')
        ir(`p/${creado.id}`)
      },
    })
  }
  function formTipologia(p, t) {
    const etapas = etapasDe(p.id)
    const n = (id, etiqueta) => ({ id, etiqueta, tipo: 'number', valor: t?.[id] })
    formulario({
      titulo: t ? 'Editar tipología' : 'Nueva tipología',
      campos: [{ id: 'nombre', etiqueta: 'Nombre *', valor: t?.nombre, ancho: true, ejemplo: '2D/1B' }, n('dormitorios', 'Dormitorios'), n('banos', 'Baños'), n('superficie_util_m2', 'Superficie útil (m²)'), n('terreno_m2', 'Terreno (m²)'),
        n('valor_uf', 'Valor propiedad (UF)'), n('monto_subsidio', 'Monto subsidio (UF)'),
        { id: 'tipo_subsidio', etiqueta: 'Tipo de subsidio', tipo: 'select', opciones: SUBSIDIOS, valor: t?.tipo_subsidio || 'ninguno' },
        { id: 'estado', etiqueta: 'Estado', tipo: 'select', opciones: ESTADOS.map(([v, nombre]) => [v, nombre]), valor: t?.estado || 'activo' },
        { ...n('cuotas_ahorro', 'Cuotas de ahorro'), ayuda: '0 = regalo · 1 = pago único · más de 1 = n° de cuotas' },
        ...(!t && etapas.length ? [{ tipo: 'titulo', etiqueta: 'Unidades por etapa' }, ...etapas.map(e => ({ id: `stock_${e.id}`, etiqueta: e.nombre, tipo: 'number' }))] : [])],
      eliminar: t ? () => borrar(`/api/tipologias/${t.id}`, `¿Eliminar la tipología «${t.nombre}»? Si solo se acabaron las unidades, mejor márcala «Agotado».`, 'Tipología eliminada') : null,
      alGuardar: async (v, fallar) => {
        if (!v.nombre.trim()) return fallar('El nombre es obligatorio')
        const datos = { nombre: v.nombre.trim(), tipo_subsidio: v.tipo_subsidio, estado: v.estado }
        for (const k of ['dormitorios', 'banos', 'superficie_util_m2', 'terreno_m2', 'valor_uf', 'monto_subsidio', 'cuotas_ahorro']) datos[k] = num(v[k])
        if (t) { await api('PATCH', `/api/tipologias/${t.id}`, datos); await guardado('Tipología actualizada'); return }
        const creada = await api('POST', '/api/tipologias', { ...datos, proyecto_id: p.id })
        for (const e of etapas) {
          const stock = num(v[`stock_${e.id}`])
          if (stock != null) await api('POST', '/api/etapa-tipologia', { etapa_id: e.id, tipologia_id: creada.id, stock })
        }
        await guardado('Tipología creada')
      },
    })
  }
  function formEtapa(p, e) {
    formulario({
      titulo: e ? 'Editar etapa' : 'Nueva etapa',
      campos: [{ id: 'nombre', etiqueta: 'Nombre *', valor: e?.nombre ?? `Etapa ${etapasDe(p.id).length + 1}`, ancho: true },
        { id: 'estado', etiqueta: 'Tipo de entrega', tipo: 'select', valor: e?.estado || 'entrega_futura', opciones: [['entrega_futura', 'Futura'], ['entrega_inmediata', 'Inmediata']] },
        { id: 'fecha_entrega', etiqueta: 'Fecha de entrega', valor: e?.fecha_entrega, tipo: !e?.fecha_entrega || esFecha(e.fecha_entrega) ? 'date' : 'text' },          // un texto («Entrega inmediata») no se pierde
        { id: 'tipo_ahorro', etiqueta: 'Modalidad de ahorro', tipo: 'select', valor: e?.tipo_ahorro || 'unico', opciones: [['unico', 'Pago único'], ['cuotas', 'En cuotas']] },
        { id: 'num_cuotas', etiqueta: 'N° de cuotas (si es en cuotas)', tipo: 'number', valor: e?.num_cuotas }],
      eliminar: e ? () => borrar(`/api/etapas/${e.id}`, `¿Eliminar la etapa «${e.nombre}»? Se borran también sus unidades por tipología.`, 'Etapa eliminada') : null,
      alGuardar: async (v, fallar) => {
        if (!v.nombre.trim()) return fallar('El nombre es obligatorio')
        const cuotas = v.estado === 'entrega_futura' && v.tipo_ahorro === 'cuotas'
        const datos = { nombre: v.nombre.trim(), estado: v.estado, fecha_entrega: v.fecha_entrega || null, tipo_ahorro: cuotas ? 'cuotas' : 'unico', num_cuotas: cuotas ? num(v.num_cuotas) : null }
        if (e) await api('PATCH', `/api/etapas/${e.id}`, datos)
        else await api('POST', '/api/etapas', { ...datos, proyecto_id: p.id })
        await guardado(e ? 'Etapa actualizada' : 'Etapa creada')
      },
    })
  }
  async function borrar(rutaApi, pregunta, mensaje) {
    if (!window.confirm(pregunta)) return
    try { await api('DELETE', rutaApi); await guardado(mensaje) }
    catch (e) { C.toast('No se pudo eliminar: puede tener clientes asignados. Márcala «Agotado» u «Oculto».', 'error') }
  }

  // ── Eventos ───────────────────────────────────────────────────────────────
  const proyectoActual = () => D.pro.find(p => p.id === ruta().id)
  async function alHacerClic(ev) {
    if (ev.target.closest('#cat-modal')) return
    const destino = ev.target.closest('[data-ir]')
    if (destino) { paginaSemi = 1; conDs1 = false; ir(destino.dataset.ir); window.scrollTo(0, 0); return }
    const b = ev.target.closest('[data-accion]')
    if (!b) return
    const { accion, id, tip, eta, paso, valor } = b.dataset, p = proyectoActual()
    if (accion === 'actualizar') { cargado = false; await mostrar(); C.toast('Actualizado') }
    else if (accion === 'nueva-empresa') formEmpresa()
    else if (accion === 'nueva-inm') formInmobiliaria(null)
    else if (accion === 'editar-inm') formInmobiliaria(D.inm.find(i => String(i.id) === id))
    else if (accion === 'nuevo-proyecto') formProyecto(null, id)
    else if (accion === 'pagina') { paginaSemi += Number(paso); document.getElementById('cat-resultados').innerHTML = listaSemi(D.inm.find(i => String(i.id) === ruta().id)) }
    else if (!p) return
    else if (accion === 'bot') { conDs1 = valor === 'si'; repintar() }
    else if (esSemi(p)) return                                                    // lo de Buydepa no se edita
    else if (accion === 'editar-proyecto') formProyecto(p)
    else if (accion === 'foto') C.el.querySelector('input[data-campo=foto]').click()
    else if (accion === 'nueva-tip') formTipologia(p, null)
    else if (accion === 'editar-tip') formTipologia(p, D.tip.find(t => String(t.id) === tip))
    else if (accion === 'nueva-etapa') formEtapa(p, null)
    else if (accion === 'editar-etapa') formEtapa(p, D.eta.find(e => String(e.id) === eta))
    else if (accion === 'estado') cambiarTipologia(tip, 'estado', valor)
    else if (accion === 'stock') {
      const t = D.tip.find(x => String(x.id) === tip), v = t && vinculos(t).find(x => String(x.Etapa?.id) === eta)
      cambiarStock(tip, eta, (v ? v.stock : 0) + Number(paso))
    }
  }
  async function alCambiar(ev) {
    const x = ev.target
    if (x.closest('#cat-modal') || !x.dataset.campo) return
    const { campo, tip, eta } = x.dataset, p = proyectoActual()
    if (!p || esSemi(p)) return
    if (campo === 'stock') { if (x.value !== '') cambiarStock(tip, eta, x.value) }
    else if (campo === 'valor_uf') cambiarTipologia(tip, campo, num(x.value))
    else if (campo === 'tipo_subsidio') cambiarTipologia(tip, campo, x.value)
    else if (campo === 'foto' && x.files[0]) {
      try {
        C.toast('Subiendo la foto…')
        await api('PATCH', `/api/proyectos/${p.id}`, { imagen_url: await subirImagen(x.files[0]) })
        await guardado('Foto actualizada')
      } catch (e) { C.toast('No se pudo cambiar la foto: ' + e.message, 'error') }
    }
  }
  function alEscribir(ev) {
    const x = ev.target
    if (x.dataset.buscar === 'inicio') { busqueda = x.value; document.getElementById('cat-resultados').innerHTML = resultados() }
    else if (x.dataset.buscar === 'semi') { busquedaSemi = x.value; paginaSemi = 1; document.getElementById('cat-resultados').innerHTML = listaSemi(D.inm.find(i => String(i.id) === ruta().id)) }
  }

  window.Catalogo = {
    montar(el, opciones) {
      if (C) return
      C = { el, ...opciones }
      el.classList.add('cat')
      el.addEventListener('click', alHacerClic)
      el.addEventListener('change', alCambiar)
      el.addEventListener('input', alEscribir)
      window.addEventListener('hashchange', () => { cerrarFormulario(); pintar() })
      document.addEventListener('keydown', ev => { if (ev.key === 'Escape') cerrarFormulario() })
    },
    mostrar,
  }
})()
