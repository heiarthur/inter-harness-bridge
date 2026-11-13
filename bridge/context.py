import os
import socket
import subprocess
from typing import Dict, Any, Optional

DEFAULT_MACHINE = os.environ.get("COMPUTERNAME") or socket.gethostname()


def get_git_info(target_dir: Optional[str] = None) -> Dict[str, Any]:
    """
    Inspeciona o repositório Git no diretório especificado (ou diretório atual).
    Retorna dicionário com repo, branch, commit, status_short e commit_msg.
    """
    cwd = target_dir or os.getcwd()
    cmd_prefix = ["git", "-C", cwd]

    try:
        # Descobre raiz do repositório
        res_root = subprocess.run(
            cmd_prefix + ["rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True
        )
        repo_root = res_root.stdout.strip()
        repo_name = os.path.basename(os.path.normpath(repo_root))

        # Descobre branch ativo
        res_branch = subprocess.run(
            cmd_prefix + ["branch", "--show-current"],
            capture_output=True,
            text=True,
            check=True
        )
        branch = res_branch.stdout.strip() or "HEAD-detached"

        # Descobre commit HEAD curto
        res_commit = subprocess.run(
            cmd_prefix + ["rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True
        )
        commit = res_commit.stdout.strip()

        # Descobre mensagem do último commit
        res_log = subprocess.run(
            cmd_prefix + ["log", "-1", "--pretty=format:%s"],
            capture_output=True,
            text=True
        )
        commit_msg = res_log.stdout.strip()

        # Descobre status das alterações locais
        res_status = subprocess.run(
            cmd_prefix + ["status", "--short"],
            capture_output=True,
            text=True
        )
        status_short = res_status.stdout.strip()

        return {
            "repo": repo_name,
            "root": repo_root,
            "branch": branch,
            "commit": commit,
            "commit_msg": commit_msg,
            "status_short": status_short,
            "is_git": True
        }
    except Exception:
        # Não é repositório Git ou git não acessível
        fallback_name = os.path.basename(os.path.normpath(cwd))
        return {
            "repo": fallback_name,
            "root": cwd,
            "branch": "none",
            "commit": "0000000",
            "commit_msg": "no git repository detected",
            "status_short": "",
            "is_git": False
        }
