"""Mesures faites dans la page, communes aux parcours : mots coupés, place gardée sous la barre « Arrêter », contraste des exemples dans les champs."""

# les mots écrits sur deux lignes ; un retour après une espace, « _ », « - », « . » ou « / » est normal
COUPES = """(ou) => [...document.querySelectorAll(ou)].flatMap((e) => {
  const mots = [], marche = document.createTreeWalker(e, NodeFilter.SHOW_TEXT)
  for (let n; (n = marche.nextNode());) {
    if (!n.parentElement.checkVisibility({ visibilityProperty: true }) || n.parentElement.closest('.sr, [aria-hidden=true]')) continue
    for (const m of n.data.matchAll(/[^\\s\\u00a0_.\\-\\/@]+/g)) {
      const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length)
      const hauts = [...r.getClientRects()].filter((x) => x.width > 0).map((x) => Math.round(x.top))
      if (hauts.length && Math.max(...hauts) - Math.min(...hauts) > 4) mots.push(m[0])
    }
  }
  return mots
})"""

# les montants (« 1 600 000 ») dont les tranches de chiffres sont sur deux lignes
MONTANTS = COUPES.replace("/[^\\s\\u00a0_.\\-\\/@]+/g", "/\\d{1,3}(?:\\s\\d{3})+(?!\\d)/g")
assert MONTANTS != COUPES

# défilé jusqu'en bas : la barre et le bas du pied de page
BARRE = """() => { window.scrollTo(0, document.documentElement.scrollHeight)
  const b = document.querySelector('.stopbar').getBoundingClientRect(), f = document.querySelector('.foot').getBoundingClientRect()
  return { barre: Math.round(b.height), haut: b.top, pied: f.bottom, garde: parseFloat(getComputedStyle(document.body).paddingBottom) } }"""

# textes visibles dont le contraste avec le premier fond opaque est sous 4,5 (3 à partir de 24 px, ou de 18,66 px en gras)
CONTRASTES = """(ou) => {
  const nombres = (c) => c.match(/[\\d.]+/g).map(Number)
  const l = ([r, g, b]) => [r, g, b].map((v) => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0)
  return [...document.querySelectorAll(ou)].flatMap((r) => [r, ...r.querySelectorAll('*')]).filter((e) => e.checkVisibility({ visibilityProperty: true }) && !e.closest('.sr') && [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim())).flatMap((e) => {
    let f = e, fond; do { fond = nombres(getComputedStyle(f).backgroundColor) } while ((fond[3] ?? 1) < 1 && (f = f.parentElement))
    const s = getComputedStyle(e), px = parseFloat(s.fontSize), [a, b] = [l(nombres(s.color)), l(fond)].sort((x, y) => y - x), ratio = (a + .05) / (b + .05)
    return ratio < (px >= 24 || (px >= 18.66 && s.fontWeight >= 700) ? 3 : 4.5) ? [[e.textContent.trim().slice(0, 40), Math.round(ratio * 100) / 100]] : [] })
}"""

# choix des listes déroulantes plus larges que la place du texte (la flèche prend une vingtaine de pixels)
LISTES = """() => [...document.querySelectorAll('select')].filter((e) => e.checkVisibility()).flatMap((e) => {
  const s = getComputedStyle(e), c = document.createElement('canvas').getContext('2d'); c.font = s.font
  const place = e.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - 20
  return [...e.options].filter((o) => c.measureText(o.text).width > place).map((o) => o.text) })"""

# contraste du texte d'exemple de chaque champ avec son propre fond (WCAG) : ceux sous 4,5
EXEMPLES = """() => {
  const nombres = (c) => c.match(/[\\d.]+/g).map(Number)
  const l = ([r, g, b]) => [r, g, b].map((v) => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0)
  return [...document.querySelectorAll('input[placeholder], textarea[placeholder]')].filter((e) => e.placeholder && e.checkVisibility()).map((e) => {
    const s = getComputedStyle(e, '::placeholder'), fond = nombres(getComputedStyle(e).backgroundColor), encre = nombres(s.color), o = (encre[3] ?? 1) * Number(s.opacity)
    const [a, b] = [l(encre.slice(0, 3).map((v, i) => v * o + fond[i] * (1 - o))), l(fond)].sort((x, y) => y - x)
    return { texte: e.placeholder, ratio: (a + .05) / (b + .05) } })
}"""
