# Backend-Regeln

- API und Worker sind getrennte Prozesse im selben Python-Paket und Image.
- HTTP-Router und Job-Handler bleiben schlank; gemeinsame Fachlogik gehört weder
  in den Router noch in die Worker-Schleife.
- Konfiguration kommt aus Umgebungsvariablen und wird zentral validiert. Keine
  Zugangsdaten, Dokumentinhalte oder Modell-Prompts protokollieren.
- Datenbankänderungen erfolgen über Alembic. Die API führt Migrationen beim
  Start vor der Annahme von Anfragen aus; der Worker wartet auf das aktuelle
  Schema. Bis zur ersten Auslieferung gibt es nur
  `migrations/versions/0001_initial.py`: Schemaänderungen gehen direkt
  dorthin, lokale Daten werden mit `scripts/reset_dev.py` zurückgesetzt, und
  Code für alte Daten oder ältere Worker entfällt. Ab der ersten Auslieferung
  gelten versionierte, rückwärtskompatible Migrationen.
- PostgreSQL ist die Job-Queue. Jobs atomar mit `FOR UPDATE SKIP LOCKED`
  reservieren; Reservierungen müssen ablaufen und erneuert werden können.
- Jobs können mehrfach ausgeführt werden. Handler und ihre externen
  Seiteneffekte müssen idempotent sein; abgelaufene Worker dürfen keine
  Ergebnisse oder Fehler mehr als aktuelle Arbeit abschließen.
- Originale und abgeleitete Dateien liegen gemeinsam unter
  `data/archive/<erste-zwei-Hashzeichen>/`. Die Datenbank ist maßgeblich; die
  neue Pipeline schreibt keine JSON-Sidecars.
- Was sich allein aus den Bytes ableitet (technische Daten, Text, Suchindex,
  Embeddings), hängt an `contents` und wird je Hash nur einmal erzeugt;
  Dateiname, Bibliothek und Nutzerentscheidungen gehören zu `documents`,
  Ordnerzugehörigkeiten zu `memberships`. Der Abgleich ändert nur
  automatische Mitgliedschaften; manuelle und abgelehnte setzt allein der
  Nutzer. Bibliotheksregeln liegen in `paperlark/library/`, nicht in API oder
  Stufen; dazu gehört, wohin ein Upload kommt und wie er heißt
  (`library/placement.py`). `library/` importiert nichts aus `pipeline/` oder
  `jobs/`.
- Was am Inhalt hängt, darf nur von den Bytes abhängen: Dateiname, Datum oder
  Ziel eines Uploads fließen nicht in technische Daten, Text oder Fakten. Was
  davon abhängt, entscheidet die Registrierung je Upload. Bytegleiche Uploads erhalten eigene `uploads`-Zeilen, ohne das
  Original erneut zu speichern.
- Jede Transaktion, die Ordner, Dokumente oder Mitgliedschaften ändert, ruft
  zuerst `library.changes.lock()` auf und protokolliert über
  `changes.record()`; so bleibt der Änderungsfeed lückenlos. Sperrreihenfolge überall:
  Bibliothekssperre, dann Job-Fence (Stufen nehmen ihre Sperren in
  `Step.lock`, vor dem Fence des Runners).
- Nutzerentscheidungen sind Mitgliedschaften (`manual`, `rejected`), die
  Bibliothek eines Dokuments und verworfene neue Ordnerpfade. Paperlark
  wechselt die Bibliothek nie selbst; nur der Nutzer verschiebt zwischen
  Dokumenten und Fotos (`pipeline/moves.py`), dann wertet die Pipeline der
  neuen Bibliothek die Datei neu aus. Ordner gehören zu einer Bibliothek; ein Foto hat genau
  eine (manuelle) Mitgliedschaft in einem Fotoordner, ohne Wahl im
  Datumsordner `JJJJ/JJJJ-MM` (ein normaler Ordner, bei Bedarf angelegt).
  Fotos werden nie abgeglichen. Vorschläge werden nie aufgeräumt, sondern beim Lesen gefiltert
  (`suggestions.visible`).
- Ob ein Dokument neu abgeglichen wird, entscheiden allein die Fingerabdrücke
  aus `library/knowledge.py` (`knowledge.stale`), keine Zeitstempel. Ein
  Abgleichsergebnis wird nur über `matching.apply` gespeichert, das veraltete
  Antworten (andere Auswertung, anderes Ordnerwissen) verwirft.
- Dokumente und Fotos haben getrennte Pipelines; gemeinsam sind nur Prüfen,
  Archivieren, technische Daten und Embeddings. Bibliotheksspezifische Stufen
  liegen unter `pipeline/steps/documents/` bzw. `pipeline/steps/photos/`, die
  Zusammensetzung in `pipeline/steps/__init__.py` (`PIPELINES`). Eine Stufe
  läuft erst, wenn alle vorherigen ihrer Pipeline erledigt sind.
- Nur Originalbytes und technische Daten hängen am Inhalt (`contents`). Alles
  Ausgewertete hängt an der Auswertung des Laufs (`analyses`, ID = Lauf-ID):
  Text in `analysis_pages.text` (nicht in JSONB), Merkmale einschließlich des
  Partners in `analysis_attributes` und `analysis_tags`, Embeddings in
  `analysis_chunks`. Jeder Lauf wertet neu aus; nichts wird zwischen Uploads
  wiederverwendet. Die Registrierung macht die Auswertung zur aktuellen des
  Dokuments (`documents.attach_analysis`), wenn das Dokument noch dazu passt.
- Eine Pipelinestufe ist eine `Step`-Unterklasse. `load` liest Datenbank
  und Dateien, `run` arbeitet ohne Datenbankzugriff, `save` schreibt in einer
  Transaktion die Fachdaten der Stufe; `step_runs` erhält nur die kleine
  Zusammenfassung. Reihenfolge, Sperren, Fehler und Lauf-Zustand regelt
  allein `pipeline/runner.py`.
- Formatspezifische Logik gehört nach `pipeline/formats/<format>.py` und wird in
  `pipeline/formats/__init__.py` registriert; Formate rufen keine Modelle auf.
  Modellaufrufe laufen über den `ModelClient` aus `core/models.py`.
- Eingangsdateien erst nach Archivierung (atomar geschrieben, fsync) und Commit
  entfernen (Stufe 2). Nach
  ausgeschöpften Versuchen oder dauerhaften Fehlern fehlgeschlagene Dateien
  ohne Überschreiben nach `data/failed` verschieben; veränderte Dateien
  erhalten. Der Status eines Uploads liest nur die Datenbank.
- Änderungen über die API und Registrierungen fordern den Bibliotheksjob an
  (`jobs/library_match.request`), die Änderungen des Abgleichs selbst nicht.
  Upload-Jobs haben höhere Priorität; lange Jobs geben nach jeder Einheit nach,
  wenn ein höher priorisierter Job wartet.
- Langlaufende Verarbeitung und externe Modellaufrufe gehören nicht in eine
  offene Datenbanktransaktion. Fehler und Wiederholungen müssen sichtbar und
  begrenzt sein.
- `/api/health` bleibt ein einfacher Liveness-Check; `/api/ready` prüft die
  Datenbankverbindung. Keine nicht authentifizierten produktiven Aktionen
  hinzufügen: Bis Authentifizierung existiert, hängen alle anderen Router an
  `require_dev_api` (`DEV_API_ENABLED`), und ändernde Anfragen verlangen den
  Header `X-Paperlark-Request`.
- Neue Funktionen mit gezielten Tests abdecken. Datenbanktests nur gegen eine
  isolierte Testdatenbank ausführen, niemals gegen vorhandene Nutzerdaten:
  `scripts/test.sh` startet eine eigene. Tests ersetzen das Modell durch den
  `FakeModelClient` aus `tests/fakes.py`, nicht durch Patches von Modulpfaden.
  Wenige Tests mit dem Marker `model` rufen die konfigurierten Modelle auf
  (`PAPERLARK_MODEL_TESTS=1`); sie laufen vor Änderungen an Prompts und Modellen.
