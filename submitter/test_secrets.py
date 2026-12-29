"""Aucun mot de passe : ni demandé, ni saisi, ni gardé, ni journalisé, ni envoyé au modèle.  python -m unittest submitter.test_secrets"""
import json
import unittest

from submitter import test_submitter as T                       # d'abord : il neutralise les clés et n8n

from services import ServiceError
from services import portal as svc
from submitter import needs, valeurs
from submitter.agent import run_agent
from submitter.browser import Portal
from submitter.policy import GeminiPolicy, rule_policy
from submitter.secrets_interdits import MESSAGE, champ_secret, libelle_secret

SECRET = "Secret-fictif-123"
OUI = ("Mot de passe", "Votre mot de passe *", "Password", "Passcode", "Code PIN", "Code secret", "Code reçu par SMS", "Code de vérification", "Code d'accès", "Code à usage unique", "CVV", "MDP", "كلمة المرور")
CHAMPS = ("<input id=x type=password><label for=x>Clé</label>", "<label for=x>Mot de passe</label><input id=x type=text>",
          "<label for=x>Saisie</label><input id=x type=text autocomplete=one-time-code>")


class TestLibelles(unittest.TestCase):
    def test_secret_labels_are_recognised(self):
        for t in OUI:
            self.assertTrue(libelle_secret(t), t)

    def test_no_field_of_the_portal_nor_question_of_fundpilot_is_one(self):
        import re
        from pathlib import Path
        js = (Path(__file__).resolve().parent.parent / "portal" / "fields.js").read_text(encoding="utf-8").replace("\\'", "’")
        labels = [x for bloc in re.findall(r"label: \[(.*?)\]", js) for x in re.findall(r"'([^']+)'", bloc)]
        self.assertGreater(len(labels), 40)
        for t in labels + [s[k] for s in needs.CATALOGUE.values() for k in ("label", "question")]:
            self.assertFalse(libelle_secret(t), t)

    def test_only_the_old_demo_page_may_receive_its_fictional_code(self):
        c = {"kind": "textbox", "id": "login-code", "label": "Code d'accès", "ref": "r2", "secret": True}
        self.assertFalse(champ_secret({"h1": "Connexion au guichet"}, c))
        for snap, champ in (({"h1": "Connexion"}, c), ({"h1": "Connexion au guichet"}, {**c, "masque": True}), ({"h1": "Connexion au guichet"}, {**c, "label": "Mot de passe"}),
                            ({"h1": "Connexion au guichet"}, {**c, "id": "autre"})):
            self.assertTrue(champ_secret(snap, champ))
            with self.assertRaises(valeurs.Refus):
                valeurs.pour_champ(T.facts_for(files={}), snap, champ, "portail.code_acces")


class TestReponses(unittest.TestCase):
    def test_an_answer_that_would_be_a_password_is_refused_and_never_becomes_a_fact(self):
        key = needs.key_for_label("Mot de passe")
        self.assertTrue(needs.validate(key, SECRET))
        f = needs.apply(T.facts_for(files={}), {key: SECRET, "extra:Numéro de quittance": "42"})
        self.assertNotIn(SECRET, str(f.items))
        self.assertIn("42", str(f.items))

    def test_the_page_that_completes_a_run_does_not_store_it(self):
        from unittest import mock
        c = mock.Mock(ss={}, pid="intelaka", needs=[], held={}, job=None)
        with mock.patch.object(svc, "_result", return_value={"missing": [{"label": "Mot de passe", "kind": "text"}]}), self.assertRaises(ServiceError) as e:
            svc.complete(c, {"Mot de passe": SECRET}, {}, None)
        self.assertNotIn(SECRET, str(c.ss) + str(e.exception))
        c._go.assert_not_called()


class TestDansLaPage(T.Base):
    def lancer(self, champ, politique, ask):
        demandes = []
        with Portal(f"{self.srv.base}?today={T.TODAY}&captcha=off", approve=lambda s: self.fail("aucun envoi")) as portal:
            portal.page.evaluate("""(champ) => { const m = document.querySelector('main'); m.innerHTML = '<h1>Votre compte</h1><form>' + champ + '<button>Suivant</button></form>'; }""", champ)
            portal.page.fill("#x", SECRET)                        # la personne en avait déjà tapé un
            snap = portal.snapshot()
            facts = T.facts_for()
            res = run_agent(politique(facts), portal, facts, ask=(lambda *a: demandes.append(a) or SECRET) if ask else None, program="intelaka")
            self.assertEqual(portal.page.input_value("#x"), SECRET)     # l'agent n'y a pas touché
        return res, demandes, snap

    def test_the_run_stops_and_asks_nobody(self):
        for champ in CHAMPS:
            for ask in (True, False):
                with self.subTest(champ=champ, ask=ask):
                    res, demandes, snap = self.lancer(champ, lambda f: rule_policy(f, "intelaka", ask), ask)
                    self.assertEqual((res["status"], res["summary"], res["missing"], demandes), ("cannot_continue", MESSAGE, [], []))
                    self.assertNotIn(SECRET, json.dumps([res["events"], res["trace"]], ensure_ascii=False))
                    if "Mot de passe" not in champ:               # reconnu à son type : la valeur n'est même pas lue
                        self.assertNotIn(SECRET, json.dumps(snap))

    def test_a_model_cannot_get_it_either(self):
        envois = []
        def politique(facts):
            def transport(path, body):
                envois.append(json.dumps(body, ensure_ascii=False))
                return {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "ask_user", "args": {"ref": "r1"}}}]}}]}
            return GeminiPolicy(facts, "Intelaka", key="k", transport=transport, interactive=True, min_interval=0)
        res, demandes, _ = self.lancer(CHAMPS[0], politique, True)
        self.assertEqual((res["status"], res["summary"], demandes), ("cannot_continue", MESSAGE, []))
        self.assertNotIn(SECRET, " ".join(envois))


if __name__ == "__main__":
    unittest.main()
