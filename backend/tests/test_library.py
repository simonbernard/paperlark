import dataclasses
import io
from unittest.mock import patch
from uuid import UUID, uuid4

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from api_case import TESTER, ApiTestCase, facts_answer
from paperlark.jobs.handlers import JobHandlers
from paperlark.jobs.kinds import MATCH_LIBRARY, MATCH_LIBRARY_JOB_ID
from paperlark.jobs.queue import Job
from paperlark.library import knowledge, matching
from paperlark.pipeline.types import StepError
from paperlark.pipeline.vision import VisionResult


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


PHOTO = VisionResult(visible_text="", description="Green meadow", kind="photo")
RECEIPT = VisionResult(visible_text="Telekom Rechnung 12,50 EUR", description="A receipt", kind="document")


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
        return sorted(
            (item["path"], item["kind"]) for item in document["memberships"]
            if not item["trashed"]
        )

    def rematch(self, upload_id, *folders):
        with patch.object(self.models, "generate_json", side_effect=self.answers(folders=folders)):
            return self.runner.run(UUID(upload_id), "match_folders")

    def open(self):
        return self.client.get("/api/documents?open=true").json()

    def root(self):
        return [item["name"] for item in self.open() if item["library"] == "documents"]

    def run_library_job(self, folders=(), **answers):
        job = Job(MATCH_LIBRARY_JOB_ID, MATCH_LIBRARY, {}, 1, 3, uuid4())
        with patch.object(
            self.models, "generate_json", side_effect=self.answers(folders=folders, **answers),
        ) as model:
            result = JobHandlers(self.runner)(job, lambda _connection: True)
        return result, model.call_count

    def suggested(self, document_id):
        item = next(item for item in self.open() if item["id"] == document_id)
        return [(entry["path"], entry["new"]) for entry in item["suggestions"]]

    def test_uploads_go_to_their_folder_or_the_root_and_keep_their_name(self):
        _, placed = self.filed(b"Rechnung", folder="Auto/Versicherung", filename="Police.txt")
        self.assertEqual(placed["filename"], "Police.txt")
        self.assertEqual(self.places(placed), [("Auto/Versicherung", "manual")])
        paths = [item["path"] for item in self.client.get("/api/folders").json()]
        self.assertEqual(paths, ["Auto", "Auto/Versicherung"])
        _, loose = self.filed(b"Notiz", filename="Notiz.txt")
        self.assertEqual((self.places(loose), self.root()), ([], ["Notiz.txt"]))
        _, twin = self.filed(b"Notiz 2", filename="notiz.txt")
        self.assertEqual(twin["filename"], "notiz (2).txt")
        # A name taken in the root is free in a folder.
        _, foldered = self.filed(b"Notiz 3", folder="Auto", filename="Notiz.txt")
        self.assertEqual(foldered["filename"], "Notiz.txt")

    def test_updates_of_a_trashed_document_fail_permanently(self):
        _, document = self.filed(b"Alt", filename="Alt.txt")
        self.assertEqual(self.client.delete(f"/api/documents/{document['id']}", headers=TESTER).status_code, 200)
        response = self.client.post(
            "/api/uploads", params={"filename": "Alt.txt", "document_id": document["id"],
                                    "expected_revision": document["revision"]},
            content=b"Neu", headers=TESTER,
        )
        upload_id = response.json()["upload_id"]
        with self.assertRaises(StepError) as raised:
            self.process(upload_id)
        self.assertFalse(raised.exception.transient)
        self.assertEqual(self.store.get(UUID(upload_id))["state"], "failed")
        failed = self.runner.results(UUID(upload_id))["register_document"]
        self.assertEqual(failed["error_code"], "document_deleted")

    def test_answers_for_outdated_folders_or_content_are_dropped_and_matched_again(self):
        _, document = self.filed(b"Police", filename="Police.txt")
        with self.pool.connection() as connection:
            stale = matching.load_input(connection, UUID(document["id"]))
        self.folder("Versicherungen")
        with self.pool.connection() as connection, connection.transaction():
            self.assertTrue(matching.apply(connection, stale, matching.Choice())["outdated"])
        result, calls = self.run_library_job(["Versicherungen"])
        self.assertEqual((result["matched"], calls), (1, 1))
        moved = self.client.get(f"/api/documents/{document['id']}").json()
        self.assertEqual(self.places(moved), [("Versicherungen", "automatic")])
        # Neither the answer for the old folders nor one for other content undoes it.
        with self.pool.connection() as connection, connection.transaction():
            current = matching.load_input(connection, UUID(document["id"]))
            for outdated in (stale, dataclasses.replace(current, content_id=uuid4())):
                self.assertTrue(matching.apply(connection, outdated, matching.Choice())["outdated"])
        moved = self.client.get(f"/api/documents/{document['id']}").json()
        self.assertEqual(self.places(moved), [("Versicherungen", "automatic")])

    def test_root_documents_move_into_a_new_matching_folder(self):
        _, document = self.filed(b"Rechnung", filename="Police.txt")
        self.assertEqual(self.root(), ["Police.txt"])
        self.folder("Versicherungen")
        with self.pool.connection() as connection:
            job = connection.execute(
                "SELECT kind, status FROM jobs WHERE id = %s", (MATCH_LIBRARY_JOB_ID,),
            ).fetchone()
        self.assertEqual(dict(job or {}), {"kind": MATCH_LIBRARY, "status": "queued"})
        result, _calls = self.run_library_job(["Versicherungen"])
        self.assertEqual((result["stale"], result["matched"]), (1, 1))
        self.assertEqual(self.root(), [])
        moved = self.client.get(f"/api/documents/{document['id']}").json()
        self.assertEqual(self.places(moved), [("Versicherungen", "automatic")])
        self.assertEqual(moved["memberships"][0]["reason"], "Fits Versicherungen")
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
        # A clear match files the document; a possible one in its branch is no suggestion.
        filed = self.upload_to(b"Police 2", filename="Police 2.txt")
        self.process(filed, folders=["Steuer"], possible=["Steuer", "Haus"])
        self.assertEqual(self.places(self.document_of(filed)), [("Steuer", "automatic")])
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
        third = self.upload_to(b"Wasser", filename="Wasser.txt")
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
        self.assertEqual(self.places(self.document_of(first)), [("Haus/Stadtwerke", "manual")])
        self.assertEqual((self.root(), self.client.get("/api/suggestions/new-folders").json()), ([], []))
        cinema = self.upload_to(b"Kino", filename="Kino.txt")
        self.process(cinema, new_folder={"name": "Kino", "parent_path": None, "reason": "Tickets"})
        self.client.post("/api/suggestions/new-folders/dismiss", json={"path": "Kino"}, headers=TESTER)
        self.assertEqual(self.suggested(self.document_of(cinema)["id"]), [])
        with patch.object(self.models, "generate_json", side_effect=self.answers(
            new_folder={"name": "kino", "parent_path": None, "reason": "Tickets"},
        )):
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
        with patch.object(self.models, "generate_json", side_effect=self.answers()), \
                patch.object(self.models, "embed"):
            for step in (
                "identify_and_validate", "hash_and_store_original", "extract_technical_data",
                "extract_content", "extract_facts", "register_document",
            ):
                self.runner.run(UUID(upload_id), step)
        inbox = self.client.get("/api/documents?inbox=true").json()
        self.assertEqual([item["name"] for item in inbox], ["2024-12-03 Telekom Rechnung 4711.txt"])
        self.assertEqual(self.root(), [])
        self.rematch(upload_id, "Telekom")
        document = self.document_of(upload_id)
        self.assertEqual((document["inbox"], self.places(document)), (False, [("Telekom", "automatic")]))
        _, unfiled = self.filed(b"Brief", inbox=True)
        self.assertEqual((unfiled["inbox"], self.places(unfiled)), (False, []))
        self.assertEqual(self.root(), ["2024-12-03 Telekom Rechnung 4711.txt"])

    def test_inboxes_sort_by_content_in_both_directions(self):
        with patch("paperlark.pipeline.vision.transcribe", return_value=PHOTO):
            photo = self.upload_to(image(), inbox=True, filename="IMG_1.png")
            self.process(photo, facts=facts_answer(new_partner_name=None, filename="Wiese"), vision=PHOTO)
            kept = self.upload_to(image("blue"), folder="Fotos", filename="IMG_2.png")
            self.process(kept, vision=PHOTO)
        with patch("paperlark.pipeline.vision.transcribe", return_value=RECEIPT):
            receipt = self.upload_to(image("red"), library="photos", inbox=True, filename="IMG_3.png")
            self.process(receipt, vision=RECEIPT)
        moved = self.document_of(photo)
        day = self.store.get(UUID(photo))["created_at"].date()
        self.assertEqual((moved["library"], moved["filename"]), ("photos", f"{day} Wiese.png"))
        self.assertEqual(self.document_of(kept)["library"], "documents")
        self.assertEqual(
            (self.document_of(receipt)["library"], self.document_of(receipt)["filename"]),
            ("documents", "2024-12-03 Telekom Rechnung 4711.png"),
        )
        text = self.upload_to(b"Brief", library="photos", inbox=True)
        self.process(text)
        self.assertEqual(self.document_of(text)["library"], "documents")
        stays = self.upload_to(b"Notiz", library="photos", filename="Notiz.txt")
        self.process(stays)
        self.assertEqual(self.document_of(stays)["library"], "photos")

    def test_document_images_in_the_media_library_are_only_suggested(self):
        telekom = self.folder("Telekom")
        with patch("paperlark.pipeline.vision.transcribe", return_value=RECEIPT):
            receipts = []
            for color in ("red", "green"):
                upload_id = self.upload_to(image(color), library="photos", filename=f"IMG_{color}.png")
                self.process(upload_id, folders=["Telekom"], vision=RECEIPT)
                receipts.append(self.document_of(upload_id))
        self.assertEqual([item["library"] for item in receipts], ["photos", "photos"])
        self.assertEqual(self.places(receipts[0]), [])
        self.assertEqual(self.suggested(receipts[0]["id"]), [("Telekom", False)])
        moved = self.client.put(
            f"/api/documents/{receipts[0]['id']}/folders/{telekom}", headers=TESTER,
        ).json()
        self.assertEqual(
            (moved["library"], moved["taken_on"], moved["filename"], self.places(moved)),
            ("documents", None, "2024-12-03 Telekom Rechnung 4711.png", [("Telekom", "manual")]),
        )
        kept = self.client.post(f"/api/documents/{receipts[1]['id']}/keep", headers=TESTER).json()
        self.assertEqual((kept["library"], kept["library_confirmed"]), ("photos", True))
        self.assertEqual(self.open(), [])
        with self.pool.connection() as connection:
            stale = knowledge.stale(connection, knowledge.load(connection))
            moves = connection.execute(
                "SELECT count(*) AS n FROM changes WHERE kind = 'document.moved'",
            ).fetchone()
        # The moved document is matched again as a document; the kept photo never.
        self.assertEqual((stale, moves), ([UUID(moved["id"])], {"n": 1}))

    def test_photos_are_dated_by_metadata_then_by_the_client(self):
        with patch("paperlark.pipeline.vision.transcribe", return_value=PHOTO):
            dated = self.upload_to(
                image("red", text={"Creation Time": "2020-01-01T00:30:00+02:00"}), library="photos",
                filename="a.png", modified_at="2021-05-06T10:00:00",
            )
            self.process(dated, vision=PHOTO)
            # Local times keep their day; shifting them to UTC would change the month.
            modified = self.upload_to(
                image("blue"), library="photos", filename="b.png",
                modified_at="2021-06-01T00:30:00+02:00",
            )
            self.process(modified, vision=PHOTO)
        self.assertEqual(
            (self.document_of(dated)["taken_on"], self.document_of(modified)["taken_on"]),
            ("2020-01-01", "2021-06-01"),
        )

    def test_matching_keeps_the_deepest_choice_and_respects_the_user(self):
        auto = self.folder("Auto")
        self.folder("Versicherung", auto)
        tax = self.folder("Steuer 2024")
        upload_id, document = self.filed(
            b"Rechnung", folders=["Auto", "Auto/Versicherung", "Steuer 2024", "Unbekannt"],
        )
        self.assertEqual(self.places(document), [
            ("Auto/Versicherung", "automatic"), ("Steuer 2024", "automatic"),
        ])
        removed = self.client.delete(
            f"/api/documents/{document['id']}/folders/{tax}", headers=TESTER,
        ).json()
        self.assertEqual(self.places(removed), [
            ("Auto/Versicherung", "automatic"), ("Steuer 2024", "rejected"),
        ])
        # A rejected folder is never chosen again; folders no longer chosen are left.
        self.rematch(upload_id, "Steuer 2024")
        self.assertEqual(self.places(self.document_of(upload_id)), [("Steuer 2024", "rejected")])
        self.assertEqual(self.root(), ["t.txt"])
        self.client.put(f"/api/documents/{document['id']}/folders/{auto}", headers=TESTER)
        self.rematch(upload_id, "Auto")
        self.assertEqual(self.places(self.document_of(upload_id)), [
            ("Auto", "manual"), ("Steuer 2024", "rejected"),
        ])
        self.rematch(upload_id, "Auto/Versicherung")
        self.assertEqual(self.places(self.document_of(upload_id)), [
            ("Auto", "manual"), ("Auto/Versicherung", "automatic"), ("Steuer 2024", "rejected"),
        ])

    def test_a_rejected_subfolder_does_not_hide_its_parent(self):
        auto = self.folder("Auto")
        insurance = self.folder("Versicherung", auto)
        upload_id, document = self.filed(b"Police", folders=["Auto", "Auto/Versicherung"])
        self.client.delete(
            f"/api/documents/{document['id']}/folders/{insurance}?keep=true", headers=TESTER,
        )
        self.rematch(upload_id, "Auto", "Auto/Versicherung")
        self.assertEqual(self.places(self.document_of(upload_id)), [
            ("Auto", "automatic"), ("Auto/Versicherung", "rejected"),
        ])

    def test_rename_trash_restore_and_folder_deletion(self):
        auto = self.folder("Auto")
        home = self.folder("Haus")
        _, taken = self.filed(b"Alt", folder="Haus", filename="Neu.txt")
        upload_id, document = self.filed(b"Rechnung", folder="Auto", filename="Alt.txt")
        self.client.put(f"/api/documents/{document['id']}/folders/{home}", headers=TESTER)
        renamed = self.client.patch(
            f"/api/documents/{document['id']}", json={"filename": "Neu.txt"}, headers=TESTER,
        ).json()
        names = {item["path"]: item["filename"] for item in renamed["memberships"]}
        self.assertEqual((renamed["filename"], names), ("Neu.txt", {"Auto": "Neu.txt", "Haus": "Neu (2).txt"}))
        self.client.delete(f"/api/documents/{document['id']}/folders/{home}", headers=TESTER)
        last = self.client.delete(f"/api/documents/{document['id']}/folders/{auto}", headers=TESTER).json()
        self.assertIsNotNone(last["deleted_at"])
        trash = self.client.get("/api/documents?trash=true").json()
        self.assertEqual([item["id"] for item in trash], [document["id"]])
        # A new file may take the name while the old one is in the trash.
        self.filed(b"Neu", folder="Auto", filename="Neu.txt")
        restored = self.client.post(f"/api/documents/{document['id']}/restore", headers=TESTER).json()
        self.assertIsNone(restored["deleted_at"])
        self.assertEqual(
            {item["path"]: item["filename"] for item in restored["memberships"] if item["kind"] == "manual"},
            {"Auto": "Neu (2).txt"},
        )
        kept = self.client.delete(
            f"/api/documents/{taken['id']}/folders/{home}?keep=true", headers=TESTER,
        ).json()
        self.assertEqual((kept["deleted_at"], self.root()), (None, ["Neu.txt"]))
        with patch("paperlark.api.folders.CONFIRM_ABOVE", 0):
            refused = self.client.delete(f"/api/folders/{auto}", headers=TESTER)
            self.assertEqual(refused.status_code, 409)
            deleted = self.client.delete(f"/api/folders/{auto}?confirm=true", headers=TESTER).json()
        self.assertEqual(deleted["trashed_documents"], 2)
        self.assertEqual(len(self.client.get("/api/documents?trash=true").json()), 2)
        self.assertIsNotNone(self.document_of(upload_id)["deleted_at"])

    def test_folders_reject_duplicates_and_cycles_and_redefine_on_change(self):
        auto = self.folder("Auto")
        child = self.folder("Versicherung", auto)
        duplicate = self.client.post("/api/folders", json={"name": "auto"}, headers=TESTER)
        self.assertEqual(duplicate.status_code, 409)
        cycle = self.client.patch(f"/api/folders/{auto}", json={"parent_id": child}, headers=TESTER)
        self.assertEqual(cycle.status_code, 409)
        self.assertEqual(
            self.client.post("/api/folders", json={"name": "a/b"}, headers=TESTER).status_code, 422,
        )
        renamed = self.client.patch(f"/api/folders/{auto}", json={"name": "Fahrzeuge"}, headers=TESTER)
        self.assertEqual(renamed.json()["path"], "Fahrzeuge")
        paths = {item["id"]: item["path"] for item in self.client.get("/api/folders").json()}
        self.assertEqual(paths[child], "Fahrzeuge/Versicherung")
        with self.pool.connection() as connection:
            jobs = {row["id"] for row in connection.execute("SELECT id FROM jobs").fetchall()}
        self.assertEqual(jobs, {MATCH_LIBRARY_JOB_ID})
        moved = self.client.patch(f"/api/folders/{child}", json={"parent_id": None}, headers=TESTER)
        self.assertEqual(moved.json()["path"], "Versicherung")

    def test_media_library_pages_photos_by_day(self):
        days = {}
        with patch("paperlark.pipeline.vision.transcribe", return_value=PHOTO):
            for name, captured in [
                ("a.jpg", "2024:06:01 12:00:00"), ("b.jpg", "2023:01:01 08:00:00"),
                ("c.jpg", "2024:06:01 13:00:00"),
            ]:
                upload_id = self.upload_to(image(captured=captured, format="JPEG"), library="photos", filename=name)
                self.process(upload_id, facts=facts_answer(new_partner_name=None), vision=PHOTO)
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

    def test_moving_a_photo_to_another_month_corrects_its_date(self):
        photos = []
        with patch("paperlark.pipeline.vision.transcribe", return_value=PHOTO):
            for color, captured in [("red", "2024:03:31 12:00:00"), ("blue", "2024:02:10 12:00:00")]:
                upload_id = self.upload_to(
                    image(color, captured=captured, format="JPEG"), library="photos", filename="a.jpg",
                )
                self.process(upload_id, facts=facts_answer(new_partner_name=None), vision=PHOTO)
                photos.append(self.document_of(upload_id))
        self.assertEqual([photo["path"] for photo in photos], ["2024/2024-03", "2024/2024-02"])
        moved = self.client.patch(
            f"/api/documents/{photos[0]['id']}", json={"path": "2024/2024-02"}, headers=TESTER,
        ).json()
        self.assertEqual(
            (moved["taken_on"], moved["path"], moved["filename"]),
            ("2024-02-29", "2024/2024-02", "a (2).jpg"),
        )
        snapshot = {item["id"]: item["path"] for item in self.client.get("/api/snapshot").json()["documents"]}
        self.assertEqual(snapshot[photos[0]["id"]], "2024/2024-02")
        _, document = self.filed(b"Rechnung", filename="r.txt")
        for target, body in [(photos[0]["id"], {"path": "2024/2023-02"}), (document["id"], {"path": "2024/2024-02"})]:
            response = self.client.patch(f"/api/documents/{target}", json=body, headers=TESTER)
            self.assertEqual(response.status_code, 422, response.text)

    def test_snapshot_and_changes_describe_the_same_library(self):
        _, document = self.filed(b"Rechnung", folder="Auto", filename="a.txt")
        snapshot = self.client.get("/api/snapshot").json()
        self.assertEqual([item["path"] for item in snapshot["folders"]], ["Auto"])
        self.assertEqual(
            [(item["filename"], item["memberships"][0]["filename"]) for item in snapshot["documents"]],
            [("a.txt", "a.txt")],
        )
        self.client.patch(f"/api/documents/{document['id']}", json={"filename": "b.txt"}, headers=TESTER)
        changes = self.client.get(f"/api/changes?since={snapshot['change']}").json()
        self.assertEqual(
            [(item["kind"], item["document_id"]) for item in changes["changes"]],
            [("document.renamed", document["id"])],
        )
        self.assertEqual(self.client.get(f"/api/changes?since={changes['next']}").json()["changes"], [])

    def test_download_and_preview_by_document(self):
        _, document = self.filed(b"Rechnung", filename="a.txt")
        download = self.client.get(f"/api/documents/{document['id']}/download")
        self.assertEqual(download.content, b"Rechnung")
        self.assertIn("a.txt", download.headers["content-disposition"])
        preview = self.client.get(f"/api/documents/{document['id']}/preview")
        self.assertEqual((preview.status_code, preview.content), (200, b"Rechnung"))
        self.assertEqual(self.client.get(f"/api/documents/{uuid4()}/download").status_code, 404)
