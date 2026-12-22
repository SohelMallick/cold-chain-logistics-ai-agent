import sys

try:
    import pysqlite3  # noqa: F401  (only present if you installed pysqlite3-binary)
    sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")
except ImportError:
    pass  # normal case: use the sqlite3 that ships with Python