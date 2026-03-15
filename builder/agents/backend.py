"""
Backend Agent — Génère les migrations Supabase via Claude Code CLI.
Moteur : subprocess vers `claude --print`
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from builder.workspace import WorkspaceManager


class BackendAgent:
    def __init__(
        self,
        workspace: WorkspaceManager,
        model: str = "claude-sonnet-4-5",
        timeout: int = 300,
    ):
        self.workspace = workspace
        self.model = model
        self.timeout = timeout

    def run(self, state: dict) -> dict:
        self.workspace.log("backend_agent", "Génération du schéma Supabase")
        arch = state["tech_architecture"]
        spec = state["product_spec"]
        proj_dir = self.workspace.code_path

        prompt = self._build_prompt(arch, spec)

        result = subprocess.run(
            ["claude", "--model", self.model, "--print", "--max-turns", "8", prompt],
            cwd=str(proj_dir),
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )

        if result.returncode != 0:
            self.workspace.log("backend_agent", f"Erreur Claude Code : {result.stderr[:300]}", level="ERROR")
            state["errors"].append(f"backend_agent: {result.stderr[:200]}")
        else:
            self.workspace.log("backend_agent", "Migrations Supabase générées")

        return {**state, "current_phase": "review"}

    def _build_prompt(self, arch: dict, spec: dict) -> str:
        tables = arch["database"]["tables"]
        migrations_order = arch["database"].get("migrations_order", [t["name"] for t in tables])

        tables_json = json.dumps(tables, indent=2, ensure_ascii=False)

        return f"""
Tu travailles sur un projet Supabase/Expo dans le répertoire courant.
Le dossier supabase/migrations/ existe déjà.

TÂCHE : Génère tous les fichiers de migration SQL pour Supabase.

TABLES À CRÉER (dans cet ordre) :
Ordre de migration : {migrations_order}

Définition complète des tables :
{tables_json}

INSTRUCTIONS :

1. Pour chaque table dans l'ordre de migration, crée un fichier :
   supabase/migrations/00{'{N}'}_{'{table_name}'}.sql
   où N commence à 1 (ex: 001_profiles.sql, 002_tasks.sql)

2. Chaque fichier de migration doit contenir :
   - CREATE TABLE IF NOT EXISTS avec toutes les colonnes
   - Les contraintes (NOT NULL, DEFAULT, FOREIGN KEY)
   - ALTER TABLE ENABLE ROW LEVEL SECURITY
   - Les politiques RLS définies dans la spec

3. La table `profiles` doit :
   - Référencer auth.users(id) ON DELETE CASCADE
   - Avoir un trigger pour créer automatiquement un profil à l'inscription

4. Crée supabase/seed.sql avec :
   - Un commentaire expliquant comment utiliser le seed
   - Des données de test commentées (pour ne pas affecter la prod)

5. Met à jour .env.example si de nouvelles variables sont nécessaires.

6. Après création, vérifie que le SQL est syntaxiquement valide en relisant chaque fichier.

Nom de l'application : {spec.get('app_name', 'App')}
""".strip()
