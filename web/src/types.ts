export interface Option { value: string; label: string; help?: string }
export type Value = string | number | boolean | string[] | null
export interface Field { key: string; label: string; kind: 'int' | 'float' | 'enum' | 'bool' | 'multi'; options: Option[]; value: Value
  /** `mad` : un montant, saisi en dirhams entiers ; le serveur le convertit pour les règles. */
  unit: 'mad' | null }
export interface Group { label: string; fields: Field[] }
export interface Rule { text: string; check: string; needs: string[] }
export type Verdict = 'eligible' | 'unknown' | 'ineligible'
export interface Session { route: string | null; verified: boolean }

export interface Source { title: string; url: string; date: string }
/** Où déposer la demande ; null = non précisé. */
export type Place = { text: string; source: Source } | null
export interface Kind { value: string; label: string }

export interface Card {
  types: Kind[]; type_note: string
  /** Durée publiée, en mots ; null = non précisée. `credit` : une durée a un sens pour ce type. */
  duree: string | null; credit: boolean; ou_deposer: Place
  id: string; name: string; verdict: Verdict; verdict_label: string; verification: { label: string; official: boolean; notes: string }
  summary: string; terms: string[]; benefits: string[]; unmet: Rule[]; unknown: Rule[]; met: Rule[]; soft: string[]
  documents_published: boolean; documents: { label: string; tag: string }[]; how_to_apply: string; website: string; phone: string; deadline: string
  sources: { title: string; url: string; date: string; reliability: string }[]; last_checked: string
}
export interface ProgrammeView {
  programmes: { id: string; name: string }[]; pick: string; intro: { name: string; summary: string; terms: string[]; documents: string[]; more_documents: boolean }
  groups: Group[]; done: number; total: number; verdict: Verdict; verdict_label: string; card: Card; has_dossier: boolean
}

export interface Question {
  field: string; kind: Field['kind'] | 'province'; unit: 'money' | 'percent' | 'number'; text: string; why: string; options: Option[]; possible: number; number: number
  excluded: { name: string; reason: string }[]
}
export interface Mail { enabled: boolean; subject: string; body: string; status: string | null; detail: string }
export interface GoalResult {
  sort: Option[]; crit: string; pick: number; excluded: { name: string; reason: string; types: Kind[]; duree: string | null }[]; checked_on: string
  autres_voies: { id: string; title: string; text: string; sources: Source[] }[]
  /** Les types présents sur l’écran, avec leur nombre : jamais de type absent. */
  types: (Kind & { count: number })[]
  routes: { name: string; amount: string; cost: string; docs: number; delais: string[]; eligible: boolean; types: Kind[]; duree: string | null; credit: boolean }[]
  duree: Preference
  besoin: Preference & { matched: boolean; others: number; open: boolean }
  lead: { name: string; eligible: boolean; amount: string | null; share: number; need: string; how: string; reasons: string[] } | null
  detail: { name: string; ou_deposer: { name: string; place: Place }[]; reasons: string[]; cost: string; time: string; documents: { label: string; tag: string }[]; mail: Mail } | null
}
/** Ce que la personne cherche : change l’ordre et ce qui est montré d’abord, jamais un verdict. */
export interface Preference { value: string | null; options: Option[] }
export interface GoalView {
  besoin?: Preference; duree?: Preference
  lang: 'fr' | 'en'; stage: 'goal' | 'status' | 'numbers' | 'priority' | 'ask' | 'result'; step: number; can_back: boolean; goal_label: string | null; to_finance: string | null
  options?: Option[]; current?: string | null; question?: Question | null; result?: GoalResult
  numbers?: { company: boolean; hiring: boolean; cost: number | null; own: number | null; age_co: number | null; turn: number | null; jobs: number | null; band: string | null; bands: Option[] }
}

export type Side = 'front' | 'back'
export interface IdentityView {
  route: string | null; consent_text: string; consent: boolean; encrypted: boolean; store: string; minutes: number
  settings: { engine: string; backend: string; cropped: boolean }; engines: string[]; backends: string[]
  live: { captured: Side[]; running: boolean; side: Side | null; error: string }; uploaded: Side[]
  phone: {
    /** Faux : web/dist/telephone.html manque, le téléphone ne peut rien envoyer. */
    built: boolean; taken: boolean; hosts: { ip: string; label: string }[]; host: string; link: string | null; qr: string | null; received: string[]; card_ready: boolean
    ping: string; ping_qr: string | null; firewall: string
  }
  ready: boolean; cards: { side: Side; label: string; found: boolean; ok: boolean; problems: string[] }[] | null; flags: string[]
  mrz: { ok: boolean; failed: string[] } | null; fields: { key: string; label: string; value: string; read: boolean; sure: boolean; note: string }[] | null
  confirmed: boolean; can_compare: boolean; phone_selfie: boolean; face: { score: number; threshold: number; match: boolean; backend: string } | null
  poses: { name: string; result: { ok: boolean; text: string } | null }[]; verified: boolean; decision: unknown
}

export interface Piece { id: string; label: string; help: string; required: boolean; tag: string; file: { name: string; kb: number } | null }
export interface Cv { profile: string; experiences: string; education: string; skills: string; languages: string; tools: string; achievements: string; tips: string[]; reused: boolean }
export interface Snippet { kind: string; label: string; text: string; saved_on: string; current: string }
export interface Desk {
  id: string; name: string; published: boolean; documents: { id: string; label: string; chosen: boolean }[]; missing: number
  groups: { label: string; fields: { key: string; question: string; kind: string; suggestion: string; reused: boolean }[] }[]; can_suggest: boolean; has_suggestions: boolean
  /** Ce qui a été repris d’un texte validé, sans modification depuis. */
  reused: string[]
  cv: Cv | null; balance: { key: string; label: string }[]; pieces: { items: Piece[]; provided: number; total: number; ratio: number; missing_required: number }
  build: { running: boolean; fraction: number; text: string; error: string } | null
  out: { ready: number; total: number; findings: { level: string; text: string }[]; files: string[]; pieces: number } | null
  revue: { possible: boolean; documents: number; modele: boolean; defaut: RevueMode; id: string }
}
export type RevueMode = 'modele' | 'automatique'
export interface RevueRemarque { document: string; severite: 'bloquant' | 'a_revoir' | 'conseil'; texte: string; source: { fiche: string; titre: string; date: string; url: string } | null }
export interface RevueMessage {
  n: number; role: 'redacteur' | 'banquier' | 'verificateur' | 'systeme' | 'resultat'; nom: string; tour: number; texte: string; etiquette: string; outils: string[]; remarques: RevueRemarque[]
  diffs: { document: string; section: string; titre: string; avant: string; apres: string; morceaux: { op: '=' | '-' | '+'; t: string }[] }[]
  controles: { ok: boolean; texte: string }[]; scores: { document: string; nom: string; avant: number; apres: number }[]
}
export interface RevueVue {
  id: string; programme: string; etat: 'en_cours' | 'terminee' | 'arretee' | 'erreur'; decision: 'acceptee' | 'gardee' | 'modifiee' | null; mode: RevueMode; bascule: string; banquier: string
  tour: number; tours_max: number; appels: number; secondes: number; plafond_appel_s: number; plafond_total_s: number; perimee: boolean; avertissements: string[]
  reutilisables: { kind: string; label: string; text: string }[]; evenements: RevueMessage[]
  resultat: { documents: { id: string; nom: string; sections: { id: string; titre: string; avant: string; apres: string }[] }[]; restants: RevueRemarque[]; changes: string[] } | null
}
export interface DossierView {
  verified: boolean; route: string | null; llm: boolean; demo: boolean; available: { id: string; name: string }[]; selected: string[]; known: string[]
  profile: Group[]; desks: Desk[]; snippets: Snippet[]; can_send: boolean; message: string; errors: string[]
}

export interface Step { i: number; tool: string; ok: boolean; label: string; file: string; source: string; error: string }
export interface Missing { label: string; kind: string; options: string[]; hint: string }
/** Une valeur ou une pièce relevée dans le portail, juste avant l’envoi. */
export interface Sent { page: string; nature: 'champ' | 'choix' | 'case' | 'piece'; libelle: string; valeur: string; cache: boolean; titre?: string; taille?: number }
/** Ce qui sera transmis. `empreinte` : l’accord ne vaut que pour cette liste. */
export interface Transmis { liste: Sent[]; ecarts: { libelle: string; valeur: string }[]; recapitulatif: boolean; empreinte: string }
export interface Run {
  running: boolean; policy: string | null; fallback: boolean; count: number; steps: Step[]; pending: { type: 'human' | 'approve'; text: string; transmis: Transmis | null; mail: string | null } | null
  result: {
    status: 'submitted' | 'needs_info' | 'failed' | 'crashed' | 'stopped'; sent?: boolean; steps_done?: number; reference?: string; verified?: boolean; problems?: string[]; mail?: { level: Level; text: string } | null
    missing?: Missing[]; text?: string; log?: string
  } | null
}
export type Level = 'info' | 'warning' | 'error' | 'success'
export interface Counter {
  /** Le statut juridique choisi appelle d’autres questions : l’agent n’est pas parti. */
  more?: boolean
  id: string; name: string; has_form: boolean; verified: boolean; llm: boolean; pieces: { provided: number; total: number; missing_required: string[] }; incomplete: boolean
  form: {
    url: string; mail_ok: boolean; to: string; consent: boolean
    questions: { key: string; question: string; kind: string; options: string[]; hint: string; blank: boolean; value: string }[]
  } | null
  run: Run | null; history: { at: string; reference: string; verified: boolean; documents: number; mail: string }[]
}
export interface PortalView { counters: Counter[]; deliveries: { status: string; programmes: string[]; domain: string; detail: string }[] }
export interface Application {
  programme_id: string; name: string; status: string; status_label: string; outcome: string | null; outcome_label: string; created: string; updated: string
  sent_date: string | null; receipt_number: string | null; expected_response_date: string | null; has_delay: boolean; overdue: boolean; next_action: string; note: string; follow_up: string
}
export interface TrackerView { applications: Application[]; outcomes: Option[]; note_max: number }
export interface HelpView {
  messages: { role: 'user' | 'assistant'; text: string }[]
}
export interface CompareView { counts: Record<Verdict, number>; programmes: Card[] }
