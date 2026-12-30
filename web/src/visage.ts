/* L'anneau des poses et la maille du visage : géométrie seule, partagée par l'écran Identité et la page du téléphone.
   C'est un guide dessiné : rien ici ne regarde une image ni ne valide une pose (identity/pose_challenge.py le fait). */
export interface Pose { cote: 'gauche' | 'droite' | 'haut' | 'bas' | 'face'; texte: string; aide: string; /** degrés visés */ lacet: number; tangage: number; /** premier et dernier trait de son secteur ; le haut passe par zéro */ de: number; a: number }
export interface Trait { forme: 'ellipse' | 'path'; classe: string; attributs: Record<string, string | number> }

const SECTEURS: [RegExp, Pose][] = [
  [/gauche/i, { cote: 'gauche', texte: 'Tournez lentement la tête vers la gauche', aide: 'Suivez la flèche et le mouvement du dessin.', lacet: -30, tangage: 0, de: 30, a: 41 }],
  [/droite/i, { cote: 'droite', texte: 'Tournez lentement la tête vers la droite', aide: 'Suivez la flèche et le mouvement du dessin.', lacet: 30, tangage: 0, de: 6, a: 17 }],
  [/haut/i, { cote: 'haut', texte: 'Levez un peu le menton', aide: 'Un petit mouvement suffit.', lacet: 0, tangage: -16, de: 42, a: 5 }],
  [/bas/i, { cote: 'bas', texte: 'Baissez un peu le menton', aide: 'Un petit mouvement suffit.', lacet: 0, tangage: 16, de: 18, a: 29 }],
]
/** Le visage de face : tout l'anneau, sans côté à suivre. */
export const DE_FACE: Pose = { cote: 'face', texte: 'Gardez la tête droite, bien en face', aide: 'Regardez l’appareil.', lacet: 0, tangage: 0, de: 0, a: 47 }

/** La pose demandée par le serveur (« la GAUCHE », « le HAUT »…). Une pose inconnue garde son nom et prend tout l'anneau. */
export const poseDe = (nom: string): Pose => SECTEURS.find(([mot]) => mot.test(nom))?.[1] ?? { ...DE_FACE, texte: `Tournez la tête vers ${nom}`, aide: '' }

const dans = (i: number, p: Pose) => (p.de <= p.a ? i >= p.de && i <= p.a : i >= p.de || i <= p.a)
/** L'état des 48 traits, du haut et dans le sens des aiguilles d'une montre. */
export const anneau = (faites: Pose[], enCours: Pose | null) => Array.from({ length: 48 }, (_, i) => (faites.some((p) => dans(i, p)) ? 'fait' : enCours && dans(i, enCours) ? 'cours' : 'attente'))

const RAD = Math.PI / 180
const n = (x: number) => Math.round(x * 10) / 10
/** La maille filaire (repère 120 x 120) pour un lacet et un tangage en degrés. */
export function maille(lacet: number, tangage: number): Trait[] {
  const x = 60 + 34 * Math.sin(lacet * RAD) * 0.85, y = 58 + tangage * 0.7, c = Math.cos(lacet * RAD)
  const oeil = (d: number) => `M ${n(x + d * c)} ${n(y)} q ${n(5 * c)} -4 ${n(10 * c)} 0`
  return [
    { forme: 'ellipse', classe: 'tete', attributs: { cx: 60, cy: 60, rx: 34, ry: 44 } },
    ...[0, 1, 2, 3, 4, 5].map((j): Trait => ({ forme: 'ellipse', classe: 'meridien', attributs: { cx: 60, cy: n(60 + tangage * 0.3), rx: n(Math.abs(34 * Math.sin((j * 30 + lacet) * RAD))), ry: 44 } })),
    ...[-60, -30, 0, 30, 60].map((lat): Trait => { const rx = 34 * Math.cos(lat * RAD); return { forme: 'ellipse', classe: 'parallele', attributs: { cx: 60, cy: n(60 + 44 * Math.sin(lat * RAD) * Math.cos(tangage * RAD) + tangage * 0.5), rx: n(rx), ry: n(rx * 0.16 + 1) } } }),
    { forme: 'path', classe: 'repere', attributs: { d: oeil(-17) } },
    { forme: 'path', classe: 'repere', attributs: { d: oeil(7) } },
    { forme: 'path', classe: 'repere', attributs: { d: `M ${n(x)} ${n(y + 4)} L ${n(x - 3 * c)} ${n(y + 17)} L ${n(x + 3 * c)} ${n(y + 17)}` } },
    { forme: 'path', classe: 'repere', attributs: { d: `M ${n(x - 8 * c)} ${n(y + 30)} q ${n(8 * c)} 5 ${n(16 * c)} 0` } },
  ]
}
