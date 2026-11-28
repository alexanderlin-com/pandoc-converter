# pandoc-converter

A Python script that converts Markdown files to DOCX/PDF with dynamic filenames based on YAML frontmatter.

## What It Does

- Converts `.md` files to `.docx` or `.pdf` using pandoc
- Generates filenames automatically from YAML frontmatter
- Supports batch conversion (single file or entire folders)
- Zero external dependencies (pure Python stdlib)

## How It Works

If the folder has a Longform `Index.md`, chapters follow the index:

- Chapter numbers come from scene order in the index.
- Chapter titles are the scene filenames. Purely numeric filenames (`1.md`, `2.md`) get no title.
- Numbers are padded to the width of the chapter count: 9 chapters give `Ch1`, 12 give `Ch01`.
- Prologue, Epilogue and Interlude are not numbered.
- Output: `Story Ch01 — Chapter Title`. Files in the folder but not in the index are skipped.

Without an index (compiled manuscripts, single notes), the output is named after the `title` in the frontmatter (or a Longform single-note `title`), or else the markdown filename. Existing files are overwritten: the markdown notes are the source of truth.

The body is read the way Obsidian shows it (the note itself is never changed):

- Every line is its own paragraph, so no blank lines are needed between paragraphs.
- `---`, `***` and `___` lines are always scene breaks. Only a block on the first line that looks like YAML is read as frontmatter.
- A `>` line straight after text is still a quote.
- Lists, tables and code blocks are left as they are.

All outputs default to `~/Dropbox/Pandoc/` unless specified otherwise.

## Installation

### macOS
```bash
# Make executable
chmod +x convert.py

# Symlink to PATH
sudo ln -s ~/path/to/convert.py /usr/local/bin/mdconvert
```

### Windows
Create `mdconvert.bat`:
```bat
@echo off
python "C:\path\to\convert.py" %*
```
Add the folder to your system PATH.

## Usage
```bash
# Convert single file
mdconvert myfile.md docx

# Convert all .md files in current directory
mdconvert

# Convert specific folder
mdconvert ~/Documents/MyNotes pdf

# Custom output directory
mdconvert ~/Documents/MyNotes pdf ~/Desktop
```

## YAML Assumptions

This script is built for my personal writing workflow.

### For story scenes:
Scenes have no YAML. Their order lives in the Longform `Index.md`, and their chapter title is the filename:
```yaml
---
longform:
  format: scenes
  title: Story Title
  sceneFolder: /
  scenes:
    - Chapter Name
    - Another Chapter
---
```

### For other documents:
```yaml
---
title: "Document Title"
type: "Journal"
---
```

**Note:** The script strips Obsidian wiki-links (`[[...]]`) and Templater syntax (`<% %>`) automatically.

You can (and should) customize the filename logic in the script to match your own YAML structure.

## Requirements

- Python 3.6+
- [pandoc](https://pandoc.org/installing.html) installed and in PATH

## License

Do whatever you want with it. It's a script.
