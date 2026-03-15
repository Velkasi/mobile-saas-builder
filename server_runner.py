"""
server_runner.py — Script exécuté côté serveur par le laptop via SSH.

Usage (appelé automatiquement par RemoteSSHAgent) :
  python3 server_runner.py \
    --agent code_gen \
    --project-id abc123 \
    --workspace ~/builder-workspace \
    --input ~/builder-workspace/abc123/spec/code_gen_input.json

Ce script est la seule interface entre le laptop et le serveur.
Il charge le payload JSON, instancie l'agent approprié, l'exécute,
et écrit les résultats dans le workspace local du serveur.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# Assurer que le builder est dans le path Python
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv()


def main():
    parser = argparse.ArgumentParser(description="Mobile SaaS Builder — Server Runner")
    parser.add_argument("--agent",      required=True, help="Nom de l'agent à exécuter")
    parser.add_argument("--project-id", required=True, help="ID du projet")
    parser.add_argument("--workspace",  required=True, help="Répertoire workspace sur ce serveur")
    parser.add_argument("--input",      required=True, help="Chemin du fichier JSON d'entrée")
    args = parser.parse_args()

    # ── Charger le payload d'entrée ───────────────────────────────────────
    input_path = Path(args.input).expanduser()
    if not input_path.exists():
        print(f"[server_runner] ERREUR : fichier d'entrée introuvable : {input_path}", file=sys.stderr)
        sys.exit(1)

    with open(input_path) as f:
        state = json.load(f)

    # S'assurer que project_id est dans le state
    state["project_id"] = args.project_id
    state.setdefault("errors", [])
    state.setdefault("generated_files", [])

    # ── Instancier le workspace serveur ───────────────────────────────────
    from builder.workspace import WorkspaceManager
    template_dir = os.getenv("TEMPLATE_DIR", "./template")
    ws = WorkspaceManager(
        project_id=args.project_id,
        base_path=str(Path(args.workspace).expanduser()),
        template_dir=template_dir,
    )

    # ── Router vers l'agent approprié ────────────────────────────────────
    agent_name = args.agent
    print(f"[server_runner] Lancement agent : {agent_name} | projet : {args.project_id}")

    try:
        if agent_name == "code_gen":
            from builder.agents.code_gen import CodeGenAgent
            agent = CodeGenAgent(
                workspace=ws,
                model=os.getenv("CODE_GEN_MODEL", "claude-sonnet-4-5"),
                timeout=int(os.getenv("CLAUDE_CODE_TIMEOUT", "600")),
                max_retries=3,
            )

        elif agent_name == "backend":
            from builder.agents.backend import BackendAgent
            agent = BackendAgent(
                workspace=ws,
                model=os.getenv("CODE_GEN_MODEL", "claude-sonnet-4-5"),
                timeout=int(os.getenv("CLAUDE_CODE_TIMEOUT", "300")),
            )

        elif agent_name == "cicd":
            from builder.agents.cicd import CICDAgent
            agent = CICDAgent(
                workspace=ws,
                github_org=os.getenv("GITHUB_ORG", ""),
                github_token=os.getenv("GITHUB_TOKEN", ""),
            )

        elif agent_name == "test":
            from builder.agents.test_agent import TestAgent
            agent = TestAgent(workspace=ws)

        else:
            print(f"[server_runner] ERREUR : agent inconnu '{agent_name}'", file=sys.stderr)
            sys.exit(1)

        result = agent.run(state)
        print(f"[server_runner] Agent '{agent_name}' terminé — phase : {result.get('current_phase', '?')}")
        sys.exit(0)

    except Exception as e:
        import traceback
        ws.log(agent_name, f"EXCEPTION : {e}\n{traceback.format_exc()}", level="ERROR")
        print(f"[server_runner] EXCEPTION dans '{agent_name}' : {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
