"""The shared AI brain: pointer files stay pointed, and brain/brain.py does what it says."""

import importlib.util
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location("brain_cli", ROOT / "brain" / "brain.py")
brain = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(brain)

# Every tool-specific instruction file, and the text that makes it defer to AGENTS.md.
POINTERS = {
    "CLAUDE.md": "@AGENTS.md",
    "GEMINI.md": "@./AGENTS.md",
    ".github/copilot-instructions.md": "AGENTS.md",
    ".aider.conf.yml": "- AGENTS.md",
}


@pytest.mark.parametrize("path, needle", POINTERS.items())
def test_tool_files_point_at_agents_md(path, needle):
    text = (ROOT / path).read_text(encoding="utf-8")
    assert needle in text
    # A pointer, not a second copy of the rules that could drift apart.
    assert len(text.splitlines()) < 25


def test_brain_files_exist_and_agents_md_names_them():
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for name in ("brain/STATUS.md", "brain/LOG.md", "brain/DECISIONS.md"):
        assert (ROOT / name).is_file()
        assert name in agents


def test_real_log_keeps_its_marker_and_has_entries():
    text = (ROOT / "brain" / "LOG.md").read_text(encoding="utf-8")
    assert brain.MARKER in text
    assert brain.log_entries(text), "LOG.md has no entries under the marker"


@pytest.fixture
def project(tmp_path):
    """A throwaway copy of the brain, so tests never edit the real one."""
    (tmp_path / "brain").mkdir()
    for name in ("AGENTS.md", "brain/STATUS.md", "brain/DECISIONS.md", "brain/LOG.md"):
        shutil.copy(ROOT / name, tmp_path / name)
    (tmp_path / "bot").mkdir()
    (tmp_path / "bot" / "tricky.py").write_text('DOC = """\n```\nnot the end\n```\n"""\n')
    (tmp_path / ".env").write_text("TELEGRAM_BOT_TOKEN=real-secret\n")
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01\x02")
    return tmp_path


def test_log_entry_goes_on_top(project):
    before = brain.log_entries((project / "brain" / "LOG.md").read_text(encoding="utf-8"))
    entry = brain.format_entry(ai="ChatGPT", did="Fixed Uzbek month names.",
                               branch="main", date="2027-01-02",
                               tests="pytest -> 90 passed", next_step="Ship it.")
    brain.add_log_entry(project, entry)

    after = brain.log_entries((project / "brain" / "LOG.md").read_text(encoding="utf-8"))
    assert len(after) == len(before) + 1
    assert after[0].startswith("## 2027-01-02 · ChatGPT · branch `main`")
    assert "- **Next:** Ship it." in after[0]
    assert after[1:] == before


def test_log_entry_says_when_tests_were_not_run():
    entry = brain.format_entry(ai="Gemini", did="x", branch="b", date="d")
    assert "- **Tests:** not run" in entry
    assert "**Next:**" not in entry


def test_log_command_refuses_a_log_without_marker(project):
    (project / "brain" / "LOG.md").write_text("# Log\n\nmarker deleted\n")
    with pytest.raises(SystemExit):
        brain.add_log_entry(project, "## entry")


def test_pack_has_the_brain_and_only_the_newest_entries(project):
    for i in range(5):
        brain.add_log_entry(project, f"## 2027-01-0{i + 1} · Bot{i} · branch `b`\n\n- **Did:** {i}")

    pack = brain.build_pack(project, entries=2, date="2027-02-01")

    for name in ("AGENTS.md", "brain/STATUS.md", "brain/DECISIONS.md"):
        assert f"===== BEGIN {name} =====" in pack
    assert "Bot4" in pack and "Bot3" in pack
    assert "Bot2" not in pack
    assert "**wrap up**" in pack


def test_pack_fences_code_so_inner_backticks_cannot_end_it(project):
    pack = brain.build_pack(project, files=[str(project / "bot")])
    block = pack.split("===== BEGIN bot/tricky.py =====\n", 1)[1]
    assert block.startswith("````python\n")
    assert "\n````\n===== END bot/tricky.py =====" in block


def test_pack_never_includes_secrets_or_binaries(project):
    pack = brain.build_pack(project, files=[str(project / ".env"), str(project / "blob.bin")],
                            include_all=True)
    assert "real-secret" not in pack
    assert "BEGIN .env =====" not in pack
    assert "BEGIN blob.bin" not in pack


@pytest.mark.parametrize("name, secret", [
    (".env", True), (".env.production", True), ("deploy/key.pem", True),
    (".env.example", False), ("bot/config.py", False),
])
def test_is_secret(name, secret):
    assert brain.is_secret(name) is secret
