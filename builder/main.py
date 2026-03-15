"""
Mobile SaaS Builder — Point d'entrée CLI.
Usage : python builder/main.py build --prompt "..." --app-name "MyApp"
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Optional

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

load_dotenv()

app = typer.Typer(help="Mobile SaaS Builder — Génération autonome d'apps mobiles SaaS")
console = Console()


# ── Commande : build ───────────────────────────────────────────────────────────

@app.command()
def build(
    prompt: str = typer.Option(..., "--prompt", "-p", help="Description de l'application à générer"),
    app_name: str = typer.Option("GeneratedApp", "--app-name", help="Nom de l'application"),
    images: Optional[list[Path]] = typer.Option(None, "--images", "-i", help="Maquettes UX de référence"),
    output_dir: Path = typer.Option(Path("./workspace"), "--output-dir", help="Répertoire de travail"),
    template_dir: Path = typer.Option(Path("./template"), "--template-dir", help="Template SaaS mobile"),
    model_code: str = typer.Option(os.getenv("CODE_GEN_MODEL", "claude-sonnet-4-5"), "--model-code"),
    skip_cicd: bool = typer.Option(False, "--skip-cicd", help="Ne pas créer le dépôt GitHub"),
    skip_test: bool = typer.Option(False, "--skip-test", help="Ne pas valider localement"),
    resume: Optional[str] = typer.Option(None, "--resume", help="Reprendre un build (project_id)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Générer uniquement la spec"),
):
    """Lance un build complet ou reprend un build existant."""
    from builder.graph import build_graph, BuildState
    from builder.remote import SSHConfig, check_ssh_connection
    from builder.workspace import WorkspaceManager

    project_id = resume or str(uuid.uuid4())[:8]

    console.print(Panel(
        f"[bold blue]Mobile SaaS Builder[/bold blue]\n"
        f"Project ID : [cyan]{project_id}[/cyan]\n"
        f"App        : [green]{app_name}[/green]\n"
        f"Mode       : {'Reprise' if resume else 'Nouveau build'}\n"
        f"Laptop     : Planning · Architecture · Review\n"
        f"Serveur    : Code Gen · Backend · CI/CD · Test  [SSH]",
        title="🚀 Démarrage",
    ))

    # ── Vérification SSH ──────────────────────────────────────────────────
    console.print("  [dim]Vérification connexion SSH serveur...[/dim]")
    if not check_ssh_connection():
        console.print("[bold red]❌ Connexion SSH échouée.[/bold red]")
        console.print("   → Vérifier builder/config/hosts.yaml (host, user, key_path)")
        console.print("   → Vérifier que le serveur est allumé et accessible")
        raise typer.Exit(1)
    console.print("  [green]✓ Serveur SSH accessible[/green]")

    ws = WorkspaceManager(
        project_id=project_id,
        base_path=str(output_dir),
        template_dir=str(template_dir),
    )

    graph = build_graph(
        workspace=ws,
        planning_model=os.getenv("PLANNING_MODEL", "claude-opus-4"),
        architecture_model=os.getenv("ARCHITECTURE_MODEL", "claude-sonnet-4"),
        review_model=os.getenv("REVIEW_MODEL", "claude-sonnet-4"),
        ssh_config=SSHConfig(),
        local_workspace=str(output_dir),
        code_gen_timeout=int(os.getenv("CLAUDE_CODE_TIMEOUT", "900")),
        skip_cicd=skip_cicd,
        skip_test=skip_test,
    )

    initial_state: BuildState = {
        "project_id":       project_id,
        "user_prompt":      prompt,
        "image_paths":      [str(p) for p in (images or [])],
        "product_spec":     None,
        "tech_architecture": None,
        "generated_files":  [],
        "review_report":    None,
        "review_cycles":    0,
        "github_repo_url":  None,
        "test_results":     None,
        "current_phase":    "planning",
        "errors":           [],
        "requires_human":   False,
        "final_report":     None,
    }

    config = {"configurable": {"thread_id": project_id}}

    try:
        for step in graph.stream(initial_state if not resume else None, config):
            phase = list(step.keys())[0]
            console.print(f"  [dim]→ Phase : {phase}[/dim]")
            if dry_run and phase == "architecture":
                console.print("[yellow]Mode dry-run : arrêt après architecture[/yellow]")
                break

        final = graph.get_state(config).values
        if final.get("final_report"):
            console.print(Panel(final["final_report"], title="📋 Rapport final", style="green"))
        elif final.get("requires_human"):
            console.print(Panel(
                f"[yellow]Validation humaine requise pour le projet [cyan]{project_id}[/cyan]\n"
                f"Inspect : {output_dir}/{project_id}/\n"
                f"Reprendre avec : python builder/main.py build --resume {project_id}",
                title="⚠️  Intervention requise",
            ))

    except KeyboardInterrupt:
        console.print(f"\n[yellow]Build interrompu. Reprendre avec : python builder/main.py build --resume {project_id}[/yellow]")


# ── Commande : check ───────────────────────────────────────────────────────────

@app.command()
def check():
    """Vérifie que tous les prérequis sont installés et configurés."""
    import shutil
    import subprocess

    table = Table(title="Vérification des prérequis", show_header=True)
    table.add_column("Composant", style="cyan")
    table.add_column("Statut", style="green")
    table.add_column("Détail")

    all_ok = True

    def row(name: str, ok: bool, detail: str = ""):
        nonlocal all_ok
        if not ok:
            all_ok = False
        table.add_row(name, "✅ OK" if ok else "❌ MANQUANT", detail)

    # Python
    import sys
    v = sys.version_info
    row("Python", v.major == 3 and v.minor >= 10, f"{v.major}.{v.minor}.{v.micro}")

    # Node
    r = subprocess.run(["node", "--version"], capture_output=True, text=True)
    row("Node.js", r.returncode == 0, r.stdout.strip())

    # Claude Code CLI
    r = subprocess.run(["claude", "--version"], capture_output=True, text=True)
    row("Claude Code CLI", r.returncode == 0, r.stdout.strip()[:40])

    # Claude Code auth
    r = subprocess.run(["claude", "--print", "OK"], capture_output=True, text=True, timeout=15)
    row("Claude Code (auth)", r.returncode == 0, "Authentifié" if r.returncode == 0 else "→ lance: claude login")

    # Anthropic API Key
    key = os.getenv("ANTHROPIC_API_KEY", "")
    row("ANTHROPIC_API_KEY", bool(key and key.startswith("sk-")), "Définie" if key else "Manquante dans .env")

    # GitHub CLI
    r = subprocess.run(["gh", "--version"], capture_output=True, text=True)
    row("GitHub CLI", r.returncode == 0, r.stdout.split("\n")[0] if r.returncode == 0 else "→ brew install gh")

    # GitHub auth
    r = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
    row("GitHub CLI (auth)", r.returncode == 0, "Authentifié" if r.returncode == 0 else "→ lance: gh auth login")

    # Supabase CLI
    r = subprocess.run(["supabase", "--version"], capture_output=True, text=True)
    row("Supabase CLI", r.returncode == 0, r.stdout.strip() if r.returncode == 0 else "→ brew install supabase/tap/supabase")

    # Expo CLI
    r = subprocess.run(["npx", "expo", "--version"], capture_output=True, text=True, timeout=15)
    row("Expo CLI", r.returncode == 0, r.stdout.strip())

    # Template
    template_manifest = Path(os.getenv("TEMPLATE_DIR", "./template")) / "TEMPLATE_MANIFEST.json"
    row("Template SaaS", template_manifest.exists(), str(template_manifest))

    console.print(table)

    # ── Vérification SSH (séparée, ne bloque pas all_ok) ─────────────────
    console.print()
    console.print("[bold]── Connexion serveur (SSH) ──[/bold]")
    from builder.remote import SSHConfig, check_ssh_connection
    try:
        ssh = SSHConfig()
        ssh_ok = check_ssh_connection()
        ssh_table = Table(show_header=False)
        ssh_table.add_column("", style="cyan")
        ssh_table.add_column("")
        ssh_table.add_column("")
        ssh_table.add_row(
            "SSH serveur",
            "✅ Accessible" if ssh_ok else "❌ Inaccessible",
            f"{ssh.user}@{ssh.host}:{ssh.port}"
        )
        console.print(ssh_table)
        if not ssh_ok:
            console.print("  → Éditer builder/config/hosts.yaml avec l'IP et le user du PC")
            console.print("  → Vérifier : ssh " + f"{ssh.user}@{ssh.host}")
    except Exception as e:
        console.print(f"  [yellow]⚠ Impossible de lire hosts.yaml : {e}[/yellow]")
        console.print("  → Configurer builder/config/hosts.yaml")

    console.print()
    if all_ok:
        console.print("[bold green]✅ Laptop prêt. Configurer hosts.yaml puis lancer un build.[/bold green]")
        console.print('  python builder/main.py build --prompt "Ton idée d\'app..."')
    else:
        console.print("[bold yellow]⚠️  Certains prérequis manquent. Consulter le guide d\'installation.[/bold yellow]")


# ── Commande : list ────────────────────────────────────────────────────────────

@app.command(name="list")
def list_builds(
    workspace_dir: Path = typer.Option(Path("./workspace"), "--workspace-dir"),
):
    """Liste tous les builds existants."""
    ws_path = Path(workspace_dir)
    if not ws_path.exists():
        console.print("[yellow]Aucun build trouvé.[/yellow]")
        return

    table = Table(title="Builds existants")
    table.add_column("ID", style="cyan")
    table.add_column("App")
    table.add_column("Phase")
    table.add_column("Fichiers")

    import json
    for project_dir in sorted(ws_path.iterdir()):
        if not project_dir.is_dir():
            continue
        spec_file = project_dir / "spec" / "product_spec.json"
        test_file = project_dir / "spec" / "test_results.json"
        app_name = "—"
        phase = "—"
        n_files = len(list((project_dir / "code").rglob("*"))) if (project_dir / "code").exists() else 0

        if spec_file.exists():
            try:
                spec = json.loads(spec_file.read_text())
                app_name = spec.get("app_name", "—")
            except Exception:
                pass

        if test_file.exists():
            phase = "test/finalize"
        elif (project_dir / "spec" / "review_report.json").exists():
            phase = "review"
        elif (project_dir / "spec" / "tech_architecture.json").exists():
            phase = "code_gen"
        elif spec_file.exists():
            phase = "architecture"

        table.add_row(project_dir.name, app_name, phase, str(n_files))

    console.print(table)


if __name__ == "__main__":
    app()
