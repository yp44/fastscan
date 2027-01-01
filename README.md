# FastScan

Numériser une pile de documents à la barre d'espace, sous Linux. FastScan lit la
date écrite sur chaque feuille et s'en sert pour nommer le fichier.

Conçu pour le HP PSC 2355 (pilote HPLIP) ; devrait convenir aux autres scanners à
plat reconnus par SANE.

## Installation

```bash
git clone https://github.com/yp44/fastscan
```

```bash
cd fastscan && ./install.sh
```

Le script gère Debian 12+, Ubuntu 22.04+, Fedora et Arch. FastScan apparaît ensuite
dans le menu des applications.

### Essayer sans installer

Rien à compiler : c'est du Python. PyQt6 et Pillow restent dans le dossier `.venv`.

```bash
python3 -m venv .venv && .venv/bin/pip install PyQt6 pillow
```

```bash
XDG_CONFIG_HOME="$PWD/.config" .venv/bin/python -m fastscan
```

Il faut tout de même que `scanimage`, le pilote `hpaio` et `tesseract` soient présents
sur le système.

## Utilisation

1. Posez la feuille, appuyez sur **Espace** : aperçu rapide.
2. Tracez à la souris la zone du document, puis celle de la date.
3. **Espace** : scan à la résolution choisie, lecture de la date.
4. Autre page ? Posez-la et appuyez sur **+**, autant de fois que nécessaire.
   Sinon, **Espace**.
5. Vérifiez le nom proposé, puis **Espace** : enregistrement. Posez le document suivant et reprenez en 3.

La date est lue sur la première page. En PDF et TIFF, les pages forment un seul
fichier ; en JPEG et PNG, FastScan crée `nom_p1`, `nom_p2`…

| Touche | Effet |
|---|---|
| Espace | étape suivante |
| + | ajoute une page au document |
| Échap | annule le scan en cours, retire la dernière page, ou revient en arrière |
| F5 | nouvel aperçu, pour ajuster les zones |
| Entrée | termine la saisie dans un champ (Espace y écrit une espace) |

Les zones se déplacent et se redimensionnent à la souris. Zones et réglages sont
conservés d'un lancement à l'autre. Un fichier existant n'est jamais écrasé :
FastScan ajoute `_2`, `_3`…

## Date et nom de fichier

| Variable | Sens | 12 mars 2024 |
|---|---|---|
| `%d` | jour | 12 |
| `%m` | mois | 03 |
| `%B` | mois en lettres | mars |
| `%y` | année, 2 chiffres | 24 |
| `%Y` | année, 4 chiffres | 2024 |

- **Date écrite** : format de la date sur la feuille, par exemple `%d/%m/%Y` ou `%d %B %Y`.
- **Modèle de nom** : texte fixe et variables, par exemple `Facture EDF %Y-%m-%d`.

Si la date est illisible, FastScan demande de la saisir. La lecture (Tesseract) est
prévue pour du texte imprimé, pas pour l'écriture manuscrite.

## Essayer sans scanner

`--demo` remplace le scanner par un HP PSC 2355 virtuel. Chaque scan passe à une
nouvelle feuille fictive, avec une autre date :

```bash
.venv/bin/python -m fastscan --demo
```

Avec vos propres images (JPEG, PNG…), une par feuille :

```bash
.venv/bin/python -m fastscan --demo page1.jpg page2.jpg
```

Les réglages de ce mode sont séparés, et les fichiers vont par défaut dans
`Documents/FastScan-demo`. Tesseract reste nécessaire pour lire la date.

## Scanner non détecté

```bash
scanimage -L
```

Le PSC 2355 doit apparaître avec un nom commençant par `hpaio:`. Sinon, vérifiez que
`hpaio` figure dans `/etc/sane.d/dll.conf` ou dans un fichier de `/etc/sane.d/dll.d/`.

## Tests

Sans scanner (un scanner simulé est fourni) :

```bash
python3 -m unittest discover -s tests
```
