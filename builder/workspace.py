"""
WorkspaceManager — Gestion de l'espace de travail partagé entre agents.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class WorkspaceManager:
    """
    Gère les lectures/écritures dans l'espace de travail d'un build.

    Structure :
        /workspace/{project_id}/
            spec/           ← Documents JSON (product_spec, tech_architecture…)
            code/           ← Projet Expo/RN (copie du template)
            logs/           ← Traces d'exécution par agent
            assets/         ← Images de référence uploadées
    """

    SCHEMA_VERSION = "1.0"

    def __init__(self, project_id: str, base_path: str = "./workspace", template_dir: str = "./template"):
        self.project_id = project_id
        self.root = Path(base_path) / project_id
        self.template_dir = Path(template_dir)
        self._init_dirs()

    # ── Initialisation ─────────────────────────────────────────────────────

    def _init_dirs(self) -> None:
        for sub in ["spec", "code", "logs", "assets/reference_images"]:
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    def init_code_from_template(self) -> None:
        """Copie le template SaaS mobile dans le répertoire code/ du build."""
        code_path = self.root / "code"
        if list(code_path.iterdir()):
            return  # déjà initialisé (reprise de build)
        shutil.copytree(self.template_dir, code_path, dirs_exist_ok=True)
        self.log("workspace", f"Template copié depuis {self.template_dir}")

    # ── Propriétés pratiques ───────────────────────────────────────────────

    @property
    def code_path(self) -> Path:
        return self.root / "code"

    @property
    def spec_path(self) -> Path:
        return self.root / "spec"

    @property
    def logs_path(self) -> Path:
        return self.root / "logs"

    # ── Lecture / Écriture des specs ───────────────────────────────────────

    def write_spec(self, doc_name: str, data: dict, agent: str) -> None:
        """Écrit un document de spec JSON avec métadonnées."""
        payload = {
            "_schema_version": self.SCHEMA_VERSION,
            "_generated_by": agent,
            "_generated_at": datetime.now(timezone.utc).isoformat(),
            "_project_id": self.project_id,
            **data,
        }
        path = self.spec_path / doc_name
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        self.log(agent, f"Spec écrite : {doc_name}")

    def read_spec(self, doc_name: str) -> dict:
        """Lit un document de spec JSON."""
        path = self.spec_path / doc_name
        if not path.exists():
            raise FileNotFoundError(f"Spec introuvable : {doc_name}")
        return json.loads(path.read_text(encoding="utf-8"))

    def spec_exists(self, doc_name: str) -> bool:
        return (self.spec_path / doc_name).exists()

    # ── Lecture / Écriture du code ─────────────────────────────────────────

    def write_code(self, relative_path: str, content: str) -> None:
        """Crée ou remplace un fichier dans le répertoire code/."""
        path = self.code_path / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def read_code(self, relative_path: str) -> str:
        """Lit un fichier depuis le répertoire code/."""
        return (self.code_path / relative_path).read_text(encoding="utf-8")

    def replace_slot(self, relative_path: str, slot_id: str, new_content: str) -> None:
        """
        Remplace le contenu entre les marqueurs de slot dans un fichier.

        Marqueurs attendus :
            /* ===SLOT:{slot_id}:START=== */
            ... contenu remplacé ...
            /* ===SLOT:{slot_id}:END=== */
        """
        content = self.read_code(relative_path)
        start_marker = f"/* ===SLOT:{slot_id}:START=== */"
        end_marker   = f"/* ===SLOT:{slot_id}:END=== */"
        start_idx = content.find(start_marker)
        end_idx   = content.find(end_marker)
        if start_idx == -1 or end_idx == -1:
            raise ValueError(f"Slot '{slot_id}' introuvable dans {relative_path}")
        updated = (
            content[:start_idx + len(start_marker)]
            + "\n"
            + new_content
            + "\n"
            + content[end_idx:]
        )
        self.write_code(relative_path, updated)

    def list_generated_files(self) -> list[str]:
        """Retourne la liste de tous les fichiers présents dans code/."""
        return [
            str(p.relative_to(self.code_path))
            for p in self.code_path.rglob("*")
            if p.is_file()
        ]

    # ── Assets ─────────────────────────────────────────────────────────────

    def save_reference_image(self, source_path: str, filename: str) -> Path:
        dest = self.root / "assets" / "reference_images" / filename
        shutil.copy2(source_path, dest)
        return dest

    def list_reference_images(self) -> list[Path]:
        return sorted((self.root / "assets" / "reference_images").glob("*"))

    # ── Logs ───────────────────────────────────────────────────────────────

    def log(self, agent: str, message: str, level: str = "INFO") -> None:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        line = f"[{ts}] [{level}] {message}\n"
        log_file = self.logs_path / f"{agent}.log"
        with log_file.open("a", encoding="utf-8") as f:
            f.write(line)

    # ── Utilitaires ────────────────────────────────────────────────────────

    def summary(self) -> dict[str, Any]:
        """Retourne un résumé de l'état du workspace."""
        specs = [p.name for p in self.spec_path.glob("*.json")]
        files = self.list_generated_files()
        return {
            "project_id": self.project_id,
            "specs_present": specs,
            "code_files_count": len(files),
            "root": str(self.root),
        }
