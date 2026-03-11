# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Overwatch 2 Discord bot for random hero selection, hero info lookup, and interactive team composition sessions. Built with Python 3.9+ and discord.py 2.3+.

## Commands

```bash
# Install dependencies (uses .venv virtual environment)
pip install -r requirements.txt

# Run the bot
python bot.py
```

Requires a `.env` file with `DISCORD_TOKEN` (from Discord Developer Portal) and optional `COMMAND_PREFIX` (default: `!`). Copy `.env.example` as a template.

## Architecture

This is a single-file bot (`bot.py`) with no cog structure — all commands and logic live in one file.

**Key components in bot.py:**
- **Hero data**: Loaded from `data/heroes.json` via `load_heroes()`. Each hero has `name`, `role` (Tank/Damage/Support), `description`, and `image` URL. Heroes are keyed by lowercase slug.
- **Team comp generation**: `generate_team_comp()` builds a random OW2 team (1 Tank, 2 DPS, 2 Support). Used by the session system.
- **Session system**: In-memory `sessions` dict tracks interactive game sessions. `SessionView` (discord.ui.View) provides Join/Generate/End buttons. Sessions are tied to a host user and cap at 5 players. Session state is ephemeral — lost on bot restart.
- **Bot commands**: `!select`, `!heroes`, `!hero <name>`, `!role <role>`, `!session`, `!help`. The default help command is disabled in favor of a custom one.

**Data format** (`data/heroes.json`): JSON object where keys are hero slugs and values are `{name, role, description, image}`.

## Discord Bot Setup

The bot requires the **Message Content Intent** enabled in the Discord Developer Portal. Required permissions: Send Messages, Embed Links, Read Messages/View Channels.
