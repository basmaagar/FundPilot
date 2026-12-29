-- Deux types de plus : un texte du modèle refusé par les contrôles, et l'arrêt demandé par la personne.
-- Une contrainte CHECK ne se modifie pas : la table est recopiée à l'identique (mêmes identifiants, mêmes empreintes), puis remplace l'ancienne.
CREATE TABLE evenements_v2 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    horodatage TEXT NOT NULL,
    id_depot TEXT NOT NULL,
    id_session TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('action_agent', 'action_refusee', 'domaine_bloque', 'injection_suspectee', 'plafond_atteint', 'appel_modele', 'consentement', 'envoi', 'erreur', 'texte_refuse', 'arret_utilisateur')),
    acteur TEXT NOT NULL CHECK (acteur IN ('code', 'modele', 'utilisateur')),
    cible TEXT NOT NULL,
    resultat TEXT NOT NULL,
    detail TEXT NOT NULL,
    empreinte_precedente TEXT NOT NULL,
    empreinte TEXT NOT NULL
);
INSERT INTO evenements_v2 SELECT * FROM evenements ORDER BY id;
DELETE FROM sqlite_sequence WHERE name = 'evenements_v2';
INSERT INTO sqlite_sequence (name, seq) SELECT 'evenements_v2', seq FROM sqlite_sequence WHERE name = 'evenements';
DROP TABLE evenements;
ALTER TABLE evenements_v2 RENAME TO evenements;
CREATE INDEX evenements_depot ON evenements (id_depot, id);
CREATE INDEX evenements_type ON evenements (type, id);
CREATE INDEX evenements_date ON evenements (horodatage);
CREATE TRIGGER evenements_sans_update BEFORE UPDATE ON evenements BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
CREATE TRIGGER evenements_sans_delete BEFORE DELETE ON evenements BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
CREATE TRIGGER evenements_sans_remplacement BEFORE INSERT ON evenements WHEN EXISTS (SELECT 1 FROM evenements WHERE id = NEW.id)
    BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
