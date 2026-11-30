"""OpenSearch index for Library records, managed like the Collections index.

One timestamped index behind a read alias and a write alias, from a template
(index_template.json). Documents are routed by organization, as Collections
documents are, and every query filters on it too.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from opensearchpy import OpenSearch

logger = logging.getLogger(__name__)


class LibraryIndexManager:
    INDEX_PREFIX = "madrona-library"
    READ_ALIAS = "madrona-library-read"
    WRITE_ALIAS = "madrona-library-write"
    TEMPLATE_NAME = "madrona-library-template"

    def __init__(self, client: OpenSearch):
        self.client = client
        self.template_path = Path(__file__).parent / "index_template.json"

    def setup(self) -> bool:
        """Create the template, and the index and its aliases if missing.

        An index made from an older template gets the fields added since, so
        documents with them are not rejected (the mapping is strict). Adding a
        field is all OpenSearch allows in place; a changed field needs a new
        index and a reindex.

        Returns True when the index was created now (so it is empty).
        """
        with open(self.template_path) as f:
            template = json.load(f)
        self.client.indices.put_index_template(name=self.TEMPLATE_NAME, body=template)
        for alias in (self.READ_ALIAS, self.WRITE_ALIAS):
            if self.client.indices.exists(index=alias) and not self.client.indices.exists_alias(name=alias):
                # A write before setup made OpenSearch auto-create an index under
                # the alias name; aliasing would fail with an unhelpful 400.
                raise RuntimeError(
                    f"'{alias}' exists as an index, not an alias. Delete it, then reindex "
                    f"the Library catalog."
                )
        if self.client.indices.exists_alias(name=self.READ_ALIAS):
            properties = template["template"]["mappings"]["properties"]
            try:
                self.client.indices.put_mapping(index=self.WRITE_ALIAS, body={"properties": properties})
            except Exception as exc:  # noqa: BLE001 - search keeps working on the fields it has
                logger.error("The Library search index could not take the current mapping (%s). "
                             "Rebuild the Library search index.", exc)
            return False
        index = f"{self.INDEX_PREFIX}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        self.client.indices.create(index=index)
        self.client.indices.update_aliases(body={"actions": [
            {"add": {"index": index, "alias": self.READ_ALIAS}},
            {"add": {"index": index, "alias": self.WRITE_ALIAS}},
        ]})
        logger.info("Created Library search index %s", index)
        return True

    def bulk(self, docs: list[dict], deleted: list[tuple[str, str]], *, refresh: bool = False) -> dict:
        """Index ``docs`` and delete ``deleted`` (record id, organization id) in one request."""
        actions: list[dict] = []
        for doc in docs:
            actions.append({"index": {"_index": self.WRITE_ALIAS, "_id": doc["bib_record_id"],
                                      "routing": doc["organization_id"]}})
            actions.append(doc)
        for record_id, org_id in deleted:
            actions.append({"delete": {"_index": self.WRITE_ALIAS, "_id": record_id, "routing": org_id}})
        if not actions:
            return {"indexed": 0, "deleted": 0, "errors": []}
        response = self.client.bulk(body=actions, refresh=refresh)
        errors = []
        for item in response.get("items", []):
            op, result = next(iter(item.items()))
            # Deleting a document that was never indexed is not an error.
            if "error" in result and not (op == "delete" and result.get("status") == 404):
                errors.append(result["error"])
        return {"indexed": len(docs), "deleted": len(deleted), "errors": errors}

    def delete_organization(self, organization_id: str) -> None:
        self.client.delete_by_query(
            index=self.WRITE_ALIAS, routing=organization_id, refresh=True, conflicts="proceed",
            body={"query": {"term": {"organization_id": organization_id}}},
        )

    def search(self, query: dict, organization_id: str) -> dict:
        return self.client.search(index=self.READ_ALIAS, body=query, routing=organization_id)
