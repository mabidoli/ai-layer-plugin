"""Tests for the ai-layer secrets guard. Run: uv run --isolated --with pytest python -m pytest tests -q"""
import json
import os
import subprocess
import sys
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "plugins" / "ai-layer" / "hooks" / "guard.py"
FAKE = "a1B2c3D4e5F6g7H8i9J0k1L2"  # 24 chars, letters and digits, not a real secret


def run(mode, tool_input, cwd=None, env=None):
    event = {"tool_input": tool_input, "cwd": str(cwd) if cwd else None}
    proc = subprocess.run([sys.executable, str(GUARD), mode], input=json.dumps(event), capture_output=True,
                          text=True, env={**os.environ, **(env or {})})
    return proc.returncode, proc.stderr


def blocked(mode, tool_input, **kw):
    return run(mode, tool_input, **kw)[0] == 2


# --- read
def test_read_blocks_dotenv_and_credentials():
    for path in (".env", "app/.env.local", "/home/u/.ssh/id_ed25519", "certs/server.pem", "/u/.aws/credentials"):
        assert blocked("read", {"file_path": path}), path


def test_read_allows_templates_and_ordinary_files():
    for path in (".env.example", "app/.env.sample", "src/environment.ts", "/home/u/.ssh/id_ed25519.pub", "README.md"):
        assert not blocked("read", {"file_path": path}), path


def test_grep_path_on_dotenv_is_blocked():
    assert blocked("read", {"pattern": "KEY", "path": "backend/.env"})


# --- write
def test_write_blocks_dotenv_file():
    assert blocked("write", {"file_path": ".env", "content": "A=1"})


def test_write_blocks_prefixed_and_camelcase_names():
    for line in (f'OPENAI_API_KEY="{FAKE}"', f'STRIPE_SECRET_KEY = "{FAKE}"', f'clientSecret: "{FAKE}"',
                 f"api_key = '{FAKE}'", f"export AWS_SECRET_ACCESS_KEY={FAKE}"):
        assert blocked("write", {"file_path": "config.py", "content": line}), line


def test_write_blocks_known_token_shapes():
    assert blocked("write", {"file_path": "a.txt", "content": "ghp_" + "A1b2" * 9})
    assert blocked("write", {"file_path": "a.txt", "new_string": "-----BEGIN " + "PRIVATE KEY-----"})


def test_write_allows_ordinary_code():
    for line in ('api_key = os.environ["OPENAI_API_KEY"]', 'password = "your-password-here-please"',
                 "token = get_token_from_provider_for_user(user)", 'secret_name = "user_password_confirmation"',
                 "API_KEY=${API_KEY}", 'Contact: someone@example.com', 'max_tokens = 4096',
                 'token_url = "https://example.com/oauth/token"'):
        assert not blocked("write", {"file_path": "app.py", "content": line}), line


def test_multiedit_is_scanned():
    assert blocked("write", {"file_path": "a.py", "edits": [{"new_string": f'TOKEN = "{FAKE}"'}]})


# --- bash
def test_bash_blocks_printing_dotenv():
    for cmd in ("cat .env", "grep KEY backend/.env", "sed -n p .env", "source .env", "head -3 .env.production",
                "echo K=v > .env", "cd app && cat .env", "cat ~/.ssh/id_rsa"):
        assert blocked("bash", {"command": cmd}), cmd


def test_bash_allows_harmless_dotenv_commands():
    for cmd in ("cp .env.example .env", "ls -la .env", "cat .env.example", "test -f .env && echo yes",
                "git check-ignore .env", "cp .env worktrees/x/.env", "npm run env:check", "echo $HOME"):
        assert not blocked("bash", {"command": cmd}), cmd


def test_bash_blocks_catastrophic_rm_only():
    for cmd in ("rm -rf /", "rm -rf ~", "rm -fr $HOME", "rm -rf ..", "rm -rf *", "sudo rm -rf /usr", "rm -r -f ."):
        assert blocked("bash", {"command": cmd}), cmd
    for cmd in ("rm -rf node_modules", "rm -rf ./dist build", "rm -rf /tmp/scratch/x", "rm file.txt", "rm -r old"):
        assert not blocked("bash", {"command": cmd}), cmd


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})


def repo_with(tmp_path, staged):
    git(tmp_path, "init", "-q")
    (tmp_path / "a.py").write_text("x = 1\n")
    git(tmp_path, "add", "a.py")
    git(tmp_path, "commit", "-qm", "init")
    (tmp_path / "a.py").write_text(f'x = 1\nAPI_TOKEN = "{FAKE}"\n')
    if staged:
        git(tmp_path, "add", "a.py")
    return tmp_path


def test_commit_blocks_staged_secret(tmp_path):
    assert blocked("bash", {"command": "git commit -m fix"}, cwd=repo_with(tmp_path, staged=True))


def test_commit_dash_a_blocks_unstaged_secret(tmp_path):
    assert blocked("bash", {"command": "git commit -am fix"}, cwd=repo_with(tmp_path, staged=False))


def test_add_then_commit_blocks_unstaged_secret(tmp_path):
    assert blocked("bash", {"command": "git add a.py && git commit -m fix"}, cwd=repo_with(tmp_path, staged=False))


def test_plain_commit_ignores_unstaged_secret(tmp_path):
    assert not blocked("bash", {"command": "git commit -m fix"}, cwd=repo_with(tmp_path, staged=False))


def test_commit_message_is_scanned(tmp_path):
    repo = repo_with(tmp_path, staged=False)
    assert blocked("bash", {"command": f"git commit -m 'TOKEN=\"{FAKE}\"'"}, cwd=repo)


# --- switches and failure modes
def test_reason_never_prints_the_value():
    code, err = run("write", {"file_path": "a.py", "content": f'API_KEY = "{FAKE}"'})
    assert code == 2 and FAKE not in err


def test_off_switch_and_bad_input():
    assert not blocked("read", {"file_path": ".env"}, env={"AI_LAYER_GUARD": "off"})
    proc = subprocess.run([sys.executable, str(GUARD), "read"], input="not json", capture_output=True, text=True)
    assert proc.returncode == 0
