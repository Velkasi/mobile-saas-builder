"""
RemoteSSHAgent — Wrapper qui exécute un agent sur le serveur distant via SSH.

Flux d'exécution pour chaque agent serveur :
  1. Sérialise l'état LangGraph pertinent en JSON
  2. SCP le JSON d'entrée vers le serveur
  3. SSH → lance server_runner.py sur le serveur avec l'agent cible
  4. Le serveur exécute l'agent (écrit fichiers dans workspace, spec JSON)
  5. SCP les spec JSON de résultat vers le laptop
  6. Retourne l'état LangGraph mis à jour
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml


class SSHConfig:
    def __init__(self, config_path: str = "builder/config/hosts.yaml"):
        with open(config_path) as f:
            cfg = yaml.safe_load(f)

        srv = cfg["server"]
        ssh = srv["ssh"]
        paths = srv["paths"]

        self.host        = ssh["host"]
        self.user        = ssh["user"]
        self.port        = int(ssh.get("port", 22))
        self.key_path    = Path(ssh["key_path"]).expanduser() if ssh.get("key_path") else None
        self.workspace   = paths["workspace"]
        self.builder_dir = paths["builder_code"]
        self.python      = paths.get("venv", paths["python"])

    @property
    def target(self) -> str:
        return f"{self.user}@{self.host}"

    def ssh_args(self) -> list[str]:
        args = ["ssh", "-p", str(self.port), "-o", "StrictHostKeyChecking=no"]
        if self.key_path:
            args += ["-i", str(self.key_path)]
        args.append(self.target)
        return args

    def scp_args(self, direction: str, src: str, dst: str) -> list[str]:
        """direction: 'push' (local→remote) ou 'pull' (remote→local)"""
        base = ["scp", "-P", str(self.port), "-o", "StrictHostKeyChecking=no"]
        if self.key_path:
            base += ["-i", str(self.key_path)]
        if direction == "push":
            return base + [src, f"{self.target}:{dst}"]
        return base + [f"{self.target}:{src}", dst]


class RemoteSSHAgent:
    """
    Exécute un agent sur le serveur distant via SSH.
    Le serveur doit avoir le builder installé et le workspace accessible.
    """

    # Champs d'état à envoyer au serveur pour chaque agent
    AGENT_INPUT_FIELDS = {
        "code_gen":   ["project_id", "product_spec", "tech_architecture", "errors"],
        "backend":    ["project_id", "product_spec", "tech_architecture", "errors"],
        "cicd":       ["project_id", "product_spec", "github_repo_url", "errors"],
        "test":       ["project_id", "errors"],
    }

    # Champs de spec JSON à rapatrier après exécution
    AGENT_OUTPUT_SPECS = {
        "code_gen":   [],                      # Pas de spec JSON, seulement des fichiers code
        "backend":    [],                      # Idem
        "cicd":       ["review_report.json"],  # Pour le repo URL
        "test":       ["test_results.json"],
    }

    # Champs à fusionner dans le state LangGraph au retour
    AGENT_STATE_UPDATES = {
        "code_gen":  {"current_phase": "review"},
        "backend":   {"current_phase": "review"},
        "cicd":      {"current_phase": "test"},
        "test":      {"current_phase": "finalize"},
    }

    def __init__(
        self,
        agent_name: str,
        ssh_config: SSHConfig,
        local_workspace: str = "./workspace",
        timeout: int = 900,
    ):
        self.agent_name      = agent_name
        self.ssh              = ssh_config
        self.local_workspace  = Path(local_workspace)
        self.timeout          = timeout

    def run(self, state: dict) -> dict:
        project_id = state["project_id"]

        print(f"  [SSH] Envoi tâche '{self.agent_name}' → {self.ssh.target}")

        # ── 1. Préparer le répertoire local du projet ─────────────────────
        local_spec_dir = self.local_workspace / project_id / "spec"
        local_spec_dir.mkdir(parents=True, exist_ok=True)

        # ── 2. Sérialiser l'entrée ────────────────────────────────────────
        fields   = self.AGENT_INPUT_FIELDS.get(self.agent_name, [])
        payload  = {k: state.get(k) for k in fields}
        payload["project_id"] = project_id

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", delete=False, prefix=f"{self.agent_name}_input_"
        ) as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            local_input = f.name

        # ── 3. Créer le workspace distant si nécessaire ───────────────────
        remote_spec_dir    = f"{self.ssh.workspace}/{project_id}/spec"
        remote_input_path  = f"{self.ssh.workspace}/{project_id}/spec/{self.agent_name}_input.json"

        self._ssh_run(f"mkdir -p {remote_spec_dir}", check=True)

        # ── 4. Pousser les specs existantes vers le serveur ───────────────
        for spec_file in local_spec_dir.glob("*.json"):
            remote_path = f"{self.ssh.workspace}/{project_id}/spec/{spec_file.name}"
            self._scp("push", str(spec_file), remote_path)

        # ── 5. Pousser le payload d'entrée ────────────────────────────────
        self._scp("push", local_input, remote_input_path)

        # ── 6. Exécuter l'agent sur le serveur ────────────────────────────
        remote_cmd = (
            f"cd {self.ssh.builder_dir} && "
            f"{self.ssh.python} server_runner.py "
            f"--agent {self.agent_name} "
            f"--project-id {project_id} "
            f"--workspace {self.ssh.workspace} "
            f"--input {remote_input_path}"
        )
        result = self._ssh_run(remote_cmd, timeout=self.timeout, check=False)

        if result.returncode != 0:
            error_msg = result.stderr[:400] if result.stderr else result.stdout[:400]
            print(f"  [SSH] ⚠ Agent '{self.agent_name}' terminé avec erreur : {error_msg}")
            return {**state, **self.AGENT_STATE_UPDATES.get(self.agent_name, {}),
                    "errors": state.get("errors", []) + [f"{self.agent_name}: {error_msg}"]}

        # ── 7. Rapatrier les fichiers de spec JSON ────────────────────────
        updated_state = {**state, **self.AGENT_STATE_UPDATES.get(self.agent_name, {})}

        for spec_file in self.AGENT_OUTPUT_SPECS.get(self.agent_name, []):
            remote_path = f"{self.ssh.workspace}/{project_id}/spec/{spec_file}"
            local_path  = str(local_spec_dir / spec_file)
            pull_result = self._scp("pull", remote_path, local_path)
            if pull_result and pull_result.returncode == 0:
                try:
                    data = json.loads(Path(local_path).read_text(encoding="utf-8"))
                    # Extraire les champs utiles pour le state LangGraph
                    if spec_file == "test_results.json":
                        updated_state["test_results"] = data
                    elif spec_file == "review_report.json" and "github_repo_url" in data:
                        updated_state["github_repo_url"] = data.get("github_repo_url")
                except Exception:
                    pass

        # ── 8. Rapatrier les logs ─────────────────────────────────────────
        local_log_dir = self.local_workspace / project_id / "logs"
        local_log_dir.mkdir(exist_ok=True)
        remote_log = f"{self.ssh.workspace}/{project_id}/logs/{self.agent_name}.log"
        local_log  = str(local_log_dir / f"{self.agent_name}_remote.log")
        self._scp("pull", remote_log, local_log)

        print(f"  [SSH] ✓ Agent '{self.agent_name}' terminé")
        return updated_state

    # ── Helpers SSH / SCP ──────────────────────────────────────────────────

    def _ssh_run(
        self,
        command: str,
        timeout: int = 30,
        check: bool = False,
    ) -> subprocess.CompletedProcess:
        args = self.ssh.ssh_args() + [command]
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if check and result.returncode != 0:
            raise RuntimeError(f"SSH command failed: {result.stderr}")
        return result

    def _scp(
        self,
        direction: str,
        src: str,
        dst: str,
        timeout: int = 60,
    ) -> subprocess.CompletedProcess | None:
        args = self.ssh.scp_args(direction, src, dst)
        try:
            return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        except Exception as e:
            print(f"  [SCP] ⚠ {direction} {src} → {dst} : {e}")
            return None


def check_ssh_connection(config_path: str = "builder/config/hosts.yaml") -> bool:
    """Teste la connexion SSH au serveur. Retourne True si OK."""
    try:
        ssh = SSHConfig(config_path)
        result = subprocess.run(
            ssh.ssh_args() + ["echo OK"],
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode == 0 and "OK" in result.stdout
    except Exception:
        return False
