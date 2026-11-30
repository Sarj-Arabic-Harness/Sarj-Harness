from copy import deepcopy
import unittest

from sarj_harness.agent import Agent
from sarj_harness.catalogs import prepare_request
from sarj_harness.codec import encode
from sarj_harness.errors import HarnessError
from test_agent import FakeProvider, PublicGateway, final


def example():
    schema = {"type": "object", "properties": {
        "description": {"type": "object", "description": "User's text.",
                        "const": {"description": "KEEP"}, "default": {"description": "UNCHANGED"}},
        "a/~b": {"anyOf": [{"type": "array", "items": {"$ref": "#/$defs/term"}}, {"type": "null"}],
                 "description": "Terms."}},
        "$defs": {"term": {"type": "string", "enum": ["SAR", "JOD"], "description": "Code."}},
        "required": ["description", "a/~b"], "additionalProperties": False}
    return {"request": "ابحث.", "policy": "Read only", "tools": [
        {"name": "lookup", "description": "Look up.", "parameters": schema}],
        "arabic_descriptions": {"lookup": {
            "/description": "ابحث.", "/parameters/properties/description/description": "نص المستخدم.",
            "/parameters/properties/a~1~0b/description": "المصطلحات.", "/parameters/$defs/term/description": "الرمز."}}}


class CatalogTests(unittest.TestCase):
    def test_annotation_locations_only_and_exact_machine_values(self):
        packet = example()
        original = deepcopy(packet)
        base, en = prepare_request(packet)
        ar, meta = prepare_request(packet, "ar")
        self.assertEqual(en["language"], "en")
        self.assertEqual(meta["language"], "ar")
        self.assertEqual(en["comparison_input_sha256"], meta["comparison_input_sha256"])
        self.assertNotEqual(en["effective_sha256"], meta["effective_sha256"])
        params = ar.tools[0]["parameters"]
        self.assertEqual(params["properties"]["description"], {"type": "object", "description": "نص المستخدم.",
                         "const": {"description": "KEEP"}, "default": {"description": "UNCHANGED"}})
        self.assertEqual(params["properties"]["a/~b"]["description"], "المصطلحات.")
        self.assertEqual(params["properties"]["a/~b"]["anyOf"], base.tools[0]["parameters"]["properties"]["a/~b"]["anyOf"])
        self.assertEqual(params["$defs"]["term"], {"type": "string", "enum": ["SAR", "JOD"], "description": "الرمز."})
        self.assertEqual(packet, original)

    def test_value_changes_or_incomplete_overlays_stop_before_provider_or_gateway(self):
        for path in ("/name", "/parameters/properties/description/const/description",
                     "/parameters/properties/description/default/description", "/parameters/$defs/term/enum/0",
                     "/parameters/properties/a~1~0b/anyOf/0/items/$ref", "/description", None):
            request = example()
            translations = request["arabic_descriptions"]["lookup"]
            if path is None:
                del translations["/description"]
            else:
                translations[path] = ""
            with self.subTest(path=path):
                provider, gateway = FakeProvider([final()]), PublicGateway()
                with self.assertRaisesRegex(HarnessError, "catalog_description"):
                    Agent(provider, catalog_language="en").run(request, gateway)
                self.assertEqual(provider.requests, [])
                self.assertEqual(gateway.calls, [])

    def test_catalog_order_and_nested_schema_annotations(self):
        packet = example()
        inner = {"type": "object", "properties": {"term": {"type": "string", "description": "Search term."}}}
        second = {"name": "search", "description": "Search.", "parameters": {"type": "object",
                  "properties": {"terms": {"oneOf": [{"type": "array", "items": inner}, {"type": "null"}]}}}}
        packet["tools"].append(second)
        path = "/parameters/properties/terms/oneOf/0/items/properties/term/description"
        packet["arabic_descriptions"] = {"search": {"/description": "ابحث هنا.", path: "عبارة البحث."},
                                         **packet["arabic_descriptions"]}
        selected, meta = prepare_request(packet, "ar")
        self.assertEqual([tool["name"] for tool in selected.tools], ["lookup", "search"])
        prop = selected.tools[1]["parameters"]["properties"]["terms"]["oneOf"][0]["items"]["properties"]["term"]
        self.assertEqual(prop, {"type": "string", "description": "عبارة البحث."})
        packet["tools"].reverse()
        self.assertNotEqual(prepare_request(packet, "ar")[1]["comparison_input_sha256"], meta["comparison_input_sha256"])

    def test_comparison_digest_covers_each_public_control_and_both_catalogs(self):
        packet = example()
        _, metadata = prepare_request(packet, "en")
        for key, value in (("request", "طلب آخر"), ("policy", "Different"), ("context", [1]), ("interactive", True)):
            _, changed = prepare_request({**packet, key: value}, "en")
            self.assertNotEqual(changed["comparison_input_sha256"], metadata["comparison_input_sha256"])
        packet["arabic_descriptions"]["lookup"]["/description"] = "ابحث في السجل."
        _, changed = prepare_request(packet, "en")
        self.assertNotEqual(changed["comparison_input_sha256"], metadata["comparison_input_sha256"])
        self.assertEqual(changed["effective_sha256"], metadata["effective_sha256"])

    def test_legacy_catalog_passes_through_without_a_language_claim(self):
        packet = example()
        packet.pop("arabic_descriptions")
        effective, metadata = prepare_request(packet)
        self.assertEqual(effective.tools[0]["parameters"], packet["tools"][0]["parameters"])
        self.assertEqual(metadata["language"], "as_supplied")
        self.assertIsNone(metadata["comparison_input_sha256"])
        with self.assertRaisesRegex(HarnessError, "paired_catalog_required"):
            prepare_request(packet, "ar")

    def test_inactive_translation_is_absent_from_model_input_and_trace(self):
        provider, events = FakeProvider([final()]), []
        result = Agent(provider, record=events.append).run(example(), PublicGateway())
        self.assertEqual(result["catalog"], events[0]["catalog"])
        self.assertNotIn("نص المستخدم.", encode(events))
        self.assertNotIn("arabic_descriptions", encode(provider.requests))
