"""Mirror validated public event data to Sanity; never replace editorial fields."""
import argparse
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

PROJECT = "pf2hwciu"
DATASET = "production"
BASE = f"https://{PROJECT}.api.sanity.io/v2026-12-10/data"
MANIFEST = "little-weekends-collection-sync"
FIELDS = frozenset("id title date start end city venue price min max cat icon color source source_id status url desc cancelled listings checked_at stale alternate_ids evidence_urls also_listed_at organizer_url price_basis endDate ongoing hoursLabel".split())

def stamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timestamp must have a timezone")
    return result

def owned_fields(event):
    unknown = set(event) - FIELDS
    if unknown:
        raise ValueError("Unmapped source fields: " + ", ".join(sorted(unknown)))
    values = {k: v for k, v in event.items() if v is not None}
    if "listings" in values:
        values["listings"] = [
            dict(row, _type="listing", _key=hashlib.sha256(
                json.dumps([row["source_id"], row["url"], i]).encode()
            ).hexdigest()[:24]) for i, row in enumerate(values["listings"])
        ]
    return values

def plan(feed, existing, manifest):
    generated = feed["generated_at"]
    stamp(generated)
    events = feed["events"]
    ids = [e["id"] for e in events]
    if len(ids) != len(set(ids)) or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", i) for i in ids):
        raise ValueError("Invalid or duplicate event IDs")
    if manifest and stamp(manifest["generatedAt"]) > stamp(generated):
        raise ValueError("Refusing to roll back a newer Sanity collection")
    by_id = {d["_id"]: d for d in existing}
    mutations = []
    for event in events:
        identity = event["id"]
        values = owned_fields(event)
        for key in (identity, "drafts." + identity):
            current = by_id.get(key)
            if current:
                if current["_type"] != "event" or current.get("id") != identity:
                    raise ValueError("Existing document identity conflict")
                # Only collector-owned fields are set/unset; overrides are never touched.
                changes = {k: v for k, v in values.items() if current.get(k) != v}
                missing = sorted(k for k in FIELDS - values.keys() if k in current)
                if changes or missing:
                    patch = {"id": key, "ifRevisionID": current["_rev"]}
                    if changes:
                        patch["set"] = changes
                    if missing:
                        patch["unset"] = missing
                    mutations.append({"patch": patch})
            elif key == identity:
                mutations.append({"create": {"_id": key, "_type": "event", **values}})
    state = {"title": "Latest successful collection sync", "generatedAt": generated,
             "eventIds": ids, "eventCount": len(ids)}
    if manifest:
        if manifest["_type"] != "collectionSync":
            raise ValueError("Manifest identity conflict")
        # Guard even when unchanged, so another sync cannot race this transaction.
        if mutations or any(manifest.get(k) != v for k, v in state.items()):
            mutations.append({"patch": {"id": MANIFEST, "ifRevisionID": manifest["_rev"], "set": state}})
    else:
        mutations.append({"create": {"_id": MANIFEST, "_type": "collectionSync", **state}})
    return mutations

def request(token, route, params, payload=None):
    url = f"{BASE}/{route}/{DATASET}?{urlencode(params)}"
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    req = Request(url, data=data, headers=headers)
    try:
        with urlopen(req, timeout=45) as response:
            return json.load(response)
    except HTTPError as exc:
        # Never log the request, credentials or response body.
        raise RuntimeError(f"Sanity HTTP {exc.code}") from None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write changes; default is a server-validated dry run")
    args = parser.parse_args()
    from validate_feed import main as validate
    validate()
    feed = json.loads((Path(__file__).resolve().parents[1] / "site/data/events.json").read_text())
    token = os.environ.get("SANITY_WRITE_TOKEN")
    if not token:
        raise SystemExit("SANITY_WRITE_TOKEN is not configured")
    ids = [e["id"] for e in feed["events"]]
    wanted = ids + ["drafts." + i for i in ids] + [MANIFEST]
    # Batch queries to keep GET URLs bounded.
    docs = []
    for start in range(0, len(wanted), 40):
        query = '*[_id in $ids]'
        result = request(token, "query", {"query": query, "$ids": json.dumps(wanted[start:start+40]), "perspective": "raw"})
        docs.extend(result["result"])
    manifest = next((d for d in docs if d["_id"] == MANIFEST), None)
    mutations = plan(feed, [d for d in docs if d["_id"] != MANIFEST], manifest)
    payload = {"mutations": mutations}
    if len(mutations) > 500 or len(json.dumps(payload).encode()) > 3_000_000:
        raise SystemExit("Sync exceeds sandbox transaction bounds; no writes attempted")
    if mutations:
        request(token, "mutate", {"visibility": "sync", "dryRun": str(not args.apply).lower()}, payload)
    print(f"{'Applied' if args.apply else 'Dry run'}: {len(ids)} active IDs; {len(mutations)} mutations")
    if args.apply:
        query = '*[_id == $id][0]{generatedAt,eventIds,eventCount}'
        result = request(token, "query", {"query": query, "$id": json.dumps(MANIFEST), "perspective": "published"})["result"]
        if not result or stamp(result["generatedAt"]) != stamp(feed["generated_at"]) or result["eventIds"] != ids or result["eventCount"] != len(ids):
            raise RuntimeError("Post-write manifest verification failed")

if __name__ == "__main__":
    main()
