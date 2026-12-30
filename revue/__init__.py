"""La revue du dossier : trois agents relisent le business plan, les prévisions financières et le CV avant tout envoi.

    filtre        ce que le modèle ne reçoit jamais (identité, coordonnées), remplacé avant l'envoi et remis en place au retour
    matiere       les documents construits, leurs textes révisables, les calculs et la fiche du programme
    criteres      la grille de 10 critères par document (la note) et la liste de contrôle de la fiche : du code, sans modèle
    verificateur  les outils du Vérificateur : nombres, noms, dates, différence de texte ; du code, sans modèle
    modele        l'appel au modèle : 15 s, une relance au plus, 60 s par revue, arrêt immédiat
    outils        les outils de chaque agent, tous filtrés et notés dans audit/
    graphe        la boucle LangGraph : Rédacteur, Banquier, révision, Vérificateur, trois tours au plus
    session       une revue : son fil d'exécution, ses messages, l'arrêt et la décision de la personne
    evaluate      les mesures du rapport

Le modèle ne décide aucune éligibilité, ne calcule rien, ne note rien. Rien n'est remplacé dans le dossier sans un clic."""
