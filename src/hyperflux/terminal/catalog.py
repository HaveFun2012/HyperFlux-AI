"""Every terminal command and key in one place: /help, the "/" menu and Tab completion all use it."""

from hyperflux.config import Config

GROUPS = ("Code", "Files", "Chat", "Model", "Session")

# (command, arguments, what it does, group)
COMMANDS = (
    ("/review", "<file> [note]", "Find bugs, edge cases and security problems, with fixes", "Code"),
    ("/explain", "<file> [note]", "Explain what a file does and how it works", "Code"),
    ("/fix", "<file> [problem]", "Find the likely bug and offer the fix (changed only if you say yes)", "Code"),
    ("/tests", "<file> [note]", "Write unit tests for a file, and the command to run them", "Code"),
    ("/run", "<file>", "Run a .py or .js file from this chat (asks first, 15 s limit, output shown)", "Code"),
    ("/read", "<path> [question]", "Read a text file you name and ask about it", "Files"),
    ("/files", "[folder]", "List what is in a folder", "Files"),
    ("/undo", "", "Put back the file HyperFlux last changed", "Files"),
    ("/folder", "[path]", "Set the folder that short paths and @files start from", "Files"),
    ("/search", "<question>", "Search the web and answer from the results", "Chat"),
    ("/thinking", "", "Show the thinking behind the last answer", "Chat"),
    ("/export", "", "Save this chat as Markdown in Documents\\HyperFlux exports", "Chat"),
    ("/model", "auto|cipher|flash|apex2|horizon", "Switch mode: Auto picks per message; Cipher 1 (coding, default), "
     "Flash 1, Apex 2, Horizon 1; /model lists old ones too", "Model"),
    ("/think", "on|off", "Turn thinking on or off (Auto, Cipher 1 and Apex 2)", "Model"),
    ("/persona", "default|tutor|coder|concise|friendly", "Change HyperFlux's style", "Model"),
    ("/temp", "<0-2>", "Set the temperature", "Model"),
    ("/length", f"<1-{Config.MAX_MAX_LENGTH}>", "Set the longest answer, in tokens", "Model"),
    ("/instructions", "<text>|clear", "Tell HyperFlux about yourself (kept between sessions)", "Session"),
    ("/sys", "", "Model, memory and speed status", "Session"),
    ("/clear", "", "Start a new conversation", "Session"),
    ("/help", "", "Show this help", "Session"),
    ("/exit", "", "Quit", "Session"),
)

KEYS = (
    ("Enter", "send"),
    ("Shift+Enter", "new line (Ctrl+Enter too; pasted text keeps its lines)"),
    ("Tab", "complete a /command or @file"),
    ("Up / Down", "earlier messages"),
    ("Esc", "stop an answer, or clear what you typed"),
    ("@name", "read a file into your message, e.g. explain @notes.txt"),
    ("C:\\path\\file", "a full path in a message is read too (a new file can be created, if you say yes)"),
)


def matching_commands(typed):
    """Commands starting with what was typed (a "/" and no space yet)."""
    word = typed.strip().lower()
    if not word.startswith("/") or " " in typed.strip():
        return []
    return [entry for entry in COMMANDS if entry[0].startswith(word)]


def help_text():
    """Rich markup for /help, grouped, with the keys and the safety note at the end."""
    lines = []
    for group in GROUPS:
        lines.append(f"[bold]{group}[/bold]")
        for command, arguments, description, entry_group in COMMANDS:
            if entry_group == group:
                usage = f"{command} {arguments}".strip()
                lines.append(f"  [user]{usage:<44}[/user] [dim]{description}[/dim]")
        lines.append("")
    lines.append("[bold]Keys[/bold]")
    for key, description in KEYS:
        lines.append(f"  [user]{key:<12}[/user] [dim]{description}[/dim]")
    lines.append("")
    lines.append("[dim]HyperFlux never runs commands: it suggests them for you to check and run yourself. It "
                 "changes or creates a file only when it shows you the change and you press y; /undo puts it back.[/dim]")
    return "\n".join(lines)
