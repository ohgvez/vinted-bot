# Vinted bot

Cerca un oggetto in un range di prezzo, ordina per convenienza (sconto vs mediana) e in modalità `watch` avvisa dei nuovi annunci.

## Uso
Dalla cartella del progetto:

    .\.venv\Scripts\python.exe vinted_bot.py search "ps5" --min 150 --max 300 --include ps5 --exclude ps4 controller

    .\.venv\Scripts\python.exe vinted_bot.py watch     # legge config.json, controlla ogni N secondi

- `config.json`: ricerche (query, price_from, price_to, include, exclude, min_discount_pct), `interval_seconds`, dominio (`vinted.it`, `vinted.fr`...).
- Telegram (opzionale): crea un bot con @BotFather, metti `token` e `chat_id` in config.json (file locale, non pubblicarlo).
- Al primo avvio di `watch` gli annunci esistenti vengono solo memorizzati (seen.db); gli avvisi partono dai nuovi.

## Note tecniche
Il bot usa l'API JSON che usa il sito stesso: `GET https://api.vinted.<dominio>/svc-catalogue/items` (senza login; header `Locale: it-IT` per avere testi in italiano). Trovata il 2026-12-22 guardando le richieste del sito; il vecchio `/api/v2/catalog/items` risponde 404. E' un'API non documentata: se cambia, va aggiornata `Vinted.search`. Solo per uso personale, intervallo >= 60s.
