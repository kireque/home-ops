"""Idempotent setup: SABnzbd category, Bindery's download client, Prowlarr, root folders and Kanidm sign-in."""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BINDERY = os.environ["BINDERY_URL"]
BINDERY_KEY = os.environ["BINDERY_API_KEY"]
SABNZBD = os.environ["SABNZBD_URL"]
SABNZBD_KEY = os.environ["SABNZBD_API_KEY"]
CATEGORY = os.environ["SABNZBD_CATEGORY"]


def call(url, body=None, method=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return json.loads(res.read() or b"null")
    except urllib.error.HTTPError as err:
        sys.exit(f"{method or ('POST' if data else 'GET')} {url.split('?')[0]}: {err.code} {err.read().decode()[:300]}")


def bindery(path, body=None, method=None):
    return call(f"{BINDERY}/api/v1{path}", body, method, {"X-Api-Key": BINDERY_KEY})


def wait_for(url):
    for _ in range(60):
        try:
            with urllib.request.urlopen(url, timeout=10):
                return
        except OSError:
            time.sleep(5)
    sys.exit(f"{url} never came up")


def upsert(path, item, match="name"):
    """POST a new item, or PUT over the existing one with the same name; returns its id."""
    existing = next((i for i in bindery(path) or [] if i.get(match) == item[match]), None)
    if existing:
        bindery(f"{path}/{existing['id']}", item, "PUT")
        return existing["id"]
    return bindery(path, item)["id"]


wait_for(f"{BINDERY}/api/v1/health/ready")
wait_for(f"{SABNZBD}/api?mode=version&output=json")

# 1. SABnzbd category (set_config upserts it; the non-default order makes SABnzbd persist it)
query = urllib.parse.urlencode(
    {"mode": "set_config", "section": "categories", "keyword": CATEGORY, "order": 9, "apikey": SABNZBD_KEY, "output": "json"}
)
result = call(f"{SABNZBD}/api?{query}")
if not result.get("config"):
    sys.exit(f"SABnzbd rejected the category: {result.get('error', result)}")
print(f"SABnzbd category {CATEGORY} present")

# 2. Download client (same /media mount as SABnzbd, so no path remap)
client_id = upsert(
    "/downloadclient",
    {
        "name": "SABnzbd",
        "type": "sabnzbd",
        "host": urllib.parse.urlsplit(SABNZBD).hostname,
        "port": 80,
        "apiKey": SABNZBD_KEY,
        "useSsl": False,
        "urlBase": "",
        "category": CATEGORY,
        "categoryAudiobook": CATEGORY,
        "priority": 0,
        "enabled": True,
        "enabledForBooks": True,
        "enabledForAudiobooks": True,
        "removeOnImport": False,
    },
)
print(f"download client SABnzbd saved: {bindery(f'/downloadclient/{client_id}/test', {})}")

# 3. Prowlarr, then pull its indexers (a rerun picks up indexers added since)
prowlarr_id = upsert(
    "/prowlarr",
    {
        "name": "Prowlarr",
        "url": os.environ["PROWLARR_URL"],
        "apiKey": os.environ["PROWLARR_API_KEY"],
        "syncOnStartup": True,
        "enabled": True,
    },
)
test = bindery(f"/prowlarr/{prowlarr_id}/test", {})
if not test.get("ok"):
    sys.exit(f"Bindery can't reach Prowlarr: {test.get('error')}")
print(f"Prowlarr {test.get('version')} saved; sync: {bindery(f'/prowlarr/{prowlarr_id}/sync', {})}")
print("indexers:", ", ".join(i["name"] for i in bindery("/indexer") or []) or "none")

# 4. Root folders
have = {f["path"] for f in bindery("/rootfolder") or []}
for path in os.environ["ROOT_FOLDERS"].split(","):
    if path not in have:
        bindery("/rootfolder", {"path": path})
    print(f"root folder {path} present")

# 5. Kanidm sign-in. The client secret comes from BINDERY_OIDC_KANIDM_CLIENT_SECRET, so none is sent;
#    PUT replaces the whole list, so other providers go back unchanged (secrets left out are kept)
providers = [p for p in bindery("/auth/oidc/providers") or [] if p.get("id") != "kanidm"]
providers.append(
    {
        "id": "kanidm",
        "name": "Kanidm",
        "issuer": os.environ["OIDC_ISSUER"],
        "client_id": os.environ["OIDC_CLIENT_ID"],
        "scopes": ["openid", "email", "profile"],
    }
)
bindery("/auth/oidc/providers", providers, "PUT")
print("OIDC provider kanidm present")
