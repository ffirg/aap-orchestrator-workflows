"""Validation class for V2 workflow definitions.

This module provides a validator class for workflow definitions,
metadata, and structure validation. The JSON schema files under
``src/nexus/schemas/workflows/v2/`` are resolved on demand via a
registry retrieve callback and cached for the lifetime of the process.
"""

import json
from functools import lru_cache
from typing import Any

import jsonschema
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from nexus.core.exceptions import SafeValueError
from nexus.schemas import SCHEMA_DIR
from nexus.workflows.workflow_engine.graph_backend import InMemoryGraphBackend

_SCHEMA_DIR = SCHEMA_DIR / "workflows" / "v2"
_BASE_URI = "https://automation-nexus.io/schemas/workflows/v2/"
_FEEDBACK_PORTS: frozenset[str] = frozenset({"iterate"})


def _retrieve_schema(uri: str) -> Resource:
    relative = uri.removeprefix(_BASE_URI)
    path = (_SCHEMA_DIR / relative).resolve()
    if not path.is_relative_to(_SCHEMA_DIR.resolve()):
        msg = f"Schema URI resolves outside schema directory: {uri}"
        raise SafeValueError(msg)
    schema = json.loads(path.read_text())
    return Resource.from_contents(schema, default_specification=DRAFT202012)


@lru_cache(maxsize=1)
def _get_validator() -> jsonschema.Draft202012Validator:
    main_schema = json.loads((_SCHEMA_DIR / "workflow_definition.schema.json").read_text())
    common_schema = json.loads((_SCHEMA_DIR / "common-definitions.schema.json").read_text())

    registry: Registry = Registry(retrieve=_retrieve_schema).with_resources(  # type: ignore[call-arg]
        [
            (
                _BASE_URI + "common-definitions.schema.json",
                Resource.from_contents(common_schema, default_specification=DRAFT202012),
            ),
        ]
    )
    return jsonschema.Draft202012Validator(main_schema, registry=registry)


class WorkflowValidator:
    """Validator for V2 workflows and metadata.

    This class provides validation methods for workflow definitions and metadata.
    The main entry point is validate_workflow_definition() which runs all checks.
    """

    def validate_workflow_definition(self, workflow_definition: dict[str, Any]) -> None:
        """Run all validation checks on workflow definition.

        This is the main validation entry point that calls all individual
        validation methods for workflow structure.

        Args:
            workflow_definition: Workflow definition dictionary to validate

        Raises:
            SafeValueError: If schema_version is not 2.0.0 or required fields are missing

        """
        self._validate_schema_version(workflow_definition)
        self._validate_required_fields(workflow_definition)
        self._validate_against_schema(workflow_definition)
        self._validate_graph_structure(workflow_definition)

    def validate_workflow_name(self, name: str) -> None:
        """Validate workflow name is not empty.

        Args:
            name: Workflow name to validate

        Raises:
            SafeValueError: If name is empty

        """
        if not name:
            msg = "Workflow name cannot be empty"
            raise SafeValueError(msg)

    def _validate_schema_version(self, workflow_definition: dict[str, Any]) -> None:
        """Validate schema version is 2.0.0.

        Args:
            workflow_definition: Workflow definition dictionary

        Raises:
            SafeValueError: If schema_version is not 2.0.0

        """
        schema_version = workflow_definition.get("schema_version")
        if schema_version != "2.0.0":
            msg = (
                f"Unsupported schema_version: {schema_version}. Only V2 workflows (schema_version=2.0.0) are supported."
            )
            raise SafeValueError(msg)

    def _validate_required_fields(self, workflow_definition: dict[str, Any]) -> None:
        """Validate required fields are present.

        Args:
            workflow_definition: Workflow definition dictionary

        Raises:
            SafeValueError: If required fields are missing

        """
        if "triggers" not in workflow_definition:
            msg = "V2 workflow must have 'triggers' field"
            raise SafeValueError(msg)

        if "nodes" not in workflow_definition:
            msg = "V2 workflow must have 'nodes' field"
            raise SafeValueError(msg)

        if "edges" not in workflow_definition:
            msg = "V2 workflow must have 'edges' field"
            raise SafeValueError(msg)

    def _validate_against_schema(self, workflow_definition: dict[str, Any]) -> None:
        errors = list(_get_validator().iter_errors(workflow_definition))
        if not errors:
            return
        details: list[str] = []
        for error in errors:
            path = ".".join(str(p) for p in error.absolute_path)
            details.append(f"{path}: {error.message}" if path else error.message)
        msg = f"Workflow definition schema validation failed: {'; '.join(details)}"
        raise SafeValueError(msg)

    def _validate_graph_structure(self, workflow_definition: dict[str, Any]) -> None:
        node_ids: set[str] = set()
        for item in (*workflow_definition.get("triggers", []), *workflow_definition.get("nodes", [])):
            nid = item.get("id")
            if nid is not None:
                node_ids.add(nid)

        for edge in workflow_definition.get("edges", []):
            src, dst = edge["from"], edge["to"]
            if src not in node_ids:
                msg = f"Edge references non-existent node '{src}'"
                raise SafeValueError(msg)
            if dst not in node_ids:
                msg = f"Edge references non-existent node '{dst}'"
                raise SafeValueError(msg)

        backend = InMemoryGraphBackend()
        for nid in node_ids:
            backend.add_node(nid, {})
        for edge in workflow_definition.get("edges", []):
            if edge.get("to_port") in _FEEDBACK_PORTS:
                continue
            backend.add_edge(edge["from"], edge["to"])

        cycles = backend.find_cycles()
        if cycles:
            cycle_desc = " -> ".join([*cycles[0], cycles[0][0]])
            msg = f"Workflow definition contains a cycle: {cycle_desc}"
            raise SafeValueError(msg)
