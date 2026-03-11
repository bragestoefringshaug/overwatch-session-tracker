import sqlite3
import os
from datetime import datetime, timezone

DB_PATH = os.path.join(os.path.dirname(__file__), 'ow_sessions.db')


def _get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = _get_conn()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            host_discord_id INTEGER NOT NULL,
            host_name TEXT NOT NULL,
            guild_id INTEGER,
            channel_id INTEGER,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            is_active INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            game_number INTEGER NOT NULL,
            result TEXT CHECK(result IN ('win', 'loss') OR result IS NULL),
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        );

        CREATE TABLE IF NOT EXISTS session_players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            player_discord_id INTEGER NOT NULL,
            player_name TEXT NOT NULL,
            role_preference TEXT,
            joined_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id),
            UNIQUE(session_id, player_discord_id)
        );

        CREATE TABLE IF NOT EXISTS game_players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id INTEGER NOT NULL,
            player_discord_id INTEGER NOT NULL,
            player_name TEXT NOT NULL,
            role_preference TEXT,
            assigned_role TEXT,
            assigned_hero TEXT,
            FOREIGN KEY (game_id) REFERENCES games(id)
        );
    """)
    conn.commit()
    conn.close()


def close_stale_sessions():
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "UPDATE sessions SET is_active = 0, ended_at = ? WHERE is_active = 1",
        (now,),
    )
    conn.commit()
    conn.close()


def create_session(host_discord_id, host_name, guild_id, channel_id):
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    c = conn.execute(
        "INSERT INTO sessions (host_discord_id, host_name, guild_id, channel_id, started_at) VALUES (?, ?, ?, ?, ?)",
        (host_discord_id, host_name, guild_id, channel_id, now),
    )
    session_id = c.lastrowid
    conn.commit()
    conn.close()
    return session_id


def end_session(session_id):
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "UPDATE sessions SET is_active = 0, ended_at = ? WHERE id = ?",
        (now, session_id),
    )
    conn.commit()
    conn.close()


def add_session_player(session_id, player_discord_id, player_name, role_preference=None):
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT OR REPLACE INTO session_players (session_id, player_discord_id, player_name, role_preference, joined_at) VALUES (?, ?, ?, ?, ?)",
        (session_id, player_discord_id, player_name, role_preference, now),
    )
    conn.commit()
    conn.close()


def update_player_role(session_id, player_discord_id, role_preference):
    conn = _get_conn()
    conn.execute(
        "UPDATE session_players SET role_preference = ? WHERE session_id = ? AND player_discord_id = ?",
        (role_preference, session_id, player_discord_id),
    )
    conn.commit()
    conn.close()


def create_game(session_id, game_number):
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    c = conn.execute(
        "INSERT INTO games (session_id, game_number, created_at) VALUES (?, ?, ?)",
        (session_id, game_number, now),
    )
    game_id = c.lastrowid
    conn.commit()
    conn.close()
    return game_id


def add_game_player(game_id, player_discord_id, player_name, role_preference, assigned_role, assigned_hero):
    conn = _get_conn()
    conn.execute(
        "INSERT INTO game_players (game_id, player_discord_id, player_name, role_preference, assigned_role, assigned_hero) VALUES (?, ?, ?, ?, ?, ?)",
        (game_id, player_discord_id, player_name, role_preference, assigned_role, assigned_hero),
    )
    conn.commit()
    conn.close()


def record_game_result(game_id, result):
    conn = _get_conn()
    conn.execute(
        "UPDATE games SET result = ? WHERE id = ?",
        (result, game_id),
    )
    conn.commit()
    conn.close()


def get_player_stats(player_discord_id):
    conn = _get_conn()
    row = conn.execute("""
        SELECT
            COUNT(*) as total_games,
            SUM(CASE WHEN g.result = 'win' THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN g.result = 'loss' THEN 1 ELSE 0 END) as losses
        FROM game_players gp
        JOIN games g ON gp.game_id = g.id
        WHERE gp.player_discord_id = ? AND g.result IS NOT NULL
    """, (player_discord_id,)).fetchone()
    conn.close()
    if not row or row['total_games'] == 0:
        return None
    return dict(row)


def get_player_role_stats(player_discord_id):
    conn = _get_conn()
    rows = conn.execute("""
        SELECT
            gp.assigned_role as role,
            COUNT(*) as total_games,
            SUM(CASE WHEN g.result = 'win' THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN g.result = 'loss' THEN 1 ELSE 0 END) as losses
        FROM game_players gp
        JOIN games g ON gp.game_id = g.id
        WHERE gp.player_discord_id = ? AND g.result IS NOT NULL
        GROUP BY gp.assigned_role
    """, (player_discord_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_player_best_heroes(player_discord_id):
    conn = _get_conn()
    rows = conn.execute("""
        SELECT
            gp.assigned_role as role,
            gp.assigned_hero as hero,
            COUNT(*) as total_games,
            SUM(CASE WHEN g.result = 'win' THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN g.result = 'loss' THEN 1 ELSE 0 END) as losses,
            ROUND(100.0 * SUM(CASE WHEN g.result = 'win' THEN 1 ELSE 0 END) / COUNT(*), 1) as win_rate
        FROM game_players gp
        JOIN games g ON gp.game_id = g.id
        WHERE gp.player_discord_id = ? AND g.result IS NOT NULL
        GROUP BY gp.assigned_role, gp.assigned_hero
        ORDER BY gp.assigned_role, win_rate DESC, total_games DESC
    """, (player_discord_id,)).fetchall()
    conn.close()
    # Return only the best hero per role (first row per role due to ORDER BY)
    best = {}
    for r in rows:
        role = r['role']
        if role not in best:
            best[role] = dict(r)
    return best


def clear_player_stats(player_discord_id):
    conn = _get_conn()
    conn.execute("DELETE FROM game_players WHERE player_discord_id = ?", (player_discord_id,))
    conn.execute("DELETE FROM session_players WHERE player_discord_id = ?", (player_discord_id,))
    conn.commit()
    conn.close()


def get_leaderboard(guild_id, limit=10, min_games=5):
    conn = _get_conn()
    rows = conn.execute("""
        SELECT
            gp.player_discord_id,
            gp.player_name,
            COUNT(*) as total_games,
            SUM(CASE WHEN g.result = 'win' THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN g.result = 'loss' THEN 1 ELSE 0 END) as losses,
            ROUND(100.0 * SUM(CASE WHEN g.result = 'win' THEN 1 ELSE 0 END) / COUNT(*), 1) as win_rate
        FROM game_players gp
        JOIN games g ON gp.game_id = g.id
        JOIN sessions s ON g.session_id = s.id
        WHERE s.guild_id = ? AND g.result IS NOT NULL
        GROUP BY gp.player_discord_id
        HAVING COUNT(*) >= ?
        ORDER BY win_rate DESC, total_games DESC
        LIMIT ?
    """, (guild_id, min_games, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_player_history(player_discord_id, limit=10):
    conn = _get_conn()
    rows = conn.execute("""
        SELECT
            g.created_at,
            g.result,
            gp.assigned_role,
            gp.assigned_hero
        FROM game_players gp
        JOIN games g ON gp.game_id = g.id
        WHERE gp.player_discord_id = ? AND g.result IS NOT NULL
        ORDER BY g.created_at DESC
        LIMIT ?
    """, (player_discord_id, limit)).fetchall()
    conn.close()
    return [dict(r) for r in rows]
