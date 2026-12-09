"""Terminal chat loop."""

import re

from rich.text import Text

from hyperflux.config import Config
from hyperflux.core.engine import HyperFluxEngine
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
    "[user]/restart-ui[/user]  Refresh the UI and keep this session\n"
    "[dim]Ctrl+Enter adds a line; Backspace at a line start removes it; Enter sends.[/dim]\n"
    "[user]/exit[/user]  Quit HyperFlux\n\n"
    "[dim]Example: /read \"C:\\Projects\\app.py\" Find the bug[/dim]\n"
    "[dim]HyperFlux only reads. It never runs commands or changes files: it suggests commands for you to check and run.[/dim]\n"
    "[dim]Normal messages are sent to your local model.[/dim]"
)


# An answer with a shell code block suggests commands: say that HyperFlux didn't run them.
SUGGESTED_COMMAND = re.compile(r"```(?:powershell|pwsh|ps1|ps|cmd|bat|batch|bash|sh|zsh|shell|console|terminal)\b", re.IGNORECASE)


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
    UI.header(engine.model_name)

    while True:
        try:
            user_input = read_user_input().rstrip("\r\n")
            command = user_input.strip().lower()
            if not command:
                continue
            if command in {"exit", "quit", "/exit", "/quit"}:
                console.print("\n[dim]Session terminated.[/dim]\n")
                break
            if command == "/restart-ui":
                UI.restart(engine.model_name, transcript)
                continue
            if command == "/help":
                console.print(HELP_TEXT)
                continue

            UI.hide_composer()
            UI.restart(engine.model_name, transcript)
            UI.render_user_message(user_input)
            response = engine.process_chat(user_input)
            if not engine.response_rendered_live:
                UI.render_assistant_response(response)
            if SUGGESTED_COMMAND.search(str(response)):
                console.print(Text("  HyperFlux never runs commands. Read each one before you run it yourself.", style="dim yellow"))
            transcript.append((user_input, response))

        except (KeyboardInterrupt, EOFError):
            console.print("\n\n[dim]Session terminated.[/dim]\n")
            break
    if search_bridge is not None:
        search_bridge.shutdown()
        search_bridge.server_close()
