# Reich im Kopf – Automatik

Jeden Tag ca. 4:15 Uhr baut GitHub Actions ein ~15-Minuten-Video:
Nachrichten → Chefredaktion → Experten-KIs (Gratis-Anbieter) → Faktencheck → Kursdaten →
ElevenLabs-Stimme „Helmut“ → Vorlage `render/stage.html` → Upload.

- `pipe/make.py` – kompletter Ablauf, `pipe/konzept.md` – Kanalkonzept für alle KIs
- `render/` – Video-Vorlage (Look von Video 2) und Abfilm-Skript
- `state/history.json` – bereits gemachte Themen (keine Wiederholung)
- Schlüssel liegen nur in *Settings → Secrets and variables → Actions*, nie im Code.
