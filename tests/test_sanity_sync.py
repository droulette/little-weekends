import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from sync_sanity import MANIFEST, plan, owned_fields

def feed(events, ts="2026-12-10T16:21:34Z"):
    return {"generated_at": ts, "events": events}

def event(identity="event-1", title="Source title"):
    return {"id": identity, "title": title, "end": None, "min": None, "max": None}

def doc(e, draft=False, **extra):
    return {"_id": ("drafts." if draft else "") + e["id"], "_rev": "rev1",
            "_type": "event", **owned_fields(e), **extra}

def manifest(ids, ts="2026-12-10T16:21:34Z"):
    return {"_id": MANIFEST, "_rev": "m1", "_type": "collectionSync",
            "title": "Latest successful collection sync", "generatedAt": ts,
            "eventIds": ids, "eventCount": len(ids)}

class SanitySyncTests(unittest.TestCase):
    def test_organizer_reference_is_source_owned_without_touching_override(self):
        reference='https://oaklandlibrary.bibliocommons.com/v2/events/6b17233c6c2ff6003a13647c'
        e=dict(event(),organizer_url=reference)
        ops=plan(feed([e]),[doc(event(),overrides={"title":"Manual"})],manifest([e['id']]))
        self.assertEqual(ops[0]['patch']['set'],{'organizer_url':reference})
        self.assertNotIn('overrides',ops[0]['patch'].get('unset',[]))
        self.assertEqual(plan(feed([e]),[doc(e)],manifest([e['id']])),[])

    def test_new_event_and_manifest(self):
        ops = plan(feed([event()]), [], None)
        self.assertEqual(ops[0]["create"]["_id"], "event-1")
        self.assertEqual(ops[-1]["create"]["eventIds"], ["event-1"])

    def test_override_preserved_in_published_and_draft(self):
        old = event()
        ops = plan(feed([event(title="New title")]),
                   [doc(old, overrides={"title": "Manual"}),
                    doc(old, draft=True, overrides={"title": "Draft manual"})],
                   manifest(["event-1"]))
        for op in ops[:2]:
            patch = op["patch"]
            self.assertEqual(patch["set"], {"title": "New title"})
            self.assertEqual(patch["ifRevisionID"], "rev1")
            self.assertNotIn("overrides", patch.get("unset", []))

    def test_removed_events_retained_but_excluded_from_manifest(self):
        ops = plan(feed([]), [doc(event())], manifest(["event-1"]))
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0]["patch"]["set"]["eventIds"], [])
        self.assertNotIn("delete", ops[0])

    def test_idempotence(self):
        self.assertEqual(plan(feed([event()]), [doc(event())], manifest(["event-1"])), [])

    def test_clear_missing_source_field(self):
        ops = plan(feed([event()]), [doc(event(), end="12:00", overrides={"end": "13:00"})],
                   manifest(["event-1"]))
        self.assertEqual(ops[0]["patch"]["unset"], ["end"])

    def test_newer_manifest_rejected(self):
        with self.assertRaises(ValueError):
            plan(feed([event()]), [], manifest([], "2026-12-11T00:00:00Z"))

    def test_duplicate_ids_and_unmapped_fields_rejected(self):
        with self.assertRaises(ValueError):
            plan(feed([event(), event()]), [], None)
        with self.assertRaises(ValueError):
            owned_fields(dict(event(), overrides={"title": "Not source-owned"}))

    def test_listing_keys_deterministic(self):
        e = dict(event(), listings=[{"source_id": "x", "url": "https://example.org/event"}])
        self.assertEqual(owned_fields(e), owned_fields(e))
        self.assertEqual(owned_fields(e)["listings"][0]["_type"], "listing")

if __name__ == "__main__":
    unittest.main()
