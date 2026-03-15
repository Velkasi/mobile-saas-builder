"""
Test Agent — Valide localement que le projet compile correctement.
Moteur : exécution de commandes (aucun LLM).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from builder.workspace import WorkspaceManager


class TestAgent:
    def __init__(self, workspace: WorkspaceManager):
        self.workspace = workspace

    def run(self, state: dict) -> dict:
        self.workspace.log("test_agent", "Démarrage de la validation locale")
        code_dir = str(self.workspace.code_path)
        results: dict = {}

        # 1. npm install
        results["npm_install"] = self._run("npm install --legacy-peer-deps", code_dir, timeout=120)

        # 2. TypeScript check
        results["typescript"] = self._run("npx tsc --noEmit", code_dir, timeout=60)

        # 3. ESLint
        results["lint"] = self._run("npx eslint src/ --max-warnings=20", code_dir, timeout=60)

        # 4. Expo export (compile check)
        results["expo_export"] = self._run(
            "npx expo export --platform web --output-dir /tmp/expo-build-check",
            code_dir,
            timeout=180,
        )

        # Évaluer le succès global
        ts_ok    = results["typescript"]["returncode"] == 0
        expo_ok  = results["expo_export"]["returncode"] == 0
        npm_ok   = results["npm_install"]["returncode"] == 0

        results["overall"] = "success" if (npm_ok and ts_ok and expo_ok) else \
                             "failure"  if (ts_ok or expo_ok) else \
                             "critical_failure"

        results["typescript_errors"] = self._count_ts_errors(results["typescript"]["output"])

        self.workspace.write_spec("test_results.json", results, agent="test_agent")
        self.workspace.log(
            "test_agent",
            f"Tests terminés — TypeScript : {'✓' if ts_ok else '✗'} | "
            f"Expo : {'✓' if expo_ok else '✗'} | "
            f"Statut : {results['overall']}"
        )

        return {**state, "test_results": results, "current_phase": "finalize"}

    def _run(self, cmd: str, cwd: str, timeout: int = 60) -> dict:
        try:
            result = subprocess.run(
                cmd,
                shell=True,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return {
                "returncode": result.returncode,
                "output": (result.stdout + result.stderr)[:2000],
                "success": result.returncode == 0,
            }
        except subprocess.TimeoutExpired:
            return {"returncode": -1, "output": f"Timeout après {timeout}s", "success": False}
        except Exception as e:
            return {"returncode": -1, "output": str(e), "success": False}

    @staticmethod
    def _count_ts_errors(output: str) -> int:
        return output.lower().count("error ts")
