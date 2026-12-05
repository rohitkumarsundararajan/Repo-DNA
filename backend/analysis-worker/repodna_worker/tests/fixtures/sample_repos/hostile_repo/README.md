# Hostile repository fixture

The dangerous files (huge file, regex bomb, deep nesting, symlink pointing outside,
HTML-like file name) are created at test time by `tests/intelligence/test_hostile.py`.
They are not committed: some cannot be checked out on Windows.
