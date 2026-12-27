# Paperlark

> Arbeitstitel. Status: lokaler Entwicklungsstack mit Upload, getrennten
> Pipelines für Dokumente und Fotos und selbstfüllenden Ordnern; Suche,
> Authentifizierung und die Sync-App sind noch geplant.

KI-gestütztes Dokumenten- und Fotoarchiv für zu Hause, Open Source.
Das folgende Zielbild enthält noch nicht implementierte Funktionen:

- Dateien per Web-Upload oder später über eine plattformübergreifende App einliefern, die einen lokalen Ordner synchronisiert und eine Schnellsuche per Tastenkürzel bietet
- Text und OCR, Beschreibung und Verschlagwortung mit einem **frei wählbaren Modell** (lokal oder Cloud, OpenAI-kompatibler Endpoint)
- **Alle Fotos** werden vom Vision-Modell beschrieben und sind danach per Text auffindbar
- **Selbstfüllende Ordner:** Der Nutzer legt Ordner an und benennt sie in seiner Sprache; Paperlark ordnet passende Dokumente automatisch zu, auch in mehrere Ordner, und lernt aus Korrekturen. Fotos liegen in einer Mediathek mit Galerieansicht. Physisch werden alle Dateien gemeinsam nach Inhalts-Hash gespeichert
- Hybrid-Suche (Volltext und Bedeutung) in einer Weboberfläche
- Kalender und Kontakte folgen später

## Dokumentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): Ziel, aktueller Stand,
  Ablage und Datenmodell, Ordner und Mediathek, Synchronisation, offene
  Entscheidungen.
- [docs/PIPELINE.md](docs/PIPELINE.md): was mit einer hochgeladenen Datei
  passiert, als lesbarer Pseudocode – Annahme, die Pipelines für Dokumente und
  Fotos, Verschieben zwischen den Bibliotheken, Ordnerabgleich, Aufräumen.
- [backend/AGENTS.md](backend/AGENTS.md): Konventionen für die Arbeit am Backend.

## Schnellstart (Entwicklung)

```bash
cp .env.example .env
# In .env POSTGRES_PASSWORD auf einen zufälligen Hex-Wert setzen,
# z. B. erzeugt mit: openssl rand -hex 32
docker compose up -d --build
# Oberfläche: http://localhost:8080
```

Docker und das Compose-Plugin müssen installiert und gestartet sein.
`/api/health` prüft, ob die API läuft, `/api/ready` zusätzlich die Datenbank.
`docker compose down` stoppt den Stack; Datenbank- und Modellvolume sowie
`./data` bleiben erhalten. Das Datenbankpasswort nach dem ersten Start nicht
ändern, ohne die bestehende Datenbank anzupassen.

Es gibt noch keine Authentifizierung: Der Stack ist nur für die lokale
Entwicklung gedacht, der Port nur über localhost erreichbar. Nicht öffentlich
betreiben.

### Entwicklung mit automatischer Aktualisierung

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build --watch
```

Änderungen im Python-Paket starten API und Worker neu, Änderungen am Frontend
bauen den Proxy neu. Mit `--profile local-ai-cpu` vor `up` startet zusätzlich
Ollama. PostgreSQL ist dann unter `127.0.0.1:5435` erreichbar (`POSTGRES_PORT`
in `.env`). Die Entwicklungs-Compose-Datei schaltet die API frei
(`DEV_API_ENABLED`), die sonst ohne Authentifizierung deaktiviert ist.

Die API führt Migrationen beim Start aus; der Worker wartet auf das aktuelle
Schema. Bis zur ersten Auslieferung gibt es nur die Ausgangsmigration
`backend/migrations/versions/0001_initial.py`: Schemaänderungen gehen direkt
dorthin, danach müssen die lokalen Daten zurückgesetzt werden.

### Lokale Entwicklungsdaten zurücksetzen

```bash
python3 scripts/reset_dev.py
```

**Achtung:** Nach Eingabe von `RESET` verwirft das Skript das gesamte
Datenbankschema mit allen Daten sowie `data/archive`, `data/failed` und
`data/uploads` – einschließlich der Originaldateien. `.env`, andere Inhalte in
`data` und das Modellvolume bleiben erhalten. Die Compose-Datenbank muss
laufen; laufende API- und Worker-Container hält das Skript an und startet sie
danach wieder.

## Oberfläche und API

Die Oberfläche hat vier Bereiche: **Documents** (Ordnerbaum, Inbox, nicht
zugeordnete Dokumente, Papierkorb, Details), **Media library** (Galerie nach
Monaten), **Uploads** (Hochladen und Ergebnis jeder Stufe, einzeln neu
startbar) und **Settings** (Sprache und Beschreibung des Eigentümers).

Wie Dateien angenommen, ausgewertet, abgelegt und verschoben werden, steht in
[PIPELINE.md](docs/PIPELINE.md). Die Endpunkte im Überblick:

| Endpunkt | Zweck |
|---|---|
| `POST /api/uploads?filename=…&library=documents\|photos` | Datei hochladen; optional `folder`, `inbox`, `modified_at`. Eine neue Fassung nennt stattdessen `document_id` und `expected_revision`. |
| `GET /api/uploads/{id}`, `…/preview`, `POST …/steps/{step}` | Stand und Ergebnis jeder Stufe, Vorschau, Stufe einzeln ausführen (Entwicklung) |
| `GET`/`POST /api/folders`, `PATCH`/`DELETE /api/folders/{id}`, `GET …/documents` | Ordner beider Bibliotheken (`?library=` filtert) anlegen, ändern, löschen, Inhalt lesen |
| `GET /api/documents?open=true\|inbox=true\|trash=true` | Nicht zugeordnete Dokumente mit Vorschlägen, Inbox, Papierkorb |
| `GET`/`PATCH`/`DELETE /api/documents/{id}`, `POST …/restore`, `…/download`, `…/preview` | Ansehen, umbenennen, in die andere Bibliothek verschieben (`{"library": …}`), löschen, wiederherstellen |
| `PUT`/`DELETE /api/documents/{id}/folders/{folder_id}` | In einen Ordner legen bzw. herausnehmen (Ordner der anderen Bibliothek: verschieben) |
| `GET /api/suggestions/new-folders`, `POST …/accept`, `POST …/dismiss` | Vorgeschlagene neue Ordner annehmen oder verwerfen |
| `GET /api/media?after=…`, `GET /api/media/months` | Fotos neueste zuerst, Monate der Zeitleiste |
| `GET /api/snapshot`, `GET /api/changes?since=…` | Ausgangsbestand und Änderungsfeed für einen späteren Sync-Client |
| `GET`/`PUT /api/settings` | Sprache und Beschreibung des Eigentümers |

Ändernde Anfragen brauchen den Header `X-Paperlark-Request: 1` (Schutz vor
Cross-Site-Anfragen an localhost).

## Tests

```bash
scripts/test.sh                      # alle Tests ohne Modell
scripts/test.sh tests/test_library.py -k inbox
PAPERLARK_MODEL_TESTS=1 scripts/test.sh -m model   # gegen die konfigurierten Modelle
```

Das Skript startet eine eigene PostgreSQL-Instanz mit pgvector
(`paperlark-test-db`) und führt `pytest` in einem Container aus;
Entwicklungsdaten bleiben unberührt. Die meisten Tests ersetzen das Modell
durch `tests/fakes.py` (`FakeModelClient`). Die Tests mit dem Marker `model`
brauchen das laufende Ollama aus dem Profil `local-ai-cpu` und dauern auf der
CPU einige Minuten; sie sollten vor Änderungen an Prompts oder
Modell-Einstellungen laufen.

## Lokales Modell

```bash
docker compose --profile local-ai-cpu up -d
docker compose logs -f ollama-pull
```

`ollama-pull` lädt die konfigurierten Modelle ins Docker-Volume `models`. Auf
dem Mac läuft Ollama im Container auf der CPU, Bildverarbeitung ist daher
langsam. `MODEL_URL` (Standard `http://ollama-cpu:11434`) bestimmt den
Endpoint, `VISION_MODEL` das Modell für Seiten und Fotos, `TEXT_MODEL` das für
Merkmale und Ordnerabgleich, `EMBEDDING_MODEL` das für die Bedeutungssuche.

## Aufbau

```
backend/    FastAPI-App und Worker (Pipelines, Bibliothek, Jobs), Python
frontend/   Svelte 5, Vite, TypeScript
deploy/     Proxy-Konfiguration
docs/       Architektur und Pipeline
scripts/    Tests und Zurücksetzen der Entwicklungsdaten
```

## Lizenz

Noch offen (AGPL-3.0 oder Apache-2.0, siehe Architektur, offene Punkte).
