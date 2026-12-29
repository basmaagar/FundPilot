-- Journal d'audit, version 1. Ne modifiez jamais une migration déjà publiée : ajoutez 0002_..., 0003_...
CREATE TABLE evenements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    horodatage TEXT NOT NULL,
    id_depot TEXT NOT NULL,
    id_session TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('action_agent', 'action_refusee', 'domaine_bloque', 'injection_suspectee', 'plafond_atteint', 'appel_modele', 'consentement', 'envoi', 'erreur')),
    acteur TEXT NOT NULL CHECK (acteur IN ('code', 'modele', 'utilisateur')),
    cible TEXT NOT NULL,
    resultat TEXT NOT NULL,
    detail TEXT NOT NULL,
    empreinte_precedente TEXT NOT NULL,
    empreinte TEXT NOT NULL
);
CREATE INDEX evenements_depot ON evenements (id_depot, id);
CREATE INDEX evenements_type ON evenements (type, id);
CREATE INDEX evenements_date ON evenements (horodatage);
CREATE TRIGGER evenements_sans_update BEFORE UPDATE ON evenements BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
CREATE TRIGGER evenements_sans_delete BEFORE DELETE ON evenements BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
-- INSERT OR REPLACE effacerait une ligne sans passer par le déclencheur de DELETE
CREATE TRIGGER evenements_sans_remplacement BEFORE INSERT ON evenements WHEN EXISTS (SELECT 1 FROM evenements WHERE id = NEW.id)
    BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;

-- Ce qui a été effacé, et pourquoi : jamais le contenu. `plages` : les identifiants retirés (« 1-40,52-60 »), pour les distinguer d'une disparition.
CREATE TABLE suppressions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    horodatage TEXT NOT NULL,
    id_depot TEXT NOT NULL,
    motif TEXT NOT NULL CHECK (motif IN ('demande_utilisateur', 'conservation')),
    lignes INTEGER NOT NULL,
    plages TEXT NOT NULL
);
CREATE TRIGGER suppressions_sans_update BEFORE UPDATE ON suppressions BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
CREATE TRIGGER suppressions_sans_delete BEFORE DELETE ON suppressions BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
CREATE TRIGGER suppressions_sans_remplacement BEFORE INSERT ON suppressions WHEN EXISTS (SELECT 1 FROM suppressions WHERE id = NEW.id)
    BEGIN SELECT RAISE(ABORT, 'journal en ajout seul'); END;
