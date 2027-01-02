# Tutoriel : installer la passerelle sur un Raspberry Pi

À la fin, le Raspberry Pi apparaît comme une enceinte Bluetooth sur le téléphone, et le son sort sur l'enceinte Sonos.
Compter une demi-heure d'installation, puis une demi-heure d'écoute pour vérifier la stabilité.

## Ce qu'il faut
- Un Raspberry Pi avec Bluetooth, relié de préférence en Ethernet : le Wi-Fi et le Bluetooth partagent la même puce.
- Une enceinte Sonos sur le même réseau local.
- Un téléphone Android. Aucun essai n'a été fait avec un iPhone.

| Élément | Seule configuration validée |
|---|---|
| Matériel | Raspberry Pi 4 Model B, 2 Go, en Ethernet |
| Système | Raspberry Pi OS 12 (bookworm) 64 bits, avec bureau |
| Audio | PipeWire 1.2.7, WirePlumber 0.4.13 |
| Bluetooth | Puce intégrée, BlueZ 5.66 |
| Python, ffmpeg | 3.11.2, 5.1.9 |
| Enceinte | Sonos Play:3 (S3), logiciel 86.12 |

Avec un système plus récent, WirePlumber passe en 0.5 : l'installateur pose alors un autre fichier de réglages,
**jamais essayé**. Le contrôle du niveau sonore (étape 6) dira s'il fonctionne.

> **Avant de commencer :** pendant la mise au point, une Play:3 s'est figée et sa file d'attente a été perdue.
> Enregistrer la file d'attente comme playlist dans l'app Sonos.

## 1. Préparer le système
Installer Raspberry Pi OS 64 bits **avec bureau**. Le son Bluetooth dépend de la session graphique, qui doit s'ouvrir seule :

    sudo raspi-config nonint do_boot_behaviour B4
    sudo reboot

Toute personne ayant accès au Pi aura alors accès à cette session.

## 2. Vérifier les paquets
Ils sont normalement présents sur l'image avec bureau :

    sudo apt install git pipewire pipewire-pulse wireplumber libspa-0.2-bluetooth bluez ffmpeg python3-dbus python3-gi

BlueALSA ne doit pas être installé : il disputerait le Bluetooth à PipeWire.

## 3. Récupérer le code
Avec l'utilisateur dont la session s'ouvre au démarrage :

    git clone https://github.com/Fabilier/passerelle-sonos-bluetooth.git
    cd passerelle-sonos-bluetooth

Le service s'exécute depuis ce dossier. S'il est déplacé, relancer `sh installer.sh`.

## 4. Installer

    sudo rfkill unblock bluetooth
    bluetoothctl power on
    sh installer.sh

Ne pas utiliser sudo pour `installer.sh`. Il cherche l'enceinte, puis crée `config/passerelle.env`.
S'il en trouve plusieurs, il les affiche : relancer avec la bonne adresse, par exemple `sh installer.sh 192.168.1.20`.

| Réglage | Rôle |
|---|---|
| `SONOS_IP` | Adresse de l'enceinte |
| `PI_IP` | Adresse IPv4 du Pi, seule adresse d'écoute du flux |
| `PORT` | 8090. En changer s'il est occupé : `ss -ltn` |
| `PAUSE_S` | Délai avant l'arrêt de l'enceinte. Garder 2 |
| `FORMAT` | `wav` (réactif) ou `mp3` (secours) |
| `VOLUME_MAX` | Volume Sonos quand le téléphone est au maximum |

Après une modification : `systemctl --user restart passerelle-sonos`.

**Écrire ce fichier à la main** (facultatif, si la recherche ne trouve pas l'enceinte ou pour garder d'anciens réglages) :
partir du modèle, y mettre les vraies adresses, puis lancer l'installateur, qui ne le modifiera pas.

    cp config/passerelle.env.example config/passerelle.env
    nano config/passerelle.env
    sh installer.sh

Garder les 6 réglages : s'il en manque un, le programme prend sa propre valeur, parfois différente de celle du modèle.

**Réserver les deux adresses dans la box**, pour qu'elles ne changent pas. Ne jamais y ouvrir le port 8090 vers Internet.

## 5. Appairer le téléphone

    python3 appairer.py

1. Sur le téléphone : Bluetooth > Associer un appareil, puis choisir le nom du Pi.
2. Comparer les deux codes. S'ils sont identiques, répondre `o` ici et accepter sur le téléphone.
3. Désactiver « Appels téléphoniques » pour cet appareil.

L'appairage se referme seul, au plus tard après 3 minutes. Relancer la commande pour chaque téléphone à ajouter. En cas de réinstallation, oublier d'abord l'ancien Pi sur le téléphone.

**Facultatif : laisser les téléphones décider seuls de la connexion.** La passerelle n'appelle jamais un téléphone, mais BlueZ,
le système Bluetooth du Pi, rappelle plusieurs fois un appareil perdu par manque de signal. Pour l'éviter, sauvegarder le fichier,
mettre `ReconnectAttempts=0` dans sa section `[Policy]`, puis relancer le Bluetooth, ce qui déconnecte les téléphones :

    sudo cp -p /etc/bluetooth/main.conf /etc/bluetooth/main.conf.avant-passerelle
    sudo sed -i 's/^#\?ReconnectAttempts=.*/ReconnectAttempts=0/' /etc/bluetooth/main.conf
    sudo systemctl restart bluetooth

## 6. Vérifier

    python3 essais/test_fausse_enceinte.py                    # logique, sans son
    systemctl --user status passerelle-sonos                  # « active (running) »
    bluetoothctl show | grep -E 'Pairable|Discoverable'       # « no » deux fois

Régler le volume du téléphone assez bas, lancer un titre, puis essayer : pause, suivant, précédent, volume, déconnexion.
Écouter ensuite 30 minutes avec `python3 essais/endurance.py`, et finir par un redémarrage du Pi.

**Son très faible** alors que l'enceinte est à un volume normal : PipeWire atténue le signal.
Pendant la lecture, cette commande doit afficher `1.0` :

    pw-dump | python3 -c 'import json,sys; [print(o["info"]["params"]["Props"][0]["volume"]) for o in json.load(sys.stdin) if str(((o.get("info") or {}).get("props") or {}).get("node.name","")).startswith("bluez_input")]'

`wpctl get-volume` affiche 1.00 même quand le signal est atténué : ne pas s'y fier.

## Si l'enceinte se fige
Signe : elle répond au ping, mais plus aux commandes. La débrancher 10 secondes, mettre `FORMAT=mp3` dans
`config/passerelle.env`, puis relancer le service.

## Si une adresse change
`installer.sh` ne corrige pas un fichier existant. Modifier `SONOS_IP` ou `PI_IP` dans `config/passerelle.env`, puis :

    systemctl --user restart passerelle-sonos

Adresse actuelle du Pi : `hostname -I`. Enceintes trouvées sur le réseau : `python3 essais/trouver_sonos.py`.

## Redéployer sur une carte SD ou un Pi neuf
1. Si l'ancien Pi fonctionne encore, copier `config/passerelle.env` ailleurs : c'est le seul fichier utile absent du dépôt.
2. Suivre les étapes 1 à 3.
3. Remettre le fichier dans `config/` et vérifier les deux adresses. Sans copie, passer ce point : l'installateur en crée un.
4. Suivre les étapes 4 à 6. Les appairages ne sont pas repris : oublier l'ancien Pi sur chaque téléphone, puis l'associer de nouveau.

Ne pas laisser deux Pi piloter la même enceinte : sur l'ancien, lancer `sh installer.sh --desinstaller`.

## Mettre à jour

    git pull
    sh installer.sh

Les réglages de `config/passerelle.env` sont conservés. L'usage courant, le dépannage et la désinstallation sont dans [README.md](README.md).
