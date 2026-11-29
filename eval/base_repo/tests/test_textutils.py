from minishop import textutils as t


def test_slugify():
    assert t.slugify("Hello, World!  Caf\u00e9") == "hello-world-cafe"


def test_truncate():
    assert t.truncate("abcdefghij", 8) == "abcde..."
    assert t.truncate("abc", 8) == "abc"


def test_title_case_and_bool():
    assert t.title_case("the lord of the rings") == "The Lord of the Rings"
    assert t.parse_bool("Yes") is True
    assert t.parse_bool("off") is False
    assert t.parse_bool("maybe", default=True) is True


def test_mask_email_and_plural():
    assert t.mask_email("alice@example.com") == "a***e@example.com"
    assert t.pluralize(1, "item") == "1 item"
    assert t.pluralize(3, "item") == "3 items"


def test_human_size_chunked_table():
    assert t.human_size(1536) == "1.5 KB"
    assert t.chunked([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
    out = t.pad_table(["a", "bb"], [[1, 2], [333, 4]])
    assert out.splitlines()[0] == "a    bb"
