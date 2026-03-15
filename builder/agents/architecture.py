"""
Architecture Agent — Transforme product_spec.json en tech_architecture.json.
Modèle : Claude Sonnet 4 via API.
"""
from __future__ import annotations

import json

from anthropic import Anthropic

from builder.workspace import WorkspaceManager


SYSTEM_PROMPT = """
Tu es un architecte technique senior spécialisé en applications mobiles React Native / Supabase.
Transforme une spécification produit en architecture technique actionnable pour des agents de génération de code.
Réponds UNIQUEMENT avec un objet JSON valide, sans markdown, sans commentaires.
""".strip()


class ArchitectureAgent:
    def __init__(self, workspace: WorkspaceManager, model: str = "claude-sonnet-4"):
        self.workspace = workspace
        self.model = model
        self.client = Anthropic()

    def run(self, state: dict) -> dict:
        self.workspace.log("architecture_agent", "Génération de l'architecture technique")
        spec = state["product_spec"]

        response = self.client.messages.create(
            model=self.model,
            max_tokens=6000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": self._build_prompt(spec)}],
        )

        raw = response.content[0].text.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        arch = json.loads(raw)

        self.workspace.write_spec("tech_architecture.json", arch, agent="architecture_agent")
        self.workspace.log("architecture_agent", f"tech_architecture.json écrit — {len(arch.get('database', {}).get('tables', []))} tables, {len(arch.get('screens_to_create', []))} écrans à créer")

        return {**state, "tech_architecture": arch, "current_phase": "code_gen"}

    def _build_prompt(self, spec: dict) -> str:
        return f"""
Voici la spécification produit d'une application mobile :

{json.dumps(spec, indent=2, ensure_ascii=False)}

Génère l'architecture technique JSON avec cette structure :

{{
  "database": {{
    "tables": [
      {{
        "name": "string",
        "columns": [
          {{ "name": "id", "type": "uuid", "primary_key": true }},
          {{ "name": "field", "type": "text|int|bool|timestamptz|uuid|jsonb", "nullable": false, "default": null, "fk": "other_table.id ou null" }}
        ],
        "rls_policies": [
          {{ "name": "string", "operation": "SELECT|INSERT|UPDATE|DELETE", "using": "expression SQL" }}
        ]
      }}
    ],
    "migrations_order": ["table1", "table2"]
  }},
  "api_endpoints": [
    {{
      "path": "/entity",
      "method": "GET|POST|PUT|DELETE",
      "description": "string",
      "auth_required": true,
      "supabase_query": "expression SQL ou description"
    }}
  ],
  "navigation": {{
    "type": "bottom_tabs",
    "tabs": [
      {{ "name": "string", "screen": "ScreenName", "icon": "expo-vector-icons name" }}
    ],
    "stacks": [
      {{ "name": "StackName", "screens": ["Screen1", "Screen2"] }}
    ]
  }},
  "components_to_create": ["ComponentName"],
  "screens_to_modify": ["ExistingScreen"],
  "screens_to_create": ["NewScreen"],
  "files_to_modify": ["src/navigation/AppNavigator.tsx"]
}}

Règles importantes :
- Toujours inclure une table `profiles` liée à auth.users
- Toujours définir des politiques RLS pour chaque table
- Les noms d'écrans en PascalCase avec suffix "Screen" (ex: TaskListScreen)
- Les noms de composants en PascalCase sans suffix
- N'inclure que les colonnes nécessaires aux fonctionnalités décrites
"""
