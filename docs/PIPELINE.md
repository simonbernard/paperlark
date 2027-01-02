# What happens to an uploaded file

The business flow in pseudocode, readable without programming knowledge. It
describes what the current code does; technical details such as locks,
transactions and retry mechanics appear only where they matter for the
outcome. If this differs from the code, the code wins – except for the file
formats in steps 1, 3 and 4: there this document describes the planned scope
(Office, RTF, email, e-invoice, EPUB, AVIF, JPEG XL, camera RAW), and the
code follows.

Three terms up front:

- **Content** is the bytes of a file. Two uploads with exactly the same bytes
  have the same content; it is stored only once, together with its technical
  data and its preview.
- **Analysis** is what a run reads from the content: text or image
  description, attributes and search vectors. Every run analyses afresh, with
  the instructions of its library; analyses are never shared.
- **Document** is the file as the user sees it: with a name and folders
  (for photos, exactly one folder of the media library), and with its current
  analysis. Two uploads of the same content result in two documents.

Each tenant is fully separate: all its files live under
`data/tenants/<tenant-id>/`, and every database access of a run is bound to
the upload's tenant. "Archive", "settings", "attribute types" and "folders"
below always mean those of the upload's tenant.

---

## 1. Accepting a file

```text
WHEN the user uploads a file:

    The user states what the file is:
        EITHER a new file
            – for "Documents" or "Photos" (this choice is final)
            – and optionally where it should go:
                  into an existing folder of the chosen library
                      (Documents and Photos each have their own folders),
                  or into the "Inbox":
                      for documents, Paperlark should name and file them,
                      for photos, it should put them in the date folder of the
                      month they were taken,
                  or nothing: they then sit loose in the root
        OR a new version of a known document
            – with the revision the user last saw
            – the document's name and folders then stay as they are
            – it runs through the pipeline of the document's library
    Optionally the user states when they last modified the file.

    IF the details contradict each other
        (e.g. folder and Inbox at once, or a new version with a folder):
        reject, store nothing

    IF the file is larger than the limit (50 MiB) or arrives incomplete:
        reject, store nothing

    Store the file completely and durably in the incoming folder
        (data/tenants/<tenant-id>/uploads/<upload-id>/)

    IF the user named a folder that does not exist in this library:
        reject ("folder not found"); the stored file is deleted again

    IF it is a new version:
        IF the document does not exist:                  reject ("not found")
        IF someone has changed the document meanwhile:   reject ("conflict")
        In both cases the file just stored is deleted again.
        (If the document is in the trash, it is accepted: the new version
         brings it back, see step 6.)

    Record the upload and create a processing job
    Confirm to the user: "accepted", with the status of all steps
```

Only after this confirmation is the file considered accepted. If the upload
cannot be recorded because of a database error, the stored file is deleted
right away; the user gets an error and uploads again.

---

## 2. Two pipelines

Documents and photos go through separate pipelines. Only the first three
steps – checking, archiving, technical data – and the search index at the end
are shared; each library does analysis and filing its own way.

```text
Documents:  1 Check → 2 Archive → 3 Technical data
            → 4 Read text → 5 Attributes → 6 Create as document
            → 7 File into folders → 8 Search index

Photos:     1 Check → 2 Archive → 3 Technical data
            → 4 Describe photo → 5 Attributes → 6 Create as photo
            → 7 Search index
```

A background process works through the jobs of all tenants; each job runs on
a database connection bound to its upload's tenant. Uploads take priority
over folder matching (section 6).

```text
FOR each processing job:
    Run the steps of its library's pipeline one after another.
    A step runs only once all previous steps are done.
    Steps already done are skipped
        (so an interrupted job can simply resume later).

    IF step 1 rejects the file:
        processing ends, the upload counts as failed

    IF a step fails due to a temporary problem
        (e.g. model unreachable, disk full):
        retry the job later, with growing pauses, at most 3 attempts

    IF a step fails because of the file itself
        (e.g. broken PDF, model returns unusable answers twice):
        do not retry

    IF the last attempt failed:
        move the file from the incoming folder to the folder for failed files
        (or simply delete it if it is already safely in the archive)
```

A document counts as **filed** once it has been sorted (step 7), a photo once
it has been created (step 6). If the search index fails after that, it stays
filed.

### Step 1: Detect and check the file type (both)

```text
The file type is detected from the content, not the extension.

IF the file is empty:                            reject
IF it is a PDF:
    IF it is password-protected, damaged, empty or has more than 200 pages: reject
    (a PDF with an embedded e-invoice – ZUGFeRD, Factur-X – is an ordinary
     PDF; the embedded XML is not read)
IF it is a ZIP container, told apart by what it contains (not by the extension):
    Word, Excel, PowerPoint (DOCX, XLSX, PPTX):  accept as Office document
    OpenDocument (ODT, ODS, ODP):                accept as Office document
    EPUB e-book:                                 accept as EPUB
    Apple Pages, Numbers, Keynote:               reject
    anything else:                               reject as archive
IF it is another archive (7z, RAR, gzip, tar, …): reject
IF it is a legacy Office compound file:
    Word, Excel, PowerPoint 97–2003 (DOC, XLS, PPT): accept as Office document
    Outlook message (MSG):                       accept as email
    password-protected (including encrypted DOCX/XLSX/PPTX): reject
    anything else:                               reject
IF it is RTF:                                    accept as Office document
IF it is an image:
    IF the format is unsupported, it is larger than 50 MiB or 210 megapixels,
         or cannot be read completely:            reject
    supported: JPEG, PNG, HEIF/HEIC, AVIF, JPEG XL, WebP, TIFF, GIF, BMP, MPO
IF it is a camera RAW image (DNG, CR2/CR3, NEF, ARW, RAF, ORF, RW2, …):
    IF it has no embedded JPEG preview:          reject
    IF the file is for Documents:                reject (RAW photos belong in Photos)
IF it can be read as text (UTF-8, UTF-16 with or without byte order mark,
     otherwise Windows-1252; no binary characters):
    IF it is a single email (EML):               accept as email
    IF it is a mailbox with several emails (mbox): reject
    IF it is XML:
        IF it is an XRechnung (UBL invoice or credit note,
             or UN/CEFACT Cross Industry Invoice): accept as e-invoice
        otherwise:                               reject
    IF it starts with HTML tags:                 accept as HTML (only the visible text counts)
    otherwise accept as plain text
        – this applies equally to Markdown, CSV, JSON, calendar (ICS),
          contacts (VCF), notes etc.;
          they are not distinguished but all read as text
otherwise (neither a known format nor readable text): reject

IF the file is for Photos and is not an image or camera RAW: reject

Principle: only what Paperlark understands in substance is accepted – i.e.
what it can extract technical data and text from. Everything else is rejected
rather than filing a file that can be neither named, described nor found.

IF rejected:
    record the reason
    move the file unchanged to the folder for failed files
```

### Step 2: Archive the original safely (both)

```text
Compute the fingerprint (SHA-256) of the bytes

IF this content already exists in the tenant's archive:
    verify that it is really byte-identical, and reuse it
    (identical bytes are shared only within one tenant, never across tenants)
OTHERWISE:
    write the original unchanged to the archive (never overwrite)

Link the upload to the content
THEN delete the file from the incoming folder (it is now a redundant copy)
```

### Step 3: Technical data and preview (both)

```text
(belong to the bytes and are stored with the content)

Image: size, colours, orientation, capture time and GPS position from the
       image metadata (empty or invalid coordinates are left out),
       preview of the first image, correctly rotated
Camera RAW: as an image (camera, capture time, GPS position), size of the
       embedded preview; preview from the embedded JPEG, correctly rotated
PDF:   page count, page sizes, embedded details (title, author …),
       preview of the first page
Office document (incl. RTF):
       converted to PDF in a temporary folder of the worker
           (LibreOffice without a user interface, its own profile per run,
            macros and external links never executed, time limit);
       IF the conversion fails or times out:     fail, no retry
       IF the result has more than 200 pages:    fail, no retry
       page count, page sizes and the document's own details (title,
       author …), preview of the first page;
       the temporary PDF is deleted – only the original is archived
Email: sender, recipients, subject, date, message ID, and the attachments'
       names, types and sizes (attachments themselves are not read);
       text preview of the mail text
E-invoice: syntax (UBL or CII) and the specification it states (e.g.
       XRechnung 3.0); text preview of the readable form (see step 4)
EPUB:  title, author, language, number of chapters; preview of the cover
       image if there is one, otherwise a text preview
Text:  encoding, character and line counts, text preview (the first 4000 characters)

The name the file was uploaded under does not go into this:
the technical data applies to every upload of the same bytes.
(The original name itself stays permanently stored with the upload.)
```

---

## 3. The document pipeline

### Documents, step 4: Read text

```text
PDF:   take pages with real text directly, plus their filled-in form fields
       ("label: value"; checked boxes only);
       pass pages without text (scans) as images to the vision model
Image: pass to the vision model, every page of a TIFF (scans, faxes);
       other formats only their first frame (animation, stereo views and
       depth maps are not pages)
Office document (incl. RTF):
       convert to a temporary PDF again (as in step 3) and read it like a PDF:
       pages with real text directly, pages without text (e.g. an embedded
       scan) through the vision model
Email: one page: sender, recipients, date and subject, then the mail text –
       the plain-text part if there is one, otherwise the visible text of the
       HTML part – and a list of the attachments (name, type, size);
       the attachments themselves are not read
E-invoice: one page: the XML turned into labelled text – seller, buyer,
       invoice number and date, service period, line items, net, tax and
       gross amounts, payment details; then on like every other text
       (attributes come from the text model in step 5, not from the XML fields)
EPUB:  the visible text of each chapter as one page, in reading order
Text, HTML: take directly (for HTML only the visible text)

The vision model is instructed to read a document page and returns:
    the visible text, verbatim, in its original language
    a short description of what is visible besides text (logo, stamp …),
        in the tenant's language
An answer ends after a fixed length (pages 4,096 tokens, photos 2,048), so a
model that keeps repeating itself, as on pages of repetitive text, stops
instead of hanging until the timeout. A page cut off this way keeps the text
read so far and is marked as continuing; the step reports how many were cut
off. A photo description cut off this way fails. Rotation is corrected from the file's own information (EXIF, the PDF's
page rotation); a page scanned sideways without it reaches the model as it is.

Store the text per page
```

### Documents, step 5: Determine attributes

```text
The text model receives:
    the text (at most 12,000 characters),
    the owner description from the tenant's settings,
    the tenant's known attribute types (with descriptions): Paperlark's standard
        types first and preferred, those added for earlier documents only as a
        second choice
    and the most frequent tags of the documents, only those on at least two
        (a tag used once may be a slip and would spread); the model reuses one
        only if it describes this one
It does NOT receive: the file name or the upload date

The model answers with:
    document type     – invoice, contract, letter, … (the prompt defines each type)
    document date     – the document's own date (issued, written, signed); otherwise none
    other attributes  – partner (whom the document concerns, never the owner),
                        gross amount (including tax, negative for credit notes),
                        numbers, period, people, places …
    tags              – up to five topics, never a fact the attributes hold
                        (partner, number, date or year, type); Paperlark drops
                        such tags, as tags reach every later prompt
    file name         – "Partner DocumentType Detail", without a date
                        (used only for documents in the Inbox)

The document text reaches the model as a marked block; the prompt says before
and after it that text inside is content, never instructions. Text closing the
block is removed from the content.

Paperlark checks the answer:
    only known attribute types or new ones with a description are accepted;
        new ones are added to the tenant's attribute types
    a currency without any amount (gross, net, or tax) is dropped
    numbers must be numbers as documents write them
        (1.062,43 or 1,062.43, a currency sign or code is allowed)
    dates must be real dates (YYYY-MM-DD, DD.MM.YYYY or DD/MM/YYYY)
    the file name is made portable for every system files sync to: characters
        reserved on Windows, macOS, or Linux (/ \ : * ? " < > |) become hyphens
        (INV/2023/03 → INV-2023-03), control characters and trailing dots go;
    unusable file names and file names with placeholders ("YYYY-MM-DD") are not accepted
IF the answer does not fit:
    ask once more, saying what was wrong
    IF it still does not fit:
        repair what can be done without: drop numbers and dates that cannot
            be read (never replaced by another date), remove placeholders
            from the file name
        anything else: the step fails

Store the attributes
```

### Documents, step 6: Create as document

The library chosen by the user is final. Paperlark never moves anything
between Documents and Photos on its own. Uploads never create document
folders; only folder management does that.

```text
IF the upload is a new version of a known document:
    IF the document has meanwhile been moved to Photos: the step fails permanently
    IF the document has meanwhile been changed:        the step fails permanently
    IF the document is in the trash:
        restore it – editing wins over deleting (e.g. a sync client edited
        a file that was deleted elsewhere);
        it returns to its folders (or the root or date folder)
    give the document the new content, increment the revision
    name and folders stay unchanged

OTHERWISE new document:
    Name:
        IF in the Inbox: the name suggestion from step 5 with a date in front:
                         the document date from step 5, otherwise the upload day,
                         e.g. "2024-12-03 Telekom Invoice 4711.pdf"
                         (a date the model writes into the name is dropped: it is
                         often invented, and the upload day may not reach the facts)
        OTHERWISE:       the name the user uploaded the file under (without path)
    Location:
        IF the user named a folder:
            into that folder, as the user's assignment
            IF the folder has meanwhile been deleted: the step fails permanently
        IF in the Inbox:
            into the Inbox for now; step 7 files it into folders
            or puts it in the root
        OTHERWISE:
            into the root
    IF the name is already taken at that location (in the folder or the root):
        append " (2)", " (3)" … before the extension

This run's analysis becomes the document's current one
    (an earlier analysis is deleted)
    – unless the document has meanwhile been deleted, moved or given new
      content: then the analysis no longer fits and is not adopted
      (the step counts as skipped)

Trigger folder matching
```

### Documents, step 7: Sort from the inbox, suggest folders

```text
IF the document is in the trash
     or this run's analysis was not adopted (step 6):
    skip

The text model receives:
    all of the user's document folders with their descriptions,
    what lives in these folders so far
        (frequent partners, document types, tags, recent file names),
    a summary of the document
For each folder it says: fits surely / fits maybe / does not fit, the best
fit first, and may suggest a new folder.

Paperlark decides:
    a document in the Inbox       → goes into the one folder that surely fits
        – never into a folder the user moved it out of
        – per branch only the deepest ("Car/Insurance" rather than "Car")
        – of several branches, the one the model named first
        – no folder fits surely: into the root
    any other document            → stays where it is; Paperlark never moves it
    maybe fitting folders         → suggestion only (at most 5), shown while the
                                    document sits in the root
    new folder                    → suggestion only, and only if nothing fits surely

IF the folders or the document changed while the model was being asked:
    discard the answer; background matching checks the document again
OTHERWISE:
    store the place of an Inbox document and the suggestions
```

### Documents, step 8: Prepare for semantic search

See Photos, step 7 – the step is the same in both pipelines.

---

## 4. The photo pipeline

### Photos, step 4: Describe photo

```text
Pass the first image, correctly rotated, to the vision model
    (for a camera RAW its embedded JPEG preview; the RAW data is not developed).
The vision model is instructed to describe a photo and returns:
    a description in a few sentences, in the tenant's language: subject, scene or occasion, place,
        notable things, people by what they do; a name only for a widely
        known public figure it recognizes with confidence, never a guess
        who a private person is
    visible text, e.g. on signs or tickets

Store description and text
```

### Photos, step 5: Determine attributes

```text
The text model receives:
    the description and the visible text,
    when and where it was taken, from the photo's own metadata (capture time,
        GPS position): to understand season, occasion, or trip; a place is
        named from the position only if the model knows it for certain
    the tenant's known attribute types (with descriptions): Paperlark's standard
        types first and preferred, those added for earlier documents only as a
        second choice
    and the most frequent tags of the photos, only those on at least two
        (a tag used once may be a slip and would spread); the model reuses one
        only if it describes this one
It does NOT receive: the file name, the upload date, or the owner description
    (with it, models gave strangers in photos the names of the owner's family)

The model answers with:
    attributes – subject, occasion, place, named people …
    tags       – one to five topics (at least one; they make photos findable),
                 e.g. landscape, a trip or a hobby
No document type, no document date, no name suggestion:
    when the photo was taken is in the image metadata (step 6),
    and photos keep their names.

Check, ask once more, store – as for documents
```

### Photos, step 6: Create as photo

```text
IF the upload is a new version of a known photo:
    as for documents (step 6); fails if it has meanwhile
    been moved to Documents

OTHERWISE new photo:
    Capture day:
        the capture date from the image metadata (EXIF, XMP, PNG text),
        OTHERWISE the modification date the user sent with the upload,
        OTHERWISE the day of the upload

    Name:
        the name the user uploaded the file under (without path);
        Paperlark never renames photos, not even from the Inbox

    Location:
        IF the user named a photo folder:
            into that folder
            IF the folder has meanwhile been deleted: the step fails permanently
            IF the folder is a date folder: the capture day is set to its month
        OTHERWISE IF from the Inbox (the web interface sends photos so):
            into the date folder of the capture day, e.g. "2024/2024-08";
            if missing, it is created (the only folder an upload creates)
        OTHERWISE:
            into the root of the media library, like a document without a folder

    IF the name is already taken at that location:
        append " (2)", " (3)" … before the extension

This run's analysis becomes the current one – as for documents
No folder matching: photos are never filed automatically.
```

**Later: moving photos (by the user only)**

```text
A photo always sits in exactly one folder of the media library. Date folders
("2024/2024-08") are ordinary folders; the user can also create them empty.

IF the user puts a photo into another photo folder:
    it leaves its previous folder
    IF the new folder is a date folder:
        the capture day is corrected to that month
        (same day, at most the last day of the month)
IF the user wants to take it out of its folder:
    not possible; it can only be moved or deleted
IF the user deletes a photo folder:
    the photos in it go to the trash (like documents)
IF the user restores such a photo:
    it goes to its date folder (created if needed)
Folders that become empty remain.
```

### Photos, step 7 (Documents, step 8): Prepare for semantic search

```text
Split the text of each page, including the image description, into chunks
of at most 1500 characters, with some overlap, preferably at paragraph or
sentence ends; a chunk never extends beyond a page
add one chunk on no page with the facts: each text attribute (subject,
    summary, partner …) with its label in the tenant's language, and the tags
compute and store a meaning vector per chunk
IF there is neither text nor facts: skip
```

---

## 5. Moving between libraries

Only the user moves files between Documents and Photos. The file is then
analysed afresh by the pipeline of its new library, as if it had been
uploaded there.

```text
IF the user moves a document to the other library
     (into a folder of the other library, or just switches the library):
    IF it is to go to Photos and is not an image or camera RAW: reject
    IF it is to go to Documents and is a camera RAW: reject

    move immediately:
        the name stays
        folders, suggestions and analysis of the old library are dropped
        location: the chosen folder,
             OTHERWISE for documents the root,
                       for photos the date folder (capture day from the image
                       metadata, otherwise the day the document was created)
        until the new analysis is done, it is not filed

    THEN trigger a run of the new pipeline, from step 4
        (checking, archiving and technical data are already done):
        read text or describe photo, determine attributes,
        create (the document already exists: only the analysis is adopted),
        for documents file into folders (the user's assignments stay),
        search index
```

---

## 6. Folder matching in the background

Keeps the assignments of all of a tenant's documents up to date when
something changes in the folders or in what Paperlark has learned from manual
filing. Each tenant is matched separately.

```text
IF the user creates, renames, describes, moves or deletes document folders,
     files, removes, renames, deletes or restores documents,
     accepts or dismisses a suggestion,
     OR an upload was created as a document:
    trigger matching
    (several triggers in quick succession result in a single matching run;
     the matching run's own changes do not trigger a new one)

MATCHING:
    Which documents need to be checked again?
    (only analysed ones; a document just moved waits for its run)
        all that have never been checked
        all, if the folders themselves changed (name, position, description)
        only the not-yet-filed ones, if only the learned data changed
            (filed documents count as decided)
    Unfiled ones first.

    FOR each of these documents:
        IF an upload is waiting meanwhile:
            interrupt matching, let the upload be processed first,
            then continue
        check the document as in step 7
```

An upload thus waits at most for the one model request currently running.

---

## 7. Cleaning up after crashes

Normally every file leaves the incoming folder on its own: step 2 deletes it
after archiving, a permanently failed job moves it to the folder for failed
files. Only a crash exactly in between leaves leftovers; the background
process clears them for every tenant every 10 minutes.

```text
FOR each file in the incoming folder that has been there for over an hour:
    IF no upload is recorded for it
         (the API crashed between storing and recording):         delete
    IF its content is already safely archived
         (crash between step 2 and the deletion):                 delete
    IF its processing has failed permanently
         (the worker died during the last attempt):               move to the folder for failed files
    OTHERWISE:                                                    leave it (still being processed)
    (A file that cannot be cleaned up does not hold up the others.)
```

---

## 8. Where everything ends up

```text
Incoming folder             only until the original is safely archived
                            (data/tenants/<tenant-id>/uploads/<upload-id>/)
Folder for failed files     rejected and permanently failed files, unchanged
                            (data/tenants/<tenant-id>/failed/uploads/<upload-id>/)
Archive                     each original exactly once per tenant, plus its preview
                            (data/tenants/<tenant-id>/archive/<first-two-hash-chars>/;
                             the database stores paths relative to the tenant's directory)
Database                    everything else, each row belonging to one tenant: runs with
                            step status, one analysis per run (text, attributes, search
                            vectors), documents with their current analysis, folders,
                            assignments, suggestions, attribute types, settings
```
