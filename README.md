# HyperFlux AI

HyperFlux AI is a local Windows assistant built around a GGUF model served by KoboldCpp. Application code, assets, tests and build files are organized under `src\`; the root contains this README, the desktop startup launcher, and repository configuration.

## Features

**Models.** The HyperFlux models run on the same local model and differ in speed, thinking and answer length; Apex 2 can also listen, and Cipher 1 is made for code:

| Model | Thinking | Best for |
| :--- | :--- | :--- |
| Flash 1 | Never | Quick everyday questions |
| Apex 2 | **Effort**: Low, Medium (default) or High | Most tasks; it can also listen to audio recordings and the sound of videos (desktop app) |
| Cipher 1 (HyperFlux Code and the terminal) | **Effort** in the app; **Think** in the terminal | Code: leads with working code, names the cause of a bug, points out edge cases and security problems |
| Horizon 1 | Always, in depth | Hard maths, code, analysis and planning |

**HyperFlux and HyperFlux Code.** The desktop app has two spaces, switched at the top of the sidebar, each with its own chat list. **HyperFlux** is for everyday chat, listening and deep thinking (Flash 1, Apex 2, Horizon 1 and Auto). **HyperFlux Code** uses only Cipher 1, with its own start screen ("What are we building?") and answers that look like a coding tool; while an answer works, a line under it shows what it is doing (`✻ Thinking… 12s · Stop to cancel`), like the terminal. Chats saved before the split whose answers all came from Cipher 1 are listed under Code; opening a chat switches to its space.

**Files in HyperFlux Code.** Name a file's full path in a Code message ("Can you build a simple calculator into `C:\Projects\calc.py`") and HyperFlux reads it before Cipher 1 answers, shown as "● Read calc.py" (or "not there yet" when it doesn't exist). Later messages in the chat re-read the same file, so you can keep asking for changes. When the answer proposes code for the file, each change appears as "● Edit calc.py +3 −1" (or "● Create calc.py +24" for a new file) with what it is for, the diff, and a warning to check it, and is written only when you click **Change** (or **Create**); **No** leaves it alone, and **Undo** puts it back (a file HyperFlux created is removed again, if you haven't changed it). The same safety rules as the terminal apply: only files named in that chat, nothing that changed on disk since it was read, every change must match the file exactly, at most 80 changed lines (300 for a new file), no Windows or program files, a new file only where a folder already exists and never over an existing file, and never deleting, renaming or running anything. A copy is kept before each change in HyperFlux's data folder (`edit backups`).

A small model often writes code as an ordinary code block instead of a change, so HyperFlux works with that too. The whole new file is offered as **Rewrite**, only when it is clearly the whole file: a finished block in the file's own language that keeps every function and class (and, in Python, every import and the `if __name__` part) the file had. In Python, a block of whole functions or classes is put in place of the ones with the same names, and new ones are added, without touching the rest of the file. Code that is the same as the file says so ("nothing to change") instead of showing nothing, and a piece that can't be placed says so with **Ask Cipher 1 for the whole change**. A command or an answer cut off half way is never offered.

**Testing after a change.** After you click **Change** or **Create** on a `.py` or `.js` file, HyperFlux asks, runs it once to test it and shows **Test** with the command, the input and the real output, so you see what the code actually does instead of trusting the answer. This is said on the change before you click, with a tick box to turn it off (remembered). If the answer gave test input (an `input` block), that is typed into the program; a program that waits for input with none given gets the input box instead of a blind run. What happened (the change, the test and its output) goes into the chat, so the next answer knows. The terminal does the same after a `y`.

**Running code from a Code chat.** A `.py` or `.js` file read, changed or created in the chat gets a **Run** button (in the terminal, `/run calc.py`). It first shows a warning (it runs on your PC with your permissions) and a box for the program's input, one answer per line; nothing runs until you click **Run** and say yes in HyperFlux's own question window, which the chat can't answer (or press `y` in the terminal). One yes allows one run of that exact file. HyperFlux builds the command itself, `python calc.py` with the Python installed on your PC or `node calc.js` with Node.js, in the file's folder with no window, and never runs a command the model wrote, or `.bat`, `.cmd`, `.ps1` or `.exe` files. The run is stopped after 15 seconds, along with anything it started, and "● Run calc.py" shows the command, your input, how it ended and what it printed. If it failed, **Ask Cipher 1 to fix** sends the output back so Cipher 1 can propose a fix (in the terminal, the output stays in the chat memory, so just ask). The file must be unchanged since HyperFlux last saw it.

**Auto.** Choose **Auto** (top of the model menu, or `/model auto` in the terminal) and HyperFlux picks a model for each message: Apex 2 when a recording or a video with sound is attached, Cipher 1 when the message looks like code (code, error names like `TypeError`, file names, `@file`; in the terminal only, since on the desktop code has its own space), Horizon 1 for proofs, analysis, riddles and long messages, Flash 1 for greetings and short factual questions, and Apex 2 for everything else. Each answer shows the pick (**Auto · Cipher 1** on the desktop, `● Auto(Cipher 1) ⎿ looks like code` in the terminal). The **Think** button still applies when the pick has one.

**Cipher 1 answers and thinks like a terminal coding assistant.** An answer starts with the result in one sentence, naming code exactly (`average.py:5`, `parse_date()`), then shows the whole changed function, at most three short bullets on what changed, and the command to check it with what it should print. It never claims to have run or tested anything. With **Think** on, the other models reason like careful generalists and check riddles for traps; Cipher 1 writes short working notes instead (Goal, Facts, Cause, Plan, Check), tracing the new code with a normal input and an edge case before it answers.

**Old models.** A model that a newer one replaced still works, but is listed apart: under **Old models** at the bottom of the HyperFlux list in the desktop model menu (folded unless you're using one; the local model files are listed beside it, on the right), and at the end of `/model` in the terminal.

| Old model | Replaced by | Notes |
| :--- | :--- | :--- |
| Apex 1 (still the desktop default) | Apex 2 | Apex 2 answers the same way and can also listen |

**Effort** (the brain button in the desktop app) sets how much a model that can think does: **Low** never thinks (fastest), **Medium** thinks briefly (a few short steps, stopped after about 220 tokens) and only when a message looks like it needs it (why and how questions, comparisons, maths, plans, code problems, long messages; riddles and "what happens if" questions too), and **High** thinks carefully about anything beyond small talk. While it thinks, one line shows what it is doing, from the step headings it writes ("Thinking · Checking the units"); the thinking itself stays folded unless you click it. In the terminal, riddles and real-world "what happens if" questions think automatically even with **Think** off.

**Answer style.** Answers start with the point in the first sentence and match their length to the question: a simple question gets one to three sentences. They are written as plain prose, with lists or tables only where they help, and say "I'm not sure" when that is true. A wrong premise in the question is corrected politely. Apex 1's instructions include short example exchanges, because a small model copies examples better than it follows rules. Today's date is part of every prompt.

**In the desktop app:**

- **Pictures:** attach a photo or screenshot with the paperclip and ask about it, including follow-up questions. HyperFlux keeps seeing the latest picture in the chat. Before sending, you can drag a box around the part that matters, such as small text, so it reaches the model much larger. If HyperFlux can't read something in a picture, it says so instead of guessing. Turn this on once in **Settings → Voice & pictures**, which downloads the vision file for your Gemma 4 E2B or E4B model (about 1 GB).
- **Pictures with any model:** a model that can't see (Granite, Qwen...) still gets your picture. HyperFlux reads its text with the OCR built into Windows (offline, nothing to install; small text is enlarged and read again) and passes it on as notes, so screenshots, coordinates, receipts and error messages work out of the box. For questions about what is *in* a picture, such as the background, colours or objects, turn on the **image helper** in **Settings → Voice & pictures**: a second, small server (Gemma 4 E2B, up to about 4.4 GB one-time download, less if you already have the Gemma 4 E2B model) that runs on the CPU, looks at the picture with your question in mind, and tells the main model what it sees. On a PC with integrated graphics you can run its picture reader there instead (**Run the helper on**); the processor is the default and recommended, because integrated graphics usually draws the desktop too, so Windows and other apps can lag while it works. It starts only when a picture needs it, sleeps after 10 idle minutes, and is refused on PCs with less than 8 GB of RAM. While it is on, **both servers show in the top bar**. Text questions go straight to OCR and scene questions straight to the helper; if neither can answer, HyperFlux says so right away instead of making you wait.
- **Videos (experimental):** attach a video with the paperclip (up to 300 MB) and ask about it. HyperFlux takes still frames spread through it (2 for a clip of up to 3 seconds, 4 up to a minute, 6 for longer ones) with the video decoder built into Windows, so there is nothing extra to install; H.264 MP4, which phones record, works. A model that can see (Gemma 4 with image input) looks at the frames directly; other models get each frame's text and, with the image helper, a description. It sees only those moments, **not the movement between them, and it cannot hear the sound**, and it is told to say so. It is slow on a modest PC: 3 frames took about a minute with Gemma 4 E4B on a 4 GB graphics card. Desktop app only; the video itself is never saved, only the frames.
- **Knows its own app:** ask what HyperFlux can do, or how to use a feature, and the model answers from a short built-in guide that matches the current setup (whether it can see pictures, whether the image helper is on, desktop app or browser). The guide is added only for questions about the app, so other chats keep their context and speed.
- **Listening (Apex 2):** choose **Apex 2** in the model menu, then attach a recording (MP3, M4A, WAV, WMA or FLAC, up to 100 MB) with the paperclip and ask about it. In Apex 2, videos are heard too: it watches the frames and listens to the sound track. It uses only Gemma 4's own audio reader, which is in the same vision file as image input, so it needs a Gemma 4 model with image input turned on and nothing else to download. Windows' own converter turns the sound into 16 kHz mono; only the first 2 minutes are used (about 3,000 tokens of conversation memory) and the answer says when a recording was cut. Sound isn't saved with the chat: follow-up questions can use it while HyperFlux stays open. Measured with Gemma 4 E4B on a GTX 1050 4 GB: a 6-second clip was written down word for word in about 13 s, and a 2-minute recording took about 50 s.
- **Read aloud:** a **Read aloud** button under every answer speaks it with the Windows voices; the voice is chosen (and can be tried) in **Settings → Voice & pictures**.
- **Custom instructions:** tell HyperFlux about yourself once (**Settings → Personal**, up to 1,500 characters), and it is sent with every message.
- **Personas:** Default, Tutor, Coder, Concise or Friendly change the tone (**Settings → Personal** or `/persona tutor`).
- **Chats:** every chat is saved on this PC. The box above **Recent Chats** searches titles and message text, and the download icon on a chat (or `/export`) saves it as a Markdown file.
- **Answers:** Copy and Retry on every answer, Edit on your last message, Stop while it writes. Long answers continue automatically instead of being cut off.
- **Formatting:** LaTeX maths, tables and code blocks with Copy buttons.
- **Tools the model chooses:** the model decides for itself whether to **search the web**, **open a page** in full (only links from the results or your messages, never on this PC or your home network) or use a **calculator**, at most two uses per message; otherwise it answers from what it knows. A folded line above the answer shows what it used, with links, and follow-up questions can use the last results without searching again. Results come with a note to compare them and to say when they disagree or don't answer the question. `/search <question>` always searches, and a question about a named version ("What is DLSS 5?") or about now ("right now", "latest") is searched before the answer, whichever model is loaded, and so is whether a named product is good, what it costs or how it compares. For these automatic searches the model first writes a short query from the last messages (your own words are used if it drops a product name or number). An answer that says it couldn't check, or that something doesn't exist, is searched and written again. The model is also told today's date and roughly when its knowledge ends. Gemma 4 models use their own tool format; other models are asked in plain words. A search asks several engines at once and combines their results (usually about a second), opens and reads the top pages, and keeps only the paragraphs that answer the question, ranked with BM25 with newer pages first for current questions. Results are cached for 10 minutes. Answers cite the pages by number.
- **Memory:** say "remember that…" (or type `/remember <fact>`) and HyperFlux keeps it for every chat; `/memory` lists what it keeps and `/forget <number|all>` removes it. Settings > Personal > Memory shows the list, with a switch to turn it off. Only what you ask it to remember is kept, on this PC, and it costs no extra model time.
- **Chat memory:** each message is sent with as much of the chat as fits. A recording or picture in an earlier message never pushes the conversation out (it is left out of later messages if it would take more than half the room), the last exchange is always kept, and when a long chat doesn't fit, its oldest messages are kept as a short "earlier in this chat" summary.
- **One animation in each space:** while an answer works, the logo in HyperFlux turns to its next point and pops back every 1.4 seconds; HyperFlux Code shows its growing, bobbing star (· ✢ ✶ ✻ ✽) with what it is doing and a clock. With reduced motion turned on in Windows both stay still.
- **Faster replies in long chats:** the start of the prompt stays the same from message to message, so KoboldCpp reuses what it has already read instead of reading the whole chat again (about 15 seconds on a 4 GB graphics card). Text appears smoothly as it is written.
- **Double-check:** The **Double-check** button under an answer picks out up to three facts, searches each one, and marks it ✓ supported, ! different from the sources (with what they say) or ? not found, with source links. The result is saved with the chat and the model sees it in later turns.
- **Files:** attach a text or code file for review (up to 12,000 characters with a conversation memory of 8,192 or more, less with a smaller one).
- **Commands:** type `/` to see them: `/help`, `/search`, `/read`, `/persona`, `/export`, `/sys`, `/temp`, `/length`.
- **Settings:** one window with a section for each area: **Personal** (your name, custom instructions, persona), **Model** (creativity, answer length, conversation memory, with plain explanations and a reset), **Appearance** (interface style, eight colour themes in Dark, Light or Match system, accent colour, text size), **Voice & pictures** and **About**. One **Save** button saves everything; deleting a chat, or all chats, asks first.
- **Look and layout:** each big update brings its own home page look, set in Settings > Appearance > **Home page**: **v2.0.0 · Cipher** (made for HyperFlux Code: cut corners, HUD brackets, a faint grid and accent edges, with a HyperFlux Code banner) or **Standard** (the home page follows the interface style). The **Look** button on the home page switches between them too. Only the home page changes. Three interface styles for the whole app, chosen separately from the colour theme and kept across updates: **Glass** (the default: frosted panels over a soft glow of the theme's colours, the top bar as part of the page instead of a third box, one Settings button, rounded pill controls, quieter answers and the same font in every field), **Modern** (flat, calm) or **Legacy** (glass and particles). The **Frost** (cool blue) and **Rust** (warm copper) themes are made for Glass, and light themes use soft, tinted off-white instead of bright white; chats grouped by Today / Yesterday / Previous 7 days / Older with the open one highlighted; a hideable sidebar and **Ctrl+K** for chat search; a pixel-style home page with a banner for HyperFlux Code (a pixel-art HyperFlux logo in the theme's colours that assembles from the centre and twinkles, a faint dot-matrix background, a terminal-style greeting with a blinking cursor, and four quick starts with stepped pixel corners); answers in one centred reading column; theme-coloured scrollbars. New chats name themselves from their first answer.
- **Other models:** HyperFlux is written for Gemma 4, but any GGUF the model picker lists will run. Thinking adapts to the loaded model: Gemma 4 keeps its built-in thinking; other models are asked to think (or not to) in plain words, and Qwen and GLM also get their own `/no_think` switch. Thinking tags and leaked chat tokens from Qwen, GLM, DeepSeek R1, Llama and others are cleaned up, and the picker says when the loaded model isn't Gemma 4. A model built on Gemma 4 under another name (like NVIDIA's Bolt) is recognised from the file itself and treated as Gemma 4. Otherwise a model is only treated as non-Gemma when its name clearly says so, so a renamed Gemma file (like `model-e4b.gguf`) keeps working as before.
- **Fewer repeats in search answers:** repeated facts are removed from the web pages before the model reads them, the model is told to say each fact once, and repeated sentences and closing recaps are merged out of the answer with every citation kept.
- **Faster on small graphics cards:** while a reply is written, HyperFlux redraws its window only a few times a second and without blur, because redrawing it at full speed took the graphics card away from the model. On a 4 GB NVIDIA card the desktop app keeps the picture reader (the model's vision file) on the processor, which leaves much more of the model on the graphics card. In one test run per setup on a GTX 1050 with Gemma 4 E4B, 22 layers fitted instead of 7, writing rose from 4.7 to 5.5 tokens a second and reading the prompt almost doubled, while each picture took about 5 seconds longer. **Settings → Model → Pictures or chat speed** switches between Automatic, Faster chat and Faster pictures. The server is also started with your **Conversation memory** size once you save it. **GPU layers → More speed** (off by default) goes further on the one setup it was measured on, Unsloth's Gemma 4 E4B on a 4 GB NVIDIA card with 8K conversation memory or less: 36 layers instead of 22 wrote about 44% faster, using 3.4 of 4 GB; if the server stops, HyperFlux returns to Automatic. Changing any of these reloads the model; the old one is closed and its graphics memory has cleared before the next is loaded. A model that sees pictures itself never loads the image helper.
- **Model picker:** switch between the GGUF models on this PC without restarting. The recommended model is NVIDIA's Bolt ([why](docs/recommended-model.md)). Unsloth's dynamic Gemma 4 E4B is recognised and runs at temperature 0.5 (Settings shows it, and moving the slider overrides it).
- **Updates:** the installed app checks GitHub at startup and every 6 hours. When a new release is out, a popup shows its patch notes and the files that changed since your version, and asks before installing. **Later** keeps an **Update available** card in the sidebar, even after a restart, until you update or skip that version. Every installer is checked against its SHA-256 before it runs.

**In the terminal app** (`src\scripts\Run_HyperFlux_Terminal.bat`): a code helper. It starts in **Cipher 1** (the other models are a `/model` away), and `/review`, `/explain`, `/fix` and `/tests <file> [note]` read a file and ask a set question: a review with fixes, an explanation, the likely bug with corrected code, or unit tests with the command to run them. All in a layout like modern coding CLIs: a welcome box (it says when the model server isn't running), each turn shown like a coding tool (your message in a box, then the steps on a line: the file it read with an IN / OUT box, its thinking, the answer; Cipher 1 answers in the desktop app look the same), a framed input with a status line (mode, thinking, memory used, speed, folder), a `/` menu of commands, `@file` mentions that read a file into your message (`explain @notes.txt`), Tab to complete commands and file names, Shift+Enter for a new line (pasted code keeps its lines), Up/Down for earlier messages, Esc to stop an answer or clear what you typed, "● Read(file) ⎿ 62 lines" lines that show what it looked at, grouped `/help`, and `/clear` to start over. When you resize the window (going full screen, say), the chat is redrawn to fit the new width and what you were typing is kept. Long answers show their latest lines and a "Writing… 14s" line while they're written, then the whole answer when done. `/read <path> [question]` reads any text file you name (a full path, or one relative to the folder set with `/folder`; as much as fits in the conversation memory after the instructions and the 2,048 tokens kept free for the answer, about 200 to 300 lines of code with an 8K memory; paths with spaces work without quotes; once you read a new file, the earlier ones are left out of the chat memory so answers stay on the new one), and `/files [folder]` lists a folder. It **never runs commands, and changes a file only when you say yes**. A small model can be wrong, so `/fix` (or asking it to change a file you read in) gives the change as edit blocks, each after a sentence saying what it is for; HyperFlux checks them and shows "● Edit app.py +1 −1" with the purpose, the diff and a warning to check it, then asks `Change app.py? y yes · n no`. Only `y` changes the file (Enter, Esc or `n` leave it alone). A full path typed in a message is read too (`build a calculator into C:\Projects\calc.py`); if that file doesn't exist yet, it says "not there yet" and can offer `Create calc.py? y yes · n no` with the whole new file (only in a folder that already exists, never over an existing file). It only changes a file read or named in this chat, refuses if the file changed on disk since, if the lines to replace aren't found exactly once, if the change is over 80 lines (300 for a new file), or if the file is a Windows, program or HyperFlux file, and never makes folders, renames or deletes files. A copy is kept first (in HyperFlux's data folder, `edit backups`), and `/undo` puts the last change back. When a command would help, it suggests a Windows command for you to check and run, says on the line before it what it is for and what it changes, and warns before anything that deletes or changes system settings; answers with commands end with a reminder to double-check each one before running it. Also `/model`, `/think`, `/thinking`, `/persona`, `/instructions <text>|clear` and `/export`. Apex 2 listens only in the desktop app. The terminal needs the model server running: open the desktop app, or run `src\scripts\Start_HyperFlux_Server.bat`, which starts the model chosen in the desktop app with the same vision file and speed settings and keeps it running while its window is open.

## Project layout

```text
Run_HyperFlux.bat          Desktop launcher (start here)
src/
  hyperflux/               Python package with all application code
    paths.py, config.py    File locations and shared settings
    core/                  Chat engine: routing, prompts, /commands, KoboldCpp client, math
    search/                Web search providers, ranking, and the local search bridge (port 5002)
    terminal/              Rich terminal interface       (python -m hyperflux.terminal)
    desktop/               Qt desktop window + setup     (python -m hyperflux.desktop)
                           vision.py downloads the image-input file and reloads KoboldCpp
                           image_helper.py runs the optional second (picture-reading) server
                           ocr.py reads picture text with Windows OCR (PowerShell)
                           video.py takes still frames from a video with Windows' decoder
                           sound.py turns audio or a video's sound into 16 kHz WAV for Apex 2
  web/                     HyperFlux Web.html and logo_hyperflux/ images
  data/                    hf_brain.json (local canned answers)
  scripts/                 setup_assets.ps1, Run_HyperFlux_Terminal.bat, Start_HyperFlux_Server.bat,
                           Publish_Update.bat (tags a release for GitHub to build)
  tools/                   dataset_builder.py (regenerates data/hf_brain.json)
  packaging/               PyInstaller spec, icon builder, Inno Setup installer, release notes
                           (release-notes/versions/v<version>.md: each version's patch notes)
  tests/                   Unit tests
```

- `src\dist\HyperFlux\HyperFlux.exe` — packaged desktop app; the Inno Setup installer creates shortcuts to this executable.
- `src\web\HyperFlux Web.html` — shared web interface, embedded by the desktop app or opened directly in a browser.
- `src\scripts\setup_assets.ps1` — downloads runtime assets and installs Python dependencies.
- `src\scripts\Start_HyperFlux_Server.bat` — starts KoboldCpp and the search bridge separately from either UI.
- `src\scripts\Run_HyperFlux_Terminal.bat` — starts the terminal UI.

Downloaded assets are intentionally ignored by Git:

- `src\python_embed\` — official Python embeddable runtime.
- `src\koboldcpp.exe` — official [KoboldCpp GitHub release](https://github.com/LostRuins/koboldcpp/releases).
- `src\model.gguf` — the locally selected Gemma 4 E2B Q4_K_M GGUF. Model weights are not tracked or bundled.

The GGUF is a local model file, not tracked or included in releases. Setup checks its GGUF signature and preserves it; it does not fetch or replace model weights. Review the model provider's terms and the GGUF source's terms before use or redistribution.

## System requirements

These are practical guidelines, not tested limits.

| | Minimum | Recommended |
| :--- | :--- | :--- |
| System | Windows 10 or 11, 64-bit | Windows 11, 64-bit |
| RAM | 8 GB (use Gemma 4 E2B, or Bolt with a 4 GB graphics card) | 12 GB for Bolt, 16 GB for Gemma 4 E4B or the image helper |
| Graphics | Not required, but replies will be slower | NVIDIA GPU with 4 GB of VRAM or more |

**Speed optimisations** are mainly for NVIDIA GPUs with 4 GB of VRAM, such as 4 GB GTX 10 Series cards or others. What counts is the amount of VRAM, not the series: a GTX 10 Series card with 6 GB or 8 GB doesn't get them automatically. **More speed** also needs Unsloth's Gemma 4 E4B (Q4_K_XL) and a conversation memory of 8,192 or less. They have been tested only on a GTX 1050 4 GB with an i7-8750H and 8 GB of RAM, so results on other PCs may differ.

For download sizes and free space, see [Download and disk-space estimate](#download-and-disk-space-estimate).

### Windows security

HyperFlux builds are currently unsigned, so Windows may warn about or block them. Download the installer only from this project's GitHub releases.

- If **SmartScreen** appears ("Windows protected your PC") and you downloaded the installer from those releases, you may be able to choose **More info → Run anyway**.
- If **Smart App Control** blocks HyperFlux, please don't turn that protection off just for HyperFlux. Some PCs with it on may be unable to run HyperFlux for now.
- On a work or school PC, ask your IT team.

## Setup

On Windows 10 or 11, with PowerShell and internet access:

1. Clone or download this repository.
2. Place your chosen model at `src\model.gguf`, then run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\src\scripts\setup_assets.ps1
   ```

   The script downloads Python 3.14.8 from python.org and the latest official KoboldCpp Windows release from GitHub. It validates and preserves your existing `model.gguf`, then installs packages listed in `requirements.txt`.

3. For a release install, launch HyperFlux from its Start Menu or desktop shortcut. The packaged `.exe` hosts the same `src\web\HyperFlux Web.html` interface and starts the selected local services. For a source checkout, root-level `Run_HyperFlux.bat` prefers a built executable under `src` when available and otherwise falls back to Python (`python -m hyperflux.desktop`); `src\scripts\Run_HyperFlux_Terminal.bat` retains the terminal interface. `src\scripts\Start_HyperFlux_Server.bat` remains available for manual development runs.

The setup script downloads the runtime and KoboldCpp, but not model weights. Ensure adequate disk space and bandwidth. It keeps existing `src\koboldcpp.exe` by default and always preserves `src\model.gguf`; `-Force` only replaces KoboldCpp. `-KoboldVariant` accepts `standard`, `nocuda`, or `oldpc`.

## Runtime and data

- KoboldCpp model API: `http://localhost:5001`
- Search bridge API: `http://127.0.0.1:5002`
- Desktop chat history, settings, and embedded-browser data are stored under `%LOCALAPPDATA%\HyperFlux`.
- KoboldCpp output is written to `%LOCALAPPDATA%\HyperFlux\logs\kobold.log` and is available from the **Server logs** button beside the server status.
- When a model thinks (Horizon 1, or Apex and Cipher when Effort decides to), its thinking stays folded in a box above the answer (click to read it), with a line saying what it is doing. Greetings and direct name questions never think.
- **Image input** uses a vision projector file (`mmproj-gemma-4-E2B-it-BF16.gguf` or `mmproj-gemma-4-E4B-it-BF16.gguf`, about 1 GB) saved to `%LOCALAPPDATA%\HyperFlux\models`. It is pinned to the same Hugging Face commits as the models and checked against a fixed SHA-256. When it is present, the desktop app starts KoboldCpp with `--mmproj`. Pictures (or the cropped part) are reduced to at most 1,536 pixels on their longest side before they are sent and saved. Each request sends one picture: the one attached now, or else the latest one in the chat; older pictures are only mentioned, to save context. If chat storage fills up, the oldest pictures are removed first and the text is kept. Answers about pictures are slower, especially on GPUs with 4 GB or less.
- The embedded desktop interface and the browser interface keep separate `localStorage` histories and settings, including custom instructions and persona.
- The terminal and desktop app retain separate chat histories. The terminal's persona and custom instructions are stored in `%LOCALAPPDATA%\HyperFlux\terminal_settings.json`, and `/export` in the terminal writes to `Documents\HyperFlux exports`.

The desktop app embeds the same HTML, styles, and JavaScript used by the browser interface through Qt WebEngine. The embedded interface stores its browser data in a desktop-specific profile and imports existing desktop chats and settings on first launch. Both interfaces communicate directly with KoboldCpp for generation and use the search bridge (`src\hyperflux\search\bridge.py`) for search. Start the local servers before using either client.

## Python dependencies

`src\requirements.txt` contains the external packages used by the desktop, terminal and bridge:

- `PySide6-Essentials` — PySide6 Qt widgets.
- `PySide6-WebEngine` — embeds the shared web interface in the desktop app.
- `requests` — local API and online search HTTP requests.
- `rich` — terminal interface.
- `ddgs` — preferred optional web-search provider, with HTTP fallbacks in the source.

All other imports in the Python application are from the Python standard library.

## Windows release installer

The tagged Windows build creates a PyInstaller `onedir` application bundle and
wraps it in an Inno Setup installer named `HyperFlux-Setup.exe`. The installer
does not contain model weights or a KoboldCpp binary. On first launch, the
setup wizard looks for common local asset locations and lets you browse for an
existing GGUF/KoboldCpp executable; otherwise it offers the official KoboldCpp
release. If no model is found, it offers to download one after showing its
licence: the recommended NVIDIA Nemotron 3.5 Bolt E4B in Unsloth's Q3_K_XL quantisation
(4.2 GB; [why Bolt](docs/recommended-model.md)) is pre-selected. Gemma 4 E2B Q4_K_M (3.4 GB,
for 8 GB of RAM without a graphics card) and Gemma 4 E4B in Unsloth's dynamic Q4_K_XL quantisation (5.1 GB,
Google's original, best with 16 GB) are the other choices. When HyperFlux
runs that exact E4B file it answers with temperature 0.5 instead of 0.7, unless you have
picked your own temperature. Setup shows the PC's RAM as a hint but
never chooses for the user. Each file is pinned to one Hugging Face commit
(`unsloth/NVIDIA-Nemotron-3.5-Bolt-E4B-GGUF` / `lmstudio-community/gemma-4-E2B-it-GGUF` / `unsloth/gemma-4-E4B-it-GGUF`) and checked
against a fixed SHA-256, and it is saved to `%LOCALAPPDATA%\HyperFlux\models`.
To switch models later, close HyperFlux and use the **Change HyperFlux model**
Start menu shortcut (`HyperFlux.exe --setup`). Existing model files are never replaced or
silently substituted. Setup logs are written to
`%LOCALAPPDATA%\HyperFlux\logs\setup.log`, and user assets/settings are kept
outside the application install directory.

### Build locally

On 64-bit Windows with Python 3.14.8 and Inno Setup 6 installed, close HyperFlux
(its files are locked while it runs), then:

```powershell
python -m pip install -r src\requirements-release.txt
python -m unittest discover -s src\tests -t src -v
powershell -ExecutionPolicy Bypass -File src\packaging\build_release.ps1
```

`build_release.ps1` builds the app, smoke-tests it, builds the installer and
writes the release notes. It takes the version from `src\hyperflux\version.py`.
The result is `src\dist\HyperFlux-Setup.exe`, plus its `.sha256` and
`RELEASE-NOTES.md`.

### Releasing a new version

Installed copies of HyperFlux only ever update to a **published** GitHub release.
Commits and drafts are never offered, so unfinished work doesn't reach anyone. The
installed app is compiled, so it can't take changed files one by one: each
update is a complete, verified installer.

1. Write the patch notes for the version in
   `src\packaging\release-notes\versions\v<version>.md`, for example `v1.1.0.md`.
   The update popup shows them, so write them for users. When the change is
   important, also update the **Features** list above and the "New in this update"
   notes on the home page (`releaseNotes` in `src\web\HyperFlux Web.html`).
2. Commit everything, then run `src\scripts\Publish_Update.bat`. It asks for the
   new version, checks the patch notes exist, runs the tests, sets
   `__version__`, commits, tags `v<version>` and pushes.
3. GitHub Actions builds and smoke-tests the installer (about 10 minutes) and
   creates a **draft** release with the installer, its SHA-256 and the release
   notes. It refuses to build if the tag and `version.py` differ or the version
   has no patch notes.
4. Open the draft on GitHub, check it, and click **Publish**. Installed copies
   offer the update within about 6 hours, or at their next start.

Publish only after the packaged smoke test, measured installer size, release notes
and legal notice checks have passed. The installer also stays attached to the
workflow run as an artifact for 30 days.

### Download and disk-space estimate

The local Windows build measured about **158 MiB** for `HyperFlux-Setup.exe`
and **609 MiB** for the installed desktop payload. The recommended Bolt
model is about **4.22 GB (3.93 GiB)** (Gemma 4 E2B is 3.43 GB) and is not included in releases.
KoboldCpp is fetched separately from its current official release; its size
varies by release (the local checkout's existing copy is about 607 MiB). For
a fresh install, reserve roughly **5.5 GB** for the installer, installed app,
local model, and KoboldCpp, plus about **1 GB** if you turn on image input.

See [LICENSES.md](./LICENSES.md) for the release-blocking third-party license
review checklist and [TEMPLATE.md](./src/packaging/release-notes/TEMPLATE.md)
for release notes. Redistribution is not approved until the exact Qt/Chromium,
KoboldCpp, dependency, and model terms and required notices have been checked.
