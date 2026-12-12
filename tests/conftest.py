import os

# The API test suite must never depend on a live Atlas host or a live LLM. Production
# and local `auto` mode still prefer Mongo and Gemini; tests pin deterministic backends.
os.environ.setdefault("STORAGE_MODE", "memory")
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("AGENT_ROUTER", "rules")
os.environ.setdefault("AGENT_LLM", "disabled")
os.environ.setdefault("LANGCHAIN_TRACING_V2", "false")
os.environ.setdefault("RETRIEVAL_MODE", "lexical")
os.environ.setdefault("JOB_SEARCH_MODE", "snapshot")  # never spend JSearch quota in tests
