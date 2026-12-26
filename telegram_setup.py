"""Collega il bot a Telegram: python telegram_setup.py <TOKEN>
Lancia lo script, poi scrivi 'ciao' al tuo bot: trova la chat, salva tutto in config.json
e manda un messaggio di prova. Gli errori non mostrano mai il token."""
import json
import sys
import time
from pathlib import Path

import requests

CONFIG = Path(__file__).parent / "config.json"

if len(sys.argv) != 2:
    sys.exit("Uso: python telegram_setup.py <TOKEN>")
token = sys.argv[1].strip()


def api(method, **params):
    for attempt in range(5):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                              json=params, timeout=30).json()
        except (requests.RequestException, ValueError) as e:
            # niente str(e): contiene l'URL con il token
            print(f"Rete lenta ({type(e).__name__}), riprovo {attempt + 1}/5...")
            time.sleep(3)
            continue
        if not r.get("ok"):
            sys.exit(f"Telegram rifiuta la richiesta: {r.get('description')} (token sbagliato o revocato?)")
        return r["result"]
    sys.exit("Non riesco a raggiungere api.telegram.org: controlla la connessione e riprova.")


me = api("getMe")["username"]
print(f"Bot collegato a questo token: @{me}  ->  https://t.me/{me}")
print("Ora scrivi 'ciao' a QUEL bot. Resto in ascolto per 2 minuti...")
chat_id, offset, end = None, 0, time.time() + 120
while not chat_id and time.time() < end:
    for u in api("getUpdates", timeout=10, offset=offset):
        offset = u["update_id"] + 1
        if "message" in u:
            chat_id = str(u["message"]["chat"]["id"])
if not chat_id:
    sys.exit(f"Non e' arrivato nessun messaggio a @{me}.")
cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
cfg["telegram"] = {"token": token, "chat_id": chat_id}
CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
api("sendMessage", chat_id=chat_id, text="Bot Vinted collegato.")
print("Fatto, messaggio di prova inviato.")
