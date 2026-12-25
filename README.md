# campus_social_deduction
# Campus Fest : partie réseau

## Prérequis
Python 3.11 ou plus récent.

## Installation
    python -m venv .venv
    source .venv/bin/activate        # Windows : .venv\Scripts\activate
    pip install -r requirements.txt

## Lancement
    python -m server.main_server          # serveur
    python -m tools.bot_client --bots 5   # joueurs de test (--host IP en LAN)
    python -m pytest -q                   # tests

Configuration : `config.json` (IP, port, tick_rate, nombre de joueurs, niveau de log).
Journaux : dossier `logs/`. Exécutables : `python build.py` (résultat dans `dist/`).
En LAN, autoriser le port TCP 8765 dans le pare-feu du serveur.




