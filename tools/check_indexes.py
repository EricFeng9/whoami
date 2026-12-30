"""Read-only checks for a local Who-am-I library. Python 3.9+, no dependencies.

Read the simple Markdown links and top-level metadata used by the template.
This is not a general YAML parser or a judge of semantic relevance.
"""
import argparse
from collections import Counter, defaultdict, deque
from pathlib import Path
import re
from urllib.parse import unquote

ACTIVE = {"pending", "in_progress", "scheduled", "waiting", "recurring"}
CLOSED = {"completed", "terminated", "cancelled"}
TOPIC = re.compile(r"[a-z][a-z0-9_-]*")
LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\((<[^>\n]+>|(?:[^()\n]|\([^()\n]*\))+)\)")
FRONT = re.compile(r"\A\ufeff?---[ \t]*\n(.*?)^---[ \t]*(?:\n|\Z)", re.M | re.S)
NAV = {"indexes/journal.md", "indexes/memory.md"}
FIXED = {"events/profile.md", "events/personal/calendar-settings.md"}
RESERVED = {"todo", "done", "documents"}


def clean(value):
    return re.sub(r"\s+#.*$", "", value).strip().strip("'\"")


def metadata(text, warn):
    """Only inspect unindented keys. Never use nested task/attachment IDs."""
    block = FRONT.match(text)
    if not block:
        warn("missing-header")
        return {}
    data = {}
    lines = block[1].splitlines()
    for i, line in enumerate(lines):
        field = re.fullmatch(r"(id|type|title|scope|indexes|status|schedule|merged_into|attachments):[ \t]*(.*)", line)
        if not field:
            continue
        key, raw = field.groups()
        if key in data:
            warn("duplicate-field:" + key)
        value = clean(raw)
        if key == "attachments":
            # Only detect nonempty lists. Do not read names, IDs, URLs or nested status.
            if not value or value.startswith("#"):
                first = next((s.strip() for s in lines[i + 1:]
                              if s.strip() and not s.lstrip().startswith("#")), "")
                data[key] = first == "-" or first.startswith("- ")
            else:
                data[key] = value.startswith("[") and not re.fullmatch(r"\[\s*\]", value)
        elif key == "indexes":
            if value.startswith("[") and value.endswith("]"):
                values = [clean(v) for v in value[1:-1].split(",")] if value[1:-1].strip() else []
            elif not value:
                values = []
                for item in lines[i + 1:]:
                    if not item.strip() or item.strip().startswith("#"):
                        continue
                    if item.lstrip().startswith("- "):
                        values.append(clean(item.lstrip()[2:]))
                    else:
                        break
                if not values:
                    warn("empty-indexes-use-[]")
            else:
                warn("unsupported-indexes")
                values = []
            if any(not TOPIC.fullmatch(v) or v in RESERVED for v in values):
                warn("invalid-topic-id")
            if len(set(values)) != len(values):
                warn("duplicate-topic-id")
            data[key] = set(values)
        else:
            data[key] = value
    if not data.get("id"):
        warn("missing-id")
    return data


def markdown_lines(text):
    """Ignore inline examples, comments and fenced code."""
    block = FRONT.match(text)
    body = text[block.end():] if block else text
    fence = None
    for line in re.sub(r"<!--.*?-->", "", body, flags=re.S).splitlines():
        if fence:
            if line.strip().startswith(fence):
                fence = None
            continue
        start = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if start:
            fence = start[1]
            continue
        yield re.sub(r"`+[^`]*`+", "", line)


def check(root):
    root = Path(root).resolve()
    errors = []
    texts = {}

    def issue(path, code):
        errors.append(f"{code}  {path}")

    def load(path):
        f = root / path
        if f.is_symlink() or not f.resolve().is_relative_to(root):
            issue(path, "unsafe-path")
            return
        if not f.is_file():
            issue(path, "missing-file")
            return
        try:
            texts[path] = f.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            issue(path, "unreadable")

    load("INDEX.md")
    for folder in ("events", "indexes", "journal"):
        base = root / folder
        if base.is_symlink() or not base.is_dir():
            issue(folder, "unsafe-or-missing-folder")
            continue
        for f in sorted(base.rglob("*")):
            relative = f.relative_to(root).as_posix()
            if f.is_symlink():
                issue(relative, "unsafe-path")
            elif f.suffix == ".md" and f.is_file():
                load(relative)
    todo, done, documents = "indexes/todo.md", "indexes/done.md", "indexes/documents.md"
    fixed_lists = (todo, done, documents)
    for path in fixed_lists:
        if path not in texts:
            issue(path, "missing-list")

    events, topics, annual = {}, {}, set()
    document_pages = {documents}
    event_ids, topic_ids = {}, {}
    for path, text in texts.items():
        if path.startswith("events/"):
            record = metadata(text, lambda code: issue(path, code))
            events[path] = record
            if not record.get("type"):
                issue(path, "missing-type")
            identifier = record.get("id")
            if identifier in event_ids:
                issue(path, "duplicate-event-id")
            event_ids[identifier] = path
        elif path.startswith("indexes/done/"):
            if not re.fullmatch(r"indexes/done/(?:[0-9]{4}|undated)\.md", path):
                issue(path, "invalid-done-path")
            annual.add(path)
        elif path.startswith("indexes/documents/"):
            document_pages.add(path)
        elif path.startswith("indexes/") and path not in fixed_lists:
            if path in NAV and "<!-- whoami:legacy-nav -->" in text:
                continue
            info = metadata(text, lambda code: issue(path, code))
            scope = info.get("scope") or re.search(
                r"^## +(?:收录范围|Scope)\s*\n(?!#)\S", text, re.M | re.I
            )
            if not info.get("title") or not scope:
                issue(path, "missing-topic-description")
            key = info.get("id", "")
            if not TOPIC.fullmatch(key) or key in RESERVED:
                issue(path, "invalid-topic-id")
            if key in topic_ids:
                issue(path, "duplicate-topic-id")
            topic_ids[key] = path
            topics[path] = key

    links = defaultdict(list)
    tree = defaultdict(list)
    registrations = Counter()
    for path, text in texts.items():
        cache = {}
        for line in markdown_lines(text):
            for link in LINK.finditer(line):
                raw = link[1].strip()
                raw = raw[1:-1] if raw.startswith("<") else re.split(r'\s+["\']', raw)[0]
                if re.match(r"^(?:[a-zA-Z][\w+.-]*:|#|//)", raw):
                    continue
                raw = unquote(re.split("[?#]", raw)[0])
                if not raw or (path not in document_pages and not raw.endswith((".md", "/"))):
                    continue
                if raw not in cache:
                    try:
                        resolved = (root / path).parent.joinpath(raw).resolve()
                    except (ValueError, RuntimeError, OSError):
                        issue(path, "unsafe-link")
                        continue
                    if not resolved.is_relative_to(root):
                        issue(path, "unsafe-link")
                        continue
                    cache[raw] = resolved.relative_to(root).as_posix()
                dest = cache[raw]
                if not (root / dest).exists():
                    issue(path, "broken-link")
                    continue
                if (root / dest).is_symlink():
                    issue(path, "unsafe-link")
                    continue
                links[path].append(dest)
                if path != "INDEX.md" and path not in topics:
                    continue
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if len(cells) != 4 or link[0] not in cells[3]:
                    continue
                if dest not in topics or cells[0] != topics[dest] or not all(cells):
                    issue(path, "bad-registration")
                    continue
                tree[path].append(dest)
                registrations[dest] += 1

    for path in fixed_lists:
        if path not in links["INDEX.md"]:
            issue(path, "missing-fixed-link")
    # Only pages reachable from the file index count. Repeated event links are valid.
    indexed_events = set()
    visited = set()
    queue = deque([documents])
    while queue:
        page = queue.popleft()
        if page in visited:
            continue
        visited.add(page)
        for dest in links[page]:
            if dest in document_pages:
                queue.append(dest)
            elif dest in events:
                indexed_events.add(dest)
    for path in document_pages - visited:
        issue(path, "unreachable-document-page")
    for path in topics:
        if registrations[path] != 1:
            issue(path, "missing-or-duplicate-parent")
    # Separate reachability from cycle detection, including disconnected cycles.
    reachable = set()
    queue = deque(["INDEX.md"])
    while queue:
        node = queue.popleft()
        if node not in reachable:
            reachable.add(node)
            queue.extend(tree[node])
    for path in topics.keys() - reachable:
        issue(path, "unreachable-topic")
    parents = {node: registrations[node] for node in topics}
    queue.append("INDEX.md")
    queue.extend(node for node in topics if not parents[node])
    while queue:
        for child in tree[queue.popleft()]:
            parents[child] -= 1
            if parents[child] == 0:
                queue.append(child)
    if any(parents.values()):
        issue("INDEX.md", "topic-cycle")

    reverse = defaultdict(set)
    tasks = defaultdict(list)
    for path in sorted(set(topics) | {todo, done} | annual):
        if path in annual and links[done].count(path) != 1:
            issue(path, "missing-or-duplicate-year")
        for dest, count in Counter(links[path]).items():
            if dest not in events:
                continue
            if count > 1:
                issue(path, "duplicate-reference")
            if path == done:
                issue(path, "use-year-for-done")
            elif path in topics:
                reverse[dest].add(topics[path])
            else:
                tasks[dest].append(path)
    for path, info in events.items():
        if info.get("attachments") and path not in indexed_events:
            issue(path, "missing-attachment-entry")
        # Upgraded libraries can keep the old registry to preserve incoming links.
        fixed = path in FIXED or (path == "events/documents.md" and info.get("type") == "attachment_registry")
        actual = reverse[path]
        expected = info.get("indexes")
        merged = info.get("merged_into")
        status = info.get("status")
        declared = "schedule" in info and info["schedule"] not in {"[]", "null", "~"}
        if merged:
            seen = {info.get("id")}
            target = merged
            while target:
                if target not in event_ids or target in seen:
                    issue(path, "bad-merge-target")
                    break
                seen.add(target)
                target = events[event_ids[target]].get("merged_into")
        if expected is None:
            if actual or (not merged and not fixed):
                issue(path, "review-legacy")
        else:
            if expected - topic_ids.keys():
                issue(path, "unknown-topic")
            if expected - actual:
                issue(path, "missing-reference")
            if actual - expected:
                issue(path, "undeclared-reference")
        if not actual and not merged and not fixed and (declared or not status or info.get("type") == "automation"):
            issue(path, "needs-topic")
        if status in ACTIVE:
            valid = tasks[path] == [todo]
        elif status in CLOSED:
            valid = len(tasks[path]) == 1 and tasks[path][0] in annual
        else:
            valid = not status and not tasks[path]
        if not valid:
            issue(path, "task-mismatch")
    return sorted(errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path.cwd())
    args = parser.parse_args()
    try:
        errors = check(args.root)
    except (OSError, RuntimeError, ValueError) as err:
        parser.exit(2, f"Cannot complete checks ({type(err).__name__}).\n")
    for error in errors:
        print(error)
    print(f"{len(errors)} structural finding(s). Topic relevance requires review.")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
