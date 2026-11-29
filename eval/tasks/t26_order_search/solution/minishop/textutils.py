"""Small text helpers used across minishop."""
import re
import unicodedata


def slugify(text):
    """Lowercase, ASCII-only, hyphen separated slug."""
    norm = unicodedata.normalize("NFKD", str(text))
    norm = norm.encode("ascii", "ignore").decode("ascii")
    norm = re.sub(r"[^a-zA-Z0-9]+", "-", norm).strip("-")
    return norm.lower()


def truncate(text, width, ellipsis="..."):
    """Shorten text to at most `width` characters, adding an ellipsis."""
    if width < len(ellipsis):
        raise ValueError("width too small")
    if len(text) <= width:
        return text
    return text[: width - len(ellipsis)] + ellipsis


def normalize_whitespace(text):
    return re.sub(r"\s+", " ", text).strip()


def title_case(text):
    small = {"a", "an", "and", "of", "the", "in", "on", "for", "to"}
    words = normalize_whitespace(text).split(" ")
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if i > 0 and lw in small:
            out.append(lw)
        else:
            out.append(lw[:1].upper() + lw[1:])
    return " ".join(out)


def parse_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    s = str(value).strip().lower()
    if s in ("1", "true", "yes", "y", "on"):
        return True
    if s in ("0", "false", "no", "n", "off"):
        return False
    return default


def mask_email(email):
    """Mask the local part: 'alice@example.com' -> 'a***e@example.com'."""
    local, _, domain = email.partition("@")
    if not domain:
        return email
    if len(local) <= 2:
        masked = local[:1] + "*" * (len(local) - 1)
    else:
        masked = local[0] + "*" * (len(local) - 2) + local[-1]
    return masked + "@" + domain


def pluralize(count, word, plural=None):
    if count == 1:
        return f"{count} {word}"
    return f"{count} {plural or word + 's'}"


def human_size(num_bytes):
    units = ["B", "KB", "MB", "GB"]
    size = float(num_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0


def chunked(items, size):
    if size <= 0:
        raise ValueError("size must be positive")
    return [items[i : i + size] for i in range(0, len(items), size)]


def pad_table(headers, rows):
    """Render rows as a fixed width text table."""
    str_rows = [[str(c) for c in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in str_rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    def fmt(cells):
        return "  ".join(c.ljust(widths[i]) for i, c in enumerate(cells)).rstrip()
    lines = [fmt(headers), "  ".join("-" * w for w in widths)]
    lines.extend(fmt(r) for r in str_rows)
    return "\n".join(lines)


def parse_query(text):
    """Split a search string into ({key: value}, [terms])."""
    filters = {}
    terms = []
    for token in text.split():
        key, sep, value = token.partition(":")
        if sep and value and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            filters[key.lower()] = value
        else:
            terms.append(token)
    return filters, terms
