import os

# The API test suite must never depend on a live Atlas host. Production and
# local `auto` mode still prefer Mongo; tests always use the memory demo store.
os.environ.setdefault("STORAGE_MODE", "memory")
os.environ.setdefault("ENVIRONMENT", "test")
