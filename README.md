# output-comment-composer

A keyboard-first [Herdr](https://herdr.io) plugin for reviewing agent output,
adding inline comments, and sending structured feedback without leaving the
terminal.

Plugin site: [Output Comment Composer](https://portfolio-andrepeixoto.vercel.app/herdr-comment).

![Output Comment Composer reviewing an agent answer in Herdr](docs/preview.png)

## Features

- Reads up to 500 recent lines from Codex or Claude Code JSONL transcripts;
  falls back to `herdr pane read` for other agents.
- Splits output into selectable blocks: prompts, paragraphs, list items,
  headings, quotes, tool calls, every row of a table, and every line of a code
  fence, so you can comment on a single table row or a single line of code.
- Renders Markdown the way the agent UIs do: `**bold**` as bold, code fences on a light-on-dark box (comments in the code are dimmer) with
  a `─ code · lang ─` marker, and tables with aligned columns. A table that does
  not fit the pane shows as one record per row (`Name: value` lines with the full
  text, no cut cells), like the agent UIs do.
- Opens a comment box for the current block; multiline comments, a confirmation before discarding a draft, and
  a confirmation before closing with comments you have not sent.
- Shows a scrollbar and a `top` / `NN%` / `end` position, with page navigation
  on `Alt+↑` / `Alt+↓` (half a page).
- Copies one or more blocks through OSC 52, keeping code lines intact.
- Sends all comments to the source agent as one structured prompt.
- Uses Python's built-in `curses`; no Python package installation is needed.

## Requirements

- [Herdr](https://herdr.io) 0.9.5 or newer.
- Python 3 with `curses` support.
- `jq` for the Herdr pane launcher.

## Installation

```sh
herdr plugin install andpeicunha/herdr-output-comment-composer
```

## Usage

Bind the `toggle` action in your Herdr configuration:

```toml
[[keys.command]]
key = "prefix+c"
type = "plugin_action"
command = "andpeicunha.output-comment-composer.toggle"
description = "output-comment-composer: toggle"
```

### Commenting

Move to a block and press `c` to comment on it. Comments appear under the
block, or the single code line, they refer to:

![Inline comments under a paragraph and under one line of a code fence](docs/inline-comments.png)

### Keys

While navigating:

| Key | Action |
| --- | --- |
| `↑` / `k` | Previous block |
| `↓` / `j` | Next block |
| `Alt+↑` / `Alt+↓` | Move half a page up / down (also `u` / `d`, `Page Up` / `Page Down`) |
| `g` / `G` | First / last block |
| `Shift+↑` / `Shift+↓` | Select blocks while you move (the cursor block stays brighter); a plain move ends the selection |
| `c` | Open the comment box for the current block, or for the whole selection (one comment on several blocks) |
| `y` | Copy the selected blocks through OSC 52 |
| `s` | Send all comments to the source agent |
| `Esc` | End the selection; if there is none, close the composer |
| `t` | Cycle and save the viewer theme |
| `?` | Show all the shortcuts in a window (`Esc`, `?` or `q` closes it) |
| `q` | Close the composer |

Closing asks first when there are comments you have not sent (`y` closes, `n`,
`Enter` or `Esc` go back). The composer closes right away when there are none.

Mouse (review view and comment box; not the modals):

| Mouse | Action |
| --- | --- |
| Left click on a block | Select it (moves the cursor) |
| Right click on a block | Comment on it, same as `c` (Herdr captures this one, so it may not reach OCC) |
| Ctrl+click or Option+click | Comment on line |
| Ctrl+click another line while editing | Saves the comment and moves to that line |
| Wheel | Scroll up / down |

Mouse is on by default and off on WSL. Set `OCC_MOUSE=off` (or `on`) to override.
While it is on, hold `Shift` (Ghostty: `Shift`) to select text with the terminal.

While the comment box is open:

![The comment box open at the bottom of the composer, with its key hints](docs/comment-box.png)

| Key | Action |
| --- | --- |
| `Enter` or `Ctrl+S` | Save the comment and close the box |
| `Shift+Enter` | New line (`Option+Enter` and `Ctrl+J` also work) |
| `Ctrl+←` / `Ctrl+→`, `Option+←` / `Option+→` | Move by word |
| `Ctrl+U` | Clear the current line |
| `Esc` | Cancel; asks before discarding changes |

`Shift+Enter` needs a terminal that supports the kitty keyboard protocol
(Ghostty, kitty, WezTerm, ...); the box turns it on while it is open and off on
exit. Elsewhere use `Option+Enter` or `Ctrl+J`.

Use your terminal's paste shortcut, usually `Ctrl+Shift+V`, inside the comment
box.

### Settings

Put settings in `config.env` inside the plugin config directory:

```sh
cd "$(herdr plugin config-dir andpeicunha.output-comment-composer)"
printf 'OCC_SIGNATURE=@your-handle\nOCC_MAX_LINES=800\n' > config.env
```

The file is read each time the composer opens and survives plugin updates.
An environment variable with the same name, set where Herdr runs, overrides it.

| Setting | Default | Effect |
| --- | --- | --- |
| `OCC_MAX_LINES` | `500` | Transcript lines to load |
| `OCC_SIGNATURE` | unset | Signature line appended to the sent prompt, e.g. `@your-handle` |
| `OCC_MOUSE` | `on` (`off` on WSL) | Mouse clicks and wheel in the review view: `on` or `off` |
| `OCC_WHEEL_INTERVAL_MS` | `60` | Minimum milliseconds between wheel steps; each accepted step moves one block like `↑`/`↓`. `0` disables the throttle |
| `OCC_THEME` | `herdr-dark` | Shared viewer theme: `herdr-dark`, `midnight`, `paper`, or `terminal` |

Press `t` to cycle through and save the themes. Set `OCC_THEME=terminal` in
`config.env` when you want the terminal's own colors. Missing or invalid values
use `herdr-dark`.

Runtime files (per-workspace pane metadata and `crash.log`) live in the plugin
state directory. Launcher errors appear in
`herdr plugin log list --plugin andpeicunha.output-comment-composer`.

## What gets sent

`s` sends one prompt to the source agent. Each comment names its block and
quotes the commented text. For example:

```
Please address these comments on your previous output:

Comment 1 on block 7:

> version = "0.4.0"

Comment:
Use 0.4.1, 0.4.0 is already taken.

Comment 2 on block 9:

> - Ship after the **lint** fix.

Comment:
Do this before tagging.

— @your-handle
```

The signature line only appears when `OCC_SIGNATURE` is set (see [Settings](#settings)).

## How it works

1. The plugin reads the current agent session metadata from Herdr.
2. Codex and Claude Code sessions are loaded from their local JSONL transcripts.
3. Recent content is split into semantic Markdown blocks and shown in a zoomed
   `curses` pane.
4. Comments stay in memory until `s` sends a structured prompt through Herdr.

The plugin does not call an external API. The configured agent may have its own
network access after it receives the feedback prompt.

## Supported sources

| Agent | Source |
| --- | --- |
| Codex | `$CODEX_HOME/sessions/**/*.jsonl` (default `~/.codex`) |
| Claude Code | `$CLAUDE_CONFIG_DIR/projects/*/*.jsonl` (default `~/.claude`) |
| Other agents | Last 200 lines from `herdr pane read` |

## Development

```sh
python3 -m unittest discover -s tests -v
```

Project layout:

| Path | Contents |
| --- | --- |
| `output_comment_composer.py` | Entry point started by `bin/output-comment-composer` |
| `occ/transcript.py` | Codex and Claude JSONL transcript loading |
| `occ/markdown.py` | Block grouping, inline Markdown, tables, and code fences |
| `occ/layout.py` | Display rows, paging, and scrollbar math |
| `occ/editor.py` | `TextBuffer`, the comment editor's text model |
| `occ/herdr_io.py` | Herdr pane reads, clipboard copy, and prompt sending |
| `occ/settings.py` | Settings from the environment and `config.env` |
| `occ/ui.py` | The `curses` interface |

For local testing:

```sh
herdr plugin link .
```

### Shared terminal UI

The canonical source is `herdr_shared_ui` in the `herdr-spec-review` repository.
This plugin bundles a fixed copy at version `1.2.0`, pinned by the package digest
in `herdr_shared_ui/PIN`. The Mermaid preview uses bundled `mermaid-ascii` binaries
for macOS and Linux on ARM64 and x86_64; it requires no Node, Go, or runtime download.
Compatible Mermaid code blocks render automatically in the Markdown view. Press `m`
to open the current diagram in a larger scrollable preview. Unsupported syntax,
unavailable renderers, and diagrams wider than the pane stay as source code. The
plugin needs no network or sibling checkout at runtime.

To update it, copy the complete canonical `herdr_shared_ui` directory into this
checkout, including `VERSION` and `PIN`. Verify the source digest against `PIN`,
update the version and digest in this README and the conformance test, then run
the test suite and inspect the interface in a terminal. Commit the bundled copy
with the plugin so normal Herdr updates include it.

A fonte canônica fica em `herdr-spec-review/herdr_shared_ui`. Este plugin embute
uma cópia fixa na versão `1.2.0`, validada pelo digest em `herdr_shared_ui/PIN`.
A prévia Mermaid usa binários `mermaid-ascii` incluídos para macOS e Linux em
ARM64 e x86_64; não exige Node, Go nem download durante a execução. Diagramas
compatíveis são renderizados automaticamente no Markdown. Pressione `m` para abrir
o diagrama atual em uma prévia rolável maior. Sintaxe não suportada, renderer
indisponível ou diagramas mais largos que o painel permanecem como código-fonte.
O plugin não precisa de rede nem do outro checkout durante a execução.

Para atualizar, copie o diretório canônico completo, incluindo `VERSION` e `PIN`,
para este checkout. Confira o digest indicado em `PIN`, atualize a versão e o
teste de conformidade, execute os testes e confira a interface no terminal. Inclua
a cópia embutida e os assets no commit do plugin para que a atualização normal do
Herdr instale todos os arquivos necessários.


### UI tests

Run the Composer curses UI in a virtual terminal, including theme switching,
help, and keyboard-operated confirmation:

```sh
uv run --no-project --with pyte python3 -m unittest tests.test_ui_e2e -v
```

The canonical Spec Review checkout can sync and check this vendored bundle with
`python3 tools/check_shared_ui_bundle.py --sync /path/to/herdr-output-comment-composer/herdr_shared_ui`.
