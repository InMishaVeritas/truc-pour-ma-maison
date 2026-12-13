#!/usr/bin/env python3
"""Reconcile Radarr / Prowlarr settings with a declarative spec (JSON).

Idempotent: objects are matched by name, only the keys present in the spec are
managed, everything else set in the UI is left alone. Nothing is ever deleted.

    arr_sync.py spec.json [--dry-run]

Secrets are never in the spec: strings like "$RADARR_API_KEY" are replaced by
values read on the NAS (see `secrets` in the spec).
Stdlib only (runs with the NAS's system python3).
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request

MASK = "********"  # what the *arr APIs return for secret fields
DRY_RUN = "--dry-run" in sys.argv
changed = 0


def log(app, what, name, status):
    global changed
    if status.startswith(("created", "updated")):
        changed += 1
        if DRY_RUN:
            status = f"would be {status}"  # dry run
    print(f"[{app}] {what} {name!r}: {status}")


# ── secrets ──────────────────────────────────────────────────────────────────
def read_secret(src):
    with open(src["file"], encoding="utf-8") as fh:
        m = re.search(src["regex"], fh.read())
    if not m:
        sys.exit(f"secret not found in {src['file']}")
    return m.group(1)


def substitute(obj, secrets):
    if isinstance(obj, dict):
        return {k: substitute(v, secrets) for k, v in obj.items()}
    if isinstance(obj, list):
        return [substitute(v, secrets) for v in obj]
    if isinstance(obj, str) and obj.startswith("$") and obj[1:] in secrets:
        return secrets[obj[1:]]
    return obj


# ── http ─────────────────────────────────────────────────────────────────────
class Api:
    def __init__(self, name, url, key):
        self.name, self.url, self.key = name, url.rstrip("/"), key

    def call(self, method, path, body=None):
        req = urllib.request.Request(
            f"{self.url}/{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"X-Api-Key": self.key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as err:
            sys.exit(f"[{self.name}] {method} {path} -> {err.code}: {err.read().decode()[:800]}")
        return json.loads(raw) if raw else None

    def get(self, path):
        return self.call("GET", path)

    def write(self, method, path, body):
        if DRY_RUN:
            return body
        return self.call(method, path, body)

    def wait_ready(self, path, timeout=120):
        deadline = time.time() + timeout
        while True:
            try:
                req = urllib.request.Request(f"{self.url}/{path}", headers={"X-Api-Key": self.key})
                urllib.request.urlopen(req, timeout=10).read()
                return
            except Exception as err:  # noqa: BLE001 - starting up
                if time.time() > deadline:
                    sys.exit(f"[{self.name}] API not reachable: {err}")
                time.sleep(3)


# ── diff / apply ─────────────────────────────────────────────────────────────
def same(current, desired):
    if current == MASK:  # secret: can't be compared, assume unchanged
        return True
    if isinstance(desired, list) and isinstance(current, list):
        return sorted(map(json.dumps, current)) == sorted(map(json.dumps, desired))
    return current == desired


def diff(obj, spec):
    """Keys of spec that differ in obj."""
    out = []
    for key, want in spec.items():
        if key == "fields":
            have = {f["name"]: f.get("value") for f in obj.get("fields", [])}
            for fname, fwant in want.items():
                if fname not in have:
                    sys.exit(f"unknown field {fname!r} for {spec.get('name') or obj.get('name')}")
                if not same(have[fname], fwant):
                    out.append(f"fields.{fname}")
        elif not same(obj.get(key), want):
            out.append(key)
    return out


def apply(obj, spec):
    for key, want in spec.items():
        if key == "fields":
            for field in obj["fields"]:
                if field["name"] in want:
                    field["value"] = want[field["name"]]
        else:
            obj[key] = want
    return obj


def resolve_tags(api, spec, tag_ids):
    if "tags" in spec:
        spec = dict(spec, tags=[tag_ids[label] for label in spec["tags"]])
    return spec


def upsert_provider(api, endpoint, spec, what):
    """Download clients, notifications, indexers, proxies, applications."""
    current = next((i for i in api.get(endpoint) if i["name"] == spec["name"]), None)
    if current:
        changes = diff(current, spec)
        if not changes:
            return log(api.name, what, spec["name"], "unchanged")
        api.write("PUT", f"{endpoint}/{current['id']}?forceSave=true", apply(current, spec))
        return log(api.name, what, spec["name"], f"updated ({', '.join(changes)})")

    def matches(schema):
        if "definitionName" in spec:
            return schema.get("definitionName") == spec["definitionName"]
        return schema["implementation"] == spec["implementation"]

    template = next((s for s in api.get(f"{endpoint}/schema") if matches(s)), None)
    if template is None:
        sys.exit(f"[{api.name}] no {what} schema for {spec.get('definitionName') or spec['implementation']}")
    diff(template, spec)  # validates field names
    api.write("POST", f"{endpoint}?forceSave=true", apply(template, spec))
    log(api.name, what, spec["name"], "created")


def update_settings(api, endpoint, spec, what):
    current = api.get(endpoint)
    changes = diff(current, spec)
    if not changes:
        return log(api.name, what, endpoint, "unchanged")
    api.write("PUT", f"{endpoint}/{current['id']}", apply(current, spec))
    log(api.name, what, endpoint, f"updated ({', '.join(changes)})")


def ensure_tags(api, labels):
    existing = {t["label"]: t["id"] for t in api.get("tag")}
    for label in labels:
        if label not in existing:
            created = api.write("POST", "tag", {"label": label})
            existing[label] = created.get("id", -1)
            log(api.name, "tag", label, "created")
    return existing


# ── main ─────────────────────────────────────────────────────────────────────
def sync_radarr(api, spec):
    api.wait_ready("system/status")
    have = {r["path"] for r in api.get("rootfolder")}
    for path in spec.get("root_folders", []):
        if path in have:
            log(api.name, "root folder", path, "unchanged")
        else:
            api.write("POST", "rootfolder", {"path": path})
            log(api.name, "root folder", path, "created")
    if "media_management" in spec:
        update_settings(api, "config/mediamanagement", spec["media_management"], "settings")
    if "naming" in spec:
        update_settings(api, "config/naming", spec["naming"], "settings")
    tag_ids = ensure_tags(api, {t for k in ("download_clients", "notifications") for i in spec.get(k, []) for t in i.get("tags", [])})
    for item in spec.get("download_clients", []):
        upsert_provider(api, "downloadclient", resolve_tags(api, item, tag_ids), "download client")
    for item in spec.get("notifications", []):
        upsert_provider(api, "notification", resolve_tags(api, item, tag_ids), "connection")


def sync_prowlarr(api, spec):
    api.wait_ready("system/status")
    before = changed
    labels = {t for k in ("proxies", "indexers") for i in spec.get(k, []) for t in i.get("tags", [])}
    tag_ids = ensure_tags(api, labels)
    for item in spec.get("proxies", []):
        upsert_provider(api, "indexerproxy", resolve_tags(api, item, tag_ids), "proxy")
    for item in spec.get("indexers", []):
        upsert_provider(api, "indexer", resolve_tags(api, item, tag_ids), "indexer")
    for item in spec.get("applications", []):
        upsert_provider(api, "applications", item, "app")
    if changed > before and not DRY_RUN:
        api.call("POST", "command", {"name": "ApplicationIndexerSync"})
        print("[prowlarr] pushed indexers to apps")


def main():
    with open(sys.argv[1], encoding="utf-8") as fh:
        spec = json.load(fh)
    secrets = {name: read_secret(src) for name, src in spec.get("secrets", {}).items()}
    spec = substitute(spec, secrets)
    if "radarr" in spec:
        sync_radarr(Api("radarr", spec["radarr"]["url"] + "/api/v3", secrets["RADARR_API_KEY"]), spec["radarr"])
    if "prowlarr" in spec:
        sync_prowlarr(Api("prowlarr", spec["prowlarr"]["url"] + "/api/v1", secrets["PROWLARR_API_KEY"]), spec["prowlarr"])
    print(f"CHANGES={changed}")


if __name__ == "__main__":
    main()
