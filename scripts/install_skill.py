"""Install the shared skill and separate private account guidance."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from beli_cadence.source import check_label

SOURCE = Path(__file__).resolve().parents[1] / "skills" / "beli-cadence"
CONTEXT = "context.local.md"


def account_context(source, accounts):
    labels = accounts.split()
    if not labels:
        local = source / CONTEXT
        if local.is_symlink() or not local.is_file():
            raise ValueError(f"Provide {CONTEXT} or specify ACCOUNTS.")
        contents = local.read_bytes()
        if not contents.strip():
            raise ValueError(f"Empty {CONTEXT}.")
        return contents
    if labels == ["single-account"]:
        return b"Single-account mode: use the sole configured account for solo queries.\n"
    if "single-account" in labels or len(set(accounts.lower().split())) != len(labels):
        raise ValueError("Use distinct account labels or single-account alone.")
    for label in labels:
        check_label(label)
    return ("# Local Beli accounts\n\n" + "".join(f"- `--account {x}`\n" for x in labels)).encode()


def install(source, directory, accounts):
    context = account_context(source, accounts)
    skill = (source / "SKILL.md").read_bytes()
    dest = directory / source.name
    if dest.is_symlink() or dest.resolve() == source.resolve():
        raise ValueError("Refusing linked or in-place skill installation.")
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    files = {CONTEXT: context, "SKILL.md": skill}
    for name, data in files.items():
        path = dest / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"Unsafe destination for {name}.")
        if name == CONTEXT and path.exists() and path.read_bytes() != data:
            raise ValueError(f"Resolve differing {path} before reinstalling.")
    for name, data in files.items():
        with NamedTemporaryFile(dir=dest, delete=False) as out:
            out.write(data)
        Path(out.name).replace(dest / name)
    print(f"Installed beli-cadence skill to {dest}")


def skills_dir(env):
    homes = {
        "openclaw": ("OPENCLAW_HOME", ".openclaw"),
        "codex": ("CODEX_HOME", ".codex"),
        "claude": ("CLAUDE_CONFIG_DIR", ".claude"),
    }
    target = env.get("SKILL_TARGET", "openclaw")
    if target not in homes:
        raise ValueError("Expected SKILL_TARGET=openclaw, codex or claude.")
    key, default = homes[target]
    home = env.get(key, Path.home() / default)
    directory = env.get("SKILLS_DIR", Path(home) / "skills")
    if not directory or not home:
        raise ValueError("Empty skill destination.")
    return Path(directory)


if __name__ == "__main__":
    try:
        install(SOURCE, skills_dir(os.environ), os.environ.get("ACCOUNTS", ""))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
