"""Offline HTTP regression checks with isolated data and generated dictionaries."""

import base64
from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import llm
from app.config import Config
from app.dicts import Registry
from app.web import create_app
from tests.fixtures import write_mdd, write_mdx


class Workflows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.mdx = root / "Dict" / "Example" / "example.mdx"
        write_mdx(self.mdx, {"go": "move", "cooperate": "work together", "don't": "do not"})
        self.cfg = Config(
            dict_dir=str(root / "Dict"), data_dir=str(root / "data"), font_dir=str(root / "Front"),
            static_dir=str(Path(__file__).resolve().parents[1] / "app" / "static"), log_level="CRITICAL",
        )
        self.app = create_app(self.cfg)
        # Exercise real discovery and indexing synchronously, without sleeps or startup races.
        with patch.object(Registry, "load_async", Registry.load):
            self.client = self.enterContext(TestClient(self.app, raise_server_exceptions=False))
        self.assertEqual(self.client.get("/api/dicts").json()[0]["status"], "ready")

    def test_base_form_history_and_read_only_preview(self):
        result = self.client.get("/api/lookup", params={"q": "went"}).json()
        self.assertEqual((result["headword"], result["redirected_from"]), ("go", "went"))
        self.client.get("/api/lookup", params={"q": "go", "record": "false"}).raise_for_status()
        item = self.client.get("/api/words").json()["items"][0]
        self.assertEqual((item["word"], item["count"], item["forms"]), ("go", 1, ["went"]))
        export = self.client.post("/api/anki/export", json={"words": ["go"]})
        self.assertIn("\ngo\t", export.text)
        self.assertIn("move", export.text)
        self.assertEqual(self.client.get("/api/status").json()["stats"]["exported"], 0)

    def test_group_filter_and_disabled_dictionary(self):
        did = self.client.get("/api/dicts").json()[0]["id"]
        group = self.client.post("/api/groups", json={"name": "Empty", "dicts": []}).json()
        result = self.client.get("/api/lookup", params={"q": "go", "group": group["id"]}).json()
        self.assertEqual(result["results"], [])
        self.client.put("/api/dicts", json={"order": [did], "disabled": [did]}).raise_for_status()
        self.assertEqual(self.client.get("/api/suggest?q=go").json(), [])
        self.assertEqual(self.client.get("/api/words").json()["total"], 0)

    def test_masked_settings_round_trip(self):
        key = "local-test-only"
        saved = self.client.put("/api/settings", json={"llm": {"api_key": key}}).json()
        self.assertNotIn(key, saved["llm"]["api_key"])
        self.client.put("/api/settings", json=saved).raise_for_status()
        self.assertEqual(self.app.state.services.store.settings()["llm"]["api_key"], key)

    def test_provider_switch_does_not_reuse_old_key(self):
        self.client.put("/api/settings", json={"llm": {"api_key": "local-test-only"}}).raise_for_status()
        change = {"provider": "openai", "base_url": "https://example.invalid", "model": "example"}
        response = self.client.put("/api/settings", json={"llm": change})
        self.assertFalse(response.json()["llm"]["api_key"])

    def test_loose_match_survives_export(self):
        self.client.get("/api/lookup?q=co-operate").raise_for_status()
        word = self.client.get("/api/words").json()["items"][0]["word"]
        export = self.client.post("/api/anki/export", json={"words": [word]})
        self.assertIn("work together", export.text)

    def test_rescan_discovers_new_stylesheet(self):
        self.mdx.with_suffix(".css").write_text("b { color: teal }", encoding="utf-8")
        with patch.object(Registry, "load_async", Registry.load):
            self.client.post("/api/dicts/rescan").raise_for_status()
        result = self.client.get("/api/lookup?q=go&record=false").json()["results"][0]
        self.assertTrue(result["css"])

    def test_curly_apostrophe_is_selectable(self):
        result = self.client.post("/api/bang", json={"text": "I don’t know."}).json()
        self.assertEqual(result["tokens"][2]["k"], "w")

    def test_update_missing_group_reports_not_found(self):
        response = self.client.put("/api/groups/123", json={"name": "Missing"})
        self.assertEqual(response.status_code, 404)

    def test_update_zero_does_not_create_a_group(self):
        self.client.put("/api/groups/0", json={"name": "Unexpected"})
        self.assertEqual(self.client.get("/api/groups").json(), [])

    def test_provider_error_keeps_localized_error_code(self):
        error = llm.LLMError("llm_api_error", status=429, message="test")
        with patch.object(llm, "analyze", side_effect=error):
            response = self.client.post("/api/llm/test")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["code"], "llm_api_error")

    def test_settings_do_not_lose_concurrent_updates(self):
        store = self.app.state.services.store
        with ThreadPoolExecutor(4) as pool:
            for i in range(8):
                fields = {"deck": f"deck{i}", "tags": f"tag{i}", "front_field": f"front{i}"}
                list(pool.map(store.update_settings, [{"anki": {k: v}} for k, v in fields.items()]))
                saved = store.settings()["anki"]
                self.assertEqual({k: saved[k] for k in fields}, fields)

    def test_switching_endpoint_clears_credentials_and_auto(self):
        url = "/api/settings"
        self.client.put(url, json={"llm": {"api_key": "test-only", "auto": True}}).raise_for_status()
        model = self.client.put(url, json={"llm": {"model": "new-model"}}).json()["llm"]
        self.assertTrue(model["has_key"] and model["auto"])
        model["base_url"] = "https://example.invalid"
        changed = self.client.put(url, json={"llm": model}).json()["llm"]
        self.assertFalse(changed["has_key"])
        self.assertFalse(changed["auto"])

    def test_sentence_and_add_use_same_group_as_lookup(self):
        group = self.client.post("/api/groups", json={"name": "Empty"}).json()["id"]
        result = self.client.post("/api/bang", json={"text": "We cooperate.", "group": group}).json()
        self.assertFalse(any(unit["found"] for unit in result["units"]))
        payload = {"items": [{"query": "cooperate"}], "group": group}
        self.assertEqual(self.client.post("/api/words/add", json=payload).json()["missing"], ["cooperate"])
        self.assertEqual(self.client.get("/api/words").json()["total"], 0)
        response = self.client.get("/api/lookup", params={"q": "went", "group": group})
        self.assertEqual(response.json()["lemmas"], [])
        self.assertEqual(self.client.get("/api/lookup?q=go&group=456").status_code, 404)

    def test_rescan_publishes_new_entries_and_keeps_old_reader_open(self):
        svc = self.app.state.services
        old = svc.catalog.ready()[0]
        write_mdx(self.mdx, {"apple": "a fruit"})
        svc.registry.load()
        self.assertTrue(old.mdx.is_open)
        self.assertTrue(svc.catalog.ready()[0].has("apple"))
        self.assertFalse(svc.catalog.ready()[0].has("go"))

    def test_bulk_record_rolls_back_on_error_and_allows_retry(self):
        store = self.app.state.services.store
        first = ("go", "went", ["example"])
        with self.assertRaises(TypeError):
            store.record_many([first, ("invalid", None, [object()])])
        self.assertEqual(self.client.get("/api/words").json()["total"], 0)
        store.record_many([first, first])
        item = self.client.get("/api/words").json()["items"][0]
        self.assertEqual((item["word"], item["count"], item["forms"]), ("go", 2, ["went"]))

    def test_export_reports_unavailable_cards(self):
        response = self.client.post("/api/anki/export", json={"words": ["go", "missing"]})
        self.assertEqual(response.headers["X-Skipped-Words"], "1")
        self.assertIn("move", response.text)

    def test_browser_and_anki_request_different_formats_for_the_same_sound(self):
        svc = self.app.state.services
        link = '<a href="sound://uk/go now.spx">UK</a>'
        write_mdx(self.mdx, {"go": "move" + link, "sound": "&nbsp;" + link})
        write_mdd(self.mdx.with_suffix(".mdd"), {r"\uk\go now.spx": b"OggS...Speex"})
        svc.registry.load()
        cards = self.client.post("/api/anki/cards", json={"words": ["go", "sound"]}).json()
        self.assertIn("move", cards[0]["back"])
        self.assertFalse(cards[1]["back"])
        url = cards[0]["audio"]["url"]
        with (patch.object(svc.audio, "ffmpeg", "mock"),
              patch.object(svc.audio, "_convert", side_effect=[b"wav", b"mp3"]) as convert):
            for playback, mime, body in ((True, "audio/wav", b"wav"), (False, "audio/mpeg", b"mp3"),
                                         (True, "audio/wav", b"wav")):
                response = self.client.get(url, params={"playback": True} if playback else {})
                self.assertEqual(response.headers["content-type"], mime)
                self.assertEqual(response.headers["cache-control"], "no-cache")
                self.assertEqual(response.content, body)
        self.assertEqual(convert.call_count, 2)

    def test_lookup_and_export_preserve_safe_markup(self):
        sample = ('<span class="meaning" style="color:teal" onclick="ignored()">meaning</span>'
                  '<img src="icon.png"><img src="https://example.invalid/icon.png">'
                  '<script>unwanted()</script><a href="entry://go">link</a>')
        write_mdx(self.mdx, {"apple": sample})
        self.app.state.services.registry.load()
        entry = self.client.get("/api/lookup?q=apple").json()["results"][0]["entries"][0]["html"]
        card = self.client.post("/api/anki/cards", json={"words": ["apple"]}).json()[0]["back"]
        for result in (entry, card):
            self.assertIn('class="meaning"', result)
            self.assertNotIn("onclick", result)
            self.assertNotIn("unwanted", result)
            self.assertNotIn("example.invalid", result)
        self.assertIn("entry://go", entry)
        self.assertIn("/api/res/", entry)
        self.assertNotIn("<img", card)


class Authentication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def login(self, user):
        cfg = Config(str(self.root / "Dict"), str(self.root / "data"), str(self.root / "Front"),
                     str(self.root), auth_user=user, auth_password="test", log_level="CRITICAL")
        token = base64.b64encode(f"{user}:test".encode()).decode()
        with patch.object(Registry, "load_async", Registry.load):
            with TestClient(create_app(cfg), raise_server_exceptions=False) as client:
                return client.get("/api/status", headers={"Authorization": "Basic " + token}).status_code

    def test_ascii_account(self):
        self.assertEqual(self.login("reader"), 200)

    def test_utf8_account(self):
        self.assertEqual(self.login("读者"), 200)
