"""Suivi des demandes : statuts, retard, aucune donnée d'identité, export et suppression.
Lancer :  python -m unittest services.test_tracker"""
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from services import test_services as T                     # d'abord : il neutralise les clés et n8n
from services import ServiceError, local, texts, tracker

D = date(2026, 3, 2)
PID, NO_DELAY = "intelaka", "damane_express"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "suivi.json"
        p = mock.patch.dict(os.environ, {"FUNDPILOT_TRACKER": str(self.file)})
        p.start()
        self.addCleanup(p.stop)

    def one(self, today=D, pid=PID):
        return next(a for a in tracker.view(today)["applications"] if a["programme_id"] == pid)


class TestStatus(Base):
    def test_the_events_move_the_status_forward_only(self):
        tracker.pursued(PID, D)
        self.assertEqual(self.one()["status"], "draft")
        tracker.dossier_built(PID, D)
        self.assertEqual(self.one()["status"], "dossier_ready")
        tracker.emailed(PID, D)
        self.assertEqual((self.one()["status"], self.one()["sent_date"]), ("sent", "2026-03-02"))
        tracker.submitted(PID, "DEMO-2026-0A1B2C3D", today=D)
        self.assertEqual((self.one()["status"], self.one()["receipt_number"]), ("receipt_received", "DEMO-2026-0A1B2C3D"))
        for again in (tracker.pursued, tracker.dossier_built, tracker.emailed):
            again(PID, D + timedelta(1))
        self.assertEqual((self.one()["status"], self.one()["sent_date"]), ("receipt_received", "2026-03-02"))
        self.assertEqual(self.one(D + timedelta(1))["status"], "waiting")

    def test_the_answer_is_set_by_hand_and_can_be_undone(self):
        tracker.pursued(PID, D)
        with self.assertRaises(ServiceError):
            tracker.set_answer(PID, "accepted")
        tracker.mark_sent(PID, today=D)
        with self.assertRaises(ServiceError):
            tracker.set_answer(PID, "peut-être")
        tracker.set_answer(PID, "accepted", D)
        self.assertEqual((self.one()["status"], self.one()["outcome"]), ("answered", "accepted"))
        tracker.set_answer(PID, "", D)
        self.assertEqual((self.one()["status"], self.one()["outcome"]), ("sent", None))

    def test_a_new_filing_after_a_request_for_documents(self):
        tracker.submitted(PID, "R-001", today=D)
        tracker.set_answer(PID, "more_documents", D)
        tracker.dossier_built(PID, D)                       # reconstruire n'efface pas la réponse
        self.assertEqual(self.one()["outcome"], "more_documents")
        tracker.mark_sent(PID, today=D + timedelta(3))
        a = self.one(D + timedelta(3))
        self.assertEqual((a["status"], a["outcome"], a["receipt_number"], a["sent_date"]), ("sent", None, None, "2026-03-05"))
        tracker.set_answer(PID, "accepted", D)
        with self.assertRaises(ServiceError):
            tracker.mark_sent(PID, today=D)

    def test_the_sent_date_is_checked(self):
        tracker.pursued(PID, D)
        for bad in ("2026-03-03", "hier", "1890-01-01", 5):
            with self.assertRaises(ServiceError):
                tracker.mark_sent(PID, bad, D)
        self.assertEqual(self.one()["status"], "draft")

    def test_every_status_and_outcome_has_its_fixed_next_action(self):
        self.assertTrue({*tracker.STATUSES} - {"answered"} | {*tracker.OUTCOMES} <= {*tracker.NEXT})

    def test_the_session_events_count_once(self):
        job = T.FakeJob({"status": "submitted", "reference": "DEMO-2026-00000001"}, alive=False)
        self.addCleanup(T.sjob.clean, job.name)
        ss = {"sel_programs": [PID, NO_DELAY], "sub_job": {PID: job.name}}
        mail = [{"request_id": "d1", "status": "queued", "program_ids": [NO_DELAY]}]
        tracker.follow(ss, mail)
        self.assertEqual((self.one()["receipt_number"], self.one(pid=NO_DELAY)["status"]), ("DEMO-2026-00000001", "draft"))
        tracker.follow(ss, [{**mail[0], "status": "sent"}])
        self.assertEqual(self.one(pid=NO_DELAY)["status"], "sent")
        tracker.delete_all()
        tracker.follow(ss, [{**mail[0], "status": "sent"}])
        self.assertEqual(tracker.view()["applications"], [])

    def test_a_failure_never_blocks_the_work(self):
        with mock.patch.object(tracker.FILE, "write", side_effect=OSError), self.assertLogs("fundpilot", "WARNING"):
            tracker.follow({"sel_programs": [PID]})


class TestOverdue(Base):
    def test_overdue_from_the_expected_date_until_the_answer(self):
        tracker.pursued(PID, D)
        tracker.mark_sent(PID, today=D)
        due = D + timedelta(texts.PROGS[PID]["response_delay_days"])
        self.assertEqual(self.one()["expected_response_date"], due.isoformat())
        self.assertFalse(self.one(due - timedelta(1))["overdue"])
        a = self.one(due)
        self.assertTrue(a["overdue"])
        self.assertEqual(a["next_action"], tracker.NEXT["overdue"])
        self.assertIn("02/03/2026", a["follow_up"])
        tracker.set_answer(PID, "refused", due)
        self.assertFalse(self.one(due + timedelta(90))["overdue"])

    def test_no_delay_no_warning(self):
        self.assertNotIn("response_delay_days", texts.PROGS[NO_DELAY])
        tracker.pursued(NO_DELAY, D)
        tracker.mark_sent(NO_DELAY, today=D)
        a = self.one(D + timedelta(999), NO_DELAY)
        self.assertEqual((a["expected_response_date"], a["overdue"], a["follow_up"]), (None, False, ""))

    def test_every_delay_of_the_knowledge_base_cites_its_source(self):
        for pid, p in texts.PROGS.items():
            if "response_delay_days" in p:
                self.assertIn(p["response_delay_source"], texts.SOURCES, pid)


class TestNoIdentity(Base):
    def setUp(self):
        super().setUp()
        self.known = local.known_identity(T.ready_session())
        tracker.pursued(PID, D)
        tracker.mark_sent(PID, today=D)

    def test_a_cin_a_name_or_contact_details_cannot_be_stored(self):
        before = self.file.read_bytes()
        for note in ("Ma CIN est AB123456", "cin ab123456", "A B 1 2 3 4 5 6", "AB-123456", "Dossier de BENNANI", "voir avec Youssef", "Mme Alaoui a appelé", "appeler le 0612345678",
                     "+212 6 12 34 56 78", "a.b@example.com", "12 rue Atlas", "compte 011780000012345678901234", "I<MARAB123456<<<<", "x" * 281):
            with self.assertRaises(ServiceError, msg=note):
                tracker.set_note(PID, note, self.known, D)
        for number in ("AB123456", "ab-123456", "Bennani", "0612345678", "deux mots", "é", "", "x" * 41):
            with self.assertRaises(ServiceError, msg=number):
                tracker.set_receipt(PID, number, self.known, D)
        self.assertEqual(self.file.read_bytes(), before)

    def test_an_unexpected_field_cannot_be_stored(self):
        for extra in ({"name": "BENNANI"}, {"cin": "AB123456"}, {"documents": ["cin.pdf"]}, {"answers": {}}):
            with self.assertRaises(ServiceError):
                tracker._update(PID, lambda rec, e=extra: rec.update(e))
        self.assertEqual(set(json.loads(self.file.read_text(encoding="utf-8"))[PID]), tracker.KEYS)

    def test_an_ordinary_note_is_accepted(self):
        for note in ("Rendez-vous le 12/03/2026 à 10 h, agence Agdal.", "Prêt de 250 000 DH accordé, DH 250000 au total, 60 mois.", "Rappeler la banque de 120000 clients.", ""):
            tracker.set_note(PID, note, self.known, D)
            self.assertEqual(self.one()["note"], note)

    def test_the_agent_receipts_are_accepted_even_when_they_look_like_a_cin(self):
        tracker.submitted(PID, "DEMO-2026-AB123457", self.known, D)
        self.assertEqual(self.one()["receipt_number"], "DEMO-2026-AB123457")


class TestFile(Base):
    def test_export_and_delete(self):
        for pid in (PID, NO_DELAY):
            tracker.pursued(pid, D)
        out = json.loads(json.dumps(tracker.export(D)))
        self.assertEqual({a["programme_id"] for a in out["applications"]}, {PID, NO_DELAY})
        self.assertIn("next_action", out["applications"][0])
        tracker.delete(PID)
        self.assertEqual([a["programme_id"] for a in tracker.view()["applications"]], [NO_DELAY])
        with self.assertRaises(ServiceError):
            tracker.delete(PID)
        tracker.delete(NO_DELAY)
        self.assertFalse(self.file.exists())

    def test_an_unreadable_file_is_set_aside_then_deleted_with_the_rest(self):
        self.file.write_text("{oups", encoding="utf-8")
        with self.assertLogs("fundpilot", "WARNING"):
            self.assertEqual(tracker.view()["applications"], [])
        self.assertEqual([f.read_text() for f in self.file.parent.iterdir()], ["{oups"])
        tracker.delete_all()
        self.assertEqual(list(self.file.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
