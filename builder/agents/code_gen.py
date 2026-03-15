"""
Code Generation Agent — Utilise Claude Code CLI pour modifier le template mobile.
Moteur : subprocess vers `claude --print --output-format json`
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from builder.workspace import WorkspaceManager


class ClaudeCodeError(Exception):
    pass


class MaxRetriesExceeded(Exception):
    pass


class CodeGenAgent:
    def __init__(
        self,
        workspace: WorkspaceManager,
        model: str = "claude-sonnet-4-5",
        max_turns: int = 10,
        timeout: int = 600,
        max_retries: int = 3,
    ):
        self.workspace = workspace
        self.model = model
        self.max_turns = max_turns
        self.timeout = timeout
        self.max_retries = max_retries

    def run(self, state: dict) -> dict:
        self.workspace.log("code_gen_agent", "Initialisation du projet depuis le template")
        self.workspace.init_code_from_template()

        arch = state["tech_architecture"]
        spec = state["product_spec"]
        proj_dir = self.workspace.code_path

        tasks = self._build_task_list(arch, spec)
        self.workspace.log("code_gen_agent", f"{len(tasks)} tâches planifiées")

        generated: list[str] = []
        for i, task in enumerate(tasks, 1):
            self.workspace.log("code_gen_agent", f"[{i}/{len(tasks)}] Tâche : {task['name']}")
            try:
                result = self._run_task_with_retry(task, proj_dir)
                generated.extend(result.get("files_modified", []))
                self.workspace.log("code_gen_agent", f"  ✓ {task['name']} terminé")
            except MaxRetriesExceeded as e:
                self.workspace.log("code_gen_agent", f"  ✗ {task['name']} échoué : {e}", level="ERROR")
                state["errors"].append(f"code_gen:{task['name']}:{e}")

        return {**state, "generated_files": generated, "current_phase": "review"}

    # ── Exécution Claude Code ──────────────────────────────────────────────

    def _run_task(self, task_prompt: str, project_path: Path) -> dict:
        result = subprocess.run(
            [
                "claude",
                "--model", self.model,
                "--print",
                "--output-format", "json",
                "--max-turns", str(self.max_turns),
                task_prompt,
            ],
            cwd=str(project_path),
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )

        if result.returncode != 0:
            raise ClaudeCodeError(result.stderr[:500])

        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            # Claude Code a réussi mais le JSON de sortie est mal formé
            # On retourne un succès partiel
            return {"success": True, "files_modified": [], "raw": result.stdout[:200]}

    def _run_task_with_retry(self, task: dict, project_path: Path) -> dict:
        prompt = task["prompt"]
        for attempt in range(1, self.max_retries + 1):
            try:
                result = self._run_task(prompt, project_path)
                if result.get("success", True):
                    return result
                # Retry avec contexte d'erreur
                error_ctx = result.get("error", "Résultat inattendu")
                self.workspace.log("code_gen_agent", f"  Retry {attempt}/{self.max_retries} — {error_ctx}", level="WARN")
                prompt = prompt + f"\n\n[CORRECTION REQUISE — tentative {attempt}]\n{error_ctx}\nCorrige ce problème et recommence."
            except subprocess.TimeoutExpired:
                self.workspace.log("code_gen_agent", f"  Timeout tentative {attempt}", level="WARN")
            except ClaudeCodeError as e:
                self.workspace.log("code_gen_agent", f"  Erreur CLI tentative {attempt} : {e}", level="WARN")
                prompt = prompt + f"\n\n[ERREUR — tentative {attempt}]\n{e}\nCorrige et recommence."

        raise MaxRetriesExceeded(f"{task['name']} a échoué après {self.max_retries} tentatives")

    # ── Construction des tâches ────────────────────────────────────────────

    def _build_task_list(self, arch: dict, spec: dict) -> list[dict]:
        tasks = []

        # 1. Types TypeScript (premier, tout dépend de lui)
        tasks.append({"name": "types", "prompt": self._prompt_types(arch, spec)})

        # 2. Services API — un par table
        for table in arch["database"]["tables"]:
            if table["name"] == "profiles":
                continue  # Géré par le template
            tasks.append({
                "name": f"service_{table['name']}",
                "prompt": self._prompt_service(table, arch),
            })

        # 3. Stores Zustand — un par table
        for table in arch["database"]["tables"]:
            if table["name"] == "profiles":
                continue
            tasks.append({
                "name": f"store_{table['name']}",
                "prompt": self._prompt_store(table, arch),
            })

        # 4. Composants UI métier
        for component in arch.get("components_to_create", []):
            tasks.append({
                "name": f"component_{component}",
                "prompt": self._prompt_component(component, spec),
            })

        # 5. Écrans — un par session
        for screen in arch.get("screens_to_create", []):
            screen_spec = next((s for s in spec.get("screens", []) if s["name"] == screen), {})
            tasks.append({
                "name": f"screen_{screen}",
                "prompt": self._prompt_screen(screen, screen_spec, arch),
            })

        # 6. Navigation — en dernier (dépend de tous les écrans)
        tasks.append({"name": "navigation", "prompt": self._prompt_navigation(arch, spec)})

        return tasks

    # ── Prompts ────────────────────────────────────────────────────────────

    def _prompt_types(self, arch: dict, spec: dict) -> str:
        tables_summary = "\n".join(
            f"- {t['name']}: {', '.join(c['name'] for c in t['columns'])}"
            for t in arch["database"]["tables"]
        )
        screens_list = ", ".join(arch.get("screens_to_create", []))
        return f"""
Tu travailles sur un projet Expo/React Native dans le répertoire courant.

Lis d'abord TEMPLATE_MANIFEST.json pour comprendre les conventions.

ÉTAPE 1 — Mets à jour src/types/navigation.ts
Ajoute les paramètres de navigation pour ces nouveaux écrans : {screens_list}
Respecte le type RootStackParamList existant et ajoute les nouvelles entrées.

ÉTAPE 2 — Crée ou complète src/types/app.ts
Définis les interfaces TypeScript pour les entités suivantes :
{tables_summary}

Contraintes absolues :
- Pas de 'any' TypeScript
- Exporte tous les types
- Utilise des noms en PascalCase pour les interfaces (ex: Task, Team)
- Les IDs sont toujours de type string (UUID)
- Les timestamps sont toujours de type string (ISO 8601)

Après toute modification, lance `npx tsc --noEmit` et corrige les erreurs avant de terminer.
""".strip()

    def _prompt_service(self, table: dict, arch: dict) -> str:
        cols = [c["name"] for c in table["columns"] if c["name"] not in ("id", "created_at", "updated_at")]
        return f"""
Tu travailles sur un projet Expo/React Native dans le répertoire courant.
Lis d'abord TEMPLATE_MANIFEST.json et src/_templates/ServiceTemplate.ts.

Crée le fichier src/services/app/{table['name']}Service.ts

Ce service doit exposer les fonctions suivantes pour la table `{table['name']}` :
- getAll{table['name'].capitalize()}s() → fetch tous les enregistrements de l'utilisateur courant
- get{table['name'].capitalize()}ById(id: string) → fetch un enregistrement par ID
- create{table['name'].capitalize()}(data: Create{table['name'].capitalize()}Input) → créer un enregistrement
- update{table['name'].capitalize()}(id: string, data: Partial<{table['name'].capitalize()}>) → mettre à jour
- delete{table['name'].capitalize()}(id: string) → supprimer

Champs du modèle : {', '.join(cols)}
Utilise le client Supabase depuis src/hooks/useSupabase.ts.
Gère toujours les erreurs Supabase et les retourne sous forme de Error TypeScript.
Pas de 'any'. Importe les types depuis src/types/app.ts.

Après création, lance `npx tsc --noEmit` et corrige les erreurs.
""".strip()

    def _prompt_store(self, table: dict, arch: dict) -> str:
        entity = table["name"].capitalize()
        return f"""
Tu travailles sur un projet Expo/React Native dans le répertoire courant.
Lis TEMPLATE_MANIFEST.json et src/_templates/HookTemplate.ts.

Crée le fichier src/hooks/app/use{entity}Store.ts

C'est un store Zustand pour l'entité `{table['name']}`.
Il doit contenir :
- State : items: {entity}[], isLoading: boolean, error: string | null
- Actions : fetchAll(), create(data), update(id, data), remove(id)
- Les actions appellent les fonctions de src/services/app/{table['name']}Service.ts
- Gestion des états loading/error pour chaque action

Importe les types depuis src/types/app.ts.
Pas de 'any'. Respecte les conventions de TEMPLATE_MANIFEST.json.
Lance `npx tsc --noEmit` après création.
""".strip()

    def _prompt_component(self, component: str, spec: dict) -> str:
        return f"""
Tu travailles sur un projet Expo/React Native dans le répertoire courant.
Lis TEMPLATE_MANIFEST.json et src/_templates/ComponentTemplate.tsx.

Crée le composant src/components/app/{component}.tsx

Description du composant : utilisé dans l'application pour afficher/interagir avec les données.
Utilise UNIQUEMENT les composants UI existants dans src/components/ui/ (Button, Card, Badge, Avatar, Input).
Style avec StyleSheet.create (pas de styles inline importants).
Props typées avec une interface Props en TypeScript.
Gère les états vide/chargement si le composant affiche des données.
Exporte le composant en default export.
Pas de 'any'. Lance `npx tsc --noEmit` après création.
""".strip()

    def _prompt_screen(self, screen_name: str, screen_spec: dict, arch: dict) -> str:
        primary_table = screen_spec.get("primary_table", "")
        actions = ", ".join(screen_spec.get("actions", []))
        entity = primary_table.capitalize() if primary_table else ""
        return f"""
Tu travailles sur un projet Expo/React Native dans le répertoire courant.
Lis TEMPLATE_MANIFEST.json et src/_templates/ScreenTemplate.tsx.

Crée l'écran src/screens/{screen_name}.tsx

DESCRIPTION : {screen_spec.get('description', screen_name)}
TYPE : {screen_spec.get('type', 'list')}
ACTIONS DISPONIBLES : {actions}
DONNÉES : issues de la table `{primary_table}`
SERVICE : src/services/app/{primary_table}Service.ts (si applicable)
STORE : src/hooks/app/use{entity}Store.ts (si applicable)

Contraintes :
- Utilise UNIQUEMENT les composants de src/components/ui/ et src/components/app/
- Gère les états : loading (ActivityIndicator), error (message + retry), empty (message informatif)
- La navigation utilise useNavigation() depuis @react-navigation/native
- Les paramètres de route viennent de useRoute() typé via src/types/navigation.ts
- Pas de 'any' TypeScript
- N'importe que des packages déjà dans package.json

Après création, lance `npx tsc --noEmit` et corrige toutes les erreurs TypeScript.
""".strip()

    def _prompt_navigation(self, arch: dict, spec: dict) -> str:
        tabs = json.dumps(arch.get("navigation", {}).get("tabs", []), indent=2)
        stacks = json.dumps(arch.get("navigation", {}).get("stacks", []), indent=2)
        new_screens = arch.get("screens_to_create", [])
        return f"""
Tu travailles sur un projet Expo/React Native dans le répertoire courant.
Lis TEMPLATE_MANIFEST.json et le fichier actuel src/navigation/AppNavigator.tsx.

Mets à jour src/navigation/AppNavigator.tsx :

1. Importe tous les nouveaux écrans depuis src/screens/ :
   {chr(10).join(f"   import {s} from '../screens/{s}';" for s in new_screens)}

2. Configure les onglets de navigation selon cette structure :
{tabs}

3. Configure les stacks selon :
{stacks}

4. Remplace le contenu du slot ===SLOT:tabs_config:START=== avec la nouvelle config.

Assure-toi que :
- Tous les écrans importés existent dans src/screens/
- Les noms d'onglets sont courts (1–2 mots)
- Les icônes utilisent @expo/vector-icons (Ionicons ou MaterialIcons)
- Les types de navigation sont cohérents avec src/types/navigation.ts

Après modification, lance `npx tsc --noEmit` et corrige les erreurs.
""".strip()
