"""Imported first by the dossier tests: their refused texts go to a temporary audit log, never to data/audit."""
import os
import tempfile

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["FUNDPILOT_AUDIT_DB"] = _TMP.name + "/journal.sqlite"
