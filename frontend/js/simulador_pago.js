/* Simulador de pago de la ficha de una vivienda semi-nueva (frontend/proyecto.html). Función pura, sin pantalla.
 * Usa las MISMAS fórmulas de la calculadora de crédito del CRM (calculos_credito.js: sistema francés, tasa anual efectiva). Todo en UF.
 * El pie se reparte en una parte al contado y otra que financia Buydepa: contado = 100 % − crédito del banco − parte financiada, sin bajar del mínimo al contado. */
(function (raiz) {
  'use strict'
  const C = raiz.CalculosCredito || (typeof require === 'function' ? require('./calculos_credito.js') : null)
  const PARTE_DEL_SUELDO = 0.25                     // el pago mensual no debería pasar del 25 % del sueldo
  const entre = (v, min, max) => Math.min(max, Math.max(min, Number.isFinite(v) ? v : min))
  const r2 = v => Math.round(v * 100) / 100

  function repartir(e) {
    const creditoPct = entre(Number(e.creditoPct), 50, 90), contadoMin = Number(e.contadoMinPct) || 0
    const maximo = e.cuotas > 0 ? Math.max(0, r2(Math.min(Number(e.financiadoMaxPct) || 0, 100 - creditoPct - contadoMin))) : 0
    const financiadoPct = entre(Number(e.financiadoPct), 0, maximo)
    return { creditoPct, financiadoPct, financiadoMaximo: maximo, contadoPct: r2(100 - creditoPct - financiadoPct) }
  }

  function simular(e) {
    const precio = Math.max(0, Number(e.precioUF) || 0), partes = repartir(e)
    const plazo = entre(Math.round(Number(e.plazoAnios)), 1, 40), tasa = entre(Number(e.teaPct), 0, 30)
    const creditoUF = precio * partes.creditoPct / 100
    const dividendoUF = C.dividendo(creditoUF, C.tasaMensual(tasa), plazo * 12)
    const financiadoUF = precio * partes.financiadoPct / 100
    const cuotas = financiadoUF > 0 ? Math.round(Number(e.cuotas)) : 0
    const cuotaUF = cuotas > 0 ? financiadoUF / cuotas : 0
    const totalUF = dividendoUF + cuotaUF
    return Object.assign(partes, { plazo, tasa, creditoUF, dividendoUF, contadoUF: precio * partes.contadoPct / 100, financiadoUF, cuotas, cuotaUF, totalUF, sueldoUF: totalUF / PARTE_DEL_SUELDO })
  }

  const API = { repartir, simular, PARTE_DEL_SUELDO }
  if (typeof module !== 'undefined' && module.exports) module.exports = API
  else raiz.SimuladorPago = API
})(typeof window !== 'undefined' ? window : globalThis)
