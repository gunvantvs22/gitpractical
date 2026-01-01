#!/usr/bin/env python3
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from flask import Flask, render_template, request


APP_ROOT = Path(__file__).resolve().parent
REPO_ROOT = APP_ROOT.parent
PUSH_SCRIPT = REPO_ROOT / "push_to_github.py"
HISTORY_SCRIPT = REPO_ROOT / "git_history_generator.py"


@dataclass(frozen=True)
class SourceRepo:
    key: str
    label: str
    path: Path
    default_repo_name: str


SOURCE_REPOS = {
    repo.key: repo
    for repo in (
        SourceRepo(
            key="gitpractical",
            label="gitpractical",
            path=Path("/srv/gitpractical"),
            default_repo_name="gitpractical",
        ),
        SourceRepo(
            key="super300",
            label="super300",
            path=Path("/srv/super300"),
            default_repo_name="super300",
        ),
    )
}

DEFAULT_START_DATE = "2026-01-01"
DEFAULT_END_DATE = "2026-03-31"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024


def run_command(args: list[str], cwd: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        args,
        cwd=cwd,
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


def ensure_git_repo(workdir: Path) -> None:
    run_command(["git", "init"], workdir)
    run_command(["git", "config", "user.email", "dev@example.com"], workdir)
    run_command(["git", "config", "user.name", "Developer"], workdir)
    run_command(["git", "add", "."], workdir)
    status = run_command(["git", "status", "--porcelain"], workdir)
    if status.stdout.strip():
        commit_env = {
            "GIT_AUTHOR_DATE": f"{DEFAULT_START_DATE}T09:00:00",
            "GIT_COMMITTER_DATE": f"{DEFAULT_START_DATE}T09:00:00",
        }
        result = run_command(
            ["git", "commit", "-m", "Initial commit: Project import"],
            workdir,
            extra_env=commit_env,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr or result.stdout or "Initial git commit failed.")


def copy_source_repo(source: SourceRepo) -> Path:
    if not source.path.exists():
        raise FileNotFoundError(f"Source directory not found: {source.path}")

    temp_root = Path(tempfile.mkdtemp(prefix=f"{source.key}-push-"))
    workspace = temp_root / source.key
    shutil.copytree(
        source.path,
        workspace,
        dirs_exist_ok=True,
        symlinks=True,
        ignore_dangling_symlinks=True,
    )
    return workspace


def build_history(workspace: Path, start_date: str, end_date: str) -> str:
    result = run_command(
        [
            "python3",
            str(HISTORY_SCRIPT),
            "-d",
            str(workspace),
            "-s",
            start_date,
            "-e",
            end_date,
        ],
        REPO_ROOT,
    )
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        raise RuntimeError(output or "Git history generation failed.")
    return output


def push_workspace(workspace: Path, username: str, token: str, repo_name: str, private: bool) -> str:
    args = [
        "python3",
        str(PUSH_SCRIPT),
        "--token",
        token,
        "--directory",
        str(workspace),
        "--allow-existing",
        "--no-remote-config",
    ]
    if private:
        args.append("--private")
    args.extend([username, repo_name])

    result = run_command(args, REPO_ROOT)
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        raise RuntimeError(output or "GitHub push failed.")
    return output


@app.route("/", methods=["GET", "POST"])
def index():
    result_log = ""
    error = ""
    form_data = {
        "source_repo": "gitpractical",
        "github_username": "",
        "github_token": "",
        "target_repo_name": "gitpractical",
        "private_repo": "on",
        "generate_history": "",
        "start_date": DEFAULT_START_DATE,
        "end_date": DEFAULT_END_DATE,
    }

    if request.method == "POST":
        form_data.update(
            {
                "source_repo": request.form.get("source_repo", "gitpractical").strip(),
                "github_username": request.form.get("github_username", "").strip(),
                "github_token": request.form.get("github_token", "").strip(),
                "target_repo_name": request.form.get("target_repo_name", "").strip(),
                "private_repo": request.form.get("private_repo", ""),
                "generate_history": request.form.get("generate_history", ""),
                "start_date": request.form.get("start_date", DEFAULT_START_DATE).strip(),
                "end_date": request.form.get("end_date", DEFAULT_END_DATE).strip(),
            }
        )

        try:
            source = SOURCE_REPOS.get(form_data["source_repo"])
            if source is None:
                raise ValueError("Invalid source repo selected.")
            if not form_data["github_username"]:
                raise ValueError("GitHub username is required.")
            if not form_data["github_token"]:
                raise ValueError("GitHub token is required.")
            if not form_data["target_repo_name"]:
                raise ValueError("Target repo name is required.")

            workspace = copy_source_repo(source)
            try:
                history_enabled = bool(form_data["generate_history"])
                if history_enabled:
                    result_log += build_history(
                        workspace,
                        form_data["start_date"],
                        form_data["end_date"],
                    )
                else:
                    ensure_git_repo(workspace)
                    result_log += "Created a single initial git commit.\n"

                result_log += "\n"
                result_log += push_workspace(
                    workspace,
                    form_data["github_username"],
                    form_data["github_token"],
                    form_data["target_repo_name"],
                    private=bool(form_data["private_repo"]),
                )
            finally:
                shutil.rmtree(workspace.parent, ignore_errors=True)
        except Exception as exc:
            error = str(exc)

    return render_template(
        "index.html",
        repos=SOURCE_REPOS.values(),
        form_data=form_data,
        result_log=result_log,
        error=error,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8090")))
