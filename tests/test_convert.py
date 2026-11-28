"""
Black-box tests: run the converter on fixture notes and inspect the .docx it
writes. They only rely on the command-line interface, so they keep working
when the code inside is rearranged.

Requires pandoc on PATH.
"""
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


# ============================================================
# HELPERS
# ============================================================
def run(*args, expect=0):
    """Run the converter and return its output. Fails on an unexpected exit code."""
    # Import from this checkout, whether or not the package is installed
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    result = subprocess.run(
        [sys.executable, "-m", "pandoc_converter", *map(str, args)],
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert result.returncode == expect, result.stdout + result.stderr
    return result.stdout


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def write_index(folder, title, scenes):
    lines = ["---", "longform:", "  format: scenes", f"  title: {title}",
             "  sceneFolder: /", "  scenes:"]
    lines += [f"    - {s}" for s in scenes]
    lines += ["  ignoredFiles: []", "---", ""]
    write(folder / "Index.md", "\n".join(lines))


def stringify(inlines):
    out = []
    for el in inlines:
        t, c = el["t"], el.get("c")
        if t == "Str":
            out.append(c)
        elif t in ("Space", "SoftBreak", "LineBreak"):
            out.append(" ")
        elif t == "Code":
            out.append(c[1])
        elif t == "Quoted":
            out.append('"' + stringify(c[1]) + '"')
        elif t in ("Emph", "Strong", "Underline", "Strikeout", "SmallCaps"):
            out.append(stringify(c))
        elif t == "Span":
            out.append(stringify(c[1]))
    return "".join(out)


def blocks(docx):
    """Top-level blocks of a .docx as (type, text) pairs."""
    doc = json.loads(subprocess.run(
        ["pandoc", "-f", "docx", "-t", "json", str(docx)],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout)
    out = []
    for b in doc["blocks"]:
        if b["t"] in ("Para", "Plain"):
            out.append((b["t"], stringify(b["c"])))
        elif b["t"] == "Header":
            out.append(("Header", stringify(b["c"][2])))
        else:
            out.append((b["t"], ""))
    return out


def paragraphs(docx):
    return [text for kind, text in blocks(docx) if kind == "Para"]


def styles(docx):
    with zipfile.ZipFile(docx) as z:
        return z.read("word/document.xml").decode("utf-8")


def outputs(folder):
    return sorted(p.name for p in folder.glob("*.docx"))


# ============================================================
# CHAPTER NAMING FROM Index.md
# ============================================================
def test_index_order_sets_chapter_numbers(tmp_path):
    story = tmp_path / "Story"
    write_index(story, "My Story", ["Zebra", "Apple", "Mango"])
    for s in ["Zebra", "Apple", "Mango"]:
        write(story / f"{s}.md", f"Text of {s}.\n")

    run(story, "docx", tmp_path / "out")

    assert outputs(tmp_path / "out") == [
        "My Story Ch1 — Zebra.docx",
        "My Story Ch2 — Apple.docx",
        "My Story Ch3 — Mango.docx",
    ]


def test_numeric_filenames_get_no_title_and_padding_matches_total(tmp_path):
    story = tmp_path / "Story"
    scenes = [str(n) for n in range(1, 13)]
    write_index(story, "Numbers", scenes)
    for s in scenes:
        write(story / f"{s}.md", f"Text {s}.\n")

    run(story, "docx", tmp_path / "out")

    names = outputs(tmp_path / "out")
    assert "Numbers Ch01.docx" in names
    assert "Numbers Ch12.docx" in names
    assert len(names) == 12


def test_quoted_numeric_scene_names(tmp_path):
    story = tmp_path / "Story"
    write(story / "Index.md",
          "---\nlongform:\n  title: Q\n  sceneFolder: /\n  scenes:\n"
          "    - \"1\"\n    - '2'\n---\n")
    write(story / "1.md", "One.\n")
    write(story / "2.md", "Two.\n")

    run(story, "docx", tmp_path / "out")

    assert outputs(tmp_path / "out") == ["Q Ch1.docx", "Q Ch2.docx"]


def test_prologue_and_epilogue_are_not_numbered(tmp_path):
    story = tmp_path / "Story"
    scenes = ["Prologue", "Start", "End", "Epilogue"]
    write_index(story, "S", scenes)
    for s in scenes:
        write(story / f"{s}.md", "Text.\n")

    run(story, "docx", tmp_path / "out")

    assert set(outputs(tmp_path / "out")) == {
        "S — Prologue.docx", "S Ch1 — Start.docx",
        "S Ch2 — End.docx", "S — Epilogue.docx",
    }


def test_nested_scenes_are_flattened_in_order(tmp_path):
    story = tmp_path / "Story"
    write(story / "Index.md",
          "---\nlongform:\n  title: N\n  sceneFolder: /\n  scenes:\n"
          "    - Parent\n      - Child\n    - Last\n---\n")
    for s in ["Parent", "Child", "Last"]:
        write(story / f"{s}.md", "Text.\n")

    run(story, "docx", tmp_path / "out")

    assert outputs(tmp_path / "out") == [
        "N Ch1 — Parent.docx", "N Ch2 — Child.docx", "N Ch3 — Last.docx",
    ]


def test_scenes_not_in_index_are_skipped_and_reported(tmp_path):
    story = tmp_path / "Story"
    write_index(story, "S", ["Listed"])
    write(story / "Listed.md", "Text.\n")
    write(story / "Stray.md", "Text.\n")

    out = run(story, "docx", tmp_path / "out")

    assert outputs(tmp_path / "out") == ["S Ch1 — Listed.docx"]
    assert "Skipped (not in index): Stray.md" in out


def test_missing_scene_is_reported(tmp_path):
    story = tmp_path / "Story"
    write_index(story, "S", ["Here", "Gone"])
    write(story / "Here.md", "Text.\n")

    out = run(story, "docx", tmp_path / "out", expect=1)

    assert "not found: Gone.md" in out
    assert "Failed: 1" in out
    assert outputs(tmp_path / "out") == ["S Ch1 — Here.docx"]


def test_missing_input_exits_with_error(tmp_path):
    run(tmp_path / "nope.md", "docx", tmp_path / "out", expect=1)


def test_reference_doc_styles_are_applied(tmp_path):
    write(tmp_path / "s.md", "Text.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")

    with zipfile.ZipFile(tmp_path / "out" / "s.docx") as z:
        assert 'w:styleId="SceneBreak"' in z.read("word/styles.xml").decode("utf-8")


def test_single_scene_uses_its_index(tmp_path):
    story = tmp_path / "Story"
    write_index(story, "S", ["One", "Two"])
    write(story / "One.md", "Text.\n")
    write(story / "Two.md", "Text.\n")

    run(story / "Two.md", "docx", tmp_path / "out")

    assert outputs(tmp_path / "out") == ["S Ch2 — Two.docx"]


@pytest.mark.skipif(sys.platform == "win32", reason="':' is not allowed in Windows filenames")
def test_unsafe_characters_are_removed_from_filenames(tmp_path):
    story = tmp_path / "Story"
    write(story / "Index.md",
          "---\nlongform:\n  title: \"Title: Two\"\n  sceneFolder: /\n  scenes:\n"
          "    - \"It's: Quoted\"\n---\n")
    write(story / "It's: Quoted.md", "Text.\n")

    run(story, "docx", tmp_path / "out")

    assert outputs(tmp_path / "out") == ["Title Two Ch1 — It's Quoted.docx"]


def test_single_chapter_files_have_no_heading(tmp_path):
    story = tmp_path / "Story"
    write_index(story, "S", ["Chapter Name"])
    write(story / "Chapter Name.md", "First line.\nSecond line.\n")

    run(story, "docx", tmp_path / "out")

    kinds = [k for k, _ in blocks(tmp_path / "out" / "S Ch1 — Chapter Name.docx")]
    assert "Header" not in kinds


# ============================================================
# NAMING WITHOUT AN INDEX
# ============================================================
def test_title_from_frontmatter(tmp_path):
    write(tmp_path / "note.md", "---\ntitle: \"Journal Entry\"\ntype: Journal\n---\nDay one.\n")
    run(tmp_path / "note.md", "docx", tmp_path / "out")
    assert outputs(tmp_path / "out") == ["Journal Entry.docx"]


def test_title_from_longform_single_note(tmp_path):
    write(tmp_path / "Burn.md",
          "---\nlongform:\n  format: single\n  title: Burned\n---\nText.\n")
    run(tmp_path / "Burn.md", "docx", tmp_path / "out")
    assert outputs(tmp_path / "out") == ["Burned.docx"]


def test_filename_when_no_frontmatter(tmp_path):
    write(tmp_path / "Manuscript.md", "# Chapter 1 — A\n\nText.\n")
    run(tmp_path / "Manuscript.md", "docx", tmp_path / "out")
    assert outputs(tmp_path / "out") == ["Manuscript.docx"]


def test_batch_without_index_skips_index_file(tmp_path):
    folder = tmp_path / "notes"
    write(folder / "a.md", "A.\n")
    write(folder / "Index.md", "Not a Longform index.\n")
    run(folder, "docx", tmp_path / "out")
    assert outputs(tmp_path / "out") == ["a.docx"]


# ============================================================
# FRONTMATTER VS SCENE BREAKS
# ============================================================
def test_dialogue_between_rules_is_not_metadata(tmp_path):
    write(tmp_path / "s.md", "She waited.\n---\nKana: you coming?\n---\nShe left.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")

    assert blocks(tmp_path / "out" / "s.docx") == [
        ("Para", "She waited."),
        ("HorizontalRule", ""),
        ("Para", "Kana: you coming?"),
        ("HorizontalRule", ""),
        ("Para", "She left."),
    ]


def test_note_starting_with_rule_is_not_frontmatter(tmp_path):
    write(tmp_path / "s.md", "---\nKana: hi there.\nShe said so.\n---\nEnd.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")

    assert paragraphs(tmp_path / "out" / "s.docx") == ["Kana: hi there.", "She said so.", "End."]


def test_all_break_styles_become_rules(tmp_path):
    write(tmp_path / "s.md", "A\n---\nB\n***\nC\n___\nD\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")

    kinds = [k for k, _ in blocks(tmp_path / "out" / "s.docx")]
    assert kinds.count("HorizontalRule") == 3
    assert "Header" not in kinds


def test_frontmatter_title_is_kept_as_metadata(tmp_path):
    write(tmp_path / "s.md", "---\ntitle: Kept\n---\nBody.\n---\nMore.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")

    meta = subprocess.run(
        ["pandoc", "-f", "docx", "-s", "-t", "markdown", str(tmp_path / "out" / "Kept.docx")],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    assert "title: Kept" in meta


# ============================================================
# ONE LINE = ONE PARAGRAPH
# ============================================================
def test_every_line_is_a_paragraph(tmp_path):
    write(tmp_path / "s.md", "One.\nTwo.\nThree.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")
    assert paragraphs(tmp_path / "out" / "s.docx") == ["One.", "Two.", "Three."]


def test_mixed_quotes_do_not_join_lines(tmp_path):
    write(tmp_path / "s.md", '"She saw?"\n"Obviously.”\n“Can’t let her go.”\n"No."\n')
    run(tmp_path / "s.md", "docx", tmp_path / "out")
    assert len(paragraphs(tmp_path / "out" / "s.docx")) == 4


def test_stray_leading_spaces_do_not_join_lines(tmp_path):
    write(tmp_path / "s.md", " One with a space.\n Two with a space.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")
    assert paragraphs(tmp_path / "out" / "s.docx") == ["One with a space.", "Two with a space."]


def test_quote_straight_after_text(tmp_path):
    write(tmp_path / "s.md", "She replied.\n> Oh, hey.\n> How are you?\nShe waited.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")

    docx = tmp_path / "out" / "s.docx"
    assert not any(p.startswith(">") for p in paragraphs(docx))
    assert styles(docx).count('w:val="BlockText"') == 2


def test_lists_tables_and_code_are_untouched(tmp_path):
    write(tmp_path / "s.md",
          "Before.\n- one\n- two\n  still two\nAfter.\n"
          "| a | b |\n|---|---|\n| 1 | 2 |\n"
          "```\nline one\n---\nline two\n```\nEnd.\n")
    run(tmp_path / "s.md", "docx", tmp_path / "out")

    result = blocks(tmp_path / "out" / "s.docx")
    kinds = [k for k, _ in result]
    assert kinds.count("BulletList") == 1
    assert kinds.count("Table") == 1
    assert "HorizontalRule" not in kinds
    assert ("Para", "Before.") in result and ("Para", "End.") in result
