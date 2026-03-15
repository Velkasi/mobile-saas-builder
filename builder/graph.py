"""
Orchestrateur LangGraph — StateGraph principal du Mobile SaaS Builder.

Séparation laptop / serveur :
  LAPTOP  → Planning, Architecture, Review  (purs appels API Anthropic)
  SERVEUR → Code Gen, Backend, CI/CD, Test  (Claude Code CLI + fichiers)

Les agents serveur sont exécutés via SSH par RemoteSSHAgent.
"""
from __future__ import annotations

import os
from typing import Annotated, Optional
import operator

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.sqlite import SqliteSaver
from typing_extensions import TypedDict

from builder.agents.planning      import PlanningAgent
from builder.agents.architecture  import ArchitectureAgent
from builder.agents.review        import ReviewAgent
from builder.remote               import RemoteSSHAgent, SSHConfig, check_ssh_connection
from builder.workspace            import WorkspaceManager


# ── État partagé ───────────────────────────────────────────────────────────────

class BuildState(TypedDict):
    # Entrée
    project_id: str
    user_prompt: str
    image_paths: list[str]

    # Documents de planification (écrits sur laptop, partagés via SCP)
    product_spec: Optional[dict]
    tech_architecture: Optional[dict]

    # Génération de code (exécuté sur serveur)
    generated_files: Annotated[list[str], operator.add]

    # Review
    review_report: Optional[dict]
    review_cycles: int

    # CI/CD (exécuté sur serveur)
    github_repo_url: Optional[str]

    # Test (exécuté sur serveur)
    test_results: Optional[dict]

    # Contrôle de flux
    current_phase: str
    errors: Annotated[list[str], operator.add]
    requires_human: bool

    # Rapport final
    final_report: Optional[str]


# ── Routing ────────────────────────────────────────────────────────────────────

def route_after_review(state: BuildState) -> str:
    report     = state.get("review_report", {})
    cycles     = state.get("review_cycles", 0)
    max_cycles = int(os.getenv("MAX_REVIEW_CYCLES", "3"))

    if cycles >= max_cycles:
        return "human_required"
    if report.get("approved"):
        return "approved"
    if report.get("critical_issues"):
        return "needs_correction"
    return "approved"


def route_after_test(state: BuildState) -> str:
    results = state.get("test_results", {})
    overall = results.get("overall", "critical_failure")
    if overall == "success":
        return "success"
    if overall == "critical_failure":
        return "critical_failure"
    return "failure"


# ── Fabrique de nœuds ─────────────────────────────────────────────────────────

# ·· Nœuds LAPTOP (API directe) ··············································

def make_planning_node(ws: WorkspaceManager, model: str):
    agent = PlanningAgent(ws, model=model)
    def node(state: BuildState) -> BuildState:
        return agent.run(state)
    return node


def make_architecture_node(ws: WorkspaceManager, model: str):
    agent = ArchitectureAgent(ws, model=model)
    def node(state: BuildState) -> BuildState:
        return agent.run(state)
    return node


def make_review_node(ws: WorkspaceManager, model: str):
    agent = ReviewAgent(ws, model=model)
    def node(state: BuildState) -> BuildState:
        return agent.run(state)
    return node


# ·· Nœuds SERVEUR (SSH) ·····················································

def make_remote_node(
    agent_name: str,
    ssh_config: SSHConfig,
    local_workspace: str,
    timeout: int = 900,
):
    """Crée un nœud LangGraph qui exécute un agent sur le serveur via SSH."""
    remote_agent = RemoteSSHAgent(
        agent_name=agent_name,
        ssh_config=ssh_config,
        local_workspace=local_workspace,
        timeout=timeout,
    )
    def node(state: BuildState) -> BuildState:
        return remote_agent.run(state)
    return node


# ·· Nœud human-in-the-loop ··················································

def human_review_node(state: BuildState) -> BuildState:
    return {**state, "requires_human": True}


def make_finalize_node(ws: WorkspaceManager):
    def node(state: BuildState) -> BuildState:
        import datetime
        spec    = state.get("product_spec", {})
        tests   = state.get("test_results", {})
        files   = state.get("generated_files", [])
        repo    = state.get("github_repo_url", "non configuré")
        errors  = state.get("errors", [])

        ts_ok   = tests.get("typescript", {}).get("success", False)
        expo_ok = tests.get("expo_export", {}).get("success", False)
        now     = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

        report = f"""# Rapport de génération — {spec.get("app_name", "App")}
Généré le : {now}

## Résumé
- {len(files)} fichiers générés/modifiés
- {state.get("review_cycles", 0)} cycle(s) de review
- TypeScript : {"✅ OK" if ts_ok else "⚠️ Erreurs"}
- Build Expo web : {"✅ OK" if expo_ok else "⚠️ Erreurs"}
- Dépôt GitHub : {repo}

## Pour démarrer
```bash
# Sur le serveur :
cd {ws.root}/code
cp .env.example .env
npm install
npx supabase db push
npx expo start
```

## Erreurs rencontrées
{chr(10).join(f"- {e}" for e in errors) if errors else "- Aucune"}
"""
        ws.write_spec("final_report.md", {"content": report}, agent="orchestrator")
        ws.log("orchestrator", "Build terminé")
        return {**state, "final_report": report}
    return node


# ── Construction du graphe ─────────────────────────────────────────────────────

def build_graph(
    workspace: WorkspaceManager,
    # Modèles laptop
    planning_model: str    = "claude-opus-4",
    architecture_model: str = "claude-sonnet-4",
    review_model: str      = "claude-sonnet-4",
    # SSH
    ssh_config: SSHConfig | None = None,
    local_workspace: str   = "./workspace",
    # Timeouts
    code_gen_timeout: int  = 900,
    backend_timeout: int   = 300,
    cicd_timeout: int      = 120,
    test_timeout: int      = 300,
    # Options
    skip_cicd: bool        = False,
    skip_test: bool        = False,
) -> StateGraph:

    if ssh_config is None:
        ssh_config = SSHConfig()

    workflow = StateGraph(BuildState)

    # ── Nœuds laptop ────────────────────────────────────────────────────
    workflow.add_node("planning",     make_planning_node(workspace, planning_model))
    workflow.add_node("architecture", make_architecture_node(workspace, architecture_model))
    workflow.add_node("review",       make_review_node(workspace, review_model))
    workflow.add_node("human_review", human_review_node)
    workflow.add_node("finalize",     make_finalize_node(workspace))

    # ── Nœuds serveur (SSH) ─────────────────────────────────────────────
    workflow.add_node("code_gen", make_remote_node("code_gen", ssh_config, local_workspace, code_gen_timeout))
    workflow.add_node("backend",  make_remote_node("backend",  ssh_config, local_workspace, backend_timeout))

    if not skip_cicd:
        workflow.add_node("cicd", make_remote_node("cicd", ssh_config, local_workspace, cicd_timeout))

    if not skip_test:
        workflow.add_node("test", make_remote_node("test", ssh_config, local_workspace, test_timeout))

    # ── Edges ────────────────────────────────────────────────────────────
    workflow.set_entry_point("planning")
    workflow.add_edge("planning",     "architecture")

    # Architecture → Code Gen + Backend en parallèle (fan-out)
    workflow.add_edge("architecture", "code_gen")
    workflow.add_edge("architecture", "backend")

    # Code Gen + Backend → Review (fan-in)
    workflow.add_edge("code_gen",     "review")
    workflow.add_edge("backend",      "review")

    # Review → routing
    workflow.add_conditional_edges(
        "review",
        route_after_review,
        {
            "approved":         "cicd" if not skip_cicd else ("test" if not skip_test else "finalize"),
            "needs_correction": "code_gen",
            "human_required":   "human_review",
        },
    )

    workflow.add_edge("human_review", "cicd" if not skip_cicd else ("test" if not skip_test else "finalize"))

    if not skip_cicd:
        workflow.add_edge("cicd", "test" if not skip_test else "finalize")

    if not skip_test:
        workflow.add_conditional_edges(
            "test",
            route_after_test,
            {
                "success":          "finalize",
                "failure":          "code_gen",
                "critical_failure": "human_review",
            },
        )

    workflow.add_edge("finalize", END)

    return workflow.compile(
        checkpointer=SqliteSaver.from_conn_string(
            str(workspace.root / "builder_state.db")
        ),
        interrupt_before=["human_review"],
    )
