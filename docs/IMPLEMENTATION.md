# Implementierungsplan

Dieser Plan ergänzt die [Architektur](ARCHITECTURE.md). Die Schritte sind
bewusst einzeln umsetzbar; ihre Nummerierung beschreibt die empfohlene
Reihenfolge. Pro Schritt sind Ergebnis und überprüfbare Abnahme angegeben.
Das Ziel sind ein Server mit gemeinsamer Hash-Ablage und fachlichem
Ordnerbaum sowie eine Weboberfläche. Ein eigener Desktop-Client soll später
einen lokalen Dateibereich synchronisieren und eine Schnellsuche anbieten.
WebDAV ist dafür nicht vorgesehen.

## Ausgangspunkt

Vorhanden sind Compose, API und Worker, automatische Migrationen,
PostgreSQL-Job-Queue, die Hash-Ablage, das vollständige Datenmodell und eine
einfache Oberfläche. Ablage, Suche und Ordnerfreigaben fehlen. Die frühere
Inbox-Fotopipeline ist entfernt. Ein isolierter Upload- und Stufentester führt
die Stufen 1–5 aus; produktiver Upload, mehrstufige Verarbeitung,
Dokumentablage und lokale Synchronisation sind noch nicht implementiert.
Die Dokumentpipeline darf erst aktiviert werden, wenn
Einordnung, erforderliche Freigaben und sichere Serverablage funktionieren.

**Für alle Schritte:** die Funktion der Fotoverarbeitung erhalten; Migrationen
mit laufenden älteren Workern kompatibel halten;
Inhalte, Zugangsdaten und Prompts nicht protokollieren; Modell- und
Dateisystemfehler sichtbar machen. Datenbanktests ausschließlich gegen eine
isolierte Testdatenbank ausführen. Bis zur sicheren Integration neue
Dokumentverarbeitung bei Bedarf hinter einer standardmäßig deaktivierten
Funktionseinstellung entwickeln.

Die datumsbasierte Fotoablage wurde durch die Hash-Ablage ersetzt. Für
vorhandene lokale Entwicklungsdaten gibt es keine Migration oder
Rückwärtskompatibilität; bestehende Daten nicht ohne ausdrückliche Freigabe
löschen. Tests für die Zielstruktur verwenden isolierte Testdaten.

## Zielablauf und Abhängigkeiten

Die neue Pipeline erhält ausschließlich abgeschlossene API-Uploads aus dem Web
oder später dem eigenen Desktop-Client. Die alte Inbox-Fotopipeline ist
abgeschaltet; ihr Code dient als Vorlage für die Bildverarbeitung. Ein Desktop-Client kann einen lokalen Baum über
die Server-API synchronisieren. Neu eingehende Dateien werden einmalig im
fachlichen Serverbaum einsortiert; Änderungen an diesem Baum soll der Client
später lokal nachvollziehen. Bereits einsortierte Dateien verschiebt oder
benennt Paperlark nicht eigenständig erneut um. Eine Nutzer-Verschiebung
aktualisiert die Zuordnung; eine Inhaltsänderung am selben bekannten Pfad
aktualisiert denselben logischen Eintrag und erzeugt keine zweite Datei und
keine Versionshistorie.

Für neue und geänderte Dateien gilt ein gemeinsamer, zustandsbehafteter
Pipeline-Rahmen. Formate können einzelne Stufen mit dokumentiertem Grund
überspringen; ein Fehler ist kein Skip. Abhängigkeiten statt einer starren
Reihenfolge erlauben unabhängige Schritte:

1. Einen abgeschlossenen Upload anhand seiner serverseitigen Empfangsreferenz
   annehmen: gespeicherte Datei und Größe prüfen sowie Neuanlage von einem
   bedingten Update unterscheiden. Keine Dateisystemüberwachung oder Wartezeit.
2. Deklarierten und erkannten MIME-Typ, Format und Dateigröße bestimmen;
   Inhalt, Lesbarkeit und Ressourcenlimits prüfen.
3. Originalbytes hashen, Duplikate erkennen und sicher in der Hash-Ablage
   speichern. Den logischen Eintrag und den konkreten Eingang getrennt halten.
4. Technische Struktur und Metadaten lesen; gegebenenfalls Vorschauen und
   andere benötigte Repräsentationen erzeugen.
5. Inhalt je Seite extrahieren: PDF-Textebene verwenden, Seiten ohne
   Textebene und Bilder mit einem Vision-Modellaufruf transkribieren (bei
   Bildern zusätzlich beschreiben), Text und HTML direkt dekodieren. Bilder in
   PDFs mit Textebene werden ignoriert. Herkunft und Modell festhalten.
6. Für neue Eingänge mit einem Modellaufruf allein aus dem gekürzten Text,
   dem Ordnerbaum und Beispieldateinamen Zielordner, Dateiname, Dokumentdatum
   und Begründung vorschlagen; bei Änderungen bestehender Einträge den
   vorhandenen Ort beibehalten. Fachmetadaten wie Empfänger, Absender oder
   Typ werden nicht gesondert gespeichert.
7. Neue Dateien ohne Freigabe einmalig unter „Partner/Jahr“ mit eindeutigem
   Namen ablegen; bekannte Dateien behalten Ordner und Namen. Nachvollziehbar
   melden und Korrekturen respektieren.
8. Optional und unabhängig davon Embeddings erzeugen und indizieren.

Der Volltextindex ist keine eigene Stufe: Er entsteht als generierte Spalte
aus dem gespeicherten Seitentext. Das zugehörige Datenmodell beschreibt die
[Architektur](ARCHITECTURE.md#43-datenmodell).

Importstatus, Verarbeitungslauf und Stufenstatus sowie technische Jobs werden
getrennt geführt. Ein Job kann vor dem Ermitteln einer Datei-ID existieren;
Freigaben belegen weder Lease noch Retry. Ergebnisse und Folgejobs werden
transaktional übernommen, während Dateisystem- und Modellarbeit außerhalb
langer Datenbanktransaktionen bleibt. Wiederholung, Lease-Verlust,
Inhaltsänderung und Absturz dürfen keine veralteten Ergebnisse oder
doppelten Einträge erzeugen.

**Reihenfolge:** Schritt 2 erweitert das bestehende Datenmodell, Schritt 2.1
schafft das Pipeline-Grundgerüst. Nach der bereits vorhandenen Hash-Ablage
(Schritt 3) folgen Quellen und Web-Upload (4 und 4.1). Extraktion und
Metadaten (5–6), Ordner- und Zielbestimmung (7–8), sichere Serverablage und
Oberfläche (9–10) sind Voraussetzungen der integrierten Freigabe (11).
Volltext (12) und Embeddings (13) bleiben getrennte spätere Stufen und
blockieren die erstmalige Ablage nicht. Der Desktop-Client (16) ist keine
Voraussetzung für die Nutzung von Server und Web.

## Quellen, Ereignisse und Server-API

Die neue Pipeline erhält serverseitig dauerhaft abgeschlossene API-Uploads.
Der Upload-Endpunkt muss unvollständige Übertragungen ausschließen und die
Bytes unveränderlich unter einer serverbestimmten Empfangsreferenz bereitstellen.
Erst danach darf Verarbeitung eingereiht werden; die Lücke zwischen Speicherung
und DB/Queue muss wiederaufnehmbar sein. Die frühere Inbox ist entfernt.
Empfang eines Uploads ist
noch kein erfolgreicher Pipelineabschluss.

| Ereignis/Operation | Bedeutung |
|---|---|
| Datei empfangen oder geändert | Bytes sicher übernehmen; eine neue Datei anlegen oder einen bekannten Eintrag bedingt aktualisieren und verarbeiten. |
| Ordner vorgeschlagen | Ein vom Nutzer benannter Quellordner liefert Kontext für einen Strukturvorschlag, ist aber nicht ungeprüft ein neuer fachlicher Ordner. |
| Eintrag verschoben | Eine ausdrückliche Nutzeraktion aktualisiert den fachlichen Ort anhand stabiler Eintrags-IDs. |
| Eintrag gelöscht | Eine ausdrückliche Nutzeraktion; die Behandlung von Archivdaten und gemeinsam genutzten Inhalten ist noch festzulegen. |
| Quelle nicht erreichbar / Scan unvollständig | Technischen Fehler sichtbar machen; aus unvollständigen Beobachtungen keine Löschungen ableiten. |
| Einsortierung abgeschlossen / Konflikt | Ziel und Ergebnis beziehungsweise den Konflikt dauerhaft festhalten und in der Weboberfläche anzeigen. |

Die **öffentliche Server-API** soll Upload, Lesen/Download, Ordner- und
Dateiansicht, Umbenennen/Verschieben sowie Status und Konflikte für das Web
bereitstellen. Endpunktnamen und genaue Antwortformate sind noch zu
entwerfen. Uploads werden vor einer Erfolgsmeldung dauerhaft übernommen;
Analyse und Einsortierung können anschließend asynchron laufen. Mutationen
benötigen stabile IDs und Eingabestands-/Revisionsprüfungen, damit ein alter
Client neuere Änderungen nicht überschreibt. Wiederholte Anfragen müssen
über einen Idempotenzvertrag sicher behandelbar sein.

Die API soll auch für einen späteren eigenen Client nutzbar sein. Für echten
Sync werden zusätzlich ein konsistenter Ausgangsbestand, ein fortsetzbarer
Änderungsabgleich inklusive Löschungen und Umzügen sowie Regeln für
gleichzeitige und Offline-Änderungen benötigt. Deren konkretes Protokoll wird
in Schritt 16 entworfen; die bloße Web-API ist noch kein fertiger
Sync-Vertrag. WebDAV ist nicht vorgesehen.

## 1. Wiederherstellung und Presets vorbereiten — teilweise erledigt

- Die gemeinsame Zielstruktur aus der Architektur zugrunde legen:
  `archive/<erste-zwei-Hashzeichen>/<vollständiger-Hash>.original.<endung>`.
  Fotos und Dokumente haben keine getrennten physischen Archivwurzeln;
  fachliche Ordner liegen zunächst auf dem Server.
- Festgelegt: Die Datenbank ist maßgeblich; die Sidecar bewahrt technische
  Daten und das ursprüngliche Analyseergebnis. Der Wiederherstellungsbefehl,
  die Synchronisierung späterer Änderungen und der Umgang mit Abweichungen
  bleiben zu implementieren.
- Virtuelle Default-Ordner-Patterns gemäß Schritt 1.1 vorbereiten. Sie müssen
  ohne hinterlegte Personen oder Firma funktionieren.
- Die bestehende Freigaberegel für neue Ordner an die einmalige automatische
  Einsortierung anpassen. Ob und wann neue Ordner oder unsichere
  Modellentscheidungen eine ausdrückliche Bestätigung erfordern, ist vor
  Aktivierung in den Schritten 7–9 festzulegen.
- Schwellen für automatische Ablage zunächst konservativ wählen.

**Abnahme:** Entscheidungen und offene Grenzen sind in der Architektur
festgehalten. Kein `unsorted`-Ordner und keine verpflichtende Personenliste
werden eingeführt.

## 1.1 Ordner-Presets vorbereiten — verworfen

Presets mit Ordnerbäumen und später als Klartext-Richtlinien wurden umgesetzt
und wieder entfernt: Ein kleines Modell konnte daraus keine verlässliche
Struktur entwerfen. Ersetzt durch Merkmale und eine abgeleitete Ansicht
„Partner/Jahr“; siehe Architektur, Abschnitt 6.1.

## 1.2 Dateiformate und Textextraktion festlegen — erledigt

Die folgende Reihenfolge ist die Zielplanung, keine Aussage über bereits
implementierte Extraktoren. Neue Dateitypen werden erst bei erfolgreicher
Integration und Tests freigegeben. Die vorhandene Fotoverarbeitung bleibt
erhalten.

| Priorität | Formate | Extraktion und Grenzen |
|---|---|---|
| 1 | PDF einschließlich PDF/A | Textlayer pro Seite mit Seitenbezug auslesen; bildbasierte oder unzureichend lesbare Seiten zusätzlich per OCR behandeln. Bei gemischten PDFs Verfahren und Qualität pro Seite festhalten. Tabellen, mehrspaltiges Layout und Lesereihenfolge können unvollständig sein. |
| 1 | Bereits unterstützte Bilder: JPEG/MPO, PNG, HEIC/HEIF, WebP, TIFF, GIF, BMP | Bisherige Fotopipeline und Vision-Analyse beibehalten; für Dokumentbilder und Scans OCR ergänzen. Bild-/Seitenbezug und behandelte Frames festhalten. Weitere Seiten oder Frames nicht stillschweigend als verarbeitet ausgeben. |
| 1 | TXT, Markdown, CSV, HTML | Text und erkennbare Struktur direkt extrahieren: bei CSV Zeilen und Spalten, bei HTML lesbaren Text und Struktur ohne Skripte oder externe Ressourcen. Kodierung und gegebenenfalls CSV-Dialekt nachvollziehbar bestimmen; bei Unsicherheit sichtbar kennzeichnen statt Text zu erfinden. |
| 2 | OOXML: DOCX, XLSX, PPTX; OpenDocument: ODT, ODS, ODP | Formatbewusste Extraktoren für Absätze/Tabellen, Tabellenblätter/Zellen beziehungsweise Folien verwenden; Bilder bei Bedarf separat per OCR behandeln. Blatt-/Folien- und soweit möglich Abschnittsbezug speichern. Formeln, Notizen, eingebettete Objekte und Layout können unvollständig sein und müssen als solche erkennbar bleiben. |
| 2 | XRechnung und ZUGFeRD/Factur-X | XRechnung-XML anhand von Struktur/Profil erkennen und UBL- oder CII-Felder strukturiert lesen. Bei ZUGFeRD PDF-Seiten und die eingebettete Rechnungs-XML getrennt auswerten und verknüpfen. XML gegen externe Entitäten absichern; Extraktion allein behauptet weder Normkonformität noch Übereinstimmung von PDF und XML. Versionierte Validierung und Abweichungen sichtbar machen. |
| 3 | Ältere Microsoft-Formate DOC, XLS, PPT; ältere OpenOffice-Formate; RTF | Formatbewusste Extraktion beziehungsweise isolierte Konvertierung prüfen und nach Testkorpus freigeben. Struktur-, Layout- und Zeichensatzverluste sichtbar halten; Makros niemals ausführen. |
| 3 | Apple Pages, Numbers und Keynote | Machbarkeit je Formatgeneration und Inhalt mit repräsentativen Dateien prüfen. Erst nach nachweisbarer Text- und Strukturgewinnung freigeben; eine extrahierte Vorschau allein ist kein vollständiger Text. Für neuere iWork-Generationen ist z. B. die Textgewinnung mit Apache Tika laut dessen Dokumentation eingeschränkt. |

E-Mails einschließlich ihrer Anhänge (z. B. EML, MSG, MBOX) sowie
allgemeine Archivdateien (z. B. ZIP, 7z, RAR, TAR und komprimierte
Tar-Varianten) werden vorerst **nicht verarbeitet**: Nach abgeschlossener
Eingangsprüfung unmittelbar als nicht unterstützt nach `failed`, ohne
Modellaufruf, Entpacken oder Retry-Ausschöpfung. Das Original bleibt
unverändert; Grund und Zustand werden sichtbar. Der sichere Transfer muss
idempotent und kollisionsfrei sein; bei Transferfehler oder veränderter Quelle
bleibt die Datei erhalten und der Fehler sichtbar. Für spätere Web-Uploads
gilt derselbe serverseitige Failed-Zustand und eine sichere Ablage im
`failed`-Bereich; die lokale Quelldatei wird nicht gelöscht.

Die Erkennung nutzt den Inhalt; der deklarierte MIME-Typ ist nur ein Hinweis.
ZIP-basierte Dokumentformate wie DOCX und ODT sind **keine allgemeinen
ZIP-Archive** für diese Regel. Bei ZIP-Signatur werden sie vorerst allein anhand
der Dateiendung unterschieden, ohne den Container zu öffnen. Dies ist keine
Inhaltsvalidierung; die gehört zu den späteren Office-Extraktoren.
Das Rechnungs-XML einer
ZUGFeRD-Datei ist Bestandteil des Rechnungsextraktors, kein allgemeiner
E-Mail-Anhang oder Archivimport; sonstige eingebettete Dateien werden zunächst
nicht als eigene Eingänge verarbeitet.

**Qualität und Ressourcen:** Pro Stufe und Teilbereich `vollständig`,
`teilweise`, `fehlgeschlagen` oder `nicht anwendbar` samt Grund, Verfahren,
Version und Quellenbezug speichern. „Vollständig“ bezieht sich nur auf den
erklärten Umfang; OCR- oder Modelltext ist nicht garantiert korrekt. Leere,
beschädigte, verschlüsselte und nicht unterstützte Eingaben sowie Limit- und
Timeout-Überschreitungen sichtbar behandeln, ohne Erfolg vorzutäuschen.
Für die Dokumentpipeline zunächst höchstens 50 MiB Eingabe, 200 PDF-Seiten,
32 Megapixel je gerendertem Bild und 300 Sekunden Gesamtzeit pro
Extraktionslauf vorsehen. Gepackte Dokumentcontainer zusätzlich auf 4.096
Einträge und 512 MiB insgesamt entpackte Daten begrenzen; vor und während
des Lesens prüfen. Bereits geltende Fotolimits bleiben unverändert. Limits
erfordern Tests und können vor Aktivierung anhand realistischer Testdaten
angepasst werden. Parser und Konverter isolieren, Netzwerk-/Dateizugriff
beschränken und Skripte, Makros und externe Referenzen nicht ausführen.

**Abnahme:** Formatumfang, Reihenfolge, Extraktionsstrategie und Grenzen sind
festgelegt. Tests der späteren Implementierung prüfen insbesondere PDF mit
Text/OCR, strukturierte Office-Dateien, unvollständige Extraktion, E-Mail und
Archiv direkt in `failed` sowie die Unterscheidung ZIP/DOCX/ODT. Bis zu deren
Umsetzung gilt das bisherige Verhalten; die Dokumentpipeline wird erst nach
sicherer Integration aktiviert.

Referenzen: [Apache Tika: Formate und iWork-Grenzen](https://tika.apache.org/docs/4.3.x/formats.html),
[KoSIT: XRechnung](https://xeinkauf.de/xrechnung/),
[FeRD: ZUGFeRD/Factur-X](https://www.ferd-net.de/fileadmin/user_upload/FeRD/f%C3%BCr_FeRD-Meldungen/20251204_ZUGFeRD_2.4_Factur-X_1.08_Meldung_DE.pdf).

## 2. Datei-, Inhalts- und Quellenmodell erweitern — Grundlage erledigt

Umgesetzt als einzige initiale Migration mit dem in der
[Architektur](ARCHITECTURE.md#43-datenmodell) beschriebenen Datenmodell:
`contents` trennt Originalbytes von `documents`, `uploads` und `step_runs`
bilden Eingänge und Pipelinefortschritt ab. Die alten Tabellen `files` und
`file_imports` der Fotopipeline entfallen; alte Fotodaten werden nicht
übernommen. Die folgenden Anforderungen bleiben für die Umsetzung der
späteren Stufen maßgeblich.

- Logischen Dateieintrag mit stabiler ID und aktuellem Inhalt von
  inhaltsadressiertem Objekt trennen: identische Bytes können von mehreren
  Einträgen geteilt werden; der Hash ist nicht die fachliche Identität.
- Pro Inhaltsobjekt Hash, Größe, erkannten MIME-Typ, erkanntes Format,
  Archiv-Endung und Speicherzustand halten; Erkennung und Herkunft
  versionierbar machen. Formatabhängige technische Metadaten gehören in JSONB
  oder geeignete Fachtabellen, nicht alle Suchfelder pauschal in JSONB.
- Den logischen Eintrag mit aktueller Inhaltsreferenz, fachlichem Ablageort,
  Erstellungs-/Änderungszeit und einem Verweis auf den aktuellen Lauf
  ausstatten. Ursprünglicher Name und deklarierter MIME-Typ gehören zum
  jeweiligen Eingang, nicht pauschal zu gemeinsam genutzten Bytes.
- Quelle und einzelne Beobachtung/Import mit Quell-ID, relativem Pfad,
  Originalname, gegebenenfalls deklariertem MIME-Typ, Fingerabdruck,
  Zeitpunkten, Status und Fehlercode abbilden. Quelleinträge können vor Hash-
  und Dateierkennung existieren. Stabile Quell-IDs nutzen, wo verfügbar.
- Den aktuellen logischen Eintrag bei Änderung am bekannten Pfad auf den
  neuen Inhalt umstellen; Mehrfacheingänge und identische Inhalte bleiben
  unterscheidbar. Keine Benutzer-Versionshistorie einführen. Alte, nicht mehr
  referenzierte Inhalte erst nach sicherer Übernahme und mit einer sicheren
  Bereinigungsstrategie entfernen; geteilte Inhalte nicht löschen.
- Mehrere Empfänger und Themen sowie fachlichen Ordner und optionale weitere
  Zuordnungen vorsehen. Speicherstatus, Quellstatus und Pipelinefortschritt
  nicht in einem widersprüchlichen Statusfeld zusammenfassen.
- Schema additiv und kompatibel mit älteren Workern migrieren; bestehende
  Fotoeinträge, IDs, Importe, Sidecars und Lesepfade ausdrücklich übernehmen.
  Keine bestehenden Daten ohne Freigabe löschen.

**Abnahme:** Zwei logische Dateien können Bytes teilen; eine Bearbeitung am
bekannten Pfad aktualisiert denselben Eintrag ohne zusätzliche sichtbare Datei.
Das Umschalten ist absturzsicher, und ein verbliebener Verweis schützt geteilte
Bytes vor Bereinigung. Foto-Regressions- und Migrationstests laufen isoliert.

## 2.1 Mehrstufiges Pipeline- und Jobmodell schaffen

Als isoliertes Dummy-Gerüst zeigt `backend/paperlark/pipeline/ingest.py` die acht
geplanten Schritte. `simulate_pipeline` reicht einen gemeinsamen Dateikontext
durch alle Schritte; jeder meldet `not_implemented`. Dabei werden keine Dateien
gelesen, verarbeitet oder verändert. Das Gerüst ist nicht an Inbox oder Worker
angeschlossen und implementiert noch keine allgemeine Laufpersistenz, Wiederaufnahme,
bedingten Schritte oder parallele Ausführung.

Die erste Stufe `receive_source` kann separat mit einem `CompletedUpload`
aufgerufen werden. Diese serverinterne Empfangsreferenz enthält Upload-ID,
Speicherpfad, Originalname, Größe, optional deklarierten MIME-Typ und bei Updates
Datei-ID samt erwarteter Revision. Die Stufe prüft die Referenz, eine lesbare
reguläre Datei ohne finalen Symlink und deren Größe; Fehler werden ausgelöst.
Sie wartet nicht auf Dateistabilität und verändert keine Daten. Der
Upload-Endpunkt muss Abschluss und unveränderliche Bereitstellung garantieren;
dies lässt sich nicht aus einer Dateigröße beweisen. Authentifizierung,
DB-Existenz-/Revisionsprüfung und Einreihen sind noch nicht
implementiert. Der erwartete Stand muss beim späteren Commit erneut geprüft
werden; die erste Stufe führt selbst kein Update aus.

Ein isolierter Entwicklungstester verbindet inzwischen API und Weboberfläche:
`POST /api/pipeline/uploads?filename=...` speichert begrenzte Rohdaten-Uploads
unter einer serverseitigen UUID mit persistierter Empfangsreferenz und führt
Stufe 1 aus. Teiluploads werden nicht veröffentlicht. Jede Stufe ist danach über
`POST /api/pipeline/uploads/{upload_id}/steps/{step}` einzeln aufrufbar; die
Stufen 7–8 melden weiterhin `not_implemented`. `GET /api/pipeline` zeigt die
Verfügbarkeit und das Größenlimit, `GET /api/pipeline/uploads/{upload_id}` prüft
den Empfang erneut. Der Tester ist standardmäßig deaktiviert und nur in der
lokalen Entwicklungs-Konfiguration eingeschaltet. Er startet keine Jobs,
implementiert keine allgemeine Stufenausführung und aktualisiert keine logischen Dateien.
Bedienung und Grenzen stehen in der [README](../README.md#neue-upload-pipeline-testen).

Stufe 2 wird von `pipeline/validation.py` koordiniert: Erkennung anhand des Inhalts,
grundlegende PDF- und Bildprüfung, Unicode-Text/HTML sowie OOXML-/ODF-Erkennung
anhand der Dateiendung bei ZIP-Signatur, ohne Containerprüfung.
Office-Nutzdaten, Rechnungs-XML, Extraktion und
Produktionsisolierung folgen später. Die Empfangsmetadaten und Ergebnisse von
Stufen 1 bis 4 werden in `uploads`, `step_runs` und `contents` gespeichert.
JSON-Sidecars werden nicht geschrieben. Ergebnis und DB-Zustand werden
gemeinsam committed; Dateiprüfungen laufen außerhalb der DB-Transaktion. Abgelehnte Formate einschließlich E-Mails und allgemeiner
Archive werden ohne Queue-Retry nach `failed/uploads/<upload-id>/` verschoben;
Originalbytes und Empfangsreferenz bleiben erhalten. Wiederholungen verwenden
das Ergebnis erneut, spätere Stufen sind gesperrt. Bei Transferfehlern bleibt
der Upload erhalten und eine erneute Ausführung kann die Verschiebung abschließen.
Eine erfolgreiche Formatprüfung ist noch kein erfolgreicher Pipelineabschluss.

Stufe 3 ist in `pipeline/original.py` umgesetzt. Der SHA-256-Hash der
unveränderten Upload-Bytes bestimmt den Ablageort unter
`archive/<hash[:2]>/<hash>.original<extension>`. `core/storage.py` stellt die
atomare Ablage und eine Sperre je Hash bereit.
Bytegleiche Eingänge werden unabhängig von Namen oder Format-Hinweisen auf
dasselbe geprüfte Original verwiesen; bestehende Bytes werden nicht überschrieben.
Hash, Archivpfad und Größe stehen in `contents`, auf die der Upload verweist;
die Wiederverwendung steht im Stufenergebnis.
Dateiarbeit erfolgt außerhalb der DB-Transaktion. Fehler lassen die Upload-Datei
erhalten und sind wiederholbar; nach einem fehlgeschlagenen DB-Commit kann das
bereits gespeicherte Original erneut übernommen werden. Die Upload-Datei wird
noch nicht entfernt, und es wird noch kein logischer Dateieintrag angelegt.

Stufe 4 wird von `pipeline/technical.py` koordiniert. Sie liest das unveränderte,
über Hash und Größe verifizierte Archivoriginal und persistiert technische Daten
und Vorschaupfad in `contents` (technische Daten als JSONB). Formatspezifische Funktionen für Stufen 2 und 4 liegen
zusammen in `pipeline/formats/image.py`, `pdf.py` und `text.py`; spätere
formatspezifische Extraktionsschritte erweitern dieselben Module. Empfang,
Hash-Ablage, Persistenz und Voraussetzungen bleiben gemeinsame Stufen.

Bilder liefern Abmessungen, Farbmodus, Bildanzahl und vorhandene EXIF-Angaben;
die orientierte JPEG-Vorschau zeigt nur das erste Bild. PDFs liefern Seitenzahl,
Seitengrößen, Rotation und eingebettete Metadaten; PDFium rendert nur die erste
Seite. Beide Vorschauen sind auf 1600 × 1600 Pixel begrenzt. Unicode-Text
einschließlich Markdown, CSV, JSON und HTML liefert Kodierung, Zeichen- und
Zeilenzahl sowie Zeilenenden; eine Vorschau zeigt höchstens 4000 Zeichen als
sicheren UTF-8-Klartext, ohne HTML-Ausführung oder semantische Analyse.
Vorschauen werden atomar als `<hash>.technical-preview.jpg` beziehungsweise
`.txt` neben dem Original abgelegt und im Tester angezeigt beziehungsweise
verlinkt. Es gibt keine neuen JSON-Sidecars, OCR, Modellaufrufe oder Office-
Containerprüfung. Fehler bleiben sichtbar und wiederholbar; nachfolgende Stufen
setzen die erfolgreiche technische Verarbeitung voraus.

- Import-/Quellstatus, Verarbeitungslauf je erkanntem Eingabestand,
  Stufenausführung und technischen Queue-Job getrennt modellieren. Die
  Oberfläche leitet Fortschritt aus dem Lauf ab; Jobs bleiben ausführbare
  Arbeitseinheiten, auch vor der Zuordnung zu einem logischen Eintrag.
- Für Stufen mindestens `pending`, `running`, `succeeded`, `skipped`,
  `retry_wait` und `failed` samt Skip-Grund, Fehlercode, Zeitpunkten, Eingabe-,
  Stufen- und gegebenenfalls Modell-/Konfigurationsversion festhalten.
  Warten auf Nutzerentscheidung ist ein eigener Zustand ohne aktive Lease.
- Lauf mit Eingabe-/Quellgeneration, Pipeline-Konfigurationsversion,
  Auslöser, Gesamtstatus und Start-/Endzeit festhalten. Technische Jobs
  behalten ihren eigenen Queue-Status, Versuche, Retry-Zeit, Lease-Token und
  Ablauf; Fehlercodes sind von potenziell sensiblen Details zu trennen.
- Jobs stabil und idempotent pro Eingabestand/Stufe einreihen; Ergebnis,
  Zustandsübergang und Folgejobs atomar in der DB übernehmen. Modellaufrufe und
  Dateisystemoperationen nicht in offenen langen Transaktionen ausführen.
- Leases und Fencing der bestehenden Queue fortführen; Eingabegeneration und
  Inhaltsidentität bei jedem Commit prüfen. Ein älterer Lauf darf nach einer
  späteren Bearbeitung weder Inhalt, Index noch Ablage überschreiben.
  Externe Aufrufe können erneut stattfinden; genau einmalige Ausführung wird
  nicht behauptet.
- Artefakte und ihre Herkunft getrennt von Job-Payloads speichern; technische
  Fehler, verbrauchte Versuche und explizit übersprungene Stufen sichtbar machen.

**Abnahme:** Doppeltes Einreihen, Lease-Verlust, Absturz zwischen Ergebnis und
Folgejob sowie überholte Läufe erzeugen keine doppelten oder veralteten
Ergebnisse. Ein ausgesetzter Schritt blockiert weder Worker noch andere Dateien.

## 3. Gemeinsame Hash-Ablage und Fotopipeline umstellen — erledigt

- Eine gemeinsame Ablagelogik für Originale einführen: SHA-256 der
  Originalbytes bestimmen, erstes Hash-Byte als zweistelligen Ordnernamen
  verwenden und das Original unter dem vollständigen Hash mit
  `.original.<endung>` speichern. Die Archiv-Endung wird anhand des erkannten
  Formats bestimmt und separat vom ursprünglichen Dateinamen gespeichert.
- Sidecar und gegebenenfalls Vorschau unter demselben Präfix mit
  `.metadata.json` beziehungsweise `.preview.jpg` ablegen. Technische
  Hash-Verzeichnisse dürfen ohne fachliche Ordnerfreigabe angelegt werden.
- Fotopipeline, Katalog, Vorschau-Endpunkt, Tests und direkte Dokumentation
  an die neue Struktur anbinden. Datum und Typ bleiben Metadaten, keine
  Bestandteile des physischen Pfades.
- Idempotenz, Integritätsprüfung, sichere Wiederaufnahme und
  kollisionsfreies Speichern umsetzen; Originalsicherung vor dem Entfernen
  aus der Inbox verifizieren.

**Abnahme:** Ein Foto wird in einem isolierten Datenverzeichnis unter
`archive/<hash[:2]>/` mit unveränderten Originalbytes gespeichert und in der
Oberfläche angezeigt. Datei-ID und Hash sind getrennt. Wiederholte Verarbeitung
überschreibt keine Dateien und erzeugt keine unnötigen Originalkopien.

## 4. Quellen und generische Dateierkennung

- Die Upload-API aus Schritt 4.1 an den gemeinsamen Pipeline-Rahmen anbinden.
  Teiluploads nie einreihen; Server-Watching ist nicht erforderlich.
- Dateityp anhand des Inhalts erkennen, deklarierten MIME-Typ und Endung nur
  als Hinweise behandeln und PDF/Bild/andere Formate genau einem geeigneten
  Adapter zuordnen. Nicht unterstützte, verschlüsselte oder beschädigte
  Dateien und Ressourcenlimits sichtbar behandeln.
- E-Mails und allgemeine Archivdateien gemäß Schritt 1.2 unmittelbar und
  sicher nach `failed` überführen, ohne Modellaufruf oder Retry-Ausschöpfung;
  ZIP-basierte Dokumente nicht als allgemeines Archiv fehlklassifizieren.
- Bei wiederholten Beobachtungen identische Inhalte wiederverwenden; bei
  Inhaltsänderung eines bekannten Eintrags denselben Eintrag neu verarbeiten.

**Abnahme:** Foto-Regressionsfälle bleiben erfolgreich; Test-PDFs landen bei
aktivierter Verarbeitung genau einmal beim Dokumentadapter. E-Mails und
Archive landen direkt und unverändert in `failed`; DOCX/ODT werden nicht als
ZIP-Archive fehlklassifiziert. Absturz, erneuter Scan und Änderung erzeugen
keine verlorenen oder doppelten Einträge. Tests prüfen doppelte Beobachtungen,
Wiederaufnahme und veraltete Eingabestände.

## 4.1 Server-API und Web-Upload vorbereiten

- API für Datei-Uploads und bedingte Aktualisierung eines bekannten Eintrags
  sowie Lesen, Download und Status schaffen. Uploads begrenzen und erst nach
  dauerhafter Annahme als angenommen melden; Analyse läuft im Hintergrund.
- Weboberfläche um Datei-Upload und sichtbaren Verarbeitungsfortschritt
  ergänzen. Fachliche Ordneransicht und Änderungen folgen in Schritten 7–10.
- Identität, Eingabestand, Idempotenz und Kollisionen für wiederholte oder
  parallele Anfragen festlegen und prüfen. Ein älterer Stand darf eine neuere
  Bearbeitung nicht ersetzen. API-Zugriff über localhost hinaus benötigt
  Authentifizierung, Rechte und sicheren Transport.

**Abnahme:** Ein Dokument wird über die Weboberfläche hochgeladen, dauerhaft
angenommen und genau einem Verarbeitungslauf zugeordnet. Ein bedingtes Update
aktualisiert denselben Eintrag; Wiederholungen und konkurrierende Updates
erzeugen weder doppelte Dateien noch stillschweigenden Datenverlust.

## 5. Textextraktion und OCR einführen — im Tester umgesetzt

- Umgesetzt in `pipeline/content.py` mit formatspezifischen Funktionen in
  `pipeline/formats/` und dem Vision-Client `pipeline/vision.py`: PDF-Seiten mit
  Textebene liefern deren Text, Seiten ohne Textebene und Bilder je einen
  Vision-Aufruf (Text in Originalsprache plus kurze Beschreibung); Text und HTML
  werden dekodiert. Bilder in PDFs mit Textebene werden ignoriert. Ergebnis je
  Seite mit Herkunft und Modell in `content_pages`; bytegleiche Uploads
  übernehmen vorhandenen Text. Die alte Fotopipeline ist entfernt.
- Noch offen: Qualitätsbewertung teilweise lesbarer Seiten, Ausführung im
  Worker statt in der Anfrage, gezielte Neuverarbeitung nach Modellwechsel.
- Die Formate in der Reihenfolge von Schritt 1.2 unterstützen: zunächst PDF,
  Dokumentbilder und einfache Textformate; bei PDF vorhandenen Text pro Seite
  extrahieren, bei Scans und Dokumentbildern OCR ausführen.
- Volltext mit Seiten-/Abschnittsbezug, Extraktionsverfahren, Version und
  sichtbarem Qualitäts- oder Fehlerstatus persistieren.
- Ressourcenlimits für fremde Dateien, große PDFs und OCR festlegen. Leere,
  verschlüsselte, beschädigte und nur teilweise lesbare Dokumente explizit
  behandeln. Originale bleiben unverändert.
- Office und elektronische Rechnungen danach nach demselben Vertrag ergänzen;
  ältere und Apple-Formate erst nach der festgelegten Machbarkeitsprüfung.

**Abnahme:** Text-PDF, Scan und die ausgewählten einfachen Textformate sind mit
Quellenbezug verarbeitbar; fehlerhafte oder schlecht lesbare Testdokumente
erscheinen nicht als vollständig extrahiert. Verarbeitung lässt sich gefahrlos
wiederholen.

## 6. Allgemeine Metadaten extrahieren — entfällt, in Schritt 8 aufgegangen

Fachmetadaten werden nicht gesondert gespeichert. Schritt 6 der Pipeline
(`extract_facts`) bestimmt Partner, Dokumentart, Datum, Betrag, Attribute,
Tags und Dateinamen in einem Modellaufruf allein aus dem Text; siehe Schritt 8. Die folgenden Punkte gelten
nur noch, soweit sie diesen Aufruf betreffen.

- Ein versioniertes, validiertes Modellschema für allgemeine Eigenschaften
  einführen: zum Beispiel Typ, Titel, Datum, Absender und ein oder mehrere
  Empfänger. Zusammenfassung und Tags ergänzen, ersetzen aber nicht Volltext.
- Herkunft, Modell und Promptversion speichern; unbekannte oder unsichere
  Werte als solche darstellen. Inhalte aus Dokumenten niemals als
  Systemanweisungen ausführen.
- Optionale Personen-/Firmeneinträge und Namensvarianten berücksichtigen,
  ohne sie für die Verarbeitung vorauszusetzen.

**Abnahme:** Dieselbe Pipeline verarbeitet Dokumente für eine Person, mehrere
Personen und eine Firma; fehlende oder mehrdeutige Empfänger werden nicht
erfunden. Validierungs- und Modellfehler sind sichtbar und wiederholbar.

## 7. Presets, Ordnerbestand und Regeln implementieren

- Die in Schritt 1.1 definierten Presets und die Auswahl speichern;
  gegebenenfalls ein Standardpreset ohne persönliche Eingaben aktivieren.
- Fachliche Ordner mit Namen je Sprache, Quellordner-Zuordnungen und
  optionale Regeln in der Datenbank verwalten. Der fachliche Baum soll für
  die Serverablage und später den Desktop-Client nutzbar sein; Hash-Pfade
  bleiben davon unabhängig.
- API und Webansicht zum Auflisten und expliziten Verschieben oder Umbenennen
  von Einträgen ergänzen; Nutzeraktionen mit konkurrierenden Änderungen
  abgleichen.
- Die Freigabepolitik für neue Ordner
  für die beabsichtigte automatische Einsortierung überprüfen und vor deren
  Aktivierung ausdrücklich festlegen. Unsicherheit, Konflikte und Modellfehler
  dürfen nie als erfolgreiche Entscheidung erscheinen.
- Regeln vor Modellvorschlägen auswerten. Einfache Korrekturen dürfen eine
  Regel vorschlagen, aber nicht unbemerkt eine allgemeine Regel erzeugen.
- Kollisionen und problematische Namen im fachlichen Baum prüfen;
  Sprachwechsel darf bestehende Pfade nicht stillschweigend ändern.

**Abnahme:** Ein neuer Haushalt kann ohne Personen- oder Firmenkonfiguration
ein Preset verwenden; Ordner, Zuordnungen und Regeln sind nach Neustarts
vorhanden. Die gewählte Freigabepolitik und ihre Grenzen sind überprüfbar.

## 8. Ablagevorschläge erzeugen — als Merkmale umgesetzt

Umgesetzt in `pipeline/facts.py` mit dem englischen Prompt
`pipeline/prompts/facts.md`: ein Textmodell-Aufruf mit Eigentümerbeschreibung,
Partnern, Attribut-Keys, Tags und gekürztem Text; Antwort nach JSON-Schema,
Prüfung, einmalige Wiederholung mit Begründung und Speicherung am Inhalt. Der
Ordner „Partner/Jahr“ entsteht daraus einmalig in der Ablage (Stufe 7,
`pipeline/placement.py`): ohne Freigabe, mit eindeutigem Namen, danach fest.
Offen: Zusammenführen doppelter Partner und Bearbeiten von Merkmalen in der
Oberfläche.

- Für neue Dateien und Quellordner einen konkreten Zielvorschlag aus
  Quellkontext, Metadaten, Preset, anwendbaren Regeln und bestehender
  Struktur erzeugen. Das Modell bevorzugt passende vorhandene Ordner und
  darf neue vorschlagen. Ein übergebener Quellordner ist ein Hinweis, kein
  Beweis für einen passenden kanonischen Ordner.
- Identität und Mehrdeutigkeit von Personen/Firmen sowie mehrere Empfänger
  berücksichtigen, ohne blind personenbezogene Zuordnungen zu behaupten.
- Bestehende und neue Pfadkomponenten, Zuordnung, Sicherheit/Unsicherheit,
  Begründung und Modell-/Regelversion dauerhaft speichern. Modellvorschläge
  sind untrusted und werden gegen Regeln und Pfadsicherheit validiert;
  sie bestimmen keinen physischen Hash-Archivpfad.
- Automatische Ablage und erforderliche Freigaben gemäß der in Schritt 7
  festzulegenden Politik entscheiden. Ein leerer oder mehrdeutiger Quellordner
  darf nicht ungeprüft eine falsche Zuordnung erzwingen.
- Änderungen an bereits einsortierten Dateien nicht als Anlass zur erneuten
  automatischen Verschiebung verwenden.

**Abnahme:** Dokumente für Haushalt und Firma erzeugen nachvollziehbare
Vorschläge; ähnliche Dokumente verwenden bestehende Ordner, wenn passend.
Ungültige Pfade und unbrauchbare Modellantworten führen zu einem sichtbaren
Fehler statt zu einem erfundenen Ablageerfolg.

## 9. Sichere Serverablage und Konflikte

- Für jede erstmalige Einsortierung einen dauerhaften Operationsplan mit
  Quelle, Ziel, Eingabeidentität und nachvollziehbaren Zuständen anlegen.
  Entscheidungen und gegebenenfalls Freigaben an den konkreten Eingabestand
  binden; Warten belegt weder Worker noch Lease oder Retry.
- Das Original vor Abschluss oder Entfernung aus dem Upload-Bereich nachweislich in
  der Hash-Ablage sichern. Fachlichen Zielort in der DB zuweisen; Modellpfade,
  Kollisionen und konkurrierende oder zwischenzeitlich geänderte Eingaben
  prüfen. Keine fremden Einträge überschreiben.
- DB und Hash-Dateisystem nicht als atomare Einheit behandeln: Archivierung,
  Zustandswechsel und Folgearbeiten wiederaufnehmbar und idempotent
  ausführen. Hash-Originale bei fachlichen Umordnungen nicht verschieben.
- Einsortierung dauerhaft für die Oberfläche festhalten. Korrekturen und
  explizite Verschiebungen des Nutzers respektieren; vorhandene Dateien später
  nicht automatisch erneut organisieren.

**Abnahme:** Tests decken Neustart an Operationsgrenzen, doppelte Ausführung,
Kollisionen und parallele Bearbeitung ab. Kein Datenverlust, Überschreiben
fremder Inhalte oder erneute Verschiebung bereits einsortierter Dateien;
Fehler bleiben sichtbar.

## 10. Benachrichtigungen, Konflikte und Archiv in der Oberfläche

- Die erstmalige Verschiebung mit ursprünglichem und neuem Ort anzeigen;
  Korrektur beziehungsweise Nutzer-Verschiebung ermöglichen und die Zuordnung
  dauerhaft übernehmen.
- Erforderliche Freigaben und Konflikte mit Dokument, vorgeschlagenem Ziel,
  neuen Ordnern und Unsicherheit anzeigen; Bestätigung oder Korrektur nach
  der gewählten Freigabepolitik ermöglichen.
- Fortschritt und Fehler der Verarbeitung und Einsortierung anzeigen.
- Presetauswahl und optionale Personen-/Firmenangaben zugänglich machen;
  verständliche Defaults ohne Einrichtung persönlicher Daten anbieten.
- Dokumente, Metadaten und Verarbeitungsqualität anzeigen und die bestehende
  Foto-/Jobansicht erhalten.

**Abnahme:** Ein neuer Nutzer kann ohne Personenliste ein Dokument ablegen und
die erstmalige Verschiebung nachvollziehen und korrigieren. Andere Jobs bleiben
verwendbar, und ein Fehler wird nicht als Erfolg dargestellt.

## 11. Dokumentpipeline integriert freigeben

- Die Schritte 2–10 über den Web-Upload verbinden und die
  Dokumentfunktion erst aktivieren, wenn Erkennung, eventuell erforderliche
  Freigabe und sichere Serverablage vollständig funktionieren.
- Neue Dateien, übermittelte Quellordner, Bearbeitungen bekannter Einträge und
  Nutzer-Verschiebungen mit echten Beispieldokumenten lokal testen.
- Anleitung, unterstützte Formate, Grenzen, Zustand bei Fehlern und
  Wiederaufnahme dokumentieren.

**Abnahme:** Fotos bleiben funktionsfähig. Ein Testdokument wird nach der
gewählten Freigabepolitik genau einmal sicher einsortiert; seine Bearbeitung
aktualisiert denselben Eintrag ohne zusätzliche Datei oder automatische
Verschiebung. Eine Korrektur bleibt bei Neustart und erneuter Verarbeitung
erhalten.

## 12. Volltextsuche und Quellen

- Extrahierten Volltext einschließlich Seitenbezug mit PostgreSQL
  durchsuchbar machen; Sprache und exakte Begriffe wie Rechnungsnummern und
  Eigennamen berücksichtigen.
- API und Oberfläche für Suche, Filter und Treffer mit Dokument- und
  Seiten-/Textstellenbezug ergänzen.
- Extraktionslücken und unvollständig indizierte Dokumente sichtbar machen.
  Volltextindex aus gespeichertem Text reproduzierbar aufbauen. Bei
  Bearbeitung veraltete Treffer nicht als aktuellen Inhalt ausgeben; aktuelle
  Indizierung und gegebenenfalls Verzögerungen sichtbar machen.

**Abnahme:** Bekannte Begriffe und Nummern aus Testdokumenten werden gefunden,
Fundstellen verweisen auf die richtigen Seiten; fehlgeschlagene OCR wird nicht
als vollständig durchsuchbar dargestellt.

## 13. Bedeutungssuche und Hybrid-Ranking

Embeddings umgesetzt als Stufe 8 (`pipeline/embeddings.py`): Abschnitte je
Seite, `qwen3-embedding:0.6b`, pgvector mit HNSW-Index, Wiederverwendung für
bytegleiche Inhalte und eine Test-Suche im Pipeline-Tester. Offen: Kombination
mit Volltext und Faktenfiltern, Bewertung an einem Testkorpus und Neuaufbau bei
Modellwechsel.

- Text in Abschnitte mit stabiler Dokument-/Seitenzuordnung teilen und
  Embeddings mit Modell-ID und Indexversion speichern.
- Embedding-Erzeugung als optionale eigenständige Pipeline-Stufe ausführen;
  Fehler und Wiederholungen beeinflussen Volltextindex und Ablage nicht.
- pgvector konfigurieren, gleiches Modell für kompatible Dokument- und
  Anfragevektoren sicherstellen und einen wiederholbaren Neuaufbau für
  Modellwechsel vorsehen. Bereits extrahierten Text wiederverwenden.
- Semantische Treffer mit Volltexttreffern kombinieren und anhand eines
  kleinen, dokumentierten deutschen/englischen Testkorpus bewerten.

**Abnahme:** Ein sinngemäßer Treffer ohne identisches Suchwort wird gefunden;
exakte Nummernsuche funktioniert weiterhin. Modellwechsel und Neuindizierung
lassen Originale und Text unangetastet.

## 14. Fragen über Dokumente

- Anfragen interpretieren und über die Hybrid-Suche passende Kandidaten
  ermitteln; ein Modell bewertet oder beantwortet die Frage anhand
  bereitgestellter Fundstellen, nicht allein über einen System-Prompt.
- Antworten und Einschätzungen mit Dokument- und Seitenquellen sowie
  Unsicherheiten versehen. Persönlichen Kontext nur bei Bedarf und bewusst
  einbeziehen; Ergebnisse sind keine verbindliche steuerliche Einschätzung.
- Für „alles“-Fragen eine breitere, gegebenenfalls langsamere Kandidatensuche
  und transparente Grenzen vorsehen. Eine begrenzte Trefferliste darf nicht
  als Vollständigkeitsgarantie dargestellt werden.

**Abnahme:** Eine steuerbezogene Testfrage findet auch eine relevante
Handwerkerrechnung ohne das Wort „Steuer“ und zeigt die Quelle. Fehlende
Information und unsichere Relevanz werden erkennbar, statt erfunden.

## 15. Betrieb, Sicherheit und spätere Erweiterungen

- Backup und getestete Wiederherstellung von Datenbank, Originalen, Sidecars,
  Freigaben und Konfiguration einschließlich DB-/Archiv-Abgleich umsetzen.
- Vor produktivem oder gemeinsamem Zugriff Authentifizierung, Rechte,
  Datenschutz und sicheren Transport entwickeln; Familienordner selbst sind
  keine Zugriffskontrolle.
- Bereitstellung und Versionierung lokaler oder externer Text-, Vision- und
  Embedding-Modelle verbessern; Cloud-Nutzung bewusst freigeben.
- Anschließend nach Priorität weitere Dokumentformate,
  zusätzliche virtuelle Sichten, Ordnerhistorie, Fotosuche und andere
  Integrationen ausbauen.

**Abnahme:** Ein isolierter Restore stellt archivierte Originale und ihre
Zuordnungen nachvollziehbar wieder her. Sicherheits- und
Wiederherstellungsgrenzen sind dokumentiert, bevor der Stack über localhost
hinaus freigegeben wird.

## 16. Eigener Desktop-Client für Sync und Suche — später

- Einen eigenen Client vorsehen, beispielsweise zunächst für macOS: ein
  ausdrücklich ausgewählter lokaler Ordner wird über die Server-API
  synchronisiert; eine globale Schnellsuche verwendet die Serversuche.
  Zielplattform und Tastenkürzel sind festzulegen; Kürzel müssen konfigurierbar
  sein und bestehende Systemkürzel respektieren.
- Lokale Änderungen, neue Dateien und Ordner sowie Nutzer-Verschiebungen
  erkennen und zum Server übertragen. Die einmalige Einsortierung des
  Servers wird lokal nachvollzogen; bereits einsortierte Dateien werden nicht
  ohne Nutzeraktion erneut umorganisiert.
- Einen Sync-Vertrag mit Ausgangsbestand, fortsetzbarem Änderungsabgleich,
  stabilen IDs, Revisionen, Idempotenz und erkennbaren Konflikten entwickeln.
  Verhalten bei Offline-Änderungen, lokalen und serverseitigen Löschungen,
  Umbenennungen ohne sichere Identität, Namenskollisionen und
  plattformabhängigen Pfaden ausdrücklich festlegen.
- Lokale Schreib- und Verschiebeoperationen absturzsicher und
  wiederaufnehmbar ausführen; gleichzeitig bearbeitete Dateien nicht
  überschreiben und eigene Änderungen nicht als neue Nutzereingänge behandeln.
  Scans können unvollständig oder parallel zu Änderungen laufen; niemals
  Löschungen allein aus einem fehlgeschlagenen Scan ableiten.
- Authentifizierung, sicheren Transport und verständliche Status- und
  Konfliktanzeigen vor der Nutzung gegen den Server vorsehen.

**Abnahme:** In isolierten Testverzeichnissen werden neue und bearbeitete
Dateien mit dem Server abgeglichen; eine Server-Einsortierung erscheint
lokal, ohne Daten zu verlieren oder mehrfach zu verarbeiten. Offline- und
konkurrierende Änderungen führen zu nachvollziehbaren Konflikten. Die
Schnellsuche liefert Treffer der Server-API.
