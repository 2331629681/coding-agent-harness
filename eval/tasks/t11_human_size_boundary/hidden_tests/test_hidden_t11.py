from minishop.textutils import human_size


def test_boundaries():
    assert human_size(0) == "0 B"
    assert human_size(1023) == "1023 B"
    assert human_size(1024) == "1.0 KB"
    assert human_size(1536) == "1.5 KB"
    assert human_size(1024 * 1024 - 1) in ("1024.0 KB", "1023.999 KB", "1024.0 KB")
    assert human_size(1024 * 1024) == "1.0 MB"
    assert human_size(1024 ** 3) == "1.0 GB"
    assert human_size(5 * 1024 ** 3) == "5.0 GB"
