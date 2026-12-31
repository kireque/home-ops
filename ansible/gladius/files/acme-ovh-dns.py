#!/usr/bin/python3 -I
"""TrueNAS ACME "shell" authenticator for names below econline.nl.

TrueNAS's built-in OVH authenticator uses the full hostname as the DNS zone, so
it fails for names such as gladius.home.econline.nl. This script does the same
job with the correct zone. Credentials are read at run time from the built-in
"OVH" ACME DNS authenticator; nothing secret is stored here.

Called by TrueNAS as:
  acme-ovh-dns.py set|unset <domain> <validation_name> <validation_content>
"""
import sys
import syslog

from lexicon.client import Client as Lexicon
from lexicon.config import ConfigResolver
from truenas_api_client import Client as TrueNAS

ZONE = "econline.nl"
AUTHENTICATOR = "OVH"


def main():
    if len(sys.argv) != 5 or sys.argv[1] not in ("set", "unset"):
        raise ValueError("usage: set|unset <domain> <validation_name> <validation_content>")
    action, _, name, content = sys.argv[1:]
    name = name.rstrip(".")
    if not (name.startswith("_acme-challenge.") and name.endswith("." + ZONE)) or not content:
        raise ValueError(f"refusing to manage record {name!r}")

    with TrueNAS() as client:
        attrs = client.call(
            "acme.dns.authenticator.query", [["name", "=", AUTHENTICATOR]], {"get": True}
        )["attributes"]

    config = ConfigResolver().with_dict({
        "provider_name": "ovh",
        "domain": ZONE,
        "delegated": ZONE,
        "ttl": 600,
        "ovh": {
            "auth_entrypoint": attrs["endpoint"],
            "auth_application_key": attrs["application_key"],
            "auth_application_secret": attrs["application_secret"],
            "auth_consumer_key": attrs["consumer_key"],
        },
    })
    with Lexicon(config) as dns:
        if action == "set":
            dns.create_record(rtype="TXT", name=name, content=content)
        else:
            dns.delete_record(rtype="TXT", name=name, content=content)
    syslog.syslog(syslog.LOG_INFO, f"{action} {name}: ok")


if __name__ == "__main__":
    syslog.openlog("acme-ovh-dns")
    try:
        main()
    except Exception as e:
        syslog.syslog(syslog.LOG_ERR, f"failed: {type(e).__name__}: {e}")
        print(f"failed: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
