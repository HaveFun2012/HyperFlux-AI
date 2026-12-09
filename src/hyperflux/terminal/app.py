"""Terminal chat loop."""

import re

import requests
from rich.text import Text

from hyperflux.config import Config
from hyperflux.core.engine import HyperFluxEngine
from hyperflux.core.models import get_model
from hyperflux.search.bridge import search_bridge_is_running, start_search_bridge
from hyperflux.terminal.keyboard import read_user_input
from hyperflux.terminal.ui import UI, console

HELP_TEXT = (
    "[bold]Commands[/bold]\n"
    "[user]/help[/user]  Show this help\n"
    "[user]/read <path> [request][/user]  Read a text file you name and ask about it\n"
    "[user]/files [folder][/user]  List what is in a folder\n"
    "[user]/folder [path][/user]  Set the folder that short paths are read from\n"
    "[user]/temp <0-2>[/user]  Set generation temperature\n"
    f"[user]/length <1-{Config.MAX_MAX_LENGTH}>[/user]  Set maximum output tokens (thinking + answer)\n"
    "[user]/model flash|apex|apex2|horizon[/user]  Switch model: Flash 1 (fast), Apex 1 (standard), Apex 2 (listens, desktop only), Horizon 1 (deep thinking)\n"
    "[user]/think on|off[/user]  Turn thinking on or off (Apex 1)\n"
    "[user]/thinking[/user]  Show the model's thinking for the last answer\n"
    "[user]/persona default|tutor|coder|concise|friendly[/user]  Change HyperFlux's style\n"
    "[user]/instructions <text>|clear[/user]  Tell HyperFlux about yourself (kept between sessions)\n"
    "[user]/export[/user]  Save this chat as a Markdown file in Documents\\HyperFlux exports\n"
    "[user]/sys[/user]  Show model, context, and generation status\n"
    "[user]/search <query>[/user]  Search the web using the local search service\n"
    "[user]/clear[/user]  Start a new conversation (clears the screen and this chat's memory)\n"
    "[user]/restart-ui[/user]  Refresh the UI and keep this session\n"
    "[dim]Ctrl+Enter adds a line; Backspace at a line start removes it; Enter sends. Ctrl+C stops an answer.[/dim]\n"
    "[user]/exit[/user]  Quit HyperFlux\n\n"
    "[dim]Example: /read \"C:\\Projects\\app.py\" Find the bug[/dim]\n"
    "[dim]HyperFlux only reads. It never runs commands or changes files: it suggests commands for you to check and run.[/dim]\n"
    "[dim]Normal messages are sent to your local model.[/dim]"
)


# An answer with a shell code block suggests commands: say that HyperFlux didn't run them.
SUGGESTED_COMMAND = re.compile(r"```(?:powershell|pwsh|ps1|ps|cmd|bat|batch|bash|sh|zsh|shell|console|terminal)\b", re.IGNORECASE)


# What a command looks at, shown as an action line before the answer: name, what it reads.
_ACTIONS = (
    (re.compile(r"^/read\s+(?:\"([^\"]+)\"|'([^']+)'|(\S+))", re.IGNORECASE), "Read"),
    (re.compile(r"^/files(?:\s+(.+))?$", re.IGNORECASE), "List"),
    (re.compile(r"^/search\s+(.+)$", re.IGNORECASE), "Web search"),
)


def describe_action(user_input):
    """("Read", "app.py") for /read app.py, and so on; None for an ordinary message."""
    text = user_input.strip()
    for pattern, name in _ACTIONS:
        match = pattern.match(text)
        if match:
            target = next((group for group in match.groups() if group), "") or ("this folder" if name == "List" else "")
            return name, target.strip().strip('"').strip("'")
    return None


def footer_text(engine):
    """The status line under the input box."""
    model = get_model(engine.model_id)
    thinking = {"never": "no thinking", "always": "always thinks"}.get(
        model["thinking"], "think on" if engine.thinking_enabled else "think off")
    return f"? /help · {model['short']} · {thinking} · {engine.read_folder}"


def _stop_generation():
    """Ask KoboldCpp to stop the answer it is writing (Ctrl+C)."""
    try:
        requests.post(Config.KOBOLD_API_URL.rsplit("/api/v1/generate", 1)[0] + "/api/extra/abort", json={}, timeout=3)
    except requests.RequestException:
        pass


def _header(engine):
    UI.header(engine.model_name, engine.read_folder, get_model(engine.model_id)["short"])


def _start_bridge(engine):
    address = f"{Config.SEARCH_BRIDGE_HOST}:{Config.SEARCH_BRIDGE_PORT}"
    try:
        bridge = start_search_bridge(
            engine,
            Config.SEARCH_BRIDGE_HOST,
            Config.SEARCH_BRIDGE_PORT,
            Config.SEARCH_RESULT_COUNT,
        )
    except OSError as error:
        if search_bridge_is_running(Config.SEARCH_BRIDGE_HOST, Config.SEARCH_BRIDGE_PORT):
            console.print(Text(f"Web search bridge already running on {address}", style="dim"))
        else:
            console.print(
                Text(f"Web search bridge unavailable on {address}: {error}", style="error")
            )
        return None
    console.print(Text(f"Web search bridge ready on {address}", style="dim"))
    return bridge


def run_terminal():
    engine = HyperFluxEngine()
    transcript = []
    search_bridge = _start_bridge(engine)
    _header(engine)

    while True:
        try:
            user_input = read_user_input(footer_text(engine)).rstrip("\r\n")
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Session ended.[/dim]\n")
            break
        command = user_input.strip().lower()
        if not command:
            continue
        if command in {"exit", "quit", "/exit", "/quit"}:
            console.print("[dim]Session ended.[/dim]\n")
            break
        if command == "/restart-ui":
            UI.restart(engine.model_name, transcript, engine.read_folder, get_model(engine.model_id)["short"])
            continue
        if command == "/clear":
            engine.chat_history = []
            engine.last_reasoning = ""
            transcript = []
            console.clear()
            _header(engine)
            continue
        if command in {"/help", "?"}:
            console.print(HELP_TEXT)
            console.print()
            continue

        UI.render_user_message(user_input)
        action = describe_action(user_input)
        if action:
            UI.render_action(*action)
        try:
            response = engine.process_chat(user_input)
        except KeyboardInterrupt:
            _stop_generation()
            UI.render_note("Stopped. Nothing was run or changed.")
            console.print()
            continue
        if not engine.response_rendered_live:
            UI.render_assistant_response(response)
        else:
            console.print()
        if SUGGESTED_COMMAND.search(str(response)):
            UI.render_note("Not run: HyperFlux only suggests commands. Read each one before you run it yourself.")
            console.print()
        transcript.append((user_input, response))

    if search_bridge is not None:
        search_bridge.shutdown()
        search_bridge.server_close()
