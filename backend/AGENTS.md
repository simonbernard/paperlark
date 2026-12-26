# Backend-Regeln

- API und Worker sind getrennte Prozesse im selben Python-Paket und Image.
- HTTP-Router und Job-Handler bleiben schlank; gemeinsame Fachlogik gehört weder
  in den Router noch in die Worker-Schleife.
- Konfiguration kommt aus Umgebungsvariablen und wird zentral validiert. Keine
  Zugangsdaten, Dokumentinhalte oder Modell-Prompts protokollieren.
- Datenbankänderungen erfolgen über versionierte Alembic-Migrationen. Die API
  führt sie beim Start vor der Annahme von Anfragen aus; der Worker wartet auf
  das aktuelle Schema. Migrationen bei gleichzeitig laufenden älteren Workern
  müssen rückwärtskompatibel sein.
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
  Stufen. Bytegleiche Uploads erhalten eigene `uploads`-Zeilen, ohne das
  Original erneut zu speichern.
- Jede Transaktion, die Ordner, Dokumente oder Mitgliedschaften ändert, ruft
  zuerst `library.changes.lock()` auf und protokolliert über
  `changes.record()`; so bleibt der Änderungsfeed lückenlos, und der
  gebündelte Job `library.match` wird angestoßen. Sperrreihenfolge überall:
  Bibliothekssperre, dann Job-Fence (Stufen nehmen ihre Sperren in
  `Step.lock`, vor dem Fence des Runners).
- Nutzerentscheidungen sind Mitgliedschaften (`manual`, `rejected`); einzige
  Ausnahmen sind `documents.library_confirmed` und verworfene neue
  Ordnerpfade. Vorschläge werden nie aufgeräumt, sondern beim Lesen gefiltert
  (`suggestions.visible`).
- Ob ein Dokument neu abgeglichen wird, entscheiden allein die Fingerabdrücke
  aus `library/knowledge.py` (`knowledge.stale`), keine Zeitstempel. Ein
  Abgleichsergebnis wird nur über `matching.apply` gespeichert, das veraltete
  Antworten (anderer Inhalt, anderes Ordnerwissen) verwirft.
- Extrahierten Text in `content_pages.text` speichern, nicht in JSONB. JSONB nur
  für formatabhängige Daten, Bezeichnungen und kleine Stufenzusammenfassungen;
  Merkmale gehören in `content_attributes` und `content_tags`, Partner und
  Dateiname an das Dokument.
- Eine Pipelinestufe ist eine `Step`-Unterklasse in `pipeline/steps/<stufe>.py`
  und wird in `pipeline/steps/__init__.py` registriert. `load` liest Datenbank
  und Dateien, `run` arbeitet ohne Datenbankzugriff, `save` schreibt in einer
  Transaktion die Fachdaten der Stufe; `step_runs` erhält nur die kleine
  Zusammenfassung. Abhängigkeiten, Wiederverwendung, Sperren, Fehler und
  Upload-Zustand regelt allein `pipeline/runner.py`.
- Formatspezifische Logik gehört nach `pipeline/formats/<format>.py` und wird in
  `pipeline/formats/__init__.py` registriert; Formate rufen keine Modelle auf.
  Modellaufrufe laufen über den `ModelClient` aus `pipeline/models.py`.
- Bytegleiche Uploads verwenden Ergebnisse nur wieder, wenn Modell und
  Prompt-Version übereinstimmen; ein erneuter Lauf desselben Uploads rechnet neu.
- Eingangsdateien erst nach erfolgreicher Verarbeitung und überprüfter
  Archivierung entfernen. Nach ausgeschöpften Versuchen fehlgeschlagene Dateien
  ohne Überschreiben nach `data/failed` verschieben; veränderte Dateien erhalten.
- Langlaufende Verarbeitung und externe Modellaufrufe gehören nicht in eine
  offene Datenbanktransaktion. Fehler und Wiederholungen müssen sichtbar und
  begrenzt sein.
- `/api/health` bleibt ein einfacher Liveness-Check; `/api/ready` prüft die
  Datenbankverbindung. Keine nicht authentifizierten produktiven Aktionen
  hinzufügen: Bis Authentifizierung existiert, hängen alle anderen Router an
  `require_dev_api` (`DEV_API_ENABLED`), und ändernde Anfragen verlangen den
  Header `X-Paperlark-Request`.
- Neue Funktionen mit gezielten Tests abdecken. Datenbanktests nur gegen eine
  isolierte Testdatenbank ausführen, niemals gegen vorhandene Nutzerdaten.
