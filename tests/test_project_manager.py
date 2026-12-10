"""Unit tests: project save/load (ذخیره و باز کردن پروژه)."""

import json
import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.project.project_manager import ProjectManager
from core.translation.text_analyzer import TextAnalyzer
from core.translation.translation_manager import TranslationManager
from core.utils.exceptions import ProjectError


CONTENT = "Hello {NAME}\n\nSecond line\n"


def build_state():
    analysis = TextAnalyzer().analyze(CONTENT)
    manager = TranslationManager()
    manager.load_entries(analysis["entries"])
    manager.update_translation(1, "سلام __LF_PH_0__")
    return manager


@pytest.fixture
def project_manager():
    return ProjectManager()


def test_save_and_load_roundtrip(project_manager, tmp_path):
    manager = build_state()
    path = str(tmp_path / "my_project.locforge.json")

    saved = project_manager.save_project(
        path, "/fake/source.txt",
        {"name": "source.txt", "size": 20, "line_count": 3, "encoding": "utf-8",
         "newline": "LF", "has_final_newline": True},
        CONTENT, manager.entries,
        {"provider": "openai", "model": "gpt-4o-mini", "batch_size": 40},
    )
    assert os.path.exists(saved)
    assert saved.endswith(".locforge.json")

    data = project_manager.load_project(saved)
    assert data["project_name"] == "my_project"
    assert data["content"] == CONTENT
    assert data["metadata"].name == "source.txt"
    assert data["metadata"].encoding == "utf-8"
    assert len(data["entries"]) == 2
    assert data["settings"]["batch_size"] == 40


def test_project_restores_translations(project_manager, tmp_path):
    manager = build_state()
    path = str(tmp_path / "proj.locforge.json")
    project_manager.save_project(path, "/fake/src.txt", {}, CONTENT, manager.entries, {})

    fresh = ProjectManager()
    data = fresh.load_project(path)
    statuses = {e["id"]: e["status"] for e in data["entries"]}
    assert statuses[1] == "translated"
    assert statuses[2] == "pending"
    entry1 = next(e for e in data["entries"] if e["id"] == 1)
    assert entry1["translated"] == "سلام {NAME}"


def test_project_embeds_source_content(project_manager, tmp_path):
    manager = build_state()
    path = str(tmp_path / "embed.locforge.json")
    project_manager.save_project(path, "/fake/src.txt", {}, CONTENT, manager.entries, {})
    document = json.loads(open(path, encoding="utf-8").read())
    assert document["source"]["embedded"] is True
    assert document["source"]["content_b64"]  # compressed content present


def test_project_without_embed_requires_source(project_manager, tmp_path):
    manager = build_state()
    path = str(tmp_path / "noembed.locforge.json")
    saved = project_manager.save_project(
        path, "/fake/src.txt", {}, CONTENT, manager.entries, {}
    )
    document = json.loads(open(saved, encoding="utf-8").read())
    document["source"]["content_b64"] = None  # simulate non-embedded
    open(saved, "w", encoding="utf-8").write(json.dumps(document))

    fresh = ProjectManager()
    with pytest.raises(ProjectError):
        fresh.load_project(saved)


def test_load_missing_project_raises(project_manager):
    with pytest.raises(ProjectError):
        project_manager.load_project("/nowhere/none.locforge.json")


def test_load_corrupt_project_raises(project_manager, tmp_path):
    path = tmp_path / "corrupt.locforge.json"
    path.write_text("{ this is not json", encoding="utf-8")
    with pytest.raises(ProjectError):
        project_manager.load_project(str(path))


def test_load_wrong_format_raises(project_manager, tmp_path):
    path = tmp_path / "wrong.locforge.json"
    path.write_text(json.dumps({"format": "something-else"}), encoding="utf-8")
    with pytest.raises(ProjectError):
        project_manager.load_project(str(path))


def test_project_file_extension_appended(project_manager, tmp_path):
    manager = build_state()
    saved = project_manager.save_project(
        str(tmp_path / "noext"), "/fake/src.txt", {}, CONTENT, manager.entries, {}
    )
    assert saved.endswith(".locforge.json")


def test_failed_status_persisted(project_manager, tmp_path):
    manager = build_state()
    manager.apply_ai_result(2, None, error="placeholder dropped")
    path = str(tmp_path / "failed.locforge.json")
    project_manager.save_project(path, "/f.txt", {}, CONTENT, manager.entries, {})

    data = ProjectManager().load_project(path)
    entry2 = next(e for e in data["entries"] if e["id"] == 2)
    assert entry2["status"] == "failed"
    assert entry2["error"] == "placeholder dropped"
