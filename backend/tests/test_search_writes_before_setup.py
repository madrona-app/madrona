"""A document written before its search index is set up.

OpenSearch makes an index for any name it is sent. Made under the alias's own
name, it stops the alias from ever being made, and search stays broken until
somebody deletes it by hand.
"""

import os
from unittest.mock import MagicMock

import pytest

from app.search.collections.index_manager import CollectionsIndexManager
from app.search.media.index_manager import MediaIndexManager

HOSTS = os.environ.get("LIBRARY_SEARCH_TEST_OPENSEARCH")


def _write(client, kind: str) -> None:
    if kind == "object":
        CollectionsIndexManager(client).index_document({"object_id": "1", "organization_id": "1"})
    elif kind == "embedding":
        CollectionsIndexManager(client).update_document_partial("1", "1", {"title": "A vase"})
    else:
        MediaIndexManager(client).index_document({"title": "A vase"}, "1")


@pytest.mark.parametrize("kind", ["object", "embedding", "media"])
def test_each_write_asks_for_the_alias(kind):
    client = MagicMock()
    _write(client, kind)
    ((call),) = client.method_calls
    assert call.kwargs["require_alias"] is True


@pytest.mark.skipif(not HOSTS, reason="set LIBRARY_SEARCH_TEST_OPENSEARCH to a disposable OpenSearch")
@pytest.mark.parametrize("kind, manager", [
    ("object", CollectionsIndexManager), ("embedding", CollectionsIndexManager), ("media", MediaIndexManager),
])
def test_it_is_refused_and_setup_still_works(kind, manager):
    from opensearchpy import OpenSearch
    from opensearchpy.exceptions import NotFoundError

    client = OpenSearch(hosts=[HOSTS])
    everything = "madrona-media-*,madrona-collections-*"

    def clear():
        for name in client.indices.get(index=everything, ignore_unavailable=True):
            client.indices.delete(index=name)

    clear()
    try:
        with pytest.raises(NotFoundError):
            _write(client, kind)
        assert not client.indices.get(index=everything, ignore_unavailable=True)
        manager(client).setup()
        if kind != "embedding":
            _write(client, kind)
    finally:
        clear()
