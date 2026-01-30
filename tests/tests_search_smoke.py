import os

from qdrant_client import QdrantClient


def _client():
    return QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"))


def test_hts_collection_exists():
    snap = os.getenv("SNAPSHOT", "US-HTS-2025-10-29")
    coll = f"us_hts_{snap}"
    info = _client().get_collection(coll)
    assert info.status.value == "green"


def test_ecfr_collection_exists():
    snap = os.getenv("ECFR_SNAPSHOT", "US-ECFR-2025-09-29")
    coll = f"us_ecfr_{snap}"
    info = _client().get_collection(coll)
    assert info.status.value == "green"
