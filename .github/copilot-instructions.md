# Overwatch Discord Bot - Copilot Instructions

This is a Discord bot designed for Overwatch hero selection and information.

## Project Overview
- **Language**: Python 3.9+
- **Framework**: discord.py
- **Purpose**: Hero selection bot with info commands

## Setup Steps Completed
- [x] Create copilot-instructions.md
- [x] Scaffold project structure
- [x] Install dependencies
- [x] Create bot commands and hero database
- [x] Configure VS Code launch settings

## Development Guidelines
- All bot commands are organized in cogs
- Hero data is stored in data/heroes.json
- Environment variables are stored in .env file
- Use Discord intents for v2.0+ compatibility

## How to Run
```bash
pip install -r requirements.txt
python bot.py
```

## Required Environment Variables
- `DISCORD_TOKEN`: Your bot's token from Discord Developer Portal
- `COMMAND_PREFIX`: Command prefix (default: '!')

