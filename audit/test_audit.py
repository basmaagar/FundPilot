"""Partie D, la base du journal : chaîne, ajout seul, masquage, lecture, effacement, accès concurrents. Tout se passe dans un dossier temporaire.

    python -m unittest audit.test_audit"""
import csv
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from audit import ErreurJournal, Journal, base, chemin_base, lecture, maintenance, nouvel_id

RACINE = Path(__file__).resolve().parent.parent
SENSIBLES = {"nom": "El Idrissi", "prénom": "Zaïneb", "cin": "BK482913", "e-mail": "zaineb.idrissi@exemple.ma", "téléphone": "06 61 23 45 67", "international": "+212 661-234567",
             "adresse": "14, rue des Orangers", "naissance": "1991-03-27", "naissance2": "27/03/1991", "ice": "001234567000089", "réponse": "Coopérative des tisseuses"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="audit_test_", ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "sous", "journal.sqlite")
        p = mock.patch.dict(os.environ, {"FUNDPILOT_AUDIT_DB": self.db, "FUNDPILOT_AUDIT_JOURS": ""})
        p.start()
        self.addCleanup(p.stop)

    def journal(self, **kw):
        j = Journal(**kw)
        self.addCleanup(j.fermer)
        return j

    def remplir(self, n=5, **kw):
        j = self.journal(**kw)
        for i in range(n):
            j.ajouter("action_agent", "code", f"Champ {i}", "ok", i=i, outil="fill")
        return j

    def brut(self, *sql):
        """Un programme malveillant, qui écrit dans le fichier sans passer par le module."""
        with closing(sqlite3.connect(self.db)) as cx:
            for s in sql:
                cx.execute(s)
            cx.commit()


class TestChaine(Base):
    def test_a_valid_chain_across_several_submissions(self):
        a, b = self.remplir(3), self.remplir(2)
        a.ajouter("envoi", "code", "portail.example", "recu")
        self.assertEqual(lecture.verifier_chaine(), (True, 6, None, ""))
        self.assertEqual([r["empreinte_precedente"] == "0" * 64 for r in lecture.evenements(a.id_depot)], [True, False, False, False])
        self.assertEqual(len(lecture.evenements(b.id_depot)), 2)

    def test_an_empty_or_absent_log_is_valid(self):
        self.assertTrue(lecture.verifier_chaine().ok)
        self.assertFalse(os.path.exists(self.db))

    def test_the_first_altered_line_is_named(self):
        for sql, motif in (("UPDATE evenements SET resultat = 'echec' WHERE id IN (3, 5)", "contenu modifié"), ("UPDATE evenements SET horodatage = '2020' WHERE id = 3", "contenu modifié"),
                           ("DELETE FROM evenements WHERE id = 3", "ligne disparue"), ("DELETE FROM evenements WHERE id >= 3", "ligne disparue")):
            with self.subTest(sql):
                self.db = os.environ["FUNDPILOT_AUDIT_DB"] = os.path.join(self.tmp.name, nouvel_id("base") + ".sqlite")
                self.remplir(6)
                self.brut("DROP TRIGGER evenements_sans_update", "DROP TRIGGER evenements_sans_delete", sql)
                v = lecture.verifier_chaine()
                self.assertEqual((v.ok, v.premiere_alteree, v.motif), (False, 3, motif))

    def test_a_recomputed_line_still_breaks_the_next_one(self):
        self.remplir(5)
        from audit.journal import empreinte
        with closing(sqlite3.connect(self.db)) as cx:
            cx.row_factory = sqlite3.Row
            r = dict(cx.execute("SELECT * FROM evenements WHERE id = 2").fetchone(), cible="Autre")
            cx.execute("DROP TRIGGER evenements_sans_update")
            cx.execute("UPDATE evenements SET cible = 'Autre', empreinte = ? WHERE id = 2", (empreinte(r),))
            cx.commit()
        self.assertEqual(lecture.verifier_chaine()[:3], (False, 5, 3))


class TestAjoutSeul(Base):
    def test_update_delete_and_replace_are_refused_by_the_base(self):
        j = self.remplir(3)
        maintenance.supprimer_depot(self.remplir(1).id_depot, demande_utilisateur=True)
        for table in ("evenements", "suppressions"):
            for sql in (f"UPDATE {table} SET horodatage = 'x'", f"DELETE FROM {table}", f"INSERT OR REPLACE INTO {table} SELECT * FROM {table}"):
                with self.subTest(sql), self.assertRaisesRegex(sqlite3.IntegrityError, "ajout seul"):
                    self.brut(sql)
        self.assertEqual((len(lecture.evenements(j.id_depot)), lecture.verifier_chaine().ok), (3, True))

    def test_the_writing_layer_only_offers_ajouter(self):
        self.assertEqual({n for n in dir(Journal) if not n.startswith("_")}, {"ajouter", "fermer"})
        for f in (RACINE / "audit").glob("*.py"):
            if not f.name.startswith("test_"):
                self.assertNotRegex(f.read_text(encoding="utf-8"), r"(?i)[\"'(]\s*(UPDATE \w+ SET|DELETE FROM)", f.name)

    def test_reading_cannot_write(self):
        self.remplir(1)
        with closing(base.connecter(lecture=True)) as cx, self.assertRaises(sqlite3.OperationalError):
            cx.execute("DROP TABLE evenements")

    def test_the_kind_and_the_actor_come_from_fixed_lists(self):
        j = self.journal()
        for t, a in (("autre", "code"), ("envoi", "pirate")):
            with self.assertRaises(ErreurJournal):
                j.ajouter(t, a)
        self.assertEqual(j.ajouter("envoi", "code"), 1)

    def test_wal_and_versioned_migrations(self):
        self.remplir(1)
        with closing(sqlite3.connect(self.db)) as cx:
            self.assertEqual((cx.execute("PRAGMA journal_mode").fetchone()[0], cx.execute("PRAGMA user_version").fetchone()[0]), ("wal", len(base.migrations())))


class TestMasquage(Base):
    def test_no_sensitive_value_reaches_the_file(self):
        j = self.journal(valeurs=lambda: [SENSIBLES[k] for k in ("nom", "prénom", "adresse", "réponse")])
        for v in SENSIBLES.values():
            for forme in (v, f"Champ {v} refusé", v.upper(), v.replace(" ", "_"), v.replace("-", "_").replace("/", "_")):
                j.ajouter("action_agent", "code", forme, forme, error=forme, fichier=f"doc_{v}.pdf", source=[forme], valeur=v, value=v, texte=v)
        j.ajouter("action_agent", "code", "data:image/png;base64," + "iVBORw0KGgo" * 20, "ok", error="A" * 80)
        tout = lecture.exporter() + lecture.exporter("csv")
        for f in Path(self.db).parent.iterdir():
            tout += f.read_bytes().decode("utf-8", "replace")
        plat = tout.lower()
        for v in (*SENSIBLES.values(), "idrissi", "iVBORw0KGgo"):
            self.assertNotIn(v.lower(), plat)
            self.assertNotIn(v.lower().replace(" ", "_"), plat)
        self.assertNotIn("valeur", {k for r in lecture.evenements() for k in r["detail"]})
        self.assertTrue(lecture.verifier_chaine().ok)

    def test_accents_and_case_do_not_help(self):
        self.journal(valeurs=["Zaïneb"]).ajouter("erreur", "code", "zaineb ZAÏNEB Zaineb.")
        self.assertEqual(lecture.evenements()[0]["cible"], "[masqué] [masqué] [masqué].")

    def test_ordinary_labels_are_left_as_they_are(self):
        j = self.journal(valeurs=["Nour"])
        for t in ("Montant maximum de la demande : 30 000 000 MAD. Réponse annoncée sous 48 h.", "Prévisions financières sur 5 ans", "Numéro de CIN", "gemini-3.8-flash", "127.0.0.1", "192.168.100.200", "Nourriture"):
            j.ajouter("action_agent", "code", t)
            self.assertEqual(lecture.evenements()[-1]["cible"], t)

    def test_an_identifier_is_always_a_pseudonym(self):
        for i in ("BK482913", "depot_BENNANI", ""):
            if i:
                with self.assertRaises(ValueError):
                    Journal(i)
        self.assertNotEqual(nouvel_id("depot"), nouvel_id("depot"))


class TestLecture(Base):
    def test_by_submission_kind_and_period(self):
        with mock.patch("audit.journal.maintenant", side_effect=[f"2026-12-0{i}T10:00:00.000Z" for i in range(1, 7)]):
            a = self.remplir(3)
            b = self.journal()
            for t in ("envoi", "envoi", "erreur"):
                b.ajouter(t, "code")
        ids = lambda **k: [r["id"] for r in lecture.evenements(**k)]
        self.assertEqual((ids(id_depot=a.id_depot), ids(type="envoi"), ids(type="envoi", id_depot=a.id_depot)), ([1, 2, 3], [4, 5], []))
        self.assertEqual(ids(depuis="2026-12-02", jusqu_a=datetime(2026, 12, 5, tzinfo=timezone.utc)), [2, 3, 4])

    def test_exports(self):
        self.journal().ajouter("envoi", "code", "=cmd()", "ok", outil="click")
        self.assertEqual(json.loads(lecture.exporter())[0]["detail"], {"outil": "click"})
        r = list(csv.DictReader(io.StringIO(lecture.exporter("csv"))))
        self.assertEqual((len(r), r[0]["cible"]), (1, "'=cmd()"))


class TestEffacement(Base):
    def test_only_on_request_and_only_that_submission(self):
        a, b, c = self.remplir(3), self.remplir(2), self.remplir(1)
        a.ajouter("envoi", "code")
        with self.assertRaises(ValueError):
            maintenance.supprimer_depot(a.id_depot, demande_utilisateur=False)
        avant = lecture.evenements(b.id_depot)
        self.assertEqual(maintenance.supprimer_depot(a.id_depot, demande_utilisateur=True), 4)
        self.assertEqual((lecture.evenements(a.id_depot), lecture.evenements(b.id_depot)), ([], avant))
        s = lecture.suppressions()[0]
        self.assertEqual((s["id_depot"], s["motif"], s["lignes"], s["plages"]), (a.id_depot, "demande_utilisateur", 4, "1-3,7"))
        self.assertTrue(lecture.verifier_chaine().ok)
        # la connexion déjà ouverte continue, les identifiants effacés ne servent plus, les refus tiennent toujours
        self.assertEqual(c.ajouter("envoi", "code"), 8)
        with self.assertRaises(sqlite3.IntegrityError):
            self.brut("DELETE FROM evenements")
        self.assertEqual(lecture.verifier_chaine()[:2], (True, 4))
        self.assertNotIn(b"Champ 2", b"".join(f.read_bytes() for f in Path(self.db).parent.iterdir()))

    def test_retention(self):
        vieux = base.iso(datetime.now(timezone.utc) - timedelta(days=31))
        with mock.patch("audit.journal.maintenant", return_value=vieux):
            a, b = self.remplir(2), self.remplir(2)
        b.ajouter("envoi", "code")                                # encore actif : gardé en entier
        self.assertEqual(maintenance.purger(), {a.id_depot: 2})
        self.assertEqual((len(lecture.evenements(b.id_depot)), lecture.suppressions()[0]["motif"], maintenance.purger()), (3, "conservation", {}))
        self.assertTrue(lecture.verifier_chaine().ok)
        with mock.patch.dict(os.environ, {"FUNDPILOT_AUDIT_JOURS": "7"}):
            self.assertEqual(maintenance.jours_de_conservation(), 7)


class TestConcurrence(Base):
    def test_threads_and_processes_write_together(self):
        code = ("import sys; from audit import Journal\nfor d in (sys.argv[1], None):\n j = Journal(d)\n"
                " for i in range(25): j.ajouter('action_agent', 'code', 'P', 'ok', i=i)\n")
        commun = self.remplir(1)
        procs = [subprocess.Popen([sys.executable, "-c", code, commun.id_depot], cwd=RACINE, stderr=subprocess.PIPE) for _ in range(3)]
        erreurs = []

        def ecrire():
            try:
                for i in range(25):
                    commun.ajouter("action_agent", "code", "T", "ok", i=i)
            except Exception as e:
                erreurs.append(e)
        fils = [threading.Thread(target=ecrire) for _ in range(3)]
        for f in fils:
            f.start()
        maintenance.supprimer_depot(self.remplir(1).id_depot, demande_utilisateur=True)      # même pendant un effacement
        for f in fils:
            f.join()
        for p in procs:
            self.assertEqual((p.wait(60), p.stderr.read()), (0, b""))
            p.stderr.close()
        self.assertEqual(erreurs, [])
        self.assertEqual(lecture.verifier_chaine(), (True, 1 + 75 + 150, None, ""))
        with closing(sqlite3.connect(self.db)) as cx:
            self.assertEqual(cx.execute("PRAGMA integrity_check").fetchone()[0], "ok")


class TestChemin(unittest.TestCase):
    def test_the_default_base_is_never_versioned(self):
        with mock.patch.dict(os.environ, {"FUNDPILOT_AUDIT_DB": ""}):
            p = chemin_base()
        self.assertEqual(p, RACINE / "data" / "audit" / "journal.sqlite")
        self.assertIn("data/audit/", (RACINE / ".gitignore").read_text(encoding="utf-8").splitlines())


if __name__ == "__main__":
    unittest.main(verbosity=2)
