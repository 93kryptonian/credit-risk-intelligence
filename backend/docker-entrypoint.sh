#!/bin/sh
# Prepare the database, register the model bundles that are mounted at CRI_BUNDLE_DIR, optionally load the
# synthetic demonstration data, then serve the API.
set -eu

creditrisk-admin migrate

DIGESTS="${CRI_BUNDLE_DIR}/bundle_digests.json"
if [ -f "$DIGESTS" ]; then
    creditrisk-admin bootstrap --digests "$DIGESTS"
else
    creditrisk-admin bootstrap
    echo "WARNING: no model bundles found at ${CRI_BUNDLE_DIR}. The API will start, but applications cannot be scored." >&2
fi

if [ "${CRI_SEED_DEMO:-0}" = "1" ]; then
    creditrisk-admin seed || echo "Demonstration data was not loaded (see the message above)." >&2
fi

exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log
