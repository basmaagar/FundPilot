"""SPECIMEN supporting documents for the demonstration only (synthetic identity, fictional company).

Every page says, in large letters across the page and in a banner, that it is a specimen without any value. They carry no letterhead, stamp, logo or
name of a real bank, administration or operator, and no official layout: they only let a demo run from the first screen to the portal receipt.
The identity card (and any other identity document) is never generated. The page offers this only in demonstration mode, never for a real dossier."""
import re

from . import finance

WATERMARK = "SPÉCIMEN - DÉMONSTRATION"
BANNER = "SPÉCIMEN FICTIF SANS AUCUNE VALEUR - généré par FundPilot pour une démonstration"
NEVER = ("cin_copy", "mre_status_proof")           # identity documents: never produced


def _esc(t):
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text, width=88):
    out, line = [], ""
    for w in str(text).split():
        if len(line) + len(w) + 1 > width:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    return out + [line] if line else out


def pdf(title, lines):
    """A one-page A4 PDF (standard fonts only, no dependency). lines: strings; '## x' is a sub-heading; '' a blank line."""
    body = ["BT /F2 9 Tf 0.55 0.1 0.1 rg 40 812 Td (" + _esc(BANNER) + ") Tj ET",
            "q 0.88 0.88 0.88 rg BT /F2 44 Tf 0.7071 0.7071 -0.7071 0.7071 70 190 Tm (" + _esc(WATERMARK) + ") Tj ET Q",
            "BT /F2 16 Tf 0 g 40 770 Td (" + _esc(title) + ") Tj ET"]
    y = 740
    for raw in lines:
        head = raw.startswith("## ")
        for part in (_wrap(raw[3:] if head else raw) or [""]):
            if y < 60:
                break
            body.append(f"BT /{'F2' if head else 'F1'} {11 if head else 10} Tf 0 g 40 {y} Td ({_esc(part)}) Tj ET")
            y -= 18 if head else 14
    body.append("BT /F2 9 Tf 0.55 0.1 0.1 rg 40 30 Td (" + _esc(BANNER) + ") Tj ET")
    stream = "\n".join(body).encode("cp1252", "replace")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    return bytes(out)


TITLES = {"rc_extract": "Extrait de registre", "statuts": "Statuts", "quotes_proforma": "Devis / facture pro forma", "lease_or_title": "Contrat de bail",
          "bank_statements": "Relevés bancaires", "financial_statements": "États de synthèse", "tax_compliance_certificate": "Attestation de situation fiscale",
          "cnss_certificate": "Attestation d'affiliation sociale", "no_incident_certificate": "Attestation d'absence d'incident de paiement",
          "residence_certificate": "Certificat de résidence", "diplomas_experience": "Attestations de formation et d'expérience",
          "fiscal_identifiers": "Identifiants de l'entreprise", "pv_board": "Procès-verbal"}
REAL_NAMES = ("tamwilcom", "cnss", "anapec", "dgi", "tahfiz", "idmaj", "indh", "cri", "mdm", "bank al", "attijari", "cih", "bmce", "maroc", "marocain")


def title_for(piece_id, label):
    """A generic title: never the name of a real organisation, even when the programme's label contains one."""
    if piece_id in TITLES:
        return TITLES[piece_id]
    clean = re.sub(r"\([^)]*\)", "", label).strip(" ,;:-")
    low = clean.lower()
    return clean if clean and not any(re.search(rf"\b{n}\b", low) for n in REAL_NAMES) else "Pièce justificative"


def _m(x):
    return finance.fmt(x) + " MAD"


def _page(piece_id, label, rec, idt):
    who = " ".join(x for x in (idt.get("first_name"), idt.get("last_name")) if x).title() or "Porteur fictif"
    co, city = rec.get("company_name") or "Entreprise fictive", rec.get("city") or "-"
    items = rec.get("investment_items") or []
    head = ["Document de démonstration : toutes les informations sont fictives.", "", f"Entreprise : {co}", f"Ville : {city}", f"Porteur du projet : {who}", ""]
    if piece_id == "quotes_proforma":
        return ("Devis / facture pro forma (fictif)", head + ["## Postes chiffrés"] + [f"- {i['label']} : {_m(i['amount_mad'])} (fournisseur fictif n°{n})" for n, i in enumerate(items, 1)] +
                ["", f"Total : {_m(sum(int(i['amount_mad']) for i in items))}", "Validité : 30 jours (fictive)."])
    if piece_id == "lease_or_title":
        return ("Contrat de bail (fictif)", head + ["## Objet", f"Local décrit par le porteur : {rec.get('premises') or 'non précisé'}.", "", "Bailleur : personne fictive.",
                                                    "Les clauses de ce document n'existent pas : il sert uniquement à remplir l'emplacement « bail » du dossier."])
    if piece_id == "bank_statements":
        return ("Relevés bancaires (fictifs)", head + ["## Six derniers mois", "Les mouvements et soldes ne sont pas réels.", "", "Apport personnel annoncé : " + _m(rec.get("own_contribution_mad") or 0)])
    if piece_id == "statuts":
        return ("Statuts (fictifs)", head + ["## Extrait", f"Dénomination : {co}.", f"Siège : {city}.", "Objet : activité décrite dans le projet.", "Les articles de ce document sont fictifs."])
    if piece_id == "rc_extract":
        return ("Extrait de registre (fictif)", head + ["## Mentions", "Immatriculation : fictive, sans numéro réel.", "Ce document n'a aucune valeur légale et n'imite aucun registre existant."])
    if piece_id == "financial_statements":
        return ("États de synthèse (fictifs)", head + ["## Résumé", "Chiffres de démonstration, sans lien avec une comptabilité réelle."])
    return (f"{title_for(piece_id, label)} (fictif)", head + ["## Contenu", "Pièce de démonstration : elle remplace le vrai document le temps d'un essai."])


def make(needs, record, identity):
    """-> {piece id: (file name, bytes)} for the pieces in `needs` (see pieces.needed). Never the identity documents."""
    from .pieces import slug
    out = {}
    for n, p in enumerate(needs, 1):
        if p["id"] in NEVER:
            continue
        title, lines = _page(p["id"], p["label"], record, identity)
        out[p["id"]] = (f"SPECIMEN_{slug(title_for(p['id'], p['label']), 28)}.pdf", pdf(title, lines))
    return out
