"""The file that is delivered: a ZIP with one readable pack (Markdown) and one machine-readable pack (JSON) per program.
It holds the data FundPilot prepared (identity fields the user verified, project data, document checklist, questions for
the operator). It never holds an image of the ID card or the selfie."""
import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone

from agents.pack import pack_markdown


def build_zip(packs, program_ids, dossiers=None):
    """-> (bytes, filename, sha256). `packs` is the graph state's {program_id: pack}.
    `dossiers` is {program_id: {file name: bytes}} (the Word files built by dossier.agent); they go under <program_id>/dossier/."""
    dossiers = dossiers or {}
    buf = io.BytesIO()
    stamp = datetime(2000, 1, 1)                         # fixed timestamps: the same packs give the same bytes (idempotency)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        lines = ["FundPilot application pack", "", "Contents:"]
        for pid in program_ids:
            pack = packs[pid]
            for name, data in ((f"{pid}/pack.md", pack_markdown(pack)),
                               (f"{pid}/pack.json", json.dumps(pack, indent=2, ensure_ascii=False, sort_keys=True))):
                info = zipfile.ZipInfo(name, date_time=stamp.timetuple()[:6])
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data.encode("utf-8"))
            files = dossiers.get(pid) or {}
            for fname in sorted(files):
                info = zipfile.ZipInfo(f"{pid}/dossier/{fname}", date_time=stamp.timetuple()[:6])
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, files[fname])
            lines.append(f"- {pid}: {pack['name']} ({pack['institution']})" + (f", with {len(files)} dossier file(s) in {pid}/dossier/" if files else ""))
        lines += ["", "This is a preparation file, not an official application. Check every figure with the operator.",
                  "It contains personal data: share it only with the person you chose."]
        info = zipfile.ZipInfo("README.txt", date_time=stamp.timetuple()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, "\n".join(lines).encode("utf-8"))
    data = buf.getvalue()
    name = "fundpilot_pack_" + "_".join(program_ids)[:60] + ".zip"
    return data, name, hashlib.sha256(data).hexdigest()


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")