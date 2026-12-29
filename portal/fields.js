/* Guichet Demo: fields, rules and programmes. DEMONSTRATION ONLY: nothing is sent anywhere.
   Works in the browser (window.GD) and in Node (module.exports) so the rules can be unit-tested. */
(function (root) {
  'use strict';

  const CITIES = ['Casablanca', 'Rabat', 'Salé', 'Kénitra', 'Marrakech', 'Fès', 'Meknès', 'Tanger', 'Tétouan', 'Agadir', 'Oujda', 'Autre'];
  const SECTORS = ['Agriculture et agroalimentaire', 'Industrie et transformation', 'Commerce et distribution', 'Tourisme et restauration',
    'Numérique et technologies', 'Services aux entreprises', 'Artisanat', 'Bâtiment et travaux publics', 'Transport et logistique',
    'Santé et éducation', 'Autre secteur'];
  const BANKS = ['Banque Atlas Démo', 'Banque du Souss Démo', 'Caisse du Rif Démo', 'Crédit Maghreb Démo'];
  const STATUTS = [['ae', 'Auto-entrepreneur'], ['pp', 'Personne physique (entreprise individuelle)'],
    ['sarl', 'SARL ou SARL AU immatriculée'], ['creation', 'Société en cours de création']];
  const FORMES = ['SARL', 'SARL AU', 'SA'];
  const DURATIONS = [12, 24, 36, 48, 60, 72, 84];

  // Programmes: one entry per programme of the FundPilot knowledge base (id = the knowledge-base id). `family` is the kind of form;
  // `extra` lists the programme-specific fields of step 3. A programme without 'montant' in its fields has no financing plan (hiring incentive).
  const BASE3 = ['intitule', 'description', 'investissement', 'montant', 'apport', 'emplois', 'demarrage', 'ville_projet'];
  const PROGRAMS = [
    { id: 'intelaka', family: 'loan', title: 'Programme A : prêt bancaire pour jeunes entrepreneurs', max: 1200000, extra: ['duree', 'banque'],
      blurb: 'Crédit de démarrage accordé par une banque partenaire, avec garantie publique. Montant maximum de la demande : 1 200 000 MAD.' },
    { id: 'damane_express', family: 'guarantee', title: 'Programme B : garantie de prêt express', max: 2000000, extra: ['duree', 'banque_accord'],
      blurb: 'Garantie sur un crédit pour lequel votre banque a déjà donné un accord de principe. Montant maximum de la demande : 2 000 000 MAD. Réponse annoncée sous 48 h.' },
    { id: 'ilayki_invest', family: 'loan', title: 'Programme C : prêt d\'investissement pour entreprises dirigées par des femmes', max: 5000000, extra: ['duree', 'banque'],
      blurb: 'Prêt bancaire pour les entreprises détenues et dirigées par des femmes. Montant maximum de la demande : 5 000 000 MAD.' },
    { id: 'indh_entrepreneurship', family: 'grant', title: 'Programme D : subvention locale pour micro-activités', max: 100000, extra: ['structure'], structures: ['Commune de Salé Démo', 'Province de Kénitra Démo', 'Préfecture de Rabat Démo', 'Province d\'Agadir Démo'],
      blurb: 'Subvention accordée par l\'autorité locale aux micro-projets de jeunes porteurs. Montant maximum : 100 000 MAD.' },
    { id: 'tech_start', family: 'grant', title: 'Programme E : subvention pour projets innovants', max: 200000, extra: ['structure'], structures: ['Incubateur Atlas Démo', 'Pôle Innovation du Souss Démo', 'Technopark Rif Démo'],
      blurb: 'Subvention pour les jeunes entreprises innovantes, déposée auprès d\'une structure d\'accompagnement accréditée. Montant maximum : 200 000 MAD.' },
    { id: 'charte_tpme', family: 'premium', title: 'Programme F : prime à l\'investissement des TPME', max: 5000000, extra: ['structure'], structures: ['Centre régional d\'investissement Rabat Démo', 'Centre régional d\'investissement Casablanca Démo', 'Centre régional d\'investissement Souss Démo'],
      blurb: 'Prime à l\'investissement pour les projets de 1 à 50 millions de MAD, déposée auprès du centre régional d\'investissement.' },
    { id: 'tech_boost', family: 'honour', title: 'Programme G : prêt d\'honneur pour entreprises technologiques', max: 500000, extra: ['duree', 'structure'], structures: ['Opérateur Innov Démo', 'Fonds Tech Atlas Démo'],
      blurb: 'Prêt d\'honneur sans intérêt pour les entreprises technologiques en croissance. Montant maximum : 500 000 MAD.' },
    { id: 'mdm_invest', family: 'premium', title: 'Programme H : prime à l\'investissement pour Marocains résidant à l\'étranger', max: 5000000, extra: ['mre_pays', 'mre_carte'], minOwnPct: 20,
      blurb: 'Prime pour les projets portés par des Marocains résidant à l\'étranger. Fonds propres d\'au moins 20 % du coût du projet. Montant maximum : 5 000 000 MAD.' },
    { id: 'pact_maroc_pme', family: 'subsidy', title: 'Programme I : subvention de conseil pour PME', max: 2400000, extra: ['type_pact'],
      blurb: 'Subvention d\'accompagnement (conseil, qualité, performance) pour les PME établies. Montant maximum : 2 400 000 MAD.' },
    { id: 'tahfiz_anapec', family: 'hiring', title: 'Programme J : incitation à l\'embauche', fields: ['intitule', 'description', 'nb_recrutements', 'salaire_brut', 'type_contrat', 'demarrage', 'ville_projet', 'structure'],
      structures: ['Agence locale de l\'emploi Rabat Démo', 'Agence locale de l\'emploi Salé Démo', 'Agence locale de l\'emploi Casablanca Démo'],
      blurb: 'Incitation financière à l\'embauche de jeunes primo-demandeurs d\'emploi (dix recrutements au plus). Aucun plan de financement.' },
    { id: 'capaccess', family: 'loan', title: 'Programme K : crédit conjoint pour entreprises établies', max: 30000000, extra: ['duree', 'banque', 'ratio_dette'],
      blurb: 'Crédit conjoint banque et fonds public pour les entreprises établies depuis au moins trois ans. Montant maximum : 30 000 000 MAD.' },
    { id: 'start_tpe', family: 'honour', title: 'Programme L : prêt d\'honneur pour très petites entreprises', max: 50000, extra: ['duree', 'banque', 'credit_bancaire'],
      blurb: 'Prêt d\'honneur lié à un crédit bancaire de 300 000 MAD au plus. Montant maximum : 50 000 MAD.' },
    { id: 'green_invest', family: 'loan', title: 'Programme M : prêt pour projets d\'énergie verte', max: 10000000, extra: ['duree', 'banque', 'type_vert'], minOwnPct: 20,
      blurb: 'Prêt pour les projets d\'énergie verte et d\'efficacité énergétique. Fonds propres d\'au moins 20 %. Montant maximum : 10 000 000 MAD.' },
    { id: 'istitmar_tpe', family: 'premium', title: 'Programme N : prime industrielle TPE', max: 2000000, extra: ['nature_invest'], minOwnPct: 10,
      blurb: 'Prime à l\'investissement pour les entreprises industrielles dont le chiffre d\'affaires ne dépasse pas 10 millions de MAD. Fonds propres d\'au moins 10 % du coût du projet. Montant maximum : 2 000 000 MAD.' },
    { id: 'istitmar_pme', family: 'premium', title: 'Programme O : prime industrielle PME', max: 10000000, extra: ['nature_invest'], minOwnPct: 20,
      blurb: 'Prime à l\'investissement pour les entreprises industrielles dont le chiffre d\'affaires va de 10 à 200 millions de MAD. Fonds propres d\'au moins 20 % du coût du projet. Montant maximum : 10 000 000 MAD.' },
  ].map((p) => Object.assign({ fields: BASE3.concat(p.extra || []).filter((f) => !(p.family === 'grant' || p.family === 'premium' || p.family === 'subsidy') || f !== 'duree') }, p));
  const has = (c, id) => c.program.fields.includes(id);

  const DOCS = {
    cin_copy: 'Copie de la carte nationale (recto-verso)', cv_promoters: 'Curriculum vitae du porteur de projet', business_plan: 'Plan d\'affaires',
    financing_plan: 'Plan de financement', financial_forecasts: 'Prévisions financières sur 5 ans', feasibility_study: 'Étude de faisabilité',
    quotes_proforma: 'Devis ou factures pro forma des investissements', lease_or_title: 'Contrat de bail ou titre de propriété du local',
    rc_extract: 'Extrait du registre de commerce', bank_letter: 'Lettre d\'accord de principe de la banque',
    statuts: 'Statuts de la société', tax_compliance_certificate: 'Attestation de régularité fiscale', cnss_certificate: 'Attestation de la CNSS',
    financial_statements: 'États financiers des trois derniers exercices', bank_statements: 'Relevés bancaires des six derniers mois',
    project_sheet: 'Fiche projet', sworn_declaration: 'Déclaration sur l\'honneur', programme_budget: 'Budget du programme',
    project_presentation_traction: 'Présentation du projet et de la traction commerciale', esg_note: 'Note environnementale et sociale',
    credit_request_form: 'Formulaire de demande de crédit', investment_declaration_form: 'Formulaire de déclaration d\'investissement',
    tech_start_annex_1: 'Annexe 1 : dossier d\'innovation', tech_start_annex_2: 'Annexe 2 : fiche de l\'équipe', market_study: 'Étude de marché',
    opportunity_note: 'Note d\'opportunité', company_presentation: 'Présentation de l\'entreprise',
    mre_status_proof: 'Justificatif de la qualité de résident à l\'étranger', return_proof: 'Justificatif du transfert des fonds propres',
    green_technical_study: 'Étude technique du projet d\'énergie verte', tahfiz_protocol: 'Protocole d\'adhésion à l\'incitation',
    idmaj_contract: 'Contrat d\'insertion', employment_contract: 'Contrat de travail', employee_cnss_proof: 'Preuve d\'affiliation CNSS du salarié',
    fiscal_identifiers: 'Identifiants fiscaux de l\'entreprise', auto_entrepreneur_card: 'Carte d\'auto-entrepreneur', cooperative_documents: 'Documents de la coopérative',
    poc_proof: 'Preuve de concept du produit', patent_proof: 'Preuve de dépôt de brevet', turnover_proof: 'Justificatif du chiffre d\'affaires',
    debt_ratio_inputs: 'Données du calcul du ratio d\'endettement',
  };
  // [docId, required]: true | false | 'sarl' (only for a registered company) | 'ae' (only for a self-employed person)
  const T = true, F = false;
  const SLOTS = {
    intelaka: [['cin_copy', T], ['cv_promoters', T], ['business_plan', T], ['financing_plan', T], ['financial_forecasts', T], ['feasibility_study', F], ['quotes_proforma', F], ['lease_or_title', F]],
    damane_express: [['cin_copy', T], ['cv_promoters', T], ['business_plan', T], ['financing_plan', T], ['financial_forecasts', T], ['rc_extract', 'sarl'], ['bank_letter', T], ['feasibility_study', F], ['quotes_proforma', F]],
    ilayki_invest: [['cin_copy', T], ['business_plan', T], ['financial_forecasts', T], ['quotes_proforma', T], ['rc_extract', 'sarl'], ['statuts', 'sarl'], ['tax_compliance_certificate', T], ['bank_statements', F], ['lease_or_title', F]],
    indh_entrepreneurship: [['cin_copy', T], ['project_sheet', T], ['quotes_proforma', T], ['cooperative_documents', F], ['employee_cnss_proof', F]],
    tech_start: [['tech_start_annex_1', T], ['tech_start_annex_2', T], ['sworn_declaration', T], ['cv_promoters', T], ['cin_copy', T], ['programme_budget', T], ['rc_extract', 'sarl'], ['poc_proof', F], ['patent_proof', F]],
    charte_tpme: [['investment_declaration_form', T], ['business_plan', T], ['project_sheet', T], ['financial_forecasts', T], ['financing_plan', T], ['cin_copy', T], ['statuts', 'sarl'], ['tax_compliance_certificate', T], ['cnss_certificate', T], ['financial_statements', 'sarl'], ['legal_tax_supporting', F]],
    tech_boost: [['cin_copy', T], ['cv_promoters', T], ['business_plan', T], ['financial_forecasts', T], ['project_presentation_traction', T], ['programme_budget', T], ['rc_extract', 'sarl'], ['statuts', 'sarl']],
    mdm_invest: [['cin_copy', T], ['mre_status_proof', T], ['return_proof', T], ['business_plan', T], ['financial_forecasts', T], ['financing_plan', T], ['quotes_proforma', T], ['rc_extract', 'sarl'], ['market_study', F]],
    pact_maroc_pme: [['rc_extract', T], ['tax_compliance_certificate', T], ['cnss_certificate', T], ['turnover_proof', T], ['quotes_proforma', T], ['business_plan', T]],
    tahfiz_anapec: [['cin_copy', T], ['fiscal_identifiers', T], ['rc_extract', T], ['tahfiz_protocol', T], ['idmaj_contract', T], ['employment_contract', T], ['employee_cnss_proof', T]],
    capaccess: [['cin_copy', T], ['financial_statements', T], ['debt_ratio_inputs', T], ['rc_extract', T], ['tax_compliance_certificate', T], ['cnss_certificate', T], ['business_plan', T], ['financial_forecasts', T], ['quotes_proforma', F], ['esg_note', F]],
    start_tpe: [['credit_request_form', T], ['project_sheet', T], ['cin_copy', T], ['cv_promoters', T], ['quotes_proforma', T], ['auto_entrepreneur_card', 'ae'], ['rc_extract', 'sarl'], ['lease_or_title', F]],
    green_invest: [['cin_copy', T], ['rc_extract', 'sarl'], ['statuts', 'sarl'], ['financial_statements', 'sarl'], ['tax_compliance_certificate', T], ['cnss_certificate', T], ['quotes_proforma', T], ['business_plan', T], ['financing_plan', T], ['green_technical_study', T]],
    istitmar_tpe: [['cin_copy', T], ['statuts', 'sarl'], ['rc_extract', 'sarl'], ['fiscal_identifiers', 'sarl'], ['tax_compliance_certificate', T], ['business_plan', T], ['financing_plan', T], ['financial_forecasts', T], ['quotes_proforma', T], ['cnss_certificate', F]],
    istitmar_pme: [['cin_copy', T], ['statuts', 'sarl'], ['rc_extract', 'sarl'], ['fiscal_identifiers', 'sarl'], ['tax_compliance_certificate', T], ['cnss_certificate', T], ['financial_statements', 'sarl'], ['business_plan', T], ['financing_plan', T], ['financial_forecasts', T], ['quotes_proforma', T]],
  };
  DOCS.legal_tax_supporting = 'Pièces juridiques et fiscales complémentaires';

  // ---------------------------------------------------------------- helpers
  const onlyDigits = (s) => /^\d+$/.test(s);
  function parseDate(s) {
    const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(s || '');
    if (!m) return null;
    const d = new Date(Date.UTC(+m[3], +m[2] - 1, +m[1]));
    return d.getUTCFullYear() === +m[3] && d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[1] ? d : null;
  }
  function addMonths(d, n) { const x = new Date(d.getTime()); x.setUTCMonth(x.getUTCMonth() + n); return x; }
  function ageOn(birth, today) {
    let a = today.getUTCFullYear() - birth.getUTCFullYear();
    const before = today.getUTCMonth() < birth.getUTCMonth() || (today.getUTCMonth() === birth.getUTCMonth() && today.getUTCDate() < birth.getUTCDate());
    return before ? a - 1 : a;
  }
  const DATE_MSG = 'Format de date invalide : saisissez JJ/MM/AAAA (par exemple 05/03/2027).';
  const AMOUNT_MSG = 'Saisissez le montant en chiffres uniquement, sans espace, sans virgule ni devise (par exemple 250000).';
  const intIn = (lo, hi, what) => (s) => (onlyDigits(s) && +s >= lo && +s <= hi) || `${what} : un nombre entier entre ${lo} et ${hi}.`;
  const amount = (s) => (onlyDigits(s) && s.length <= 9 && +s > 0) || AMOUNT_MSG;

  // ---------------------------------------------------------------- fields
  // step: 1..3 ; type: text|textarea|select|radio ; label: alternatives (the variant picks one)
  // show(d, ctx) says whether the field exists ; v(value, d, ctx) returns true or an error message
  const FIELDS = {
    nom: { step: 1, type: 'text', label: ['Nom', 'Nom de famille', 'Nom patronymique'], autocomplete: 'family-name',
      v: (s) => /^[\p{L}][\p{L}' -]{1,39}$/u.test(s) || 'Nom invalide : lettres uniquement, 2 à 40 caractères.' },
    prenom: { step: 1, type: 'text', label: ['Prénom', 'Prénom usuel', 'Prénom(s)'], autocomplete: 'given-name',
      v: (s) => /^[\p{L}][\p{L}' -]{1,39}$/u.test(s) || 'Prénom invalide : lettres uniquement, 2 à 40 caractères.' },
    cin: { step: 1, type: 'text', label: ['Numéro de CIN', 'N° de la carte nationale', 'CIN'], hint: 'Majuscules et chiffres, sans espace (par exemple AB123456).',
      v: (s) => /^[A-Z]{1,2}\d{5,6}$/.test(s) || 'Numéro de CIN invalide : 1 ou 2 lettres majuscules puis 5 ou 6 chiffres, sans espace.' },
    date_naissance: { step: 1, type: 'text', label: ['Date de naissance', 'Né(e) le', 'Date de naissance du porteur'], hint: 'Format JJ/MM/AAAA.',
      v: (s, d, c) => { const x = parseDate(s); if (!x) return DATE_MSG; const a = ageOn(x, c.today); return (a >= 18 && a <= 65) || 'Le porteur doit avoir entre 18 et 65 ans.'; } },
    sexe: { step: 1, type: 'radio', label: ['Sexe', 'Genre', 'Sexe du porteur'], options: [['F', 'Femme'], ['M', 'Homme']], v: (s) => !!s || 'Choisissez une option.' },
    adresse: { step: 1, type: 'textarea', rows: 2, label: ['Adresse personnelle', 'Adresse de résidence', 'Adresse du porteur'],
      v: (s) => (s.length >= 10 && s.length <= 200) || 'Adresse trop courte ou trop longue (10 à 200 caractères).' },
    ville_residence: { step: 1, type: 'select', label: ['Ville de résidence', 'Ville', 'Ville de domiciliation'], options: CITIES.map((c) => [c, c]), v: (s) => !!s || 'Choisissez une ville.' },
    ville_residence_autre: { step: 1, type: 'text', label: ['Précisez la ville de résidence'], show: (d) => d.ville_residence === 'Autre', v: (s) => s.length >= 2 || 'Précisez la ville.' },
    telephone: { step: 1, type: 'text', label: ['Téléphone mobile', 'Numéro de téléphone', 'GSM'], autocomplete: 'tel', hint: '10 chiffres sans espace ni tiret (par exemple 0612345678).',
      v: (s) => /^0[5-7]\d{8}$/.test(s) || 'Numéro invalide : 10 chiffres commençant par 05, 06 ou 07, sans espace ni tiret.' },
    email: { step: 1, type: 'text', label: ['Adresse e-mail', 'Courriel', 'E-mail de contact'], autocomplete: 'email',
      v: (s) => /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(s) || 'Adresse e-mail invalide.' },

    statut: { step: 2, type: 'select', first: true, label: ['Statut juridique', 'Forme juridique', 'Statut de l\'entreprise'], options: STATUTS, v: (s) => !!s || 'Choisissez un statut.' },
    numero_ae: { step: 2, type: 'text', label: ['Numéro de carte d\'auto-entrepreneur', 'N° auto-entrepreneur'], show: (d) => d.statut === 'ae',
      v: (s) => /^\d{8,10}$/.test(s) || 'Numéro invalide : 8 à 10 chiffres.' },
    raison_sociale: { step: 2, type: 'text', label: ['Raison sociale', 'Dénomination sociale', 'Nom de la société'], show: (d) => d.statut === 'sarl',
      v: (s) => s.length >= 3 || 'Raison sociale trop courte.' },
    rc: { step: 2, type: 'text', label: ['Numéro du registre de commerce', 'N° RC'], show: (d) => d.statut === 'sarl', hint: 'Chiffres uniquement.',
      v: (s) => /^\d{1,9}$/.test(s) || 'Numéro de RC invalide : chiffres uniquement.' },
    tribunal_rc: { step: 2, type: 'select', label: ['Tribunal d\'immatriculation', 'Ville du registre de commerce'], show: (d) => d.statut === 'sarl', options: CITIES.filter((c) => c !== 'Autre').map((c) => [c, c]),
      v: (s) => !!s || 'Choisissez un tribunal.' },
    ice: { step: 2, type: 'text', label: ['ICE (identifiant commun de l\'entreprise)', 'Numéro ICE'], show: (d) => d.statut === 'sarl' || d.statut === 'pp', hint: '15 chiffres.',
      v: (s) => /^\d{15}$/.test(s) || 'ICE invalide : exactement 15 chiffres.' },
    date_creation: { step: 2, type: 'text', label: ['Date de création de la société', 'Date d\'immatriculation'], show: (d) => d.statut === 'sarl', hint: 'Format JJ/MM/AAAA.',
      v: (s, d, c) => { const x = parseDate(s); if (!x) return DATE_MSG; return x <= c.today || 'La date de création ne peut pas être dans le futur.'; } },
    raison_sociale_prevue: { step: 2, type: 'text', label: ['Dénomination envisagée', 'Nom prévu de la société'], show: (d) => d.statut === 'creation',
      v: (s) => s.length >= 3 || 'Dénomination trop courte.' },
    forme_prevue: { step: 2, type: 'select', label: ['Forme juridique envisagée', 'Forme prévue'], show: (d) => d.statut === 'creation', options: FORMES.map((c) => [c, c]), v: (s) => !!s || 'Choisissez une forme.' },
    secteur: { step: 2, type: 'select', label: ['Secteur d\'activité', 'Domaine d\'activité', 'Secteur'], options: SECTORS.map((c) => [c, c]), v: (s) => !!s || 'Choisissez un secteur.' },
    effectif: { step: 2, type: 'text', label: ['Effectif actuel', 'Nombre de salariés actuellement', 'Employés à ce jour'], hint: 'Nombre entier, 0 si aucun.', v: intIn(0, 250, 'Effectif') },
    ca: { step: 2, type: 'text', label: ['Chiffre d\'affaires du dernier exercice (MAD)', 'CA annuel N-1 (MAD)'], show: (d) => d.statut !== 'creation', hint: 'En dirhams, chiffres uniquement ; 0 si aucune activité.',
      v: (s) => (onlyDigits(s) && s.length <= 10) || AMOUNT_MSG },
    patente: { step: 2, type: 'text', label: ['Numéro de patente (facultatif)'], optional: true, extra: true, v: (s) => !s || /^\d{5,10}$/.test(s) || 'Numéro de patente invalide.' },

    intitule: { step: 3, type: 'text', show: (d, c) => has(c, 'intitule'), label: ['Intitulé du projet', 'Titre du projet', 'Nom du projet'], v: (s) => (s.length >= 5 && s.length <= 120) || 'Intitulé : 5 à 120 caractères.' },
    description: { step: 3, type: 'textarea', show: (d, c) => has(c, 'description'), rows: 6, max: 1500, label: ['Description du projet', 'Présentation succincte du projet', 'Résumé du projet'], hint: 'Entre 80 et 1500 caractères.',
      v: (s) => (s.length >= 80 && s.length <= 1500) || 'Description : entre 80 et 1500 caractères.' },
    investissement: { step: 3, type: 'text', show: (d, c) => has(c, 'investissement'), label: ['Coût total de l\'investissement (MAD)', 'Montant total du projet (MAD)', 'Investissement total (MAD)'], hint: 'Chiffres uniquement.', v: amount },
    montant: { step: 3, type: 'text', show: (d, c) => has(c, 'montant'), label: ['Montant du financement demandé (MAD)', 'Montant du crédit sollicité (MAD)', 'Financement sollicité (MAD)'], hint: 'Chiffres uniquement.',
      v: (s, d, c) => { const r = amount(s); if (r !== true) return r; return +s <= c.program.max || `Le montant dépasse le plafond du programme (${c.program.max} MAD).`; } },
    apport: { step: 3, type: 'text', show: (d, c) => has(c, 'apport'), label: ['Apport personnel (MAD)', 'Fonds propres (MAD)', 'Autofinancement (MAD)'], hint: 'Chiffres uniquement ; 0 si aucun.',
      v: (s) => (onlyDigits(s) && s.length <= 9) || AMOUNT_MSG },
    duree: { step: 3, type: 'select', show: (d, c) => has(c, 'duree'), label: ['Durée du financement', 'Durée de remboursement souhaitée', 'Durée du crédit'], options: DURATIONS.map((n) => [String(n), `${n} mois`]), v: (s) => !!s || 'Choisissez une durée.' },
    emplois: { step: 3, type: 'text', show: (d, c) => has(c, 'emplois'), label: ['Emplois à créer', 'Nombre d\'emplois à créer', 'Créations d\'emplois prévues'], hint: 'Nombre entier, 0 si aucun.', v: intIn(0, 50, 'Emplois') },
    demarrage: { step: 3, type: 'text', show: (d, c) => has(c, 'demarrage'), label: ['Date de démarrage prévue', 'Début d\'activité envisagé', 'Date de lancement'], hint: 'Format JJ/MM/AAAA, dans les 24 mois à venir.',
      v: (s, d, c) => { const x = parseDate(s); if (!x) return DATE_MSG; if (x < c.today) return 'La date de démarrage doit être dans le futur.'; return x <= addMonths(c.today, 24) || 'La date de démarrage doit être dans les 24 mois à venir.'; } },
    ville_projet: { step: 3, type: 'select', show: (d, c) => has(c, 'ville_projet'), label: ['Ville du projet', 'Lieu de réalisation', 'Localisation du projet'], options: CITIES.filter((c) => c !== 'Autre').map((c) => [c, c]), v: (s) => !!s || 'Choisissez une ville.' },
    banque: { step: 3, type: 'select', label: ['Banque partenaire choisie', 'Banque'], show: (d, c) => has(c, 'banque'), options: BANKS.map((c) => [c, c]), v: (s) => !!s || 'Choisissez une banque.' },
    banque_accord: { step: 3, type: 'select', label: ['Banque ayant donné son accord de principe', 'Banque prêteuse'], show: (d, c) => has(c, 'banque_accord'), options: BANKS.map((c) => [c, c]), v: (s) => !!s || 'Choisissez une banque.' },
    structure: { step: 3, type: 'select', label: ['Structure de dépôt', 'Organisme destinataire', 'Guichet de dépôt'], show: (d, c) => has(c, 'structure'),
      options: (d, c) => (c.program.structures || []).map((x) => [x, x]), v: (s) => !!s || 'Choisissez une structure.' },
    mre_pays: { step: 3, type: 'select', label: ['Pays de résidence à l\'étranger', 'Pays de résidence'], show: (d, c) => has(c, 'mre_pays'),
      options: ['France', 'Espagne', 'Italie', 'Belgique', 'Pays-Bas', 'Allemagne'].map((x) => [x, x]), v: (s) => !!s || 'Choisissez un pays.' },
    mre_carte: { step: 3, type: 'text', label: ['Numéro de la carte consulaire', 'N° de carte consulaire'], show: (d, c) => has(c, 'mre_carte'), hint: 'Chiffres uniquement, 8 à 12 chiffres.',
      v: (s) => /^\d{8,12}$/.test(s) || 'Numéro de carte consulaire invalide : 8 à 12 chiffres.' },
    type_pact: { step: 3, type: 'select', label: ['Type d\'accompagnement', 'Volet demandé'], show: (d, c) => has(c, 'type_pact'),
      options: ['Scale Up', 'Qualité', 'Performance', 'Transformation digitale'].map((x) => [x, x]), v: (s) => !!s || 'Choisissez un volet.' },
    ratio_dette: { step: 3, type: 'text', label: ['Ratio d\'endettement (dette nette / résultat d\'exploitation)', 'Ratio dette sur résultat'], show: (d, c) => has(c, 'ratio_dette'),
      hint: 'Nombre avec un point décimal, au plus 5 (par exemple 2.8).',
      v: (s) => (/^\d(\.\d{1,2})?$/.test(s) && +s <= 5) || 'Ratio invalide : un nombre avec un point décimal (par exemple 2.8), au plus 5.' },
    credit_bancaire: { step: 3, type: 'text', label: ['Montant du crédit bancaire associé (MAD)', 'Crédit bancaire lié (MAD)'], show: (d, c) => has(c, 'credit_bancaire'), hint: 'Chiffres uniquement ; 300000 au plus.',
      v: (s) => { const r = amount(s); if (r !== true) return r; return +s <= 300000 || 'Le crédit bancaire associé ne peut pas dépasser 300000 MAD.'; } },
    type_vert: { step: 3, type: 'select', label: ['Nature du projet vert', 'Type de projet'], show: (d, c) => has(c, 'type_vert'),
      options: ['Énergie solaire', 'Efficacité énergétique', 'Traitement des déchets', 'Gestion de l\'eau'].map((x) => [x, x]), v: (s) => !!s || 'Choisissez une nature de projet.' },
    nature_invest: { step: 3, type: 'select', label: ['Nature de l\'investissement', 'Investissement concerné'], show: (d, c) => has(c, 'nature_invest'),
      options: ['Investissement matériel', 'Investissement immatériel', 'Investissement matériel et immatériel'].map((x) => [x, x]), v: (s) => !!s || 'Choisissez une nature d\'investissement.' },
    nb_recrutements: { step: 3, type: 'text', label: ['Nombre de recrutements prévus', 'Salariés à recruter'], show: (d, c) => has(c, 'nb_recrutements'), hint: 'Nombre entier de 1 à 10.', v: intIn(1, 10, 'Recrutements') },
    salaire_brut: { step: 3, type: 'text', label: ['Salaire mensuel brut proposé (MAD)', 'Salaire brut mensuel (MAD)'], show: (d, c) => has(c, 'salaire_brut'), hint: 'Chiffres uniquement ; au moins 3000.',
      v: (s) => { const r = amount(s); if (r !== true) return r; return +s >= 3000 || 'Le salaire mensuel brut doit être d\'au moins 3000 MAD.'; } },
    type_contrat: { step: 3, type: 'select', label: ['Type de contrat', 'Nature du contrat'], show: (d, c) => has(c, 'type_contrat'),
      options: [['CDI', 'Contrat à durée indéterminée'], ['CDD', 'Contrat à durée déterminée']], v: (s) => !!s || 'Choisissez un type de contrat.' },
  };
  const ORDER = Object.keys(FIELDS);

  // step 4 (declarations) is handled by the UI: attestation, conditions, robot
  const STEP_TITLES = { 1: 'Identité du porteur', 2: 'Entreprise', 3: 'Projet et financement', 4: 'Déclarations' };

  function optionsOf(id, d, c) { const o = FIELDS[id].options; return typeof o === 'function' ? o(d, c) : (o || []); }
  function visible(id, d, c) { const f = FIELDS[id]; return !f.show || !!f.show(d, c); }
  function stepFields(step, d, c) { return ORDER.filter((id) => FIELDS[id].step === step && visible(id, d, c)); }

  // returns {fieldId: message}
  function validateStep(step, d, c) {
    const errors = {};
    for (const id of stepFields(step, d, c)) {
      const f = FIELDS[id], val = (d[id] == null ? '' : String(d[id])).trim();
      if (!val && !f.optional) { errors[id] = f.type === 'select' || f.type === 'radio' ? 'Choisissez une option.' : 'Ce champ est obligatoire.'; continue; }
      const r = f.v(val, d, c);
      if (r !== true) errors[id] = r;
    }
    if (step === 3 && has(c, 'montant') && !errors.investissement && !errors.montant && !errors.apport) {
      const inv = +d.investissement, dem = +d.montant, app = +d.apport;
      if (dem > inv) errors.montant = 'Le financement demandé ne peut pas dépasser le coût total de l\'investissement.';
      else if (app + dem !== inv) errors.apport = `Le plan de financement doit être équilibré : apport personnel + financement demandé = coût total (${inv} MAD).`;
      else if (c.program.minOwnPct && app * 100 < inv * c.program.minOwnPct) errors.apport = `L'apport personnel doit représenter au moins ${c.program.minOwnPct} % du coût total du projet.`;
    }
    return errors;
  }

  function slotsFor(programId, d) {
    return (SLOTS[programId] || []).map(([id, req]) => ({ id, label: DOCS[id], required: req === true || (req === 'sarl' && d.statut === 'sarl') || (req === 'ae' && d.statut === 'ae') }));
  }

  // ---------------------------------------------------------------- seeded variants (variant 0 = canonical)
  function hash32(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }
  function mulberry(a) { return function () { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
  function labelFor(id, variant) { const L = FIELDS[id].label; return variant ? L[hash32(id + ':' + variant) % L.length] : L[0]; }
  function orderFor(ids, step, variant) {
    if (!variant) return ids.slice();
    const rnd = mulberry(hash32('order:' + step + ':' + variant));
    const firsts = ids.filter((i) => FIELDS[i].first), rest = ids.filter((i) => !FIELDS[i].first);
    for (let i = rest.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [rest[i], rest[j]] = [rest[j], rest[i]]; }
    // a dependent field must stay after the field that controls it (statut, ville)
    const out = firsts.concat(rest);
    const pull = (dep, ctl) => { const a = out.indexOf(dep), b = out.indexOf(ctl); if (a > -1 && b > -1 && a < b) { out.splice(a, 1); out.splice(out.indexOf(ctl) + 1, 0, dep); } };
    pull('ville_residence_autre', 'ville_residence');
    return out;
  }
  function inputId(id, variant) { return 'f-' + id + (variant ? '-' + (hash32('id' + id + variant) % 4096).toString(36) : ''); }
  function showExtra(variant) { return variant % 2 === 1; }

  const api = { optionsOf, CITIES, SECTORS, BANKS, STATUTS, PROGRAMS, DOCS, SLOTS, FIELDS, ORDER, STEP_TITLES, visible, stepFields, validateStep, slotsFor,
    parseDate, labelFor, orderFor, inputId, showExtra, hash32, ageOn, addMonths };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.GD = api;
})(typeof window !== 'undefined' ? window : globalThis);
