"""
Planning Agent — Transforme le prompt utilisateur + images en product_spec.json.
Modèle : Claude Opus 4 via API (vision requise pour les images).
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

from anthropic import Anthropic

from builder.workspace import WorkspaceManager


SYSTEM_PROMPT = """
Tu es un product manager expert en applications mobiles SaaS.
Ta mission est d'analyser une description d'idée d'application et des maquettes UI
pour produire une spécification produit structurée et exploitable par des agents de développement.

Réponds UNIQUEMENT avec un objet JSON valide, sans markdown, sans commentaires.
""".strip()


class PlanningAgent:
    def __init__(self, workspace: WorkspaceManager, model: str = "claude-opus-4"):
        self.workspace = workspace
        self.model = model
        self.client = Anthropic()

    def run(self, state: dict) -> dict:
        self.workspace.log("planning_agent", "Démarrage de l'analyse du prompt")

        messages = self._build_messages(
            prompt=state["user_prompt"],
            image_paths=state.get("image_paths", []),
        )

        response = self.client.messages.create(
            model=self.model,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            messages=messages,
        )

        raw = response.content[0].text.strip()
        # Nettoyer les éventuels blocs ```json
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        spec = json.loads(raw)

        self.workspace.write_spec("product_spec.json", spec, agent="planning_agent")
        self.workspace.log("planning_agent", f"product_spec.json écrit — {len(spec.get('screens', []))} écrans, {len(spec.get('core_features', []))} features")

        return {**state, "product_spec": spec, "current_phase": "architecture"}

    def _build_messages(self, prompt: str, image_paths: list[str]) -> list[dict]:
        content: list[dict] = []

        # Ajouter les images de référence
        for img_path in image_paths:
            path = Path(img_path)
            if not path.exists():
                self.workspace.log("planning_agent", f"Image introuvable : {img_path}", level="WARN")
                continue
            media_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
            encoded = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": encoded},
            })

        # Prompt principal
        content.append({
            "type": "text",
            "text": f"""
Analyse cette idée d'application mobile et produis une spécification produit JSON.

DESCRIPTION DE L'APPLICATION :
{prompt}

Génère un objet JSON avec cette structure exacte :
{{
  "app_name": "string",
  "app_description": "string (1–2 phrases)",
  "target_audience": "string",
  "core_features": [
    {{
      "id": "feat_xxx",
      "name": "string",
      "description": "string",
      "priority": "P0|P1|P2",
      "screens": ["ScreenName1", "ScreenName2"]
    }}
  ],
  "screens": [
    {{
      "name": "string (PascalCase)",
      "type": "list|detail|form|dashboard|profile",
      "description": "string",
      "primary_table": "string (nom de la table DB principale)",
      "actions": ["action1", "action2"],
      "visual_reference": "image_01.png ou null"
    }}
  ],
  "user_flows": [
    {{
      "name": "string",
      "steps": ["Écran1 → action → Écran2"]
    }}
  ],
  "auth_requirements": {{
    "email_password": true,
    "google_oauth": false,
    "user_profiles": true
  }},
  "subscription_model": {{
    "free_tier": true,
    "paid_tier": "pro|null",
    "paywall_features": []
  }}
}}
""",
        })

        return [{"role": "user", "content": content}]
