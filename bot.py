import os
import discord
from discord.ext import commands
from dotenv import load_dotenv
import json
import random
import db

# Load environment variables
load_dotenv()

# Bot configuration
TOKEN = os.getenv('DISCORD_TOKEN')
PREFIX = os.getenv('COMMAND_PREFIX', '!')

# Create bot instance with intents
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix=PREFIX, intents=intents, help_command=None)

# In-memory session tracking: {db_session_id: session_data}
sessions = {}

# Role config: display name -> (heroes.json role value, max slots)
ROLE_SLOTS = {'Tank': 1, 'DPS': 2, 'Support': 2}
ROLE_EMOJI = {'Tank': '🛡️', 'DPS': '⚔️', 'Support': '💚', 'None': '❓'}
# Map user-facing "DPS" to heroes.json "Damage"
ROLE_TO_HERO_ROLE = {'Tank': 'Tank', 'DPS': 'Damage', 'Support': 'Support'}


# Load hero data
_HERO_DATA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'heroes.json')

def load_heroes():
    try:
        with open(_HERO_DATA_PATH, 'r') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


# Generate anonymous team composition (for !select / !role — unchanged)
def generate_team_comp():
    heroes = load_heroes()
    if not heroes:
        return None

    tanks = [h for h in heroes.values() if h.get('role') == 'Tank']
    dps = [h for h in heroes.values() if h.get('role') == 'Damage']
    healers = [h for h in heroes.values() if h.get('role') == 'Support']

    if not tanks or len(dps) < 2 or len(healers) < 2:
        return None

    team = {
        'Tank': random.choice(tanks),
        'DPS': random.sample(dps, 2),
        'Healers': random.sample(healers, 2),
    }
    return team


def count_roles(session):
    """Count how many players occupy each role slot."""
    counts = {'Tank': 0, 'DPS': 0, 'Support': 0}
    for info in session['players'].values():
        role = info['role']
        if role in counts:
            counts[role] += 1
    return counts


def generate_team_comp_with_roles(players):
    """Generate a team comp respecting player role preferences.

    Players with a role preference keep that role.
    Players with 'None' preference get a random role.
    Works for any number of players (1-5).

    players: {user_id: {'name': str, 'role': 'Tank'|'DPS'|'Support'|'None'}}
    Returns: {user_id: {'role': str, 'hero': str, 'hero_data': dict}}
    """
    heroes = load_heroes()
    if not heroes:
        return None

    hero_pools = {
        'Tank': [h for h in heroes.values() if h.get('role') == 'Tank'],
        'DPS': [h for h in heroes.values() if h.get('role') == 'Damage'],
        'Support': [h for h in heroes.values() if h.get('role') == 'Support'],
    }

    if not players:
        return None

    # Assign roles: respect preferences, randomize for 'None'
    all_roles = ['Tank', 'DPS', 'Support']
    assignments = {}
    for uid, info in players.items():
        pref = info['role']
        if pref in all_roles:
            assignments[uid] = pref
        else:
            assignments[uid] = random.choice(all_roles)

    # Pick a random hero per player from their assigned role's pool
    result = {}
    used_heroes = set()
    for uid, role in assignments.items():
        pool = [h for h in hero_pools[role] if h['name'] not in used_heroes]
        if not pool:
            pool = hero_pools[role]  # fallback: allow duplicates
        hero = random.choice(pool)
        used_heroes.add(hero['name'])
        result[uid] = {
            'role': role,
            'hero': hero['name'],
            'hero_data': hero,
        }

    return result


# --- UI Views ---

class RoleSelectView(discord.ui.View):
    """Ephemeral view for picking a role when joining or changing role."""

    def __init__(self, session_id, user, is_update=False):
        super().__init__(timeout=60)
        self.session_id = session_id
        self.user = user
        self.is_update = is_update
        self._build_buttons()

    def _build_buttons(self):
        session = sessions.get(self.session_id)
        if not session:
            return
        counts = count_roles(session)

        for role, max_count in ROLE_SLOTS.items():
            current = counts[role]
            label = f"{role} ({current}/{max_count})"
            disabled = current >= max_count
            # If updating, don't disable the role the player already has
            if self.is_update:
                existing = session['players'].get(self.user.id, {}).get('role')
                if existing == role:
                    disabled = False
            style = discord.ButtonStyle.primary
            if role == 'Tank':
                style = discord.ButtonStyle.primary
            elif role == 'DPS':
                style = discord.ButtonStyle.danger
            else:
                style = discord.ButtonStyle.success
            btn = discord.ui.Button(label=label, style=style, disabled=disabled, custom_id=f"role_{role}")
            btn.callback = self._make_callback(role)
            self.add_item(btn)

        # No Preference button
        btn = discord.ui.Button(label="No Preference", style=discord.ButtonStyle.secondary, custom_id="role_None")
        btn.callback = self._make_callback('None')
        self.add_item(btn)

    def _make_callback(self, role):
        async def callback(interaction: discord.Interaction):
            await self._handle_role_pick(interaction, role)
        return callback

    async def _handle_role_pick(self, interaction: discord.Interaction, role):
        session = sessions.get(self.session_id)
        if not session:
            await interaction.response.send_message('Session no longer exists.', ephemeral=True, delete_after=5)
            return

        display_name = interaction.user.display_name
        uid = interaction.user.id

        if self.is_update:
            session['players'][uid]['role'] = role
            db.update_player_role(self.session_id, uid, role if role != 'None' else None)
            await interaction.response.edit_message(content=f"Role changed to **{role}**.", view=None)
        else:
            session['players'][uid] = {'name': display_name, 'role': role}
            db.add_session_player(self.session_id, uid, display_name, role if role != 'None' else None)
            await interaction.response.edit_message(content=f"Joined as **{role}**!", view=None, delete_after=5)

        # Update the main session embed
        session_view = session.get('view')
        if session_view:
            await session_view.update_message()


class ResultView(discord.ui.View):
    """Ephemeral view for recording win/loss (host only)."""

    def __init__(self, session_id):
        super().__init__(timeout=60)
        self.session_id = session_id

    @discord.ui.button(label='Win', style=discord.ButtonStyle.success, emoji='🏆')
    async def win_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._record(interaction, 'win')

    @discord.ui.button(label='Loss', style=discord.ButtonStyle.danger, emoji='💀')
    async def loss_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._record(interaction, 'loss')

    async def _record(self, interaction: discord.Interaction, result):
        session = sessions.get(self.session_id)
        if not session:
            await interaction.response.send_message('Session no longer exists.', ephemeral=True, delete_after=5)
            return

        game_id = session.get('current_game_id')
        if not game_id:
            await interaction.response.send_message('No game to record a result for. Generate a team comp first.', ephemeral=True, delete_after=5)
            return

        db.record_game_result(game_id, result)
        session['current_game_id'] = None
        emoji = '🏆' if result == 'win' else '💀'
        await interaction.response.edit_message(content=f"{emoji} Game recorded as **{result.upper()}**.", view=None)

        session_view = session.get('view')
        if session_view:
            await session_view.update_message()


class SessionView(discord.ui.View):
    """Main session view with 5 buttons."""

    def __init__(self, session_id, host_id):
        super().__init__(timeout=None)
        self.session_id = session_id
        self.host_id = host_id

    @discord.ui.button(label='Join Session', style=discord.ButtonStyle.green, row=0)
    async def join_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = sessions.get(self.session_id)
        if not session:
            await interaction.response.send_message('Session not found!', ephemeral=True, delete_after=5)
            return

        if len(session['players']) >= 5:
            await interaction.response.send_message('Session is full (max 5 players)!', ephemeral=True, delete_after=5)
            return

        if interaction.user.id in session['players']:
            await interaction.response.send_message('You already joined this session! Use **Change Role** to switch.', ephemeral=True, delete_after=5)
            return

        view = RoleSelectView(self.session_id, interaction.user, is_update=False)
        await interaction.response.send_message('Pick your role:', view=view, ephemeral=True)

    @discord.ui.button(label='Change Role', style=discord.ButtonStyle.secondary, row=0)
    async def change_role_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = sessions.get(self.session_id)
        if not session:
            await interaction.response.send_message('Session not found!', ephemeral=True, delete_after=5)
            return

        if interaction.user.id not in session['players']:
            await interaction.response.send_message('You are not in this session! Click **Join Session** first.', ephemeral=True, delete_after=5)
            return

        view = RoleSelectView(self.session_id, interaction.user, is_update=True)
        await interaction.response.send_message('Pick your new role:', view=view, ephemeral=True)

    @discord.ui.button(label='Generate Team Comp', style=discord.ButtonStyle.blurple, row=1)
    async def generate_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = sessions.get(self.session_id)
        if not session:
            await interaction.response.send_message('Session not found!', ephemeral=True, delete_after=5)
            return

        if interaction.user.id != self.host_id:
            await interaction.response.send_message('Only the host can generate team comps!', ephemeral=True, delete_after=5)
            return

        if not session['players']:
            await interaction.response.send_message('No players in session!', ephemeral=True, delete_after=5)
            return

        comp = generate_team_comp_with_roles(session['players'])
        if not comp:
            await interaction.response.send_message('Failed to generate team composition!', ephemeral=True, delete_after=5)
            return

        session['game_count'] += 1
        game_id = db.create_game(self.session_id, session['game_count'])
        session['current_comp'] = comp
        session['current_game_id'] = game_id

        # Save each player's assignment to DB
        for uid, assignment in comp.items():
            pinfo = session['players'].get(uid, {})
            db.add_game_player(
                game_id,
                uid,
                pinfo.get('name', 'Unknown'),
                pinfo.get('role'),
                assignment['role'],
                assignment['hero'],
            )

        await interaction.response.defer()
        await self.update_message()

    @discord.ui.button(label='Record Result', style=discord.ButtonStyle.secondary, row=1, emoji='📝')
    async def result_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = sessions.get(self.session_id)
        if not session:
            await interaction.response.send_message('Session not found!', ephemeral=True, delete_after=5)
            return

        if interaction.user.id != self.host_id:
            await interaction.response.send_message('Only the host can record results!', ephemeral=True, delete_after=5)
            return

        if not session.get('current_game_id'):
            await interaction.response.send_message('No game to record. Generate a team comp first!', ephemeral=True, delete_after=5)
            return

        view = ResultView(self.session_id)
        await interaction.response.send_message('Record the game result:', view=view, ephemeral=True)

    @discord.ui.button(label='End Session', style=discord.ButtonStyle.red, row=1)
    async def end_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = sessions.get(self.session_id)
        if not session:
            await interaction.response.send_message('Session not found!', ephemeral=True, delete_after=5)
            return

        if interaction.user.id != self.host_id:
            await interaction.response.send_message('Only the host can end the session!', ephemeral=True, delete_after=5)
            return

        message = session.get('message')
        db.end_session(self.session_id)
        del sessions[self.session_id]

        await interaction.response.defer()

        if message:
            try:
                end_embed = discord.Embed(
                    title='Overwatch 2 Session — Ended',
                    description='GG WP!',
                    color=discord.Color.dark_grey(),
                )
                await message.edit(embed=end_embed, view=None)
                await message.delete(delay=15)
            except Exception as e:
                print(f"Error ending session: {e}")

    async def update_message(self):
        session = sessions.get(self.session_id)
        if not session:
            return

        message = session.get('message')
        if not message:
            return

        embed = discord.Embed(
            title='Overwatch 2 Session',
            description='Generate role-based team compositions!',
            color=discord.Color.orange(),
        )

        # Role slot summary
        counts = count_roles(session)
        slot_line = ' | '.join(
            f"{ROLE_EMOJI[r]} {r}: {counts[r]}/{ROLE_SLOTS[r]}" for r in ROLE_SLOTS
        )
        embed.add_field(name='Role Slots', value=slot_line, inline=False)

        # Players section
        if session['players']:
            lines = []
            for uid, info in session['players'].items():
                role = info['role']
                emoji = ROLE_EMOJI.get(role, '❓')
                lines.append(f"{emoji} **{info['name']}** — {role}")
            embed.add_field(name=f"Players ({len(session['players'])}/5)", value='\n'.join(lines), inline=False)
        else:
            embed.add_field(name='Players (0/5)', value='No players yet', inline=False)

        # Team comp section
        comp = session.get('current_comp')
        if comp:
            game_num = session.get('game_count', 0)
            result_status = '⏳ Awaiting result' if session.get('current_game_id') else '✅ Result recorded'
            comp_lines = []
            for uid, assignment in comp.items():
                pname = session['players'].get(uid, {}).get('name', 'Unknown')
                emoji = ROLE_EMOJI.get(assignment['role'], '❓')
                comp_lines.append(f"{emoji} **{assignment['role']}:** {pname} → {assignment['hero']}")
            comp_text = '\n'.join(comp_lines)
            embed.add_field(
                name=f'🎮 Game #{game_num} — {result_status}',
                value=comp_text,
                inline=False,
            )
        else:
            embed.add_field(name='🎮 Team Composition', value='Press **Generate Team Comp** to start!', inline=False)

        try:
            await message.edit(embed=embed, view=self)
        except Exception as e:
            print(f"Error updating message: {e}")


# --- Events ---

@bot.event
async def on_ready():
    db.init_db()
    db.close_stale_sessions()
    print(f'{bot.user} has connected to Discord!')
    await bot.change_presence(activity=discord.Game(name="!session to start a game session"))


# --- Commands ---

@bot.command(name='help', help='Shows help for all commands')
async def help_command(ctx):
    embed = discord.Embed(
        title='Overwatch Bot Help',
        description='Available commands:',
        color=discord.Color.blue(),
    )
    embed.add_field(name=f'{PREFIX}select', value='Select a random Overwatch hero', inline=False)
    embed.add_field(name=f'{PREFIX}heroes', value='List all available heroes', inline=False)
    embed.add_field(name=f'{PREFIX}hero <name>', value='Get info about a specific hero', inline=False)
    embed.add_field(name=f'{PREFIX}role <role>', value='Select a random hero from a role', inline=False)
    embed.add_field(name=f'{PREFIX}session', value='Start an Overwatch gaming session with role selection', inline=False)
    embed.add_field(name=f'{PREFIX}stats [@user]', value='View game stats and win rate (overall + by role)', inline=False)
    embed.add_field(name=f'{PREFIX}leaderboard', value='Top players by win rate (min 5 games)', inline=False)
    embed.add_field(name=f'{PREFIX}history [count]', value='Your recent game history', inline=False)
    embed.add_field(name=f'{PREFIX}clearstats', value='Clear your game stats (requires passcode)', inline=False)
    embed.add_field(name=f'{PREFIX}help', value='Shows this message', inline=False)

    await ctx.send(embed=embed)


@bot.command(name='select', help='Select a random Overwatch hero')
async def select_hero(ctx):
    heroes = load_heroes()
    if not heroes:
        await ctx.send('No heroes loaded!', delete_after=10)
        return

    hero = random.choice(list(heroes.values()))

    embed = discord.Embed(
        title='Random Hero Selected',
        description=f"Play **{hero['name']}**!",
        color=discord.Color.gold(),
    )
    embed.add_field(name='Role', value=hero.get('role', 'Unknown'), inline=False)
    embed.add_field(name='Description', value=hero.get('description', 'No description available'), inline=False)

    if hero.get('image'):
        embed.set_image(url=hero.get('image'))

    await ctx.send(embed=embed)


@bot.command(name='heroes', help='List all available heroes')
async def list_heroes(ctx):
    heroes = load_heroes()
    if not heroes:
        await ctx.send('No heroes loaded!', delete_after=10)
        return

    embed = discord.Embed(
        title='Available Overwatch Heroes',
        color=discord.Color.blue(),
    )

    roles = {}
    for hero in heroes.values():
        role = hero.get('role', 'Unknown')
        if role not in roles:
            roles[role] = []
        roles[role].append(hero['name'])

    for role, hero_names in roles.items():
        embed.add_field(name=role, value=', '.join(hero_names), inline=False)

    await ctx.send(embed=embed)


@bot.command(name='hero', help='Get info about a specific hero')
async def hero_info(ctx, *, hero_name):
    heroes = load_heroes()

    hero = None
    for h in heroes.values():
        if h['name'].lower() == hero_name.lower():
            hero = h
            break

    if not hero:
        await ctx.send(f'Hero "{hero_name}" not found!', delete_after=10)
        return

    embed = discord.Embed(
        title=hero['name'],
        description=hero.get('description', 'No description available'),
        color=discord.Color.blue(),
    )
    embed.add_field(name='Role', value=hero.get('role', 'Unknown'), inline=False)

    if hero.get('image'):
        embed.set_image(url=hero.get('image'))

    await ctx.send(embed=embed)


@bot.command(name='role', help='Select a random hero from a role')
async def select_by_role(ctx, role):
    heroes = load_heroes()
    role_heroes = [h for h in heroes.values() if h.get('role', '').lower() == role.lower()]

    if not role_heroes:
        await ctx.send(f'No heroes found with role "{role}"!', delete_after=10)
        return

    hero = random.choice(role_heroes)

    embed = discord.Embed(
        title=f'Random {role} Hero',
        description=f"Play **{hero['name']}**!",
        color=discord.Color.gold(),
    )
    embed.add_field(name='Description', value=hero.get('description', 'No description available'), inline=False)

    if hero.get('image'):
        embed.set_image(url=hero.get('image'))

    await ctx.send(embed=embed)


@bot.command(name='session', help='Start an Overwatch 2 Session')
async def start_session(ctx):
    # Check if user already hosts an active session
    for sid, s in sessions.items():
        if s['host_id'] == ctx.author.id:
            await ctx.send('You already have an active session!', delete_after=10)
            return

    display_name = ctx.author.display_name
    guild_id = ctx.guild.id if ctx.guild else None
    channel_id = ctx.channel.id

    session_id = db.create_session(ctx.author.id, display_name, guild_id, channel_id)

    sessions[session_id] = {
        'host_id': ctx.author.id,
        'host_name': display_name,
        'players': {ctx.author.id: {'name': display_name, 'role': 'None'}},
        'current_comp': None,
        'current_game_id': None,
        'game_count': 0,
        'message': None,
        'view': None,
    }

    # Add host as session player in DB
    db.add_session_player(session_id, ctx.author.id, display_name, None)

    embed = discord.Embed(
        title='Overwatch 2 Session',
        description='Generate role-based team compositions!',
        color=discord.Color.orange(),
    )

    counts = count_roles(sessions[session_id])
    slot_line = ' | '.join(
        f"{ROLE_EMOJI[r]} {r}: {counts[r]}/{ROLE_SLOTS[r]}" for r in ROLE_SLOTS
    )
    embed.add_field(name='Role Slots', value=slot_line, inline=False)
    embed.add_field(name='Players (1/5)', value=f"{ROLE_EMOJI['None']} **{display_name}** — No Preference", inline=False)
    embed.add_field(name='🎮 Team Composition', value='Press **Generate Team Comp** to start!', inline=False)

    view = SessionView(session_id, ctx.author.id)
    message = await ctx.send(embed=embed, view=view)

    sessions[session_id]['message'] = message
    sessions[session_id]['view'] = view


@bot.command(name='stats', help='View game stats')
async def player_stats(ctx, member: discord.Member = None):
    target = member or ctx.author
    stats = db.get_player_stats(target.id)

    if not stats:
        await ctx.send(f'No game data found for **{target.display_name}**.', delete_after=10)
        return

    total = stats['total_games']
    wins = stats['wins']
    losses = stats['losses']
    win_rate = round(100 * wins / total, 1) if total > 0 else 0

    embed = discord.Embed(
        title=f"Stats for {target.display_name}",
        color=discord.Color.blue(),
    )
    embed.add_field(name='Overall', value=f"**{total}** games | **{wins}W** - **{losses}L** | **{win_rate}%** win rate", inline=False)

    # Role breakdown with best hero per role
    role_stats = db.get_player_role_stats(target.id)
    best_heroes = db.get_player_best_heroes(target.id)
    if role_stats:
        lines = []
        for rs in role_stats:
            r_total = rs['total_games']
            r_wins = rs['wins']
            r_wr = round(100 * r_wins / r_total, 1) if r_total > 0 else 0
            emoji = ROLE_EMOJI.get(rs['role'], '❓')
            line = f"{emoji} **{rs['role']}**: {r_total} games — {r_wr}% WR"
            bh = best_heroes.get(rs['role'])
            if bh:
                bh_wr = bh['win_rate']
                line += f"\n\u2003Best: **{bh['hero']}** — {bh['total_games']} games, {bh_wr}% WR"
            lines.append(line)
        embed.add_field(name='By Role', value='\n'.join(lines), inline=False)

    await ctx.send(embed=embed)


@bot.command(name='leaderboard', help='Top players by win rate')
async def leaderboard(ctx):
    if not ctx.guild:
        await ctx.send('This command can only be used in a server.', delete_after=10)
        return

    rows = db.get_leaderboard(ctx.guild.id)
    if not rows:
        await ctx.send('No leaderboard data yet. Play at least 5 games with recorded results!', delete_after=10)
        return

    embed = discord.Embed(
        title='Leaderboard — Top Win Rates',
        description='Minimum 5 games with recorded results',
        color=discord.Color.gold(),
    )

    lines = []
    medals = ['🥇', '🥈', '🥉']
    for i, row in enumerate(rows):
        prefix = medals[i] if i < 3 else f'`{i+1}.`'
        lines.append(f"{prefix} **{row['player_name']}** — {row['win_rate']}% ({row['wins']}W/{row['losses']}L, {row['total_games']} games)")
    embed.description = '\n'.join(lines)

    await ctx.send(embed=embed)


@bot.command(name='history', help='Recent game history')
async def history(ctx, count: int = 10):
    count = max(1, min(count, 25))
    rows = db.get_player_history(ctx.author.id, count)

    if not rows:
        await ctx.send('No game history found.', delete_after=10)
        return

    embed = discord.Embed(
        title=f"Game History for {ctx.author.display_name}",
        color=discord.Color.blue(),
    )

    lines = []
    for row in rows:
        result_emoji = '🏆' if row['result'] == 'win' else '💀'
        emoji = ROLE_EMOJI.get(row['assigned_role'], '❓')
        date_str = row['created_at'][:10]
        lines.append(f"{result_emoji} {emoji} **{row['assigned_role']}** — {row['assigned_hero']} ({date_str})")
    embed.description = '\n'.join(lines)

    await ctx.send(embed=embed)


@bot.command(name='clearstats', help='Clear your game stats')
async def clear_stats(ctx, passcode: str = None):
    if passcode != 'confirmdeletion':
        await ctx.send(f'To confirm, type: `{PREFIX}clearstats confirmdeletion`', delete_after=10)
        return

    db.clear_player_stats(ctx.author.id)
    await ctx.send(f'All stats cleared for **{ctx.author.display_name}**.', delete_after=10)


# Run the bot
if __name__ == '__main__':
    bot.run(TOKEN)
