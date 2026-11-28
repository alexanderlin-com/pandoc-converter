"""Convert Obsidian Markdown notes to DOCX/PDF with pandoc."""
import sys
import os
import subprocess
import tempfile
import json
import re
from pathlib import Path

# ============================================================
# OUTPUT DIRECTORY CONFIGURATION
# ============================================================
OUTPUT_DIR = Path.home() / "Dropbox" / "Pandoc"

# ============================================================
# REFERENCE DOCUMENT PATH
# ============================================================
# Ships with the package so styling changes are versioned with the code.
REFERENCE_DOC = Path(__file__).resolve().parent / "reference.docx"

# ============================================================
# IGNORED FILES
# ============================================================
IGNORED_FILES = {'index.md', 'Index.md', 'INDEX.md'}

# ============================================================
# LUA FILTER PATH
# ============================================================
# DINKUS_FILTER = Path.home() / "Dropbox" / "Scripts" / "dinkus-filter.lua"

# ============================================================
# CHAPTER RULES
# ============================================================
# Scenes with these titles are not numbered and do not consume a chapter
# number. Matches build-manuscript.js in the Longform workflow.
UNNUMBERED = re.compile(r'^(prologue|epilogue|interlude)\b', re.IGNORECASE)

# ============================================================
# MARKDOWN PATTERNS
# ============================================================
# YAML frontmatter: only a block that opens on the very first line.
FRONTMATTER = re.compile(
    r'\A---[ \t]*\r?\n(.*?\r?\n)?(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z)', re.DOTALL
)
# A line made only of three or more -, * or _ (a scene break).
THEMATIC_BREAK = re.compile(r'^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$')
CODE_FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
LIST_ITEM = re.compile(r'^\s*(?:[-*+]|\d+[.)])\s')
TABLE_ROW = re.compile(r'^\s*\|')
# A top-level YAML line: `key:` or `key: value`.
YAML_KEY = re.compile(r'^[^\s#:-][^:]*:(?:\s|$)')

# ============================================================
# YAML PARSER (NO DEPENDENCIES)
# ============================================================
def parse_scalar(value):
    """Turn a YAML scalar into a string (or list, for inline [a, b])."""
    value = value.strip()

    if value.startswith('[') and value.endswith(']'):
        inner = value[1:-1].strip()
        return [parse_scalar(v) for v in inner.split(',')] if inner else []

    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            value = json.loads(value)
        except ValueError:
            value = value[1:-1]
    elif len(value) >= 2 and value[0] == value[-1] == "'":
        value = value[1:-1].replace("''", "'")

    # Remove Obsidian wiki-links [[ ]]
    value = re.sub(r'\[\[.*?\]\]', '', value).strip()

    # Remove templater syntax <% %>
    value = re.sub(r'<%.*?%>', '', value).strip()

    return value


def parse_yaml(block):
    """
    Parse the small YAML subset Obsidian writes: top-level scalars, one level
    of nested mappings (e.g. `longform:`) and block lists. Nested list items
    (Longform sub-scenes) are flattened in order.
    """
    data = {}
    parent = None    # nested mapping under the current top-level key
    pending = None   # (container, key) of the last key with no inline value

    for raw in block.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith('#'):
            continue

        indent = len(raw) - len(raw.lstrip())

        if stripped == '-' or stripped.startswith('- '):
            if pending:
                container, key = pending
                if not isinstance(container[key], list):
                    container[key] = []
                item = parse_scalar(stripped[1:])
                if item:
                    container[key].append(item)
            continue

        if ':' not in stripped:
            continue

        key, value = stripped.split(':', 1)
        key = key.strip()

        if indent == 0:
            container = data
        elif isinstance(parent, dict):
            container = parent
        else:
            continue

        if value.strip():
            container[key] = parse_scalar(value)
            pending = None
            if indent == 0:
                parent = None
        else:
            container[key] = {}
            pending = (container, key)
            if indent == 0:
                parent = container[key]

    return data


def looks_like_yaml(block):
    """True if every top-level line is a `key:` line (not prose between rules)."""
    lines = [l for l in block.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    top_level = [l for l in lines if not l[0].isspace() and not l.startswith('-')]
    return bool(top_level) and all(YAML_KEY.match(l) for l in top_level)


def split_frontmatter(content):
    """
    Split a note into (yaml_text, metadata, body). A leading `---` block only
    counts as frontmatter if its contents look like YAML; otherwise the `---`
    is a scene break and the whole note is body.
    """
    match = FRONTMATTER.match(content)
    if match:
        block = match.group(1) or ''
        if not block.strip() or looks_like_yaml(block):
            return block, parse_yaml(block), content[match.end():]
    return '', {}, content

# ============================================================
# BODY CLEANUP
# ============================================================
def prepare_body(body):
    """
    Make pandoc see the note the way Obsidian shows it. The note on disk is
    never changed; only the copy sent to pandoc.

    - Every line is its own paragraph. Notes are written one paragraph per
      line, and Markdown would otherwise join those lines together (and pair
      quote marks across them).
    - ---, *** and ___ lines are always scene breaks. Without a blank line
      above, `---` under a line of text turns that line into a heading.
    - A `>` line straight after text is still a quote.
    - Lists, tables and code blocks are left as they are.
    """
    out = []
    fence = None
    prev = ''
    in_list = False

    for line in body.replace('\r\n', '\n').split('\n'):
        fence_match = CODE_FENCE.match(line)

        if fence is not None:
            if fence_match and fence_match.group(1)[0] == fence:
                fence = None
            out.append(line)
            prev = line
            continue

        if not line.strip():
            out.append(line)
            prev = ''
            continue

        if THEMATIC_BREAK.match(line):
            if prev:
                out.append('')
            out.extend([line.strip(), ''])
            prev = ''
            in_list = False
            continue

        # List items, and indented lines under them, stay one list.
        # Table rows stay one table.
        is_item = LIST_ITEM.match(line) is not None
        continues = (
            (is_item or line[:1] in (' ', '\t')) and in_list
        ) or (TABLE_ROW.match(prev) and TABLE_ROW.match(line))

        if prev and not continues:
            # Consecutive quote lines stay in one quote, as separate paragraphs
            out.append('>' if prev.lstrip().startswith('>') and line.lstrip().startswith('>') else '')

        if is_item:
            in_list = True
        elif not (in_list and line[:1] in (' ', '\t')):
            in_list = False

        if fence_match:
            fence = fence_match.group(1)[0]

        out.append(line)
        prev = line

    return '\n'.join(out)

# ============================================================
# LONGFORM INDEX
# ============================================================
def load_index(folder):
    """Read a Longform Index.md in `folder`. Returns None if there isn't one."""
    for name in sorted(IGNORED_FILES):
        index_file = folder / name
        if index_file.is_file():
            break
    else:
        return None

    _, metadata, _ = split_frontmatter(index_file.read_text(encoding='utf-8'))
    longform = metadata.get('longform')
    if not isinstance(longform, dict):
        return None

    scenes = longform.get('scenes')
    if not isinstance(scenes, list) or not scenes:
        return None

    scene_folder = str(longform.get('sceneFolder', '/')).strip('/')

    return {
        'story': longform.get('title') or folder.name,
        'scenes': scenes,
        'scene_dir': folder / scene_folder if scene_folder else folder,
    }


def chapter_filenames(index):
    """
    Map each scene name to its output filename, using index order for chapter
    numbers. Numbers are padded to the digit count of the total chapter count
    (9 chapters -> Ch1, 12 chapters -> Ch01). Purely numeric scene names get
    no chapter title.
    """
    story = index['story']
    titles = {s: ('' if re.fullmatch(r'\d+', s.strip()) else s.strip())
              for s in index['scenes']}

    total = sum(1 for s in index['scenes'] if not UNNUMBERED.match(titles[s]))
    width = len(str(total))

    names = {}
    chapter = 0
    for scene in index['scenes']:
        title = titles[scene]
        if UNNUMBERED.match(title):
            names[scene] = f"{story} — {title}"
            continue
        chapter += 1
        number = f"Ch{str(chapter).zfill(width)}"
        names[scene] = f"{story} {number} — {title}" if title else f"{story} {number}"

    return names

# ============================================================
# FILE COLLECTION
# ============================================================
def collect_jobs(input_path, is_batch):
    """
    Work out which files to convert. Returns (jobs, failed_count), where each
    job is (input_file, filename or None). None means "work it out from the
    file's own frontmatter". Returns None if there is nothing to convert.
    """
    jobs = []
    failed_count = 0

    if not is_batch:
        if not input_path.exists():
            print(f"✗ File not found: {input_path}")
            return None

        # A single scene still gets its chapter name if its folder has an index.
        filename = None
        index = load_index(input_path.parent)
        if index and index['scene_dir'].resolve() == input_path.parent.resolve():
            filename = chapter_filenames(index).get(input_path.stem)

        return [(input_path, filename)], failed_count

    index = load_index(input_path)

    if index:
        names = chapter_filenames(index)
        print(f"Found Index.md for \"{index['story']}\" with {len(names)} scene(s)...")

        for scene, filename in names.items():
            scene_file = index['scene_dir'] / f"{scene}.md"
            if scene_file.is_file():
                jobs.append((scene_file, filename))
            else:
                print(f"✗ Scene listed in index but not found: {scene_file.name}")
                failed_count += 1

        listed = {f"{s}.md" for s in names}
        for md in sorted(index['scene_dir'].glob('*.md')):
            if md.name not in listed and md.name not in IGNORED_FILES:
                print(f"  Skipped (not in index): {md.name}")

        return jobs, failed_count

    md_files = sorted(f for f in input_path.glob('*.md') if f.name not in IGNORED_FILES)

    if not md_files:
        print(f"✗ No .md files found in {input_path}")
        return None

    print(f"Found {len(md_files)} markdown file(s) to convert...")
    return [(f, None) for f in md_files], failed_count

# ============================================================
# CONVERSION
# ============================================================
def output_name(input_file, metadata, filename):
    """Pick the output filename (without extension) for one note."""
    if filename is None:
        longform = metadata.get('longform')
        title = metadata.get('title', '')
        if not title and isinstance(longform, dict):
            # Longform single-note projects keep their title here
            title = longform.get('title', '')

        filename = title if isinstance(title, str) and title else input_file.stem

    # Remove characters that are not allowed in filenames
    filename = re.sub(r'[<>:"/\\|?*]', '', filename).strip()

    return filename or 'output'


def convert_file(input_file, filename, output_dir, output_format):
    """Convert one note with pandoc. Returns the output path."""
    with open(input_file, 'r', encoding='utf-8') as f:
        content = f.read()

    yaml_text, metadata, body = split_frontmatter(content)
    output_file = output_dir / f"{output_name(input_file, metadata, filename)}.{output_format}"

    # Frontmatter is split off here and passed as a metadata file, and
    # pandoc's own YAML detection is turned off, so a `---` anywhere in
    # the body is always a scene break and never metadata.
    cmd = [
        'pandoc',
        '--from=markdown-yaml_metadata_block',
        f'--resource-path={input_file.parent}',
        '-o', str(output_file),
    ]

    if output_format == 'docx':
        if REFERENCE_DOC.exists():
            cmd.append(f'--reference-doc={REFERENCE_DOC}')

        # if DINKUS_FILTER.exists():
        #     cmd.append(f'--lua-filter={DINKUS_FILTER}')

    metadata_file = None
    try:
        if yaml_text.strip():
            fd, metadata_file = tempfile.mkstemp(suffix='.yaml')
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(yaml_text)
            cmd.append(f'--metadata-file={metadata_file}')

        subprocess.run(cmd, input=prepare_body(body), text=True,
                       encoding='utf-8', check=True)
    finally:
        if metadata_file:
            os.unlink(metadata_file)

    return output_file

# ============================================================
# COMMAND LINE
# ============================================================
def main(argv=None):
    """
    mdconvert [input] [format] [output_dir]

    input       a .md file or a folder (default: current folder)
    format      docx or pdf (default: docx)
    output_dir  where to write (default: ~/Dropbox/Pandoc)

    Exits with 1 if any file failed to convert.
    """
    args = sys.argv[1:] if argv is None else argv

    # Windows uses a legacy code page for redirected output, which cannot
    # print ✓ or —. Always write UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

    if args and args[0] in ('-h', '--help'):
        print(main.__doc__)
        return 0

    input_path = Path(args[0]) if args else Path.cwd()
    is_batch = input_path.is_dir()
    output_format = args[1] if len(args) > 1 else 'docx'
    output_dir = Path(args[2]) if len(args) > 2 else OUTPUT_DIR

    collected = collect_jobs(input_path, is_batch)
    if collected is None:
        return 1
    jobs, failed_count = collected

    output_dir.mkdir(parents=True, exist_ok=True)
    converted_count = 0

    for input_file, filename in jobs:
        try:
            output_file = convert_file(input_file, filename, output_dir, output_format)
            print(f"✓ Converted: {input_file.name} → {output_file.name}")
            converted_count += 1
        except Exception as e:
            print(f"✗ Failed to convert {input_file.name}: {e}")
            failed_count += 1

    # ============================================================
    # SUMMARY
    # ============================================================
    print(f"\n{'='*60}")
    print(f"Conversion complete:")
    print(f"  ✓ Successful: {converted_count}")
    if failed_count > 0:
        print(f"  ✗ Failed: {failed_count}")
    print(f"  → Output directory: {output_dir}")
    print(f"{'='*60}")

    return 1 if failed_count else 0


if __name__ == '__main__':
    sys.exit(main())
