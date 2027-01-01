"""Pydantic request/response models for connector endpoints."""

from __future__ import annotations

from typing import Any

from uuid import UUID

from pydantic import BaseModel


# =============================================================================
# Request models
# =============================================================================


class CreateConnectorInstanceBody(BaseModel):
    organization_id: UUID
    connector_definition_id: UUID
    name: str
    config: dict | None = None


class UpdateConnectorInstanceBody(BaseModel):
    organization_id: UUID | None = None
    name: str | None = None
    config: dict | None = None
    status: str | None = None


class TestSourceBody(BaseModel):
    type: str
    # Allow arbitrary additional config keys (host, port, etc.)
    model_config = {"extra": "allow"}


class ExecuteActionBody(BaseModel):
    parameters: dict | None = None


# =============================================================================
# Response models
# =============================================================================


class ConnectorDefinitionOut(BaseModel):
    connector_definition_id: str
    key: str
    display_name: str
    direction: str | None = None
    implementation_key: str | None = None
    source_type: str | None = None
    version: str | None = None
    category: str | None = None
    config_schema: Any = None
    created_at: str


class ExtractionSchemaResponse(BaseModel):
    definitionKey: str
    extractionSchema: Any = None
    objectSchema: Any = None
    columnMappingSchema: Any = None
    message: str | None = None


class ExtractionSchemaItem(BaseModel):
    definitionKey: str
    displayName: str
    direction: str | None = None
    sourceType: str | None = None
    extractionSchema: Any = None
    objectSchema: Any = None
    columnMappingSchema: Any = None


class ExtractionSchemaListResponse(BaseModel):
    schemas: list[ExtractionSchemaItem]


class ConnectorInstanceOut(BaseModel):
    connector_instance_id: str
    organization_id: str
    connector_definition_id: str
    name: str
    status: str | None = None
    config: Any = None
    direction: str | None = None
    definition_key: str | None = None
    created_at: str


class ConnectorActionsResponse(BaseModel):
    connectorInstanceId: str
    connectorType: str
    sourceType: str | None = None
    actions: list[Any]


class ConnectorActionResultResponse(BaseModel):
    success: bool | None = None
    data: Any = None
    error: Any = None


class ConnectorErrorOut(BaseModel):
    """What a database said when it refused. Sent in a 200 reply."""

    code: str
    message: str
    vendorCode: str | None = None
    retryable: bool


class ConnectorTestResponse(BaseModel):
    ok: bool
    latencyMs: float
    server: dict[str, Any]
    capabilities: dict[str, Any]
    error: ConnectorErrorOut | None = None


class ConnectorCatalogItemOut(BaseModel):
    kind: str
    name: str
    path: list[str]
    objectId: str
    meta: dict[str, Any] | None = None


class ConnectorCatalogResponse(BaseModel):
    sourceId: str
    vendor: str
    items: list[ConnectorCatalogItemOut]
    error: ConnectorErrorOut | None = None


class ConnectorColumnOut(BaseModel):
    name: str
    type: str
    nullable: bool
    nativeType: str | None = None
    primaryKey: bool | None = None
    maxLength: int | None = None


class ConnectorFieldOut(BaseModel):
    """A field of a document collection, read from a sample of documents."""

    name: str
    type: str
    examples: list[Any] | None = None
    presencePct: float | None = None


class ConnectorObjectResponse(BaseModel):
    """A table or view has `columns`, a collection `fields`, a refusal `error`."""

    objectId: str
    kind: str | None = None
    name: str | None = None
    path: list[str] | None = None
    columns: list[ConnectorColumnOut] | None = None
    fields: list[ConnectorFieldOut] | None = None
    primaryKey: list[str] | None = None
    meta: dict[str, Any] | None = None
    error: ConnectorErrorOut | None = None


class ConnectorPreviewResponse(BaseModel):
    """A table or view has `rows`, a collection `docs`, a refusal `error`."""

    objectId: str
    kind: str | None = None
    truncated: bool | None = None
    rows: list[dict[str, Any]] | None = None
    docs: list[dict[str, Any]] | None = None
    meta: dict[str, Any] | None = None
    error: ConnectorErrorOut | None = None
