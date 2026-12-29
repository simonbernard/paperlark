import unittest
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from api_case import TESTER, ApiTestCase, facts_answer
from paperlark.library.folders import Folder
from paperlark.pipeline.runner import Runner
from paperlark.search import planner, rules
from paperlark.search.plan import DateRange, InFolder, NumberAttribute, Tag, TextAttribute
from paperlark.search.planner import Condition, PlanAnswer
from paperlark.search.vocabulary import Key, Vocabulary

CAR = Folder(uuid4(), "documents", None, "Auto", "Auto", None)
VOCABULARY = Vocabulary(
    language="de",
    keys={
        "partner": Key("partner", "text", "Partner", {"de": "Partner", "en": "Partner"}),
        "gross_amount": Key("gross_amount", "number", "Amount", {"de": "Bruttobetrag", "en": "Gross amount"}),
        "due_date": Key("due_date", "date", "Due", {"de": "Fällig am", "en": "Due date"}),
    },
    folders=(CAR, Folder(uuid4(), "documents", CAR.id, "Versicherung", "Auto/Versicherung", None)),
)


class RuleTests(unittest.TestCase):
    def test_phrases_and_identifiers(self):
        parsed = rules.parse('"Vertrag 7" A-17 strom „Kfz Police“ März')
        self.assertEqual(parsed.exact, ["Vertrag 7", "Kfz Police", "A-17"])
        self.assertEqual(parsed.words, "strom März")
        self.assertEqual(parsed.natural, "A-17 strom März")
        self.assertTrue(parsed.needs_model())
        self.assertFalse(rules.parse("Rechnung 4711").needs_model())

    def test_dates_are_left_to_the_model(self):
        for query in ("2024", "Rechnung 2024", "Rechnung 2024-03", "Beleg 15.03.2024", "Beleg 03/2024"):
            parsed = rules.parse(query)
            self.assertTrue(parsed.needs_model(), query)
            self.assertEqual(parsed.exact, [], query)

    def test_the_model_answer_is_checked_against_the_vocabulary(self):
        reading = planner.resolve(PlanAnswer(
            conditions=[
                Condition(field="Partner", value="Telekom"),
                Condition(field="date", min="2024", max="2024"),
                Condition(field="gross_amount", min=50, max=99.5),
                Condition(field="colour", value="red"),
                Condition(field="document_type", value="bill"),
                Condition(field="folder", value="Haus"),
                Condition(field="partner", value="Allianz"),
                Condition(field="folder", value="Auto/Versicherung"),
                Condition(field="tag", value="Handy"),
            ],
            suggestions=[
                Condition(field="tag", value="Telefon"),
                Condition(field="partner", value="Telekom"),
                Condition(field="colour", value="blue"),
            ],
            words="", meaning="Handyvertrag", sort="newest",
        ), VOCABULARY, "Telekom Handyvertrag 2024 über 50 €")
        self.assertEqual(reading.filters, [
            TextAttribute(key="partner", value="Telekom"),
            DateRange(min=date(2024, 1, 1), max=date(2024, 12, 31)),
            NumberAttribute(key="gross_amount", min=Decimal(50), max=Decimal("99.5")),
        ])
        self.assertEqual(reading.dropped, ["colour=red", "document_type=bill", "folder=Haus"])
        # Allianz and the folder are known, but the query does not name them, and a tag is never
        # applied even if the query names it: offered, not applied. Unknown suggestions and those
        # already applied are left out without notice.
        self.assertEqual(reading.suggested, [
            TextAttribute(key="partner", value="Allianz"),
            InFolder(folder_id=VOCABULARY.folders[1].id, path="Auto/Versicherung"),
            Tag(value="Handy"),
            Tag(value="Telefon"),
        ])

    def test_a_date_order_only_where_the_query_asks_for_it(self):
        def sort(query, answer="newest"):
            return planner.resolve(
                PlanAnswer(conditions=[], suggestions=[], words="", meaning="", sort=answer), VOCABULARY, query,
            ).sort

        self.assertEqual(sort("alle Rechnungen vom letzten Jahr"), "relevance")
        self.assertEqual(sort("Rechnungen 2026"), "relevance")
        self.assertEqual(sort("letzter Arztbrief"), "newest")
        self.assertEqual(sort("die neuesten Rechnungen"), "newest")
        self.assertEqual(sort("the first contract", "oldest"), "oldest")

    def test_short_names_count_as_whole_words(self):
        self.assertTrue(planner.grounded("BDO AG", "audit report von BDO"))
        self.assertTrue(planner.grounded("Deutsche Telekom AG", "telekom rechnung"))
        self.assertFalse(planner.grounded("BDO", "bdoxyz"))
        self.assertFalse(planner.grounded("KRAV MAGA INSTITUT", "Anmeldung Kampfsport"))

    def test_amounts_are_not_identifiers(self):
        parsed = rules.parse("Rechnung 4711 über 1000 Euro und 250€")
        self.assertEqual(parsed.exact, ["4711"])
        self.assertEqual(parsed.words, "Rechnung über 1000 Euro und 250€")


ALLIANZ = dict(
    document_type="contract", document_date="2023-05-01",
    attributes=[
        {"key": "partner", "value": "Allianz Versicherungs-AG"},
        {"key": "document_number", "value": "9001"},
        {"key": "gross_amount", "value": "480"},
    ],
    new_keys=[], tags=["Auto"], filename="Allianz Police",
)


class SearchTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.app.state.settings = self.app.state.settings.model_copy(update={"pipeline_upload_max_bytes": 10_000})
        self.runner = Runner(self.pool, self.app.state.settings, self.models)
        self.phone = self.add(b"Rechnung Mobilfunk Dezember, Kundennummer 4711", facts_answer())
        self.car = self.add(b"Police Kfz-Haftpflicht fuer den Golf", facts_answer(**ALLIANZ))
        self.models.reset()

    def add(self, content, facts):
        upload_id = self.upload_to(content)
        self.process(upload_id, facts=facts)
        return str(self.store.get(UUID(upload_id))["document_id"])

    def search(self, status=200, **body):
        response = self.client.post("/api/search", json=body, headers=TESTER)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def ids(self, result):
        return [item["id"] for item in result["results"]]

    def test_short_queries_need_no_model(self):
        result = self.search(q="4711")
        self.assertEqual(self.ids(result), [self.phone])
        self.assertEqual(result["interpreted_by"], "rules")
        self.assertEqual(set(result["results"][0]), {"id", "filename", "folders", "passage"})
        self.assertEqual(self.ids(self.search(q='"Kfz-Haftpflicht fuer"')), [self.car])
        self.assertEqual(self.models.calls, [])

    def test_words_rank_by_text_and_features(self):
        self.assertEqual(self.ids(self.search(q="allianz"))[0], self.car)
        # Only in the partner "Allianz Versicherungs-AG": found as a whole word of an attribute value.
        found = self.search(mode="plan", plan={"text": "versicherungs"})
        self.assertEqual(self.ids(found), [self.car])
        self.assertIsNone(found["results"][0]["passage"])
        results = self.search(q="kundennummer")["results"]
        passage = next(item for item in results if item["id"] == self.phone)["passage"]
        start, end = passage["highlights"][0]
        self.assertEqual(passage["text"][start:end], "Kundennummer")

    def test_words_match_only_as_whole_words(self):
        # "Rechnung" is in the text, "Telekom" a partner, "Allianz" a partner and file name part.
        for partial in ("rech", "tele", "allian"):
            self.assertEqual(self.search(mode="plan", plan={"text": partial})["results"], [], partial)
        self.assertEqual(self.ids(self.search(mode="plan", plan={"text": "telekom"})), [self.phone])

    def test_the_model_reads_natural_language(self):
        self.models.answers[PlanAnswer] = PlanAnswer(
            conditions=[
                Condition(field="partner", value="Telekom"),
                Condition(field="document_type", value="invoice"),
                Condition(field="date", min="2024-01-01", max="2024-12-31"),
                Condition(field="mood", value="happy"),
            ],
            suggestions=[Condition(field="tag", value="Telefon")],
            words="Mobilfunk", meaning="Rechnung für das Handy", sort="relevance",
        )
        result = self.search(q='Handyrechnungen aus dem letzten Jahr von Telekom "Mobilfunk"')
        self.assertEqual(result["interpreted_by"], "model")
        self.assertEqual(result["dropped"], ["mood=happy"])
        self.assertEqual(self.ids(result), [self.phone])
        self.assertEqual(
            [item["kind"] for item in result["plan"]["filters"]], ["text", "document_type", "date"],
        )
        self.assertEqual(result["plan"]["suggested"], [{"kind": "tag", "value": "Telefon"}])
        # A single result cannot be narrowed further.
        self.assertEqual(result["suggestions"], [])
        self.assertEqual(result["plan"]["exact"], ["Mobilfunk"])
        prompt = self.models.calls_for(PlanAnswer)[0].prompt
        self.assertIn('"Telekom"', prompt)
        # The quoted phrase holds as typed; the model reads only the rest.
        self.assertNotIn("Mobilfunk", prompt.split("## Query")[1])

    def test_a_library_scope_ignores_library_conditions(self):
        self.models.answers[PlanAnswer] = PlanAnswer(
            conditions=[Condition(field="library", value="photos")],
            suggestions=[Condition(field="library", value="photos")],
            words="Mobilfunk", meaning="", sort="relevance",
        )
        result = self.search(q="Fotos vom Mobilfunk", library="documents")
        self.assertEqual(result["plan"]["filters"], [])
        self.assertEqual(result["plan"]["suggested"], [])
        self.assertEqual(result["dropped"], [])
        self.assertEqual(self.ids(result), [self.phone])

    def test_rules_answer_at_once_and_say_whether_the_model_would_refine(self):
        quick = self.search(q="Rechnungen vom Mobilfunk", mode="rules")
        self.assertEqual((quick["interpreted_by"], quick["refine"]), ("rules", True))
        self.assertIn(self.phone, self.ids(quick))
        self.assertFalse(self.search(q="4711", mode="rules")["refine"])
        self.assertFalse(self.search(q="4711")["refine"])
        self.assertEqual(self.models.calls_for(PlanAnswer), [])

    def test_a_failing_planner_falls_back_to_the_rules(self):
        self.models.answers[PlanAnswer] = ValueError("Model returned an invalid response")
        result = self.search(q="Rechnung Mobilfunk")
        self.assertEqual(result["interpreted_by"], "rules")
        self.assertEqual(result["notices"], ["planner_failed"])
        self.assertEqual(self.ids(result)[0], self.phone)

    def test_only_suggestions_that_narrow_the_results_are_offered(self):
        telephone, contract, nothing = (
            {"kind": "tag", "value": "Telefon"}, {"kind": "document_type", "values": ["contract"]},
            {"kind": "tag", "value": "Urlaub"},
        )
        plan = {"suggested": [telephone, contract, nothing, {"kind": "document_type", "values": ["invoice", "contract"]}]}
        result = self.search(mode="plan", plan=plan)
        self.assertEqual(self.ids(result), [self.phone, self.car])
        # Urlaub keeps nothing and both types keep everything; the plan still carries all of them.
        self.assertEqual(result["suggestions"], [{"filter": telephone, "count": 1}, {"filter": contract, "count": 1}])
        self.assertEqual(len(result["plan"]["suggested"]), 4)
        ranked = self.search(mode="plan", plan={**plan, "text": "Rechnung Police"})
        self.assertEqual(len(ranked["results"]), 2)
        self.assertEqual([item["count"] for item in ranked["suggestions"]], [1, 1])

    def test_filters_without_words_list_every_match(self):
        # The meaning ranks the invoice first; the policy is no match for it, but the filters hold.
        plan = {"filters": [{"kind": "date", "min": "2023-01-01", "max": "2024-12-31"}], "semantic": "eine Rechnung"}
        result = self.search(mode="plan", plan=plan)
        self.assertEqual(self.ids(result), [self.phone, self.car])
        self.assertEqual(result["total"], 2)
        # Paged in SQL: the second page holds the document the meaning does not rank.
        second = self.search(mode="plan", plan=plan, limit=1, offset=1)
        self.assertEqual((self.ids(second), second["total"], second["next_offset"]), ([self.car], 2, None))

    def test_the_inbox_and_the_trash_are_searched_on_their_own(self):
        with self.pool.connection() as connection:
            connection.execute("UPDATE documents SET inbox = true WHERE id = %s", (self.car,))
        self.assertEqual(self.ids(self.search(q="allianz", inbox=True)), [self.car])
        self.assertNotIn(self.phone, self.ids(self.search(q="telekom", inbox=True)))
        self.assertEqual(self.ids(self.search(q="allianz", deleted=True)), [])
        response = self.client.delete(f"/api/documents/{self.car}", headers=TESTER)
        self.assertLess(response.status_code, 300, response.text)
        self.assertEqual(self.ids(self.search(q="allianz", deleted=True)), [self.car])
        # Deleted documents leave the library and the inbox.
        self.assertNotIn(self.car, self.ids(self.search(q="allianz")))
        self.assertNotIn(self.car, self.ids(self.search(q="allianz", inbox=True)))
        self.search(status=422, q="allianz", deleted=True, folder_id=str(uuid4()))
        self.search(status=422, q="allianz", deleted=True, inbox=True)

    def test_meaning_alone_finds_only_similar_chunks(self):
        result = self.search(mode="plan", plan={"semantic": "eine Rechnung"})
        self.assertEqual(self.ids(result), [self.phone])
        passage = result["results"][0]["passage"]
        self.assertIn("Rechnung", passage["text"])
        self.assertEqual(passage["highlights"], [])

    def test_the_client_runs_an_edited_plan(self):
        plan = {
            "filters": [{"kind": "date", "min": "2023-01-01", "max": "2023-12-31"}], "sort": "newest",
            # Offered only: it would exclude the result if it were applied.
            "suggested": [{"kind": "tag", "value": "Telefon"}],
        }
        result = self.search(mode="plan", plan=plan, library="documents")
        self.assertEqual(self.ids(result), [self.car])
        self.assertEqual(result["interpreted_by"], "client")
        self.assertEqual(result["plan"]["suggested"], [{"kind": "tag", "value": "Telefon"}])
        self.assertEqual(result["total"], 1)
        self.assertIsNone(result["next_offset"])
        self.search(status=422, mode="plan")
        self.search(status=422, plan=plan)
