#!/bin/sh
# Installe la passerelle pour l'utilisateur courant, sans sudo.
#   ./installer.sh [ADRESSE_IP_DE_L_ENCEINTE]
#   ./installer.sh --desinstaller
set -eu
D=$(cd "$(dirname "$0")" && pwd)
U="$HOME/.config/systemd/user/passerelle-sonos.service"
W="$HOME/.config/wireplumber"
N=51-passerelle-sonos
R="$D/config/passerelle.env"
if [ "${1:-}" = "--desinstaller" ]; then
    systemctl --user disable --now passerelle-sonos.service 2>/dev/null || true
    rm -f "$U" "$W/bluetooth.lua.d/$N.lua" "$W/main.lua.d/$N.lua" "$W/wireplumber.conf.d/$N.conf"
    systemctl --user daemon-reload
    systemctl --user restart wireplumber.service
    echo "Passerelle retiree. Voir le README pour le telephone et la radio Bluetooth."
    exit 0
fi
version=$(wireplumber --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+' | head -n 1)
[ -n "$version" ] || { echo "WirePlumber introuvable : voir DEPLOIEMENT.md, etape 2." >&2; exit 1; }
# Premiere installation : creer les reglages. Ensuite, ils ne sont plus jamais modifies ici.
if [ -e "$R" ]; then
    [ -z "${1:-}" ] || echo "Adresse ignoree : $R existe deja, le modifier directement."
else
    sonos=${1:-}
    if [ -z "$sonos" ]; then
        echo "Recherche des enceintes Sonos..."
        trouvees=$(python3 "$D/essais/trouver_sonos.py" | grep -E '^[0-9]+\.' || true)
        if [ "$(printf '%s' "$trouvees" | grep -c .)" != 1 ]; then
            printf '%s\n' "${trouvees:-Aucune enceinte trouvee.}" "Relancer avec son adresse : ./installer.sh ADRESSE_IP" >&2
            exit 1
        fi
        echo "Enceinte : $trouvees"
        sonos=${trouvees%% *}
    fi
    printf '%s' "$sonos" | grep -qE '^([0-9]{1,3}\.){3}[0-9]{1,3}$' || { echo "Adresse IPv4 attendue : $sonos" >&2; exit 1; }
    pi=$(ip -4 route get "$sonos" | sed -n 's/.* src \([0-9.]*\).*/\1/p')
    [ -n "$pi" ] || { echo "Adresse du Pi introuvable." >&2; exit 1; }
    printf 'SONOS_IP=%s\nPI_IP=%s\nPORT=8090\nPAUSE_S=2\nFORMAT=wav\nVOLUME_MAX=40\n' "$sonos" "$pi" > "$R"
    echo "Reglages crees dans $R"
fi
# Ces fichiers n'appartiennent qu'a la passerelle : aucun fichier existant n'est modifie.
change=
copie() {
    cmp -s "$1" "$2" && return
    mkdir -p "$(dirname "$2")"
    cp "$1" "$2"
    change=1
}
if [ "$version" = 0.4 ]; then
    copie "$D/config/bluetooth/$N.lua" "$W/bluetooth.lua.d/$N.lua"
    copie "$D/config/main/$N.lua" "$W/main.lua.d/$N.lua"
else
    copie "$D/config/wireplumber-0.5/$N.conf" "$W/wireplumber.conf.d/$N.conf"
    echo "Attention : reglages WirePlumber 0.5 jamais essayes. Verifier le niveau sonore (DEPLOIEMENT.md)."
fi
[ -z "$change" ] || systemctl --user restart wireplumber.service
mkdir -p "$(dirname "$U")"
sed "s|@DOSSIER@|$D|g" "$D/config/passerelle-sonos.service" > "$U"
systemctl --user daemon-reload
systemctl --user enable passerelle-sonos.service
systemctl --user restart passerelle-sonos.service
echo "Passerelle installee et active."
