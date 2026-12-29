"""ULTRON CORE: Central Intelligence & Decision Orchestration Facade.

Unifies all modular ULTRON backend subsystems through a single provider-independent coordinator
(preserving existing Groq integration, `ultron.db`, `rag.db`, voice backend, filesystem tool,
and existing UI interfaces — zero monolithic rewrites, zero local models/Ollama):

1. Request understanding (`UltronOrchestrator` + `analyze_cognition`)
2. Context retrieval (Knowledge Graph + memory + RAG + environment twin)
3. Capability selection & role routing
4. Dependency-ordered task planning (`PlanningEngine`)
5. Tool & specialist orchestration (`SpecialistCoordinator`, `WorkflowEngine`)
6. Permission validation (no model-generated request may bypass approval gates)
7. Execution monitoring & persistence (`PersistentTaskManager` + `EventBus`)
8. Result verification (`self_check_response` + `verify_math_expressions` + `ConfidenceEngine`)
9. Diagnostics & predictive health (`SelfDiagnosticEngine`, `PredictiveDiagnostics`, `ProjectAnalyzer`)
10. Research intelligence (`ResearchEngine`, `ResearchTracker`, `WebsiteMonitor`, `analyze_research_conflicts`)
11. Cross-device security foundation (`CrossDeviceAuthManager`)
12. Automated evaluation (`run_evolution_evaluation`)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ultron.core.cognition import analyze_cognition
from ultron.core.cross_device import CrossDeviceAuthManager
from ultron.core.diagnostics import (
    DigitalEnvironmentTwin,
    PredictiveDiagnostics,
    ProjectAnalyzer,
    SelfDiagnosticEngine,
)
from ultron.core.knowledge_graph import KnowledgeGraph
from ultron.core.orchestrator import EventBus, ExecutionDecision, UltronOrchestrator, self_check_response
from ultron.core.planning import ConfidenceEngine, PlanningEngine, TaskPlan, verify_math_expressions
from ultron.core.research_intel import (
    ResearchTracker,
    WebsiteMonitor,
    analyze_research_conflicts,
    classify_academic_source,
    fetch_youtube_transcript,
)
from ultron.core.specialists import SpecialistCoordinator
from ultron.core.task_manager import PersistentTaskManager
from ultron.core.workflows import WorkflowEngine


@dataclass
class CorePlanPacket:
    """Structured end-to-end decision packet produced by `UltronCore.process_request()`."""

    request: str
    decision: dict[str, Any]
    intent_category: str
    emotion_hint: str
    knowledge_context: str = ""
    plan: dict[str, Any] = field(default_factory=dict)
    confidence: dict[str, Any] = field(default_factory=dict)
    requires_approval: bool = False
    approval_steps: list[str] = field(default_factory=list)
    events_emitted: list[str] = field(default_factory=list)
    persisted_task_id: str = ""
    verification: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class UltronCore:
    """Central modular coordinator connecting all ULTRON intelligence and backend subsystems."""

    def __init__(
        self,
        *,
        config: Any,
        memory: Any,
        rag: Any,
        llm: Any,
        events: EventBus | None = None,
        learning: Any = None,
        research: Any = None,
        filesystem_tool: Any = None,
        voice: Any = None,
        request_logger: Any = None,
    ) -> None:
        self.config = config
        self.memory = memory
        self.rag = rag
        self.llm = llm
        self.events = events or EventBus()
        self.learning = learning
        self.research = research
        self.filesystem_tool = filesystem_tool
        self.voice = voice
        self.request_logger = request_logger

        db_path = Path(memory.db_path)
        self.orchestrator = UltronOrchestrator()
        self.kg = KnowledgeGraph(db_path)
        self.planner = PlanningEngine(llm_router=llm)
        self.confidence = ConfidenceEngine()
        self.task_manager = PersistentTaskManager(db_path)
        self.project_analyzer = ProjectAnalyzer()
        self.env_twin = DigitalEnvironmentTwin(db_path)
        self.diagnostics = SelfDiagnosticEngine(
            config=config,
            memory=memory,
            rag=rag,
            llm=llm,
            task_manager=self.task_manager,
            filesystem_tool=filesystem_tool,
            voice=voice,
            request_logger=request_logger,
        )
        self.predictive = PredictiveDiagnostics()
        self.research_tracker = ResearchTracker(db_path)
        self.website_monitor = WebsiteMonitor(db_path, config.web, events=self.events)
        self.workflows = WorkflowEngine(db_path)
        self.cross_device = CrossDeviceAuthManager(db_path)
        self.specialists = SpecialistCoordinator(llm_router=llm)

        # Register safe built-in workflow handlers
        self.workflows.register_handler("system_report", lambda _p: self.diagnostics.run_report())
        self.workflows.register_handler(
            "project_health",
            lambda p: self.project_analyzer.inspect_project(p.get("path", "")),
        )
        self.workflows.register_handler(
            "website_check",
            lambda p: self.website_monitor.check_site(int(p.get("site_id", 0))),
        )

        # Wire KnowledgeGraph into LearningEngine (additive, non-breaking)
        if self.learning is not None and hasattr(self.learning, "attach_knowledge_graph"):
            self.learning.attach_knowledge_graph(self.kg)

    def plan_and_route(
        self,
        user_text: str,
        *,
        history: list[dict[str, str]] | None = None,
        has_active_project: bool = False,
        create_task: bool = False,
        autonomous: bool = False,
    ) -> CorePlanPacket:
        """Run ULTRON CORE's structured pipeline: understand -> recall -> route -> plan -> gate."""
        emitted: list[str] = []
        cog = analyze_cognition(user_text, history=history or [])
        decision: ExecutionDecision = self.orchestrator.decide(
            user_text,
            cog=cog,
            history=history,
            has_active_project=has_active_project,
            autonomous=autonomous,
        )
        self.events.emit(
            "thinking",
            source="ultron_core",
            payload={"capability": decision.primary_capability, "model_role": decision.model_role},
        )
        emitted.append("thinking")

        kg_ctx = self.kg.subgraph_context(user_text, max_edges=8)
        plan: TaskPlan | None = None
        persisted_id = ""
        approval_steps: list[str] = []
        if decision.primary_capability == "automation" or decision.reasoning_effort == "high" or create_task:
            plan = self.planner.create_plan(user_text, context=kg_ctx, use_llm=False)
            approval_steps = list(plan.requires_approval_steps)
            if create_task or decision.primary_capability == "automation":
                task_rec = self.task_manager.create_task(user_text, plan, task_type="goal")
                persisted_id = str(task_rec.get("task_id") or "")
                self.events.emit(
                    "task_execution",
                    source="ultron_core",
                    payload={"goal": user_text[:120], "task_id": persisted_id},
                )
                emitted.append("task_execution")

        conf_assessment = self.confidence.assess(
            deterministic_verified=(decision.primary_capability in {"math", "file_analysis"} and not decision.requires_permission),
            project_grounded=has_active_project and decision.use_rag,
            has_conflicts=bool(self.kg.detect_contradictions(status="open")),
            time_sensitive_unverified=(decision.primary_capability == "research" and not self.config.web.enabled),
        )
        return CorePlanPacket(
            request=user_text,
            decision=decision.to_dict(),
            intent_category=str(getattr(cog, "intent_category", "general") or "general"),
            emotion_hint=str(getattr(cog, "emotion", "neutral") or "neutral"),
            knowledge_context=kg_ctx,
            plan=plan.to_dict() if plan else {},
            confidence=conf_assessment.to_dict(),
            requires_approval=bool(decision.requires_permission or approval_steps),
            approval_steps=approval_steps,
            events_emitted=emitted,
            persisted_task_id=persisted_id,
        )

    def verify_output(
        self,
        response_text: str,
        user_text: str = "",
        *,
        action_name: str = "",
        web_used: bool = False,
        sources: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Verify an answer with math checks, contradiction checks, and evidence-based confidence."""
        sc = self_check_response(response_text, user_text=user_text, action_name=action_name, web_used=web_used)
        math_check = verify_math_expressions(response_text)
        conflicts = analyze_research_conflicts(sources or []) if sources else {"has_conflicts": False, "conflicts": []}
        auth_count = sum(1 for s in (sources or []) if float(s.get("reliability") or 0.0) >= 0.78)
        conf = self.confidence.assess(
            deterministic_verified=(math_check["checked"] > 0 and math_check["ok"]) or action_name in {"math_eval", "system_health"},
            authoritative_sources=auth_count,
            total_sources=len(sources or []),
            has_conflicts=bool(conflicts.get("has_conflicts")),
            self_check_passed=(sc.passed and math_check["ok"]),
        )
        return {
            "passed": sc.passed and math_check["ok"] and not conflicts.get("has_conflicts"),
            "self_check": {
                "passed": sc.passed,
                "certainty": sc.certainty,
                "issues": sc.issues,
                "quality_score": sc.quality_score,
                "quality_flags": sc.quality_flags,
            },
            "math_verification": math_check,
            "source_conflicts": conflicts,
            "confidence": conf.to_dict(),
            "sanitized_text": sc.sanitized_text,
        }

    def ingest_youtube(self, url_or_id: str, *, save_to_learning: bool = False) -> dict[str, Any]:
        """Fetch YouTube caption transcript (clearly labeled transcript-only) and optionally index it."""
        res = fetch_youtube_transcript(url_or_id, self.config.web, events=self.events)
        if res.get("ok") and save_to_learning and self.learning is not None:
            self.learning.learn_text(
                res["transcript"][:16000],
                title=f"YouTube Transcript ({res['video_id']})",
                topic="youtube_transcript",
                kind="learned",
                source_type="youtube_transcript",
                source_url=res["url"],
                verified=False,
                confidence=0.75,
                metadata={"analysis_mode": "transcript_only", "video_id": res["video_id"]},
            )
        return res

    def deep_research(self, query: str, *, mode: str = "general", max_sources: int = 5) -> dict[str, Any]:
        """Single unified deep-research entry point backed by ResearchEngine + ResearchTracker."""
        if self.research is None or not hasattr(self.research, "deep_research"):
            return {"ok": False, "error": "ResearchEngine is not attached to UltronCore."}
        return self.research.deep_research(query, mode=mode, max_sources=max_sources, tracker=self.research_tracker)

    def analyze_academic(self, url: str, title: str = "", snippet: str = "") -> dict[str, Any]:
        return classify_academic_source(url, title=title, snippet=snippet)

    def status_summary(self) -> dict[str, Any]:
        """Return credential-free readiness overview of every ULTRON CORE subsystem."""
        diag = self.diagnostics.run_report()
        pred = self.predictive.analyze(
            diagnostic_report=diag,
            api_logs=self.request_logger.recent(limit=25) if (self.request_logger and hasattr(self.request_logger, "recent")) else None,
            learning_events=self.memory.list_learning_events(limit=20) if hasattr(self.memory, "list_learning_events") else None,
            recurring_errors=self.memory.recurring_error_episodes(min_hits=2, limit=5) if hasattr(self.memory, "recurring_error_episodes") else None,
            memory_pressure_pct=diag.get("metrics", {}).get("ram_percent"),
            disk_free_gb=diag.get("metrics", {}).get("disk_free_gb"),
        )
        prov = str(getattr(self.config.ai, "provider", "unknown")).strip().lower()
        model_attr_map = {
            "groq": "groq_model",
            "openai": "openai_model",
            "gemini": "gemini_model",
            "claude": "claude_model",
            "ollama": "ollama_model",
            "transformers": "transformers_model",
        }
        active_model = str(getattr(self.config.ai, model_attr_map.get(prov, ""), "") or getattr(self.config.ai, "groq_model", ""))
        runtime_status: dict[str, Any] = {}
        try:
            from ultron.core.runtime_info import get_runtime_tracker

            runtime_status = get_runtime_tracker().emit_update_if_stale(self.events)
        except Exception:
            pass
        return {
            "ok": True,
            "core_ready": True,
            "provider": prov,
            "model": active_model,
            "local_models_enabled": False,
            "runtime": runtime_status,
            "knowledge_graph": self.kg.stats(),
            "tasks": {
                "pending": len(self.task_manager.list_tasks(state="pending")),
                "running": len(self.task_manager.list_tasks(state="running")),
                "awaiting_approval": len(self.task_manager.list_tasks(state="awaiting_approval")),
                "failed": len(self.task_manager.list_tasks(state="failed")),
            },
            "research_projects": len(self.research_tracker.list_research()),
            "monitored_websites": len(self.website_monitor.list_sites()),
            "workflows": len(self.workflows.list_workflows()),
            "trusted_devices": len(self.cross_device.list_devices()),
            "env_twin_nodes": len(self.env_twin.list_nodes()),
            "diagnostics_overall": diag["overall_status"],
            "predictive": pred,
            "credentials_exposed": False,
        }
