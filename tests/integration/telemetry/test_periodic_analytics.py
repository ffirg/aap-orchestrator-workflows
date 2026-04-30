"""Integration tests for periodic analytics collection flow.

Validates that:
1. _collect_and_send correctly queries, builds events, and sends them
   through TelemetryClientRegistry.send_event() using a real database.
2. Query functions produce correct SQL against a real PostgreSQL database
   with actual records, soft-delete filtering, and enum handling.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from nexus.agent_orchestrator.models.invocation import Invocation
from nexus.agent_orchestrator.token_manager.models import TokenUsageRecord
from nexus.authz.models import Project
from nexus.core.models import User
from nexus.credentials.models.credential import Credential
from nexus.credentials.models.credential_type import CredentialType
from nexus.telemetry.client import TelemetryClientRegistry
from nexus.telemetry.periodic_collector import _collect_and_send
from nexus.telemetry.queries import (
    query_credential_counts,
    query_execution_counts,
    query_model_usage,
    query_tool_counts,
    query_workflow_counts,
)
from nexus.tool_manager.models.tool import Tool
from nexus.tool_manager.models.tool_provider import ToolProvider
from nexus.tool_manager.models.usage_counter import CounterType, UsageCounter, WindowDuration
from nexus.workflows.models import Workflow, WorkflowVersion
from nexus.workflows.models.execution import Execution, ExecutionStatus


async def _create_invocations_with_tokens(
    session: AsyncSession,
    user: User,
    timestamp: datetime,
    models: list[tuple[str, int, int, int]],
) -> None:
    """Create invocations with linked token usage records.

    Args:
        session: Async database session.
        user: User who owns the invocations.
        timestamp: Request timestamp for token records.
        models: List of (model_name, prompt_tokens, completion_tokens, count) tuples.

    """
    for model_name, prompt_tokens, completion_tokens, count in models:
        for i in range(count):
            inv = Invocation(
                prompt=f"test {model_name} prompt {i}",
                session_id="test-session",
                created_by=user.id,
                model_name=model_name,
            )
            session.add(inv)
            await session.flush()
            session.add(
                TokenUsageRecord(
                    user_id=user.id,
                    token_count=prompt_tokens + completion_tokens,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    invocation_id=inv.id,
                    request_timestamp=timestamp,
                )
            )


async def _create_workflow_with_version(
    session: AsyncSession,
    user: User,
    name: str,
    *,
    is_enabled: bool = True,
    deleted: bool = False,
) -> Workflow:
    """Create a workflow with its initial version."""
    wf = Workflow(
        name=name,
        created_by=user.id,
        is_enabled=is_enabled,
        current_version=1,
    )
    if deleted:
        wf.deleted_at = datetime.now(UTC)
        wf.deleted_by = user.id
    session.add(wf)
    session.add(
        WorkflowVersion(
            workflow_id=wf.id,
            version=1,
            schema_version="1.0.0",
            workflow_definition=_wf_def(name),
            created_by=user.id,
        )
    )
    return wf


class TestPeriodicAnalyticsFlow:
    """Integration test: full periodic collection lifecycle with real database."""

    @pytest.fixture
    def registry_with_mock_client(
        self,
    ) -> tuple[TelemetryClientRegistry, MagicMock]:
        """Create a registry with a mock Segment client.

        Only the external Segment client is mocked - database queries are real.
        """
        registry = TelemetryClientRegistry()
        mock_client = MagicMock()
        registry._client = mock_client
        registry._anonymous_id = "test-anonymous-001"
        registry._entitlement_id = "test-entitlement-001"
        return registry, mock_client

    async def test_collect_and_send_produces_correct_segment_call(
        self,
        test_db_session: AsyncSession,
        test_user: User,
        registry_with_mock_client: tuple[TelemetryClientRegistry, MagicMock],
        mock_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        """Full integration test: insert real data, run collector, verify Segment call."""
        registry, mock_client = registry_with_mock_client

        # Create workflows: 3 enabled, 2 disabled
        for i in range(3):
            await _create_workflow_with_version(test_db_session, test_user, f"enabled-wf-{i}")
        for i in range(2):
            await _create_workflow_with_version(test_db_session, test_user, f"disabled-wf-{i}", is_enabled=False)

        # Create a workflow and version for executions
        exec_wf = await _create_workflow_with_version(test_db_session, test_user, "exec-wf")
        await test_db_session.flush()
        exec_version = (
            await test_db_session.exec(select(WorkflowVersion).where(WorkflowVersion.workflow_id == exec_wf.id))
        ).one()

        # Create executions with various statuses
        now = datetime.now(UTC)
        completed_at = now + timedelta(seconds=60)
        executions = [
            Execution(
                workflow_id=exec_wf.id,
                workflow_version_id=exec_version.id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.COMPLETED,
                created_by=test_user.id,
                completed_at=completed_at,
                input_data={},
            ),
            Execution(
                workflow_id=exec_wf.id,
                workflow_version_id=exec_version.id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.COMPLETED,
                created_by=test_user.id,
                completed_at=completed_at,
                input_data={},
            ),
            Execution(
                workflow_id=exec_wf.id,
                workflow_version_id=exec_version.id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.FAILED,
                created_by=test_user.id,
                completed_at=completed_at,
                input_data={},
            ),
            Execution(
                workflow_id=exec_wf.id,
                workflow_version_id=exec_version.id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.RUNNING,
                created_by=test_user.id,
                input_data={},
            ),
        ]
        test_db_session.add_all(executions)

        # Create invocations with token usage records for model_usage aggregation
        await _create_invocations_with_tokens(
            test_db_session,
            test_user,
            now,
            [("gpt-4", 1000, 500, 3), ("claude-3", 600, 300, 2)],
        )

        await test_db_session.commit()

        # Run the collect_and_send function with real database queries
        await _collect_and_send(mock_session_factory, registry)

        # Verify Segment calls (system_analytics + integration_health)
        assert mock_client.track.call_count == 2
        calls_by_event = {c.kwargs["event"]: c.kwargs for c in mock_client.track.call_args_list}
        call_kwargs = calls_by_event["system_analytics"]

        assert call_kwargs["anonymous_id"] == "test-anonymous-001"
        assert call_kwargs["event"] == "system_analytics"

        props = call_kwargs["properties"]
        assert props["entitlement_id"] == "test-entitlement-001"

        # Verify workflow counts (3 enabled + 2 disabled + 1 exec_wf = 6 total, 4 enabled)
        assert props["workflows"]["total"] == 6
        assert props["workflows"]["enabled"] == 4
        assert props["workflows"]["disabled"] == 2

        # Verify execution counts
        assert props["executions"]["total"] == 4
        assert props["executions"]["completed"] == 2
        assert props["executions"]["failed"] == 1
        assert props["executions"]["running"] == 1

        # No credentials inserted in this test
        assert props["credentials"]["total"] == 0
        assert props["credentials"]["type"] == {}
        assert props["credentials"]["used_in_nodes"] == 0

        assert props["config"]["feature_flags_enabled"] == []

        # Verify tool counts (no usage_counter rows inserted, so all zeros)
        assert props["tools"]["success_count"] == 0
        assert props["tools"]["total_executions"] == 0

        # Verify model usage aggregation
        model_usage = props["model_usage"]
        assert len(model_usage) == 2
        usage_by_model = {m["model"]: m for m in model_usage}
        assert usage_by_model["gpt-4"]["total_prompt_tokens"] == 3000
        assert usage_by_model["gpt-4"]["total_completion_tokens"] == 1500
        assert usage_by_model["gpt-4"]["total_tokens"] == 4500
        assert usage_by_model["gpt-4"]["invocation_count"] == 3
        assert usage_by_model["claude-3"]["total_prompt_tokens"] == 1200
        assert usage_by_model["claude-3"]["total_completion_tokens"] == 600
        assert usage_by_model["claude-3"]["total_tokens"] == 1800
        assert usage_by_model["claude-3"]["invocation_count"] == 2

    async def test_no_state_between_cycles(
        self,
        test_db_session: AsyncSession,
        test_user: User,
        registry_with_mock_client: tuple[TelemetryClientRegistry, MagicMock],
        mock_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        """Each collection cycle is independent — no delta tracking."""
        registry, mock_client = registry_with_mock_client

        # Create some test data
        wf = Workflow(
            name="test-wf",
            created_by=test_user.id,
            is_enabled=True,
            current_version=1,
        )
        test_db_session.add(wf)
        test_db_session.add(
            WorkflowVersion(
                workflow_id=wf.id,
                version=1,
                schema_version="1.0.0",
                workflow_definition=_wf_def("test-wf"),
                created_by=test_user.id,
            )
        )
        await test_db_session.commit()

        # Run twice
        await _collect_and_send(mock_session_factory, registry)
        await _collect_and_send(mock_session_factory, registry)

        # Each cycle sends 2 events (system_analytics + integration_health)
        assert mock_client.track.call_count == 4
        analytics_calls = [c for c in mock_client.track.call_args_list if c.kwargs["event"] == "system_analytics"]
        assert len(analytics_calls) == 2
        assert analytics_calls[0].kwargs["properties"] == analytics_calls[1].kwargs["properties"]

    async def test_empty_database_produces_zero_counts(
        self,
        test_db_session: AsyncSession,
        registry_with_mock_client: tuple[TelemetryClientRegistry, MagicMock],
        mock_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        """Collector handles empty database gracefully."""
        registry, mock_client = registry_with_mock_client

        # No data inserted - database is empty (test_db_session ensures truncation)
        await _collect_and_send(mock_session_factory, registry)

        assert mock_client.track.call_count == 2
        calls_by_event = {c.kwargs["event"]: c.kwargs for c in mock_client.track.call_args_list}
        props = calls_by_event["system_analytics"]["properties"]

        assert props["workflows"]["total"] == 0
        assert props["workflows"]["enabled"] == 0
        assert props["executions"]["total"] == 0
        assert props["credentials"]["total"] == 0
        assert props["credentials"]["type"] == {}
        assert props["tools"]["total_executions"] == 0
        assert props["tools"]["distinct_tools"] == 0
        assert props["model_usage"] == []

    async def test_soft_deleted_records_excluded(
        self,
        test_db_session: AsyncSession,
        test_user: User,
        registry_with_mock_client: tuple[TelemetryClientRegistry, MagicMock],
        mock_session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        """Soft-deleted records are excluded from analytics."""
        registry, mock_client = registry_with_mock_client

        # Create an active workflow
        active_wf = Workflow(
            name="active-wf",
            created_by=test_user.id,
            is_enabled=True,
            current_version=1,
        )
        test_db_session.add(active_wf)
        test_db_session.add(
            WorkflowVersion(
                workflow_id=active_wf.id,
                version=1,
                schema_version="1.0.0",
                workflow_definition=_wf_def("active-wf"),
                created_by=test_user.id,
            )
        )

        # Create a soft-deleted workflow
        deleted_wf = Workflow(
            name="deleted-wf",
            created_by=test_user.id,
            is_enabled=True,
            current_version=1,
            deleted_at=datetime.now(UTC),
            deleted_by=test_user.id,
        )
        test_db_session.add(deleted_wf)
        test_db_session.add(
            WorkflowVersion(
                workflow_id=deleted_wf.id,
                version=1,
                schema_version="1.0.0",
                workflow_definition=_wf_def("deleted-wf"),
                created_by=test_user.id,
            )
        )

        await test_db_session.commit()

        await _collect_and_send(mock_session_factory, registry)

        calls_by_event = {c.kwargs["event"]: c.kwargs for c in mock_client.track.call_args_list}
        props = calls_by_event["system_analytics"]["properties"]

        # Only active records should be counted
        assert props["workflows"]["total"] == 1
        assert props["credentials"]["total"] == 0


# ============================================================================
# Real-DB Query Integration Tests
# ============================================================================


_WF_DEF_TEMPLATE = {
    "schemaVersion": "1.0.0",
    "version": 1,
    "metadata": {"name": "placeholder"},
    "triggers": [{"type": "manual"}],
    "workflow": {"activities": []},
}


def _wf_def(name: str) -> dict[str, object]:
    """Build a minimal workflow definition dict."""
    return {**_WF_DEF_TEMPLATE, "metadata": {"name": name}}


class TestQueryWorkflowCountsRealDB:
    """Integration tests for query_workflow_counts against real PostgreSQL."""

    async def test_empty_database(self, test_db_session: AsyncSession):
        result = await query_workflow_counts(test_db_session)
        assert result.total == 0
        assert result.enabled == 0
        assert result.disabled == 0

    async def test_counts_enabled_and_disabled(self, test_db_session: AsyncSession, test_user: User):
        """Insert workflows with different is_enabled states and verify counts."""
        for i in range(3):
            wf = Workflow(
                name=f"enabled-wf-{i}",
                created_by=test_user.id,
                is_enabled=True,
                current_version=1,
            )
            test_db_session.add(wf)
            test_db_session.add(
                WorkflowVersion(
                    workflow_id=wf.id,
                    version=1,
                    schema_version="1.0.0",
                    workflow_definition=_wf_def(f"enabled-wf-{i}"),
                    created_by=test_user.id,
                )
            )
        for i in range(2):
            wf = Workflow(
                name=f"disabled-wf-{i}",
                created_by=test_user.id,
                is_enabled=False,
                current_version=1,
            )
            test_db_session.add(wf)
            test_db_session.add(
                WorkflowVersion(
                    workflow_id=wf.id,
                    version=1,
                    schema_version="1.0.0",
                    workflow_definition=_wf_def(f"disabled-wf-{i}"),
                    created_by=test_user.id,
                )
            )
        await test_db_session.commit()

        result = await query_workflow_counts(test_db_session)

        assert result.total == 5
        assert result.enabled == 3
        assert result.disabled == 2

    async def test_excludes_soft_deleted_workflows(self, test_db_session: AsyncSession, test_user: User):
        """Soft-deleted workflows must not be counted."""
        wf_active = Workflow(
            name="active-wf",
            created_by=test_user.id,
            is_enabled=True,
            current_version=1,
        )
        test_db_session.add(wf_active)
        test_db_session.add(
            WorkflowVersion(
                workflow_id=wf_active.id,
                version=1,
                schema_version="1.0.0",
                workflow_definition=_wf_def("active-wf"),
                created_by=test_user.id,
            )
        )

        wf_deleted = Workflow(
            name="deleted-wf",
            created_by=test_user.id,
            is_enabled=True,
            current_version=1,
            deleted_at=datetime.now(UTC),
            deleted_by=test_user.id,
        )
        test_db_session.add(wf_deleted)
        test_db_session.add(
            WorkflowVersion(
                workflow_id=wf_deleted.id,
                version=1,
                schema_version="1.0.0",
                workflow_definition=_wf_def("deleted-wf"),
                created_by=test_user.id,
            )
        )
        await test_db_session.commit()

        result = await query_workflow_counts(test_db_session)

        assert result.total == 1
        assert result.enabled == 1


class TestQueryExecutionCountsRealDB:
    """Integration tests for query_execution_counts against real PostgreSQL."""

    async def _get_version_id(self, session: AsyncSession, workflow: Workflow) -> object:
        """Get the first WorkflowVersion id for a workflow."""
        from sqlmodel import select

        return (await session.exec(select(WorkflowVersion.id).where(WorkflowVersion.workflow_id == workflow.id))).one()

    async def test_empty_database(self, test_db_session: AsyncSession):
        result = await query_execution_counts(test_db_session)
        assert result.total == 0
        assert result.avg_duration_seconds == 0.0

    async def test_counts_by_status(
        self,
        test_db_session: AsyncSession,
        test_user: User,
        test_workflow: Workflow,
    ):
        """Insert executions with various statuses and verify group_by."""
        version_id = await self._get_version_id(test_db_session, test_workflow)

        completed_at = datetime.now(UTC) + timedelta(seconds=10)
        executions = [
            Execution(
                workflow_id=test_workflow.id,
                workflow_version_id=version_id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.COMPLETED,
                created_by=test_user.id,
                completed_at=completed_at,
                input_data={},
            ),
            Execution(
                workflow_id=test_workflow.id,
                workflow_version_id=version_id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.COMPLETED,
                created_by=test_user.id,
                completed_at=completed_at,
                input_data={},
            ),
            Execution(
                workflow_id=test_workflow.id,
                workflow_version_id=version_id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.FAILED,
                created_by=test_user.id,
                completed_at=completed_at,
                input_data={},
            ),
            Execution(
                workflow_id=test_workflow.id,
                workflow_version_id=version_id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.RUNNING,
                created_by=test_user.id,
                input_data={},
            ),
            Execution(
                workflow_id=test_workflow.id,
                workflow_version_id=version_id,
                temporal_workflow_id=f"t-{uuid4()}",
                status=ExecutionStatus.PENDING,
                created_by=test_user.id,
                input_data={},
            ),
        ]
        test_db_session.add_all(executions)
        await test_db_session.commit()

        result = await query_execution_counts(test_db_session)

        assert result.total == 5
        assert result.completed == 2
        assert result.failed == 1
        assert result.running == 1
        assert result.pending == 1

    async def test_avg_duration_calculation(
        self,
        test_db_session: AsyncSession,
        test_user: User,
        test_workflow: Workflow,
    ):
        """Verify avg_duration_seconds from completed_at - created_at."""
        from sqlalchemy import update

        version_id = await self._get_version_id(test_db_session, test_workflow)

        now = datetime.now(UTC)
        # Two completed executions: 60s and 120s duration
        exec1 = Execution(
            workflow_id=test_workflow.id,
            workflow_version_id=version_id,
            temporal_workflow_id=f"t-{uuid4()}",
            status=ExecutionStatus.COMPLETED,
            created_by=test_user.id,
            input_data={},
            completed_at=now + timedelta(seconds=60),
        )
        exec2 = Execution(
            workflow_id=test_workflow.id,
            workflow_version_id=version_id,
            temporal_workflow_id=f"t-{uuid4()}",
            status=ExecutionStatus.COMPLETED,
            created_by=test_user.id,
            input_data={},
            completed_at=now + timedelta(seconds=120),
        )
        test_db_session.add_all([exec1, exec2])
        await test_db_session.flush()

        # Update created_at to `now` so durations are 60s and 120s
        await test_db_session.execute(update(Execution).where(Execution.id == exec1.id).values(created_at=now))  # type: ignore[arg-type]
        await test_db_session.execute(update(Execution).where(Execution.id == exec2.id).values(created_at=now))  # type: ignore[arg-type]
        await test_db_session.commit()

        result = await query_execution_counts(test_db_session)

        # avg of 60 and 120 = 90
        assert result.avg_duration_seconds == pytest.approx(90.0, abs=1.0)


class TestQueryModelUsageRealDB:
    """Integration tests for query_model_usage against real PostgreSQL."""

    async def test_empty_database(self, test_db_session: AsyncSession):
        result = await query_model_usage(test_db_session)
        assert result == []

    async def test_aggregates_by_model(self, test_db_session: AsyncSession, test_user: User):
        """Insert invocations with token records and verify aggregation by model."""
        now = datetime.now(UTC)

        # Create 2 invocations for gpt-4
        for i in range(2):
            inv = Invocation(
                prompt=f"gpt4 prompt {i}",
                session_id="test-session",
                created_by=test_user.id,
                model_name="gpt-4",
            )
            test_db_session.add(inv)
            await test_db_session.flush()
            test_db_session.add(
                TokenUsageRecord(
                    user_id=test_user.id,
                    token_count=1500,
                    prompt_tokens=1000,
                    completion_tokens=500,
                    invocation_id=inv.id,
                    request_timestamp=now,
                )
            )

        # Create 1 invocation for claude-3
        inv = Invocation(
            prompt="claude prompt",
            session_id="test-session",
            created_by=test_user.id,
            model_name="claude-3",
        )
        test_db_session.add(inv)
        await test_db_session.flush()
        test_db_session.add(
            TokenUsageRecord(
                user_id=test_user.id,
                token_count=900,
                prompt_tokens=600,
                completion_tokens=300,
                invocation_id=inv.id,
                request_timestamp=now,
            )
        )

        await test_db_session.commit()

        result = await query_model_usage(test_db_session)

        assert len(result) == 2
        usage_by_model = {m.model: m for m in result}
        assert usage_by_model["gpt-4"].total_prompt_tokens == 2000
        assert usage_by_model["gpt-4"].total_completion_tokens == 1000
        assert usage_by_model["gpt-4"].total_tokens == 3000
        assert usage_by_model["gpt-4"].invocation_count == 2
        assert usage_by_model["claude-3"].total_prompt_tokens == 600
        assert usage_by_model["claude-3"].total_completion_tokens == 300
        assert usage_by_model["claude-3"].total_tokens == 900
        assert usage_by_model["claude-3"].invocation_count == 1

    async def test_excludes_records_without_actual_tokens(self, test_db_session: AsyncSession, test_user: User):
        """Records without post-LLM actual tokens (pre-LLM estimates only) are excluded."""
        now = datetime.now(UTC)

        inv = Invocation(
            prompt="in-flight prompt",
            session_id="test-session",
            created_by=test_user.id,
            model_name="gpt-4",
        )
        test_db_session.add(inv)
        await test_db_session.flush()
        # Pre-LLM record: only estimated tokens, no prompt_tokens
        test_db_session.add(
            TokenUsageRecord(
                user_id=test_user.id,
                token_count=500,
                estimated_input_tokens=500,
                invocation_id=inv.id,
                request_timestamp=now,
            )
        )
        await test_db_session.commit()

        result = await query_model_usage(test_db_session)

        assert result == []

    async def test_excludes_records_without_model_name(self, test_db_session: AsyncSession, test_user: User):
        """Invocations without a model_name are excluded from aggregation."""
        now = datetime.now(UTC)

        inv = Invocation(
            prompt="no model prompt",
            session_id="test-session",
            created_by=test_user.id,
            model_name=None,
        )
        test_db_session.add(inv)
        await test_db_session.flush()
        test_db_session.add(
            TokenUsageRecord(
                user_id=test_user.id,
                token_count=1500,
                prompt_tokens=1000,
                completion_tokens=500,
                invocation_id=inv.id,
                request_timestamp=now,
            )
        )
        await test_db_session.commit()

        result = await query_model_usage(test_db_session)

        assert result == []


class TestQueryToolCountsRealDB:
    """Integration tests for query_tool_counts against real PostgreSQL."""

    async def test_empty_database(self, test_db_session: AsyncSession):
        result = await query_tool_counts(test_db_session)
        assert result.success_count == 0
        assert result.error_count == 0
        assert result.timeout_count == 0
        assert result.distinct_tools == 0
        assert result.total_executions == 0

    async def test_counts_from_usage_counters(
        self, test_db_session: AsyncSession, test_user: User, test_tool_provider: ToolProvider
    ):
        """Insert usage_counter rows and verify aggregation."""
        now = datetime.now(UTC)

        tool_1 = Tool(
            name="tool-1", provider_id=test_tool_provider.id, namespaced_name="test::tool1", created_by=test_user.id
        )
        tool_2 = Tool(
            name="tool-2", provider_id=test_tool_provider.id, namespaced_name="test::tool2", created_by=test_user.id
        )
        test_db_session.add_all([tool_1, tool_2])
        await test_db_session.flush()

        counters = [
            UsageCounter(
                counter_type=CounterType.TOOL,
                tool_id=tool_1.id,
                time_window="2026-04-09-14",
                window_duration=WindowDuration.HOUR,
                request_count=10,
                success_count=8,
                error_count=1,
                timeout_count=1,
                total_duration_ms=5000,
                window_start=now,
                window_end=now + timedelta(hours=1),
                created_by=test_user.id,
            ),
            UsageCounter(
                counter_type=CounterType.TOOL,
                tool_id=tool_2.id,
                time_window="2026-04-09-14",
                window_duration=WindowDuration.HOUR,
                request_count=5,
                success_count=4,
                error_count=1,
                timeout_count=0,
                total_duration_ms=2000,
                window_start=now,
                window_end=now + timedelta(hours=1),
                created_by=test_user.id,
            ),
        ]
        test_db_session.add_all(counters)
        await test_db_session.commit()

        result = await query_tool_counts(test_db_session)

        assert result.success_count == 12
        assert result.error_count == 2
        assert result.timeout_count == 1
        assert result.distinct_tools == 2
        assert result.total_executions == 15

    async def test_excludes_non_tool_counter_types(
        self, test_db_session: AsyncSession, test_user: User, test_tool_provider: ToolProvider
    ):
        """Only counter_type='tool' rows should be included."""
        now = datetime.now(UTC)

        # Provider counter — should be excluded
        test_db_session.add(
            UsageCounter(
                counter_type=CounterType.PROVIDER,
                provider_id=test_tool_provider.id,
                time_window="2026-04-09-14",
                window_duration=WindowDuration.HOUR,
                request_count=100,
                success_count=90,
                error_count=10,
                timeout_count=0,
                total_duration_ms=50000,
                window_start=now,
                window_end=now + timedelta(hours=1),
                created_by=test_user.id,
            )
        )
        await test_db_session.commit()

        result = await query_tool_counts(test_db_session)

        assert result.total_executions == 0
        assert result.distinct_tools == 0


class TestQueryCredentialCountsRealDB:
    """Integration tests for query_credential_counts against real PostgreSQL."""

    async def _create_credential_type(
        self,
        session: AsyncSession,
        name: str,
        auth_type: str,
    ) -> CredentialType:
        """Create a credential type with the given auth_type in injectors."""
        ct = CredentialType(
            name=name,
            description=f"Test {name}",
            inputs={"fields": [], "required": []},
            injectors={"extra_vars": {"auth_type": auth_type}, "env": {}, "file": {}},
            managed=True,
        )
        session.add(ct)
        await session.flush()
        return ct

    async def test_counts_by_type(self, test_db_session: AsyncSession, test_user: User):
        """Insert credentials with different types and verify grouped counts."""
        # Use unique names to avoid conflicts with pre-seeded credential types
        suffix = uuid4().hex[:6]
        bearer_type = await self._create_credential_type(test_db_session, f"Bearer-{suffix}", "bearer")
        api_key_type = await self._create_credential_type(test_db_session, f"LLM-Provider-{suffix}", "api_key")
        project = Project(name=f"tel-test-{uuid4().hex[:8]}", description="Telemetry test")
        test_db_session.add(project)
        await test_db_session.flush()

        for i in range(3):
            test_db_session.add(
                Credential(
                    name=f"bearer-cred-{i}",
                    credential_type_id=bearer_type.id,
                    project_id=project.id,
                    created_by=test_user.id,
                )
            )
        for i in range(2):
            test_db_session.add(
                Credential(
                    name=f"api-key-cred-{i}",
                    credential_type_id=api_key_type.id,
                    project_id=project.id,
                    created_by=test_user.id,
                )
            )
        await test_db_session.commit()

        result = await query_credential_counts(test_db_session)

        # There may be pre-seeded credentials; check that ours are counted correctly
        assert result.total >= 5
        assert result.type[f"Bearer-{suffix}"] == 3
        assert result.type[f"LLM-Provider-{suffix}"] == 2

    async def test_used_in_nodes_counts_distinct_credentials(self, test_db_session: AsyncSession, test_user: User):
        """Credentials referenced in workflow nodes are counted as used_in_nodes."""
        cred_id_1 = str(uuid4())
        cred_id_2 = str(uuid4())
        project = Project(name=f"tel-test-{uuid4().hex[:8]}", description="Telemetry test")
        test_db_session.add(project)
        await test_db_session.flush()

        # Create a workflow with two nodes referencing different credentials
        workflow = Workflow(
            name=f"wf-cred-test-{uuid4().hex[:8]}",
            description="test",
            current_version=1,
            is_enabled=True,
            project_id=project.id,
            created_by=test_user.id,
        )
        test_db_session.add(workflow)
        await test_db_session.flush()

        definition = {
            "schema_version": "2.0.0",
            "triggers": [{"id": "trigger_manual", "type": "manual_trigger", "config": {"inputs": {}}}],
            "nodes": [
                {"id": "node_1", "type": "agentic", "config": {"credential_id": cred_id_1}},
                {"id": "node_2", "type": "http_request", "config": {"credential_id": cred_id_2}},
                {"id": "node_3", "type": "script", "config": {"code": "print('hi')"}},
            ],
            "edges": [
                {"from": "trigger_manual", "to": "node_1"},
                {"from": "node_1", "to": "node_2"},
                {"from": "node_2", "to": "node_3"},
            ],
        }
        version = WorkflowVersion(
            workflow_id=workflow.id,
            version=1,
            schema_version="2.0.0",
            workflow_definition=definition,
            created_by=test_user.id,
        )
        test_db_session.add(version)
        await test_db_session.commit()

        result = await query_credential_counts(test_db_session)

        assert result.used_in_nodes == 2

    async def test_used_in_nodes_deduplicates_same_credential(self, test_db_session: AsyncSession, test_user: User):
        """Same credential_id used in multiple nodes/workflows counts once."""
        cred_id = str(uuid4())
        project = Project(name=f"tel-test-{uuid4().hex[:8]}", description="Telemetry test")
        test_db_session.add(project)
        await test_db_session.flush()

        # Two workflows, both referencing the same credential
        for i in range(2):
            workflow = Workflow(
                name=f"wf-dedup-{i}-{uuid4().hex[:8]}",
                description="test",
                current_version=1,
                is_enabled=True,
                project_id=project.id,
                created_by=test_user.id,
            )
            test_db_session.add(workflow)
            await test_db_session.flush()

            definition = {
                "schema_version": "2.0.0",
                "triggers": [{"id": "trigger_manual", "type": "manual_trigger", "config": {"inputs": {}}}],
                "nodes": [
                    {"id": "node_1", "type": "agentic", "config": {"credential_id": cred_id}},
                ],
                "edges": [{"from": "trigger_manual", "to": "node_1"}],
            }
            version = WorkflowVersion(
                workflow_id=workflow.id,
                version=1,
                schema_version="2.0.0",
                workflow_definition=definition,
                created_by=test_user.id,
            )
            test_db_session.add(version)

        await test_db_session.commit()

        result = await query_credential_counts(test_db_session)

        assert result.used_in_nodes == 1

    async def test_used_in_nodes_excludes_deleted_workflows(self, test_db_session: AsyncSession, test_user: User):
        """Soft-deleted workflows should not contribute to used_in_nodes."""
        cred_id = str(uuid4())
        project = Project(name=f"tel-test-{uuid4().hex[:8]}", description="Telemetry test")
        test_db_session.add(project)
        await test_db_session.flush()

        workflow = Workflow(
            name=f"wf-deleted-{uuid4().hex[:8]}",
            description="test",
            current_version=1,
            is_enabled=True,
            project_id=project.id,
            created_by=test_user.id,
        )
        workflow.soft_delete(test_user.id)
        test_db_session.add(workflow)
        await test_db_session.flush()

        definition = {
            "schema_version": "2.0.0",
            "triggers": [{"id": "trigger_manual", "type": "manual_trigger", "config": {"inputs": {}}}],
            "nodes": [
                {"id": "node_1", "type": "agentic", "config": {"credential_id": cred_id}},
            ],
            "edges": [{"from": "trigger_manual", "to": "node_1"}],
        }
        version = WorkflowVersion(
            workflow_id=workflow.id,
            version=1,
            schema_version="2.0.0",
            workflow_definition=definition,
            created_by=test_user.id,
        )
        test_db_session.add(version)
        await test_db_session.commit()

        result = await query_credential_counts(test_db_session)

        assert result.used_in_nodes == 0
