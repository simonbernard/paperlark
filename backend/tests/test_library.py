import dataclasses
import io
from unittest.mock import patch
from uuid import UUID, uuid4

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from api_case import TESTER, ApiTestCase, facts_answer
from paperlark.jobs.handlers import JobHandlers
from paperlark.jobs.kinds import LIBRARY_PRIORITY, MATCH_LIBRARY, match_library_job_id
from paperlark.jobs.queue import Job, JobQueue
from paperlark.pipeline.facts.answer import DocumentFactsAnswer, PhotoFactsAnswer
from paperlark.library import knowledge, matching
from paperlark.library.matching import MatchAnswer
from paperlark.pipeline.types import StepError
from paperlark.pipeline.vision import PageReading


def image(color="white", captured=None, format="PNG", text=None):
    buffer = io.BytesIO()
    exif = Image.Exif()
    if captured:
        exif[36867] = captured
    options = {}
    if text:
        options["pnginfo"] = PngInfo()
        for key, value in text.items():
            options["pnginfo"].add_text(key, value)
    with Image.new("RGB", (20, 10), color) as picture:
        picture.save(buffer, format=format, exif=exif, **options)
    return buffer.getvalue()


MEADOW_PAGE = PageReading(visible_text="", description="Green meadow")
RECEIPT = PageReading(visible_text="Telekom Rechnung 12,50 EUR", description="A receipt")


class LibraryTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.app.state.settings.pipeline_upload_max_bytes = 1024 * 1024

    def folder(self, name, parent_id=None, **fields):
        response = self.client.post(
            "/api/folders", json={"name": name, "parent_id": parent_id, **fields}, headers=TESTER,
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["id"]

    def filed(self, content, folders=(), **upload):
        upload_id = self.upload_to(content, **upload)
        self.process(upload_id, folders=folders)
        return upload_id, self.document_of(upload_id)

    def places(self, document):
        """Where the document is and who put it there; empty in the root or the inbox."""
        folder = document["folder"]
        return [(folder["path"], document["placed_by"])] if folder else []

    def rematch(self, upload_id, *folders):
        self.script(folders=folders)
        return self.runner.run(UUID(upload_id), "match_folders")

    def open(self):
        return self.client.get("/api/documents?open=true").json()["items"]

    def root(self):
        return [item["name"] for item in self.open() if item["library"] == "documents"]

    def run_library_job(self, folders=(), **answers):
        """Run the library job once; returns its result and how many matches it asked for."""
        job = Job(match_library_job_id(self.tenant_id), MATCH_LIBRARY, {}, 1, 3, uuid4())
        self.script(folders=folders, **answers)
        self.models.reset()
        result = JobHandlers(self.runner)(job, lambda _connection: True)
        return result, len(self.models.calls_for(MatchAnswer))

    def suggested(self, document_id):
        item = next(item for item in self.open() if item["id"] == document_id)
        return [(entry["path"], entry["new"]) for entry in item["suggestions"]]

    def test_uploads_go_to_their_folder_or_the_root_and_keep_their_name(self):
        self.folder("Versicherung", self.folder("Auto"))
        _, placed = self.filed(b"Rechnung", folder="auto/versicherung", filename="Police.txt")
        self.assertEqual(placed["filename"], "Police.txt")
        self.assertEqual(self.places(placed), [("Auto/Versicherung", "user")])
        _, loose = self.filed(b"Notiz", filename="Notiz.txt")
        self.assertEqual((self.places(loose), self.root()), ([], ["Notiz.txt"]))
        _, twin = self.filed(b"Notiz 2", filename="notiz.txt")
        self.assertEqual(twin["filename"], "notiz (2).txt")
        # A name taken in the root is free in a folder.
        _, foldered = self.filed(b"Notiz 3", folder="Auto", filename="Notiz.txt")
        self.assertEqual(foldered["filename"], "Notiz.txt")

    def test_document_detail_lists_its_facts_and_tags(self):
        _, document = self.filed(b"Rechnung", filename="Rechnung.txt")
        facts = [(fact["key"], fact["value"]) for fact in document["facts"]]
        self.assertEqual(facts[:3], [
            ("document_type", "invoice"), ("document_date", "2024-12-03"), ("partner", "Telekom"),
        ])
        self.assertIn(("meter_number", "A-17"), facts)
        gross = next(fact for fact in document["facts"] if fact["key"] == "gross_amount")
        self.assertEqual((gross["value_type"], gross["labels"]["en"]), ("number", "Gross amount"))
        self.assertEqual(document["tags"], ["Telefon"])

    def test_document_detail_suggests_folders_and_reads_its_pages(self):
        auto = self.folder("Auto")
        upload_id = self.upload_to(b"Rechnung Werkstatt", filename="Rechnung.txt")
        self.process(upload_id, possible=("Auto",))
        document = self.document_of(upload_id)
        self.assertEqual(
            [(item["folder_id"], item["path"], item["new"]) for item in document["suggestions"]],
            [(auto, "Auto", False)],
        )
        pages = self.client.get(f"/api/documents/{document['id']}/text").json()
        self.assertEqual([(page["page"], page["text"], page["source"]) for page in pages], [(1, "Rechnung Werkstatt", "plain")])
        # Every answer about the document carries the suggestions still open.
        rejected = self.client.delete(
            f"/api/documents/{document['id']}/folders/{auto}", params={"keep": "true"}, headers=TESTER,
        ).json()
        self.assertEqual(rejected["suggestions"], [])

    def test_uploads_never_create_folders(self):
        response = self.client.post(
            "/api/uploads", params={"filename": "a.txt", "library": "documents", "folder": "Neu"},
            content=b"Brief", headers=TESTER,
        )
        self.assertEqual(response.status_code, 404, response.text)
        self.assertEqual(self.client.get("/api/folders").json(), [])
        self.assertEqual(list((self.tenant_dir / "uploads").iterdir()), [])
        # Deleted after the upload was accepted: the upload fails for good.
        folder = self.folder("Alt")
        upload_id = self.upload_to(b"Brief", folder="Alt")
        self.client.delete(f"/api/folders/{folder}", headers=TESTER)
        with self.assertRaises(StepError) as raised:
            self.process(upload_id)
        self.assertFalse(raised.exception.transient)
        failed = self.runner.results(UUID(upload_id))["register_document"]
        self.assertEqual(failed["error_code"], "folder_not_found")
        self.assertEqual(self.client.get("/api/folders").json(), [])

    def test_a_new_version_restores_a_trashed_document(self):
        # An edit wins over a deletion, e.g. when a sync client edited a file deleted elsewhere.
        self.folder("Alt")
        _, document = self.filed(b"Alt", folder="Alt", filename="Alt.txt")
        url = f"/api/documents/{document['id']}"
        update = {"filename": "Alt.txt", "document_id": document["id"],
                  "expected_revision": document["revision"]}
        waiting = self.upload_to_params(update, b"Neu")
        self.assertEqual(self.client.delete(url, headers=TESTER).status_code, 200)
        # Deleted while the upload waited: it comes back with the new content.
        self.process(waiting)
        restored = self.client.get(url).json()
        self.assertEqual(
            (restored["deleted_at"], restored["revision"], self.places(restored)),
            (None, 2, [("Alt", "user")]),
        )
        # Deleted before the upload: accepted, and restored the same way.
        self.client.delete(url, headers=TESTER)
        again = self.upload_to_params({**update, "expected_revision": 2}, b"Neuer")
        self.process(again)
        self.assertEqual(
            (self.client.get(url).json()["deleted_at"], self.client.get(url).json()["revision"]),
            (None, 3),
        )
        # An outdated revision is still a conflict, trash or not.
        self.client.delete(url, headers=TESTER)
        stale = self.client.post(
            "/api/uploads", params={**update, "expected_revision": 2}, content=b"x", headers=TESTER,
        )
        self.assertEqual(stale.status_code, 409, stale.text)

    def upload_to_params(self, params, content):
        response = self.client.post("/api/uploads", params=params, content=content, headers=TESTER)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["upload_id"]

    def test_answers_for_outdated_folders_or_content_are_dropped_and_matched_again(self):
        _, document = self.filed(b"Police", filename="Police.txt")
        with self.pool.connection() as connection:
            stale = matching.load_input(connection, UUID(document["id"]))
        self.folder("Versicherungen")
        with self.pool.connection() as connection, connection.transaction():
            self.assertTrue(matching.apply(connection, stale, matching.Choice())["outdated"])
        result, calls = self.run_library_job(["Versicherungen"])
        self.assertEqual((result["matched"], calls), (1, 1))
        self.assertEqual(self.suggested(document["id"]), [("Versicherungen", False)])
        # Neither the answer for the old folders nor one for another analysis undoes it.
        with self.pool.connection() as connection, connection.transaction():
            current = matching.load_input(connection, UUID(document["id"]))
            for outdated in (stale, dataclasses.replace(current, analysis_id=uuid4())):
                self.assertTrue(matching.apply(connection, outdated, matching.Choice())["outdated"])
        self.assertEqual(self.suggested(document["id"]), [("Versicherungen", False)])

    def test_root_documents_get_a_new_matching_folder_as_suggestion(self):
        _, document = self.filed(b"Rechnung", filename="Police.txt")
        self.assertEqual(self.root(), ["Police.txt"])
        self.folder("Versicherungen")
        with self.pool.connection() as connection:
            job = connection.execute(
                "SELECT kind, status FROM jobs WHERE id = %s", (match_library_job_id(self.tenant_id),),
            ).fetchone()
        self.assertEqual(dict(job or {}), {"kind": MATCH_LIBRARY, "status": "queued"})
        result, _calls = self.run_library_job(["Versicherungen"])
        self.assertEqual((result["stale"], result["matched"]), (1, 1))
        # Paperlark sorts only the inbox: the document stays where it is.
        self.assertEqual(self.root(), ["Police.txt"])
        self.assertEqual(self.suggested(document["id"]), [("Versicherungen", False)])
        # Nothing changed since: the next run asks no model.
        self.assertEqual(self.run_library_job()[1], 0)

    def test_learning_matches_only_open_documents_again(self):
        self.folder("Telekom")
        other = self.folder("Sonstiges")
        _, manual = self.filed(b"Rechnung 1", folder="Telekom", filename="a.txt")
        _, root = self.filed(b"Rechnung 2", filename="b.txt")
        _, automatic = self.filed(b"Rechnung 3", folders=["Sonstiges"], filename="c.txt")
        self.assertEqual(self.run_library_job()[1], 0)
        with self.pool.connection() as connection:
            before = knowledge.load(connection)
        # Filing by hand teaches the folder: its profile and examples change.
        self.client.put(f"/api/documents/{automatic['id']}/folders/{other}", headers=TESTER)
        with self.pool.connection() as connection:
            after = knowledge.load(connection)
            stale = knowledge.stale(connection, after)
        self.assertEqual(before.definitions, after.definitions)
        self.assertNotEqual(before.fingerprint, after.fingerprint)
        self.assertEqual(stale, [UUID(root["id"])])
        self.assertIn("partners Telekom (1)", after.render())
        profiles = {item["path"]: item["profile"] for item in self.client.get("/api/folders").json()}
        self.assertEqual(profiles["Telekom"]["partners"], [["Telekom", 1]])
        self.assertEqual(manual["library"], "documents")

    def test_open_documents_get_suggestions_that_resolve_themselves(self):
        auto = self.folder("Auto")
        insurance = self.folder("Versicherung", auto)
        home = self.folder("Haus")
        self.folder("Steuer")
        _, document = self.filed(b"Brief", filename="Brief.txt")
        upload_id = self.upload_to(b"Police", filename="Police.txt")
        self.process(upload_id, possible=["Auto", "Auto/Versicherung", "Haus"], no=["Steuer"])
        police = self.document_of(upload_id)
        self.assertEqual(self.places(police), [])
        self.assertEqual(self.suggested(police["id"]), [
            ("Auto/Versicherung", False), ("Haus", False),
        ])
        self.assertEqual(self.suggested(document["id"]), [])
        # From the inbox a clear match files the document; a possible one in its branch is no
        # suggestion.
        filed = self.upload_to(b"Police 2", filename="Police 2.txt", inbox=True)
        self.process(filed, folders=["Steuer"], possible=["Steuer", "Haus"])
        self.assertEqual(self.places(self.document_of(filed)), [("Steuer", "paperlark")])
        rejected = self.client.delete(
            f"/api/documents/{police['id']}/folders/{home}", headers=TESTER,
        ).json()
        self.assertIsNone(rejected["deleted_at"])
        self.assertEqual(self.suggested(police["id"]), [("Auto/Versicherung", False)])
        self.client.put(f"/api/documents/{police['id']}/folders/{insurance}", headers=TESTER)
        self.assertNotIn(police["id"], [item["id"] for item in self.open()])

    def test_new_folders_are_suggested_accepted_or_dismissed(self):
        self.folder("Haus")
        new = {"name": "Stadtwerke", "parent_path": "Haus", "reason": "Energy bills"}
        first = self.upload_to(b"Strom", filename="Strom.txt")
        self.process(first, new_folder=new)
        second = self.upload_to(b"Gas", filename="Gas.txt")
        # The model sees new folders proposed for other documents, not its own.
        with self.pool.connection() as connection:
            own = matching.load_input(connection, UUID(self.document_of(first)["id"])).proposed
        self.assertEqual(own, ())
        self.process(second, new_folder=new)
        with self.pool.connection() as connection:
            other = matching.load_input(connection, UUID(self.document_of(first)["id"])).proposed
        self.assertEqual(other, ("Haus/Stadtwerke",))
        # A clear match wins over a new folder.
        third = self.upload_to(b"Wasser", filename="Wasser.txt", inbox=True)
        self.process(third, folders=["Haus"], new_folder=new)
        groups = self.client.get("/api/suggestions/new-folders").json()
        self.assertEqual(
            [(group["path"], sorted(item["name"] for item in group["documents"])) for group in groups],
            [("Haus/Stadtwerke", ["Gas.txt", "Strom.txt"])],
        )
        accepted = self.client.post(
            "/api/suggestions/new-folders/accept", json={"path": "haus/stadtwerke"}, headers=TESTER,
        )
        self.assertEqual(accepted.json()["path"], "Haus/Stadtwerke")
        self.assertEqual(self.places(self.document_of(first)), [("Haus/Stadtwerke", "user")])
        self.assertEqual((self.root(), self.client.get("/api/suggestions/new-folders").json()), ([], []))
        cinema = self.upload_to(b"Kino", filename="Kino.txt")
        self.process(cinema, new_folder={"name": "Kino", "parent_path": None, "reason": "Tickets"})
        self.client.post("/api/suggestions/new-folders/dismiss", json={"path": "Kino"}, headers=TESTER)
        self.assertEqual(self.suggested(self.document_of(cinema)["id"]), [])
        self.script(new_folder={"name": "kino", "parent_path": None, "reason": "Tickets"})
        self.runner.run(UUID(cinema), "match_folders")
        with self.pool.connection() as connection:
            stored = connection.execute(
                "SELECT count(*) AS n FROM suggestions WHERE document_id = %s",
                (self.document_of(cinema)["id"],),
            ).fetchone()
        self.assertEqual(stored, {"n": 0})

    def test_inbox_documents_are_named_and_filed_or_left_in_the_root(self):
        self.folder("Telekom")
        upload_id = self.upload_to(b"Rechnung", inbox=True, filename="scan.txt")
        for step in (
            "identify_and_validate", "hash_and_store_original", "extract_technical_data",
            "extract_content", "extract_facts", "register_document",
        ):
            self.runner.run(UUID(upload_id), step)
        inbox = self.client.get("/api/documents?inbox=true").json()["items"]
        self.assertEqual([item["name"] for item in inbox], ["2024-12-03 Telekom Rechnung 4711.txt"])
        self.assertEqual(self.root(), [])
        self.rematch(upload_id, "Telekom")
        document = self.document_of(upload_id)
        self.assertEqual((document["inbox"], self.places(document)), (False, [("Telekom", "paperlark")]))
        _, unfiled = self.filed(b"Brief", inbox=True)
        self.assertEqual((unfiled["inbox"], self.places(unfiled)), (False, []))
        self.assertEqual(self.root(), ["2024-12-03 Telekom Rechnung 4711.txt"])

    def test_a_document_taken_out_of_the_inbox_goes_to_the_root(self):
        upload_id = self.upload_to(b"Rechnung", inbox=True, filename="scan.txt")
        for step in (
            "identify_and_validate", "hash_and_store_original", "extract_technical_data",
            "extract_content", "extract_facts", "register_document",
        ):
            self.runner.run(UUID(upload_id), step)
        document = self.document_of(upload_id)
        self.assertTrue(document["inbox"])
        response = self.client.patch(
            f"/api/documents/{document['id']}", json={"inbox": False}, headers=TESTER,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual((response.json()["inbox"], self.places(response.json())), (False, []))
        self.assertEqual(self.root(), [document["filename"]])
        self.assertEqual(self.client.get("/api/documents?inbox=true").json()["items"], [])
        # Back into the inbox: named anew, sorted anew.
        again = self.client.patch(f"/api/documents/{document['id']}", json={"inbox": True}, headers=TESTER)
        self.assertEqual((again.status_code, again.json()["inbox"]), (200, True))
        self.assertEqual(again.json()["filename"], "2024-12-03 Telekom Rechnung 4711.txt")

    def test_only_tags_of_several_documents_are_offered_for_reuse(self):
        for content, tags in [(b"eins", ["Telefon"]), (b"zwei", ["Telefon", "Einmalig"])]:
            self.process(self.upload_to(content), facts=facts_answer(tags=tags))
        self.process(self.upload_to(b"drei"))
        prompt = self.models.calls_for(DocumentFactsAnswer)[-1].prompt
        offered = prompt.split("## Frequent tags", 1)[1].split("##", 1)[0]
        # A tag used once may be a slip; offered for reuse, it would spread.
        self.assertIn('"Telefon"', offered)
        self.assertNotIn("Einmalig", offered)

    def test_inbox_names_start_with_the_document_date_else_the_upload_day(self):
        # A date the model writes into the name never counts: it is often invented.
        for document_date, proposed, detail in [
            ("2024-12-03", "Telekom Brief", "Brief"), (None, "2020-01-01 Telekom Notiz", "Notiz"),
        ]:
            with self.subTest(document_date=document_date):
                upload_id = self.upload_to(detail.encode(), inbox=True, filename="scan.txt")
                self.process(upload_id, facts=facts_answer(document_date=document_date, filename=proposed))
                day = document_date or self.store.get(UUID(upload_id))["created_at"].date().isoformat()
                self.assertEqual(self.document_of(upload_id)["filename"], f"{day} Telekom {detail}.txt")

    def test_the_chosen_library_is_final_and_photos_keep_their_names(self):
        # Whatever an image shows, it stays in the library it was uploaded to.
        receipt = self.upload_to(image("red"), library="photos", inbox=True, filename="IMG_3.png")
        self.process(receipt)
        photo = self.upload_to(image(), inbox=True, filename="IMG_1.png")
        self.process(photo, facts=facts_answer(filename="Wiese"), vision=MEADOW_PAGE)
        self.assertEqual(
            [(item["library"], item["filename"]) for item in map(self.document_of, (receipt, photo))],
            [("photos", "IMG_3.png"), ("documents", "2024-12-03 Wiese.png")],
        )

    def test_a_photo_is_in_one_photo_folder_or_in_the_root(self):
        holiday = self.folder("Urlaub", library="photos")
        alps = self.folder("Alpen", holiday)
        telekom = self.folder("Telekom")
        for library, folder in [("photos", "Telekom"), ("documents", "Urlaub")]:
            response = self.client.post(
                "/api/uploads", params={"filename": "a.png", "library": library, "folder": folder},
                content=image(), headers=TESTER,
            )
            self.assertEqual(response.status_code, 404, response.text)
        placed = self.upload_to(
            image(captured="2024:08:14 10:00:00", format="JPEG"), library="photos", folder="urlaub",
            filename="IMG_1.jpg",
        )
        self.process(placed)
        # The facts model learns when a photo was taken from its own metadata.
        self.assertIn("Taken: 2024-08-14 10:00", self.models.calls_for(PhotoFactsAnswer)[-1].prompt)
        dated = self.upload_to(
            image("red", captured="2024:08:20 10:00:00", format="JPEG"), library="photos", inbox=True,
            filename="IMG_2.jpg",
        )
        self.process(dated)
        photo, other = map(self.document_of, (placed, dated))
        self.assertEqual(
            [(item["filename"], self.places(item)) for item in (photo, other)],
            [("IMG_1.jpg", [("Urlaub", "user")]), ("IMG_2.jpg", [("2024/2024-08", "paperlark")])],
        )
        listed = self.client.get("/api/folders?library=photos").json()
        self.assertEqual(
            [item["path"] for item in listed], ["2024", "2024/2024-08", "Urlaub", "Urlaub/Alpen"],
        )
        url = f"/api/documents/{photo['id']}"
        moved = self.client.put(f"{url}/folders/{alps}", headers=TESTER).json()
        self.assertEqual((moved["taken_on"], self.places(moved)), ("2024-08-14", [("Urlaub/Alpen", "user")]))
        # Taken out of its folder and kept, it lies in the root, like a document.
        taken_out = self.client.delete(f"{url}/folders/{alps}?keep=true", headers=TESTER)
        self.assertEqual(taken_out.status_code, 200, taken_out.text)
        self.assertEqual(self.places(self.client.get(url).json()), [])
        # An empty date folder is a folder like any other.
        july = self.folder("2024-07", next(item["id"] for item in listed if item["path"] == "2024"))
        redated = self.client.put(f"{url}/folders/{july}", headers=TESTER).json()
        self.assertEqual((redated["taken_on"], self.places(redated)), ("2024-07-14", [("2024/2024-07", "user")]))
        self.client.put(f"{url}/folders/{alps}", headers=TESTER)
        deleted = self.client.delete(f"/api/folders/{holiday}", headers=TESTER).json()
        self.assertEqual(deleted["trashed_documents"], 1)
        # Restored after its folder was deleted, it lies in the root.
        restored = self.client.post(f"{url}/restore", headers=TESTER).json()
        self.assertEqual(self.places(restored), [])
        # A document folder moves the photo to the documents.
        filed = self.client.put(f"{url}/folders/{telekom}", headers=TESTER).json()
        self.assertEqual((filed["library"], self.places(filed)), ("documents", [("Telekom", "user")]))

    def moves(self):
        with self.pool.connection() as connection:
            return [
                (str(row["id"]), str(row["document_id"]), row["library"]) for row in connection.execute(
                    "SELECT id, document_id, library FROM uploads WHERE origin = 'move' ORDER BY created_at",
                ).fetchall()
            ]

    def test_a_moved_file_runs_the_pipeline_of_its_new_library(self):
        telekom = self.folder("Telekom")
        receipts = []
        for color in ("red", "green"):
            upload_id = self.upload_to(image(color), library="photos", inbox=True, filename=f"IMG_{color}.png")
            self.process(upload_id, folders=["Telekom"])
            receipts.append(self.document_of(upload_id))
        # Photos are never matched; they lie in their date folders.
        self.assertEqual(self.models.calls_for(MatchAnswer), [])
        self.assertEqual(
            [self.places(item) for item in receipts],
            [[(f"{item['taken_on'][:4]}/{item['taken_on'][:7]}", "paperlark")] for item in receipts],
        )
        # Moved at once, keeping the name; the analysis follows.
        moved = self.client.put(
            f"/api/documents/{receipts[0]['id']}/folders/{telekom}", headers=TESTER,
        ).json()
        self.assertEqual(
            (moved["library"], moved["taken_on"], moved["filename"], self.places(moved), moved["analyzed"]),
            ("documents", None, "IMG_red.png", [("Telekom", "user")], False),
        )
        loose = self.client.patch(
            f"/api/documents/{receipts[1]['id']}", json={"library": "documents"}, headers=TESTER,
        ).json()
        self.assertEqual((loose["library"], self.places(loose)), ("documents", []))
        self.assertEqual(self.root(), ["IMG_green.png"])
        # Unanalyzed documents wait for their run instead of being matched by the library job.
        result, calls = self.run_library_job(folders=["Telekom"])
        self.assertEqual((result["stale"], calls), (0, 0))
        runs = self.moves()
        self.assertEqual(
            [(document, library) for _, document, library in runs],
            [(receipts[0]["id"], "documents"), (receipts[1]["id"], "documents")],
        )
        self.models.reset()
        for run_id, _, _ in runs:
            self.process(run_id, vision=RECEIPT, folders=["Telekom"])
        status = self.client.get(f"/api/uploads/{runs[0][0]}").json()
        self.assertEqual((status["origin"], status["state"]), ("move", "filed"))
        self.assertEqual([step["step"] for step in status["steps"]], [
            "extract_content", "extract_facts", "register_document", "match_folders",
            "create_embeddings",
        ])
        self.assertEqual(len(self.models.calls_for(PageReading)), 2)
        self.assertEqual(self.models.calls_for(PhotoFactsAnswer), [])
        moved, loose = (self.client.get(f"/api/documents/{item['id']}").json() for item in receipts)
        self.assertEqual(
            [(item["analyzed"], item["filename"], self.places(item)) for item in (moved, loose)],
            [(True, "IMG_red.png", [("Telekom", "user")]), (True, "IMG_green.png", [])],
        )
        # Only the inbox is sorted: the one in the root gets the folder as a suggestion.
        self.assertEqual(self.suggested(loose["id"]), [("Telekom", False)])
        self.assertEqual(moved["content"]["partner_name"], "Telekom")
        # Back to the photos: only images, into their date folder, analyzed as photos.
        _, letter = self.filed(b"Brief", filename="Brief.txt")
        refused = self.client.patch(
            f"/api/documents/{letter['id']}", json={"library": "photos"}, headers=TESTER,
        )
        self.assertEqual(refused.status_code, 422, refused.text)
        back = self.client.patch(
            f"/api/documents/{moved['id']}", json={"library": "photos"}, headers=TESTER,
        ).json()
        self.assertEqual(
            (back["library"], back["analyzed"], self.places(back)),
            ("photos", False, [(f"{back['taken_on'][:4]}/{back['taken_on'][:7]}", "user")]),
        )
        run_id, _, library = self.moves()[-1]
        self.assertEqual(library, "photos")
        self.process(run_id)
        self.assertTrue(self.client.get(f"/api/documents/{moved['id']}").json()["analyzed"])
        self.assertEqual(len(self.models.calls_for(PhotoFactsAnswer)), 1)

    def test_photos_are_dated_by_metadata_then_by_the_client(self):
        dated = self.upload_to(
            image("red", text={"Creation Time": "2020-01-01T00:30:00+02:00"}), library="photos",
            filename="a.png", modified_at="2021-05-06T10:00:00",
        )
        self.process(dated)
        # Local times keep their day; shifting them to UTC would change the month.
        modified = self.upload_to(
            image("blue"), library="photos", filename="b.png",
            modified_at="2021-06-01T00:30:00+02:00",
        )
        self.process(modified)
        self.assertEqual(
            (self.document_of(dated)["taken_on"], self.document_of(modified)["taken_on"]),
            ("2020-01-01", "2021-06-01"),
        )

    def test_the_inbox_goes_into_one_folder_the_deepest_of_the_best_branch(self):
        auto = self.folder("Auto")
        self.folder("Versicherung", auto)
        tax = self.folder("Steuer 2024")
        upload_id, document = self.filed(
            b"Rechnung", folders=["Auto", "Auto/Versicherung", "Steuer 2024", "Unbekannt"], inbox=True,
        )
        self.assertEqual(self.places(document), [("Auto/Versicherung", "paperlark")])
        self.assertIsNotNone(document["reason"])
        # Moved by the user, it stays; Paperlark never moves what is not in the inbox.
        moved = self.client.put(f"/api/documents/{document['id']}/folders/{tax}", headers=TESTER).json()
        self.rematch(upload_id, "Auto")
        self.assertEqual(self.places(self.document_of(upload_id)), [("Steuer 2024", "user")])
        self.assertEqual(self.places(moved), [("Steuer 2024", "user")])
        # Outside the inbox a fitting folder is only suggested.
        _, loose = self.filed(b"Notiz", folders=["Auto"], filename="Notiz.txt")
        self.assertEqual((self.places(loose), self.suggested(loose["id"])), ([], [("Auto", False)]))

    def test_a_folder_the_user_moved_it_out_of_is_never_chosen_again(self):
        auto = self.folder("Auto")
        insurance = self.folder("Versicherung", auto)
        upload_id, document = self.filed(b"Police", folders=["Auto/Versicherung"], inbox=True)
        self.assertEqual(self.places(document), [("Auto/Versicherung", "paperlark")])
        taken_out = self.client.delete(
            f"/api/documents/{document['id']}/folders/{insurance}", headers=TESTER,
        ).json()
        self.assertEqual((taken_out["deleted_at"], self.places(taken_out)), (None, []))
        # Through the inbox again: the rejected subfolder does not hide its parent.
        self.client.patch(f"/api/documents/{document['id']}", json={"inbox": True}, headers=TESTER)
        self.rematch(upload_id, "Auto", "Auto/Versicherung")
        self.assertEqual(self.places(self.document_of(upload_id)), [("Auto", "paperlark")])
        # Put back by the user, it is forgotten; moved out of Auto meanwhile, that is remembered.
        self.client.put(f"/api/documents/{document['id']}/folders/{insurance}", headers=TESTER)
        with self.pool.connection() as connection:
            rejected = connection.execute(
                "SELECT folder_id FROM rejections WHERE document_id = %s", (document["id"],),
            ).fetchall()
        self.assertEqual([str(row["folder_id"]) for row in rejected], [auto])

    def test_move_rename_trash_restore_and_folder_deletion(self):
        auto = self.folder("Auto")
        home = self.folder("Haus")
        _, taken = self.filed(b"Alt", folder="Haus", filename="Neu.txt")
        upload_id, document = self.filed(b"Rechnung", folder="Auto", filename="Alt.txt")
        url = f"/api/documents/{document['id']}"
        moved = self.client.put(f"{url}/folders/{home}", headers=TESTER).json()
        self.assertEqual((moved["filename"], self.places(moved)), ("Alt.txt", [("Haus", "user")]))
        # A name taken in its place gets " (2)".
        renamed = self.client.patch(url, json={"filename": "Neu.txt"}, headers=TESTER).json()
        self.assertEqual(renamed["filename"], "Neu (2).txt")
        # Moved and renamed in one call, where the name is free.
        both = self.client.patch(url, json={"folder_id": auto, "filename": "Neu.txt"}, headers=TESTER).json()
        self.assertEqual((both["filename"], self.places(both)), ("Neu.txt", [("Auto", "user")]))
        deleted = self.client.delete(url, headers=TESTER).json()
        self.assertIsNotNone(deleted["deleted_at"])
        trash = self.client.get("/api/documents?trash=true").json()["items"]
        self.assertEqual([item["id"] for item in trash], [document["id"]])
        # A new file may take the name while the old one is in the trash.
        self.filed(b"Neu", folder="Auto", filename="Neu.txt")
        restored = self.client.post(f"{url}/restore", headers=TESTER).json()
        self.assertEqual(
            (restored["deleted_at"], restored["filename"], self.places(restored)),
            (None, "Neu (2).txt", [("Auto", "user")]),
        )
        # Taken out of its folder, a document lies in the root, never in the trash.
        kept = self.client.delete(f"/api/documents/{taken['id']}/folders/{home}", headers=TESTER).json()
        self.assertEqual((kept["deleted_at"], self.root()), (None, ["Neu.txt"]))
        rooted = self.client.patch(url, json={"folder_id": None}, headers=TESTER).json()
        self.assertEqual((rooted["filename"], self.places(rooted)), ("Neu (2).txt", []))
        self.client.put(f"{url}/folders/{auto}", headers=TESTER)
        # Deleting a folder trashes the documents in it: they were only there.
        with patch("paperlark.api.folders.CONFIRM_ABOVE", 0):
            refused = self.client.delete(f"/api/folders/{auto}", headers=TESTER)
            self.assertEqual(refused.status_code, 409)
            self.assertEqual(
                (refused.json()["code"], refused.json()["params"]), ("confirm_trash", {"documents": 2}),
            )
            gone = self.client.delete(f"/api/folders/{auto}?confirm=true", headers=TESTER).json()
        self.assertEqual(gone["trashed_documents"], 2)
        self.assertEqual(len(self.client.get("/api/documents?trash=true").json()["items"]), 2)
        self.assertIsNotNone(self.document_of(upload_id)["deleted_at"])

    def test_folders_reject_duplicates_and_cycles_and_redefine_on_change(self):
        auto = self.folder("Auto")
        child = self.folder("Versicherung", auto)
        duplicate = self.client.post("/api/folders", json={"name": "auto"}, headers=TESTER)
        self.assertEqual((duplicate.status_code, duplicate.json()["code"]), (409, "folder_name_taken"))
        self.assertEqual(duplicate.json()["detail"], "A folder with this name already exists here")
        cycle = self.client.patch(f"/api/folders/{auto}", json={"parent_id": child}, headers=TESTER)
        self.assertEqual((cycle.status_code, cycle.json()["code"]), (409, "folder_into_itself"))
        invalid = self.client.post("/api/folders", json={"name": "a/b"}, headers=TESTER)
        self.assertEqual((invalid.status_code, invalid.json()["code"]), (422, "invalid_folder_name"))
        renamed = self.client.patch(f"/api/folders/{auto}", json={"name": "Fahrzeuge"}, headers=TESTER)
        self.assertEqual(renamed.json()["path"], "Fahrzeuge")
        paths = {item["id"]: item["path"] for item in self.client.get("/api/folders").json()}
        self.assertEqual(paths[child], "Fahrzeuge/Versicherung")
        with self.pool.connection() as connection:
            jobs = {row["id"] for row in connection.execute("SELECT id FROM jobs").fetchall()}
        self.assertEqual(jobs, {match_library_job_id(self.tenant_id)})
        moved = self.client.patch(f"/api/folders/{child}", json={"parent_id": None}, headers=TESTER)
        self.assertEqual(moved.json()["path"], "Versicherung")

    def test_photos_without_a_folder_stay_in_the_root(self):
        # Uploaded neither into a folder nor through the inbox, e.g. dropped into the root of
        # the desktop app's photos folder: the photo stays there, like a document would.
        names = []
        for color in ("red", "blue"):
            upload_id = self.upload_to(
                image(color, captured="2024:08:14 10:00:00", format="JPEG"), library="photos",
                filename="IMG_1.jpg",
            )
            self.process(upload_id)
            photo = self.document_of(upload_id)
            self.assertEqual(self.places(photo), [])
            names.append(photo["filename"])
        # Names are unique in the photos' root too, apart from the documents' root.
        self.assertEqual(names, ["IMG_1.jpg", "IMG_1 (2).jpg"])
        self.filed(b"Brief", filename="IMG_1.jpg")
        self.assertEqual(
            [item["name"] for item in self.client.get("/api/media").json()["items"]],
            ["IMG_1 (2).jpg", "IMG_1.jpg"],
        )
        with self.pool.connection() as connection:
            folders = connection.execute("SELECT count(*) AS n FROM folders WHERE library = 'photos'").fetchone()
        self.assertEqual(folders["n"], 0, "no date folder was created")

    def test_media_library_pages_photos_by_day(self):
        days = {}
        for name, captured in [
            ("a.jpg", "2024:06:01 12:00:00"), ("b.jpg", "2023:01:01 08:00:00"),
            ("c.jpg", "2024:06:01 13:00:00"),
        ]:
            upload_id = self.upload_to(image(captured=captured, format="JPEG"), library="photos", filename=name)
            self.process(upload_id)
            days[name] = self.document_of(upload_id)["taken_on"]
        self.assertEqual(days, {"a.jpg": "2024-06-01", "b.jpg": "2023-01-01", "c.jpg": "2024-06-01"})
        first = self.client.get("/api/media?limit=2").json()
        rest = self.client.get(f"/api/media?limit=2&after={first['next']}").json()
        self.assertEqual(
            [item["name"] for item in first["items"] + rest["items"]], ["c.jpg", "a.jpg", "b.jpg"],
        )
        self.assertIsNone(rest["next"])
        self.assertEqual(self.client.get("/api/media/months").json(), [
            {"month": "2024-06", "count": 2}, {"month": "2023-01", "count": 1},
        ])

    def test_media_library_lists_a_folder_with_its_subfolders_and_its_own_trash(self):
        holiday = self.folder("Urlaub", library="photos")
        self.folder("Strand", holiday)
        ids = {}
        for name, captured, folder in [
            ("a.jpg", "2024:06:01 12:00:00", None), ("b.jpg", "2024:03:01 12:00:00", "Urlaub/Strand"),
            ("c.jpg", "2024:05:01 12:00:00", "Urlaub"), ("d.jpg", "2023:01:01 12:00:00", None),
        ]:
            upload_id = self.upload_to(
                image(captured=captured, format="JPEG"), library="photos", folder=folder, filename=name,
                inbox=folder is None,
            )
            self.process(upload_id)
            ids[name] = self.document_of(upload_id)["id"]
        paths = {item["path"]: item["id"] for item in self.client.get("/api/folders?library=photos").json()}
        listed = self.client.get(f"/api/media?folder_id={holiday}").json()
        self.assertEqual([item["name"] for item in listed["items"]], ["c.jpg", "b.jpg"])
        year = self.client.get(f"/api/media?folder_id={paths['2024']}").json()
        self.assertEqual([item["name"] for item in year["items"]], ["a.jpg"])
        _, document = self.filed(b"Brief", filename="Brief.txt")
        self.client.delete(f"/api/documents/{ids['d.jpg']}", headers=TESTER)
        self.client.delete(f"/api/documents/{document['id']}", headers=TESTER)
        trash = self.client.get("/api/documents?trash=true&library=photos").json()["items"]
        self.assertEqual([item["id"] for item in trash], [ids["d.jpg"]])
        self.assertEqual(len(self.client.get("/api/documents?trash=true").json()["items"]), 2)

    def test_listings_page_with_a_cursor(self):
        auto = self.folder("Auto")
        for name in ["c.txt", "A.txt", "b.txt"]:
            self.filed(name.encode(), folder="Auto", filename=name)
        first = self.client.get(f"/api/folders/{auto}/documents?limit=2").json()
        rest = self.client.get(f"/api/folders/{auto}/documents?limit=2&after={first['next']}").json()
        self.assertEqual(
            ([item["name"] for item in first["items"]], [item["name"] for item in rest["items"]], rest["next"]),
            (["A.txt", "b.txt"], ["c.txt"], None),
        )
        self.assertNotIn("position", first["items"][0])
        exact = self.client.get(f"/api/folders/{auto}/documents?limit=3").json()
        self.assertIsNone(exact["next"])
        for cursor in ["nonsense", first["next"] + "x", "WyJ4Il0"]:
            response = self.client.get(f"/api/documents?trash=true&after={cursor}")
            self.assertEqual((response.status_code, response.json()["code"]), (422, "invalid_cursor"), cursor)

    def test_moving_a_photo_to_another_month_corrects_its_date(self):
        photos = []
        for color, captured in [("red", "2024:03:31 12:00:00"), ("blue", "2024:02:10 12:00:00")]:
            upload_id = self.upload_to(
                image(color, captured=captured, format="JPEG"), library="photos", inbox=True, filename="a.jpg",
            )
            self.process(upload_id)
            photos.append(self.document_of(upload_id))
        self.assertEqual(
            [self.places(photo) for photo in photos],
            [[("2024/2024-03", "paperlark")], [("2024/2024-02", "paperlark")]],
        )
        february = photos[1]["folder"]["id"]
        moved = self.client.put(
            f"/api/documents/{photos[0]['id']}/folders/{february}", headers=TESTER,
        ).json()
        self.assertEqual(
            (moved["taken_on"], moved["folder"]["path"], moved["filename"]),
            ("2024-02-29", "2024/2024-02", "a (2).jpg"),
        )
        # A date folder named at upload sets the month as well.
        upload_id = self.upload_to(
            image("green", captured="2024:03:15 12:00:00", format="JPEG"), library="photos",
            folder="2024/2024-02", filename="b.jpg",
        )
        self.process(upload_id)
        self.assertEqual(self.document_of(upload_id)["taken_on"], "2024-02-15")

    def test_same_bytes_are_analyzed_per_upload_and_keep_their_own_date(self):
        first = self.upload_to(
            image(), library="photos", inbox=True, filename="a.png", modified_at="2021-05-06T10:00:00",
        )
        self.process(first)
        second = self.upload_to(
            image(), library="photos", inbox=True, filename="b.png", modified_at="2022-07-08T10:00:00",
        )
        self.process(second)
        self.assertEqual(len(self.models.calls_for(PhotoFactsAnswer)), 2)
        self.assertEqual(
            [(item["taken_on"], item["filename"]) for item in map(self.document_of, (first, second))],
            [("2021-05-06", "a.png"), ("2022-07-08", "b.png")],
        )
        with self.pool.connection() as connection:
            dates = connection.execute(
                "SELECT count(*) AS n FROM analysis_attributes WHERE key = 'document_date'",
            ).fetchone()
        # A photo has no document date, only the day it was taken.
        self.assertEqual(dates, {"n": 0})

    def test_the_matcher_does_not_request_its_own_rerun(self):
        self.folder("Versicherungen")
        _, document = self.filed(b"Police", filename="Police.txt")
        with self.pool.connection() as connection:
            connection.execute("DELETE FROM jobs")
            connection.execute(
                "UPDATE documents SET matched_definitions = NULL WHERE id = %s", (document["id"],),
            )
        result, calls = self.run_library_job(["Versicherungen"])
        self.assertEqual((result["matched"], calls), (1, 1))
        self.assertEqual(self.suggested(document["id"]), [("Versicherungen", False)])
        with self.pool.connection() as connection:
            self.assertEqual(connection.execute("SELECT count(*) AS n FROM jobs").fetchone(), {"n": 0})

    def test_the_library_job_yields_to_waiting_uploads(self):
        self.folder("Versicherungen")
        documents = [self.filed(content, filename=f"{index}.txt")[1]
                     for index, content in enumerate((b"Police 1", b"Police 2"))]
        with self.pool.connection() as connection:
            connection.execute("DELETE FROM jobs")
            connection.execute(
                "UPDATE documents SET matched_definitions = NULL WHERE id = ANY(%s)",
                ([UUID(item["id"]) for item in documents],),
            )
        queue = JobQueue(self.pool, lease_seconds=60)
        library = Job(match_library_job_id(self.tenant_id), MATCH_LIBRARY, {}, 1, 3, uuid4(), LIBRARY_PRIORITY)
        self.upload_to(b"Neu")
        self.script(folders=["Versicherungen"])
        self.models.reset()
        result = JobHandlers(self.runner, queue)(library, lambda _connection: True)
        # One document per run while an upload waits; the rest follows in the next run.
        self.assertEqual((result["matched"], result["yielded"]), (1, True))
        self.assertEqual(len(self.models.calls_for(matching.MatchAnswer)), 1)
        upload = queue.claim()
        assert upload is not None
        self.assertNotEqual(upload.id, match_library_job_id(self.tenant_id))
        with self.pool.connection() as connection:
            rerun = connection.execute(
                "SELECT status FROM jobs WHERE id = %s", (match_library_job_id(self.tenant_id),),
            ).fetchone()
        self.assertEqual(rerun, {"status": "queued"})
        result = JobHandlers(self.runner, queue)(library, lambda _connection: True)
        self.assertEqual((result["stale"], result["matched"], result["yielded"]), (1, 1, False))

    def test_snapshot_and_changes_describe_the_same_library(self):
        self.folder("Auto")
        _, document = self.filed(b"Rechnung", folder="Auto", filename="a.txt")
        snapshot = self.client.get("/api/snapshot").json()
        self.assertEqual([item["path"] for item in snapshot["folders"]], ["Auto"])
        self.assertEqual(
            [(item["filename"], item["folder_id"]) for item in snapshot["documents"]],
            [("a.txt", snapshot["folders"][0]["id"])],
        )
        self.client.patch(f"/api/documents/{document['id']}", json={"filename": "b.txt"}, headers=TESTER)
        changes = self.client.get(f"/api/changes?since={snapshot['change']}").json()
        self.assertEqual(
            [(item["kind"], item["document_id"]) for item in changes["changes"]],
            [("document.renamed", document["id"])],
        )
        self.assertEqual(self.client.get(f"/api/changes?since={changes['next']}").json()["changes"], [])

    def test_details_describe_what_the_changes_named(self):
        auto = self.folder("Auto")
        steuer = self.folder("Steuer")
        _, kept = self.filed(b"Rechnung", folder="Auto", filename="a.txt")
        _, gone = self.filed(b"Brief", filename="b.txt")
        start = self.client.get("/api/snapshot").json()["change"]
        self.client.put(f"/api/documents/{kept['id']}/folders/{steuer}", headers=TESTER)
        self.client.delete(f"/api/documents/{gone['id']}", headers=TESTER)
        self.client.delete(f"/api/folders/{auto}", headers=TESTER)
        named = self.client.get(f"/api/changes?since={start}").json()["changes"]
        body = {
            "document_ids": sorted({item["document_id"] for item in named if item["document_id"]}),
            "folder_ids": sorted({item["folder_id"] for item in named if item["folder_id"]}),
        }
        self.assertEqual(self.client.post("/api/sync/details", json=body).status_code, 422)
        details = self.client.post("/api/sync/details", json=body, headers=TESTER).json()
        documents = {item["id"]: item for item in details["documents"]}
        self.assertEqual(
            (documents[kept["id"]]["folder_id"], documents[kept["id"]]["filename"]), (steuer, "a.txt"),
        )
        self.assertEqual((documents[kept["id"]]["deleted"], documents[gone["id"]]["deleted"]), (False, True))
        # The deleted folder is not among them; the one still there is.
        self.assertEqual([item["path"] for item in details["folders"]], ["Steuer"])
        self.assertEqual(
            self.client.post("/api/sync/details", json={}, headers=TESTER).json(),
            {"documents": [], "folders": []},
        )

    def test_download_and_preview_by_document(self):
        _, document = self.filed(b"Rechnung", filename="a.txt")
        download = self.client.get(f"/api/documents/{document['id']}/download")
        self.assertEqual(download.content, b"Rechnung")
        self.assertIn("a.txt", download.headers["content-disposition"])
        preview = self.client.get(f"/api/documents/{document['id']}/preview")
        self.assertEqual((preview.status_code, preview.content), (200, b"Rechnung"))
        self.assertEqual(self.client.get(f"/api/documents/{uuid4()}/download").status_code, 404)
