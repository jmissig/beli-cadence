"""Exercise the installer with synthetic context, never an operator's mapping."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL = "beli-cadence"


@pytest.fixture
def setup_skill(tmp_path):
    source = tmp_path / "skills" / SKILL
    source.mkdir(parents=True)
    shutil.copy(ROOT / "skills" / SKILL / "SKILL.md", source)
    script = tmp_path / "scripts" / "install_skill.py"
    script.parent.mkdir()
    shutil.copy(ROOT / "scripts" / script.name, script)

    def run(**options):
        env = {"HOME": str(tmp_path), "PATH": os.environ["PATH"], **options}
        return subprocess.run(
            [sys.executable, str(script)], cwd=tmp_path, env=env, text=True, capture_output=True
        )

    return source, run


def test_private_install_and_reinstall(setup_skill, tmp_path):
    source, run = setup_skill
    dest = tmp_path / ".openclaw" / "skills" / SKILL
    assert run().returncode and not dest.exists()
    context = source / "context.local.md"
    context.write_text("Example → --account example")
    (source / "other.md").write_text("unrelated")
    assert run().returncode == run().returncode == 0
    assert {p.name for p in dest.iterdir()} == {"SKILL.md", context.name}
    for path in dest.iterdir():
        assert path.read_bytes() == (source / path.name).read_bytes()
        assert not path.stat().st_mode & 0o077
    (dest / context.name).write_text("local edit")
    assert run().returncode
    assert (dest / context.name).read_text() == "local edit"


@pytest.mark.parametrize("target", ["openclaw", "codex", "claude"])
def test_target_and_override(setup_skill, tmp_path, target):
    source, run = setup_skill
    (source / "context.local.md").write_text("not for this target")
    assert run(SKILL_TARGET=target, ACCOUNTS="one two").returncode == 0
    dest = tmp_path / f".{target}" / "skills" / SKILL
    text = (dest / "context.local.md").read_text()
    assert "--account one" in text and "--account two" in text and "not for" not in text
    override = tmp_path / "other skills"
    assert run(SKILLS_DIR=str(override), ACCOUNTS="single-account").returncode == 0
    assert "Single-account" in (override / SKILL / "context.local.md").read_text()


@pytest.mark.parametrize("accounts", ["one ONE", "../escape", "one single-account"])
def test_reject_bad_labels(setup_skill, tmp_path, accounts):
    _, run = setup_skill
    assert run(ACCOUNTS=accounts).returncode
    assert not (tmp_path / ".openclaw").exists()
