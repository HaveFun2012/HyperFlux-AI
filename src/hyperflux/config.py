"""Shared settings for the HyperFlux engine, search, and interfaces."""

from hyperflux import paths


class Config:
    ASSISTANT_NAME = "HyperFlux"
    VERSION = "HyperFlux terminal"
    BRAIN_PATH = paths.BRAIN_PATH
    MAX_MEMORY_EXCHANGES = 14
    # Thinking needs room: prompt + history + thoughts + answer must all fit.
    # KoboldCpp's own limit (16384 by default) is the hard ceiling.
    MAX_CONTEXT_LENGTH = 16384
    # Times a reply that hit max_length is continued automatically.
    MAX_AUTO_CONTINUE = 3
    ESTIMATED_CHARS_PER_TOKEN = 3
    # The most of one file that is ever read. How much of it is sent depends on the room left in
    # the conversation memory (HyperFluxEngine.file_token_room), so a file never pushes out the
    # instructions; with an 8K memory that is roughly 10,000 characters.
    MAX_READ_FILE_CHARS = 60000
    MIN_FILE_TOKENS = 500  # always send at least this much of a file, even when memory is tight
    # Changes the terminal may offer to make (always with the user's OK): small ones, to text files.
    MAX_EDIT_FILE_BYTES = 1_000_000
    MAX_EDIT_CHANGED_LINES = 80
    MAX_NEW_FILE_LINES = 300  # a new (or empty) file HyperFlux Code writes, with the user's OK
    DEFAULT_TEMPERATURE = 0.70
    MIN_TEMPERATURE = 0.0
    MAX_TEMPERATURE = 2.0
    # Room kept free for each answer. A longer answer is continued automatically, so this is
    # not a cap on its length; keeping it small leaves room for files and the chat.
    DEFAULT_MAX_LENGTH = 2048
    MIN_MAX_LENGTH = 1
    MAX_MAX_LENGTH = 6144
    # The desktop app's file reading still uses this folder; the terminal reads what the user names.
    WORKSPACE_ROOT = paths.RESOURCE_ROOT
    MAX_LISTED_ENTRIES = 200
    SEARCH_CONTEXT_MAX_CHARS = 1400
    SEARCH_RESULT_COUNT = 3
    SEARCH_MAX_VARIANTS = 2
    SEARCH_BRIDGE_HOST = "127.0.0.1"
    SEARCH_BRIDGE_PORT = 5002
    TRUSTED_SEARCH_DOMAINS = {
        "docs.python.org",
        "github.com",
        "reuters.com",
        "wikipedia.org",
    }
    KOBOLD_API_URL = "http://localhost:5001/api/v1/generate"
    KOBOLD_MODEL_URL = "http://localhost:5001/api/v1/model"
    # Used to show a model name before KoboldCpp reports one.
    LAUNCHER_PATH = paths.SERVER_LAUNCHER
