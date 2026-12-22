"""HyperFluxEngine: holds chat state and routes each message to the right handler."""

import json
import math
import re
import time
from contextlib import nullcontext
from pathlib import Path

import requests
from rich.markdown import Markdown
from rich.text import Text

from hyperflux import paths
from hyperflux.config import Config
from hyperflux.core import kobold, routing, tools
from hyperflux.core.commands import handle_runtime_command
from hyperflux.core.formatting import repair_collapsed_tables
from hyperflux.core.math_solver import SafeMathSolver
from hyperflux.core.auto import pick_model
from hyperflux.core.models import (
    AUTO_ID,
    DEFAULT_PERSONA,
    MAX_CUSTOM_INSTRUCTIONS,
    CHOICE_NOTE,
    ENOUGH_NOTE,
    PERSONAS,
    TERMINAL_DEFAULT_MODEL,
    get_model,
    reply_budget,
)
from hyperflux.core.prompts import (
    MATH_INSTRUCTIONS,
    asks_for_a_choice,
    asks_if_enough,
    build_capabilities,
    build_system_instruction,
    build_gemma4_prompt,
    drop_file_bodies,
    has_file_body,
    THINK_PREFILL,
    build_thinking_instruction,
    reality_check_hint,
    wants_thinking,
)
from hyperflux.search import research
from hyperflux.search import text as search_text
from hyperflux.search.web_search import search_web as run_web_search
# The terminal panel is drawn while tokens stream in (skipped when quiet=True).
from hyperflux.terminal.ui import UI, TailLive, console

class HyperFluxEngine:
    def __init__(self):
        self.math_solver = SafeMathSolver()
        self.local_brain = {}
        self.chat_history = []
        self.response_rendered_live = False
        # The terminal's folder for /read and /files with a short path. HyperFlux never runs
        # commands; it changes a file only when the user approves a change (see core/edits.py).
        self.read_folder = Path.home()
        self.opened_files = {}  # files read into this chat: full path -> fingerprint
        self.edit_history = []  # approved changes, newest last, for /undo
        self.temperature = Config.DEFAULT_TEMPERATURE
        self.max_length = Config.DEFAULT_MAX_LENGTH
        self.max_context_length = Config.MAX_CONTEXT_LENGTH
        self.context_checked = False  # True once KoboldCpp has said how much context it has
        self.system_instruction = None
        self.model_name = self._configured_model_name()
        self.last_context_tokens = None
        self.last_generation_tps = None
        self.last_reasoning = ""
        self.last_sources = []  # web pages behind the last answer
        self.last_thought_seconds = None
        # Toggled with /think on|off. Off by default: quick, direct answers feel instant.
        # Riddles and real-world scenarios still think (see wants_thinking); Horizon always does.
        self.thinking_enabled = False
        # The terminal is for coding, so it starts in Cipher 1; /model switches.
        self.model_id = TERMINAL_DEFAULT_MODEL
        # The model that wrote the last answer (Auto's pick when model_id is "auto").
        self.last_model_id = None
        # Called with (model id, reason) when Auto picks a model, so the terminal can show it.
        self.on_auto_pick = None
        # Set with /persona and /instructions; remembered between sessions.
        self.persona = DEFAULT_PERSONA
        self.custom_instructions = ""
        self._load_terminal_settings()
        self._load_model_name()
        self._load_local_brain()

    # ----- setup -------------------------------------------------------------

    @staticmethod
    def _configured_model_name():
        """The model chosen in the desktop app, else the --model argument of an old launcher script."""
        try:
            from hyperflux.desktop.runtime_assets import load_config
            saved = load_config()
            if saved:
                return Path(saved["model_path"]).name
        except (RuntimeError, OSError, KeyError, ImportError):
            pass
        launcher = Config.LAUNCHER_PATH
        if not launcher.exists():
            return "Unknown model"
        launcher_text = launcher.read_text(encoding="utf-8")
        match = re.search(r'--model\s+(?:"([^"]+)"|([^\s]+))', launcher_text, re.IGNORECASE)
        if not match:
            return "Unknown model"
        configured_path = match.group(1) or match.group(2)
        return Path(configured_path.replace("\\", "/")).name

    def _load_model_name(self):
        """Ask KoboldCpp for the loaded model's name and its context size."""
        model_name = kobold.fetch_model_name()
        if model_name:
            self.model_name = model_name
        # Never ask for more context than KoboldCpp was started with; otherwise it
        # silently trims the start of the prompt (the instructions).
        server_context = kobold.fetch_max_context()
        if server_context:
            self.max_context_length = min(self.max_context_length, server_context)
            self.context_checked = True

    def check_server_again(self):
        """If the server was still loading when HyperFlux started, ask it now for its model and how
        much context it has (the terminal calls this before each message until it answers), or a
        prompt sized for the default could be longer than the server holds and lose its
        instructions. True once the server has answered."""
        if not self.context_checked:
            self._load_model_name()
        return self.context_checked

    def _load_terminal_settings(self):
        try:
            saved = json.loads(paths.TERMINAL_SETTINGS_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(saved, dict):
            return
        if saved.get("persona") in PERSONAS:
            self.persona = saved["persona"]
        if isinstance(saved.get("custom_instructions"), str):
            self.custom_instructions = saved["custom_instructions"][:MAX_CUSTOM_INSTRUCTIONS]

    def save_terminal_settings(self):
        """Remember the persona and custom instructions. Returns False if it couldn't."""
        target = paths.TERMINAL_SETTINGS_PATH
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".tmp")
            temporary.write_text(json.dumps({"persona": self.persona,
                                             "custom_instructions": self.custom_instructions}, indent=2),
                                 encoding="utf-8")
            temporary.replace(target)
            return True
        except OSError:
            return False

    def _load_local_brain(self):
        if Config.BRAIN_PATH.exists():
            try:
                with open(Config.BRAIN_PATH, "r", encoding="utf-8") as f:
                    self.local_brain = json.load(f)
            except Exception:
                pass

    # ----- public helpers used by the search bridge and prompts --------------

    optimize_search_query = staticmethod(search_text.optimize_search_query)

    @staticmethod
    def search_web(query: str, max_results=3) -> str:
        return run_web_search(query, max_results)

    def get_capabilities(self):
        return build_capabilities(self.model_name)

    def handle_runtime_command(self, user_input: str, quiet=False, token_callback=None):
        return handle_runtime_command(self, user_input, quiet, token_callback)

    # ----- model calls -------------------------------------------------------

    def _remember_exchange(self, user_input, response, tool_text=""):
        """tool_text: the tool calls and results behind the answer, kept for follow-up questions
        (only the latest ones, which is what a follow-up is about)."""
        exchange = {"user": user_input, "assistant": response}
        if tool_text:
            for earlier in self.chat_history:
                earlier.pop("tools", None)
            exchange["tools"] = tool_text
        self.chat_history.append(exchange)
        if len(self.chat_history) > Config.MAX_MEMORY_EXCHANGES:
            self.chat_history.pop(0)

    def model_for(self, text):
        """The model that answers `text`: the chosen one, or Auto's pick."""
        return pick_model(text)[0] if self.model_id == AUTO_ID else self.model_id

    def reply_budget(self, model_id=None):
        """Reply tokens for the active model (Flash is capped, Horizon gets more room)."""
        return reply_budget(model_id or self.last_model_id or self.model_id, self.max_length,
                            self.max_context_length)

    def file_token_room(self):
        """Tokens a file may take: the conversation memory minus the room kept for the answer,
        the instructions and a little for the wording around the file."""
        model_id = TERMINAL_DEFAULT_MODEL if self.model_id == AUTO_ID else self.model_id
        instructions = self.system_instruction or build_system_instruction(
            self.get_capabilities(), model_id, self.persona, self.custom_instructions)
        instructions += "\n\n" + build_thinking_instruction("", self.thinking_enabled, model_id)
        instruction_tokens = kobold.count_tokens(instructions)
        if instruction_tokens is None:
            instruction_tokens = math.ceil(len(instructions) / Config.ESTIMATED_CHARS_PER_TOKEN)
        free = self.max_context_length - self.reply_budget(model_id) - instruction_tokens - 300
        return max(Config.MIN_FILE_TOKENS, free)

    @staticmethod
    def fit_to_tokens(text, room):
        """(text, cut): text shortened until the model's tokenizer says it fits in `room` tokens.
        Without a server to ask, it is cut by the usual estimate."""
        cut = False
        for _attempt in range(4):
            tokens = kobold.count_tokens(text)
            if tokens is None:
                limit = room * Config.ESTIMATED_CHARS_PER_TOKEN
                return text[:limit], cut or len(text) > limit
            if tokens <= room:
                return text, cut
            text, cut = text[: int(len(text) * room / tokens * 0.97)], True
        return text, True

    def _build_context_prompt(self, system_instruction, user_prompt, thinking=True, reserve_chars=0):
        """Gemma 4 prompt with as much recent history as fits.

        KoboldCpp reserves max_length tokens of the context for the reply (thinking
        included), so the prompt only gets what's left.
        """
        prompt_tokens = max(512, self.max_context_length - self.reply_budget())
        history = [(exchange["user"], exchange.get("tools", "") + exchange["assistant"])
                   for exchange in self.chat_history]
        if has_file_body(user_prompt):
            # A new file is being read: earlier files would only muddle which one is meant.
            history = [(drop_file_bodies(user), answer) for user, answer in history]
        return build_gemma4_prompt(
            system_instruction,
            history,
            user_prompt,
            thinking,
            prompt_tokens * Config.ESTIMATED_CHARS_PER_TOKEN - reserve_chars,
            tools.declarations(),
        )

    def search_query_for(self, message, system_instruction):
        """The query for an automatic search: a short hidden call asks the model for one. Anything that goes
        wrong gives the user's own message."""
        message = research.question_text(message)
        # The same system turn as the answer's, so KoboldCpp doesn't have to read it again.
        prompt = build_gemma4_prompt(
            system_instruction,
            [(exchange["user"][:1500], exchange["assistant"][:1500]) for exchange in self.chat_history[-1:]],
            f"{research.SEARCH_REQUEST}\n\nMessage: {message[:1500]}",
            False,
            (self.max_context_length - 64) * Config.ESTIMATED_CHARS_PER_TOKEN,
            tools.declarations(),
        )
        try:
            reply, _ = kobold.generate({
                "prompt": prompt, "max_context_length": self.max_context_length,
                "max_length": research.QUERY_TOKENS, "temperature": research.QUERY_TEMPERATURE,
                "stop_sequence": ["<turn|>", "<|turn>", *tools.NATIVE_STOPS],
            })
        except (requests.RequestException, ValueError):
            reply = ""
        return research.checked_query(reply, message)

    def query_local_llm(
        self,
        user_prompt,
        search_for: str | None = None,
        token_callback=None,
        quiet=False,
        remember_as=None,
        rewrite_search=False,
    ):
        """Generate a reply. token_callback receives the answer so far (never the thinking).

        The model may use tools on the way (core/tools.py), at most MAX_TOOL_USES of them.
        search_for: search the web for this first, as if the model had asked (/search, or the backup).
        rewrite_search: search_for is the user's own message; ask the model for a better query first.
        remember_as: what to keep in the chat history instead of user_prompt (e.g. the
        user's question, not the long prompt with web sources).
        """
        # Whether to think (and the riddle hint) depends on what the user wrote, not on
        # instructions the app wrapped around it (a research prompt says "explain how...").
        intent = remember_as or user_prompt
        model_id = self.model_for(intent)
        self.last_model_id = model_id
        if self.model_id == AUTO_ID and self.on_auto_pick is not None and not quiet:
            self.on_auto_pick(model_id, pick_model(intent)[1])
        system_instruction = self.system_instruction or build_system_instruction(
            self.get_capabilities(), model_id, self.persona, self.custom_instructions
        )
        base_instruction = system_instruction
        thinking_enabled = wants_thinking(intent, self.thinking_enabled, model_id)
        system_instruction += "\n\n" + build_thinking_instruction(
            intent, self.thinking_enabled, model_id
        )
        if thinking_enabled:
            system_instruction += "\n" + tools.THINKING_NOTE
        if re.search(r"https?://\S", intent, re.IGNORECASE):
            system_instruction += "\n\n" + tools.LINK_NOTE
        hint = "" if get_model(model_id).get("code") else reality_check_hint(intent)
        if hint:
            system_instruction += "\n\n" + hint
        if asks_for_a_choice(intent) and not get_model(model_id).get("code"):
            system_instruction += "\n\n" + CHOICE_NOTE
        if asks_if_enough(intent) and not get_model(model_id).get("code"):
            system_instruction += "\n\n" + ENOUGH_NOTE
        full_context_prompt = self._build_context_prompt(
            system_instruction, user_prompt, thinking_enabled
        )
        self.last_context_tokens = math.ceil(
            len(full_context_prompt) / Config.ESTIMATED_CHARS_PER_TOKEN
        )
        payload = {
            "prompt": full_context_prompt,
            "max_context_length": self.max_context_length,
            "max_length": self.reply_budget(),
            "temperature": self.temperature,
            "top_p": 0.95,
            "rep_penalty": 1.05,
            "stop_sequence": ["<turn|>", "<|turn>", *tools.NATIVE_STOPS],
        }

        try:
            generation_started = time.perf_counter()
            thought_seconds = None
            # While it streams only the latest lines that fit are drawn; the whole answer is
            # printed when it is done.
            live_context = nullcontext(None) if quiet else TailLive(
                UI.assistant_panel("", "Thinking..." if thinking_enabled else "Working..."),
                console=console,
                refresh_per_second=8,
            )
            with live_context as live:
                # The prompt already opened the thought channel, so the reply starts inside it.
                prefix = THINK_PREFILL if thinking_enabled else ""
                collected = [prefix] if prefix else []

                def on_token(token):
                    nonlocal thought_seconds
                    collected.append(token)
                    partial_response = re.sub(r"<$", "", "".join(collected))  # may start a hidden marker
                    thinking, answer, thinking_done = kobold.split_thinking(partial_response)
                    if not thinking_enabled:
                        thinking = ""
                    if thinking and thinking_done and thought_seconds is None:
                        thought_seconds = time.perf_counter() - generation_started
                    if token_callback is not None and (answer or thinking_done):
                        token_callback(answer)
                    if live is None:
                        return
                    if thinking and not thinking_done:
                        elapsed = time.perf_counter() - generation_started
                        live.update(
                            UI.assistant_panel("", f"Thinking... {elapsed:.0f}s", thinking),
                            refresh=True,
                        )
                    else:
                        live.update(
                            UI.assistant_panel(
                                repair_collapsed_tables(answer), _thought_label(thought_seconds)
                            ),
                            refresh=True,
                        )

                # If KoboldCpp stops because the reply reached max_length, send the text
                # so far back and let the model carry on, so long replies aren't cut off.
                streamed = False
                continuations = 0
                transcript = ""  # what follows the prompt: raw text, tool calls and their results
                tool_uses = 0
                self.last_sources = []
                tool_text = ""

                def use_tool(name, arguments):
                    """Run a tool and add its call and result to the transcript."""
                    nonlocal transcript, tool_uses, tool_text, full_context_prompt
                    tool_uses += 1
                    if tool_uses > tools.MAX_TOOL_USES:
                        result = {"text": tools.LIMIT_NOTE, "label": "", "sources": []}
                    else:
                        if live is not None:
                            live.update(UI.assistant_panel("", _tool_status(name, arguments)), refresh=True)
                        result = tools.run(name, arguments, research.question_text(intent),
                                           [source["url"] for source in self.last_sources])
                    if result["sources"]:
                        self.last_sources = result["sources"]
                    if result["label"] and not quiet:
                        console.print(Text(f"● {result['label']}", style="dim"))
                    used = tools.call_text(name, arguments) + tools.response_text(name, result["text"])
                    transcript += used
                    tool_text += used
                    # Results need room: leave out older messages rather than cut the results.
                    full_context_prompt = self._build_context_prompt(
                        system_instruction, user_prompt, thinking_enabled, len(transcript))

                round_payload = payload
                if search_for:
                    if thinking_enabled:  # the prompt opened the thought channel: close it before the call
                        transcript = "The user wants this looked up on the web.\n<channel|>"
                        prefix = ""
                        collected.clear()
                    if rewrite_search:
                        search_for = self.search_query_for(intent, base_instruction)
                    use_tool("web_search", {"query": search_for})
                    round_payload = {**payload, "prompt": full_context_prompt + transcript}
                while True:
                    round_start = len(collected)
                    text, finish_reason = kobold.stream_generate(round_payload, on_token)
                    if text is None:
                        if live is not None:
                            live.update(UI.assistant_panel("", "Generating response..."), refresh=True)
                        text, finish_reason = kobold.generate(round_payload)
                        collected.append(text)
                    else:
                        streamed = True
                    written = "".join(collected[round_start:])
                    call = tools.parse_call(written) if finish_reason != "length" else None
                    if call and tool_uses <= tools.MAX_TOOL_USES:
                        name, arguments, start = call
                        before = written[:start]
                        opened = "".join(collected[:round_start]) + before
                        if opened.rfind("<|channel>") > opened.rfind("<channel|>"):
                            before += "\n<channel|>"  # it called from inside its thinking
                        transcript += before
                        # Words before a call ("Let me check") aren't part of the answer; thinking stays.
                        thought_end = before.rfind("<channel|>")
                        collected[round_start:] = [before[:thought_end + len("<channel|>")]] if thought_end >= 0 else []
                        if not name:  # unreadable call: search the way the keyword rules would
                            name, arguments = "web_search", {"query": self.search_query_for(intent, base_instruction)}
                        use_tool(name, arguments)
                        room = (self.max_context_length - 64 - math.ceil(
                            len(full_context_prompt + transcript) / Config.ESTIMATED_CHARS_PER_TOKEN))
                        round_payload = {**payload, "prompt": full_context_prompt + transcript,
                                         "max_length": max(256, min(self.reply_budget(), room))}
                        continue
                    transcript += written
                    if finish_reason != "length" or continuations >= Config.MAX_AUTO_CONTINUE:
                        break
                    so_far = full_context_prompt + transcript
                    room = (
                        self.max_context_length
                        - math.ceil(len(so_far) / Config.ESTIMATED_CHARS_PER_TOKEN)
                        - 64
                    )
                    if room < 256:
                        finish_reason = "context"
                        break
                    continuations += 1
                    round_payload = {**payload, "prompt": so_far, "max_length": min(self.reply_budget(), room)}
                response_text = "".join(collected)
                # A model that ignores Gemma's thought channel (another GGUF) never
                # closes it; if it finished normally, what it wrote is the answer.
                if prefix and "<channel|>" not in response_text and finish_reason != "length":
                    response_text = response_text[len(prefix):]

                reasoning, response_text = kobold.split_reasoning_summary(
                    response_text,
                    thinking_enabled,
                )
                response_text = repair_collapsed_tables(kobold.clean_response(response_text))
                elapsed = time.perf_counter() - generation_started
                if reasoning and thought_seconds is None:
                    thought_seconds = elapsed
                self.last_reasoning = reasoning
                self.last_thought_seconds = thought_seconds if reasoning else None
                generated_tokens_estimate = math.ceil(
                    (len(reasoning) + len(response_text)) / Config.ESTIMATED_CHARS_PER_TOKEN
                )
                self.last_generation_tps = (
                    generated_tokens_estimate / elapsed if elapsed > 0 else 0.0
                )
                if response_text and finish_reason in {"length", "context"}:
                    response_text += (
                        "\n\n_This reply filled the context window. Type \"continue\" for the rest._"
                        if finish_reason == "context"
                        else "\n\n_This reply was very long, so it was paused. Type \"continue\" for the rest._"
                    )
                elif response_text and finish_reason == "error":
                    response_text += "\n\n_KoboldCpp reported an error, so this reply may be incomplete._"
                if not response_text and reasoning:
                    response_text = (
                        "_The reply ran out of room while thinking. Raise the limit with "
                        "`/length`, or ask again._"
                    )
                if token_callback is not None and not streamed:
                    token_callback(response_text)
                if live is not None:
                    live.update(
                        UI.assistant_panel(response_text, _thought_label(self.last_thought_seconds)),
                        refresh=True,
                    )
            self.response_rendered_live = live is not None
            footer = research.sources_footer(response_text, self.last_sources)
            if footer and live is not None:
                console.print(Markdown(footer.strip()))  # the answer itself was already shown live
            self._remember_exchange(remember_as or user_prompt, response_text + footer, tool_text)
            return response_text + footer
        except (requests.exceptions.RequestException, ValueError, KeyError, TypeError) as e:
            return f"[error]Pipeline Error: {str(e)}[/error]"

    # ----- message routing ---------------------------------------------------

    def process_chat(self, user_input, quiet=False, token_callback=None):
        self.response_rendered_live = False
        low_input = user_input.lower().strip()

        command_response = self.handle_runtime_command(user_input.strip(), quiet, token_callback)
        if command_response is not None:
            return command_response

        # 1. "/search ..." and "search: ..." always search.
        if re.match(r"(?:/search\s|search:|web:)", low_input):
            question = research.question_text(user_input)
            return self.query_local_llm(question, search_for=search_text.optimize_search_query(question),
                                        token_callback=token_callback, quiet=quiet)

        # 2. Plain arithmetic is solved locally.
        if routing.looks_like_arithmetic(low_input):
            solved = self.math_solver.solve(user_input)
            if solved:
                return solved

        # 3. Canned answers from the local brain file.
        brain_answer = routing.brain_lookup(self.local_brain, low_input)
        if brain_answer is not None:
            return brain_answer

        # 4. Everything else goes to the model, which decides whether it needs a tool.
        final_prompt = user_input
        if routing.is_math_request(low_input):
            final_prompt += MATH_INSTRUCTIONS
        # A named version or "right now" is looked up first: the model's memory of it is old.
        first = search_text.optimize_search_query(user_input) if research.looks_up_first(user_input) else None
        answer = self.query_local_llm(final_prompt, search_for=first, token_callback=token_callback, quiet=quiet,
                                      rewrite_search=True)
        # Backup: it clearly needed a lookup and the answer admits nothing was checked.
        if not self.last_sources and research.needs_backup_search(user_input, answer) and self.chat_history:
            self.chat_history.pop()
            answer = self.query_local_llm(final_prompt, search_for=search_text.optimize_search_query(user_input),
                                          token_callback=token_callback, quiet=quiet, rewrite_search=True)
        return answer


def _tool_status(name, arguments):
    value = str(next(iter(arguments.values()), ""))[:70]
    return {"web_search": "Searching", "open_page": "Reading", "calculator": "Calculating"}.get(name, "Working") + f": {value}"


def _thought_label(seconds):
    """Collapsed thinking line shown above the answer, like "Thought for 12s"."""
    if seconds is None:
        return ""
    return f"✻ Thought for {seconds:.0f}s · /thinking to view"
