# Paperlark

> Arbeitstitel. Status: Entwurf, noch kein lauffähiges Produkt.

KI-gestütztes Dokumenten- und Fotoarchiv für zu Hause, Open Source.

- Dateien per WebDAV in eine Inbox werfen, zum Beispiel automatisch mit FolderSync vom Smartphone
- Text und OCR, Beschreibung und Verschlagwortung mit einem **frei wählbaren Modell** (lokal oder Cloud, OpenAI-kompatibler Endpoint)
- **Alle Fotos** werden vom Vision-Modell beschrieben und sind danach per Text auffindbar
- Ordnerstruktur wird **automatisch erzeugt** und ist rein virtuell: umsortieren, ohne Dateien anzufassen
- Hybrid-Suche (Volltext und Bedeutung) in einer Weboberfläche
- Kalender und Kontakte folgen später

## Schnellstart (Entwicklung)

```bash
cp .env.example .env     # Passwort setzen
docker compose up -d --build
# Oberfläche: http://localhost:8080
```

Mit lokalem Modell (Nvidia-GPU): `docker compose --profile local-ai up -d`

## Aufbau

```
backend/    FastAPI-App (API, WebDAV) und Worker (Pipeline), Python
frontend/   Svelte 5, Vite, TypeScript
deploy/     Proxy-Konfiguration
docs/       Architektur und Entscheidungen
```

Alle Entscheidungen und die Roadmap stehen in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Lizenz

Noch offen (AGPL-3.0 oder Apache-2.0, siehe Architektur, offene Punkte).
