# Passerelle Bluetooth vers Sonos Play:3

Un Raspberry Pi donne le Bluetooth à une enceinte Sonos qui n'en a pas : tout se pilote depuis Deezer, ou une autre app Android.

**Installer : suivre le [tutoriel](DEPLOIEMENT.md).** Validé sur un seul matériel : Raspberry Pi 4 et Sonos Play:3.
Projet personnel, sans lien avec Sonos ni Deezer, fourni sans garantie.

Le téléphone envoie le son au Pi en Bluetooth. Le Pi le transmet à la Play:3 en WAV (ou en MP3 320 kbit/s) sur le réseau local.

    Deezer > Bluetooth > PipeWire > passerelle.py (HTTP) > Play:3

## Utilisation
1. Choisir le nom du Pi comme sortie Bluetooth du téléphone.
2. Lancer un titre. Le son sort après 1 à 3 secondes.

- Les boutons de volume du téléphone règlent la Play:3, de 0 au plafond `VOLUME_MAX` (40 sur 100 par défaut), par pas de 1 à 3.
  Le réglage va dans un seul sens : après un changement dans l'app Sonos, le premier appui ramène l'enceinte au niveau du téléphone.
- La pause coupe l'enceinte en 3 secondes environ.
- Un changement de titre s'entend avec moins d'une seconde de retard, plus le délai Bluetooth (environ 4 secondes en MP3).
- Si une autre app prend l'enceinte, la passerelle la laisse jusqu'à la prochaine lecture sur le téléphone.
- La passerelle n'appelle jamais un téléphone : c'est toujours lui qui se connecte, aussi après un redémarrage du Pi.
- Deux téléphones peuvent être connectés : le dernier qui lance la lecture prend l'enceinte et l'autre est mis en pause.
  Les boutons de volume suivent le téléphone qui joue. Changer de téléphone ne change pas le volume, le premier appui si.
- La passerelle remplace la source en cours sur l'enceinte. Son volume ne change que par les boutons du téléphone.

## Installation
Voir le [tutoriel](DEPLOIEMENT.md). L'installation ne demande pas sudo et ne modifie aucun fichier existant. Elle crée :
- `config/passerelle.env` : adresses et réglages, jamais publiés
- `~/.config/systemd/user/passerelle-sonos.service`
- `~/.config/wireplumber/bluetooth.lua.d/51-passerelle-sonos.lua`
- `~/.config/wireplumber/main.lua.d/51-passerelle-sonos.lua`
- avec WirePlumber 0.5 et plus, à la place des deux précédents : `~/.config/wireplumber/wireplumber.conf.d/51-passerelle-sonos.conf`

Le service s'exécute depuis ce dossier : relancer `sh installer.sh` s'il est déplacé.

## Ajouter un téléphone

    python3 appairer.py

Puis suivre l'[étape 5 du tutoriel](DEPLOIEMENT.md#5-appairer-le-téléphone).

## Réglages
Ils sont tous dans `config/passerelle.env` : [rôle de chacun](DEPLOIEMENT.md#4-installer), [modèle](config/passerelle.env.example).

## Changer le plafond de volume
Modifier `VOLUME_MAX` dans `config/passerelle.env`, puis relancer le service avec la commande ci-dessous. Plus bas = réglage plus fin.

## Changer de format
Dans `config/passerelle.env` : `FORMAT=wav` (réactif) ou `FORMAT=mp3` (plus lent, mais résiste mieux aux coupures). Puis :

    systemctl --user restart passerelle-sonos

Si l'enceinte se fige en WAV, la débrancher 10 secondes et passer en MP3.

## Diagnostic

    systemctl --user status passerelle-sonos        # état
    journalctl --user -u passerelle-sonos -f        # événements en direct
    bluetoothctl info                               # téléphone connecté ?
    bluetoothctl show | grep -E 'Pairable|Discoverable'    # les deux doivent être à « no »
    python3 essais/essai_flux.py IP_SONOS IP_PI --etat     # état de l'enceinte, lecture seule
    python3 essais/test_fausse_enceinte.py          # logique du service, sans son

| Symptôme | À vérifier |
|---|---|
| Rien ne sort, journal vide | La sortie choisie sur le téléphone est bien le Pi |
| « reseau pas encore pret » sans fin | L'adresse du Pi a changé : [la corriger](DEPLOIEMENT.md#si-une-adresse-change) |
| « enceinte injoignable » sans fin | Adresse de la Play:3 : [la corriger](DEPLOIEMENT.md#si-une-adresse-change). Si elle répond au ping mais pas aux commandes, la débrancher 10 secondes |
| Coupures | Lignes « qualite : … s de son perdu » dans le journal. Absentes : le problème est après le Pi (réseau ou enceinte) |
| Son très faible | Les fichiers `51-passerelle-sonos` sont en place, et le contrôle de l'étape 6 du tutoriel |
| Son sur aucune sortie, service arrêté | Normal : le son Bluetooth ne va jamais sur la prise casque du Pi |

## Mise à jour et redéploiement
Voir [Mettre à jour](DEPLOIEMENT.md#mettre-à-jour) et [Redéployer sur une carte SD ou un Pi neuf](DEPLOIEMENT.md#redéployer-sur-une-carte-sd-ou-un-pi-neuf).

## Limites connues
- Jamais essayés : vraie perte de signal Bluetooth, plus de 3 h 20 de lecture d'affilée, WirePlumber 0.5 et plus, groupes d'enceintes.

## Sécurité
- Flux en IPv4 sur l'adresse locale du Pi, refusé à tout autre appareil que la Play:3. Ne pas rediriger le port 8090 dans la box.
- Service sans droits root, système de fichiers en lecture seule. Aucun mot de passe utilisé ni journalisé.
- Appairage fermé en dehors de `appairer.py`, et refermé à chaque démarrage du service.

## Désinstallation complète

    sh installer.sh --desinstaller
    bluetoothctl remove ADRESSE_DU_TELEPHONE     # adresse : bluetoothctl devices
    sudo rfkill block bluetooth                  # seulement si le Bluetooth ne sert à rien d'autre

Si le rappel de BlueZ a été désactivé (étape facultative du tutoriel), remettre le réglage d'origine :

    sudo sed -i 's/^ReconnectAttempts=0/#ReconnectAttempts=7/' /etc/bluetooth/main.conf
    sudo systemctl restart bluetooth

Supprimer ensuite ce dossier, et oublier le Pi sur le téléphone.

## Licence
[MIT](LICENSE)
