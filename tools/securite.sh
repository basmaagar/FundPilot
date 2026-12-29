#!/bin/sh
# Contrôle de sécurité (secrets, paquets Python et npm) : liste seulement, ne corrige rien. Voir tools/securite.py.
racine=$(cd "$(dirname "$0")/.." && pwd)
for python in "$racine/.venv/bin/python" "$racine/.venv/Scripts/python.exe" python3 python; do
  command -v "$python" >/dev/null 2>&1 && exec "$python" "$racine/tools/securite.py" "$@"
done
echo "Python est introuvable." >&2
exit 2
