# Passerelle Bluetooth vers Sonos Play:3

Objectif : Deezer (Android) > Bluetooth A2DP > ce Pi > HTTP local > Play:3, tout piloté depuis Deezer.

## Etat au 2027-01-01 : TERMINE, les 4 criteres de reussite sont valides par l'utilisateur. Service actif au demarrage.
- Mesure : 5 lancements MP3 de suite sans blocage, suivant/precedent sans interruption du flux, coupure reseau de 12 s
  (reprise seule en ~5 s), coupure Bluetooth (reconnexion seule en ~5 s), relance du service.
- Valide a l'oreille par l'utilisateur : bips de l'etape 2, Deezer en MP3 puis en WAV par le service, son continu et net (2027-01-01).
- WAV : la Play:3 s'etait figee deux fois (port 1400 muet, puis file d'attente perdue) avec un flux sans
  taille annoncee. Avec Content-Length et tailles coherentes : 16 demarrages sur 16 et coupure reseau OK. Cause probable, non prouvee.
- Etape 5 faite : 22 reglages sur 22 transmis en 0,2 s au plus, avec les boutons du telephone. `VOLUME_MAX=50` choisi par l'utilisateur (40 par defaut dans l'installeur) ; 8 = ambiance.
- Avant tout essai risque : sauver le CONTENU de la file Sonos, pas seulement sa position.

## Choix
- `FORMAT` dans `config/passerelle.env` : `wav` (delai ~0,5 s, petite reserve, actif) ou `mp3` (repli : ~3,8 s, grande reserve).
  En WAV, la taille annoncee limite un flux a ~3 h 20 ; ensuite le service relance la lecture (non teste).
- PAUSE_S=2 : Deezer annonce ~1,5 s de pause entre deux titres ; plus court, chaque titre relancerait l'enceinte.
- Volume : a la connexion le telephone annonce 127 avant sa vraie valeur ; `Volume.recoit` prend la premiere autre valeur comme
  repere sans l'appliquer, et ignore un saut direct a 127. Sens unique telephone > enceinte.
- Deux telephones : le dernier qui lance la lecture gagne (choix de l'utilisateur). `Bluetooth.donne` change la source, `Capture.suit`
  vise le noeud par `api.bluez5.address`, l'autre recoit Pause par AVRCP. S'il la refuse, il reprend quand le premier s'arrete.
- La connexion vient toujours du telephone (choix de l'utilisateur, 2027-01-01) : `passerelle.py` n'appelle personne, ni au demarrage ni
  apres une perte de signal. BlueZ a son propre rappel apres une perte de signal (`ReconnectAttempts`, section Policy de
  `/etc/bluetooth/main.conf`) : mis a 0 sur ce Pi avec l'accord de l'utilisateur, original garde dans `main.conf.avant-passerelle`.

- `Enceinte.actif` = il y a quelque chose a arreter ; `Enceinte.pris` = l'enceinte a accepte notre flux. Un depart refuse est retente, jamais pris pour une autre app.
- A l'arret du service, `Enceinte.termine` envoie Stop avant de quitter ; `KillMode=mixed` laisse la capture vivre jusque-la.

## Architecture
- `passerelle.py` : service utilisateur systemd. BlueZ (D-Bus) > decision lecture/pause > commandes UPnP. Serveur HTTP en IPv4 locale, reponse 403 sauf a la Play:3.
- `appairer.py` : ouvre l'appairage 3 min au plus. Retirer l'agent AVANT Pairable=false, sinon BlueZ rouvre.
- `config/` : adresses (modele : `passerelle.env.example`), unite systemd, regles WirePlumber (Lua pour 0.4, `.conf` pour 0.5 et plus, ce dernier jamais essaye).
- `DEPLOIEMENT.md` : tutoriel d'installation sur un Pi vierge. `README.md` : usage, diagnostic, desinstallation.
- `installer.sh [IP]` / `--desinstaller`. Cree `config/passerelle.env` s'il manque, ne le modifie jamais ensuite. Sans sudo, aucun paquet ajoute.
- Depend de la session graphique ouverte automatiquement (PipeWire utilisateur).

## Pieges connus
- WirePlumber memorise le volume par codec : `state.restore-props=false` doit etre dans `stream_defaults.rules`, pas en propriete de noeud.
- `wpctl get-volume` affiche 1.00 alors que `volume` vaut 0,013 : lire `pw-dump`.
- Deezer annonce une pause d'environ 1,5 s entre deux titres.
- `ss -K` est sans effet sur ce noyau.

## Regles
- Ne pas toucher aux autres services du Pi.
- Depot public : jamais d'adresse, de nom d'appareil, d'adresse MAC ni d'identifiant Sonos dans les fichiers. Les reglages restent dans `config/passerelle.env`, ignore par git.
- Demander avant : redemarrage du Pi, mise a jour systeme, depot GitHub. Volume modere (8).
- Rien n'est valide sur l'enceinte sans le retour de l'utilisateur.

## Tests
- `python3 essais/test_fausse_enceinte.py` : logique, sans son ni vraie enceinte. 12 tests OK. `FORMAT=wav` devant pour tester le WAV. Ne reproduit pas le blocage.
- `python3 essais/test_deux_telephones.py` : regle « le dernier gagne », avec de faux telephones. 13 tests OK.
- `essais/essai_flux.py IP_SONOS IP_PI [--etat]` : vraie enceinte ; `--etat` est en lecture seule.

## Essais faits et restants
- Etape 6 (un essai a la fois, retour de l'utilisateur obligatoire) :
  1. Suivant, precedent, pause, lecture depuis Deezer : VALIDE (2027-01-01)
  2. Playlist privee : VALIDE
  3. Deconnexion volontaire : VALIDE, le telephone reste deconnecte
  4. 30 minutes sans coupure : VALIDE (0 interruption mesuree, confirme par l'utilisateur)
  5. Redemarrage du Pi : VALIDE, service et telephone revenus seuls en 8 s, Deezer entendu ensuite
  Appairage et volume : valides aux etapes 3 et 5.

Deux telephones Android reels, regle « le dernier gagne » et volume : VALIDE (2027-01-01).
Relance du service en pleine lecture : Stop recu par l'enceinte, son revenu seul en 4 s : VALIDE (2027-01-01). Depart refuse par l'enceinte : teste seulement avec la fausse enceinte.

Jamais testes : perte de signal reelle, lecture de plus de 3 h 20 d'affilee (limite de taille du flux WAV),
attente du reseau par `main()` lors d'un vrai demarrage (ajoutee apres le redemarrage ; testee avec une adresse absente).
