"""
Review Agent — Analyse le code généré via API Anthropic directe.
Modèle : Claude Sonnet 4
"""
from __future__ import annotations

import json
from pathlib import Path

from anthropic import Anthropic

from builder.workspace import WorkspaceManager


SYSTEM_PROMPT = """
Tu es un senior engineer expert en React Native, TypeScript et Supabase.
Tu effectues une code review automatisée d'un projet généré par des agents IA.
Réponds UNIQUEMENT avec un objet JSON valide.
""".strip()


class ReviewAgent:
    def __init__(self, workspace: WorkspaceManager, model: str = "claude-sonnet-4"):
        self.workspace = workspace
        self.model = model
        self.client = Anthropic()

    def run(self, state: dict) -> dict:
        cycle = state.get("review_cycles", 0) + 1
        self.workspace.log("review_agent", f"Cycle de review #{cycle}")

        arch = state["tech_architecture"]
        spec = state["product_spec"]
        project_files = self._collect_relevant_files()

        prompt = self._build_prompt(arch, spec, project_files, state.get("generated_files", []))

        response = self.client.messages.create(
            model=self.model,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )

        raw = response.content[0].text.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]

        report = json.loads(raw)
        report["cycle"] = cycle

        # Sauvegarder dans l'historique
        self.workspace.write_spec(f"review_history/review_{cycle:03d}.json", report, agent="review_agent")
        self.workspace.write_spec("review_report.json", report, agent="review_agent")

        self.workspace.log(
            "review_agent",
            f"Review #{cycle} : score={report.get('score', 0)}, approved={report.get('approved', False)}, "
            f"critical={len(report.get('critical_issues', []))}"
        )

        return {**state, "review_report": report, "review_cycles": cycle}

    def _collect_relevant_files(self) -> dict[str, str]:
        """Lit les fichiers générés pour les inclure dans la review."""
        files: dict[str, str] = {}
        code_path = self.workspace.code_path
        patterns = [
            "src/screens/*.tsx",
            "src/components/app/*.tsx",
            "src/hooks/app/*.ts",
            "src/services/app/*.ts",
            "src/types/*.ts",
            "src/navigation/AppNavigator.tsx",
            "supabase/migrations/*.sql",
        ]
        for pattern in patterns:
            for path in code_path.glob(pattern):
                rel = str(path.relative_to(code_path))
                try:
                    content = path.read_text(encoding="utf-8")
                    files[rel] = content[:3000]  # Limiter pour éviter context overflow
                except Exception:
                    pass
        return files

    def _build_prompt(self, arch: dict, spec: dict, files: dict, generated: list[str]) -> str:
        files_section = "\n\n".join(
            f"=== {path} ===\n{content}"
            for path, content in list(files.items())[:15]  # Max 15 fichiers
        )
        expected_screens = arch.get("screens_to_create", [])
        expected_components = arch.get("components_to_create", [])
        tables = [t["name"] for t in arch["database"]["tables"]]

        return f"""
Effectue une code review du projet React Native / Supabase généré.

ARCHITECTURE ATTENDUE :
- Écrans à créer : {expected_screens}
- Composants à créer : {expected_components}
- Tables DB : {tables}
- Fichiers modifiés : {generated}

FICHIERS GÉNÉRÉS :
{files_section}

Vérifie les points suivants et réponds avec ce JSON :
{{
  "approved": true|false,
  "score": 0-100,
  "critical_issues": [
    {{
      "file": "path/to/file.tsx",
      "issue": "description du problème",
      "fix_instruction": "instruction précise pour corriger"
    }}
  ],
  "warnings": [
    {{
      "file": "path/to/file.tsx",
      "issue": "description"
    }}
  ],
  "missing_files": ["liste des fichiers attendus mais absents"],
  "summary": "résumé en 1-2 phrases"
}}

Checklist de review :
□ Tous les écrans attendus sont présents
□ Les imports font référence à des fichiers existants
□ Pas de 'any' TypeScript critique
□ Les appels Supabase utilisent le bon client
□ La navigation inclut tous les nouveaux écrans
□ Les migrations SQL couvrent toutes les tables
□ Pas de secrets hardcodés
□ Les états loading/error sont gérés

`approved: true` uniquement si score >= 70 et critical_issues est vide.
""".strip()
