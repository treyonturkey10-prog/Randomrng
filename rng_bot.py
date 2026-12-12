import os
import json
import time
import sqlite3
import asyncio
import random
import re
import signal
import logging
from collections import deque
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# VOICE FIX: davey 0.2+ makes discord.py 2.7.x voice completely silent.
# Some hosts keep the newest davey even when `davey==0.1.7` is listed, so the bot
# downgrades it itself on startup and restarts once so the right one is loaded.
# ---------------------------------------------------------------------------
def _fix_davey_version():
    import sys
    import subprocess
    from importlib.metadata import version, PackageNotFoundError
    try:
        dv = version("davey")
    except PackageNotFoundError:
        return
    nums = [int(x) for x in re.findall(r"\d+", dv)[:3]] or [0]
    while len(nums) < 3:
        nums.append(0)
    if tuple(nums) < (0, 2, 0):
        return
    print(f"[voice-fix] davey {dv} is installed and breaks voice. Downgrading to <0.2 ...", flush=True)
    if os.environ.get("GALAXY_DAVEY_FIX_TRIED") == "1":
        print("[voice-fix] Already tried once; not looping. Fix the Packages list manually.", flush=True)
        return
    base = [sys.executable, "-m", "pip", "install", "--no-input", "--force-reinstall", "--no-deps",
            "davey>=0.1.6,<0.2"]
    ok = False
    for extra in ([], ["--user"], ["--break-system-packages"], ["--user", "--break-system-packages"]):
        try:
            res = subprocess.run(base + extra, capture_output=True, text=True, timeout=240)
        except Exception as exc:
            print(f"[voice-fix] pip could not run: {exc}", flush=True)
            continue
        if res.returncode == 0:
            ok = True
            break
        print("[voice-fix] pip failed:", (res.stderr or res.stdout)[-400:], flush=True)
    if not ok:
        print("[voice-fix] Could not downgrade davey automatically.", flush=True)
        return
    try:
        out = subprocess.run(
            [sys.executable, "-c", "from importlib.metadata import version; print(version('davey'))"],
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()
    except Exception:
        out = ""
    print(f"[voice-fix] davey is now {out or '?'}; restarting bot once to load it.", flush=True)
    if out and out.split(".")[:2] != ["0", "2"] and not out.startswith(("0.2", "1.")):
        os.environ["GALAXY_DAVEY_FIX_TRIED"] = "1"
        os.execv(sys.executable, [sys.executable] + sys.argv)


try:
    _fix_davey_version()
except Exception as _exc:  # never stop the bot over this
    print(f"[voice-fix] skipped: {_exc}", flush=True)

import discord
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("galaxy_bot")

# ---------------------------------------------------------------------------
# BOT TOKEN — set DISCORD_TOKEN in your host's environment variables or in .env.
# Do not hard-code bot tokens in source files. If a token was exposed, reset it
# in Discord Developer Portal before deploying.
# ---------------------------------------------------------------------------
TOKEN = (os.getenv("DISCORD_TOKEN", "") or "").strip()
PREFIX = os.getenv("PREFIX", "+")
# For multiple servers, optionally set JSON environment variables keyed by
# Discord server ID. Example:
# INVITES_CHANNEL_IDS={"GUILD_ID_1":111111111111111111,"GUILD_ID_2":222222222222222222}
# MOD_LOG_CHANNEL_IDS={"GUILD_ID_1":333333333333333333}
def load_guild_channel_map(variable_name):
    raw = os.getenv(variable_name, "").strip()
    if not raw:
        return {}
    try:
        return {int(guild_id): int(channel_id)
                for guild_id, channel_id in json.loads(raw).items()}
    except (ValueError, TypeError, json.JSONDecodeError):
        raise SystemExit(f"{variable_name} must be valid JSON mapping server IDs to channel IDs.")

INVITES_CHANNEL_IDS = load_guild_channel_map("INVITES_CHANNEL_IDS")
MOD_LOG_CHANNEL_IDS = load_guild_channel_map("MOD_LOG_CHANNEL_IDS")

# =====================================================================
# RANDOM RNG GAME — server config (this server only)
# =====================================================================

DEFAULT_INVITES_CHANNEL_ID = int(os.getenv("INVITES_CHANNEL_ID", "1565476371436802166"))
DEFAULT_MOD_LOG_CHANNEL_ID = int(os.getenv("MOD_LOG_CHANNEL_ID", "1565476371436802166"))
STRIKE_LOG_CHANNEL_ID = 1565476371076087865
STAFF_STRIKE_ONE_ROLE_ID = 1565476366521212952
STAFF_STRIKE_TWO_ROLE_ID = 1565476366521212951
STAFF_STRIKE_THREE_ROLE_ID = 1565476366521212950
STAFF_STRIKE_LEVEL_ROLE_IDS = (
    STAFF_STRIKE_ONE_ROLE_ID,
    STAFF_STRIKE_TWO_ROLE_ID,
    STAFF_STRIKE_THREE_ROLE_ID,
)
STAFF_STRIKE_EXPIRE_DAYS = 15
GIVEAWAY_BOT_ID = 0
GIVEAWAY_PING_ROLE_ID = 1565476366076354624
LEAKS_CHANNEL_ID = 1574231843920814121
LEAKS_PING_ROLE_ID = 1565476366076354627
STAFF_APP_CHANNEL_ID = 1565476370606202944
STAFF_APP_BOT_USER_ID = 0
STAFF_APP_PING_ROLE_ID = 1579318828700139520
STAFF_GUIDELINES_CHANNEL_ID = 1565476371076087866
STAFF_GUIDELINES_PING_ROLE_ID = 1565476366521212957
MAX_SQLITE_INT = (1 << 63) - 1
JOIN_WINDOW_SECONDS = int(os.getenv("JOIN_WINDOW_SECONDS", "20"))
JOIN_BURST_LIMIT = int(os.getenv("JOIN_BURST_LIMIT", "6"))
JOIN_GHOST_PING_CHANNELS = (
    (1577504377390895134, "server-updates"),
    (1565476370413527206, "game-link"),
    (1569402503706059003, "bug-reports"),
)
JOIN_GHOST_PING_CHANNEL_IDS = tuple(cid for cid, _ in JOIN_GHOST_PING_CHANNELS)
JOIN_GHOST_PING_DELETE_DELAY = 3.0
WELCOME_CHANNEL_ID = 1565476370207735925

ROLE_IDS = {
    "spongebob": 1568368113249034310,
    "marcelthegoat": 1576037842369388765,
    "brawlka": 1565476366542176394,
    "co_owner": 1569013229621870713,
    "lead_developer": 1569013870977220671,
    "developer": 1565476366533660715,
    "server_manager": 1565476366542176390,
    "staff_manager": 1565476366542176389,
    "community_manager": 1565863946412494949,
    "assistant_community_manager": 1565476366533660721,
    "partnership_manager": 1569130222018764840,
    "manager_team": 1579318828700139520,
    "head_admin": 1565476366533660717,
    "admin": 1565476366533660716,
    "head_moderator": 1565476366533660714,
    "senior_moderator": 1565476366533660713,
    "moderator": 1565476366533660712,
    "trial_moderator": 1565476366521212958,
    "tester": 1565476366521212956,
    "staff_team": 1565476366521212957,
}

def _role_set(*keys):
    return {ROLE_IDS[k] for k in keys if ROLE_IDS.get(k)}

# Permission ladder (higher number = more power)
# 1 Tester / Trial Mod / Mod / Staff Team
# 2 Senior Mod / Head Mod
# 3 Administrator
# 4 Head Admin / Partnership / Assistant Community / Developer
# 5 Lead Dev / Server Manager / Staff Manager / Community Manager / Manager Team
# 6 Ownership (Sponge, Marcel, Brawlka, Co-Owner)
PERM_ROLE_IDS = {
    1: _role_set("tester", "trial_moderator", "moderator", "staff_team"),
    2: _role_set("senior_moderator", "head_moderator"),
    3: _role_set("admin"),
    4: _role_set(
        "head_admin",
        "partnership_manager",
        "assistant_community_manager",
        "developer",
    ),
    5: _role_set(
        "lead_developer",
        "server_manager",
        "staff_manager",
        "community_manager",
        "manager_team",
    ),
    6: _role_set("spongebob", "marcelthegoat", "brawlka", "co_owner"),
}
PERM1_ROLE_IDS = set().union(*(v for v in PERM_ROLE_IDS.values() if v))
ROLE_RANK = {role_id: level for level, role_ids in PERM_ROLE_IDS.items() for role_id in role_ids if role_id}

MEMBER_ROLE_ID = 1565476366500237407
MEMBER_ALLOWED_COMMANDS = {
    "avatar", "userinfo", "whois", "snipe", "editsnipe", "poll", "remind", "remindme",
    "botinfo", "uptime", "membercount", "mc", "help", "ping", "report",
}

BLACKLISTED_WORDS = [
    "nigger", "nigga", "faggot", "fag", "tranny", "retard", "retarded",
    "nazi", "hitler", "kike", "chink", "spic", "coon", "beaner",
    "fuck bitch", "fuck you bitch",
    "femboy", "d*ck", "dick", "cock", "pussy", "whore", "slut", "hoe",
    "porn", "nudes", "onlyfans",
    "kys", "kill yourself", "kill urself", "hang yourself", "go die",
    "neck yourself", "end yourself",
]

DISCORD_GG_INVITE_PATTERN = re.compile(
    r"(?i)(?<![\w.-])(?:https?://)?(?:www\.|ptb\.|canary\.)?(?:discord\.gg|discord(?:app)?\.com/invite)/[A-Za-z0-9-]+(?:\?[^\s]*)?"
)
PARTNERSHIP_INVITE_CHANNEL_IDS = {
    1565476370413527201,
    1569071264138793142,
}
BOT_STATUS_TEXT = "Random RNG Game"
INVITE_LINK_ROLE_ID = 1565476366521212957
INVITE_ALERT_CHANNEL_ID = 1565476370207735918
WORD_TIMEOUT_MINUTES = {4: 30, 5: 60, 6: 360, 7: 720}
WORD_STRIKE_WINDOW_DAYS = 30

BAN_ROLE_IDS = set().union(PERM_ROLE_IDS[4], PERM_ROLE_IDS[5], PERM_ROLE_IDS[6])  # Head Admin+
KICK_ROLE_IDS = set().union(PERM_ROLE_IDS[3], PERM_ROLE_IDS[4], PERM_ROLE_IDS[5], PERM_ROLE_IDS[6])
BLACKLIST_ROLE_IDS = set(PERM_ROLE_IDS[6])
ADMIN_ACTION_ROLE_IDS = set(KICK_ROLE_IDS)
OWNER_ACTION_ROLE_IDS = set(BLACKLIST_ROLE_IDS)


def effective_staff_rank(member):
    rank = max((ROLE_RANK.get(role.id, 0) for role in getattr(member, "roles", [])), default=0)
    if getattr(member, "id", None) in SPECIAL_USERS:
        rank = 6
    return rank


def has_staff_rank(member, minimum_rank):
    return effective_staff_rank(member) >= minimum_rank


def require_staff_rank(minimum_rank):
    async def predicate(ctx):
        return (
            ctx.author.id in SPECIAL_USERS
            or ctx.author.id == ctx.guild.owner_id
            or ctx.author.guild_permissions.administrator
            or has_staff_rank(ctx.author, minimum_rank)
        )
    return commands.check(predicate)


def require_founder_or_coowner():
    async def predicate(ctx):
        return (ctx.author.id in SPECIAL_USERS or ctx.author.id == ctx.guild.owner_id
                or ctx.author.guild_permissions.administrator
                or has_any_role(ctx.author, OWNER_ACTION_ROLE_IDS))
    return commands.check(predicate)

STAFF_STRIKE_ROLE_IDS = set(PERM_ROLE_IDS[5]) | set(PERM_ROLE_IDS[6])
STRIKE_COMMAND_ROLE_IDS = _role_set(
    "spongebob", "marcelthegoat", "brawlka", "co_owner",
    "lead_developer", "developer",
    "server_manager", "staff_manager", "community_manager",
    "manager_team", "head_admin",
)


def require_strike_access():
    async def predicate(ctx):
        if ctx.guild is None:
            return False
        return (
            ctx.author.id == ctx.guild.owner_id
            or ctx.author.id in SPECIAL_USERS
            or bool(member_role_ids(ctx.author) & STRIKE_COMMAND_ROLE_IDS)
        )
    return commands.check(predicate)


PROTECTED_PING_USER_IDS = {
    1464807318637121618,
    1532561566271017009,
}
# Role that may ping protected ("no ping") users.
# Edit this ID (or add more to the set below) to change who can bypass the no-ping rule.
NO_PING_BYPASS_ROLE_ID = 1566591397405138984
PING_BYPASS_EXTRA_ROLE_IDS = {NO_PING_BYPASS_ROLE_ID}
PING_BYPASS_STAFF_ROLE_IDS = set(PERM1_ROLE_IDS)
PING_BYPASS_ROLE_IDS = PING_BYPASS_EXTRA_ROLE_IDS | PING_BYPASS_STAFF_ROLE_IDS
DIRECTOR_ONLY_CHANNEL_IDS = set()
DIRECTOR_PLUS_ROLE_IDS = _role_set(
    "spongebob", "marcelthegoat", "brawlka", "co_owner",
    "lead_developer", "server_manager", "staff_manager", "manager_team",
)
USER_MENTION_PATTERN = re.compile(r"<@!?(\d{15,22})>")


def can_ping_protected_users(member):
    if getattr(member, "id", None) in PROTECTED_PING_USER_IDS:
        return True
    return bool(member_role_ids(member) & PING_BYPASS_ROLE_IDS)


def protected_users_pinged(message):
    pinged = {u.id for u in message.mentions if u.id in PROTECTED_PING_USER_IDS}
    for raw_id in USER_MENTION_PATTERN.findall(message.content or ""):
        if int(raw_id) in PROTECTED_PING_USER_IDS:
            pinged.add(int(raw_id))
    return pinged


SPECIAL_USERS = {
    1015783849923457034,
    841710745897009212,
    1464807318637121618,
    1532561566271017009,
}

BAN_USER_ALLOWLIST = set()
KICK_USER_ALLOWLIST = set()
BLACKLIST_USER_ALLOWLIST = set()

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
intents.dm_messages = True
intents.guild_messages = True
intents.messages = True

# Random RNG Game visual identity, from the server banner: strawberry red + sky blue.
# (The old base color was almost the same shade as Discord's dark theme, so panels
# with no explicit color looked like they had no color bar at all.)
GALAXY_ACCENT = discord.Color.from_rgb(88, 166, 255)        # sky blue (brand)
GALAXY_COLOR = discord.Color.from_rgb(224, 56, 66)            # strawberry red (banner elephant), default for panels with no color
# Staff records keep the RNG base theme, with restrained status colors.
STRIKE_ISSUED_COLOR = discord.Color.from_rgb(255, 170, 70)
STRIKE_REMOVED_COLOR = discord.Color.from_rgb(80, 200, 120)
SUCCESS_COLOR = discord.Color.from_rgb(80, 200, 120)
WARN_COLOR = discord.Color.from_rgb(255, 170, 70)
ERROR_COLOR = discord.Color.from_rgb(235, 80, 90)


def _guess_panel_style(text):
    """Pick a title + color from a plain message so every reply looks like an RNG panel."""
    t = (text or "").strip()
    low = t.casefold()
    if t.startswith(("❌", "🚫", "⛔")):
        return "RNG  /  NOTICE", ERROR_COLOR
    if t.startswith(("⚠️", "⚠")):
        return "RNG  /  HEADS UP", WARN_COLOR
    if t.startswith(("✅", "☑️")):
        return "RNG  /  DONE", SUCCESS_COLOR
    if any(k in low for k in ("banned", "blacklist", "kicked", "deleted", "removed", "cleared")):
        return "RNG  /  MODERATION", WARN_COLOR
    if any(k in low for k in ("muted", "deafened", "timeout", "slowmode", "locked")):
        return "RNG  /  MODERATION", WARN_COLOR
    if any(k in low for k in ("unmuted", "undeafen", "unlocked", "unbanned", "gave ", "added")):
        return "RNG  /  DONE", SUCCESS_COLOR
    if any(k in low for k in ("can’t", "can't", "couldn’t", "couldn't", "invalid", "failed",
                              "don’t", "don't", "you need", "not allowed", "no permission")):
        return "RNG  /  NOTICE", ERROR_COLOR
    if t.startswith("Usage:") or "example" in low:
        return "RNG  /  HELP", GALAXY_ACCENT
    return "RNG  /  INFO", GALAXY_ACCENT


# RNG Coins icon (optional asset shipped next to the bot file)
GALAXY_COIN_ICON_PATH = ""  # coins system removed
GALAXY_COIN_ICON_FILENAME = ""


def build_rng_embed(content=None, *, title=None, color=None, footer="Random RNG Game"):
    """Build a neat standard RNG panel. Used by ctx.send and log helpers."""
    text = None if content is None else str(content).strip()
    if title is None or color is None:
        guessed_title, guessed_color = _guess_panel_style(text or "")
        title = title or guessed_title
        color = color or guessed_color
    embed = discord.Embed(title=title, color=color, timestamp=discord.utils.utcnow())
    if text:
        embed.description = text
    if footer:
        embed.set_footer(text=footer)
    return embed


def build_mod_action_embed(
    *,
    action_title,
    member_display,
    reason,
    moderator,
    case_id=None,
    extra_fields=None,
    color=None,
    thumbnail_url=None,
):
    """Staff action panel - warn / kick / ban / timeout / vc / etc."""
    _t = str(action_title).strip()
    embed = discord.Embed(
        title=_t if _t.upper().startswith(("RNG", "STAFF")) else f"RNG  /  {_t.upper()}",
        color=color or WARN_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    safe_reason = discord.utils.escape_markdown(
        discord.utils.escape_mentions(str(reason or "No reason provided"))
    )
    embed.add_field(name="Member", value=str(member_display), inline=True)
    embed.add_field(name="Staff", value=str(moderator), inline=True)
    if case_id is not None:
        embed.add_field(name="Case", value=f"`#{case_id}`", inline=True)
    embed.add_field(name="Reason", value=safe_reason[:1024], inline=False)
    if extra_fields:
        for name, value, inline in extra_fields:
            embed.add_field(name=name, value=value, inline=inline)
    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)
    embed.set_footer(text="RNG  ·  MODERATION")
    return embed


async def send_panel(destination, content=None, *, title=None, color=None, embed=None, **kwargs):
    """Send an RNG panel to any channel/messageable (not only ctx)."""
    if destination is None:
        return None
    if embed is None:
        embed = build_rng_embed(content, title=title, color=color)
    else:
        if embed.color is None or embed.color.value == 0:
            embed.color = GALAXY_COLOR
        if not embed.footer or not embed.footer.text:
            embed.set_footer(text="Random RNG Game")
        if embed.timestamp is None:
            embed.timestamp = discord.utils.utcnow()
    kwargs.setdefault("allowed_mentions", discord.AllowedMentions.none())
    return await destination.send(embed=embed, **kwargs)


class RNGContext(commands.Context):
    """Every reply goes out as a clean RNG panel."""
    async def send(self, content=None, **kwargs):
        embed = kwargs.get("embed")
        if embed is None and content is not None:
            embed = build_rng_embed(content)
            kwargs.pop("content", None)
            kwargs["embed"] = embed
            content = None
        if embed is not None:
            if embed.color is None or embed.color.value == 0:
                embed.color = GALAXY_COLOR
            if not embed.footer or not embed.footer.text:
                embed.set_footer(text="Random RNG Game")
            if embed.timestamp is None:
                embed.timestamp = discord.utils.utcnow()
            # plain embeds with only a description still get a title so they look like panels
            if not embed.title and embed.description:
                guessed_title, guessed_color = _guess_panel_style(embed.description)
                embed.title = guessed_title
                if embed.color == GALAXY_COLOR:
                    embed.color = guessed_color
        kwargs.setdefault("allowed_mentions", discord.AllowedMentions.none())
        kwargs.pop("reference", None)
        kwargs.pop("mention_author", None)
        return await super().send(content, **kwargs)


# ---------------------------------------------------------------------------
# SHARED LOOK: every embed the bot sends - commands, slash replies, DMs, logs - gets the
# RNG color, footer and timestamp if it doesn't have one, and plain-text slash replies
# become proper RNG panels. Replies that ping people stay plain so the ping still works.
# ---------------------------------------------------------------------------
_MISSING = discord.utils.MISSING


def _polish_embed(embed):
    if not isinstance(embed, discord.Embed):
        return embed
    if embed.color is None or embed.color.value == 0:
        embed.color = GALAXY_COLOR
    if not embed.footer or not embed.footer.text:
        embed.set_footer(text="Random RNG Game")
    if embed.timestamp is None:
        embed.timestamp = discord.utils.utcnow()
    return embed


def _polish_outgoing(content, kwargs, *, empty):
    """Polish embeds; turn a plain string into an RNG panel when it's safe to."""
    embed = kwargs.get("embed")
    if embed is not None and embed is not _MISSING:
        _polish_embed(embed)
    for e in (kwargs.get("embeds") or ()):
        _polish_embed(e)
    has_embed = (embed is not None and embed is not _MISSING) or bool(kwargs.get("embeds"))
    has_file = any(kwargs.get(k) is not None and kwargs.get(k) is not _MISSING and kwargs.get(k) != []
                   for k in ("file", "files", "poll"))
    if (isinstance(content, str) and content.strip() and not has_embed and not has_file
            and len(content) <= 4000
            and "@everyone" not in content and "@here" not in content
            and ("<@" not in content or kwargs.get("ephemeral"))):
        kwargs["embed"] = build_rng_embed(content)
        content = empty
    return content, kwargs


_orig_messageable_send = discord.abc.Messageable.send
_orig_interaction_send = discord.InteractionResponse.send_message
_orig_webhook_send = discord.Webhook.send


async def _rng_messageable_send(self, content=None, **kwargs):
    for key in ("embed",):
        if kwargs.get(key) is not None:
            _polish_embed(kwargs[key])
    for e in (kwargs.get("embeds") or ()):
        _polish_embed(e)
    return await _orig_messageable_send(self, content, **kwargs)


async def _rng_interaction_send(self, content=None, **kwargs):
    content, kwargs = _polish_outgoing(content, kwargs, empty=None)
    return await _orig_interaction_send(self, content, **kwargs)


async def _rng_webhook_send(self, content=_MISSING, **kwargs):
    if getattr(self, "type", None) == discord.WebhookType.application and kwargs.get("username") is None:
        content, kwargs = _polish_outgoing(content, kwargs, empty=_MISSING)
    return await _orig_webhook_send(self, content, **kwargs)


discord.abc.Messageable.send = _rng_messageable_send
discord.InteractionResponse.send_message = _rng_interaction_send
discord.Webhook.send = _rng_webhook_send


bot = commands.Bot(
    command_prefix=PREFIX,
    intents=intents,
    help_command=None,
    cls=RNGContext,
    allowed_mentions=discord.AllowedMentions.none(),
)
BOT_STARTED_AT = time.time()

# --- stubs for removed coins/riddles/codes (keep references from dying quietly) ---
active_codes = {}
active_galaxy_questions = {}
def get_coin_balance(guild_id, user_id):
    return 0
def change_coins(guild_id, user_id, amount):
    return 0
def get_bank_balance(guild_id, user_id):
    return 0
def parse_coin_amount(raw_value, current_balance=None):
    raise ValueError("coins disabled")
def clamp_coins(value):
    return 0
def apply_rng_coin_icon(embed):
    return None
def spend_coins(guild_id, user_id, amount):
    return False, 0
def _safe_coin_totals(*a, **k):
    return 0, 0
def _cooldown_lines(guild_id, user_id):
    return ["Coins system removed."]
async def _send_code_drop(*a, **k):
    return None
async def handle_giveaway_coin_winners(*a, **k):
    return False
def can_start_riddles(*a, **k):
    return False
POKER_SUITS = {0: "♠", 1: "♥", 2: "♦", 3: "♣", "S": "♠", "H": "♥", "D": "♦", "C": "♣",
               "s": "♠", "h": "♥", "d": "♦", "c": "♣"}
async def _award_code_claim(*a, **k):
    return None



COMMAND_BANNED_USER_IDS = {}


@bot.check
async def _global_command_ban(ctx):
    return ctx.author.id not in COMMAND_BANNED_USER_IDS


# TTS slash commands (/join, /leave, /say, /set ..., /debug ..., /tts ...) are only for staff
# (including the Staff Team and Junior Admin roles) and for members who have the TTS role.
TTS_ACCESS_ROLE_ID = 1565476366521212954  # no mic
TTS_SLASH_COMMAND_NAMES = {
    "join", "leave", "skip", "clear", "say", "voices", "channel", "settings",
    "help", "queue", "replay", "set", "debug", "tts",
}


def tts_slash_allowed(member) -> bool:
    """Staff (any staff-ladder role, owner, admin, special users) or the TTS role."""
    if member is None or not hasattr(member, "roles"):
        return False
    allowed_role_ids = {TTS_ACCESS_ROLE_ID, STAFF_TEAM_ROLE_ID, ROLE_IDS["admin"]}
    if any(r.id in allowed_role_ids for r in member.roles):
        return True
    return is_staff_member(member)


async def _slash_command_ban_check(interaction: discord.Interaction) -> bool:
    # Silent: no reply at all for banned users.
    if interaction.user.id in COMMAND_BANNED_USER_IDS:
        return False
    cmd = interaction.command
    if cmd is not None:
        root = getattr(cmd, "root_parent", None) or cmd
        if root.name in TTS_SLASH_COMMAND_NAMES and not tts_slash_allowed(interaction.user):
            try:
                await interaction.response.send_message(
                    "You need the TTS role or a staff role to use the TTS commands.",
                    ephemeral=True,
                )
            except Exception:
                pass
            return False
    return True


def _install_view_ban():
    """Make buttons, selects and modals ignore banned users too, even on views
    that define their own interaction_check."""
    def _wrap(orig):
        async def wrapper(self, *args, **kwargs):
            for a in list(args) + list(kwargs.values()):
                if isinstance(a, discord.Interaction):
                    if a.user.id in COMMAND_BANNED_USER_IDS:
                        return
                    break
            return await orig(self, *args, **kwargs)
        return wrapper

    for cls in (discord.ui.View, getattr(discord.ui, "Modal", None)):
        if cls is not None and hasattr(cls, "_scheduled_task"):
            cls._scheduled_task = _wrap(cls._scheduled_task)


_install_view_ban()


bot.tree.interaction_check = _slash_command_ban_check


@bot.tree.error
async def _on_app_command_error(interaction: discord.Interaction, error: Exception):
    """Never let a slash command die with 'The application did not respond'."""
    if isinstance(error, discord.app_commands.CheckFailure):
        return   # a permission check already answered (or banned users get silence)
    logger.exception("App command error: %s", error)
    msg = f"Command failed: `{type(error).__name__}: {error}`"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception:
        pass

active_reminders = {}  # user_id -> list of asyncio.Task
# Coins live in sqlite at /data/raiders.sqlite3 (hardcoded for Railway volumes).
# Mount a volume at /data so this file survives deploys. The bot never wipes balances.
import shutil
import io

_script_dir = os.path.dirname(os.path.abspath(__file__))
# Always use /data - create it if the volume/host allows.
DATABASE_PATH = (os.getenv("DATABASE_PATH") or "").strip() or "/data/raiders.sqlite3"
try:
    os.makedirs(os.path.dirname(DATABASE_PATH) or "/data", exist_ok=True)
except Exception:
    # /data not writable (no volume yet) - fall back next to the bot so it still runs
    DATABASE_PATH = os.path.join(_script_dir, "raiders.sqlite3")
    try:
        os.makedirs(os.path.dirname(DATABASE_PATH), exist_ok=True)
    except Exception:
        pass


db = sqlite3.connect(DATABASE_PATH, timeout=30, check_same_thread=False)
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA synchronous=FULL")
db.execute("PRAGMA foreign_keys=ON")
db.execute("PRAGMA busy_timeout=30000")
logger.info("Coin/strike database in use: %s", os.path.abspath(DATABASE_PATH))
db.execute("""CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL, reason TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)""")
db.execute("""CREATE TABLE IF NOT EXISTS settings (
    guild_id INTEGER PRIMARY KEY, antiraid INTEGER DEFAULT 1
)""")
db.execute("""CREATE TABLE IF NOT EXISTS blacklist (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL, reason TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, user_id)
)""")
db.execute("""CREATE TABLE IF NOT EXISTS sanctions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL, moderator_id INTEGER NOT NULL,
    sanction_type TEXT NOT NULL, reason TEXT NOT NULL,
    details TEXT DEFAULT '', source_warning_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)""")
# Bring older warning and blacklist records into the unified sanctions history.
db.execute("""INSERT INTO sanctions
    (guild_id, user_id, moderator_id, sanction_type, reason, source_warning_id, created_at)
    SELECT w.guild_id, w.user_id, w.moderator_id, 'Warn', COALESCE(w.reason, 'No reason provided'),
           w.id, w.created_at
    FROM warnings w
    WHERE NOT EXISTS (
        SELECT 1 FROM sanctions s
        WHERE s.guild_id=w.guild_id AND s.source_warning_id=w.id AND s.sanction_type='Warn'
    )""")
db.execute("""INSERT INTO sanctions
    (guild_id, user_id, moderator_id, sanction_type, reason, created_at)
    SELECT b.guild_id, b.user_id, b.moderator_id, 'Blacklist', COALESCE(b.reason, 'No reason provided'),
           b.created_at
    FROM blacklist b
    WHERE NOT EXISTS (
        SELECT 1 FROM sanctions s
        WHERE s.guild_id=b.guild_id AND s.user_id=b.user_id AND s.sanction_type='Blacklist'
    )""")
db.commit()
db.execute("""CREATE TABLE IF NOT EXISTS staff_strikes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    response_message_id INTEGER,
    audit_message_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)""")
for _col in ("response_message_id INTEGER", "audit_message_id INTEGER"):
    try:
        db.execute(f"ALTER TABLE staff_strikes ADD COLUMN {_col}")
    except sqlite3.OperationalError:
        pass
db.execute("""CREATE TABLE IF NOT EXISTS blacklisted_word_strikes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    matched_word TEXT NOT NULL,
    message_content TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)""")
db.execute("CREATE INDEX IF NOT EXISTS idx_word_strikes_lookup ON blacklisted_word_strikes(guild_id, user_id, created_at)")
db.commit()
db.execute("""CREATE TABLE IF NOT EXISTS galaxy_meta (
    guild_id INTEGER PRIMARY KEY,
    last_riddle_at REAL,
    leaderboard_message_id INTEGER
)""")
try:
    db.execute("ALTER TABLE galaxy_meta ADD COLUMN leaderboard_message_id INTEGER")
except sqlite3.OperationalError:
    pass  # column already exists on older DBs
try:
    db.execute("ALTER TABLE galaxy_meta ADD COLUMN staff_guidelines_message_id INTEGER")
except sqlite3.OperationalError:
    pass
db.commit()

db.commit()





db.commit()


recent_joins = {}
invite_cache = {}
# Most recently deleted messages, kept separately for each text channel.
# channel_id -> list of deleted message snapshots (newest last)
sniped_messages = {}
# channel_id -> list of edited message snapshots (newest last)
edited_messages = {}
cleared_message_ids = set()
MAX_SNIPE_CHANNELS = 200
MAX_SNIPE_HISTORY = 15  # how many deletions/edits to keep per channel for arrow navigation
# Active temp roles: (guild_id, user_id, role_id) -> asyncio.Task
temp_role_tasks = {}
# Active VC mute/deafen timers: (guild_id, user_id, "mute"|"deafen") -> asyncio.Task
temp_vc_tasks = {}

def record_sanction(guild_id, user_id, moderator_id, sanction_type, reason,
                    details="", source_warning_id=None):
    cursor = db.execute(
        """INSERT INTO sanctions
           (guild_id, user_id, moderator_id, sanction_type, reason, details, source_warning_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (guild_id, user_id, moderator_id, sanction_type, reason, details, source_warning_id),
    )
    db.commit()
    return cursor.lastrowid



def parse_duration_seconds(raw_value):
    """Parse flexible duration strings like '10', '10m', '1h', '7days', '2w', '30s' into seconds."""
    text = str(raw_value).strip().lower()
    if not text:
        raise ValueError("Empty duration")
    if text.isdigit():
        # Plain numbers default to minutes for timeout/mute
        return int(text) * 60
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([a-z]+)", text)
    if not match:
        raise ValueError(f"Invalid duration: {raw_value}")
    value = float(match.group(1))
    if not (value == value and abs(value) != float("inf")):
        raise ValueError(f"Invalid duration number: {raw_value}")
    unit = match.group(2)
    multipliers = {
        "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
        "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
        "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
        "d": 86400, "day": 86400, "days": 86400,
        "w": 604800, "wk": 604800, "wks": 604800, "week": 604800, "weeks": 604800,
        "mo": 2592000, "mon": 2592000, "month": 2592000, "months": 2592000,
        "y": 31536000, "yr": 31536000, "yrs": 31536000, "year": 31536000, "years": 31536000,
    }
    if unit not in multipliers:
        raise ValueError(f"Unknown duration unit: {unit}")
    return int(round(value * multipliers[unit]))


def format_duration_label(total_seconds):
    """Return a clean human-readable duration string."""
    total_seconds = int(total_seconds)
    if total_seconds >= 31536000 and total_seconds % 31536000 == 0:
        years = total_seconds // 31536000
        return f"{years} year" if years == 1 else f"{years} years"
    if total_seconds >= 2592000 and total_seconds % 2592000 == 0:
        months = total_seconds // 2592000
        return f"{months} month" if months == 1 else f"{months} months"
    if total_seconds % 86400 == 0:
        days = total_seconds // 86400
        return f"{days} day" if days == 1 else f"{days} days"
    if total_seconds % 3600 == 0:
        hours = total_seconds // 3600
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    if total_seconds % 60 == 0:
        mins = total_seconds // 60
        return f"{mins} minute" if mins == 1 else f"{mins} minutes"
    return f"{total_seconds} seconds"


def parse_vc_duration_arg(duration, reason="No reason provided"):
    """Parse optional VC timer from command args.

    Handles split forms like duration='10' reason='secs spam' -> 10 seconds.
    Returns (seconds_or_None, cleaned_reason).
    """
    if duration is None:
        return None, reason

    reason = reason or "No reason provided"
    candidates = [duration]
    reason_tokens = reason.split() if reason and reason != "No reason provided" else []
    # if they wrote "10 secs" the unit lands in reason - glue it back
    if reason_tokens:
        candidates.insert(0, f"{duration} {reason_tokens[0]}")

    seconds = None
    used_unit_from_reason = False
    for i, cand in enumerate(candidates):
        try:
            seconds = parse_duration_seconds(cand)
            used_unit_from_reason = i == 0 and reason_tokens and cand != duration
            break
        except ValueError:
            continue

    if seconds is None:
        # not a duration at all - treat duration text as part of the reason
        if reason == "No reason provided":
            return None, duration
        return None, f"{duration} {reason}"

    if used_unit_from_reason:
        rest = " ".join(reason_tokens[1:]).strip()
        reason = rest if rest else "No reason provided"

    return seconds, reason


# ---------------------------------------------------------------------------
# Riddle system: curated bank + procedural generator with >500,000,000 uniques.
# ---------------------------------------------------------------------------
# to one deterministic riddle so the same seed never produces two different
# puzzles, and the pool is far larger than a server will ever exhaust.


# Curated deck first; procedural fills forever after.


async def _fuzzy_member(guild, text):
    """Find a member by a partial name: exact -> starts with -> contains, over nickname, display
    name and username. Returns one Member, or None if nothing matches. Raises BadArgument when
    several people match equally well (so a mod action never lands on the wrong person)."""
    needle = re.sub(r"^[@]+", "", (text or "").strip()).casefold()
    if not needle or guild is None:
        return None

    def names(m):
        return [n.casefold() for n in (m.nick, m.display_name, m.global_name, m.name) if n]

    pool = [m for m in guild.members if not m.bot or True]
    if len(pool) < 2 or guild.member_count and len(pool) < guild.member_count * 0.5:
        try:  # cache looks incomplete: ask Discord for prefix matches too
            found = await guild.query_members(needle, limit=10, cache=True)
            pool = list({m.id: m for m in list(pool) + list(found)}.values())
        except Exception:
            pass
    for tier in (
        lambda ns: needle in ns,                              # exact
        lambda ns: any(n.startswith(needle) for n in ns),     # starts with
        lambda ns: any(needle in n for n in ns),              # contains
    ):
        hits = [m for m in pool if tier(names(m))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            shown = ", ".join(f"{m.display_name} (`{m.id}`)" for m in hits[:5])
            raise commands.BadArgument(f"Multiple members match '{text}': {shown}. Use a mention or ID.")
    return None


async def resolve_member_arg(ctx, raw_value):
    """Resolve a discord.Member from a mention, raw user ID, or display/username string."""
    if isinstance(raw_value, discord.Member):
        return raw_value
    converter = commands.MemberConverter()
    try:
        return await converter.convert(ctx, str(raw_value))
    except commands.BadArgument:
        cleaned = re.sub(r"^[<@!]+|[>]+$", "", str(raw_value).strip())
        if cleaned.isdigit():
            uid = int(cleaned)
            member = ctx.guild.get_member(uid) if ctx.guild else None
            if member is not None:
                return member
            if ctx.guild:
                try:
                    return await ctx.guild.fetch_member(uid)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    pass
        elif ctx.guild is not None:
            guess = await _fuzzy_member(ctx.guild, str(raw_value))
            if guess is not None:
                return guess
        raise commands.BadArgument(f"Member '{raw_value}' not found.")


async def resolve_user_arg(ctx, raw_value):
    """Resolve a discord.User (or Member) from a mention, raw user ID, or username."""
    if isinstance(raw_value, (discord.Member, discord.User)):
        return raw_value
    converter = commands.UserConverter()
    try:
        return await converter.convert(ctx, str(raw_value))
    except commands.BadArgument:
        cleaned = re.sub(r"^[<@!]+|[>]+$", "", str(raw_value).strip())
        if cleaned.isdigit():
            uid = int(cleaned)
            member = ctx.guild.get_member(uid) if ctx.guild else None
            if member is not None:
                return member
            user = bot.get_user(uid)
            if user is not None:
                return user
            try:
                return await bot.fetch_user(uid)
            except (discord.NotFound, discord.HTTPException):
                pass
        elif ctx.guild is not None:
            guess = await _fuzzy_member(ctx.guild, str(raw_value))
            if guess is not None:
                return guess
        raise commands.BadArgument(f"User '{raw_value}' not found.")


class FlexibleMember(commands.Converter):
    async def convert(self, ctx, argument):
        return await resolve_member_arg(ctx, argument)


class FlexibleUser(commands.Converter):
    async def convert(self, ctx, argument):
        return await resolve_user_arg(ctx, argument)


def member_role_ids(member):
    return {role.id for role in getattr(member, "roles", [])}


def has_any_role(member, role_ids):
    return bool(member_role_ids(member) & role_ids)


def has_perm1(member):
    return (member.id in SPECIAL_USERS or member.guild_permissions.administrator
            or member.id == member.guild.owner_id or has_staff_rank(member, 1))


def has_ban(member):
    # Special users bypass command permission levels; Discord hierarchy and bot
    # permissions still apply to the actual ban operation.
    return (member.id in SPECIAL_USERS or member.guild_permissions.administrator
            or member.id == member.guild.owner_id or has_staff_rank(member, 4)
            or member.id in BAN_USER_ALLOWLIST)


def has_admin_actions(member):
    return (member.id in SPECIAL_USERS or member.guild_permissions.administrator
            or member.id == member.guild.owner_id or has_staff_rank(member, 3)
            or member.id in KICK_USER_ALLOWLIST)


def has_owner_actions(member):
    return (member.id in SPECIAL_USERS or member.guild_permissions.administrator
            or member.id == member.guild.owner_id or has_any_role(member, BLACKLIST_ROLE_IDS)
            or member.id in BLACKLIST_USER_ALLOWLIST)


def require_perm1():
    async def predicate(ctx):
        return has_perm1(ctx.author)
    return commands.check(predicate)


def antiraid_enabled(guild_id):
    row = db.execute("SELECT antiraid FROM settings WHERE guild_id=?", (guild_id,)).fetchone()
    return True if row is None else bool(row[0])


def set_antiraid(guild_id, enabled):
    db.execute(
        "INSERT INTO settings(guild_id, antiraid) VALUES(?, ?) "
        "ON CONFLICT(guild_id) DO UPDATE SET antiraid=excluded.antiraid",
        (guild_id, int(enabled)),
    )
    db.commit()


def configured_guild_channel_id(guild, mapping, fallback_id):
    # A configured channel must belong to this guild; never post into another server.
    return mapping.get(guild.id, fallback_id)


async def fetch_guild_text_channel(guild, channel_id):
    if not channel_id:
        return None
    channel = guild.get_channel(channel_id)
    if channel is not None:
        return channel
    try:
        channel = await guild.fetch_channel(channel_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None
    return channel if getattr(channel, "guild", None) and channel.guild.id == guild.id else None


async def send_mod_log(guild, text):
    """Send a staff/audit log to the configured logging channel.

    Failures are written to the host console so a missing channel or permission
    is diagnosable instead of silently hiding the problem.
    """
    if guild is None:
        return False
    channel_id = configured_guild_channel_id(
        guild, MOD_LOG_CHANNEL_IDS, DEFAULT_MOD_LOG_CHANNEL_ID
    )
    channel = await fetch_guild_text_channel(guild, channel_id)
    if channel is None or not hasattr(channel, "send"):
        logger.warning("Logging channel %s was not found, is not messageable, or is not in guild %s (%s)",
                       channel_id, guild.name, guild.id)
        return False
    try:
        if isinstance(text, discord.Embed):
            emb = text
            if emb.color is None or emb.color.value == 0:
                emb.color = GALAXY_COLOR
            if not emb.footer or not emb.footer.text:
                emb.set_footer(text="RNG  ·  STAFF LOG")
            if emb.timestamp is None:
                emb.timestamp = discord.utils.utcnow()
            await channel.send(embed=emb, allowed_mentions=discord.AllowedMentions.none())
        else:
            emb = build_rng_embed(
                text,
                title="RNG  /  STAFF LOG",
                color=GALAXY_COLOR,
                footer="RNG  ·  STAFF LOG",
            )
            await channel.send(embed=emb, allowed_mentions=discord.AllowedMentions.none())
        return True
    except discord.Forbidden:
        logger.error("Missing permission to send logs in #%s (%s), guild %s",
                     getattr(channel, "name", "unknown"), channel_id, guild.id)
    except discord.HTTPException as exc:
        logger.exception("Discord rejected a log message in channel %s: %s", channel_id, exc)
    return False


async def dm_mod_action(target, *, action, moderator, reason=None, guild=None,
                        case_id=None, duration=None, color=None, note=None):
    """DM a user about a moderation action taken against them.

    Shows what was issued, who issued it and the reason. Never raises: returns
    the sent message on success, or None if their DMs are closed / they cannot be
    reached. Callers can delete the returned message if the action then fails.
    """
    try:
        user = target
        if not hasattr(user, "send"):  # discord.Object / raw id
            user = await bot.fetch_user(target.id)
        server_name = getattr(guild, "name", None) or "the server"
        embed = discord.Embed(
            title=f"{action}",
            description=f"A moderation action was taken against you in **{discord.utils.escape_markdown(server_name)}**.",
            color=color or WARN_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Action", value=f"**{action}**", inline=True)
        if duration:
            embed.add_field(name="Duration", value=f"**{duration}**", inline=True)
        if case_id is not None:
            embed.add_field(name="Case", value=f"`#{case_id}`", inline=True)
        mod_name = getattr(moderator, "display_name", None) or str(moderator)
        mod_id = getattr(moderator, "id", None)
        embed.add_field(
            name="Issued by",
            value=f"{discord.utils.escape_markdown(mod_name)}" + (f" (`{mod_id}`)" if mod_id else ""),
            inline=True,
        )
        safe_reason = discord.utils.escape_markdown(
            discord.utils.escape_mentions(str(reason or "No reason provided"))
        )
        embed.add_field(name="Reason", value=safe_reason[:1024], inline=False)
        if note:
            embed.add_field(name="Note", value=str(note)[:1024], inline=False)
        embed.set_footer(text="RNG  ·  MODERATION")
        return await user.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException, discord.NotFound):
        return None
    except Exception:
        logger.exception("Unexpected error while DMing moderation notice")
        return None


def dm_status_field(dm_msg):
    """Extra-field tuple for the staff panel showing whether the DM went out."""
    return ("User notified", "✅ DM sent" if dm_msg else "⚠️ Couldn't DM (DMs closed)", True)


async def _undo_dm(dm_msg):
    """Remove a pre-sent DM when the action it announced ended up failing."""
    if dm_msg:
        try:
            await dm_msg.delete()
        except (discord.HTTPException, discord.Forbidden):
            pass


async def send_strike_log(guild, text):
    """Send staff-strike audit entries to the configured strike-log channel."""
    if guild is None:
        return None
    channel_id = STRIKE_LOG_CHANNEL_ID
    channel = await fetch_guild_text_channel(guild, channel_id)
    if channel is None or not hasattr(channel, "send"):
        logger.warning("Strike logging channel %s is unavailable in guild %s (%s)", channel_id, guild.name, guild.id)
        return None
    try:
        if isinstance(text, discord.Embed):
            emb = text
            if emb.color is None or emb.color.value == 0:
                emb.color = GALAXY_COLOR
            if not emb.footer or not emb.footer.text:
                emb.set_footer(text="RNG  ·  STAFF AUDIT")
            if emb.timestamp is None:
                emb.timestamp = discord.utils.utcnow()
            return await channel.send(embed=emb, allowed_mentions=discord.AllowedMentions.none())
        emb = build_rng_embed(
            text,
            title="RNG  /  STAFF AUDIT",
            color=GALAXY_COLOR,
            footer="RNG  ·  STAFF AUDIT",
        )
        return await channel.send(embed=emb, allowed_mentions=discord.AllowedMentions.none())
    except discord.Forbidden:
        logger.error("Missing permission to send strike logs in channel %s", channel_id)
    except discord.HTTPException as exc:
        logger.exception("Discord rejected strike log in channel %s: %s", channel_id, exc)
    return None


@bot.before_invoke
async def log_command_usage(ctx):
    """Send command receipts to the configured staff log channel only."""
    if not ctx.guild:
        return

    command_text = discord.utils.escape_markdown((ctx.message.content or "")[:900])
    panel = discord.Embed(
        title="RNG  /  COMMAND",
        description=(
            f"**{discord.utils.escape_markdown(ctx.command.qualified_name if ctx.command else 'command')}** "
            "was run.\n\n"
            f"```{command_text[:900]}```"
        ),
        color=GALAXY_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    panel.add_field(name="Used by", value=f"{ctx.author.mention}  ·  `{ctx.author.id}`", inline=True)
    panel.add_field(name="Channel", value=f"{ctx.channel.mention}", inline=True)
    if ctx.message.reference and ctx.message.reference.message_id:
        panel.add_field(name="Reply target", value=f"`{ctx.message.reference.message_id}`", inline=True)
    panel.set_footer(text="RNG  ·  COMMAND RECORD")

    # Dispatch command receipt asynchronously so commands respond instantaneously.
    asyncio.create_task(send_mod_log(ctx.guild, panel))


async def refresh_invites(guild):
    try:
        invite_cache[guild.id] = {inv.code: inv.uses for inv in await guild.invites()}
    except (discord.Forbidden, discord.HTTPException):
        invite_cache[guild.id] = {}


async def get_inviter_text(guild):
    try:
        before = invite_cache.get(guild.id, {})
        current = await guild.invites()
        used = next((inv for inv in current if (inv.uses or 0) > before.get(inv.code, 0)), None)
        invite_cache[guild.id] = {inv.code: inv.uses for inv in current}
        if used and used.inviter:
            return f"Invited by {used.inviter.mention} using `{used.code}`."
        return "Invite could not be determined."
    except (discord.Forbidden, discord.HTTPException):
        return "Invite could not be determined (the bot may need Manage Server to inspect invites)."


# #############################################################################
#  CONSOLE COMMANDS (type these in the Wispbyte console)
#    say <channel_id> <message>   -> bot posts <message> in that channel
#    <channel_id> +<command>      -> runs a bot command (e.g. 123 +snipe) there
#  The message is sent as plain text from the bot only; nothing says who sent it.
#  Type \n inside the message for a new line.
# #############################################################################
async def _console_run_command(raw_channel_id, command_text):
    """<channel_id> +<command>  e.g.  123456789 +snipe
    Runs a normal bot command as if a bot-owner (special user) typed it in that
    channel. The output goes to that channel. The '+' prefix is optional."""
    import copy
    raw_id = raw_channel_id.strip("<#>")
    if not raw_id.isdigit():
        print("Channel ID must be a number. Usage: <channel_id> +<command>", flush=True)
        return
    channel = bot.get_channel(int(raw_id))
    if channel is None or getattr(channel, "guild", None) is None:
        print(f"Can't find server channel {raw_id}.", flush=True)
        return
    guild = channel.guild

    # Pick who the command runs as: first special user in this server, else the owner.
    actor = None
    for uid in sorted(SPECIAL_USERS):
        if uid in COMMAND_BANNED_USER_IDS:
            continue
        actor = guild.get_member(uid)
        if actor is not None:
            break
    if actor is None:
        actor = guild.get_member(guild.owner_id)
    if actor is None:
        print("Couldn't find a bot-owner member in that server to run it as.", flush=True)
        return

    text = command_text.strip()
    if not text.startswith(PREFIX):
        text = PREFIX + text

    # Borrow the channel's newest message as a template, then swap in our text/author.
    template = None
    try:
        async for m in channel.history(limit=1):
            template = m
    except (discord.Forbidden, discord.HTTPException):
        pass
    if template is None:
        print("The channel needs at least one message in it so I can run a command there.", flush=True)
        return
    fake = copy.copy(template)
    fake.content = text
    fake.author = actor
    # Don't inherit the template message's reply, files or pings.
    fake.reference = None
    fake.attachments = []
    mentioned = [guild.get_member(int(i)) for i in re.findall(r"<@!?(\d+)>", text)]
    fake.mentions = [m for m in mentioned if m is not None]
    fake.role_mentions = []
    try:
        ctx = await bot.get_context(fake)
        if ctx.command is None:
            print(f"No such command: {text}", flush=True)
            return
        await bot.invoke(ctx)
        print(f"Ran {text} in #{getattr(channel, 'name', raw_id)}.", flush=True)
    except Exception as exc:
        logger.exception("Console command failed")
        print(f"Command failed: {exc}", flush=True)


async def _console_command_loop():
    import sys
    import threading
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    # Daemon thread: it must never keep the process alive, otherwise the host
    # can't stop/restart the bot (a blocked non-daemon reader hangs shutdown).
    def _reader():
        try:
            while True:
                text = sys.stdin.readline()
                loop.call_soon_threadsafe(queue.put_nowait, text)
                if text == "":
                    return
        except Exception:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, "")
            except Exception:
                pass

    threading.Thread(target=_reader, daemon=True, name="console-input").start()

    while True:
        line = await queue.get()
        if line == "":          # stdin closed (no console attached)
            return
        line = line.strip()
        if not line:
            continue
        # Some hosts stop a server by typing into the console instead of signalling.
        if line.lower() in ("stop", "^c", "\x03"):
            _exit_now()
        parts = line.split(None, 2)
        first = line.split(None, 1)
        if len(first) == 2 and first[0].strip("<#>").isdigit() and first[1].startswith(PREFIX):
            await _console_run_command(first[0], first[1])
            continue
        if parts[0].lower() not in ("say", "send") or len(parts) < 3:
            print("Usage: say <channel_id> <message>   |   <channel_id> +<command>", flush=True)
            continue
        raw_id = parts[1].strip("<#>")
        if not raw_id.isdigit():
            print("Channel ID must be a number. Usage: say <channel_id> <message>", flush=True)
            continue
        text = parts[2].replace("\\n", "\n")
        channel = bot.get_channel(int(raw_id))
        if channel is None:
            try:
                channel = await bot.fetch_channel(int(raw_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = None
        if channel is None or not hasattr(channel, "send"):
            print(f"Can't find or access channel {raw_id}.", flush=True)
            continue
        try:
            await channel.send(
                text[:2000],
                allowed_mentions=discord.AllowedMentions(users=True, roles=True, everyone=False),
            )
            print(f"Sent to #{getattr(channel, 'name', raw_id)}.", flush=True)
        except (discord.Forbidden, discord.HTTPException) as exc:
            print(f"Couldn't send: {exc}", flush=True)


@bot.event
async def on_ready():
    if not getattr(bot, "_console_loop_started", False):
        bot._console_loop_started = True
        asyncio.create_task(_console_command_loop())
    # Staff strikes expire automatically 15 days after they were issued.
    db.execute(
        f"DELETE FROM staff_strikes WHERE datetime(created_at) <= datetime('now', '-{STAFF_STRIKE_EXPIRE_DAYS} days')"
    )
    db.commit()
    try:
        await bot.change_presence(
            activity=discord.Game(name=BOT_STATUS_TEXT),   # shows as: Playing <BOT_STATUS_TEXT>
            status=discord.Status.online,
        )
    except Exception:
        logger.exception("Could not set bot presence")
    logger.info("Logged in as %s (ID %s) | Prefix: %s | Guilds: %s",
                bot.user, getattr(bot.user, "id", "unknown"), PREFIX, len(bot.guilds))
    # Guild slash sync is instant. Global sync can lag up to ~1 hour and leave
    # old handlers ("application did not respond"). Sync every guild on startup.
    try:
        total = 0
        for g in list(bot.guilds):
            try:
                synced = await bot.tree.sync(guild=g)
                total += len(synced)
                logger.info("Synced %s slash commands to guild %s (%s)", len(synced), g.id, g.name)
            except Exception:
                logger.exception("Guild slash sync failed for %s", getattr(g, "id", "?"))
        # Also push a global copy (propagates slowly; guild sync is what matters)
        try:
            global_synced = await bot.tree.sync()
            logger.info("Global slash sync: %s commands", len(global_synced))
        except Exception:
            logger.exception("Global slash sync failed")
        bot._slash_commands_synced = True
        logger.info("Slash sync done (guild command copies: %s)", total)
    except Exception:
        logger.exception("Could not sync application (slash) commands")
    if not intents.message_content:
        logger.error("Message Content Intent is disabled in code; prefix commands cannot work.")
    logger.info("Prefix commands require Message Content Intent enabled in the Discord Developer Portal.")
    logger.info("Startup diagnostics: discord.py=%s | database=%s | prefix=%r",
                getattr(discord, "__version__", "unknown"), DATABASE_PATH, PREFIX)
    try:
        tts_log_startup_diagnostics()
    except Exception:
        logger.exception("Voice startup diagnostics failed")
    for guild in bot.guilds:
        await refresh_invites(guild)
        # keep strike roles honest after expiry cleanup
        try:
            user_ids = set()
            for row in db.execute(
                "SELECT DISTINCT user_id FROM staff_strikes WHERE guild_id=?",
                (guild.id,),
            ).fetchall():
                user_ids.add(int(row[0]))
            for role_id in STAFF_STRIKE_LEVEL_ROLE_IDS:
                role = guild.get_role(role_id)
                if role is None:
                    continue
                for m in role.members:
                    user_ids.add(m.id)
            for uid in user_ids:
                await sync_staff_strike_roles(guild, uid)
        except Exception:
            logger.exception("Strike role sync on ready failed for guild %s", guild.id)
        log_channel_id = configured_guild_channel_id(
            guild, MOD_LOG_CHANNEL_IDS, DEFAULT_MOD_LOG_CHANNEL_ID
        )
        log_channel = await fetch_guild_text_channel(guild, log_channel_id)
        if log_channel is None:
            logger.error("Logging channel %s is unavailable in guild %s (%s)",
                          log_channel_id, guild.name, guild.id)
        else:
            perms = log_channel.permissions_for(guild.me)
            if not (perms.view_channel and perms.send_messages):
                logger.error("Bot cannot view/send messages in logging channel %s (%s)",
                             getattr(log_channel, "name", "unknown"), log_channel_id)
            else:
                logger.info("Logging channel ready: #%s (%s) in %s",
                            getattr(log_channel, "name", "unknown"), log_channel_id, guild.name)
    # Staff guidelines panel: post once, then edit in place on later startups.
    if not getattr(bot, "_staff_guidelines_synced", False):
        bot._staff_guidelines_synced = True
        for guild in bot.guilds:
            try:
                await ensure_staff_guidelines_panel(guild)
            except Exception:
                logger.exception("Staff guidelines auto-post failed for guild %s", guild.id)
    if not getattr(bot, "tempban_task", None) or bot.tempban_task.done():
        bot.tempban_task = asyncio.create_task(tempban_scheduler())
    # Partnership + Our Ad panels: post once, then edit in place when the text changes.
    if not getattr(bot, "_partnership_panel_synced", False):
        bot._partnership_panel_synced = True
        try:
            await sync_partnership_panel()
        except Exception:
            logger.exception("Partnership panel auto-post failed")
    if not getattr(bot, "_our_ad_panel_synced", False):
        bot._our_ad_panel_synced = True
        try:
            await sync_our_ad_panel()
        except Exception:
            logger.exception("Our-ad panel auto-post failed")
    # Admin Abuse schedule panel: post once, then only edit in place (never re-ping).
    if not getattr(bot, "_admin_abuse_panel_synced", False):
        bot._admin_abuse_panel_synced = True
        try:
            await sync_admin_abuse_panel()
        except Exception:
            logger.exception("Admin-abuse panel auto-post failed")
    # Server rules panel: post once, then only edit in place (never re-ping).
    if not getattr(bot, "_rules_panel_synced", False):
        bot._rules_panel_synced = True
        try:
            await sync_rules_panel()
        except Exception:
            logger.exception("Rules panel auto-post failed")


@bot.event
async def on_guild_join(guild):
    await refresh_invites(guild)


@bot.event
async def on_invite_create(invite):
    await refresh_invites(invite.guild)


@bot.event
async def on_invite_delete(invite):
    await refresh_invites(invite.guild)


async def enforce_blacklist_ban(guild, user, *, event_label="blacklisted user"):
    """Reapply a blacklist ban while its database entry remains active."""
    row = db.execute(
        "SELECT reason FROM blacklist WHERE guild_id=? AND user_id=?",
        (guild.id, user.id),
    ).fetchone()
    if not row:
        return False
    reason = row[0] or "Blacklisted"
    try:
        await guild.ban(discord.Object(id=user.id), reason=f"Persistent blacklist: {reason}")
    except discord.Forbidden:
        logger.error("Missing Ban Members/role hierarchy to re-ban blacklisted user %s", user.id)
        await send_mod_log(guild, f"⚠️ **Blacklist enforcement failed**\nUser ID: `{user.id}`\nThe bot lacks permission or role hierarchy to ban them again.\nReason: {reason}")
        return False
    except discord.HTTPException:
        logger.exception("Failed to re-ban blacklisted user %s", user.id)
        return False
    try:
        await send_mod_log(guild, f"⛔ **Persistent blacklist enforced**\nUser: {user} (`{user.id}`)\nTrigger: {event_label}\nReason: {reason}")
    except Exception:
        logger.exception("Could not send blacklist enforcement log")
    return True


async def _delete_after_delay(msg, delay, member_id=None):
    """Delete a message after `delay` seconds (runs in the background)."""
    try:
        await asyncio.sleep(delay)
        await msg.delete()
    except discord.NotFound:
        pass  # already gone
    except (discord.Forbidden, discord.HTTPException):
        logger.warning("Could not delete join ping %s for member %s", msg.id, member_id)


async def ghost_ping_new_member(member):
    """Mention a new member in key channels so they get notified, then delete
    each ping after JOIN_GHOST_PING_DELETE_DELAY seconds (not instantly).

    Deletes run in the background so the welcome DM isn't held up.
    Returns a list of (channel, label) that were successfully pinged.
    """
    guild = member.guild
    pinged = []
    for channel_id, label in JOIN_GHOST_PING_CHANNELS:
        channel = await fetch_guild_text_channel(guild, channel_id)
        if channel is None or not hasattr(channel, "send"):
            continue
        try:
            msg = await channel.send(
                member.mention,
                allowed_mentions=discord.AllowedMentions(users=[member]),
            )
        except (discord.Forbidden, discord.HTTPException):
            logger.warning(
                "Could not send join ping in channel %s for member %s",
                channel_id, member.id,
            )
            continue
        pinged.append((channel, label))
        asyncio.create_task(_delete_after_delay(msg, JOIN_GHOST_PING_DELETE_DELAY, member.id))
    return pinged


async def dm_join_channel_guide(member, pinged_channels):
    """DM the new member a polished guide of channels they were notified in."""
    guild = member.guild
    server_name = discord.utils.escape_markdown(guild.name)

    if pinged_channels:
        # channel.mention is clickable in DMs for mutual servers
        channel_block = "\n".join(f"› {channel.mention}" for channel, _label in pinged_channels)
        body = (
            f"Welcome to **{server_name}**.\n\n"
            f"I pinged you in a few important places so you can find them fast:\n\n"
            f"{channel_block}\n\n"
            f"Tap a channel above to jump in - or open them from the server list anytime."
        )
        title = "You were pinged in these channels"
    else:
        body = f"Welcome to **{server_name}**. Glad to have you here."
        title = f"Welcome to {server_name}"

    embed = discord.Embed(
        title=title,
        description=body,
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(
        name=server_name,
        icon_url=guild.icon.url if guild.icon else (bot.user.display_avatar.url if bot.user else None),
    )
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.add_field(
        name="Quick tips",
        value=(
            f"• Read the rules & pick roles if needed\n"
            f"• Say hi in chat when you're ready\n"
            f"• Prefix is `{PREFIX}` - try `{PREFIX}help`"
        ),
        inline=False,
    )
    embed.set_footer(text=f"Glad you're here  ·  {server_name}")
    try:
        await member.send(embed=embed)
        logger.info("Sent join DM to %s (%s)", member, member.id)
    except discord.Forbidden:
        logger.warning("Could not DM join guide to %s - their DMs are closed or they blocked the bot", member.id)
    except discord.HTTPException:
        logger.exception("Discord error while DMing join guide to %s", member.id)



async def send_welcome_panel(member, inviter_text=None):
    """Premium welcome panel for new members — posted to WELCOME_CHANNEL_ID."""
    guild = member.guild
    channel = await fetch_guild_text_channel(guild, WELCOME_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        logger.warning("Welcome channel %s unavailable in guild %s", WELCOME_CHANNEL_ID, guild.id)
        return None

    created = member.created_at
    account_age = discord.utils.format_dt(created, style="R") if created else "Unknown"
    joined_rel = discord.utils.format_dt(discord.utils.utcnow(), style="R")
    joined_full = discord.utils.format_dt(discord.utils.utcnow(), style="f")

    try:
        count = guild.member_count or len(guild.members)
    except Exception:
        count = len(guild.members)

    server_name = discord.utils.escape_markdown(guild.name)
    display = discord.utils.escape_markdown(member.display_name)
    avatar = member.display_avatar.url if getattr(member, "display_avatar", None) else None
    server_icon = guild.icon.url if guild.icon else None

    brought = None
    if inviter_text and "could not be determined" not in inviter_text.lower():
        brought = inviter_text

    # Structured, branded layout — short lines, clear hierarchy, no filler walls.
    description = (
        f"Hey {member.mention} — you just landed in **{server_name}**.\n"
        f"You're member **#{count:,}**. Welcome in.\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"**What to do next**\n"
        f"› Read the rules so you know the vibe\n"
        f"› Grab roles if you need them\n"
        f"› Say hi in chat when you're ready\n\n"
        f"**While you're here**\n"
        f"› 🎁 Giveaways drop often\n"
        f"› ⚡ Admin Abuse events run on schedule\n"
        f"› 🎲 Roll, flex rares, and hang out\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"-# Bot prefix is `{PREFIX}`  ·  `{PREFIX}help` if you need it"
    )

    embed = discord.Embed(
        title="⛄  Welcome to Random RNG Game",
        description=description,
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )

    # Author line = the person who joined (name + avatar)
    embed.set_author(
        name=f"{display} joined the server",
        icon_url=avatar,
    )
    if avatar:
        embed.set_thumbnail(url=avatar)

    # Banner image when the server has one (strawberry elephant banner).
    banner = getattr(guild, "banner", None)
    if banner is not None:
        try:
            embed.set_image(url=banner.url)
        except Exception:
            pass

    embed.add_field(name="📅  Account", value=account_age, inline=True)
    embed.add_field(name="🚪  Joined", value=joined_rel, inline=True)
    embed.add_field(name="#️⃣  Member", value=f"**#{count:,}**", inline=True)

    if brought:
        embed.add_field(name="📨  Invited by", value=brought, inline=False)

    embed.set_footer(
        text=f"Random RNG Game  ·  {joined_full}",
        icon_url=server_icon,
    )

    try:
        msg = await channel.send(
            content=member.mention,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=[member], roles=False, everyone=False),
        )
        logger.info("Welcome panel sent for %s (%s) in channel %s", member, member.id, channel.id)
        return msg
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not send welcome panel for %s", member.id)
        return None


@bot.event
async def on_member_join(member):
    guild = member.guild

    # A database blacklist remains active until +unbl removes the record.
    if await enforce_blacklist_ban(guild, member, event_label="member rejoined"):
        return

    # Ghost-ping key channels so the member is notified, without leaving messages,
    # then DM them a clean guide of where they were pinged.
    pinged = []
    try:
        pinged = await ghost_ping_new_member(member)
    except Exception:
        logger.exception("Join ping failed for member %s", member.id)
    # DM is always attempted, even if a ping failed.
    try:
        await dm_join_channel_guide(member, pinged)
    except Exception:
        logger.exception("Welcome DM failed for member %s", member.id)

    inviter_text = await get_inviter_text(guild)

    # Public welcome panel in the dedicated welcome channel.
    try:
        await send_welcome_panel(member, inviter_text=inviter_text)
    except Exception:
        logger.exception("Welcome panel failed for member %s", member.id)

    # Invite tracking log (staff/joins channel).
    invite_channel_id = configured_guild_channel_id(
        guild, INVITES_CHANNEL_IDS, DEFAULT_INVITES_CHANNEL_ID
    )
    channel = await fetch_guild_text_channel(guild, invite_channel_id)
    if channel:
        try:
            await send_panel(
                channel,
                f"📨 **Member joined:** {member.mention} (`{member.id}`). {inviter_text}",
                title="RNG  /  JOINS",
            )
        except (discord.Forbidden, discord.HTTPException):
            pass
    await send_mod_log(guild, f"📥 **Member joined**\nMember: {member} (`{member.id}`)\nAccount created: {discord.utils.format_dt(member.created_at, style='R')}\n{inviter_text}")

    now = time.monotonic()
    joins = recent_joins.setdefault(guild.id, deque())
    joins.append((now, member.id))
    while joins and now - joins[0][0] > JOIN_WINDOW_SECONDS:
        joins.popleft()

    if antiraid_enabled(guild.id) and len(joins) >= JOIN_BURST_LIMIT:
        alert = f"⚠️ **Possible join raid:** {len(joins)} members joined within {JOIN_WINDOW_SECONDS} seconds. Staff should review recent joins."
        if channel:
            try:
                await send_panel(channel, alert, title="RNG  /  ANTIRAID", color=WARN_COLOR)
            except (discord.Forbidden, discord.HTTPException):
                pass
        await send_mod_log(guild, alert)


@bot.event
async def on_member_ban(guild, user):
    """Log bans that happen outside the bot (Discord UI, other bots, etc.)."""
    # Bot-issued bans are already logged by the command; this catches the rest.
    try:
        entry = None
        async for e in guild.audit_logs(limit=6, action=discord.AuditLogAction.ban):
            if e.target and e.target.id == user.id:
                entry = e
                break
        if entry and bot.user and entry.user and entry.user.id == bot.user.id:
            return  # already logged by +ban / +softban / +bl
        who = f"{entry.user} (`{entry.user.id}`)" if entry and entry.user else "Unknown"
        why = entry.reason if entry and entry.reason else "No reason in audit log"
        await send_mod_log(
            guild,
            f"🔨 **Ban recorded (external)**\nUser: {user} (`{user.id}`)\n"
            f"Moderator: {who}\nReason: {why}",
        )
    except (discord.Forbidden, discord.HTTPException):
        await send_mod_log(
            guild,
            f"🔨 **Ban recorded**\nUser: {user} (`{user.id}`)\n"
            "(Could not read audit log - missing View Audit Log permission.)",
        )


@bot.event
async def on_member_unban(guild, user):
    # If a staff member manually removes the ban, immediately reapply it while the
    # blacklist entry is active. +unbl deletes that entry first, so it is exempt.
    await enforce_blacklist_ban(guild, user, event_label="manual unban detected")


@bot.event
async def on_member_remove(member):
    await send_mod_log(member.guild, f"📤 **Member left**\nMember: {member} (`{member.id}`)")


@bot.event
async def on_guild_channel_create(channel):
    await send_mod_log(channel.guild, f"➕ **Channel created**\nChannel: {channel.name} (`{channel.id}`)\nType: {type(channel).__name__}")


@bot.event
async def on_guild_channel_delete(channel):
    await send_mod_log(channel.guild, f"➖ **Channel deleted**\nChannel: {channel.name} (`{channel.id}`)\nType: {type(channel).__name__}")


@bot.event
async def on_guild_channel_update(before, after):
    changes = []
    if before.name != after.name:
        changes.append(f"Name: `{before.name}` → `{after.name}`")
    if getattr(before, "category_id", None) != getattr(after, "category_id", None):
        changes.append("Category changed")
    if getattr(before, "overwrites", None) != getattr(after, "overwrites", None):
        changes.append("Permission overwrites changed")
    if changes:
        await send_mod_log(after.guild, f"✏️ **Channel updated**\nChannel: {after.mention} (`{after.id}`)\n" + "\n".join(changes))


@bot.event
async def on_guild_role_create(role):
    await send_mod_log(role.guild, f"🎭 **Role created**\nRole: {role.name} (`{role.id}`)")


@bot.event
async def on_guild_role_delete(role):
    await send_mod_log(role.guild, f"🗑️ **Role deleted**\nRole: {role.name} (`{role.id}`)")


@bot.event
async def on_guild_role_update(before, after):
    changes = []
    if before.name != after.name:
        changes.append(f"Name: `{before.name}` → `{after.name}`")
    if before.permissions != after.permissions:
        changes.append("Permissions changed")
    if before.position != after.position:
        changes.append(f"Position: `{before.position}` → `{after.position}`")
    if before.color != after.color:
        changes.append("Color changed")
    if changes:
        await send_mod_log(after.guild, f"🎭 **Role updated**\nRole: {after.name} (`{after.id}`)\n" + "\n".join(changes))


@bot.event
async def on_member_update(before, after):
    # Log timeout changes made directly in Discord as well as through bot commands.
    if before.timed_out_until != after.timed_out_until:
        if after.timed_out_until:
            detail = f"Timeout applied/changed for {after.mention} until {after.timed_out_until}."
        else:
            detail = f"Timeout removed from {after.mention}."
        await send_mod_log(after.guild, f"📝 **Discord audit update:** {detail}")
    before_roles = {role.id for role in before.roles}
    after_roles = {role.id for role in after.roles}
    added = [role for role in after.roles if role.id not in before_roles and role.name != "@everyone"]
    removed = [role for role in before.roles if role.id not in after_roles and role.name != "@everyone"]
    if added or removed:
        detail = []
        if added:
            detail.append("Added: " + ", ".join(f"`{r.name}`" for r in added))
        if removed:
            detail.append("Removed: " + ", ".join(f"`{r.name}`" for r in removed))
        await send_mod_log(after.guild, f"🎭 **Member roles changed**\nMember: {after} (`{after.id}`)\n" + "\n".join(detail))


def contains_blocked_phrase(content, phrase):
    """Match a complete word/phrase, not an accidental substring."""
    pattern = r"(?<!\w)" + re.escape(phrase).replace(r"\ ", r"\s+") + r"(?!\w)"
    return re.search(pattern, content, flags=re.IGNORECASE) is not None


def _prune_channel_map(store):
    """Keep only the most recently touched channels when the map grows too large."""
    if len(store) <= MAX_SNIPE_CHANNELS:
        return
    overflow = len(store) - MAX_SNIPE_CHANNELS
    for key in list(store.keys())[:overflow]:
        store.pop(key, None)


def remember_deleted_message(message):
    """Remember deleted human messages for +snipe (keeps a short history per channel)."""
    if not message.guild or message.author.bot:
        return
    # Humanize mentions at save time so +snipe shows @names, not raw <@ids>.
    # Helpers are defined later in the file but exist by the time this runs at runtime.
    raw = message.content or ""
    try:
        content = _humanize_message_content(raw, message=message, guild=message.guild)
        mentioned = _mentioned_user_labels(message)
    except Exception:
        content = raw
        mentioned = [
            f"{u.display_name} ({u.name})" if getattr(u, "display_name", None) != u.name else u.name
            for u in message.mentions
        ]
    entry = {
        "content": content,
        "author_name": str(message.author),
        "author_id": message.author.id,
        "avatar_url": message.author.display_avatar.url,
        "created_at": message.created_at,
        "deleted_at": discord.utils.utcnow(),
        "attachments": [attachment.url for attachment in message.attachments[:4]],
        "channel_id": message.channel.id,
        "message_id": message.id,
        "mentioned_users": mentioned,
    }
    history = sniped_messages.setdefault(message.channel.id, [])
    # Avoid duplicate ids if Discord fires delete more than once
    history[:] = [e for e in history if e.get("message_id") != message.id]
    history.append(entry)
    if len(history) > MAX_SNIPE_HISTORY:
        del history[:-MAX_SNIPE_HISTORY]
    _prune_channel_map(sniped_messages)


def remember_edited_message(before, after):
    """Remember text edits for +editsnipe (keeps a short history per channel)."""
    if not after.guild or after.author.bot:
        return
    before_content = (before.content or "").strip()
    after_content = (after.content or "").strip()
    if before_content == after_content:
        return
    try:
        before_content = _humanize_message_content(before_content, message=before, guild=after.guild)
        after_content = _humanize_message_content(after_content, message=after, guild=after.guild)
    except Exception:
        pass
    entry = {
        "before": before_content,
        "after": after_content,
        "author_name": str(after.author),
        "author_id": after.author.id,
        "avatar_url": after.author.display_avatar.url,
        "edited_at": discord.utils.utcnow(),
        "message_id": after.id,
        "channel_id": after.channel.id,
        "jump_url": after.jump_url,
    }
    history = edited_messages.setdefault(after.channel.id, [])
    history.append(entry)
    if len(history) > MAX_SNIPE_HISTORY:
        del history[:-MAX_SNIPE_HISTORY]
    _prune_channel_map(edited_messages)


def build_snipe_embed(entry, index, total):
    """Build one page of the snipe browser (index is 0-based, newest is total-1)."""
    content = (entry.get("content") or "").strip() or (
        "*No text content (the message may have contained an attachment or embed).*"
    )
    safe_content = discord.utils.escape_mentions(content)
    if len(safe_content) > 3500:
        safe_content = safe_content[:3497] + "..."
    # Show newest as page 1 when listing from newest-first for the user
    page = total - index  # newest = page 1
    panel = discord.Embed(
        title="RNG  /  SNIPE  ·  DELETED",
        description=safe_content,
        color=GALAXY_COLOR,
        timestamp=entry.get("deleted_at") or discord.utils.utcnow(),
    )
    panel.set_author(
        name=entry.get("author_name") or "Unknown",
        icon_url=entry.get("avatar_url") or None,
    )
    panel.add_field(name="Channel", value=f"<#{entry.get('channel_id')}>", inline=True)
    panel.add_field(name="Author ID", value=f"`{entry.get('author_id')}`", inline=True)
    mentioned_users = entry.get("mentioned_users") or []
    if mentioned_users:
        panel.add_field(
            name="Pinged",
            value=discord.utils.escape_mentions(", ".join(mentioned_users))[:1024],
            inline=False,
        )
    if entry.get("created_at"):
        panel.add_field(
            name="Originally sent",
            value=discord.utils.format_dt(entry["created_at"], style="R"),
            inline=True,
        )
    if entry.get("attachments"):
        panel.add_field(
            name="Attachments",
            value="\n".join(entry["attachments"][:4]),
            inline=False,
        )
    panel.set_footer(
        text=f"RNG  ·  SNIPE  ·  {page}/{total}  ·  left older  ·  right newer"
    )
    return panel


def build_editsnipe_embed(entry, index, total, *, title="RNG  /  EDIT SNIPE", label="EDIT SNIPE"):
    before = entry.get("before") or "*empty*"
    after = entry.get("after") or "*empty*"
    safe_before = discord.utils.escape_mentions(before)
    safe_after = discord.utils.escape_mentions(after)
    if len(safe_before) > 900:
        safe_before = safe_before[:897] + "..."
    if len(safe_after) > 900:
        safe_after = safe_after[:897] + "..."
    page = total - index
    panel = discord.Embed(
        title=title,
        color=GALAXY_COLOR,
        timestamp=entry.get("edited_at") or discord.utils.utcnow(),
    )
    panel.set_author(
        name=entry.get("author_name") or "Unknown",
        icon_url=entry.get("avatar_url") or None,
    )
    panel.add_field(name="Before", value=safe_before, inline=False)
    panel.add_field(name="After", value=safe_after, inline=False)
    panel.add_field(name="Channel", value=f"<#{entry.get('channel_id')}>", inline=True)
    panel.add_field(name="Author ID", value=f"`{entry.get('author_id')}`", inline=True)
    if entry.get("jump_url"):
        panel.add_field(name="Jump", value=f"[Open message]({entry['jump_url']})", inline=True)
    panel.set_footer(
        text=f"RNG  ·  {label}  ·  {page}/{total}  ·  left older  ·  right newer"
    )
    return panel


# #############################################################################
#  RNG ARROWS: the two arrow pictures (strawberry red + sky blue) used on every page-flipping panel.
#  The bot uploads them once as its own application emojis (nothing to do by hand).
# #############################################################################
# The arrow pictures live next to this file as rng_left.png and rng_right.png (upload both
# into the same folder as rng_bot.py). If they're missing the bot just uses plain arrows.
ARROW_IMAGES = {
    "rng_left": "rng_left.png",
    "rng_right": "rng_right.png",
}
ARROW_EMOJIS = {}  # name -> emoji, filled in when the bot starts


def arrow_emoji(name):
    """The RNG arrow, or a plain arrow if it couldn't be uploaded."""
    return ARROW_EMOJIS.get(name) or ("◀️" if name == "rng_left" else "▶️")


async def load_arrow_emojis():
    try:
        existing = {e.name: e for e in await bot.fetch_application_emojis()}
        for old_name in ("galaxy_left", "galaxy_right"):   # retire the old arrows
            old_emoji = existing.pop(old_name, None)
            if old_emoji is not None:
                try:
                    await old_emoji.delete()
                except discord.HTTPException:
                    pass
        folder = os.path.dirname(os.path.abspath(__file__))
        for name, filename in ARROW_IMAGES.items():
            if existing.get(name):
                ARROW_EMOJIS[name] = existing[name]
                continue
            path = os.path.join(folder, filename)
            if not os.path.isfile(path):
                logger.warning("Arrow image %s not found next to the bot file; using a plain arrow", filename)
                continue
            with open(path, "rb") as fh:
                ARROW_EMOJIS[name] = await bot.create_application_emoji(name=name, image=fh.read())
    except (AttributeError, discord.HTTPException):
        logger.exception("Could not load the RNG arrow emojis; using plain arrows")


class SnipeBrowser(discord.ui.View):
    """◀ / ▶ through deleted or edited message history in a channel."""

    def __init__(self, entries, *, kind="snipe", author_id=None, timeout=120):
        super().__init__(timeout=timeout)
        # entries: oldest -> newest; start on newest
        self.entries = list(entries)
        self.index = len(self.entries) - 1
        self.kind = kind
        self.author_id = author_id
        self.message = None
        self.older.emoji = arrow_emoji("rng_left")
        self.newer.emoji = arrow_emoji("rng_right")
        self._sync_buttons()

    def _embed(self):
        entry = self.entries[self.index]
        total = len(self.entries)
        if self.kind == "editsnipe":
            return build_editsnipe_embed(entry, self.index, total)
        if "before" in entry:  # an edited message mixed into the +snipe history
            return build_editsnipe_embed(
                entry, self.index, total,
                title="RNG  /  SNIPE  ·  EDITED", label="SNIPE",
            )
        return build_snipe_embed(entry, self.index, total)

    def _sync_buttons(self):
        # index 0 = oldest, last = newest
        for child in self.children:
            if not isinstance(child, discord.ui.Button):
                continue
            if child.custom_id == "snipe_older":
                child.disabled = self.index <= 0
            elif child.custom_id == "snipe_newer":
                child.disabled = self.index >= len(self.entries) - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.author_id is None or interaction.user.id == self.author_id:
            return True
        await interaction.response.send_message(
            "Only the person who ran the command can flip through these pages.",
            ephemeral=True,
        )
        return False

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.HTTPException):
                pass

    @discord.ui.button(emoji="◀", style=discord.ButtonStyle.secondary, custom_id="snipe_older")
    async def older(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.index > 0:
            self.index -= 1
        self._sync_buttons()
        await interaction.response.edit_message(embed=self._embed(), view=self)

    @discord.ui.button(emoji="▶", style=discord.ButtonStyle.secondary, custom_id="snipe_newer")
    async def newer(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.index < len(self.entries) - 1:
            self.index += 1
        self._sync_buttons()
        await interaction.response.edit_message(embed=self._embed(), view=self)


def _can_post_invite_links(member, channel_id=None):
    """Staff (perms ladder / owner / admins / special users), members with INVITE_LINK_ROLE_ID,
    and anyone posting inside a partnership invite channel may send Discord server invites."""
    if member is None:
        return False
    if channel_id is not None and channel_id in PARTNERSHIP_INVITE_CHANNEL_IDS:
        return True
    if any(role.id == INVITE_LINK_ROLE_ID for role in getattr(member, "roles", [])):
        return True
    return (
        member.id in SPECIAL_USERS
        or member.id == getattr(member.guild, "owner_id", None)
        or getattr(member.guild_permissions, "administrator", False)
        or has_staff_rank(member, 1)  # any role listed in +perms
    )


async def _delete_and_alert_managers(message, reason, alert_channel_id=None):
    """Delete a flagged message, then ping the Manager Team in the same channel."""
    # Keep deleted slurs/invites out of +snipe.
    cleared_message_ids.add(message.id)
    try:
        await message.delete()
        outcome = "The message was deleted."
    except discord.NotFound:
        outcome = "The message was already deleted."
    except discord.HTTPException:
        cleared_message_ids.discard(message.id)
        outcome = "I **couldn't delete** the message. Check my Manage Messages permission."
        logger.exception("Could not delete flagged message %s", message.id)
    alert = discord.Embed(
        title="RNG  /  MANAGER ALERT",
        description=(
            f"{message.author.mention} (`{message.author.id}`) {reason} "
            f"in {message.channel.mention}.\n{outcome}"
        ),
        color=ERROR_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    target = message.channel
    if alert_channel_id:
        found = message.guild.get_channel(alert_channel_id)
        if found is None:
            try:
                found = await bot.fetch_channel(alert_channel_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                found = None
        if found is not None:
            target = found
        else:
            logger.warning("Alert channel %s not found; using %s instead", alert_channel_id, message.channel.id)
    try:
        await target.send(
            content=f"<@&{MANAGER_TEAM_ROLE_ID}>",
            embed=alert,
            allowed_mentions=discord.AllowedMentions(
                everyone=False, users=False, roles=[discord.Object(id=MANAGER_TEAM_ROLE_ID)]
            ),
        )
    except discord.HTTPException:
        logger.exception("Could not alert the Manager Team in channel %s", getattr(target, "id", "?"))


async def filter_bad_content(message):
    """Delete blocked content, alert managers, record strikes and log."""
    if not message.guild or message.author.bot or not (message.content or "").strip():
        return False

    member = message.guild.get_member(message.author.id)
    if member is None:
        try:
            member = await message.guild.fetch_member(message.author.id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            member = None

    content = message.content
    lowered = content.lower()

    # Discord server invites: only staff and the INVITE_LINK_ROLE_ID role may post them.
    # Everyone else gets the message deleted and the Manager Team alerted.
    link_match = DISCORD_GG_INVITE_PATTERN.search(content)
    if link_match:
        if _can_post_invite_links(member, message.channel.id):
            # Staff / invite-role member - do not flag.
            return False
        record_sanction(
            message.guild.id, message.author.id, bot.user.id if bot.user else 0,
            "Blacklisted Link", "Discord invite links are not allowed",
            details=f"Matched: {link_match.group(0)} | Original message: {content}",
        )
        await _delete_and_alert_managers(message, "posted a Discord invite link", alert_channel_id=INVITE_ALERT_CHANNEL_ID)
        try:
            where = f"here (only staff and <@&{INVITE_LINK_ROLE_ID}> can)"
            notice = discord.Embed(
                title="RNG  /  LINK FILTER",
                description=(
                    f"{message.author.mention} you can't send Discord server links {where}."
                ),
                color=GALAXY_COLOR,
                timestamp=discord.utils.utcnow(),
            )
            notice.set_footer(text="RNG  ·  COMMUNITY RULES")
            await message.channel.send(
                embed=notice,
                allowed_mentions=discord.AllowedMentions(users=[message.author], roles=False, everyone=False),
            )
        except discord.HTTPException:
            pass
        await send_mod_log(
            message.guild,
            "🔗 **Blacklisted Discord Invite Link**\n"
            f"User: {message.author} (`{message.author.id}`)\n"
            f"Channel: {message.channel.mention} (`{message.channel.id}`)\n"
            f"Matched link: `{discord.utils.escape_markdown(link_match.group(0))}`\n"
            f"Original message: {content[:1500]}"
        )
        return True

    # Word filter: Perm 5+ staff remain exempt.
    if member and has_staff_rank(member, 5):
        return False

    matched = next((word for word in sorted(BLACKLISTED_WORDS, key=len, reverse=True)
                    if contains_blocked_phrase(lowered, word)), None)
    if not matched:
        return False

    await _delete_and_alert_managers(message, "used a blacklisted word")

    db.execute(
        "INSERT INTO blacklisted_word_strikes(guild_id,user_id,matched_word,message_content) VALUES(?,?,?,?)",
        (message.guild.id, message.author.id, matched, content),
    )
    db.commit()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=WORD_STRIKE_WINDOW_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    count_row = db.execute(
        "SELECT COUNT(*) FROM blacklisted_word_strikes WHERE guild_id=? AND user_id=? AND created_at >= ?",
        (message.guild.id, message.author.id, cutoff),
    ).fetchone()
    strike_count = int(count_row[0] or 0)

    timeout_minutes = WORD_TIMEOUT_MINUTES.get(strike_count, 1440 if strike_count >= 8 else 0)
    timeout_applied = False
    if timeout_minutes and member is not None:
        try:
            await member.timeout(timedelta(minutes=timeout_minutes),
                                 reason=f"Blacklisted words: strike {strike_count} in {WORD_STRIKE_WINDOW_DAYS} days")
            timeout_applied = True
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not timeout member %s for blacklisted words", message.author.id)

    if timeout_applied:
        action_text = f"Strike **{strike_count}**: timed out for **{timeout_minutes} minutes**."
    elif strike_count >= 4:
        action_text = f"Strike **{strike_count}**: timeout of {timeout_minutes} minutes could not be applied (check bot role and Timeout Members permission)."
    else:
        action_text = f"Warning **{strike_count}/3**. A timeout starts on the 4th violation."

    record_sanction(
        message.guild.id, message.author.id, bot.user.id if bot.user else 0,
        "Blacklisted Word", f"Matched: {matched}",
        details=f"Strike {strike_count}; timeout_minutes={timeout_minutes}; original_message={content}",
    )

    try:
        notice = discord.Embed(
            title="RNG  /  WORD FILTER",
            description=(
                f"{message.author.mention} you can't send blacklisted words here.\n"
                f"{action_text}"
            ),
            color=STRIKE_ISSUED_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        notice.set_footer(text="RNG  ·  COMMUNITY RULES")
        await message.channel.send(
            embed=notice,
            allowed_mentions=discord.AllowedMentions(users=[message.author], roles=False, everyone=False),
        )
    except discord.HTTPException:
        pass

    await send_mod_log(
        message.guild,
        "🚫 **Blacklisted Word Detected**\n"
        f"User: {message.author} (`{message.author.id}`)\n"
        f"Channel: {message.channel.mention} (`{message.channel.id}`)\n"
        f"Matched word: {matched}\n"
        f"Violation count (rolling {WORD_STRIKE_WINDOW_DAYS} days): **{strike_count}**\n"
        f"Action: {action_text}\n"
        f"Original message (unredacted): {content[:1500]}"
    )
    return True


def is_staff_member(member):
    """Return True for configured staff, special users, the server owner, or administrators."""
    return bool(
        member
        and (
            getattr(member, "id", None) in SPECIAL_USERS
            or (
                getattr(member, "guild_permissions", None)
                and member.guild_permissions.administrator
            )
            or getattr(member, "id", None) == getattr(getattr(member, "guild", None), "owner_id", None)
            or has_any_role(member, PERM1_ROLE_IDS)
            or has_any_role(member, {STAFF_TEAM_ROLE_ID} if STAFF_TEAM_ROLE_ID else set())
        )
    )


def member_command_is_allowed(member, command):
    """Apply the member-role command allowlist without restricting staff."""
    if not has_any_role(member, {MEMBER_ROLE_ID}) or is_staff_member(member):
        return True
    if command is None:
        return True
    if command.name in ("botupdate", "serverupdate") and member.id in UPDATE_ALLOWED_USER_IDS:
        return True
    names = {command.name, *(command.aliases or [])}
    return bool(names & MEMBER_ALLOWED_COMMANDS)


def _giveaway_message_text(message):
    """Flatten GiveawayBot message content + embeds into one string."""
    parts = [message.content or ""]
    for embed in message.embeds:
        if embed.title:
            parts.append(embed.title)
        if embed.description:
            parts.append(embed.description)
        for field in embed.fields:
            parts.append(field.name or "")
            parts.append(field.value or "")
        if embed.footer and embed.footer.text:
            parts.append(embed.footer.text)
        if embed.author and embed.author.name:
            parts.append(embed.author.name)
    return "\n".join(parts)


def is_giveaway_announcement(message):
    if message.author.id != GIVEAWAY_BOT_ID:
        return False
    text = _giveaway_message_text(message).lower()
    if not text.strip():
        return False
    # Ignore giveaway winner/end/reroll announcements
    if "congratulations" in text or "won the" in text or "has ended" in text:
        return False
    return any(marker in text for marker in ("click 🎉", "button to enter", "hosted by:", "ends:", "winners:"))


def is_giveaway_winner_announcement(message):
    """True when GiveawayBot posts a winner / end message."""
    if message.author.id != GIVEAWAY_BOT_ID:
        return False
    text = _giveaway_message_text(message).lower()
    if not text.strip():
        return False
    return (
        "congratulations" in text
        or "won the" in text
        or ("winner" in text and ("giveaway" in text or "prize" in text))
    )


# Channel/message cache: recent giveaway prizes that look like points.
# Keyed by channel_id -> list of (message_id, amount, raw_prize, expires_at)
_giveaway_coin_prizes = {}
_GIVEAWAY_PRIZE_TTL = 14 * 24 * 3600  # keep for 14 days


def parse_galaxy_coin_amount(text: str):
    """Extract a Galaxy Coin prize amount from giveaway title/description text.

    Accepts forms like:
      1000 points / 1,000 GC / 500 coins / **250 galaxy coin**
    Returns int amount or None if this does not look like a coin giveaway.
    """
    if not text:
        return None
    lowered = text.lower().replace(",", "")
    # Must look coin-related (avoid giving coins for nitro/robux/etc. giveaways)
    coinish = any(
        token in lowered
        for token in (
            "galaxy coin", "points", "galaxycoin", "galaxycoins",
            " gc", "gc ", "gc\n", "(gc)", "[gc]",
            "coin",
        )
    )
    if not coinish:
        return None
    # Prefer explicit "galaxy coin(s)" amounts first
    patterns = [
        r"(\d[\d\s]*)\s*(?:x\s*)?galaxy\s*coins?",
        r"galaxy\s*coins?\s*[:=\-]?\s*(\d[\d\s]*)",
        r"(\d[\d\s]*)\s*(?:x\s*)?gc\b",
        r"\bgc\s*[:=\-]?\s*(\d[\d\s]*)",
        r"(\d[\d\s]*)\s*(?:x\s*)?coins?\b",
        r"\bcoins?\s*[:=\-]?\s*(\d[\d\s]*)",
    ]
    for pat in patterns:
        m = re.search(pat, lowered, flags=re.IGNORECASE)
        if m:
            digits = re.sub(r"\D", "", m.group(1))
            if digits:
                try:
                    amount = int(digits)
                except ValueError:
                    continue
                if 1 <= amount <= MAX_SQLITE_INT:
                    return amount
    return None


def remember_giveaway_coin_prize(message, amount: int, raw_prize: str = ""):
    channel_id = message.channel.id
    now = time.time()
    bucket = _giveaway_coin_prizes.setdefault(channel_id, [])
    # drop expired
    bucket[:] = [row for row in bucket if row[3] > now]
    bucket.append((message.id, int(amount), raw_prize[:200], now + _GIVEAWAY_PRIZE_TTL))
    # keep last 30 per channel
    if len(bucket) > 30:
        del bucket[:-30]


def lookup_giveaway_coin_prize(message, text: str):
    """Find coin amount from this winner message or a recent start in the same channel."""
    amount = parse_galaxy_coin_amount(text)
    if amount:
        return amount
    now = time.time()
    bucket = _giveaway_coin_prizes.get(message.channel.id) or []
    # newest first
    for _mid, amt, _raw, exp in reversed(bucket):
        if exp >= now:
            return int(amt)
    return None


def extract_giveaway_winner_ids(message):
    """Winner user IDs from mentions (excluding the giveaway bot itself)."""
    ids = []
    seen = set()
    for user in message.mentions:
        if user.bot:
            continue
        if user.id == GIVEAWAY_BOT_ID:
            continue
        if user.id not in seen:
            seen.add(user.id)
            ids.append(user.id)
    # Also scan raw mention tokens in case mentions weren't resolved
    text = _giveaway_message_text(message)
    for m in re.finditer(r"<@!?(\d+)>", text):
        uid = int(m.group(1))
        if uid == GIVEAWAY_BOT_ID or uid in seen:
            continue
        seen.add(uid)
        ids.append(uid)
    return ids


# ---------------------------------------------------------------------------
# DM chat - short-term memory + context replies so it feels like a real person.
# ---------------------------------------------------------------------------
_dm_memory = {}  # user_id -> {"history": [(role, text), ...], "last_at": float}
_DM_MEMORY_TTL = 20 * 60  # keep context for 20 minutes
_DM_MEMORY_MAX = 8

_DM_GREETING_WORDS = {
    "yo", "yoo", "yooo", "yoooo", "yooooo", "hey", "heyy", "heyyy", "hi", "hii", "hiii",
    "hello", "helloo", "hiya", "sup", "wsp", "wsg", "wyd", "wassup", "whatsup",
    "gm", "gn", "morning", "night", "howdy", "hola", "hai", "helo", "ayo", "ayy",
}
_DM_THANKS_WORDS = {"thanks", "thank", "thx", "ty", "tysm", "appreciate", "appreciated"}
_DM_BYE_WORDS = {"bye", "cya", "goodbye", "later", "gtg", "gnight", "goodnight", "peace", "sayonara"}


def _normalize_dm_text(text: str) -> str:
    text = (text or "").casefold().strip()
    text = re.sub(r"<@!?\d+>", " ", text)
    text = re.sub(r"[!?.~,]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _dm_get_memory(user_id: int):
    now = time.time()
    mem = _dm_memory.get(user_id)
    if not mem or now - mem.get("last_at", 0) > _DM_MEMORY_TTL:
        mem = {"history": [], "last_at": now}
        _dm_memory[user_id] = mem
    mem["last_at"] = now
    return mem


def _dm_push(user_id: int, role: str, text: str):
    mem = _dm_get_memory(user_id)
    mem["history"].append((role, text[:200]))
    if len(mem["history"]) > _DM_MEMORY_MAX:
        mem["history"] = mem["history"][-_DM_MEMORY_MAX:]


def _dm_pick(options):
    return random.choice(options)


def _dm_craft_reply(content: str, low: str, tokens: list, history: list) -> str:
    """Build a reply that reacts to what they actually said."""
    first = tokens[0] if tokens else ""
    joined = " ".join(tokens)
    prev_user = next((t for role, t in reversed(history) if role == "user"), "")
    prev_bot = next((t for role, t in reversed(history) if role == "bot"), "")

    # --- greetings ---
    if low in _DM_GREETING_WORDS or first in _DM_GREETING_WORDS or low.startswith(
        ("yo ", "hey ", "hi ", "hello ", "sup ", "wsp ", "wsg ", "ayo ", "wyd ")
    ):
        # If we already greeted recently, don't restart the same loop
        if prev_bot and any(g in prev_bot.casefold() for g in ("yo", "hey", "sup", "wsp", "what’s good", "whats good")):
            return _dm_pick([
                "yoo you good?",
                "what’s good with you",
                "you need something or just vibing",
                "i’m here, talk to me",
                "sup, what’s on your mind",
            ])
        return _dm_pick([
            "yo what’s good",
            "yoo",
            "hey, what’s up",
            "sup",
            "wsp",
            "yo, how you been",
            "hey hey",
        ])

    # --- how have you been / how are you ---
    if any(p in low for p in (
        "how have you been", "how you been", "how u been", "how are you", "how r u",
        "how are u", "hru", "how you doing", "you good", "you aight", "hows it going",
        "how's it going", "how you holding up",
    )):
        return _dm_pick([
            "i been solid, just handling server stuff. you though?",
            "pretty good ngl, been busy. how you been?",
            "i’m alright - quiet night on my end. you good?",
            "can’t complain. what’s been up with you",
            "been chillin honestly. you good?",
        ])

    # --- wyd / what you doing ---
    if first in {"wyd", "wydrn", "wubu", "wya"} or low in {"what you doing", "what are you doing", "what u doing", "what you up to", "what u up to"}:
        return _dm_pick([
            "just here, watching the server. you?",
            "not much, on standby. wyd",
            "chillin in the background. you bored or what",
            "same old - making sure nobody’s crashing out. you?",
        ])

    # --- "nothing" / "nm" after we asked what's up ---
    if low in {"nothing", "nth", "nm", "not much", "nun", "nun much", "nth much", "idk", "idk tbh", "bored"}:
        return _dm_pick([
            "fair. i’m just here if you need anything",
            "valid. quiet nights hit different",
            "bet. i’m around if something comes up",
            "i feel that. you good though?",
            "real. wanna rant or you just vibing",
        ])

    # --- short casual affirmations ---
    if low in {"ok", "okay", "k", "kk", "alr", "alright", "bet", "fs", "fr", "ong", "yea", "yeah", "yep", "ye", "nah", "no", "yes", "ig", "lol", "lmao", "haha", "ha", "true", "real", "facts", "ong"}:
        return _dm_pick([
            "bet",
            "fs",
            "alr",
            "cool cool",
            "gotchu",
            "fr",
            "yup",
            "aight",
        ])

    # --- "son" / slang address ---
    if low in {"son", "bro", "bruh", "nigga", "nigga what", "my boy", "g", "gang"}:
        return _dm_pick([
            "yoo what’s up",
            "talk to me",
            "go on",
            "i’m listening",
            "wsp",
        ])

    # --- feelings / status ---
    if any(w in tokens for w in ("tired", "exhausted", "sleepy", "drained")):
        return _dm_pick([
            "get some rest then, server ain’t going nowhere",
            "go sleep fr, you earned it",
            "tired is valid. hydrate and log off a bit",
        ])
    if any(w in tokens for w in ("sad", "down", "depressed", "upset", "mad", "angry", "pissed")):
        return _dm_pick([
            "damn, what happened",
            "that’s rough. you wanna talk about it?",
            "i’m here if you need to vent",
            "take a breath. what went down",
        ])
    if any(w in tokens for w in ("happy", "hype", "excited", "lit", "fire")):
        return _dm_pick([
            "that’s what i like to hear",
            "ayy keep that energy",
            "bet, love that for you",
            "let’s gooo",
        ])
    if any(w in tokens for w in ("bored", "boring")):
        return _dm_pick([
            "go touch the riddle channel or gamble some coins 😭",
            "bored? go bother people in the server (nicely)",
            "same tbh. quiet night",
        ])

    # --- thanks / bye ---
    if first in _DM_THANKS_WORDS or any(w in tokens for w in _DM_THANKS_WORDS):
        return _dm_pick(["np", "you got it", "ofc", "anytime", "fs", "don’t even worry about it"])
    if first in _DM_BYE_WORDS or any(w in tokens for w in _DM_BYE_WORDS):
        return _dm_pick(["cya", "later", "peace", "see ya", "aight, take care", "bye bye"])

    # --- help / identity ---
    if "help" in low or "command" in low or "prefix" in low:
        return _dm_pick([
            f"prefix is `{PREFIX}` - hit `{PREFIX}help` and you’ll see everything",
            f"commands live under `{PREFIX}help` if you need the list",
            f"try `{PREFIX}help` real quick",
        ])
    if low in {"who are you", "what are you", "what do you do", "who r u", "who ru"}:
        return _dm_pick([
            "i run moderation + coins + riddles for the server. in dms i’m just chatting",
            "rng bot - staff tools mostly. but i can talk out here too",
            f"mod bot for the server. `{PREFIX}help` if you want the command list",
        ])

    # --- questions ---
    if "?" in content:
        if any(w in low for w in ("ban", "kick", "mute", "timeout", "warn", "strike")):
            return _dm_pick([
                "yeah that stuff’s in the server with the right staff perms",
                f"mod commands only work in the server - `{PREFIX}help` shows what you can run",
                "do that in the server, not in dms",
            ])
        if any(w in low for w in ("coin", "riddle")):
            return _dm_pick([
                f"coins / daily / riddles are all in the server. `{PREFIX}daily` `{PREFIX}bal` `{PREFIX}riddle`",
                "yeah economy is in-server. go claim daily if you haven’t",
            ])
        return _dm_pick([
            "honestly not sure - staff in the server might know better",
            "good question. i don’t have a perfect answer on that one",
            "couldn’t tell you for sure. what made you ask",
            "idk fr. you thinking about something specific?",
        ])

    # --- follow-up if they keep the convo going ---
    if len(history) >= 2:
        return _dm_pick([
            "yeah i hear you",
            "makes sense",
            "okay okay i got you",
            "then what happened",
            "keep going",
            "and then?",
            "real",
            "damn okay",
            "i feel you",
            "say more",
            "aight so what’s next",
        ])

    # --- default: acknowledge, invite more ---
    return _dm_pick([
        "yo i hear you - what’s going on",
        "aight, talk to me",
        "what’s on your mind",
        "i’m listening",
        "go on",
        "bet, tell me more",
        "wsp, you good?",
        "say less… actually say more",
    ])


async def handle_dm_chat(message):
    """Reply in DMs like a real person - short, contextual, with light memory."""
    try:
        if message.author.bot:
            return

        content = (message.content or "").strip()
        if not content:
            try:
                await message.channel.send(_dm_pick(["yo", "what’s that", "haha"]))
            except Exception:
                logger.exception("DM empty reply failed for %s", message.author.id)
            return

        if content.startswith(PREFIX):
            await bot.process_commands(message)
            return

        low = _normalize_dm_text(content)
        tokens = low.split()
        mem = _dm_get_memory(message.author.id)
        _dm_push(message.author.id, "user", content)

        reply = _dm_craft_reply(content, low, tokens, mem["history"])
        _dm_push(message.author.id, "bot", reply)

        # Typing delay scales a bit with reply length so it feels human
        delay = min(2.2, 0.4 + len(reply) * 0.03) + random.uniform(0.15, 0.55)
        await asyncio.sleep(delay * 0.45)
        try:
            async with message.channel.typing():
                await asyncio.sleep(delay * 0.55)
        except Exception:
            await asyncio.sleep(0.25)

        await message.channel.send(reply)
        logger.info("DM reply to %s (%s): %r -> %r", message.author, message.author.id, content[:80], reply)
    except Exception:
        logger.exception("handle_dm_chat failed for user %s", getattr(message.author, "id", "?"))
        try:
            await message.channel.send("yo my bad, something glitched - say that again")
        except Exception:
            pass


@bot.event
async def on_message(message):
    if message.author.id in COMMAND_BANNED_USER_IDS:
        return  # bot ignores these users completely
    # DMs: no casual chat replies. Application answers are handled by
    # _application_dm_listener; prefix commands in DMs still work via process_commands.
    if message.guild is None:
        if message.author.bot:
            return
        content = (message.content or "").strip()
        # Still allow prefix commands from DMs (e.g. +help) without chatting back
        if content.startswith(PREFIX) and message.author.id not in COMMAND_BANNED_USER_IDS:
            await bot.process_commands(message)
        return
    # Only real commands from staff skip the filter, so "+word" can't dodge it.
    is_staff_command = (
        message.content.startswith(PREFIX)
        and is_staff_member(message.author)
        and (await bot.get_context(message)).command is not None
    )
    if not is_staff_command:
        if await filter_bad_content(message):
            return
    # Partnership tickets: acknowledge screenshot proof of our ad in their server.
    try:
        if await handle_partnership_ticket_screenshot(message):
            pass
    except Exception:
        logger.exception("Partnership ticket screenshot handler failed")
    if message.author.id == GIVEAWAY_BOT_ID:
        # Winner / end message → auto-pay points when the prize is coins
        try:
            if await handle_giveaway_coin_winners(message):
                return
        except Exception:
            logger.exception("Giveaway coin payout handler failed")

        if is_giveaway_announcement(message):
            # Remember coin prizes from the start message so the end message can pay out
            start_text = _giveaway_message_text(message)
            coin_amount = parse_galaxy_coin_amount(start_text)
            if coin_amount:
                remember_giveaway_coin_prize(message, coin_amount, start_text[:200])
                logger.info(
                    "Tracked galaxy-coin giveaway prize %s in channel %s",
                    coin_amount, message.channel.id,
                )

            role = message.guild.get_role(GIVEAWAY_PING_ROLE_ID)
            ping_text = role.mention if role else f"<@&{GIVEAWAY_PING_ROLE_ID}>"
            announcement = discord.Embed(
                title="RNG  /  NEW GIVEAWAY",
                description=(
                    f"{ping_text} A new giveaway just started above - make sure to enter before time runs out!\n\n"
                    "May the best of luck be with you guys! 🎉"
                ),
                color=GALAXY_COLOR,
                timestamp=discord.utils.utcnow(),
            )
            announcement.set_footer(text="RNG  ·  GIVEAWAY ALERTS")
            try:
                await message.channel.send(
                    content=ping_text,
                    embed=announcement,
                    allowed_mentions=discord.AllowedMentions(roles=True, users=False, everyone=False),
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Failed to send giveaway ping in channel %s", message.channel.id)
            return

    # staff application form posts into the apps channel - alert the manager team
    if (
        message.channel.id == STAFF_APP_CHANNEL_ID
        and message.author.id == STAFF_APP_BOT_USER_ID
    ):
        ping = f"<@&{STAFF_APP_PING_ROLE_ID}>"
        panel = build_rng_embed(
            f"{ping} there's been a new staff application that's been submitted - "
            f"just wanted to let the manager team know.",
            title="RNG  /  STAFF APPLICATION",
            color=GALAXY_ACCENT,
            footer="RNG  ·  STAFF APPS",
        )
        try:
            await message.channel.send(
                content=ping,
                embed=panel,
                allowed_mentions=discord.AllowedMentions(
                    roles=[discord.Object(id=STAFF_APP_PING_ROLE_ID)],
                    users=False,
                    everyone=False,
                ),
            )
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Failed to ping managers for staff application in %s", message.channel.id)
        return

    # Leak channel: auto-ping members when a new leak is posted
    if (
        message.channel.id == LEAKS_CHANNEL_ID
        and message.guild is not None
        and (bot.user is None or message.author.id != bot.user.id)
    ):
        has_content = bool((message.content or "").strip())
        has_media = bool(message.attachments) or bool(message.embeds) or bool(message.stickers)
        if has_content or has_media:
            role = message.guild.get_role(LEAKS_PING_ROLE_ID)
            ping_text = role.mention if role else f"<@&{LEAKS_PING_ROLE_ID}>"
            author_name = discord.utils.escape_markdown(str(message.author.display_name))
            jump = message.jump_url
            desc = (
                f"{ping_text}\n\n"
                f"A **new leak** just dropped — come check it out!\n\n"
                f"› Posted by **{author_name}**\n"
                f"› [Jump to the leak]({jump})"
            )
            if has_content:
                preview = discord.utils.escape_markdown(
                    discord.utils.escape_mentions((message.content or "").strip())
                )
                if len(preview) > 280:
                    preview = preview[:277] + "..."
                desc += f"\n\n**Preview**\n> {preview.replace(chr(10), chr(10) + '> ')}"
            panel = discord.Embed(
                title="RNG  /  NEW LEAK",
                description=desc,
                color=GALAXY_COLOR,
                timestamp=discord.utils.utcnow(),
            )
            panel.set_footer(text="RNG  ·  LEAKS")
            if message.attachments:
                first = message.attachments[0]
                if getattr(first, "content_type", None) and str(first.content_type).startswith("image/"):
                    panel.set_image(url=first.url)
                elif first.url.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
                    panel.set_image(url=first.url)
            try:
                await message.channel.send(
                    content=ping_text,
                    embed=panel,
                    allowed_mentions=discord.AllowedMentions(
                        roles=[discord.Object(id=LEAKS_PING_ROLE_ID)],
                        users=False,
                        everyone=False,
                    ),
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Failed to send leak alert in channel %s", message.channel.id)

    if message.author.bot:
        return
    # Director-only channels: anyone below Director gets deleted and told to stop talking.
    if message.channel.id in DIRECTOR_ONLY_CHANNEL_IDS and not has_any_role(message.author, DIRECTOR_PLUS_ROLE_IDS):
        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            logger.warning("Could not delete message %s in director-only channel", message.id)
        try:
            await message.channel.send(
                f"{message.author.mention} stop talking in this channel.",
                allowed_mentions=discord.AllowedMentions(users=[message.author], roles=False, everyone=False),
                delete_after=10,
            )
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Failed to send director-only warning in %s", message.channel.id)
        return
    # No-ping protection: only Director+ may ping the protected users.
    if not can_ping_protected_users(message.author):
        if protected_users_pinged(message):
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                logger.warning("Could not delete protected-ping message %s", message.id)
            panel = build_rng_embed(
                f"› {message.author.mention} You can't ping this person. I'm very sorry.",
                title="RNG  /  NO PING",
                color=WARN_COLOR,
                footer="RNG  ·  PING PROTECTION",
            )
            try:
                await message.channel.send(
                    embed=panel,
                    allowed_mentions=discord.AllowedMentions(users=[message.author], roles=False, everyone=False),
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Failed to send no-ping panel in %s", message.channel.id)
            return
    if bot.user and message.content.strip() in (f"<@{bot.user.id}>", f"<@!{bot.user.id}>"):
        mention_embed = discord.Embed(
            title="RNG",
            description=f"Need a hand? My prefix is `{PREFIX}` - use `{PREFIX}help` and I’ll show you what I can do.",
            color=GALAXY_ACCENT,
        )
        mention_embed.set_footer(text="Random RNG Game")
        await message.channel.send(embed=mention_embed, allowed_mentions=discord.AllowedMentions.none())
        return

    if not message.content.startswith(PREFIX):
        return

    # Replying to a message can supply the target for any command whose
    # callback accepts a member/user/target/user_id parameter. Explicit targets win.
    if message.reference:
        try:
            replied = message.reference.resolved
            if replied is None and message.reference.message_id:
                replied = await message.channel.fetch_message(message.reference.message_id)
            if replied and getattr(replied, "author", None):
                ctx_for_reply = await bot.get_context(message)
                command = ctx_for_reply.command
                allow_bot_target = command is not None and command.name in {"clear", "purge"}
                if command is not None and (not replied.author.bot or allow_bot_target):
                    import inspect
                    parameters = list(inspect.signature(command.callback).parameters.values())
                    parameters = [p for p in parameters if p.name not in {"ctx", "context"}]
                    target_index = next(
                        (i for i, param in enumerate(parameters)
                         if param.name.lower() in {"member", "user", "target", "user_id"}),
                        None,
                    )
                    if target_index is not None:
                        prefix_and_command, _, tail = message.content[len(PREFIX):].partition(" ")
                        tokens = tail.split()
                        # If a mention or snowflake is already present, never override it.
                        target_text = re.sub(r"<@&\d+>|<#\d+>", "", tail)
                        has_explicit_target = bool(
                            re.search(r"<@!?\d+>", target_text)
                            or re.search(r"(?<![\w])\d{15,22}(?![\w])", target_text)
                        )
                        if not has_explicit_target:
                            target_param = parameters[target_index]
                            target_value = (
                                str(replied.author.id)
                                if target_param.name == "user_id"
                                else f"<@{replied.author.id}>"
                            )
                            tokens.insert(min(target_index, len(tokens)), target_value)
                            message.content = f"{PREFIX}{prefix_and_command}" + (" " + " ".join(tokens) if tokens else "")
        except (discord.NotFound, discord.Forbidden, discord.HTTPException, TypeError, ValueError):
            logger.debug("Could not resolve reply target for command message %s", message.id, exc_info=True)

    # The Member role is limited to the coin economy and profile lookups.
    # Configured staff are exempt from this role-based restriction.
    member = message.guild.get_member(message.author.id)
    if member is None:
        try:
            member = await message.guild.fetch_member(message.author.id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            member = None
    command_context = await bot.get_context(message)
    if message.author.id in COMMAND_BANNED_USER_IDS and command_context.command is not None:
        return
    if member is not None and not member_command_is_allowed(member, command_context.command):
        return

    row = db.execute(
        "SELECT 1 FROM blacklist WHERE guild_id=? AND user_id=?",
        (message.guild.id, message.author.id),
    ).fetchone()
    if row and not message.content.startswith(PREFIX + "unbl"):
        return

    if command_context.command is not None:
        safe_command = discord.utils.escape_mentions(message.content)
        if len(safe_command) > 700:
            safe_command = safe_command[:697] + "..."
        asyncio.create_task(send_mod_log(
            message.guild,
            f"📌 **Command used**\nMember: {message.author} (`{message.author.id}`)"
            f"\nChannel: {message.channel.mention}\nCommand: `{safe_command}`"
        ))
    await bot.process_commands(message)


@bot.event
async def on_message_delete(message):
    """Keep the latest deleted human message per channel, excluding messages cleared via +clear."""
    cleared = message.id in cleared_message_ids
    if cleared:
        cleared_message_ids.discard(message.id)
    else:
        remember_deleted_message(message)
    try:
        # +clear deletions are saved for +msglogs but not posted (avoids flooding the log channel)
        await log_deleted_message(message, post=not cleared)
    except Exception:
        logger.exception("Message log (delete) failed")


@bot.event
async def on_message_edit(before, after):
    """Track the latest text edit per channel for +editsnipe."""
    if after.author.bot or not after.guild:
        return
    if before.content != after.content and await filter_bad_content(after):
        return
    remember_edited_message(before, after)
    try:
        await log_edited_message(before, after)
    except Exception:
        logger.exception("Message log (edit) failed")


@bot.command(name="snipe")
@commands.guild_only()
async def snipe(ctx):
    """Browse recently deleted AND edited messages in this channel (◀ older / newer ▶).

    Edited messages show the text before and after the edit.
    """
    history = list(sniped_messages.get(ctx.channel.id) or []) + list(edited_messages.get(ctx.channel.id) or [])
    # Oldest -> newest by when the delete/edit happened; the browser opens on the newest.
    history.sort(key=lambda e: e.get("deleted_at") or e.get("edited_at") or discord.utils.utcnow())
    if not history:
        return await ctx.send("There isn’t a recently deleted or edited message saved for this channel.")

    view = SnipeBrowser(history, kind="snipe", author_id=ctx.author.id, timeout=120)
    embed = view._embed()
    # Single entry: still show buttons disabled appropriately via _sync_buttons
    msg = await ctx.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
    view.message = msg


@bot.command(name="editsnipe", aliases=["esnipe"])
@commands.guild_only()
async def editsnipe(ctx):
    """Browse recently edited messages in this channel (◀ older / newer ▶)."""
    history = edited_messages.get(ctx.channel.id) or []
    if not history:
        return await ctx.send("There isn’t a recently edited message saved for this channel.")

    view = SnipeBrowser(history, kind="editsnipe", author_id=ctx.author.id, timeout=120)
    embed = view._embed()
    msg = await ctx.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
    view.message = msg


def _coin_display_name(guild, user_id):
    """Best-effort name for the leaderboard (member nick > username > id)."""
    member = guild.get_member(user_id)
    if member is not None:
        return member.display_name
    user = guild.get_member(user_id) or bot.get_user(user_id)
    if user is not None:
        return getattr(user, "display_name", None) or getattr(user, "name", None) or f"User {user_id}"
    return f"User {user_id}"


def _next_utc_midnight_ts():
    """Unix timestamp for the next 00:00 UTC (when daily rob attempts reset)."""
    now = datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(tomorrow.timestamp())


RESET_COINS_ROLE_IDS = {
    ROLE_IDS["spongebob"], ROLE_IDS["marcelthegoat"], ROLE_IDS["co_owner"],
}


def require_coowner_role():
    async def predicate(ctx):
        return ctx.guild is not None and bool(member_role_ids(ctx.author) & RESET_COINS_ROLE_IDS)
    return commands.check(predicate)


def require_ban():
    async def predicate(ctx):
        return has_ban(ctx.author)
    return commands.check(predicate)


def require_admin_actions():
    async def predicate(ctx):
        return has_admin_actions(ctx.author)
    return commands.check(predicate)


def require_owner_actions():
    async def predicate(ctx):
        return has_owner_actions(ctx.author)
    return commands.check(predicate)


def require_staff_strike_access():
    async def predicate(ctx):
        return ctx.author.id == ctx.guild.owner_id or ctx.author.id in SPECIAL_USERS or has_staff_rank(ctx.author, 5)
    return commands.check(predicate)


def can_moderate_target(ctx, member):
    """Respect staff ladder + Discord hierarchy. Special users bypass both."""
    # Special users / server owner can run mod commands on anyone, including themselves.
    if ctx.author.id in SPECIAL_USERS or ctx.author.id == ctx.guild.owner_id:
        return True
    if member.id == ctx.author.id:
        return False
    if ctx.author.guild_permissions.administrator and member.id != ctx.guild.owner_id:
        # Admins still can't act on equal/higher Discord roles or equal+ staff ranks
        pass

    # Never allow a moderator to act on someone whose Discord highest role is
    # equal to or above theirs.
    if member.top_role >= ctx.author.top_role:
        return False

    actor_rank = effective_staff_rank(ctx.author)
    target_rank = effective_staff_rank(member)
    # Staff ranks provide an additional safeguard even if the role ordering
    # happens to be misconfigured; equal- and higher-ranked staff remain protected.
    if target_rank:
        return actor_rank > target_rank
    return True


async def sync_staff_strike_roles(guild, member_or_id):
    """Give/remove the strike-1/2/3 roles so they match how many active strikes they have."""
    if guild is None:
        return
    user_id = member_or_id.id if hasattr(member_or_id, "id") else int(member_or_id)
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return

    # purge expired first so the count is honest
    db.execute(
        f"DELETE FROM staff_strikes WHERE datetime(created_at) <= datetime('now', '-{STAFF_STRIKE_EXPIRE_DAYS} days')"
    )
    db.commit()
    count = db.execute(
        "SELECT COUNT(*) FROM staff_strikes WHERE guild_id=? AND user_id=?",
        (guild.id, user_id),
    ).fetchone()[0]
    count = int(count or 0)

    wanted = set()
    if count >= 1:
        wanted.add(STAFF_STRIKE_ONE_ROLE_ID)
    if count >= 2:
        wanted.add(STAFF_STRIKE_TWO_ROLE_ID)
    if count >= 3:
        wanted.add(STAFF_STRIKE_THREE_ROLE_ID)

    current = {r.id for r in member.roles}
    to_add = []
    to_remove = []
    for role_id in STAFF_STRIKE_LEVEL_ROLE_IDS:
        role = guild.get_role(role_id)
        if role is None:
            continue
        if role_id in wanted and role_id not in current:
            to_add.append(role)
        elif role_id not in wanted and role_id in current:
            to_remove.append(role)

    try:
        if to_add:
            await member.add_roles(*to_add, reason="Staff strike role sync")
        if to_remove:
            await member.remove_roles(*to_remove, reason="Staff strike role sync")
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not sync strike roles for member %s in guild %s", user_id, guild.id)


async def _strike_role_guard(before, after):
    """If someone removes a strike role they are still supposed to have, put it back.
    Roles removed legitimately (strike expired / +removestrike) are not restored because the
    database already has the lower count by the time the role is taken off."""
    try:
        if after.guild is None or after.bot:
            return
        before_ids = {r.id for r in before.roles}
        after_ids = {r.id for r in after.roles}
        removed = [rid for rid in STAFF_STRIKE_LEVEL_ROLE_IDS if rid in before_ids and rid not in after_ids]
        if not removed:
            return
        count = int(db.execute(
            "SELECT COUNT(*) FROM staff_strikes WHERE guild_id=? AND user_id=? "
            f"AND datetime(created_at) > datetime('now', '-{STAFF_STRIKE_EXPIRE_DAYS} days')",
            (after.guild.id, after.id),
        ).fetchone()[0] or 0)
        wanted = {
            STAFF_STRIKE_ONE_ROLE_ID: count >= 1,
            STAFF_STRIKE_TWO_ROLE_ID: count >= 2,
            STAFF_STRIKE_THREE_ROLE_ID: count >= 3,
        }
        restore = [after.guild.get_role(rid) for rid in removed if wanted.get(rid)]
        restore = [r for r in restore if r is not None]
        if not restore:
            return
        await after.add_roles(*restore, reason="Strike role removed while strike is still active - restored")
        asyncio.create_task(send_mod_log(
            after.guild,
            f"🛡️ **Strike role restored**\nMember: {after} (`{after.id}`)\n"
            f"Roles: {', '.join(r.name for r in restore)}\nA strike role was removed while the strike was still active.",
        ))
    except (discord.Forbidden, discord.HTTPException):
        logger.warning("Could not restore strike role for %s", getattr(after, "id", "?"))
    except Exception:
        logger.exception("strike role guard failed")


bot.add_listener(_strike_role_guard, "on_member_update")


@bot.command()
@require_perm1()
async def perms(ctx):
    """Show the staff ladder and command access."""
    role_order = {
        1: [("tester", "Tester"), ("trial_moderator", "Trial Moderator"),
            ("moderator", "Moderator"), ("staff_team", "Staff Team")],
        2: [("senior_moderator", "Senior Moderator"), ("head_moderator", "Head Moderator")],
        3: [("admin", "Administrator")],
        4: [("head_admin", "Head Administrator"), ("partnership_manager", "Partnership Manager"),
            ("assistant_community_manager", "Assistant Community Manager"), ("developer", "Developer")],
        5: [("lead_developer", "Lead Developer"), ("server_manager", "Server Manager"),
            ("staff_manager", "Staff Manager"), ("community_manager", "Community Manager"),
            ("manager_team", "Manager Team")],
        6: [("spongebob", "Sponge"), ("marcelthegoat", "MarcelDaGoat"),
            ("brawlka", "Brawlka"), ("co_owner", "Co Owner")],
    }
    labels = {
        1: "MODERATION",
        2: "SENIOR MODERATION",
        3: "ADMINISTRATION",
        4: "SENIOR STAFF",
        5: "LEADERSHIP",
        6: "OWNERSHIP",
    }
    sections = []
    for level in range(1, 7):
        parts = []
        for key, _name in role_order[level]:
            rid = ROLE_IDS.get(key)
            if rid:
                parts.append(f"<@&{rid}>")
        if not parts:
            continue
        sections.append(f"**PERMISSION {level}  ·  {labels[level]}**\n" + "  ·  ".join(parts))
    embed = discord.Embed(
        title="RNG  /  STAFF PERMISSIONS",
        description="\n\n".join(sections),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(
        name="Command access",
        value=(
            f"`{PREFIX}sanctions` — Perm **1+**\n"
            f"`{PREFIX}del sanction` — Perm **2+**\n"
            f"`{PREFIX}kick` — Perm **3+**\n"
            f"`{PREFIX}ban` — Perm **4+**\n"
            f"`{PREFIX}bl` / `{PREFIX}blacklist` — Perm **6+**"
        ),
        inline=False,
    )
    embed.add_field(
        name="Hierarchy",
        value=(
            "Higher ranks inherit lower-rank commands.\n"
            "Staff may only moderate members **below** their rank."
        ),
        inline=False,
    )
    embed.set_footer(text="Random RNG Game")
    await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


@bot.command()
@require_perm1()
async def antiraid(ctx, action: str = "status"):
    action = action.lower()
    if action == "on":
        set_antiraid(ctx.guild.id, True)
        await ctx.send("✅ Anti-raid join monitoring enabled.")
        await send_mod_log(ctx.guild, f"🛡️ Anti-raid monitoring enabled by {ctx.author.mention}.")
    elif action == "off":
        set_antiraid(ctx.guild.id, False)
        await ctx.send("Anti-raid join monitoring disabled.")
        await send_mod_log(ctx.guild, f"🛡️ Anti-raid monitoring disabled by {ctx.author.mention}.")
    elif action == "status":
        await ctx.send(f"Anti-raid join monitoring: **{'ON' if antiraid_enabled(ctx.guild.id) else 'OFF'}**")
    else:
        await ctx.send("Usage: `+antiraid on`, `+antiraid off`, or `+antiraid status`.")


def can_warn_target(ctx, member):
    """+warn only needs the database, so the BOT's role position never matters.
    Normal staff can't warn anyone at/above their own role. Co Owners may warn
    people above them, except Main Founders. Main Founders can warn anyone."""
    if ctx.author.id in SPECIAL_USERS or ctx.author.id == ctx.guild.owner_id:
        return True
    if member.id == ctx.author.id:
        return False
    author_roles = member_role_ids(ctx.author)
    target_roles = member_role_ids(member)
    if ROLE_IDS["spongebob"] in author_roles:
        return True
    if ROLE_IDS["co_owner"] in author_roles:
        return ROLE_IDS["spongebob"] not in target_roles
    return can_moderate_target(ctx, member)


@bot.command()
@require_perm1()
async def warn(ctx, member: FlexibleMember, *, reason="No reason provided"):
    if not can_warn_target(ctx, member):
        return await ctx.send("You can’t warn that member because of role hierarchy.")
    db.execute(
        "INSERT INTO warnings(guild_id,user_id,moderator_id,reason) VALUES(?,?,?,?)",
        (ctx.guild.id, member.id, ctx.author.id, reason),
    )
    db.commit()
    warning_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    sanction_id = record_sanction(ctx.guild.id, member.id, ctx.author.id, "Warn", reason,
                                  source_warning_id=warning_id)
    warn_count = db.execute(
        "SELECT COUNT(*) FROM warnings WHERE guild_id=? AND user_id=?",
        (ctx.guild.id, member.id),
    ).fetchone()[0]
    dm_msg = await dm_mod_action(member, action="Warning", moderator=ctx.author, reason=reason,
                                 guild=ctx.guild, case_id=sanction_id,
                                 note=f"You now have {warn_count} active warning(s).")
    panel = build_mod_action_embed(
        action_title="Warning issued",
        member_display=f"{member.mention}\n`{member.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=[("Active warnings", f"`{warn_count}`", True), dm_status_field(dm_msg)],
        color=WARN_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"⚠️ **Warning**\nUser: {member} (`{member.id}`)\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}\nCase: #{sanction_id}",
    )


@bot.command()
@require_perm1()
async def warnings(ctx, member: FlexibleMember):
    rows = db.execute(
        "SELECT id, reason, created_at, moderator_id FROM warnings "
        "WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 10",
        (ctx.guild.id, member.id),
    ).fetchall()
    embed = discord.Embed(
        title="RNG  /  WARNING HISTORY",
        color=WARN_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(name="STEAL A GALACTICROT  ·  MODERATION")
    embed.description = f"Records for {member.mention} (`{member.id}`)"
    if not rows:
        embed.add_field(name="Warnings", value="No warnings on record.", inline=False)
    else:
        lines = []
        for row in rows:
            wid, reason, created_at, mod_id = row
            safe = discord.utils.escape_markdown(discord.utils.escape_mentions(reason or "No reason"))
            lines.append(f"`#{wid}` - {safe}\n┗ <@{mod_id}> · {created_at}")
        embed.add_field(name=f"Latest {len(rows)}", value="\n".join(lines)[:1024], inline=False)
    embed.set_footer(text="RNG  ·  STAFF ACTION")
    await ctx.send(embed=embed)


@bot.command()
@require_perm1()
async def clearwarns(ctx, member: FlexibleMember):
    # Keep the legacy warnings table and unified sanctions history in sync.
    warning_ids = [
        row[0] for row in db.execute(
            "SELECT id FROM warnings WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, member.id),
        ).fetchall()
    ]
    if warning_ids:
        placeholders = ",".join("?" for _ in warning_ids)
        db.execute(
            f"DELETE FROM sanctions WHERE guild_id=? AND sanction_type='Warn' "
            f"AND source_warning_id IN ({placeholders})",
            (ctx.guild.id, *warning_ids),
        )
    db.execute("DELETE FROM warnings WHERE guild_id=? AND user_id=?", (ctx.guild.id, member.id))
    db.commit()
    dm_msg = await dm_mod_action(member, action="Warnings cleared", moderator=ctx.author,
                                 reason=f"Cleared {len(warning_ids)} warning(s) from your record.",
                                 guild=ctx.guild, color=SUCCESS_COLOR)
    panel = build_mod_action_embed(
        action_title="RNG  /  WARNINGS CLEARED",
        member_display=f"{member.mention}\n`{member.id}`",
        reason=f"Cleared {len(warning_ids)} warning(s) and matching sanction history.",
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        extra_fields=[dm_status_field(dm_msg)],
        color=SUCCESS_COLOR,
    )
    await ctx.send(embed=panel)
    await send_mod_log(ctx.guild, f"🧹 **Warnings cleared**\nUser: {member} (`{member.id}`)\nModerator: {ctx.author} (`{ctx.author.id}`)")


@bot.command(name="strike")
@commands.guild_only()
@require_strike_access()  # DRC and above only; Administrator permission is ignored
async def staff_strike(ctx, member: FlexibleMember, *, reason="No reason provided"):
    """Issue a staff strike and send a compact branded audit panel."""
    db.execute(
        f"DELETE FROM staff_strikes WHERE datetime(created_at) <= datetime('now', '-{STAFF_STRIKE_EXPIRE_DAYS} days')"
    )
    db.commit()
    if not has_any_role(member, set(ROLE_IDS.values())):
        return await ctx.send("That member isn’t on the staff team, so a staff strike doesn’t apply to them.")
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can only issue a strike to a staff member below your permission level.")

    reason = reason.strip()[:900] or "No reason provided"
    cursor = db.execute(
        "INSERT INTO staff_strikes(guild_id,user_id,moderator_id,reason) VALUES(?,?,?,?)",
        (ctx.guild.id, member.id, ctx.author.id, reason),
    )
    db.commit()
    strike_id = cursor.lastrowid
    strike_count = db.execute(
        "SELECT COUNT(*) FROM staff_strikes WHERE guild_id=? AND user_id=?",
        (ctx.guild.id, member.id),
    ).fetchone()[0]
    # apply strike-1 / strike-2 / strike-3 roles to match the new count
    await sync_staff_strike_roles(ctx.guild, member)
    issued_at = discord.utils.utcnow()
    dm_msg = await dm_mod_action(member, action="Staff strike", moderator=ctx.author, reason=reason,
                                 guild=ctx.guild, case_id=strike_id,
                                 note=f"You now have {strike_count} active staff strike(s).")

    response = discord.Embed(
        title="STAFF RECORD  /  STRIKE ISSUED",
        description=f"A staff strike has been recorded for {member.mention}.",
        color=STRIKE_ISSUED_COLOR,
        timestamp=issued_at,
    )
    response.set_author(name="STEAL A GALACTICROT  ·  STAFF MANAGEMENT")
    response.add_field(name="Strike ID", value=f"`#{strike_id}`", inline=True)
    response.add_field(name="Active strikes", value=f"`{strike_count}`", inline=True)
    response.add_field(name="Issued by", value=ctx.author.mention, inline=True)
    response.add_field(name="User notified", value="✅ DM sent" if dm_msg else "⚠️ Couldn’t DM (DMs closed)", inline=True)
    response.add_field(name="Reason", value=discord.utils.escape_markdown(discord.utils.escape_mentions(reason)), inline=False)
    response.add_field(name="Recorded", value=f"<t:{int(issued_at.timestamp())}:F>  ·  <t:{int(issued_at.timestamp())}:R>", inline=False)
    response.set_footer(text="RNG  ·  STAFF RECORDS")
    sent_response = await ctx.send(embed=response, allowed_mentions=discord.AllowedMentions.none())
    if sent_response:
        db.execute(
            "UPDATE staff_strikes SET response_message_id=? WHERE guild_id=? AND id=?",
            (sent_response.id, ctx.guild.id, strike_id),
        )
        db.commit()

    audit = discord.Embed(
        title="STAFF AUDIT  /  STRIKE ISSUED",
        description=f"A staff record has been updated for {member.mention}.",
        color=STRIKE_ISSUED_COLOR,
        timestamp=issued_at,
    )
    audit.set_author(name="STEAL A GALACTICROT  ·  OWNER AUDIT")
    audit.add_field(name="Staff member", value=f"{member.mention}\n`{member.id}`", inline=True)
    audit.add_field(name="Issued by", value=f"{ctx.author.mention}\n`{ctx.author.id}`", inline=True)
    audit.add_field(name="Strike record", value=f"`#{strike_id}`  ·  `#{strike_count}` active", inline=False)
    audit.add_field(name="Reason", value=discord.utils.escape_markdown(discord.utils.escape_mentions(reason)), inline=False)
    audit.set_footer(text="RNG  ·  PRIVATE STAFF AUDIT")
    audit_msg = await send_strike_log(ctx.guild, audit)
    if audit_msg:
        db.execute(
            "UPDATE staff_strikes SET audit_message_id=? WHERE guild_id=? AND id=?",
            (audit_msg.id, ctx.guild.id, strike_id),
        )
        db.commit()
    else:
        await ctx.send("The strike was saved, but I couldn’t deliver its audit entry. Check the bot’s access to the configured strike-log channel.")


@bot.command(name="strikes", aliases=["staffstrikes"])
@commands.guild_only()
@require_strike_access()  # DRC and above only; Administrator permission is ignored
async def staff_strikes(ctx, member: FlexibleMember):
    db.execute(
        f"DELETE FROM staff_strikes WHERE datetime(created_at) <= datetime('now', '-{STAFF_STRIKE_EXPIRE_DAYS} days')"
    )
    db.commit()
    if not has_any_role(member, set(ROLE_IDS.values())):
        return await ctx.send("I can’t find a staff role on that member. This command only works for configured staff.")
    rows = db.execute(
        "SELECT id, reason, created_at, moderator_id FROM staff_strikes "
        "WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 15",
        (ctx.guild.id, member.id),
    ).fetchall()
    active_count = db.execute(
        "SELECT COUNT(*) FROM staff_strikes WHERE guild_id=? AND user_id=?",
        (ctx.guild.id, member.id),
    ).fetchone()[0]
    history = discord.Embed(
        title="RNG  /  STRIKE HISTORY",
        description=f"Records for {member.mention}",
        color=STRIKE_ISSUED_COLOR if active_count else GALAXY_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    history.set_author(name="STEAL A GALACTICROT  ·  STAFF MANAGEMENT")
    history.add_field(name="Active strikes", value=f"`{active_count}`", inline=True)
    history.add_field(name="Retention", value=f"`{STAFF_STRIKE_EXPIRE_DAYS} days`", inline=True)
    if rows:
        lines = []
        for strike_id, reason, created_at, moderator_id in rows:
            safe_reason = discord.utils.escape_mentions(reason or "No reason provided")
            try:
                recorded = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                recorded_ts = int(recorded.timestamp())
                date_label = f"<t:{recorded_ts}:d> · <t:{recorded_ts}:R>"
            except (TypeError, ValueError):
                date_label = discord.utils.escape_markdown(str(created_at or "Date unavailable"))
            lines.append(f"**`#{strike_id}`** · {safe_reason[:180]}\n{date_label} · by <@{moderator_id}>")
        history.add_field(name="Recent records", value="\n\n".join(lines)[:3900], inline=False)
    else:
        history.description += "\n\nNo active strike records were found."
    history.set_footer(text="RNG  ·  STAFF RECORDS  ·  30-DAY RETENTION")
    await ctx.send(embed=history, allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="removestrike", aliases=["unstrike", "delstrike"])
@commands.guild_only()
@require_strike_access()  # DRC and above only; Administrator permission is ignored
async def remove_staff_strike(ctx, identifier: str = None, *, reason="No reason provided"):
    """Remove a staff strike.
    Works with:
      +removestrike <strike_id>
      +removestrike <message_id>
      reply to the strike message with +removestrike
    """
    db.execute(
        f"DELETE FROM staff_strikes WHERE datetime(created_at) <= datetime('now', '-{STAFF_STRIKE_EXPIRE_DAYS} days')"
    )
    db.commit()

    ref_msg = None
    # if they replied to a message, grab that message id + the message itself
    if ctx.message.reference and ctx.message.reference.message_id:
        ref_id = ctx.message.reference.message_id
        if identifier is None:
            identifier = str(ref_id)
        # try to resolve the actual message so we can read the embed
        try:
            ref_msg = ctx.message.reference.resolved
            if ref_msg is None:
                ref_msg = await ctx.channel.fetch_message(ref_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            ref_msg = None

    if identifier is None:
        return await ctx.send(
            f"Usage: `{PREFIX}removestrike <strike_id or message_id> [reason]`\n"
            f"Or just reply to the strike message with `{PREFIX}removestrike`."
        )

    # allow pasting a raw snowflake or a full discord message link
    id_match = re.search(r"(\d{15,22})", str(identifier))
    if not id_match:
        return await ctx.send("That doesn’t look like a strike ID or message ID.")
    identifier = int(id_match.group(1))

    row = db.execute(
        "SELECT id, user_id, reason, moderator_id, created_at FROM staff_strikes "
        "WHERE guild_id=? AND (id=? OR response_message_id=? OR audit_message_id=?)",
        (ctx.guild.id, identifier, identifier, identifier),
    ).fetchone()

    # if we still don't have a row, try reading the strike id out of the message embed
    if row is None:
        candidates = []
        if ref_msg is not None:
            candidates.append(ref_msg)
        # also try fetching by the id they gave us (current channel + strike log channel)
        if identifier > 1000000000000000:
            for ch in (ctx.channel, await fetch_guild_text_channel(ctx.guild, STRIKE_LOG_CHANNEL_ID)):
                if ch is None:
                    continue
                try:
                    fetched = await ch.fetch_message(identifier)
                    if fetched and fetched not in candidates:
                        candidates.append(fetched)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    continue

        for msg in candidates:
            if not msg.embeds:
                continue
            emb = msg.embeds[0]
            embed_blob = " ".join(
                [emb.title or "", emb.description or ""]
                + [f"{f.name} {f.value}" for f in emb.fields]
            )
            # look for "#2" style strike ids (prefer the one next to "Strike ID" / "Strike record")
            m = re.search(r"(?:Strike ID|Strike record|Strike)\s*[`:]?\s*#?(\d+)", embed_blob, re.I)
            if not m:
                m = re.search(r"#(\d+)", embed_blob)
            if m:
                parsed_id = int(m.group(1))
                row = db.execute(
                    "SELECT id, user_id, reason, moderator_id, created_at FROM staff_strikes WHERE guild_id=? AND id=?",
                    (ctx.guild.id, parsed_id),
                ).fetchone()
                if row:
                    break

    if row is None:
        return await ctx.send(
            "Couldn’t find that strike. Reply to the original strike message "
            f"(or the audit one), or use `{PREFIX}removestrike <strike_id>`."
        )
    strike_id, target_user_id, orig_reason, orig_mod_id, orig_created_at = row
    row = (target_user_id, orig_reason, orig_mod_id, orig_created_at)
    db.execute("DELETE FROM staff_strikes WHERE guild_id=? AND id=?", (ctx.guild.id, strike_id))
    db.commit()
    # drop/adjust strike roles to match what's left
    await sync_staff_strike_roles(ctx.guild, target_user_id)
    removed_at = discord.utils.utcnow()
    reason = (reason or "No reason provided").strip()[:900] or "No reason provided"
    remaining_count = db.execute(
        "SELECT COUNT(*) FROM staff_strikes WHERE guild_id=? AND user_id=?",
        (ctx.guild.id, row[0]),
    ).fetchone()[0]
    safe_removal_reason = discord.utils.escape_markdown(discord.utils.escape_mentions(reason))
    response = discord.Embed(
        title="STAFF RECORD  /  STRIKE REMOVED",
        description=f"Strike `#{strike_id}` has been removed from <@{row[0]}>.",
        color=STRIKE_REMOVED_COLOR,
        timestamp=removed_at,
    )
    response.set_author(name="STEAL A GALACTICROT  ·  STAFF MANAGEMENT")
    response.add_field(name="Strike ID", value=f"`#{strike_id}`", inline=True)
    response.add_field(name="Active strikes left", value=f"`{remaining_count}`", inline=True)
    response.add_field(name="Removed by", value=ctx.author.mention, inline=True)
    response.add_field(name="Removal reason", value=safe_removal_reason, inline=False)
    response.set_footer(text="RNG  ·  STAFF RECORDS")
    await ctx.send(embed=response, allowed_mentions=discord.AllowedMentions.none())

    audit = discord.Embed(
        title="STAFF AUDIT  /  STRIKE REMOVED",
        description=f"Strike `#{strike_id}` was removed from <@{row[0]}>.",
        color=STRIKE_REMOVED_COLOR,
        timestamp=removed_at,
    )
    audit.set_author(name="STEAL A GALACTICROT  ·  OWNER AUDIT")
    audit.add_field(name="Staff member ID", value=f"`{row[0]}`", inline=True)
    audit.add_field(name="Removed by", value=f"{ctx.author.mention}\n`{ctx.author.id}`", inline=True)
    audit.add_field(name="Active strikes left", value=f"`{remaining_count}`", inline=True)
    audit.add_field(name="Original reason", value=discord.utils.escape_markdown(discord.utils.escape_mentions(row[1] or "No reason provided")), inline=False)
    audit.add_field(name="Originally issued", value=discord.utils.escape_markdown(str(row[3] or "Date unavailable")), inline=True)
    audit.add_field(name="Originally issued by", value=f"<@{row[2]}>  ·  `{row[2]}`", inline=True)
    audit.add_field(name="Removal reason", value=safe_removal_reason, inline=False)
    audit.set_footer(text="RNG  ·  PRIVATE STAFF AUDIT")
    if not await send_strike_log(ctx.guild, audit):
        await ctx.send("The strike was removed, but I couldn’t deliver its audit entry. Check the bot’s access to the configured strike-log channel.")


def bot_can_timeout_member(guild, member, allow_admin=False):
    """Preflight Discord's bot-side permission and role-hierarchy requirements."""
    me = guild.me
    if me is None:
        return False, "I couldn't resolve my bot member in this server."
    if not me.guild_permissions.moderate_members:
        return False, "I need the **Timeout Members** permission."
    if member.id == guild.owner_id:
        return False, "Discord does not allow a timeout on the server owner."
    if member.id == me.id:
        return False, "I can't timeout myself."
    if member.top_role >= me.top_role:
        return False, "My highest role must be **above the target's highest role** to timeout them. Move my bot role higher in Server Settings → Roles."
    if member.guild_permissions.administrator and not allow_admin:
        admin_roles = [r.name for r in member.roles if r.permissions.administrator and not r.is_default()]
        via = f" (from **{', '.join(admin_roles[:3])}**)" if admin_roles else ""
        return False, (
            f"That member has the **Administrator** permission{via}. Discord never allows a timeout on anyone with "
            "Administrator, no matter how high my role is or whether I'm an admin. Turn Administrator off on that role "
            "in Server Settings → Roles (give it specific permissions instead) and the timeout will work."
        )
    return True, None


# ---------------------------------------------------------------------------
# Timeouts on members whose roles have Administrator.
# Discord refuses a timeout on anyone with the Administrator permission, so for those members the
# bot temporarily takes off the admin-granting roles, applies the timeout, then gives the roles
# back when the timeout ends (or on +unmute). The roles are saved in the database first, so a bot
# restart cannot lose them.
# ---------------------------------------------------------------------------
db.execute("""CREATE TABLE IF NOT EXISTS timeout_role_strip (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    role_ids TEXT NOT NULL,
    restore_at REAL NOT NULL,
    PRIMARY KEY (guild_id, user_id)
)""")
db.commit()


def admin_roles_to_strip(guild, member):
    """(roles, error). Roles granting Administrator that the bot is allowed to take off."""
    me = guild.me
    roles = [r for r in member.roles if r.permissions.administrator and not r.is_default()]
    if member.guild_permissions.administrator and not roles:
        return None, "Administrator comes from the @everyone role, which I can't take off."
    for r in roles:
        if r.managed:
            return None, f"**{r.name}** is a bot/integration role, so I can't remove it."
        if me is None or r.position >= me.top_role.position:
            return None, f"**{r.name}** is at or above my highest role, so I can't remove it. Move my bot role higher."
    return roles, None


async def restore_stripped_roles(guild, user_id, reason="Timeout ended - roles restored"):
    """Give back the roles taken off for a timeout. True when done (or nothing left to do)."""
    row = db.execute("SELECT role_ids FROM timeout_role_strip WHERE guild_id=? AND user_id=?",
                     (guild.id, user_id)).fetchone()
    if not row:
        return True
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except discord.NotFound:
            db.execute("DELETE FROM timeout_role_strip WHERE guild_id=? AND user_id=?", (guild.id, user_id))
            db.commit()
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False
    try:
        ids = json.loads(row[0])
    except Exception:
        ids = []
    roles = [guild.get_role(int(i)) for i in ids]
    roles = [r for r in roles if r is not None and r not in member.roles]
    try:
        if roles:
            await member.add_roles(*roles, reason=reason)
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not restore stripped roles for %s in guild %s", user_id, guild.id)
        asyncio.create_task(send_mod_log(
            guild, f"⚠️ **Could not give roles back**\nMember: <@{user_id}> (`{user_id}`)\n"
                   f"Roles: {', '.join(r.name for r in roles)}\nCheck my permissions and role position. I'll keep retrying."))
        return False
    db.execute("DELETE FROM timeout_role_strip WHERE guild_id=? AND user_id=?", (guild.id, user_id))
    db.commit()
    asyncio.create_task(send_mod_log(
        guild, f"♻️ **Roles restored after timeout**\nMember: <@{user_id}> (`{user_id}`)\n"
               f"Roles: {', '.join(r.name for r in roles) or 'none left to restore'}"))
    return True


_strip_loop_started = False


async def _strip_restore_loop():
    while True:
        try:
            now = time.time()
            for guild_id, user_id in db.execute(
                "SELECT guild_id, user_id FROM timeout_role_strip WHERE restore_at <= ?", (now,)
            ).fetchall():
                guild = bot.get_guild(int(guild_id))
                if guild is not None:
                    await restore_stripped_roles(guild, int(user_id))
        except Exception:
            logger.exception("strip restore loop error")
        await asyncio.sleep(20)


async def _strip_restore_on_ready():
    global _strip_loop_started
    if not _strip_loop_started:
        _strip_loop_started = True
        asyncio.create_task(_strip_restore_loop())


bot.add_listener(_strip_restore_on_ready, "on_ready")


# ---------------------------------------------------------------------------
# LONG MUTES: Discord timeouts max out at 28 days. For longer durations the bot
# stores the real end time and re-applies a 28-day timeout until that date.
# ---------------------------------------------------------------------------
DISCORD_TIMEOUT_MAX_SECONDS = 28 * 86400
MUTE_MAX_SECONDS = 10 * 365 * 86400  # 10 years hard cap

db.execute("""CREATE TABLE IF NOT EXISTS long_mutes (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    ends_at REAL NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (guild_id, user_id)
)""")
db.commit()


def long_mute_get(guild_id, user_id):
    row = db.execute(
        "SELECT ends_at, moderator_id, reason FROM long_mutes WHERE guild_id=? AND user_id=?",
        (guild_id, user_id),
    ).fetchone()
    return row


def long_mute_set(guild_id, user_id, moderator_id, reason, ends_at):
    db.execute(
        """INSERT INTO long_mutes(guild_id, user_id, moderator_id, reason, ends_at, created_at)
           VALUES(?,?,?,?,?,?)
           ON CONFLICT(guild_id, user_id) DO UPDATE SET
             moderator_id=excluded.moderator_id,
             reason=excluded.reason,
             ends_at=excluded.ends_at,
             created_at=excluded.created_at""",
        (guild_id, user_id, moderator_id, reason, float(ends_at), time.time()),
    )
    db.commit()


def long_mute_clear(guild_id, user_id):
    db.execute("DELETE FROM long_mutes WHERE guild_id=? AND user_id=?", (guild_id, user_id))
    db.commit()


def _mute_chunk_seconds(remaining):
    """How long to apply the next Discord timeout for (capped at 28 days)."""
    return max(60, min(int(remaining), DISCORD_TIMEOUT_MAX_SECONDS))


async def apply_timeout_chunk(guild, member, remaining_seconds, *, moderator, reason):
    """Apply (or refresh) a Discord timeout for up to 28 days of the remaining mute."""
    chunk = _mute_chunk_seconds(remaining_seconds)
    await member.timeout(timedelta(seconds=chunk), reason=f"{moderator}: {reason}")
    return chunk


_long_mute_loop_started = False


async def _long_mute_refresh_loop():
    """Keep long mutes active by re-applying 28-day timeouts until ends_at."""
    while True:
        try:
            now = time.time()
            # Drop expired long mutes and restore any stripped admin roles
            for guild_id, user_id in db.execute(
                "SELECT guild_id, user_id FROM long_mutes WHERE ends_at <= ?", (now,)
            ).fetchall():
                guild = bot.get_guild(int(guild_id))
                long_mute_clear(int(guild_id), int(user_id))
                if guild is not None:
                    member = guild.get_member(int(user_id))
                    if member is not None and member.timed_out_until:
                        try:
                            await member.timeout(None, reason="Long mute expired")
                        except (discord.Forbidden, discord.HTTPException):
                            pass
                    await restore_stripped_roles(guild, int(user_id), reason="Long mute expired - roles restored")
                    try:
                        await send_mod_log(
                            guild,
                            f"🔊 **Long mute expired**\nUser ID: `{user_id}`\nThey can speak again.",
                        )
                    except Exception:
                        pass

            for guild_id, user_id, ends_at, reason in db.execute(
                "SELECT guild_id, user_id, ends_at, reason FROM long_mutes WHERE ends_at > ?", (now,)
            ).fetchall():
                guild = bot.get_guild(int(guild_id))
                if guild is None:
                    continue
                member = guild.get_member(int(user_id))
                if member is None:
                    continue
                remaining = float(ends_at) - now
                if remaining < 60:
                    continue
                # Refresh when they are not timed out, or when the current timeout
                # ends more than ~2 days before the real mute end (so we don't leave gaps).
                need_refresh = False
                if not member.timed_out_until or member.timed_out_until <= discord.utils.utcnow():
                    need_refresh = True
                else:
                    current_end = member.timed_out_until.timestamp()
                    # Re-apply when under 2 days of timeout left, if mute continues past that
                    if current_end - now < 2 * 86400 and ends_at > current_end + 60:
                        need_refresh = True
                if not need_refresh:
                    continue
                try:
                    await apply_timeout_chunk(
                        guild, member, remaining,
                        moderator="Long mute refresh",
                        reason=reason or "Long mute",
                    )
                except (discord.Forbidden, discord.HTTPException):
                    logger.exception(
                        "Could not refresh long mute for %s in guild %s", user_id, guild_id
                    )
        except Exception:
            logger.exception("long mute refresh loop error")
        await asyncio.sleep(120)


async def _long_mute_on_ready():
    global _long_mute_loop_started
    if not _long_mute_loop_started:
        _long_mute_loop_started = True
        asyncio.create_task(_long_mute_refresh_loop())


bot.add_listener(_long_mute_on_ready, "on_ready")


@bot.command(name="mute", aliases=["tempmute", "timeout"])
@require_perm1()
async def mute(ctx, member: FlexibleMember, duration: str, *, reason="No reason provided"):
    """Mute / timeout a member. Supports minutes up to years (e.g. `10m`, `7d`, `1y`, `5years`).

    Discord only allows a single timeout of up to 28 days, so longer mutes are stored
    in the database and automatically refreshed until the real end time.
    """
    if not isinstance(member, discord.Member):
        return await ctx.send("I couldn't find that member in this server. Please mention them or use their server member ID.")
    try:
        total_seconds = parse_duration_seconds(duration)
    except ValueError:
        return await ctx.send(
            "Invalid duration. Examples: `10` (10 minutes), `30m`, `1h`, `7d`, `2w`, `3mo`, `1y`, `5years` "
            f"(min **1 minute**, max **{MUTE_MAX_SECONDS // 31536000} years**)."
        )
    if total_seconds < 60 or total_seconds > MUTE_MAX_SECONDS:
        return await ctx.send(
            f"Mute length must be between **1 minute and {MUTE_MAX_SECONDS // 31536000} years**."
        )
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can't mute that member because of staff-rank protection.")
    bot_ok, bot_error = bot_can_timeout_member(ctx.guild, member, allow_admin=True)
    if not bot_ok:
        return await ctx.send(f"❌ Mute not applied: {bot_error}")
    duration_label = format_duration_label(total_seconds)
    ends_at = time.time() + total_seconds
    is_long = total_seconds > DISCORD_TIMEOUT_MAX_SECONDS
    chunk_seconds = _mute_chunk_seconds(total_seconds)
    stripped = []
    if member.guild_permissions.administrator:
        stripped, strip_error = admin_roles_to_strip(ctx.guild, member)
        if strip_error:
            return await ctx.send(f"❌ Mute not applied: {strip_error}")
        # save first so the roles can never be lost, then take them off
        db.execute(
            "INSERT OR REPLACE INTO timeout_role_strip(guild_id,user_id,role_ids,restore_at) VALUES(?,?,?,?)",
            (ctx.guild.id, member.id, json.dumps([r.id for r in stripped]), ends_at + 5),
        )
        db.commit()
        try:
            await member.remove_roles(*stripped, reason=f"Mute by {ctx.author} (Administrator roles paused)")
        except (discord.Forbidden, discord.HTTPException):
            db.execute("DELETE FROM timeout_role_strip WHERE guild_id=? AND user_id=?", (ctx.guild.id, member.id))
            db.commit()
            return await ctx.send("❌ I couldn't take the Administrator role off them, so the mute wasn't applied.")
    try:
        await member.timeout(timedelta(seconds=chunk_seconds), reason=f"{ctx.author}: {reason}")
    except discord.Forbidden:
        if stripped:
            await restore_stripped_roles(ctx.guild, member.id, reason="Mute failed - roles restored")
        return await ctx.send(
            "❌ Discord denied the timeout. My role is above theirs, so the usual cause is that they "
            "(or one of their roles) have the **Administrator** permission, which Discord never lets "
            "anyone time out. Check Server Settings → Roles. Otherwise confirm I have **Timeout Members**."
        )
    except discord.HTTPException as exc:
        logger.exception("Discord HTTP error applying timeout")
        if stripped:
            await restore_stripped_roles(ctx.guild, member.id, reason="Mute failed - roles restored")
        return await ctx.send(f"❌ Discord couldn't apply the mute (HTTP error {exc.status}). Please try again.")

    if is_long:
        long_mute_set(ctx.guild.id, member.id, ctx.author.id, reason, ends_at)
    else:
        long_mute_clear(ctx.guild.id, member.id)

    details = f"Duration: {duration_label}"
    if is_long:
        details += f" | Long mute until <t:{int(ends_at)}:f> (auto-refreshed every 28 days)"
    if stripped:
        details += f" | Admin roles paused: {', '.join(r.name for r in stripped)}"
    sanction_id = record_sanction(ctx.guild.id, member.id, ctx.author.id, "Timeout", reason, details=details)
    dm_msg = await dm_mod_action(
        member, action="Timeout (mute)", moderator=ctx.author, reason=reason,
        guild=ctx.guild, case_id=sanction_id, duration=duration_label,
    )
    extra = [("Duration", f"**{duration_label}**", True), dm_status_field(dm_msg)]
    if is_long:
        extra.append(("Full mute ends", f"<t:{int(ends_at)}:f> · <t:{int(ends_at)}:R>", False))
        extra.append(
            ("Note", "Discord max timeout is 28 days — this mute is stored and will keep being refreshed until then.", False),
        )
    if stripped:
        extra.append(("Roles paused", ", ".join(r.name for r in stripped) + " (returned when it ends)", False))
    panel = build_mod_action_embed(
        action_title="Mute applied",
        member_display=f"{member.mention}\n`{member.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=extra,
        color=WARN_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"⏳ **Mute**\nUser: {member} (`{member.id}`)\nDuration: {duration_label}"
        + (f" (long mute ends <t:{int(ends_at)}:f>)" if is_long else "")
        + f"\nModerator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}"
    ))


@bot.command(name="unmute", aliases=["untimeout"])
@require_perm1()
async def unmute(ctx, member: FlexibleMember):
    if not isinstance(member, discord.Member):
        return await ctx.send("I couldn't find that member in this server. Please mention them or use their server member ID.")
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can't unmute that member because of staff-rank protection.")
    bot_ok, bot_error = bot_can_timeout_member(ctx.guild, member, allow_admin=True)
    had_long = long_mute_get(ctx.guild.id, member.id) is not None
    long_mute_clear(ctx.guild.id, member.id)
    # Removing a timeout can be allowed even if the target is above the bot's role;
    # Discord's API may still enforce hierarchy, so attempt it and report failures.
    try:
        await member.timeout(None, reason=f"Timeout removed by {ctx.author}")
    except discord.Forbidden:
        return await ctx.send("❌ Discord denied unmute. Check my permissions and role hierarchy. " + (bot_error or ""))
    except discord.HTTPException as exc:
        logger.exception("Discord HTTP error removing timeout")
        return await ctx.send(f"❌ Discord couldn't remove the timeout (HTTP error {exc.status}). Please try again.")
    await restore_stripped_roles(ctx.guild, member.id, reason=f"Timeout removed by {ctx.author} - roles restored")
    dm_msg = await dm_mod_action(
        member, action="Timeout lifted", moderator=ctx.author,
        reason="Your timeout was removed - you can speak again.",
        guild=ctx.guild, color=SUCCESS_COLOR,
    )
    panel = build_mod_action_embed(
        action_title="Timeout lifted",
        member_display=f"{member.mention}\n`{member.id}`",
        reason="Timeout removed - they can speak again."
        + (" (long mute cancelled)" if had_long else ""),
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        extra_fields=[dm_status_field(dm_msg)],
        color=SUCCESS_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"🔊 **Timeout removed**\nUser: {member} (`{member.id}`)\nModerator: {ctx.author} (`{ctx.author.id}`)"
        + ("\nLong mute entry cleared." if had_long else ""),
    )



# ---------------------------------------------------------------------------
# VC LOCKS: while a +vcmute / +vcdeafen is active, the bot re-applies it if anyone
# (the user, another mod, a Discord right-click) removes it, or if the user leaves
# and rejoins VC. It only stops when +vcunmute / +vcundeafen is used or the timer ends.
# Stored in the database so a bot restart doesn't lose it.
# ---------------------------------------------------------------------------
db.execute("""CREATE TABLE IF NOT EXISTS vc_locks (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    expires_at REAL,
    PRIMARY KEY (guild_id, user_id, kind)
)""")
db.commit()


def vc_lock_set(guild_id, user_id, kind, seconds=None):
    expires = (time.time() + seconds) if seconds else None
    db.execute(
        "INSERT OR REPLACE INTO vc_locks (guild_id, user_id, kind, expires_at) VALUES (?, ?, ?, ?)",
        (guild_id, user_id, kind, expires),
    )
    db.commit()


def vc_lock_clear(guild_id, user_id, kind):
    db.execute("DELETE FROM vc_locks WHERE guild_id=? AND user_id=? AND kind=?", (guild_id, user_id, kind))
    db.commit()


def vc_lock_get(guild_id, user_id):
    """{'mute': expires_at|None, 'deafen': expires_at|None} for active locks."""
    rows = db.execute(
        "SELECT kind, expires_at FROM vc_locks WHERE guild_id=? AND user_id=?", (guild_id, user_id)
    ).fetchall()
    return {k: e for k, e in rows}


async def _schedule_vc_lift(guild, user_id, kind, seconds, moderator):
    """After `seconds`, clear server mute or deafen on the member."""
    key = (guild.id, user_id, kind)
    old = temp_vc_tasks.pop(key, None)
    if old and not old.done():
        old.cancel()

    async def _lift():
        try:
            await asyncio.sleep(seconds)
            member = guild.get_member(user_id)
            if member is None:
                try:
                    member = await guild.fetch_member(user_id)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    return
            vc_lock_clear(guild.id, user_id, kind)
            kwargs = {"mute": False} if kind == "mute" else {"deafen": False}
            await member.edit(**kwargs, reason="Temporary VC restriction expired")
            label = "unmute" if kind == "mute" else "undeafen"
            await send_mod_log(
                guild,
                f"🔊 **VC {label} (timer)**\nUser: {member} (`{member.id}`)\n"
                f"Original mod: {moderator}",
            )
        except asyncio.CancelledError:
            return
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Failed to auto-%s user %s", kind, user_id)
        finally:
            temp_vc_tasks.pop(key, None)

    temp_vc_tasks[key] = asyncio.create_task(_lift())


@bot.command(name="vcmute", aliases=["voicemute", "servermute"])
@commands.guild_only()
@require_staff_rank(4)
async def vcmute(ctx, member: FlexibleMember = None, duration: str = None, *, reason="No reason provided"):
    """Server-mute someone in VC. Optional time: +vcmute @user 10m / 30s / 10 secs"""
    if member is None:
        return await ctx.send(
            f"Usage: `{PREFIX}vcmute @user [time] [reason]`\n"
            f"Or reply to them: `{PREFIX}vcmute [time] [reason]`\n"
            f"Time is optional (e.g. `30s`, `10 secs`, `10m`, `1h`). No time = stays muted until unmuted."
        )
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t VC mute that member because of role hierarchy.")

    seconds, reason = parse_vc_duration_arg(duration, reason)
    if seconds is not None and (seconds < 1 or seconds > 28 * 86400):
        return await ctx.send("VC mute timer must be between **1 second and 28 days**.")

    try:
        await member.edit(mute=True, reason=f"{ctx.author}: {reason}")
    except discord.Forbidden:
        return await ctx.send("I can’t server-mute them. I need **Mute Members** and a higher role.")
    except discord.HTTPException:
        logger.exception("vcmute failed for %s", member.id)
        return await ctx.send("Discord couldn’t apply the VC mute. Are they in the server?")

    vc_lock_set(ctx.guild.id, member.id, "mute", seconds)
    if seconds:
        await _schedule_vc_lift(ctx.guild, member.id, "mute", seconds, str(ctx.author))
        label = format_duration_label(seconds)
        extras = [("Duration", f"**{label}**", True)]
    else:
        key = (ctx.guild.id, member.id, "mute")
        old = temp_vc_tasks.pop(key, None)
        if old and not old.done():
            old.cancel()
        label = "until unmuted"
        extras = [("Duration", "**Permanent**", True)]
    dm_msg = await dm_mod_action(member, action="Voice mute", moderator=ctx.author, reason=reason,
                                 guild=ctx.guild, duration=("Until unmuted" if not seconds else label))
    extras.append(dm_status_field(dm_msg))
    panel = build_mod_action_embed(
        action_title="VC mute",
        member_display=f"{member.mention}\n`{member.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        extra_fields=extras,
        color=WARN_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"🔇 **VC mute**\nUser: {member} (`{member.id}`)\nDuration: {label}\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}",
    )


@bot.command(name="vcunmute", aliases=["voiceunmute", "serverunmute"])
@commands.guild_only()
@require_staff_rank(4)
async def vcunmute(ctx, member: FlexibleMember = None):
    if member is None:
        return await ctx.send(f"Usage: `{PREFIX}vcunmute @user` (or reply to them).")
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t VC unmute that member because of role hierarchy.")
    key = (ctx.guild.id, member.id, "mute")
    old = temp_vc_tasks.pop(key, None)
    if old and not old.done():
        old.cancel()
    vc_lock_clear(ctx.guild.id, member.id, "mute")
    try:
        await member.edit(mute=False, reason=f"VC unmute by {ctx.author}")
    except discord.Forbidden:
        return await ctx.send("I can’t unmute them. I need **Mute Members** and a higher role.")
    except discord.HTTPException:
        return await ctx.send("Discord couldn’t unmute them.")
    dm_msg = await dm_mod_action(member, action="Voice unmute", moderator=ctx.author,
                                 reason="Your server voice mute was removed.",
                                 guild=ctx.guild, color=SUCCESS_COLOR)
    panel = build_mod_action_embed(
        action_title="VC unmute",
        member_display=f"{member.mention}\n`{member.id}`",
        reason="Server mute removed.",
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        extra_fields=[dm_status_field(dm_msg)],
        color=SUCCESS_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"🔊 **VC unmute**\nUser: {member} (`{member.id}`)\nModerator: {ctx.author} (`{ctx.author.id}`)",
    )


@bot.command(name="vcdeafen", aliases=["vcdeaf", "voicedeafen", "serverdeafen"])
@commands.guild_only()
@require_staff_rank(4)
async def vcdeafen(ctx, member: FlexibleMember = None, duration: str = None, *, reason="No reason provided"):
    """Server-deafen someone in VC. Optional time: +vcdeafen @user 10m / 30s / 10 secs"""
    if member is None:
        return await ctx.send(
            f"Usage: `{PREFIX}vcdeafen @user [time] [reason]`\n"
            f"Or reply to them: `{PREFIX}vcdeafen [time] [reason]`\n"
            f"Time is optional (e.g. `30s`, `10 secs`, `10m`, `1h`). No time = stays deafened until undeafened."
        )
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t VC deafen that member because of role hierarchy.")

    seconds, reason = parse_vc_duration_arg(duration, reason)
    if seconds is not None and (seconds < 1 or seconds > 28 * 86400):
        return await ctx.send("VC deafen timer must be between **1 second and 28 days**.")

    try:
        await member.edit(deafen=True, reason=f"{ctx.author}: {reason}")
    except discord.Forbidden:
        return await ctx.send("I can’t server-deafen them. I need **Deafen Members** and a higher role.")
    except discord.HTTPException:
        logger.exception("vcdeafen failed for %s", member.id)
        return await ctx.send("Discord couldn’t apply the VC deafen. Are they in the server?")

    vc_lock_set(ctx.guild.id, member.id, "deafen", seconds)
    if seconds:
        await _schedule_vc_lift(ctx.guild, member.id, "deafen", seconds, str(ctx.author))
        label = format_duration_label(seconds)
        extras = [("Duration", f"**{label}**", True)]
    else:
        key = (ctx.guild.id, member.id, "deafen")
        old = temp_vc_tasks.pop(key, None)
        if old and not old.done():
            old.cancel()
        label = "until undeafened"
        extras = [("Duration", "**Permanent**", True)]
    dm_msg = await dm_mod_action(member, action="Voice deafen", moderator=ctx.author, reason=reason,
                                 guild=ctx.guild, duration=("Until undeafened" if not seconds else label))
    extras.append(dm_status_field(dm_msg))
    panel = build_mod_action_embed(
        action_title="VC deafen",
        member_display=f"{member.mention}\n`{member.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        extra_fields=extras,
        color=WARN_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"🔇 **VC deafen**\nUser: {member} (`{member.id}`)\nDuration: {label}\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}",
    )


@bot.command(name="vcundeafen", aliases=["vcundeaf", "voiceundeafen", "serverundeafen"])
@commands.guild_only()
@require_staff_rank(4)
async def vcundeafen(ctx, member: FlexibleMember = None):
    if member is None:
        return await ctx.send(f"Usage: `{PREFIX}vcundeafen @user` (or reply to them).")
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t VC undeafen that member because of role hierarchy.")
    key = (ctx.guild.id, member.id, "deafen")
    old = temp_vc_tasks.pop(key, None)
    if old and not old.done():
        old.cancel()
    vc_lock_clear(ctx.guild.id, member.id, "deafen")
    try:
        await member.edit(deafen=False, reason=f"VC undeafen by {ctx.author}")
    except discord.Forbidden:
        return await ctx.send("I can’t undeafen them. I need **Deafen Members** and a higher role.")
    except discord.HTTPException:
        return await ctx.send("Discord couldn’t undeafen them.")
    dm_msg = await dm_mod_action(member, action="Voice undeafen", moderator=ctx.author,
                                 reason="Your server voice deafen was removed.",
                                 guild=ctx.guild, color=SUCCESS_COLOR)
    panel = build_mod_action_embed(
        action_title="VC undeafen",
        member_display=f"{member.mention}\n`{member.id}`",
        reason="Server deafen removed.",
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        extra_fields=[dm_status_field(dm_msg)],
        color=SUCCESS_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"🔊 **VC undeafen**\nUser: {member} (`{member.id}`)\nModerator: {ctx.author} (`{ctx.author.id}`)",
    )



async def _vc_lock_listener(member, before, after):
    """Re-apply server mute/deafen if someone removed it while the lock is active."""
    try:
        if member.bot or after.channel is None:
            return
        locks = vc_lock_get(member.guild.id, member.id)
        if not locks:
            return
        now = time.time()
        edit = {}
        for kind, expires in locks.items():
            if expires is not None and now >= expires:
                # Timer ran out (e.g. bot was offline) -> release it.
                vc_lock_clear(member.guild.id, member.id, kind)
                if kind == "mute" and after.mute:
                    edit["mute"] = False
                if kind == "deafen" and after.deaf:
                    edit["deafen"] = False
                continue
            if kind == "mute" and not after.mute:
                edit["mute"] = True
            elif kind == "deafen" and not after.deaf:
                edit["deafen"] = True
        if edit:
            await member.edit(**edit, reason="VC lock active - re-applying (use the unmute/undeafen command to remove)")
    except (discord.Forbidden, discord.NotFound):
        pass
    except discord.HTTPException:
        logger.exception("vc lock re-apply failed for %s", member.id)


bot.add_listener(_vc_lock_listener, "on_voice_state_update")


async def _vc_lock_resume_timers():
    """After a restart, re-create the auto-lift timers for timed VC locks."""
    rows = db.execute("SELECT guild_id, user_id, kind, expires_at FROM vc_locks WHERE expires_at IS NOT NULL").fetchall()
    for gid, uid, kind, expires in rows:
        guild = bot.get_guild(gid)
        if guild is None or (gid, uid, kind) in temp_vc_tasks:
            continue
        await _schedule_vc_lift(guild, uid, kind, max(1, expires - time.time()), "bot restart")


bot.add_listener(_vc_lock_resume_timers, "on_ready")

@bot.command()
@require_ban()
async def ban(ctx, target_input: str, *, reason="No reason provided"):
    # normal server ban - kicks them out and keeps them out
    dm_msg = None
    try:
        member = await resolve_member_arg(ctx, target_input)
        if not can_moderate_target(ctx, member):
            return await ctx.send("You can’t ban that member because of role hierarchy.")
        # DM first: once banned they usually can't be reached any more.
        dm_msg = await dm_mod_action(member, action="Ban", moderator=ctx.author, reason=reason,
                                     guild=ctx.guild, color=ERROR_COLOR)
        try:
            await member.ban(reason=f"{ctx.author}: {reason}")
        except (discord.Forbidden, discord.HTTPException):
            await _undo_dm(dm_msg)
            raise
        target_id = member.id
        target_label = str(member)
    except commands.BadArgument:
        cleaned = re.sub(r"^[<@!]+|[>]+$", "", str(target_input).strip())
        if not cleaned.isdigit():
            # try resolving as a user (username / id) so it works offline too
            try:
                user = await resolve_user_arg(ctx, target_input)
                target_id = user.id
                target_label = str(user)
                dm_msg = await dm_mod_action(user, action="Ban", moderator=ctx.author, reason=reason,
                                             guild=ctx.guild, color=ERROR_COLOR)
                try:
                    await ctx.guild.ban(discord.Object(id=target_id), reason=f"{ctx.author}: {reason}")
                except (discord.Forbidden, discord.HTTPException):
                    await _undo_dm(dm_msg)
                    raise
            except commands.BadArgument:
                return await ctx.send(f"Couldn’t find that user. Use a mention, ID, or exact username.")
        else:
            target_id = int(cleaned)
            try:
                fetched = await bot.fetch_user(target_id)
                target_label = f"{fetched} (`{target_id}`)"
            except (discord.NotFound, discord.HTTPException):
                target_label = f"User `{target_id}`"
            dm_msg = await dm_mod_action(discord.Object(id=target_id), action="Ban", moderator=ctx.author,
                                         reason=reason, guild=ctx.guild, color=ERROR_COLOR)
            try:
                await ctx.guild.ban(discord.Object(id=target_id), reason=f"{ctx.author}: {reason}")
            except (discord.Forbidden, discord.HTTPException):
                await _undo_dm(dm_msg)
                raise
    sanction_id = record_sanction(ctx.guild.id, target_id, ctx.author.id, "Ban", reason)
    clear_temp_ban(ctx.guild.id, target_id)  # a permanent ban cancels any pending auto-unban
    panel = build_mod_action_embed(
        action_title="Member banned",
        member_display=f"{target_label}\n`{target_id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=[dm_status_field(dm_msg)],
        color=ERROR_COLOR,
    )
    await ctx.send(embed=panel)
    await send_mod_log(ctx.guild, f"🔨 **Ban**\nUser: {target_label} (`{target_id}`)\nModerator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}")


@bot.command()
@require_ban()
async def unban(ctx, user_id: int, *, reason="No reason provided"):
    try:
        user = await bot.fetch_user(user_id)
        await ctx.guild.unban(user, reason=f"{ctx.author}: {reason}")
    except discord.NotFound:
        return await ctx.send("I couldn’t find an active ban for that ID. Check the ID and try again.")
    clear_temp_ban(ctx.guild.id, user.id)
    dm_msg = await dm_mod_action(user, action="Unban", moderator=ctx.author, reason=reason,
                                 guild=ctx.guild, color=SUCCESS_COLOR)
    panel = build_mod_action_embed(
        action_title="Member unbanned",
        member_display=f"{user}\n`{user.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        extra_fields=[dm_status_field(dm_msg)],
        color=SUCCESS_COLOR,
    )
    await ctx.send(embed=panel)
    await send_mod_log(ctx.guild, f"♻️ **Unban**\nUser: {user} (`{user.id}`)\nModerator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}")


@bot.command(name="softban")
@require_staff_rank(5)
async def softban(ctx, member: FlexibleMember, *, reason="No reason provided"):
    """Ban then immediately unban to purge recent messages (1 day of history). Perm 5+ only."""
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t softban that member because of role hierarchy.")
    reason = (reason or "No reason provided").strip()[:900] or "No reason provided"
    target_id = member.id
    target_label = str(member)
    # DM first: they're removed from the server, so DMing afterwards often fails.
    dm_msg = await dm_mod_action(member, action="Softban", moderator=ctx.author, reason=reason,
                                 guild=ctx.guild,
                                 note="You were removed from the server and your recent messages were purged. "
                                      "You are free to rejoin.")
    try:
        await member.ban(reason=f"Softban by {ctx.author}: {reason}", delete_message_days=1)
        await ctx.guild.unban(discord.Object(id=target_id), reason=f"Softban complete by {ctx.author}")
    except discord.Forbidden:
        await _undo_dm(dm_msg)
        return await ctx.send("I don’t have permission to ban/unban that member. Check Ban Members and role order.")
    except discord.HTTPException:
        await _undo_dm(dm_msg)
        logger.exception("Softban failed for %s", target_id)
        return await ctx.send("Discord blocked the softban. They may already be banned, or something else went wrong.")
    sanction_id = record_sanction(ctx.guild.id, target_id, ctx.author.id, "Softban", reason,
                                  details="Ban + unban; 1 day of messages purged")
    panel = build_mod_action_embed(
        action_title="Member softbanned",
        member_display=f"{target_label}\n`{target_id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=[("Effect", "Kicked + recent messages purged (1 day)", False), dm_status_field(dm_msg)],
        color=WARN_COLOR,
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"🧼 **Softban**\nUser: {target_label} (`{target_id}`)\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}",
    )


@bot.command()
@require_admin_actions()
async def kick(ctx, member: FlexibleMember, *, reason="No reason provided"):
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t kick that member because of role hierarchy.")
    # DM first: once kicked they usually can't be reached any more.
    dm_msg = await dm_mod_action(member, action="Kick", moderator=ctx.author, reason=reason,
                                 guild=ctx.guild)
    try:
        await member.kick(reason=f"{ctx.author}: {reason}")
    except (discord.Forbidden, discord.HTTPException):
        await _undo_dm(dm_msg)
        raise
    sanction_id = record_sanction(ctx.guild.id, member.id, ctx.author.id, "Kick", reason)
    panel = build_mod_action_embed(
        action_title="Member kicked",
        member_display=f"{member.mention}\n`{member.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=[dm_status_field(dm_msg)],
        color=WARN_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(ctx.guild, f"👢 **Kick**\nUser: {member} (`{member.id}`)\nModerator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}")


@bot.command(name="bl", aliases=["blacklist"])
@require_owner_actions()
async def blacklist_user(ctx, user: FlexibleUser, *, reason="Blacklisted"):
    # blacklist = permanent ban + mark in the db so they get re-banned if they sneak back
    reason = (reason or "Blacklisted").strip()[:900] or "Blacklisted"
    ban_reason = f"Blacklisted: {reason}"

    # DM first: once banned they usually can't be reached any more.
    dm_msg = await dm_mod_action(user, action="Blacklist (permanent ban)", moderator=ctx.author,
                                 reason=reason, guild=ctx.guild, color=ERROR_COLOR)

    # ban them from the server if they're in it (or by id if not)
    member = ctx.guild.get_member(user.id)
    try:
        if member is not None:
            if not can_moderate_target(ctx, member) and ctx.author.id != ctx.guild.owner_id:
                await _undo_dm(dm_msg)
                return await ctx.send("You can’t blacklist that member because of role hierarchy.")
            await member.ban(reason=f"{ctx.author}: {ban_reason}")
        else:
            await ctx.guild.ban(discord.Object(id=user.id), reason=f"{ctx.author}: {ban_reason}")
    except discord.Forbidden:
        await _undo_dm(dm_msg)
        return await ctx.send("I don’t have permission to ban that user. Check my role is above theirs and I have Ban Members.")
    except discord.HTTPException:
        await _undo_dm(dm_msg)
        logger.exception("Failed to ban user %s during blacklist", user.id)
        return await ctx.send("Discord blocked the ban. They might already be banned, or something else went wrong.")

    db.execute(
        "INSERT OR REPLACE INTO blacklist(guild_id,user_id,moderator_id,reason) VALUES(?,?,?,?)",
        (ctx.guild.id, user.id, ctx.author.id, reason),
    )
    db.commit()
    sanction_id = record_sanction(ctx.guild.id, user.id, ctx.author.id, "Blacklist", reason)
    clear_temp_ban(ctx.guild.id, user.id)  # never auto-unban a blacklisted user
    panel = build_mod_action_embed(
        action_title="RNG  /  BLACKLIST",
        member_display=f"{user}\n`{user.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=[("Action", "Blacklisted + banned from the server", False), dm_status_field(dm_msg)],
        color=ERROR_COLOR,
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"⛔ **Blacklist + Ban**\nUser: {user} (`{user.id}`)\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}",
    )


@bot.command(name="unbl", aliases=["unblacklist"])
@require_owner_actions()
async def unblacklist_user(ctx, user_id: int, *, reason="Removed from blacklist"):
    cursor = db.execute(
        "DELETE FROM blacklist WHERE guild_id=? AND user_id=?",
        (ctx.guild.id, user_id),
    )
    db.commit()
    if cursor.rowcount == 0:
        return await ctx.send("That user isn’t on the blacklist.")

    # also unban so they can actually come back
    try:
        user = await bot.fetch_user(user_id)
        await ctx.guild.unban(user, reason=f"{ctx.author}: {reason}")
        label = str(user)
    except discord.NotFound:
        label = f"User `{user_id}`"
    except (discord.Forbidden, discord.HTTPException):
        label = f"User `{user_id}`"
        await ctx.send(
            f"✅ Removed `{user_id}` from the blacklist, but I couldn’t unban them "
            f"(maybe they weren’t banned, or I’m missing permission)."
        )
        await send_mod_log(
            ctx.guild,
            f"✅ **Blacklist removal** (unban failed)\nUser ID: `{user_id}`\n"
            f"Moderator: {ctx.author} (`{ctx.author.id}`)",
        )
        return

    dm_msg = await dm_mod_action(user, action="Blacklist removed + unbanned", moderator=ctx.author,
                                 reason=reason, guild=ctx.guild, color=SUCCESS_COLOR)
    await ctx.send(f"✅ **{label}** removed from the blacklist and unbanned. "
                   f"{'(User DMed.)' if dm_msg else '(Couldn’t DM them.)'}")
    await send_mod_log(
        ctx.guild,
        f"✅ **Blacklist removal + Unban**\nUser: {label} (`{user_id}`)\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}",
    )


@bot.command(name="sanctions", aliases=["cases", "history"])
@require_staff_rank(1)  # Trial Moderator+
async def sanctions(ctx, user: FlexibleUser):
    rows = db.execute(
        """SELECT id, sanction_type, reason, details, moderator_id, created_at
           FROM sanctions WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 25""",
        (ctx.guild.id, user.id),
    ).fetchall()
    embed = discord.Embed(
        title="RNG  /  SANCTION HISTORY",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(name=str(user), icon_url=getattr(getattr(user, "display_avatar", None), "url", None))
    embed.description = f"{getattr(user, 'mention', user)} · `{user.id}`"
    if not rows:
        embed.add_field(name="Records", value="No sanctions on file.", inline=False)
    else:
        lines = []
        for case_id, kind, reason, details, moderator_id, created_at in rows:
            safe = discord.utils.escape_markdown(
                discord.utils.escape_mentions(reason or "No reason")
            )
            if len(safe) > 100:
                safe = safe[:97] + "..."
            extra = f" · {details}" if details else ""
            lines.append(
                f"`#{case_id}` **{kind}** - {safe}{extra}\n"
                f"┗ <@{moderator_id}> · `{created_at}`"
            )
        embed.add_field(
            name=f"{len(rows)} shown (newest first)",
            value="\n".join(lines)[:1024],
            inline=False,
        )
    embed.set_footer(text=f"Random RNG Game  ·  {PREFIX}del sanction <id>")
    await ctx.send(embed=embed)


@bot.command(name="del", aliases=["delsanction", "deletesanction"])
@require_staff_rank(2)  # Senior Moderator+
async def delete_sanction(ctx, *, args: str = ""):
    """Delete a sanction from +sanctions. Supports:
    - +del sanction <sanction_id> [reason]
    - +del sanction @user <sanction_id> [reason]
    - +del sanction @user #<position_in_list> [reason]
    - +del sanction @user all [reason] / +del sanction all @user [reason]
    - +delsanction <sanction_id> [reason] or +delsanction @user <sanction_id> [reason]
    """
    tokens = args.split()
    invoked = (ctx.invoked_with or "del").lower()
    if invoked == "del":
        if not tokens or tokens[0].lower() not in {"sanction", "sanctions", "case", "cases"}:
            return await ctx.send(
                f"Usage: `{PREFIX}del sanction <sanction_id> [reason]` or `{PREFIX}del sanction @user <sanction_id> [reason]`."
            )
        tokens = tokens[1:]
    elif tokens and tokens[0].lower() in {"sanction", "sanctions", "case", "cases"}:
        tokens = tokens[1:]

    if not tokens:
        return await ctx.send(
            f"Usage: `{PREFIX}del sanction <sanction_id> [reason]` or `{PREFIX}del sanction @user <sanction_id> [reason]`."
        )

    target_user = None
    user_match = re.fullmatch(r"<@!?(\d+)>", tokens[0])
    if user_match:
        uid = int(user_match.group(1))
        try:
            target_user = ctx.guild.get_member(uid) or await bot.fetch_user(uid)
            tokens = tokens[1:]
        except discord.NotFound:
            return await ctx.send("I couldn’t find that user. Check the mention or user ID.")
    elif tokens[0].isdigit() and len(tokens[0]) >= 15:
        uid = int(tokens[0])
        try:
            target_user = ctx.guild.get_member(uid) or await bot.fetch_user(uid)
            tokens = tokens[1:]
        except discord.NotFound:
            return await ctx.send("I couldn’t find a user with that ID.")

    if not tokens:
        return await ctx.send(
            f"Please include the sanction ID (or `all`) to delete. Example: `{PREFIX}del sanction @user 2` or `{PREFIX}del sanction 2`."
        )

    if tokens[0].lower() == "all":
        tokens = tokens[1:]
        if target_user is None and tokens:
            m2 = re.fullmatch(r"<@!?(\d+)>", tokens[0])
            if m2:
                uid = int(m2.group(1))
                try:
                    target_user = ctx.guild.get_member(uid) or await bot.fetch_user(uid)
                    tokens = tokens[1:]
                except discord.NotFound:
                    return await ctx.send("I couldn’t find that user.")
            elif tokens[0].isdigit() and len(tokens[0]) >= 15:
                uid = int(tokens[0])
                try:
                    target_user = ctx.guild.get_member(uid) or await bot.fetch_user(uid)
                    tokens = tokens[1:]
                except discord.NotFound:
                    return await ctx.send("I couldn’t find a user with that ID.")
        if target_user is None:
            return await ctx.send(f"Specify which member's sanctions to clear: `{PREFIX}del sanction @user all [reason]`.")
        reason = " ".join(tokens).strip() or "No reason provided"
        rows = db.execute(
            "SELECT id, sanction_type, source_warning_id FROM sanctions WHERE guild_id=? AND user_id=?",
            (ctx.guild.id, target_user.id),
        ).fetchall()
        if not rows:
            return await ctx.send(f"📋 **{target_user}** (`{target_user.id}`) has no sanctions to delete.")
        warning_ids = [r[2] for r in rows if (r[1] or "").lower() == "warn" and r[2] is not None]
        if warning_ids:
            placeholders = ",".join("?" for _ in warning_ids)
            db.execute(f"DELETE FROM warnings WHERE guild_id=? AND id IN ({placeholders})", (ctx.guild.id, *warning_ids))
        db.execute("DELETE FROM sanctions WHERE guild_id=? AND user_id=?", (ctx.guild.id, target_user.id))
        db.execute("DELETE FROM blacklist WHERE guild_id=? AND user_id=?", (ctx.guild.id, target_user.id))
        db.commit()
        await ctx.send(f"✅ Deleted all **{len(rows)}** sanction(s) for **{target_user}** (`{target_user.id}`).")
        asyncio.create_task(send_mod_log(
            ctx.guild,
            f"🧹 **All sanctions deleted**\nUser: {target_user} (`{target_user.id}`)\n"
            f"Count: **{len(rows)}**\nDeleted by: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}"
        ))
        return

    raw_id = tokens[0].lstrip("#")
    if not raw_id.isdigit():
        return await ctx.send(
            f"Invalid sanction ID `{discord.utils.escape_markdown(tokens[0])}`. Use a case number like `1` or `#1`."
        )
    sanction_id = int(raw_id)
    reason = " ".join(tokens[1:]).strip() or "No reason provided"

    if target_user is not None:
        row = db.execute(
            """SELECT id, user_id, sanction_type, reason, source_warning_id
               FROM sanctions WHERE guild_id=? AND user_id=? AND id=?""",
            (ctx.guild.id, target_user.id, sanction_id),
        ).fetchone()
        if row is None and sanction_id >= 1:
            user_rows = db.execute(
                """SELECT id, user_id, sanction_type, reason, source_warning_id
                   FROM sanctions WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 25""",
                (ctx.guild.id, target_user.id),
            ).fetchall()
            if sanction_id <= len(user_rows):
                row = user_rows[sanction_id - 1]
    else:
        row = db.execute(
            """SELECT id, user_id, sanction_type, reason, source_warning_id
               FROM sanctions WHERE guild_id=? AND id=?""",
            (ctx.guild.id, sanction_id),
        ).fetchone()

    if row is None:
        return await ctx.send("That sanction ID doesn’t match anything in the records. Check `+sanctions @user` and try again.")

    actual_id, user_id, sanction_type, original_reason, warning_id = row
    db.execute("DELETE FROM sanctions WHERE guild_id=? AND id=?", (ctx.guild.id, actual_id))
    if (sanction_type or "").lower() == "warn" and warning_id is not None:
        db.execute("DELETE FROM warnings WHERE guild_id=? AND id=?", (ctx.guild.id, warning_id))
    if (sanction_type or "").lower() == "blacklist":
        remaining_bl = db.execute(
            "SELECT 1 FROM sanctions WHERE guild_id=? AND user_id=? AND LOWER(sanction_type)='blacklist'",
            (ctx.guild.id, user_id),
        ).fetchone()
        if not remaining_bl:
            db.execute("DELETE FROM blacklist WHERE guild_id=? AND user_id=?", (ctx.guild.id, user_id))
    db.commit()
    await ctx.send(f"✅ Deleted sanction `#{actual_id}` ({sanction_type}) for <@{user_id}> (`{user_id}`).")
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"🧹 **Sanction deleted**\nSanction: `#{actual_id}` ({sanction_type})"
        f"\nUser ID: `{user_id}`\nOriginal reason: {original_reason}"
        f"\nDeleted by: {ctx.author} (`{ctx.author.id}`)\nDeletion reason: {reason}",
    ))

@bot.command(name="clear", aliases=["purge"])
@commands.guild_only()
@require_admin_actions()
async def clear_messages(ctx, target_or_amount: str = None, amount: int = None):
    """Delete messages in the channel (Admin / Perm 3+ only).
    Supports:
    - +clear <amount> (1–10000; deletes in batches of 100 - Discord limit)
    - Reply to a user with +clear <amount>
    - +clear @user <amount>
    """
    target_member = None
    delete_count = None

    if target_or_amount is not None and amount is not None:
        try:
            target_member = await resolve_member_arg(ctx, target_or_amount)
        except commands.BadArgument:
            return await ctx.send(
                f"Usage: `{PREFIX}clear <amount>` or reply to a member's message with `{PREFIX}clear <amount>`."
            )
        delete_count = amount
    elif target_or_amount is not None and amount is None:
        if target_or_amount.isdigit():
            delete_count = int(target_or_amount)
            if ctx.message.reference and ctx.message.reference.message_id:
                try:
                    ref_msg = ctx.message.reference.resolved
                    if ref_msg is None:
                        ref_msg = await ctx.channel.fetch_message(ctx.message.reference.message_id)
                    if ref_msg and getattr(ref_msg, "author", None):
                        target_member = ref_msg.author
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    pass
        else:
            return await ctx.send(
                f"Usage: `{PREFIX}clear <amount>` or reply to a member's message with `{PREFIX}clear <amount>`."
            )

    if delete_count is None:
        return await ctx.send(
            f"Usage: `{PREFIX}clear <amount>` or reply to a member's message with `{PREFIX}clear <amount>`."
        )
    if delete_count < 1 or delete_count > 10000:
        return await ctx.send("Please choose an amount between **1 and 10,000** messages.")

    cleared_message_ids.add(ctx.message.id)

    try:
        to_delete = []
        # Scan enough history to find the requested amount
        scan_limit = delete_count + 5 if target_member is None else min(delete_count * 20, 50000)
        if target_member is None:
            async for msg in ctx.channel.history(limit=scan_limit):
                if msg.id == ctx.message.id:
                    continue
                to_delete.append(msg)
                if len(to_delete) >= delete_count:
                    break
        else:
            async for msg in ctx.channel.history(limit=scan_limit):
                if msg.id == ctx.message.id:
                    continue
                if msg.author.id == target_member.id:
                    to_delete.append(msg)
                    if len(to_delete) >= delete_count:
                        break

        # include the command message so it disappears with the rest
        to_delete.append(ctx.message)
        for m in to_delete:
            cleared_message_ids.add(m.id)

        now_utc = discord.utils.utcnow()
        # Discord bulk delete: max 100 msgs, all must be < 14 days old
        FOURTEEN_DAYS = 14 * 24 * 3600
        bulk_eligible = [m for m in to_delete if (now_utc - m.created_at).total_seconds() < FOURTEEN_DAYS]
        older_msgs = [m for m in to_delete if (now_utc - m.created_at).total_seconds() >= FOURTEEN_DAYS]

        actual_deleted = 0

        # Batch bulk deletes in chunks of 100 (Discord hard limit)
        for i in range(0, len(bulk_eligible), 100):
            chunk = bulk_eligible[i:i + 100]
            if len(chunk) >= 2:
                try:
                    await ctx.channel.delete_messages(chunk)
                    actual_deleted += len(chunk)
                except discord.HTTPException as exc:
                    logger.warning("Bulk delete chunk failed: %s", exc)
                    # fall back to one-by-one for this chunk
                    for m in chunk:
                        try:
                            await m.delete()
                            actual_deleted += 1
                        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                            pass
            elif len(chunk) == 1:
                try:
                    await chunk[0].delete()
                    actual_deleted += 1
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    pass
            # small pause between large batches to reduce rate limits
            if i + 100 < len(bulk_eligible):
                await asyncio.sleep(0.6)

        # Older than 14 days must be deleted individually
        for old_msg in older_msgs:
            try:
                await old_msg.delete()
                actual_deleted += 1
                await asyncio.sleep(0.35)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass

        # don't count the command message itself in the reported number
        if any(m.id == ctx.message.id for m in to_delete):
            actual_deleted = max(0, actual_deleted - 1)

        log_lines = [
            "🧹 **Messages cleared**",
            f"Channel: {ctx.channel.mention}",
        ]
        if target_member is not None:
            log_lines.append(f"Target: {target_member} (`{target_member.id}`)")
        log_lines.append(f"Deleted: **{actual_deleted}**")
        log_lines.append(f"By: {ctx.author} (`{ctx.author.id}`)")
        asyncio.create_task(send_mod_log(ctx.guild, "\n".join(log_lines)))
        # No public "Deleted X messages" embed - only staff log.
    except discord.Forbidden:
        await ctx.send("I don’t have the **Manage Messages** permission needed to delete messages here.")
    except discord.HTTPException as exc:
        logger.warning("Clear command HTTP error in channel %s: %s", ctx.channel.id, exc)
        await ctx.send(
            f"Discord blocked part of the clear (`{type(exc).__name__}`). "
            "Some messages may remain - try again."
        )



def _staff_role_ids_for_lock():
    """Roles that should keep send access when a channel is locked."""
    return set(PERM1_ROLE_IDS) | {
        ROLE_IDS.get("spongebob"), ROLE_IDS.get("marcelthegoat"), ROLE_IDS.get("co_owner"),
        ROLE_IDS.get("developer"), ROLE_IDS.get("brawlka"), ROLE_IDS.get("spongebob"), ROLE_IDS.get("marcelthegoat"),
    }


async def _apply_channel_lock(channel, moderator, *, lock: bool):
    """Change overwrites so non-staff cannot (or can) send messages.

    - Always set @everyone send_messages to False (lock) or None (unlock = inherit).
    - On lock: any role overwrite that allows send_messages is forced to False,
      except staff ladder roles. The Member role is always denied on lock so an
      explicit Allow on that role cannot bypass +lock.
    - On unlock: those non-staff send_messages overwrites are cleared back to inherit.
    Returns (ok, detail_or_error).
    """
    reason = f"Channel {'locked' if lock else 'unlocked'} by {moderator}"
    staff_ids = {rid for rid in _staff_role_ids_for_lock() if rid}
    targets = []

    everyone = channel.overwrites_for(channel.guild.default_role)
    everyone.send_messages = False if lock else None
    targets.append((channel.guild.default_role, everyone))

    for target, ow in list(channel.overwrites.items()):
        if not isinstance(target, discord.Role):
            continue
        if target.is_default():
            continue
        if target.id in staff_ids:
            continue
        is_member_role = target.id == MEMBER_ROLE_ID
        if ow.send_messages is True or (lock and is_member_role):
            patched = channel.overwrites_for(target)
            patched.send_messages = False if lock else None
            targets.append((target, patched))
        elif not lock and ow.send_messages is False:
            patched = channel.overwrites_for(target)
            patched.send_messages = None
            targets.append((target, patched))

    member_role = channel.guild.get_role(MEMBER_ROLE_ID)
    if member_role is not None and all(
        not (isinstance(t, discord.Role) and t.id == member_role.id) for t, _ in targets
    ):
        patched = channel.overwrites_for(member_role)
        if lock:
            patched.send_messages = False
            targets.append((member_role, patched))
        elif patched.send_messages is False:
            patched.send_messages = None
            targets.append((member_role, patched))

    try:
        for target, overwrite in targets:
            await channel.set_permissions(target, overwrite=overwrite, reason=reason)
    except discord.Forbidden:
        return False, (
            "I don’t have permission to edit channel overwrites here. "
            "I need **Manage Channels** / **Manage Permissions**, and my role must be high enough."
        )
    except discord.HTTPException as exc:
        logger.exception("Channel lock/unlock failed for %s", channel.id)
        return False, f"Discord rejected the permission change: {exc}"
    return True, f"updated {len(targets)} overwrite(s)"


@bot.command(name="lock")
@commands.guild_only()
@require_perm1()
async def lock(ctx, channel: discord.TextChannel = None):
    """Lock a channel so members can’t send messages. +lock [#channel]"""
    channel = channel or ctx.channel
    if not isinstance(channel, (discord.TextChannel, discord.VoiceChannel, discord.ForumChannel, discord.StageChannel)):
        return await ctx.send("I can only lock text, voice, forum, or stage channels.")

    ok, detail = await _apply_channel_lock(channel, ctx.author, lock=True)
    if not ok:
        return await ctx.send(embed=build_rng_embed(
            detail, title="RNG  /  CHANNEL LOCK", color=ERROR_COLOR, footer="RNG  ·  STAFF ACTION",
        ))

    try:
        channel = await ctx.guild.fetch_channel(channel.id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass
    final = channel.overwrites_for(channel.guild.default_role)
    verified = final.send_messages is False
    body = (
        f"{channel.mention} is locked.\n"
        "Members can't send messages here until it's unlocked."
    )
    if not verified:
        body += (
            "\n\n"
            "\u26a0\ufe0f @everyone still has send access - "
            "check my **Manage Permissions** and role height."
        )

    await ctx.send(
        embed=build_rng_embed(
            body,
            title="RNG  /  CHANNEL LOCKED",
            color=WARN_COLOR,
            footer="RNG  ·  STAFF ACTION",
        )
    )
    await send_mod_log(
        ctx.guild,
        (
            f"🔒 **Channel locked**\n"
            f"Channel: {channel.mention}\n"
            f"By: {ctx.author} (`{ctx.author.id}`)\n"
            f"{detail}"
        ),
    )


@bot.command(name="unlock")
@commands.guild_only()
@require_perm1()
async def unlock(ctx, channel: discord.TextChannel = None):
    """Unlock a channel so members can chat again. +unlock [#channel]"""
    channel = channel or ctx.channel
    if not isinstance(channel, (discord.TextChannel, discord.VoiceChannel, discord.ForumChannel, discord.StageChannel)):
        return await ctx.send("I can only unlock text, voice, forum, or stage channels.")

    ok, detail = await _apply_channel_lock(channel, ctx.author, lock=False)
    if not ok:
        return await ctx.send(embed=build_rng_embed(
            detail, title="RNG  /  CHANNEL UNLOCK", color=ERROR_COLOR, footer="RNG  ·  STAFF ACTION",
        ))

    await ctx.send(
        embed=build_rng_embed(
            (
                f"{channel.mention} is unlocked.\n"
                "Members can chat here again."
            ),
            title="RNG  /  CHANNEL UNLOCKED",
            color=SUCCESS_COLOR,
            footer="RNG  ·  STAFF ACTION",
        )
    )
    await send_mod_log(
        ctx.guild,
        (
            f"🔓 **Channel unlocked**\n"
            f"Channel: {channel.mention}\n"
            f"By: {ctx.author} (`{ctx.author.id}`)\n"
            f"{detail}"
        ),
    )


@bot.command()
@require_perm1()
async def slowmode(ctx, duration: str):
    raw = str(duration).strip().lower()
    if raw in {"0", "off", "disable", "none"}:
        seconds = 0
    elif raw.isdigit():
        seconds = int(raw)
    else:
        try:
            seconds = parse_duration_seconds(raw)
        except ValueError:
            return await ctx.send("Invalid slowmode duration. Examples: `0` (off), `10`, `30s`, `2m`, `1h` (max **6 hours**).")
    if not 0 <= seconds <= 21600:
        return await ctx.send("Slowmode can be anywhere from **0 seconds to 6 hours (21,600s)**.")
    await ctx.channel.edit(slowmode_delay=seconds, reason=f"Slowmode changed by {ctx.author}")
    label = "off" if seconds == 0 else format_duration_label(seconds)
    await ctx.send(
        embed=build_rng_embed(
            f"Slowmode in {ctx.channel.mention} is now **{label}**.",
            title="RNG  /  SLOWMODE",
            color=GALAXY_ACCENT,
            footer="RNG  ·  STAFF ACTION",
        )
    )
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"⏱️ **Slowmode changed**\nChannel: {ctx.channel.mention}\nSlowmode: {label}\nBy: {ctx.author} (`{ctx.author.id}`)"
    ))


@bot.command()
@require_perm1()
async def nick(ctx, member: FlexibleMember, *, nickname: str = None):
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t change that member’s nickname because of role hierarchy.")
    await member.edit(nick=nickname, reason=f"Nickname changed by {ctx.author}")
    await ctx.send(f"✏️ Changed {member.mention}’s nickname.")
    await send_mod_log(ctx.guild, f"✏️ **Nickname changed**\nMember: {member} (`{member.id}`)\nNew nickname: {nickname or 'Reset to username'}\nBy: {ctx.author} (`{ctx.author.id}`)")


async def find_role_by_name(ctx, role_name):
    """Find a role by mention, id, full name, or a short partial name."""
    text = (role_name or "").strip()
    if not text:
        return None
    # role ping: <@&123...>
    mention = re.fullmatch(r"<@&(\d{15,22})>", text)
    if mention:
        role = ctx.guild.get_role(int(mention.group(1)))
        if role is not None:
            return role
    # raw snowflake
    if text.isdigit() and len(text) >= 15:
        role = ctx.guild.get_role(int(text))
        if role is not None:
            return role
    # mention buried in the string
    buried = re.search(r"<@&(\d{15,22})>", text)
    if buried:
        role = ctx.guild.get_role(int(buried.group(1)))
        if role is not None:
            return role

    wanted = text.casefold()
    roles = [r for r in ctx.guild.roles if not r.is_default()]

    # 1) exact name
    exact = [r for r in roles if r.name.casefold() == wanted]
    if exact:
        return exact[0]

    # 2) starts with what they typed (e.g. "partner" -> "Partnership Manager")
    starts = [r for r in roles if r.name.casefold().startswith(wanted)]
    if len(starts) == 1:
        return starts[0]
    if len(starts) > 1:
        starts.sort(key=lambda r: len(r.name))
        return starts[0]

    # 3) name contains what they typed
    contains = [r for r in roles if wanted in r.name.casefold()]
    if len(contains) == 1:
        return contains[0]
    if len(contains) > 1:
        contains.sort(key=lambda r: len(r.name))
        return contains[0]

    return None


def special_self_escalation(actor, target, role):
    """True when a special user is trying to give THEMSELVES a role above their own highest role.
    Special users still bypass the hierarchy for other people; this only closes the self-promotion hole.
    The server owner is not affected."""
    return (
        actor.id in SPECIAL_USERS
        and actor.id != actor.guild.owner_id
        and target.id == actor.id
        and role > actor.top_role
    )


SELF_ESCALATION_MSG = "You can't give yourself a role above your own highest role."


async def _special_self_role_guard(before, after):
    """Same rule for roles added by hand in Discord: if a special user gives THEMSELVES a role above
    their previous highest role, take it back. (Needs the bot to have View Audit Log.)"""
    try:
        guild = after.guild
        if guild is None or after.id not in SPECIAL_USERS or after.id == guild.owner_id:
            return
        before_ids = {r.id for r in before.roles}
        added = [r for r in after.roles if r.id not in before_ids and not r.is_default()]
        too_high = [r for r in added if r > before.top_role]
        if not too_high:
            return
        me = guild.me
        # only act when THEY made the change (bot-made changes and other admins' changes are left alone)
        self_made = False
        async for entry in guild.audit_logs(limit=6, action=discord.AuditLogAction.member_role_update):
            if entry.target is not None and entry.target.id == after.id and entry.user is not None \
                    and entry.user.id == after.id \
                    and (discord.utils.utcnow() - entry.created_at).total_seconds() < 15:
                self_made = True
                break
        if not self_made:
            return
        removable = [r for r in too_high if not r.managed and me is not None and r < me.top_role]
        if removable:
            await after.remove_roles(*removable, reason="Special users can't give themselves roles above their own")
        asyncio.create_task(send_mod_log(
            guild,
            f"🚫 **Self-promotion blocked**\nUser: {after} (`{after.id}`)\n"
            f"Roles taken back: {', '.join(r.name for r in removable) or 'none (I could not remove them)'}",
        ))
    except (discord.Forbidden, discord.HTTPException):
        logger.warning("Self-role guard couldn't read the audit log or remove the role")
    except Exception:
        logger.exception("special self role guard failed")


bot.add_listener(_special_self_role_guard, "on_member_update")


async def update_member_role(ctx, member, role_name, adding):
    role = await find_role_by_name(ctx, role_name)
    if role is None:
        return await ctx.send(f"I couldn’t find that role. Ping it, use the name, or paste the role id.")
    if role.is_default() or role.managed:
        return await ctx.send("I can’t manage the @everyone role or a role managed by an integration.")
    # Special users + server owner bypass the *author* role hierarchy.
    # The bot's own role must still sit above the target role (Discord rule).
    if (
        ctx.author.id not in SPECIAL_USERS
        and ctx.author.id != ctx.guild.owner_id
        and role >= ctx.author.top_role
    ):
        return await ctx.send("I can’t manage that role because it is equal to or higher than your highest role.")
    if adding and special_self_escalation(ctx.author, member, role):
        return await ctx.send(SELF_ESCALATION_MSG)
    me = ctx.guild.me
    if me is None or role >= me.top_role:
        bot_role = me.top_role.mention if me and me.top_role else "my bot role"
        return await ctx.send(
            f"Discord won’t let me manage {role.mention} because that role is **equal to or above** {bot_role}.\n"
            f"**Fix:** Server Settings → Roles → drag **my bot role** *above* **{role.name}**, then try again."
        )
    # Special users can manage anyone (including themselves); others still respect hierarchy.
    if member.id != ctx.author.id and not can_moderate_target(ctx, member):
        return await ctx.send("You can’t manage roles for that member because of role hierarchy.")
    if adding and role in member.roles:
        return await ctx.send(f"{member.mention} already has {role.mention}.")
    if not adding and role not in member.roles:
        return await ctx.send(f"{member.mention} doesn’t have {role.mention}.")
    action = "added" if adding else "removed"
    try:
        if adding:
            await member.add_roles(role, reason=f"Role added by {ctx.author} ({ctx.author.id})")
        else:
            await member.remove_roles(role, reason=f"Role removed by {ctx.author} ({ctx.author.id})")
    except discord.Forbidden:
        return await ctx.send("I don’t have permission to manage that role. Check that I have Manage Roles and that my bot role is above it.")
    except discord.HTTPException:
        logger.exception("Role update failed for member %s, role %s", member.id, role.id)
        return await ctx.send("Discord couldn’t complete that role update. Please try again.")
    await ctx.send(f"✅ {role.mention} {action} {member.mention}.")
    await send_mod_log(ctx.guild, f"🎭 **Role {action}**\nRole: {role.name} (`{role.id}`)\nMember: {member} (`{member.id}`)\nBy: {ctx.author} (`{ctx.author.id}`)")


async def _parse_role_command_args(ctx, raw: str):
    """Parse optional member + role name for +addrole / +delrole.

    Forms:
      @member Role Name
      Role Name            -> target self
      (reply) Role Name    -> reply author already injected into message content
    """
    raw = (raw or "").strip()
    if not raw:
        return None, None

    # Prefer explicit mention / snowflake at the start as the member
    mention = re.match(r"^(<@!?(\d+)>|(\d{15,22}))\s+(.+)$", raw)
    if mention:
        member_token = mention.group(1)
        role_name = mention.group(4).strip()
        try:
            member = await resolve_member_arg(ctx, member_token)
            return member, role_name
        except commands.BadArgument:
            pass

    # Try first token as member; if that fails, whole string is the role (target = self)
    parts = raw.split(None, 1)
    if len(parts) == 2:
        try:
            member = await resolve_member_arg(ctx, parts[0])
            return member, parts[1].strip()
        except commands.BadArgument:
            pass

    # No member resolved - role is the full text, target self
    return ctx.author, raw


@bot.command(name="addrole")
@commands.guild_only()
@require_staff_rank(5)
async def addrole(ctx, *, args: str = None):
    """Add a role to a member (or yourself).
    Examples:
      +addrole @user Staff Manager
      +addrole Staff Manager          (gives it to you)
      reply to someone: +addrole Staff Manager
    """
    if not args or not args.strip():
        return await ctx.send(
            f"Usage: `{PREFIX}addrole @member Role Name`\n"
            f"`{PREFIX}addrole Role Name` (yourself)\n"
            f"Or reply to them: `{PREFIX}addrole Role Name`"
        )
    member, role_name = await _parse_role_command_args(ctx, args)
    if member is None or not role_name:
        return await ctx.send(
            f"Usage: `{PREFIX}addrole @member Role Name` or `{PREFIX}addrole Role Name`"
        )
    await update_member_role(ctx, member, role_name, adding=True)


@bot.command(name="delrole")
@commands.guild_only()
@require_staff_rank(5)
async def delrole(ctx, *, args: str = None):
    """Remove a role from a member (or yourself).
    Examples:
      +delrole @user Manager Team
      +delrole Manager Team           (removes it from you)
      reply to someone: +delrole Manager Team
    """
    if not args or not args.strip():
        return await ctx.send(
            f"Usage: `{PREFIX}delrole @member Role Name`\n"
            f"`{PREFIX}delrole Role Name` (yourself)\n"
            f"Or reply to them: `{PREFIX}delrole Role Name`"
        )
    member, role_name = await _parse_role_command_args(ctx, args)
    if member is None or not role_name:
        return await ctx.send(
            f"Usage: `{PREFIX}delrole @member Role Name` or `{PREFIX}delrole Role Name`"
        )
    await update_member_role(ctx, member, role_name, adding=False)


@bot.command(name="temprole", aliases=["temproles", "temproleadd"])
@commands.guild_only()
@require_staff_rank(5)
async def temprole(ctx, member: FlexibleMember = None, duration: str = None, *, role_name: str = None):
    """Give a role for a limited time.
    Examples:
      +temprole @user 1h Cool Role
      reply to someone +temprole 30m Cool Role
      +temprole @user 2d Event Access
    """
    # reply can supply the member (handled by FlexibleMember / reply injector)
    if member is None or duration is None or not role_name:
        return await ctx.send(
            f"Usage: `{PREFIX}temprole @user <time> <role name>`\n"
            f"Or reply to their message: `{PREFIX}temprole <time> <role name>`\n"
            f"Time examples: `10m`, `1h`, `6h`, `1d`, `7d`"
        )

    try:
        seconds = parse_duration_seconds(duration)
    except ValueError:
        return await ctx.send(
            f"Invalid time. Examples: `10m`, `30m`, `1h`, `6h`, `1d`.\n"
            f"Full usage: `{PREFIX}temprole @user 1h Role Name`"
        )
    if seconds < 60:
        return await ctx.send("Temp role has to last at least **1 minute**.")
    if seconds > 30 * 86400:
        return await ctx.send("Temp role can’t be longer than **30 days**.")

    role = await find_role_by_name(ctx, role_name)
    if role is None:
        return await ctx.send(f"I couldn’t find a role named **{discord.utils.escape_markdown(role_name)}**.")
    if role.is_default() or role.managed:
        return await ctx.send("I can’t manage the @everyone role or a role managed by an integration.")
    if (
        ctx.author.id not in SPECIAL_USERS
        and ctx.author.id != ctx.guild.owner_id
        and role >= ctx.author.top_role
    ):
        return await ctx.send("That role is equal to or higher than your highest role.")
    if special_self_escalation(ctx.author, member, role):
        return await ctx.send(SELF_ESCALATION_MSG)
    me = ctx.guild.me
    if me is None or role >= me.top_role:
        bot_role = me.top_role.mention if me and me.top_role else "my bot role"
        return await ctx.send(
            f"Discord won’t let me manage {role.mention} because that role is **equal to or above** {bot_role}.\n"
            f"**Fix:** Server Settings → Roles → drag **my bot role** *above* **{role.name}**, then try again."
        )
    if member.id != ctx.author.id and not can_moderate_target(ctx, member):
        return await ctx.send("You can’t manage roles for that member because of role hierarchy.")

    already_had = role in member.roles
    if not already_had:
        try:
            await member.add_roles(role, reason=f"Temp role by {ctx.author} ({ctx.author.id}) for {format_duration_label(seconds)}")
        except discord.Forbidden:
            return await ctx.send("I don’t have permission to add that role. Check Manage Roles + role order.")
        except discord.HTTPException:
            logger.exception("Temp role add failed for %s / %s", member.id, role.id)
            return await ctx.send("Discord couldn’t add that role. Try again.")

    key = (ctx.guild.id, member.id, role.id)
    old_task = temp_role_tasks.pop(key, None)
    if old_task and not old_task.done():
        old_task.cancel()

    async def _remove_later():
        try:
            await asyncio.sleep(seconds)
            # re-fetch in case they left / rejoined
            target = ctx.guild.get_member(member.id)
            if target is None:
                return
            current_role = ctx.guild.get_role(role.id)
            if current_role is None or current_role not in target.roles:
                return
            await target.remove_roles(current_role, reason="Temp role expired")
            await send_mod_log(
                ctx.guild,
                f"⌛ **Temp role expired**\nRole: {current_role.name} (`{current_role.id}`)\n"
                f"Member: {target} (`{target.id}`)",
            )
        except asyncio.CancelledError:
            return
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Failed to remove temp role %s from %s", role.id, member.id)
        finally:
            temp_role_tasks.pop(key, None)

    temp_role_tasks[key] = asyncio.create_task(_remove_later())
    label = format_duration_label(seconds)
    if already_had:
        await ctx.send(
            f"⏱️ {member.mention} already had {role.mention}. Timer reset - it will be removed in **{label}**."
        )
    else:
        await ctx.send(
            f"⏱️ Gave {member.mention} {role.mention} for **{label}**. It’ll be removed automatically."
        )
    await send_mod_log(
        ctx.guild,
        f"⏱️ **Temp role added**\nRole: {role.name} (`{role.id}`)\n"
        f"Member: {member} (`{member.id}`)\nDuration: {label}\n"
        f"By: {ctx.author} (`{ctx.author.id}`)",
    )


@bot.command(name="unwarn")
@require_perm1()
async def unwarn(ctx, warning_id: int):
    row = db.execute("SELECT user_id, reason FROM warnings WHERE guild_id=? AND id=?", (ctx.guild.id, warning_id)).fetchone()
    if row is None:
        return await ctx.send("I couldn’t find that warning. Make sure you copied the right ID.")
    db.execute("DELETE FROM warnings WHERE guild_id=? AND id=?", (ctx.guild.id, warning_id))
    db.execute(
        "DELETE FROM sanctions WHERE guild_id=? AND source_warning_id=? AND sanction_type='Warn'",
        (ctx.guild.id, warning_id),
    )
    db.commit()
    unwarned = ctx.guild.get_member(row[0])
    if unwarned is None:
        try:
            unwarned = await bot.fetch_user(row[0])
        except (discord.NotFound, discord.HTTPException):
            unwarned = None
    dm_msg = None
    if unwarned is not None:
        dm_msg = await dm_mod_action(unwarned, action="Warning removed", moderator=ctx.author,
                                     reason=f"Warning #{warning_id} was removed from your record. "
                                            f"Original reason: {row[1]}",
                                     guild=ctx.guild, color=SUCCESS_COLOR)
    await ctx.send(f"✅ Removed warning `#{warning_id}` from user `{row[0]}` and its sanctions history. "
                   f"{'(User DMed.)' if dm_msg else '(Couldn’t DM them.)'}")
    await send_mod_log(ctx.guild, f"🧹 **Warning removed**\nWarning: `#{warning_id}`\nUser ID: `{row[0]}`\nOriginal reason: {row[1]}\nBy: {ctx.author} (`{ctx.author.id}`)")


@bot.command(aliases=["whois"])
async def userinfo(ctx, target_input: str = None):
    if target_input is None:
        target = ctx.author
    else:
        try:
            target = await resolve_member_arg(ctx, target_input)
        except commands.BadArgument:
            target = await resolve_user_arg(ctx, target_input)
    is_member = isinstance(target, discord.Member)
    embed = discord.Embed(
        title="RNG  /  USER INFO",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(name=str(target), icon_url=target.display_avatar.url)
    embed.set_thumbnail(url=target.display_avatar.url)
    embed.add_field(name="User ID", value=f"`{target.id}`", inline=True)
    embed.add_field(name="Created", value=discord.utils.format_dt(target.created_at, style="R"), inline=True)
    if is_member:
        embed.add_field(
            name="Joined",
            value=discord.utils.format_dt(target.joined_at, style="R") if target.joined_at else "Unknown",
            inline=True,
        )
        embed.add_field(name="Top role", value=target.top_role.mention, inline=True)
        rank = effective_staff_rank(target)
        embed.add_field(name="Staff rank", value=f"Perm **{rank}**" if rank else "Member", inline=True)
    else:
        embed.add_field(name="Status", value="Not currently in this server", inline=True)
    embed.set_footer(text="RNG  ·  LOOKUP")
    await ctx.send(embed=embed)


@bot.command()
@require_perm1()
async def serverinfo(ctx):
    guild = ctx.guild
    embed = discord.Embed(
        title="RNG  /  SERVER INFO",
        description=f"**{guild.name}**",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.add_field(name="Server ID", value=f"`{guild.id}`", inline=True)
    embed.add_field(name="Members", value=f"**{guild.member_count:,}**", inline=True)
    embed.add_field(name="Owner", value=f"<@{guild.owner_id}>", inline=True)
    embed.add_field(name="Created", value=discord.utils.format_dt(guild.created_at, style="R"), inline=True)
    embed.add_field(name="Channels", value=f"**{len(guild.channels)}**", inline=True)
    embed.add_field(name="Roles", value=f"**{len(guild.roles)}**", inline=True)
    embed.set_footer(text="RNG  ·  LOOKUP")
    await ctx.send(embed=embed)


@bot.command()
async def avatar(ctx, target_input: str = None):
    if target_input is None:
        target = ctx.author
    else:
        try:
            target = await resolve_member_arg(ctx, target_input)
        except commands.BadArgument:
            target = await resolve_user_arg(ctx, target_input)
    display = getattr(target, "display_name", getattr(target, "global_name", None) or target.name)
    embed = discord.Embed(
        title="RNG  /  AVATAR",
        description=f"**{discord.utils.escape_markdown(display)}**",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_image(url=target.display_avatar.url)
    embed.set_footer(text="RNG  ·  LOOKUP")
    await ctx.send(embed=embed)


@bot.command(aliases=["mc"])
async def membercount(ctx):
    embed = discord.Embed(
        title="RNG  /  MEMBER COUNT",
        description=f"**{ctx.guild.name}** has **{ctx.guild.member_count:,}** members.",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  LOOKUP")
    await ctx.send(embed=embed)


@bot.command()
@require_perm1()
async def roleinfo(ctx, role: discord.Role):
    embed = discord.Embed(
        title="RNG  /  ROLE INFO",
        description=f"{role.mention} · **{discord.utils.escape_markdown(role.name)}**",
        color=role.color if role.color.value else GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(name="Role ID", value=f"`{role.id}`", inline=True)
    embed.add_field(name="Members", value=f"**{len(role.members):,}**", inline=True)
    embed.add_field(name="Position", value=f"**{role.position}**", inline=True)
    embed.add_field(name="Mentionable", value="Yes" if role.mentionable else "No", inline=True)
    embed.add_field(name="Hoisted", value="Yes" if role.hoist else "No", inline=True)
    embed.add_field(name="Created", value=discord.utils.format_dt(role.created_at, style="R"), inline=True)
    embed.set_footer(text="RNG  ·  LOOKUP")
    await ctx.send(embed=embed)


@bot.command()
@require_perm1()
async def ping(ctx):
    ms = round(bot.latency * 1000)
    embed = discord.Embed(
        title="RNG  /  PING",
        description=f"Right here.\nLatency: **`{ms} ms`**",
        color=SUCCESS_COLOR if ms < 200 else WARN_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  STATUS")
    await ctx.send(embed=embed)


@bot.command(name="botinfo", aliases=["uptime", "about"])
async def botinfo(ctx):
    """Bot status, uptime, and basic diagnostics."""
    uptime_s = max(0, int(time.time() - BOT_STARTED_AT))
    days, rem = divmod(uptime_s, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    parts.append(f"{mins}m")
    parts.append(f"{secs}s")
    uptime_label = " ".join(parts)
    latency = round(bot.latency * 1000)
    guilds = len(bot.guilds)
    members = sum(g.member_count or 0 for g in bot.guilds)
    coin_holders = 0
    coin_total = 0
    try:
        row = _safe_coin_totals(db, "WHERE balance > 0")
        coin_holders = int(row[0] or 0)
        coin_total = int(row[1] or 0)
    except Exception:
        logger.exception("botinfo coin stats failed")
    embed = discord.Embed(
        title="RNG  /  BOT INFO",
        description="Random RNG Game community systems.",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(name="Uptime", value=f"**{uptime_label}**", inline=True)
    embed.add_field(name="Latency", value=f"**{latency} ms**", inline=True)
    embed.add_field(name="Servers", value=f"**{guilds}**", inline=True)
    embed.add_field(name="Members (cached)", value=f"**{members:,}**", inline=True)
    embed.add_field(name="Coin holders", value=f"**{coin_holders:,}**", inline=True)
    embed.add_field(name="Coins in circulation", value=f"**{coin_total:,}**", inline=True)
    embed.add_field(name="Prefix", value=f"`{PREFIX}`", inline=True)
    embed.add_field(name="discord.py", value=f"`{getattr(discord, '__version__', '?')}`", inline=True)
    if bot.user:
        embed.set_thumbnail(url=bot.user.display_avatar.url)
        embed.set_footer(text=f"RNG  ·  {bot.user}  ·  ID {bot.user.id}")
    else:
        embed.set_footer(text="RNG  ·  STATUS")
    await ctx.send(embed=embed)


@bot.command(name="remind", aliases=["remindme"])
@commands.cooldown(1, 5, commands.BucketType.user)
async def remind(ctx, duration: str = None, *, text: str = None):
    """Set a personal reminder. Example: +remind 30m check the event"""
    if duration is None or not text:
        return await ctx.send(
            f"Usage: `{PREFIX}remind <time> <message>`\n"
            f"Examples: `{PREFIX}remind 10m stretch` · `{PREFIX}remind 2h staff meeting`"
        )
    try:
        seconds = parse_duration_seconds(duration)
    except ValueError:
        return await ctx.send(
            f"Invalid time. Examples: `10m`, `1h`, `2h30m` is not supported - use `2h`.\n"
            f"Try: `{PREFIX}remind 30m check applications`"
        )
    if seconds < 30:
        return await ctx.send("Reminders need to be at least **30 seconds**.")
    if seconds > 7 * 86400:
        return await ctx.send("Reminders can’t be longer than **7 days**.")
    label = format_duration_label(seconds)
    await ctx.send(
        embed=build_rng_embed(
            f"Okay {ctx.author.mention} - I’ll remind you in **{label}**:\n> {discord.utils.escape_markdown(text[:500])}",
            title="RNG  /  REMINDER SET",
            color=SUCCESS_COLOR,
            footer="RNG  ·  REMINDERS",
        )
    )

    async def _fire():
        try:
            await asyncio.sleep(seconds)
            panel = build_rng_embed(
                f"⏰ {ctx.author.mention} reminder:\n> {discord.utils.escape_markdown(text[:900])}",
                title="RNG  /  REMINDER",
                color=GALAXY_ACCENT,
                footer="RNG  ·  REMINDERS",
            )
            try:
                await ctx.author.send(embed=panel)
            except (discord.Forbidden, discord.HTTPException):
                try:
                    await ctx.channel.send(
                        content=ctx.author.mention,
                        embed=panel,
                        allowed_mentions=discord.AllowedMentions(users=[ctx.author]),
                    )
                except (discord.Forbidden, discord.HTTPException):
                    logger.warning("Could not deliver reminder to %s", ctx.author.id)
        except asyncio.CancelledError:
            return

    task = asyncio.create_task(_fire())
    active_reminders.setdefault(ctx.author.id, []).append(task)


# ---------------------------------------------------------------------------
# GAMES: +code (first to type the code wins coins) is Trial Director
# and above ONLY, by ROLE. Discord Administrator permission, server ownership
# and lower staff roles (Head Admin and below) do NOT grant access.
# +poker (5-card draw card game, 2-5 players) is open to everyone.
# ---------------------------------------------------------------------------
def require_asm_plus():
    async def predicate(ctx):
        return ctx.guild is not None and can_start_riddles(ctx.author)
    return commands.check(predicate)


# +code: Trial Director and above ONLY, by role (Head Director is above Trial Director,
# so it is included). Discord Administrator permission does not bypass this.


# #############################################################################
#  +help : one page per topic / permission level, with arrow buttons
#  Each entry is "command and inputs | what it does | example" (no prefix).
#  A "=" in front means it is typed without the prefix.
# #############################################################################
HELP_SECTIONS = [
    (0, "General", """
help|Opens this guide.|help
botinfo|Bot status and uptime.|botinfo
membercount|Shows how many members there are.|membercount
userinfo [@user]|Details about a member.|userinfo @user
avatar [@user]|Shows a profile picture.|avatar @user
banner [@user]|Shows a profile banner.|banner @user
icon|Shows the server icon.|icon
boosters|Who is boosting the server.|boosters
snipe|Browse deleted and edited messages here.|snipe
editsnipe|Browse edited messages here.|editsnipe
afk [reason]|Marks you as away.|afk eating dinner
remind <time> <text>|Sets a reminder for you.|remind 30m check the event
poll [question and options]|Creates a poll.|poll "Best planet?" "Mars" "Saturn"
endpoll [message id]|Ends a poll early.|endpoll 123456789012345678
tts join|Reads your voice channel chat out loud.|tts join
tts leave|Stops reading and leaves voice.|tts leave
report @user <reason>|Reports someone to the Manager Team.|report @user spamming
=g.m [@user | user ID | name]|Shows today, week, month and total messages. They reset at 9 PM Eastern. `g.m top week` shows the leaderboard.|g.m 1390060633856409745
timestamp <when>|Makes a Discord timestamp.|timestamp 2h
color <hex>|Previews a color.|color #6f42c1
calc <math>|Quick calculator.|calc (12 + 8) * 3
"""),
    (0, "points", """
"""),
    (0, "Casino", """
casino|Lists the games.|casino
rps <choice> [bet]|Rock paper scissors.|rps rock 100
"""),
    (0, "Fun", """
fun|Lists the member fun commands.|fun
joke|Tells a joke.|joke
fact|Shares a fact.|fact
wyr|Would you rather.|wyr
truth|A truth question.|truth
dare|A dare.|dare
fortunecookie|Opens a fortune cookie.|fortunecookie
compliment [@user]|Says something nice.|compliment @user
highfive @user|High-fives someone.|highfive @user
iq [@user]|A silly IQ score.|iq
aura [@user]|A silly aura score.|aura @user
guess|Guess a number from 1 to 50.|guess
scramble|Unscramble a space word.|scramble
8ball <question>|Ask the magic 8 ball.|8ball will I win?
choose <options>|Picks one for you.|choose pizza | tacos
ship @user [@user]|Compatibility check.|ship @a @b
rate <thing>|Rates anything.|rate pineapple pizza
hug @user|Hugs someone.|hug @user
pat @user|Pats someone.|pat @user
"""),
    (1, "Perm 1: Moderation", """
warn @user [reason]|Warns a member.|warn @user spamming
warnings @user|Lists their warnings.|warnings @user
unwarn <warning id>|Removes one warning.|unwarn 12
clearwarns @user|Removes all their warnings.|clearwarns @user
mute @user <time> [reason]|Mutes someone (supports years).|mute @user 1y spam
unmute @user|Ends a timeout.|unmute @user
sanctions @user|Their moderation history.|sanctions @user
case <number>|Looks up one case.|case 123
modstats @user|Cases received and issued.|modstats @user
mutelist|Who is timed out now.|mutelist
note @user <text>|Saves a private staff note.|note @user keep an eye on this
notes @user|DMs you their notes.|notes @user
msglogs [@user] [count]|DMs you deleted and edited messages.|msglogs @user 10
antiraid [on, off or status]|Controls raid protection.|antiraid status
"""),
    (1, "Perm 1: Server", """
modhelp|Short list of extra mod tools.|modhelp
perms|Shows the staff ladder.|perms
lock [#channel]|Stops members chatting.|lock #chat
unlock [#channel]|Reopens a channel.|unlock #chat
slowmode <time>|Sets slowmode.|slowmode 10s
lockthread|Locks the current thread.|lockthread
archivethread|Archives the current thread.|archivethread
pin (reply)|Pins the replied message.|pin
unpin (reply)|Unpins the replied message.|unpin
nick @user [name]|Changes a nickname.|nick @user Star
resetnick @user|Clears a nickname.|resetnick @user
newmembers|The newest members.|newmembers
serverinfo|Server details.|serverinfo
roleinfo <role>|Role details.|roleinfo Tester
inrole <role>|Who has a role.|inrole Event Host
channelinfo [#channel]|Channel details.|channelinfo #chat
stafflist|The staff team by level.|stafflist
ping|Checks the bot's response time.|ping
loa [time and reason]|Starts a leave of absence.|loa 3d family trip
loaextend <time>|Adds time to your leave.|loaextend 2d
loaend [@user]|Ends a leave.|loaend
loalist|Who is on leave.|loalist
loahistory [@user]|Past leaves.|loahistory @user
"""),
    (2, "Perm 2", """
del sanction <id>|Deletes a sanction.|del sanction 12
reason <case> <new reason>|Edits a case reason.|reason 12 spam links
delnote <number>|Deletes a staff note.|delnote 4
vckick @user [reason]|Disconnects someone from voice.|vckick @user
vcmove @user <voice channel>|Moves someone in voice.|vcmove @user General
hide [#channel]|Hides a channel.|hide #chat
unhide [#channel]|Shows a hidden channel.|unhide #chat
"""),
    (3, "Perm 3", """
kick @user [reason]|Kicks a member.|kick @user rule breaking
clear <amount>|Deletes recent messages.|clear 20
purgebots [amount]|Deletes bot messages.|purgebots 50
purgelinks [amount]|Deletes messages with links.|purgelinks 50
purgefiles [amount]|Deletes messages with files.|purgefiles 50
purgecontains <text>|Deletes messages containing text.|purgecontains free nitro
vcmoveall <from> <to>|Moves everyone in a voice channel.|vcmoveall 123456789012345678 234567890123456789
dm @user <message>|DMs a member through the bot.|dm @user please check the rules
"""),
    (4, "Perm 4", """
ban @user [reason]|Bans a member.|ban @user scamming
unban <user id> [reason]|Lifts a ban.|unban 123456789012345678
tempbans|Active temporary bans.|tempbans
baninfo <user id>|Why someone is banned.|baninfo 123456789012345678
vcmute [@user] [time]|Server mutes in voice.|vcmute @user 10m
vcunmute [@user]|Removes a voice mute.|vcunmute @user
vcdeafen [@user] [time]|Server deafens in voice.|vcdeafen @user 5m
vcundeafen [@user]|Removes a voice deafen.|vcundeafen @user
bllist|Lists blacklisted users.|bllist
"""),
    (5, "Perm 5: Members and roles", """
softban @user [reason]|Bans then unbans to clear messages.|softban @user spam
tempban @user <time> [reason]|Bans for a set time.|tempban @user 7d raiding
addrole @user <role>|Gives a role.|addrole @user Event Host
delrole @user <role>|Removes a role.|delrole @user Event Host
temprole @user <time> <role>|Gives a role for a while.|temprole @user 1h Event Host
strike @user [reason]|Issues a staff strike.|strike @user inactive
strikes @user|Lists staff strikes.|strikes @user
removestrike <id> [reason]|Removes a staff strike.|removestrike 3 appealed
"""),
    (5, "Perm 5: Server and coins", """
announce [#channel] <text>|Posts an announcement panel.|announce #news Event tonight
say [#channel] <text>|Posts as the bot.|say #chat hello
staffguide|Refreshes the staff guidelines.|staffguide
addword <word>|Blocks a word.|addword scamword
removeword <word>|Unblocks an added word.|removeword scamword
"""),
    (6, "Co-Owner and special roles", """
bl @user [reason]|Blacklists a user.|bl @user scammer
unbl <user id> [reason]|Removes from the blacklist.|unbl 123456789012345678
staffupdate [message id]|Applies a promotions post.|staffupdate 123456789012345678
lockdown|Locks public text channels.|lockdown
unlockdown|Undoes a lockdown.|unlockdown
=give @user <role>|Gives a role (Co-Owner, DRC, Senior DRC, Head Director).|give @user Event Host
=take @user <role>|Takes a role (same people as give).|take @user Event Host
"""),
    (6, "Update announcements", """
botupdate [text]|Posts a bot update (approved users only).|botupdate We added new games.
serverupdate [#channel] <text>|Posts a server update (approved users only).|serverupdate New roles are here.
"""),
]
HELP_PER_PAGE = 6


def build_help_pages(member, is_staff):
    """Return [(section title, embed)] for what this person should see."""
    pages = []
    for level, title, block in HELP_SECTIONS:
        if level and not is_staff:
            continue
        entries = []
        for line in block.strip().splitlines():
            first = line.find("|")
            usage = line[:first]
            # The description never contains "|", but an example may.
            description, example = line[first + 1:].split("|", 1)
            typed = usage.startswith("=")
            usage = usage.lstrip("=")
            if not typed and not is_staff:
                command = bot.get_command(usage.split()[0])
                if command is None or (isinstance(member, discord.Member) and not member_command_is_allowed(member, command)):
                    continue
            prefix = "" if typed else PREFIX
            entries.append((f"{prefix}{usage}", f"{description}\nExample: `{prefix}{example}`"))
        for start in range(0, len(entries), HELP_PER_PAGE):
            embed = discord.Embed(title=f"RNG  /  {title.upper()}", color=GALAXY_ACCENT)
            for name, value in entries[start:start + HELP_PER_PAGE]:
                embed.add_field(name=name, value=value, inline=False)
            pages.append((title, embed))
    for number, (_, embed) in enumerate(pages, 1):
        embed.set_footer(text=f"Page {number} of {len(pages)}  •  <> needed, [] optional")
    return pages


class HelpView(discord.ui.View):
    def __init__(self, owner_id, pages):
        super().__init__(timeout=180)
        self.owner_id, self.pages, self.index, self.message = owner_id, pages, 0, None
        starts = {}
        for number, (title, _) in enumerate(pages):
            starts.setdefault(title, number)
        self.jump = discord.ui.Select(
            placeholder="Jump to a section",
            options=[discord.SelectOption(label=t, value=str(n)) for t, n in starts.items()][:25],
            row=1,
        )
        self.jump.callback = self._jump
        self.add_item(self.jump)
        self.previous_page.emoji = arrow_emoji("rng_left")
        self.next_page.emoji = arrow_emoji("rng_right")
        self._refresh_buttons()

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(f"Use `{PREFIX}help` to open your own.", ephemeral=True)
        return False

    async def _show(self, interaction, index):
        self.index = max(0, min(index, len(self.pages) - 1))
        self._refresh_buttons()
        await interaction.response.edit_message(embed=self.pages[self.index][1], view=self)

    async def _jump(self, interaction):
        await self._show(interaction, int(self.jump.values[0]))

    def _refresh_buttons(self):
        """Grey out arrows at either end and show where you are."""
        last = len(self.pages) - 1
        self.previous_page.disabled = self.index == 0
        self.next_page.disabled = self.index == last
        self.counter.label = f"{self.index + 1} / {len(self.pages)}"

    @discord.ui.button(emoji="◀️", style=discord.ButtonStyle.primary, row=0)
    async def previous_page(self, interaction, button):
        await self._show(interaction, self.index - 1)

    @discord.ui.button(label="1 / 1", style=discord.ButtonStyle.secondary, disabled=True, row=0)
    async def counter(self, interaction, button):
        pass  # display only

    @discord.ui.button(emoji="▶️", style=discord.ButtonStyle.primary, row=0)
    async def next_page(self, interaction, button):
        await self._show(interaction, self.index + 1)

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


@bot.command()
async def help(ctx):
    """Command guide with arrows. Members only see what they can use."""
    is_staff = ctx.guild is not None and isinstance(ctx.author, discord.Member) and effective_staff_rank(ctx.author) >= 1
    pages = build_help_pages(ctx.author, is_staff)
    view = HelpView(ctx.author.id, pages)
    view.message = await ctx.send(embed=pages[0][1], view=view)

@bot.event
async def on_command_error(ctx, error):
    """Handle command errors; permission denials remain completely silent."""
    original = getattr(error, "original", error)
    command_name = ctx.command.qualified_name if ctx.command else "that command"
    usage = f"`{PREFIX}{command_name}"
    if ctx.command and ctx.command.signature:
        usage += f" {ctx.command.signature}"
    usage += "`"

    if isinstance(error, commands.MissingRequiredArgument):
        missing = error.param.name.replace("_", " ")
        panel = discord.Embed(
            title="RNG  /  COMMAND HELP",
            description=(
                f"› {ctx.author.mention} I still need **{missing}** to run that.\n\n"
                f"**Try:** {usage}\n"
                f"If you’re not sure what goes there, use `{PREFIX}help`."
            ),
            color=GALAXY_COLOR,
        )
        panel.set_footer(text=f"RNG  ·  COMMAND SUPPORT  ·  {PREFIX}help")
        await ctx.send(embed=panel, allowed_mentions=discord.AllowedMentions.none())
        if ctx.guild:
            await send_mod_log(
                ctx.guild,
                f"⚠️ **Command missing an argument**\nCommand: `{command_name}`"
                f"\nMissing: `{error.param.name}`\nUser: {ctx.author} (`{ctx.author.id}`)"
                f"\nChannel: {ctx.channel.mention}"
            )

    elif isinstance(error, commands.BadArgument):
        panel = discord.Embed(
            title="RNG  /  CHECK YOUR COMMAND",
            description=(
                f"› {ctx.author.mention} I couldn’t match one of those details.\n\n"
                + (f"{error}\n\n" if str(error).startswith("Multiple members") else
                   "Make sure the member is mentioned or their ID is correct, and check that any numbers are valid.\n\n")
                + f"**Try:** {usage}\n"
                + f"Need the full command list? Use `{PREFIX}help`."
            ),
            color=GALAXY_COLOR,
        )
        panel.set_footer(text=f"RNG  ·  COMMAND SUPPORT  ·  {PREFIX}help")
        await ctx.send(embed=panel, allowed_mentions=discord.AllowedMentions.none())
        if ctx.guild:
            await send_mod_log(
                ctx.guild,
                f"⚠️ **Command argument couldn’t be read**\nCommand: `{command_name}`"
                f"\nUser: {ctx.author} (`{ctx.author.id}`)\nChannel: {ctx.channel.mention}"
            )

    elif isinstance(error, commands.CheckFailure):
        return

    elif isinstance(error, commands.CommandNotFound):
        return

    elif isinstance(error, commands.CommandOnCooldown):
        wait = max(1, round(error.retry_after))
        panel = discord.Embed(
            title="RNG  /  COOLDOWN",
            description=f"› {ctx.author.mention} Give it a second - you can use that command again in **{wait}s**.",
            color=GALAXY_COLOR,
        )
        panel.set_footer(text="RNG  ·  PLEASE TRY AGAIN SHORTLY")
        await ctx.send(embed=panel, allowed_mentions=discord.AllowedMentions.none())

    elif isinstance(error, commands.NoPrivateMessage):
        return

    elif isinstance(original, discord.Forbidden):
        logger.warning("Discord permission failure for %s: %s", command_name, original)
        await ctx.send(
            "I can’t carry that out with the permissions I have right now. "
            "The server may need to give me the required permission and move my role "
            "above the member or role I’m trying to manage. If everything looks right, "
            "ask an admin to check my role settings."
        )
        if ctx.guild:
            await send_mod_log(
                ctx.guild,
                f"🚫 **Discord blocked a command**\nCommand: `{command_name}`"
                f"\nUser: {ctx.author} (`{ctx.author.id}`)"
                f"\nDetails: `{discord.utils.escape_markdown(str(original)[:500])}`"
            )

    elif isinstance(original, discord.HTTPException):
        logger.error(
            "Discord HTTP error while running %s: %s", command_name, original,
            exc_info=(type(original), original, original.__traceback__)
            if original.__traceback__ else None
        )
        await ctx.send(
            "Discord didn’t accept that action. Nothing else to try on your end for now - "
            "an admin can check the bot’s permissions and role position."
        )
        if ctx.guild:
            await send_mod_log(
                ctx.guild,
                f"⚠️ **Discord API error**\nCommand: `{command_name}`"
                f"\nUser: {ctx.author} (`{ctx.author.id}`)"
                f"\nDetails: `{discord.utils.escape_markdown(str(original)[:500])}`"
            )

    else:
        logger.error(
            "Unexpected command error in %s: %s", command_name, original,
            exc_info=(type(original), original, original.__traceback__)
            if original.__traceback__ else None
        )
        await ctx.send(
            "That didn’t work. I’ve logged the error so the staff team can check it - "
            "try again in a moment."
        )
        if ctx.guild:
            await send_mod_log(
                ctx.guild,
                f"❗ **Unexpected bot error**\nCommand: `{command_name}`"
                f"\nUser: {ctx.author} (`{ctx.author.id}`)"
                f"\nError: `{discord.utils.escape_markdown(str(original)[:700])}`"
            )


# #############################################################################
# PART 1: ADD-ONS (work, weekly, blackjack, 8ball, choose, afk, modstats)
# #############################################################################
MEMBER_ALLOWED_COMMANDS.update({
    "work", "weekly", "blackjack", "bj", "8ball", "eightball", "choose", "afk",
})

# ---------------------------------------------------------------------------
# Persistent cooldowns (survive restarts, unlike commands.cooldown)
# ---------------------------------------------------------------------------
db.execute("""CREATE TABLE IF NOT EXISTS cooldowns (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    last_at REAL NOT NULL,
    PRIMARY KEY (guild_id, user_id, kind)
)""")
db.commit()


def cooldown_remaining(guild_id, user_id, kind, seconds):
    row = db.execute(
        "SELECT last_at FROM cooldowns WHERE guild_id=? AND user_id=? AND kind=?",
        (guild_id, user_id, kind),
    ).fetchone()
    if not row:
        return 0
    return max(0.0, seconds - (time.time() - float(row[0])))


def start_cooldown(guild_id, user_id, kind):
    db.execute(
        "INSERT INTO cooldowns(guild_id,user_id,kind,last_at) VALUES(?,?,?,?) "
        "ON CONFLICT(guild_id,user_id,kind) DO UPDATE SET last_at=excluded.last_at",
        (guild_id, user_id, kind, time.time()),
    )
    db.commit()


def fmt_remaining(seconds):
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if mins:
        parts.append(f"{mins}m")
    if secs and not days and not hours:
        parts.append(f"{secs}s")
    return " ".join(parts) or "0s"


# ---------------------------------------------------------------------------
# +work / +weekly
# ---------------------------------------------------------------------------
WORK_COOLDOWN_SECONDS = 30 * 60
WORK_MIN, WORK_MAX = 150, 400
WEEKLY_COOLDOWN_SECONDS = 7 * 86400
WEEKLY_MIN, WEEKLY_MAX = 1500, 2500
WORK_JOBS = (
    "mined asteroids for a shady space corporation",
    "delivered cosmic pizza to a black hole",
    "repaired a satellite dish in zero gravity",
    "walked a very large alien dog",
    "stole a Galacticrot and sold it on the black market",
    "debugged the mothership's wifi",
    "cleaned the windows of a space station",
    "guarded the server vault all night",
)


# ---------------------------------------------------------------------------
# +blackjack
# Hit / Stand buttons. Win pays 2x, blackjack pays 2.5x, push returns the bet.
# ---------------------------------------------------------------------------
blackjack_busy = set()  # (guild_id, user_id)


def _bj_value(hand):
    total = sum(min(rank, 10) for rank, _ in hand)
    if any(rank == 1 for rank, _ in hand) and total + 10 <= 21:
        total += 10
    return total


def _bj_card(card):
    label = {1: "A", 11: "J", 12: "Q", 13: "K"}.get(card[0], str(card[0]))
    return f"`{label}{POKER_SUITS[card[1]]}`"


def _bj_hand_text(hand):
    return "  ".join(_bj_card(c) for c in hand)


# ---------------------------------------------------------------------------
# +8ball and +choose
# ---------------------------------------------------------------------------
EIGHT_BALL_ANSWERS = (
    "It is certain.", "Without a doubt.", "Yes, definitely.", "Most likely.",
    "Signs point to yes.", "Ask again later.", "Cannot predict now.",
    "Better not tell you now.", "Don't count on it.", "My sources say no.",
    "Very doubtful.", "Outlook not so good.",
)


@bot.command(name="8ball", aliases=["eightball"])
@commands.cooldown(1, 3, commands.BucketType.user)
async def eight_ball(ctx, *, question: str = None):
    if not question or not question.strip():
        return await ctx.send(f"Ask me something. Example: `{PREFIX}8ball will I win the next riddle?`")
    await ctx.send(embed=build_rng_embed(
        f"🎱 **{discord.utils.escape_markdown(question[:200])}**\n\n{random.choice(EIGHT_BALL_ANSWERS)}",
        title="RNG  /  8BALL", color=GALAXY_ACCENT, footer="RNG  ·  FUN",
    ))


@bot.command(name="choose", aliases=["pick"])
@commands.cooldown(1, 3, commands.BucketType.user)
async def choose(ctx, *, options: str = None):
    """+choose pizza | tacos | sushi   (or comma separated)"""
    if not options:
        return await ctx.send(f"Give me options. Example: `{PREFIX}choose pizza | tacos | sushi`")
    sep = "|" if "|" in options else ","
    choices = [o.strip() for o in options.split(sep) if o.strip()]
    if len(choices) < 2:
        return await ctx.send("I need at least **two** options to choose between.")
    await ctx.send(embed=build_rng_embed(
        f"I choose **{discord.utils.escape_markdown(random.choice(choices)[:200])}**.",
        title="RNG  /  CHOOSE", color=GALAXY_ACCENT, footer="RNG  ·  FUN",
    ))


# ---------------------------------------------------------------------------
# +afk  (uses its own on_message listener, so your existing on_message is untouched)
# ---------------------------------------------------------------------------
AFK_TAG = "[afk]"
afk_users = {}  # (guild_id, user_id) -> dict(reason, since, original_nick, afk_nick)

db.execute("""CREATE TABLE IF NOT EXISTS afk_state (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    reason TEXT,
    since REAL,
    original_nick TEXT,
    afk_nick TEXT,
    PRIMARY KEY (guild_id, user_id)
)""")
db.commit()
try:
    for _g, _u, _r, _s, _o, _a in db.execute(
        "SELECT guild_id, user_id, reason, since, original_nick, afk_nick FROM afk_state"
    ).fetchall():
        afk_users[(int(_g), int(_u))] = {"reason": _r or "AFK", "since": float(_s or time.time()),
                                         "original_nick": _o, "afk_nick": _a}
except Exception:
    logger.exception("Could not load AFK state")


def build_afk_nick(current_name):
    """'[afk] name', trimmed to Discord's 32-character nickname limit."""
    prefix = f"{AFK_TAG} "
    base = (current_name or "").strip()
    if base.lower().startswith(prefix.lower()):
        return base
    room = 32 - len(prefix)
    if len(base) > room:
        base = base[: room - 1].rstrip() + "…"
    return prefix + base


def _afk_save(guild_id, user_id, entry):
    try:
        db.execute(
            "INSERT OR REPLACE INTO afk_state(guild_id,user_id,reason,since,original_nick,afk_nick) VALUES(?,?,?,?,?,?)",
            (guild_id, user_id, entry["reason"], entry["since"], entry["original_nick"], entry["afk_nick"]),
        )
        db.commit()
    except Exception:
        logger.exception("AFK save failed")


def _afk_forget(guild_id, user_id):
    try:
        db.execute("DELETE FROM afk_state WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        db.commit()
    except Exception:
        logger.exception("AFK delete failed")


@bot.command(name="afk")
@commands.guild_only()
async def afk_cmd(ctx, *, reason: str = "AFK"):
    reason = discord.utils.escape_mentions(reason.strip() or "AFK")[:150]
    key = (ctx.guild.id, ctx.author.id)
    entry = afk_users.get(key)
    note = ""
    if entry:  # already AFK: just update the reason, keep the saved original name
        entry["reason"] = reason
    else:
        entry = {"reason": reason, "since": time.time(), "original_nick": ctx.author.nick, "afk_nick": None}
        new_nick = build_afk_nick(ctx.author.display_name)
        try:
            await ctx.author.edit(nick=new_nick, reason="AFK")
            entry["afk_nick"] = new_nick
        except (discord.Forbidden, discord.HTTPException):
            why = nick_edit_blocker(ctx.guild, ctx.author)
            note = f"\n*(I couldn't change your nickname: {why or 'check my Manage Nicknames permission and role order'}.)*"
        afk_users[key] = entry
    _afk_save(ctx.guild.id, ctx.author.id, entry)
    await ctx.send(f"💤 {ctx.author.mention} is now AFK: {reason}{note}")


async def _afk_restore_nick(member, entry):
    """Put the member's name back after they return from AFK."""
    if not entry.get("afk_nick"):
        return
    current = member.nick
    new_nick, should_edit = None, False
    if current == entry["afk_nick"]:
        new_nick, should_edit = entry.get("original_nick"), True
    elif current and current.lower().startswith(f"{AFK_TAG} ".lower()):
        new_nick, should_edit = (current[len(AFK_TAG):].strip() or None), True
    if should_edit:
        try:
            await member.edit(nick=new_nick, reason="Returned from AFK")
        except (discord.Forbidden, discord.HTTPException):
            pass


async def _afk_listener(message):
    if message.guild is None or message.author.bot:
        return
    key = (message.guild.id, message.author.id)
    if key in afk_users and not message.content.lower().startswith(f"{PREFIX}afk"):
        entry = afk_users.pop(key)
        _afk_forget(*key)
        await _afk_restore_nick(message.author, entry)
        try:
            await send_panel(
                message.channel,
                f"👋 Welcome back {message.author.mention}. I removed your AFK "
                f"(gone for {fmt_remaining(time.time() - entry['since'])}).",
                title="RNG  /  AFK", delete_after=10,
            )
        except (discord.Forbidden, discord.HTTPException):
            pass
    notices, seen = [], set()
    for user in message.mentions:
        entry = afk_users.get((message.guild.id, user.id))
        if entry and user.id not in seen and user.id != message.author.id:
            seen.add(user.id)
            notices.append(f"**{discord.utils.escape_markdown(user.display_name)}** is AFK: {entry['reason']} "
                           f"(since {fmt_remaining(time.time() - entry['since'])} ago)")
    if notices:
        try:
            await send_panel(message.channel, "\n".join(notices[:5]), title="RNG  /  AFK", delete_after=15)
        except (discord.Forbidden, discord.HTTPException):
            pass


bot.add_listener(_afk_listener, "on_message")


# ---------------------------------------------------------------------------
# +modstats  (Perm 1+)
# ---------------------------------------------------------------------------
@bot.command(name="modstats")
@commands.guild_only()
@require_perm1()
async def modstats(ctx, user: FlexibleUser):
    """Sanctions a person has received and sanctions they have issued."""
    received = db.execute(
        "SELECT sanction_type, COUNT(*) FROM sanctions WHERE guild_id=? AND user_id=? "
        "GROUP BY sanction_type ORDER BY COUNT(*) DESC",
        (ctx.guild.id, user.id),
    ).fetchall()
    issued = db.execute(
        "SELECT sanction_type, COUNT(*) FROM sanctions WHERE guild_id=? AND moderator_id=? "
        "GROUP BY sanction_type ORDER BY COUNT(*) DESC",
        (ctx.guild.id, user.id),
    ).fetchall()
    last = db.execute(
        "SELECT sanction_type, created_at FROM sanctions WHERE guild_id=? AND user_id=? "
        "ORDER BY id DESC LIMIT 1",
        (ctx.guild.id, user.id),
    ).fetchone()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=WORD_STRIKE_WINDOW_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    word_strikes = db.execute(
        "SELECT COUNT(*) FROM blacklisted_word_strikes WHERE guild_id=? AND user_id=? AND created_at >= ?",
        (ctx.guild.id, user.id, cutoff),
    ).fetchone()[0]

    def fmt(rows):
        return "\n".join(f"**{kind}:** `{count}`" for kind, count in rows) or "None"

    embed = discord.Embed(
        title="RNG  /  MOD STATS", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow(),
        description=f"{getattr(user, 'mention', user)} · `{user.id}`",
    )
    embed.add_field(name="Sanctions received", value=fmt(received)[:1024], inline=True)
    embed.add_field(name="Sanctions issued", value=fmt(issued)[:1024], inline=True)
    embed.add_field(name=f"Word strikes ({WORD_STRIKE_WINDOW_DAYS}d)", value=f"`{int(word_strikes or 0)}`", inline=True)
    if last:
        embed.add_field(name="Latest record", value=f"**{last[0]}** · `{last[1]}`", inline=False)
    embed.set_footer(text="RNG  ·  STAFF TOOLS")
    await ctx.send(embed=embed)


# ---------------------------------------------------------------------------
# Optional: add this field to your existing +help command so people can find
# the new commands:
#
#   embed.add_field(
#       name="MORE FUN & COINS",
#       value=(
#           f"`{PREFIX}work` (30m)  `{PREFIX}weekly`  `{PREFIX}blackjack <amount|all>`\n"
#           f"`{PREFIX}8ball <question>`  `{PREFIX}choose a | b | c`  `{PREFIX}afk [reason]`\n"
#           f"`{PREFIX}modstats @user` (Perm 1+)"
#       ),
#       inline=False,
#   )
# ---------------------------------------------------------------------------


# #############################################################################
# PART 2: NEW +poll
# #############################################################################


@bot.command(name="poll")
@commands.cooldown(1, 10, commands.BucketType.user)
@commands.guild_only()
async def poll(ctx, *, question_and_options: str = None):
    """Create a Discord poll with up to 10 options and a timer."""
    usage = (
        f"**Usage**\n"
        f"`{PREFIX}poll \"question\" \"opt 1\" \"opt 2\" \"opt 3\" ...` (up to 10 options)\n"
        f"`{PREFIX}poll question? | opt 1 | opt 2 | opt 3`\n"
        f"`{PREFIX}poll 24h \"question\" \"opt 1\" \"opt 2\"` (timer: `1h` `4h` `8h` `24h` `3d` `7d`)\n"
        f"Add `--multi` to let people pick more than one option.\n"
        f"Only a question = Yes / No poll."
    )
    if not question_and_options or not question_and_options.strip():
        return await ctx.send(usage)

    raw = question_and_options.strip()

    # Phones often turn " into curly quotes; treat them as normal quotes.
    for fancy in ("\u201c", "\u201d", "\u201e", "\u201f", "\u00ab", "\u00bb"):
        raw = raw.replace(fancy, '"')

    # --multi flag (anywhere in the message)
    multiple = False
    if re.search(r"(?<!\S)--multi(?!\S)", raw, flags=re.I):
        multiple = True
        raw = re.sub(r"(?<!\S)--multi(?!\S)", " ", raw, flags=re.I).strip()

    # Discord native polls only allow these durations (hours).
    allowed_hours = (1, 4, 8, 24, 72, 168)
    duration_hours = 24
    dur_pattern = r"\d+(?:\.\d+)?\s*(?:h|hr|hrs|hour|hours|d|day|days|w|wk|wks|week|weeks)"
    duration_token = None
    m = re.match(rf"^({dur_pattern})\s+(.+)$", raw, flags=re.I | re.S)
    if m:
        duration_token, raw = m.group(1), m.group(2).strip()
    else:
        m = re.match(rf"^(.+?)\s+({dur_pattern})$", raw, flags=re.I | re.S)
        # only treat a trailing time as the timer if options follow a separator/quotes before it
        if m and ('"' in m.group(1) or "|" in m.group(1) or "\n" in m.group(1)):
            raw, duration_token = m.group(1).strip(), m.group(2)
    if duration_token:
        try:
            hours = max(1, round(parse_duration_seconds(duration_token) / 3600))
            duration_hours = min(allowed_hours, key=lambda h: abs(h - hours))
        except ValueError:
            duration_hours = 24

    # ---- split into question + options ----
    question, options = None, []
    quoted = re.findall(r'"([^"]+)"', raw)
    if "\n" in raw and not quoted:
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        question, options = lines[0], lines[1:]
    elif "|" in raw:
        parts = [p.strip().strip('"') for p in raw.split("|") if p.strip().strip('"')]
        question, options = parts[0], parts[1:]
    elif quoted:
        before = raw[: raw.index('"')].strip()
        if before:                      # question typed without quotes
            question, options = before, quoted
        else:                           # first quoted item is the question
            question, options = quoted[0], quoted[1:]
    else:
        question = raw

    question = (question or "").strip()
    if not question:
        return await ctx.send("I need a question for the poll.\n\n" + usage)

    # clean + de-duplicate options while keeping their order
    cleaned, seen = [], set()
    for opt in options:
        opt = opt.strip().strip("'").strip()
        if opt and opt.casefold() not in seen:
            seen.add(opt.casefold())
            cleaned.append(opt)
    options = cleaned
    if not options:
        options = ["Yes", "No"]
    elif len(options) < 2:
        return await ctx.send("A poll needs **at least 2 options**.\n\n" + usage)

    # ---- Discord limits ----
    if len(question) > 300:
        return await ctx.send("Keep the question under **300** characters.")
    if len(options) > 10:
        return await ctx.send(f"Discord polls support at most **10** options (you gave {len(options)}).")
    too_long = next((o for o in options if len(o) > 55), None)
    if too_long:
        return await ctx.send(f"Each option must be **55 characters or fewer**.\nToo long: `{too_long[:60]}…`")

    # ---- native Discord poll ----
    if hasattr(discord, "Poll"):
        try:
            poll_obj = discord.Poll(
                question=question,
                duration=timedelta(hours=duration_hours),
                multiple=multiple,
            )
            for opt in options:
                poll_obj.add_answer(text=opt)
            try:
                await ctx.message.delete()
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass
            sent_poll = await ctx.send(poll=poll_obj)
            if sent_poll is not None:
                poll_owners[sent_poll.id] = ctx.author.id
                if len(poll_owners) > 300:
                    poll_owners.pop(next(iter(poll_owners)), None)
            return
        except Exception:
            logger.exception("Native poll creation failed; falling back to reaction poll")

    # ---- fallback: reaction poll ----
    number_emojis = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
    ends_at = discord.utils.utcnow() + timedelta(hours=duration_hours)
    lines = [f"**{discord.utils.escape_markdown(question)}**", ""]
    for i, opt in enumerate(options):
        lines.append(f"{number_emojis[i]}  {discord.utils.escape_markdown(opt)}")
    lines.append("")
    lines.append(f"⏱ Ends {discord.utils.format_dt(ends_at, style='R')}")
    embed = discord.Embed(
        title="RNG  /  POLL",
        description="\n".join(lines),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text=f"Poll by {ctx.author}  ·  react to vote  ·  {duration_hours}h")
    msg = await ctx.send(embed=embed)
    poll_owners[msg.id] = ctx.author.id
    for i in range(len(options)):
        try:
            await msg.add_reaction(number_emojis[i])
        except (discord.Forbidden, discord.HTTPException):
            break


# #############################################################################
# PART 3: CASINO PACK (roulette, crash, mines, hilo, wheel, casino)
# #############################################################################
from decimal import Decimal




def _game_embed(text, title, color=None):
    return build_rng_embed(text, title=f"RNG  /  {title}", color=color or GALAXY_ACCENT, footer="RNG  ·  CASINO")


# ---------------------------------------------------------------------------
# +roulette <amount> <bet>
# ---------------------------------------------------------------------------
ROULETTE_RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def _roulette_parse(choice):
    """Return (label, multiplier, test_function) or None for an unknown bet."""
    c = (choice or "").strip().lower().replace(" ", "")
    if c in ("red", "r"):
        return "Red", 2, lambda n: n in ROULETTE_RED
    if c in ("black", "b"):
        return "Black", 2, lambda n: n != 0 and n not in ROULETTE_RED
    if c in ("odd",):
        return "Odd", 2, lambda n: n != 0 and n % 2 == 1
    if c in ("even",):
        return "Even", 2, lambda n: n != 0 and n % 2 == 0
    if c in ("low", "1-18"):
        return "Low (1-18)", 2, lambda n: 1 <= n <= 18
    if c in ("high", "19-36"):
        return "High (19-36)", 2, lambda n: 19 <= n <= 36
    if c in ("1st", "first", "dozen1", "1-12"):
        return "1st dozen (1-12)", 3, lambda n: 1 <= n <= 12
    if c in ("2nd", "second", "dozen2", "13-24"):
        return "2nd dozen (13-24)", 3, lambda n: 13 <= n <= 24
    if c in ("3rd", "third", "dozen3", "25-36"):
        return "3rd dozen (25-36)", 3, lambda n: 25 <= n <= 36
    if c in ("green", "zero"):
        return "Green 0", 36, lambda n: n == 0
    if c.isdigit() and 0 <= int(c) <= 36:
        number = int(c)
        return f"Number {number}", 36, lambda n, number=number: n == number
    return None


# ---------------------------------------------------------------------------
# +crash <amount>
# The multiplier climbs until it crashes. Press Cash Out before it does.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# +mines <amount> [mines]
# 4x4 grid. Find gems, avoid mines, cash out any time.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# +hilo <amount>
# Guess if the next card is higher or lower. Build a streak, cash out any time.
# Ties lose. Ace is high.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# +wheel <amount>
# Spin the wheel of fortune. About 97% return over time.
# ---------------------------------------------------------------------------
WHEEL_SEGMENTS = (
    # (multiplier, weight, emoji)
    (0.0, 32, "💀"), (0.5, 22, "🟠"), (1.0, 18, "🟡"), (1.5, 12, "🟢"),
    (2.0, 9, "🔵"), (3.0, 4, "🟣"), (5.0, 2, "⭐"), (10.0, 1, "💎"),
)


# ---------------------------------------------------------------------------
# +casino  (game list)
# ---------------------------------------------------------------------------
@bot.command(name="casino")
async def casino_menu(ctx):
    await ctx.send(embed=_game_embed(
        f"`{PREFIX}cf <amount> [heads/tails]`  Coin flip, 2x\n"
        f"`{PREFIX}slots <amount>`  Slots, up to 12x\n"
        f"`{PREFIX}dice <amount>`  Dice, up to 3x\n"
        f"`{PREFIX}blackjack <amount>`  Beat the dealer, Hit / Stand\n"
        f"`{PREFIX}roulette <amount> <bet>`  red/black/odd/even/dozens 2x-3x, numbers 36x\n"
        f"`{PREFIX}crash <amount>`  Cash out before the multiplier crashes\n"
        f"`{PREFIX}mines <amount> [mines]`  4x4 minefield, cash out any time\n"
        f"`{PREFIX}hilo <amount>`  Higher or lower card streak\n"
        f"`{PREFIX}wheel <amount>`  Wheel of fortune, up to 10x\n"
        f"`{PREFIX}poker @user <amount>`  5-card draw vs other players\n\n"
        f"You can bet everything with `all`, or use `2k` / `1.5m`. Games with buttons only respond to the player who started them.",
        "CASINO", GALAXY_COLOR))


# #############################################################################
# PART 4: +endpoll and auto-deleting command messages
# #############################################################################
MEMBER_ALLOWED_COMMANDS.update({"endpoll", "closepoll", "stoppoll"})

poll_owners = {}  # poll message id -> user id of the person who created it (for +endpoll)
POLL_NUMBER_EMOJIS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


def _is_reaction_poll(m):
    """True for the fallback reaction poll that +poll posts on older discord.py versions."""
    if not m.embeds:
        return False
    emb = m.embeds[0]
    return emb.title == "RNG  /  POLL" and "react to vote" in ((emb.footer.text if emb.footer else "") or "")


def _poll_is_open(m):
    poll = getattr(m, "poll", None)
    if poll is not None:
        finalised = getattr(poll, "is_finalised", None)
        if callable(finalised):
            try:
                return not finalised()
            except Exception:
                pass
        expires = getattr(poll, "expires_at", None)
        return expires is None or expires > discord.utils.utcnow()
    return _is_reaction_poll(m)


async def _find_poll_message(ctx, identifier):
    target_id = None
    if ctx.message.reference and ctx.message.reference.message_id:
        target_id = ctx.message.reference.message_id
    elif identifier:
        found = re.search(r"\d{15,22}", identifier)
        if found:
            target_id = int(found.group(0))
    if target_id:
        try:
            return await ctx.channel.fetch_message(target_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None
    # no reply / ID: use the newest poll that is still open in this channel
    async for m in ctx.channel.history(limit=100):
        if bot.user and m.author.id == bot.user.id and (getattr(m, "poll", None) is not None or _is_reaction_poll(m)):
            if _poll_is_open(m):
                return m
    return None


@bot.command(name="endpoll", aliases=["closepoll", "stoppoll"])
@commands.guild_only()
async def endpoll(ctx, message_id: str = None):
    """End a poll early. Reply to the poll with +endpoll, or use +endpoll <message id>.
    With neither, it ends the newest open poll in this channel.
    Only the person who made the poll (or staff) can end it."""
    msg = await _find_poll_message(ctx, message_id)
    is_native = msg is not None and getattr(msg, "poll", None) is not None
    if msg is None or not bot.user or msg.author.id != bot.user.id or not (is_native or _is_reaction_poll(msg)):
        return await ctx.send(
            f"I couldn't find an open poll. Reply to the poll with `{PREFIX}endpoll`, "
            f"or use `{PREFIX}endpoll <message id>`.")
    if not _poll_is_open(msg):
        return await ctx.send("That poll has already ended.")
    if not (has_perm1(ctx.author) or poll_owners.get(msg.id) == ctx.author.id):
        return await ctx.send("Only the person who made the poll, or staff, can end it.")

    if is_native:
        try:
            await msg.poll.end()
        except discord.Forbidden:
            return await ctx.send("Discord wouldn't let me end that poll.")
        except (discord.HTTPException, discord.ClientException):
            logger.exception("Could not end poll %s", msg.id)
            return await ctx.send("Discord couldn't end that poll. Try again in a moment.")
        await ctx.send(embed=build_rng_embed(
            f"{ctx.author.mention} ended the poll early. [Jump to poll]({msg.jump_url})",
            title="RNG  /  POLL ENDED", color=WARN_COLOR, footer="RNG  ·  POLLS"))
        return

    # fallback reaction poll: tally the reactions and close it
    emb = msg.embeds[0]
    lines = (emb.description or "").splitlines()
    question = lines[0] if lines else "Poll"
    options = []
    for line in lines[1:]:
        for emoji in POLL_NUMBER_EMOJIS:
            if line.startswith(emoji):
                options.append((emoji, line[len(emoji):].strip()))
                break
    counts = {str(r.emoji): max(0, r.count - (1 if r.me else 0)) for r in msg.reactions}
    tally = [(text, counts.get(emoji, 0), emoji) for emoji, text in options]
    total = sum(c for _, c, _ in tally)
    top = max((c for _, c, _ in tally), default=0)
    result_lines = [question, ""]
    for text, count, emoji in tally:
        share = (count / total * 100) if total else 0
        crown = " 🏆" if total and count == top else ""
        result_lines.append(f"{emoji}  {text} - **{count}** vote{'s' if count != 1 else ''} ({share:.0f}%){crown}")
    result_lines += ["", f"Total votes: **{total}**"]
    closed = discord.Embed(
        title="RNG  /  POLL ENDED", description="\n".join(result_lines),
        color=WARN_COLOR, timestamp=discord.utils.utcnow())
    closed.set_footer(text=f"Poll ended early by {ctx.author}")
    try:
        await msg.edit(embed=closed)
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        return await ctx.send("I couldn't edit that poll to close it.")
    await ctx.send(embed=build_rng_embed(
        f"{ctx.author.mention} ended the poll early. [Jump to poll]({msg.jump_url})",
        title="RNG  /  POLL ENDED", color=WARN_COLOR, footer="RNG  ·  POLLS"))


# Commands whose message gets deleted as soon as they are used (aliases count too:
# cf / gamble -> coinflip, with -> withdraw, trade / givecoins -> tradecoins, etc.).
# Add or remove command names here to change it.
AUTO_DELETE_COMMANDS = {
    "code", "coinflip",     "resetcoins", "tradecoins", "endriddle", "leaderboard", "endpoll", "mines",
    "wheel", "hilo", "ban", "strike", "strikes", "removestrike",
}


async def _auto_delete_invocation(ctx):
    if ctx.guild is None or ctx.command is None:
        return
    if ctx.command.name not in AUTO_DELETE_COMMANDS:
        return
    try:
        await ctx.message.delete()
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        pass  # no Manage Messages permission, or it's already gone


bot.add_listener(_auto_delete_invocation, "on_command")


# #############################################################################
# PART 5: PARTNERSHIP REQUIREMENTS PANEL + REQUEST FORM + TICKETS
# Posted once (no ping). On every restart the bot finds the same
# message and only EDITS it if the text / button changed, so it never duplicates.
# Button opens a modal. On submit the bot:
#   1) creates a private ticket in PARTNERSHIP_TICKET_CATEGORY_ID
#   2) posts the form data + next steps (post our ad, send screenshot proof)
#   3) asks if they need a human (button pings Partnership Manager)
#   4) logs a staff summary to PARTNERSHIP_REQUEST_LOG_CHANNEL_ID
# Staff can close the ticket with the button; when the applicant posts an image
# (screenshot of our ad in their server) the bot acknowledges it.
# #############################################################################
PARTNERSHIP_PANEL_CHANNEL_ID = 1569071264138793142  # partnership panel — installed here on startup
PARTNERSHIP_PANEL_KEY = "partnership_requirements"
PARTNERSHIP_PANEL_TITLE = "🎲  RANDOM RNG GAME  🎲"
PARTNERSHIP_REQUEST_LOG_CHANNEL_ID = 1565476370413527201  # staff summary of each request
PARTNERSHIP_TICKET_CATEGORY_ID = 1565476371646644376      # open tickets land here

db.execute("""CREATE TABLE IF NOT EXISTS panel_messages (
    guild_id INTEGER NOT NULL,
    panel_key TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, panel_key)
)""")
db.commit()


def build_partnership_panel_embed():
    # Plain mentions inside an embed never ping anyone, so this text is safe.
    # Spoiler marks (||...||) are only for display of the required ping level.
    description = (
        "## 🤝  PARTNERSHIP REQUIREMENTS\n"
        "-# Read everything below before applying!\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "### 🟦  TIER 1  •  1 – 199 MEMBERS\n"
        "> 📣 **Your ad:** No ping required\n"
        "> 📢 **Our ad:** ||@everyone||\n\n"
        "### 🟩  TIER 2  •  200 – 999 MEMBERS\n"
        "> 📣 **Your ad:** Partnership Ping or ||@here|| allowed\n"
        "> 📢 **Our ad:** ||@everyone||\n\n"
        "### 🟧  TIER 3  •  1,000 – 4,999 MEMBERS\n"
        "> 📣 **Your ad:** No ping\n"
        "> 📢 **Our ad:** ||@everyone|| + ||@here||\n\n"
        "### 🟥  TIER 4  •  5,000+ MEMBERS\n"
        "> 📣 **Your ad:** No ping allowed\n"
        "> 📢 **Our ad:** ||@everyone|| + ||@here||\n"
        "> 🤝 Both servers must agree to the partnership terms\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "## 📬  HOW TO APPLY\n"
        "> **1️⃣** Press the **Request Partnership** button below\n"
        "> **2️⃣** Fill out the form (server name, permanent invite, about, members, ad)\n"
        "> **3️⃣** A private ticket opens — post **our ad** in your server, then send a **screenshot** here\n"
        "> **4️⃣** Need help? Press **Need a human** in the ticket to ping Partnership Manager\n"
        "> **5️⃣** ⏳ Management reviews and finishes the partnership\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "## ⚠️  IMPORTANT RULES\n"
        "> ✅ All pings must be approved by the advertising server\n"
        "> 🚫 No fake member counts or botted members\n"
        "> 🚫 No scams, inappropriate content or misleading ads\n"
        "> ⏰ Both servers must post their ads within the agreed timeframe\n"
        "> 🔨 Random RNG Game may decline or remove any partnership that breaks these rules\n\n"
        "-# 🎲 Random RNG Game • Management Team"
    )
    embed = discord.Embed(
        title=PARTNERSHIP_PANEL_TITLE,
        description=description,
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  PARTNERSHIPS")
    return embed


def _partnership_manager_role_id():
    return ROLE_IDS.get("partnership_manager") or 1569130222018764840


def _partnership_staff_may_close(member):
    if member is None or not isinstance(member, discord.Member):
        return False
    if member.id in SPECIAL_USERS or member.id == getattr(member.guild, "owner_id", None):
        return True
    if getattr(member.guild_permissions, "administrator", False):
        return True
    return has_staff_rank(member, 4) or bool(member_role_ids(member) & {
        ROLE_IDS.get("partnership_manager") or 0,
        ROLE_IDS.get("manager_team") or 0,
        ROLE_IDS.get("staff_manager") or 0,
        ROLE_IDS.get("community_manager") or 0,
    })


class PartnershipTicketView(discord.ui.View):
    """Buttons inside an open partnership ticket: need human + close."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Need a human",
        emoji="🙋",
        style=discord.ButtonStyle.primary,
        custom_id="rng:partnership:need_human",
    )
    async def need_human_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            return await interaction.response.send_message("Server only.", ephemeral=True)
        role_id = _partnership_manager_role_id()
        role = interaction.guild.get_role(role_id)
        mention = role.mention if role else f"<@&{role_id}>"
        await interaction.response.send_message(
            content=f"{mention} — {interaction.user.mention} asked for a human in this partnership ticket.",
            allowed_mentions=discord.AllowedMentions(
                roles=[discord.Object(id=role_id)],
                users=[interaction.user],
            ),
        )

    @discord.ui.button(
        label="Close ticket",
        emoji="🔒",
        style=discord.ButtonStyle.danger,
        custom_id="rng:partnership:ticket_close",
    )
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message("Server only.", ephemeral=True)
        if not _partnership_staff_may_close(interaction.user):
            return await interaction.response.send_message(
                "Only partnership / management staff can close this ticket.", ephemeral=True
            )
        await interaction.response.send_message(
            f"🔒 Ticket closed by {interaction.user.mention}. Deleting in 5 seconds…",
            allowed_mentions=discord.AllowedMentions.none(),
        )
        channel = interaction.channel
        asyncio.create_task(send_mod_log(
            interaction.guild,
            f"🔒 **Partnership ticket closed**\n"
            f"Channel: #{getattr(channel, 'name', '?')}\n"
            f"Closed by: {interaction.user} (`{interaction.user.id}`)",
        ))
        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"Partnership ticket closed by {interaction.user}")
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not delete partnership ticket channel")


class PartnershipRequestModal(discord.ui.Modal, title="Partnership request"):
    server_name = discord.ui.TextInput(
        label="Server name",
        placeholder="Your Discord server name",
        required=True,
        max_length=100,
        style=discord.TextStyle.short,
    )
    invite_link = discord.ui.TextInput(
        label="Permanent invite link (never expires)",
        placeholder="https://discord.gg/yourserver",
        required=True,
        max_length=100,
        style=discord.TextStyle.short,
    )
    about = discord.ui.TextInput(
        label="What is your server about?",
        placeholder="Short description of your community / game / focus",
        required=True,
        max_length=500,
        style=discord.TextStyle.paragraph,
    )
    members = discord.ui.TextInput(
        label="How many members?",
        placeholder="e.g. 450",
        required=True,
        max_length=20,
        style=discord.TextStyle.short,
    )
    server_ad = discord.ui.TextInput(
        label="Your server ad (we post this if approved)",
        placeholder="The advertisement text you want us to post",
        required=True,
        max_length=1800,
        style=discord.TextStyle.paragraph,
    )

    async def on_submit(self, interaction: discord.Interaction):
        raw_invite = str(self.invite_link).strip()
        if not DISCORD_GG_INVITE_PATTERN.search(raw_invite):
            return await interaction.response.send_message(
                embed=build_rng_embed(
                    "That doesn't look like a Discord invite link. Use a permanent `discord.gg/...` link.",
                    title="RNG  /  NOTICE",
                    color=ERROR_COLOR,
                ),
                ephemeral=True,
            )

        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Server only.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)

        category = guild.get_channel(PARTNERSHIP_TICKET_CATEGORY_ID)
        if category is None:
            try:
                category = await guild.fetch_channel(PARTNERSHIP_TICKET_CATEGORY_ID)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                category = None
        if not isinstance(category, discord.CategoryChannel):
            return await interaction.followup.send(
                embed=build_rng_embed(
                    "The partnership ticket category isn't available right now. Please try again later.",
                    title="RNG  /  NOTICE",
                    color=ERROR_COLOR,
                ),
                ephemeral=True,
            )

        marker = f"partnership-ticket:{interaction.user.id}"
        for ch in category.text_channels:
            if ch.topic and marker in (ch.topic or ""):
                return await interaction.followup.send(
                    embed=build_rng_embed(
                        f"You already have an open partnership ticket: {ch.mention}",
                        title="RNG  /  NOTICE",
                        color=WARN_COLOR,
                    ),
                    ephemeral=True,
                )

        allow = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True,
            attach_files=True, embed_links=True,
        )
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True,
                manage_permissions=True, read_message_history=True, embed_links=True,
                attach_files=True,
            ),
            interaction.user: allow,
        }
        for role_key in ("partnership_manager", "manager_team", "staff_manager", "community_manager"):
            rid = ROLE_IDS.get(role_key)
            if not rid:
                continue
            role = guild.get_role(rid)
            if role is not None:
                overwrites[role] = allow

        safe_name = re.sub(r"[^a-z0-9-]", "", f"partner-{interaction.user.name}".lower().replace(" ", "-"))[:90]
        if not safe_name:
            safe_name = f"partner-{interaction.user.id}"
        try:
            ticket = await guild.create_text_channel(
                name=safe_name,
                category=category,
                overwrites=overwrites,
                topic=f"{marker} · user {interaction.user.id} · invite {raw_invite[:80]}",
                reason=f"Partnership request from {interaction.user}",
            )
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not create partnership ticket")
            return await interaction.followup.send(
                embed=build_rng_embed(
                    "I couldn't create the partnership ticket (check Manage Channels in that category).",
                    title="RNG  /  NOTICE",
                    color=ERROR_COLOR,
                ),
                ephemeral=True,
            )

        avatar_url = interaction.user.display_avatar.url if interaction.user.display_avatar else None
        form_embed = discord.Embed(
            title="RNG  /  PARTNERSHIP REQUEST",
            description="New partnership application — review the details below.",
            color=GALAXY_ACCENT,
            timestamp=discord.utils.utcnow(),
        )
        form_embed.set_author(name=str(interaction.user), icon_url=avatar_url)
        if avatar_url:
            form_embed.set_thumbnail(url=avatar_url)
        form_embed.add_field(name="🏷️ Server name", value=str(self.server_name)[:256], inline=True)
        form_embed.add_field(name="👥 Members", value=str(self.members)[:64], inline=True)
        form_embed.add_field(name="👤 Submitted by", value=f"{interaction.user.mention}\n`{interaction.user.id}`", inline=True)
        form_embed.add_field(name="🔗 Permanent invite", value=raw_invite[:256], inline=False)
        form_embed.add_field(name="📖 About the server", value=str(self.about)[:1024], inline=False)
        ad_text = str(self.server_ad)
        form_embed.add_field(name="📢 Their server ad (we post if approved)", value=ad_text[:1024], inline=False)
        if len(ad_text) > 1024:
            form_embed.add_field(name="📢 Their server ad (continued)", value=ad_text[1024:2048], inline=False)
        form_embed.set_footer(text="RNG  ·  PARTNERSHIPS")

        our_invite = globals().get("OUR_AD_INVITE") or "https://discord.gg/zWcRkPtW5X"
        steps_embed = discord.Embed(
            title="RNG  /  NEXT STEPS",
            description=(
                f"Hey {interaction.user.mention} — thanks for applying!\n\n"
                "Follow these steps so we can finish the partnership:\n\n"
                "**1.** Post **our ad** in your server\n"
                "> Use the correct ping tier for your member count (see the requirements panel).\n\n"
                f"**2.** Include this invite in your post:\n"
                f"> {our_invite}\n\n"
                "**3.** Send a **screenshot** in this ticket showing our ad live in your server.\n\n"
                "**4.** Staff will review, post **your ad** here if approved, then close the ticket.\n\n"
                "Need a person? Press **Need a human** below.\n"
                "-# Staff: **Close ticket** when everything is done."
            ),
            color=GALAXY_ACCENT,
            timestamp=discord.utils.utcnow(),
        )
        steps_embed.set_footer(text="RNG  ·  PARTNERSHIPS")

        manager_role_id = ROLE_IDS.get("manager_team") or 1579318828700139520
        try:
            await ticket.send(
                content=f"{interaction.user.mention} <@&{manager_role_id}>",
                embed=form_embed,
                allowed_mentions=discord.AllowedMentions(
                    users=[interaction.user],
                    roles=[discord.Object(id=manager_role_id)],
                ),
            )
            await ticket.send(embed=steps_embed, view=PartnershipTicketView())
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not seed partnership ticket messages")

        log_channel = await fetch_guild_text_channel(guild, PARTNERSHIP_REQUEST_LOG_CHANNEL_ID)
        if log_channel is not None:
            try:
                log_embed = discord.Embed(
                    title="RNG  /  PARTNERSHIP REQUEST",
                    description=f"Ticket: {ticket.mention}",
                    color=GALAXY_ACCENT,
                    timestamp=discord.utils.utcnow(),
                )
                log_embed.set_author(name=str(interaction.user), icon_url=avatar_url)
                log_embed.add_field(name="🏷️ Server name", value=str(self.server_name)[:256], inline=True)
                log_embed.add_field(name="👥 Members", value=str(self.members)[:64], inline=True)
                log_embed.add_field(name="👤 Submitted by", value=f"{interaction.user.mention}\n`{interaction.user.id}`", inline=True)
                log_embed.add_field(name="🔗 Permanent invite", value=raw_invite[:256], inline=False)
                log_embed.add_field(name="📖 About", value=str(self.about)[:1024], inline=False)
                log_embed.add_field(name="📢 Their ad", value=ad_text[:1024], inline=False)
                log_embed.set_footer(text="RNG  ·  PARTNERSHIPS")
                await log_channel.send(
                    content=f"<@&{manager_role_id}> New partnership request → {ticket.mention}",
                    embed=log_embed,
                    allowed_mentions=discord.AllowedMentions(roles=[discord.Object(id=manager_role_id)]),
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Could not log partnership request to %s", PARTNERSHIP_REQUEST_LOG_CHANNEL_ID)

        await interaction.followup.send(
            embed=build_rng_embed(
                f"✅ Request submitted!\n\n"
                f"**Ticket:** {ticket.mention}\n"
                "Post our ad in your server, then send a **screenshot** in the ticket.\n"
                "Need help? Press **Need a human** inside the ticket.",
                title="RNG  /  DONE",
                color=SUCCESS_COLOR,
            ),
            ephemeral=True,
        )


class PartnershipPanelView(discord.ui.View):
    """Persistent button on the partnership requirements panel."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Request Partnership",
        emoji="🤝",
        style=discord.ButtonStyle.primary,
        custom_id="rng:partnership:request",
    )
    async def request_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(PartnershipRequestModal())


def _partnership_panel_matches(message, embed):
    if not message.embeds:
        return False
    current = message.embeds[0]
    cur_fields = [(f.name, f.value, bool(f.inline)) for f in current.fields]
    new_fields = [(f.name, f.value, bool(f.inline)) for f in embed.fields]
    return (
        (current.title or "") == (embed.title or "")
        and (current.description or "") == (embed.description or "")
        and ((current.footer.text if current.footer else "") or "")
        == ((embed.footer.text if embed.footer else "") or "")
        and current.color == embed.color
        and cur_fields == new_fields
    )


async def sync_partnership_panel():
    """Send the panel if it doesn't exist yet; otherwise edit it only if it changed.
    Always (re)attach the Request Partnership button so it works after restarts."""
    await bot.wait_until_ready()
    view = PartnershipPanelView()
    for guild in bot.guilds:
        channel = await fetch_guild_text_channel(guild, PARTNERSHIP_PANEL_CHANNEL_ID)
        if channel is None or not hasattr(channel, "send"):
            continue
        try:
            embed = build_partnership_panel_embed()
            row = db.execute(
                "SELECT channel_id, message_id FROM panel_messages WHERE guild_id=? AND panel_key=?",
                (guild.id, PARTNERSHIP_PANEL_KEY),
            ).fetchone()

            existing = None
            if row and int(row[0]) == channel.id:
                try:
                    existing = await channel.fetch_message(int(row[1]))
                except discord.NotFound:
                    existing = None

            if existing is not None:
                needs_edit = not _partnership_panel_matches(existing, embed)
                await existing.edit(
                    embed=embed,
                    view=view,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                if needs_edit:
                    logger.info("Partnership panel edited in guild %s", guild.id)
                else:
                    logger.info("Partnership panel already up to date in guild %s (view refreshed)", guild.id)
                continue

            sent = await channel.send(
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            db.execute(
                "INSERT INTO panel_messages(guild_id, panel_key, channel_id, message_id) VALUES(?,?,?,?) "
                "ON CONFLICT(guild_id, panel_key) DO UPDATE SET "
                "channel_id=excluded.channel_id, message_id=excluded.message_id",
                (guild.id, PARTNERSHIP_PANEL_KEY, channel.id, sent.id),
            )
            db.commit()
            logger.info("Partnership panel posted in guild %s", guild.id)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not post/edit the partnership panel in guild %s", guild.id)
        except Exception:
            logger.exception("Partnership panel sync failed in guild %s", guild.id)


async def handle_partnership_ticket_screenshot(message):
    """If someone posts an image in a partnership ticket, acknowledge the proof."""
    if message.author.bot or not message.guild or not message.attachments:
        return False
    channel = message.channel
    topic = getattr(channel, "topic", None) or ""
    if "partnership-ticket:" not in topic:
        return False
    if not any(
        (getattr(a, "content_type", None) and str(a.content_type).startswith("image/"))
        or str(getattr(a, "filename", "")).lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif"))
        for a in message.attachments
    ):
        return False
    try:
        await message.channel.send(
            embed=build_rng_embed(
                f"{message.author.mention} screenshot received — staff will review and finish the partnership.\n"
                "Need a person? Press **Need a human**. Managers can **Close ticket** when done.",
                title="RNG  /  PROOF RECEIVED",
                color=SUCCESS_COLOR,
            ),
            allowed_mentions=discord.AllowedMentions(users=[message.author]),
        )
    except (discord.Forbidden, discord.HTTPException):
        pass
    return True


# #############################################################################
# PART 5b: OUR AD PANEL (server advertisement)
# Posted once. On every restart the bot finds the same message and only EDITS it
# if the text below changed, so it never duplicates.
# Channel: 1565476370413527202
# #############################################################################
OUR_AD_PANEL_CHANNEL_ID = 1565476370413527202
OUR_AD_PANEL_KEY = "our_ad"
OUR_AD_PANEL_TITLE = "🎲  RANDOM RNG GAME  🎲"
OUR_AD_INVITE = "https://discord.gg/zWcRkPtW5X"


def build_our_ad_panel_embed():
    description = (
        "## 🍀  roll something rare. flex it. repeat.\n\n"
        "> *You just pulled a rare brainrot and your friends said \"cool?\" "
        "Yeah, we'd have screamed. Come hang with people who get it.* 🎴\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "## 🎴  WHAT'S HERE\n"
        "> 🔥 **Admin Abuse Events** ➜ we hand out the powers and let chaos happen\n"
        "> 🎁 **Giveaways** ➜ free stuff drops often, just stay active\n"
        "> 🎮 **Rolling Buddies** ➜ find people to play with, no more solo grinding\n"
        "> 💬 **Chats That Move** ➜ show off pulls, whine about luck, post memes\n"
        "> 🛡️ **Staff Apps** ➜ want to help run things? Apply!\n"
        "> 🤝 **Partnerships** ➜ open, come talk to us\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "## 🚀  WHY JOIN\n"
        "> ⚡ **Active chats** ➜ someone's always on\n"
        "> 👑 **Early = known** ➜ join now and get a real say in how we grow\n"
        "> 🌱 **All levels welcome** ➜ first roll or chasing every rare, you're good\n\n"
        "### 🎲 Come get lucky!\n\n"
        "## 👇  **JOIN HERE**  👇\n"
        f"{OUR_AD_INVITE}"
    )
    embed = discord.Embed(
        title=OUR_AD_PANEL_TITLE,
        description=description,
        color=GALAXY_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  OFFICIAL AD")
    return embed


def _our_ad_panel_matches(message, embed):
    if not message.embeds:
        return False
    current = message.embeds[0]
    cur_fields = [(f.name, f.value, bool(f.inline)) for f in current.fields]
    new_fields = [(f.name, f.value, bool(f.inline)) for f in embed.fields]
    return (
        (current.title or "") == (embed.title or "")
        and (current.description or "") == (embed.description or "")
        and ((current.footer.text if current.footer else "") or "")
        == ((embed.footer.text if embed.footer else "") or "")
        and current.color == embed.color
        and cur_fields == new_fields
    )


async def sync_our_ad_panel():
    """Send the ad panel if it doesn't exist yet; otherwise edit it only if it changed."""
    await bot.wait_until_ready()
    for guild in bot.guilds:
        channel = await fetch_guild_text_channel(guild, OUR_AD_PANEL_CHANNEL_ID)
        if channel is None or not hasattr(channel, "send"):
            continue
        try:
            embed = build_our_ad_panel_embed()
            row = db.execute(
                "SELECT channel_id, message_id FROM panel_messages WHERE guild_id=? AND panel_key=?",
                (guild.id, OUR_AD_PANEL_KEY),
            ).fetchone()

            existing = None
            if row and int(row[0]) == channel.id:
                try:
                    existing = await channel.fetch_message(int(row[1]))
                except discord.NotFound:
                    existing = None

            if existing is not None:
                if not _our_ad_panel_matches(existing, embed):
                    await existing.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                    logger.info("Our-ad panel edited in guild %s", guild.id)
                else:
                    logger.info("Our-ad panel already up to date in guild %s", guild.id)
                continue

            sent = await channel.send(
                content="@everyone @here",
                embed=embed,
                allowed_mentions=discord.AllowedMentions(everyone=True, users=False, roles=False),
            )
            db.execute(
                "INSERT INTO panel_messages(guild_id, panel_key, channel_id, message_id) VALUES(?,?,?,?) "
                "ON CONFLICT(guild_id, panel_key) DO UPDATE SET "
                "channel_id=excluded.channel_id, message_id=excluded.message_id",
                (guild.id, OUR_AD_PANEL_KEY, channel.id, sent.id),
            )
            db.commit()
            logger.info("Our-ad panel posted in guild %s", guild.id)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not post/edit the our-ad panel in guild %s", guild.id)
        except Exception:
            logger.exception("Our-ad panel sync failed in guild %s", guild.id)


# #############################################################################
# PART 5c: ADMIN ABUSE SCHEDULE PANEL
# Posted once to ADMIN_ABUSE_PANEL_CHANNEL_ID. On every restart the bot finds the
# same message and only EDITS it if the text changed — never duplicates, never
# re-pings. Mentions live inside the embed (Discord does not ping from embeds).
# @everyone / @here are shown as spoilers for display only.
# #############################################################################
ADMIN_ABUSE_PANEL_CHANNEL_ID = 1579389749074862201
ADMIN_ABUSE_PANEL_KEY = "admin_abuse_schedule"
ADMIN_ABUSE_PANEL_TITLE = "⛄  Random RNG Game  ·  Admin Abuse Schedule"


def build_admin_abuse_panel_embed():
    # All user mentions are inside the embed → they never ping.
    # ||@everyone|| / ||@here|| are spoilers for looks only (also never ping).
    description = (
        "## ⛄  Admin Abuse Schedule\n"
        "-# Official AA times for **Random RNG Game** — please follow these.\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "### 📅  Scheduled times\n"
        "> **Monday** · <t:1785268800:t>\n"
        "> **Tuesday** · <t:1796171400:t>\n"
        "> **Wednesday** · <t:1794351600:t>\n"
        "> **Saturday** · <t:1794175200:t>\n"
        "> **Sunday** · <t:1796158800:t>\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "### 👑  Hosts\n"
        "> These will be the times for AA in Random RNG Game. Please make sure to "
        "follow these times, as <@1015783849923457034>, <@841710745897009212>, "
        "<@1464807318637121618>, or **Promwyd** will be hosting these amazing AA’s.\n\n"
        "### ℹ️  Notes\n"
        "> • **3 scheduled AA’s** per week\n"
        "> • There can be **secret AA’s** — stay on the lookout\n\n"
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬\n\n"
        "-# Credits to **Steal A Valentino 2** for the Admin Abuse Schedule  ·  ||@everyone||"
    )
    embed = discord.Embed(
        title=ADMIN_ABUSE_PANEL_TITLE,
        description=description,
        color=GALAXY_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  ADMIN ABUSE")
    return embed


def _admin_abuse_panel_matches(message, embed):
    if not message.embeds:
        return False
    current = message.embeds[0]
    cur_fields = [(f.name, f.value, bool(f.inline)) for f in current.fields]
    new_fields = [(f.name, f.value, bool(f.inline)) for f in embed.fields]
    return (
        (current.title or "") == (embed.title or "")
        and (current.description or "") == (embed.description or "")
        and ((current.footer.text if current.footer else "") or "")
        == ((embed.footer.text if embed.footer else "") or "")
        and current.color == embed.color
        and cur_fields == new_fields
    )


async def sync_admin_abuse_panel():
    """Send the AA schedule panel once; on later startups only edit if it changed."""
    await bot.wait_until_ready()
    for guild in bot.guilds:
        channel = await fetch_guild_text_channel(guild, ADMIN_ABUSE_PANEL_CHANNEL_ID)
        if channel is None or not hasattr(channel, "send"):
            continue
        try:
            embed = build_admin_abuse_panel_embed()
            row = db.execute(
                "SELECT channel_id, message_id FROM panel_messages WHERE guild_id=? AND panel_key=?",
                (guild.id, ADMIN_ABUSE_PANEL_KEY),
            ).fetchone()

            existing = None
            if row and int(row[0]) == channel.id:
                try:
                    existing = await channel.fetch_message(int(row[1]))
                except discord.NotFound:
                    existing = None

            if existing is not None:
                if not _admin_abuse_panel_matches(existing, embed):
                    await existing.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                    logger.info("Admin-abuse panel edited in guild %s", guild.id)
                else:
                    logger.info("Admin-abuse panel already up to date in guild %s", guild.id)
                continue

            # First post only — no content pings; mentions live in the embed and do not fire.
            sent = await channel.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            db.execute(
                "INSERT INTO panel_messages(guild_id, panel_key, channel_id, message_id) VALUES(?,?,?,?) "
                "ON CONFLICT(guild_id, panel_key) DO UPDATE SET "
                "channel_id=excluded.channel_id, message_id=excluded.message_id",
                (guild.id, ADMIN_ABUSE_PANEL_KEY, channel.id, sent.id),
            )
            db.commit()
            logger.info("Admin-abuse panel posted in guild %s (message %s)", guild.id, sent.id)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not post/edit the admin-abuse panel in guild %s", guild.id)
        except Exception:
            logger.exception("Admin-abuse panel sync failed in guild %s", guild.id)


# #############################################################################
# PART 5d: SERVER RULES PANEL
# Posted once to RULES_PANEL_CHANNEL_ID. On every restart the bot finds the same
# message and only EDITS it if the text changed — never duplicates, never re-pings.
# ||@everyone|| is display-only (spoilers inside the embed do not ping).
# #############################################################################
RULES_PANEL_CHANNEL_ID = 1565476370207735926
RULES_PANEL_KEY = "server_rules"
RULES_PANEL_TITLE = "📜  Server Rules"


def build_rules_panel_embed():
    description = (
        "# 📜 SERVER RULES\n"
        "-# Last updated: <t:1765238400:D> • Read carefully. Staying here means you agree to these rules.\n\n"
        "> **Be respectful, be safe, and have fun.** Breaking the rules below can lead to punishment.\n\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "## 🤝 COMMUNITY\n\n"
        "### 🧠 1 | Use Common Sense\n"
        "Treat others with respect and avoid behavior that hurts the community.\n\n"
        "### 💭 2 | Keep Discussions Civil\n"
        "Friendly debates are fine. Excessive arguing, drama, or stirring up hostility is not.\n\n"
        "### 🎯 3 | No Targeted Harassment\n"
        "Do not repeatedly bother, insult, provoke, or target another member.\n\n"
        "### 🌎 4 | Limit Sensitive Topics\n"
        "Avoid topics that commonly cause conflict, such as politics and other controversial subjects.\n\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "## 🛡️ SAFETY\n\n"
        "### 🚷 5 | Inappropriate Content\n"
        "No nudity, graphic violence, disturbing imagery, or other mature material. "
        "This may result in **immediate removal**.\n\n"
        "### 🚨 6 | Harmful Behavior\n"
        "Threats, intimidation, or encouraging harm will **never** be tolerated.\n\n"
        "### 🔐 7 | Respect Privacy\n"
        "Do not share personal info about yourself or others. Attempts to expose private info "
        "will result in **severe punishment**.\n\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "## 💬 CHAT & CONDUCT\n\n"
        "### 💬 8 | Chat Responsibly\n"
        "No spam, excessive caps, message flooding, unnecessary mentions, or disruptive behavior.\n\n"
        "### 📣 9 | No Self-Promotion\n"
        "No links, advertising other communities, businesses, or services, and no unsolicited DM ads "
        "**without staff approval**.\n\n"
        "### 👮 10 | Respect Moderation\n"
        "If staff ask you to stop something, cooperate and raise concerns respectfully.\n\n"
        "### 📚 11 | Follow Platform Rules\n"
        "You must follow Discord's [Community Guidelines](https://discord.com/guidelines) "
        "and [Terms of Service](https://discord.com/terms).\n\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "## ⚖️ ENFORCEMENT\n"
        "Punishments depend on severity and frequency:\n\n"
        "> ⚠️ **Warning** → 🔇 **Mute** → 👢 **Kick** → 🔨 **Ban**\n\n"
        "Staff may act in situations not listed here if it's needed for the health of the community.\n\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "### 🎫 Need help?\n"
        "Open a ticket in <#1565476370606202940> and staff will assist you.\n\n"
        "||@everyone||"
    )
    embed = discord.Embed(
        title=RULES_PANEL_TITLE,
        description=description,
        color=GALAXY_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  SERVER RULES")
    return embed


def _rules_panel_matches(message, embed):
    if not message.embeds:
        return False
    current = message.embeds[0]
    cur_fields = [(f.name, f.value, bool(f.inline)) for f in current.fields]
    new_fields = [(f.name, f.value, bool(f.inline)) for f in embed.fields]
    return (
        (current.title or "") == (embed.title or "")
        and (current.description or "") == (embed.description or "")
        and ((current.footer.text if current.footer else "") or "")
        == ((embed.footer.text if embed.footer else "") or "")
        and current.color == embed.color
        and cur_fields == new_fields
    )


async def sync_rules_panel():
    """Send the rules panel once; on later startups only edit if it changed."""
    await bot.wait_until_ready()
    for guild in bot.guilds:
        channel = await fetch_guild_text_channel(guild, RULES_PANEL_CHANNEL_ID)
        if channel is None or not hasattr(channel, "send"):
            continue
        try:
            embed = build_rules_panel_embed()
            row = db.execute(
                "SELECT channel_id, message_id FROM panel_messages WHERE guild_id=? AND panel_key=?",
                (guild.id, RULES_PANEL_KEY),
            ).fetchone()

            existing = None
            if row and int(row[0]) == channel.id:
                try:
                    existing = await channel.fetch_message(int(row[1]))
                except discord.NotFound:
                    existing = None

            if existing is not None:
                if not _rules_panel_matches(existing, embed):
                    await existing.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                    logger.info("Rules panel edited in guild %s", guild.id)
                else:
                    logger.info("Rules panel already up to date in guild %s", guild.id)
                continue

            # First post only — no content pings.
            sent = await channel.send(
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            db.execute(
                "INSERT INTO panel_messages(guild_id, panel_key, channel_id, message_id) VALUES(?,?,?,?) "
                "ON CONFLICT(guild_id, panel_key) DO UPDATE SET "
                "channel_id=excluded.channel_id, message_id=excluded.message_id",
                (guild.id, RULES_PANEL_KEY, channel.id, sent.id),
            )
            db.commit()
            logger.info("Rules panel posted in guild %s (message %s)", guild.id, sent.id)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not post/edit the rules panel in guild %s", guild.id)
        except Exception:
            logger.exception("Rules panel sync failed in guild %s", guild.id)


# #############################################################################
# PART 6: AUTO PROMOTIONS / DEMOTIONS
# A Co-Owner+ posts a message like:
#
#   PROMOTIONS
#   Aerox --> @Assistant Staff Manager
#   Crispy --> @Head Admin
#   DEMOTIONS
#   brant --> @Trial Moderator
#   Astral --> off staff team
#
# in PROMOTION_CHANNEL_ID and the bot handles the roles automatically:
#   - finds each person (mention, ID, or name among members of the Staff Team role)
#   - gives them the role after the arrow
#   - takes away their old staff-ladder role(s)
#   - "off staff team" (or removed/fired/etc.) takes ALL their ladder roles + Staff Team
# The same thing works manually: reply to the post (or give its message ID/link)
# with  +staffupdate   (aliases: +promote, +promotions)
# #############################################################################
PROMOTION_CHANNEL_ID = 1565476371076087864  # staff update / promotions
STAFF_TEAM_ROLE_ID = 1565476366521212957  # staff team

# Staff ladder, lowest -> highest. Only these roles can be given/taken by this system.
# Reorder or add roles here if your ladder differs.
PROMOTION_LADDER = tuple(ROLE_IDS[k] for k in (  # keys missing from ROLE_IDS are skipped below
    "trial_moderator", "moderator", "senior_moderator", "head_moderator",
    "admin", "junior_admin", "senior_admin", "head_admin",
    "assistant_staff_manager", "staff_manager", "server_manager", "manager",
    "assistant_head_manager", "head_manager", "trial_director", "head_director",
) if ROLE_IDS.get(k))
STAFF_UPDATE_ROLE_IDS = set(RESET_COINS_ROLE_IDS)   # Co-Owner and above only
# Strong phrases mean "take everything" (all ladder roles + Staff Team).
STAFF_STRONG_REMOVE_KEYWORDS = (
    "off staff", "off the staff", "fired", "terminated", "resign", "left staff", "no longer staff",
)
# Weak words only count as "take everything" when no specific role is named.
STAFF_REMOVE_KEYWORDS = STAFF_STRONG_REMOVE_KEYWORDS + ("removed", "remove", "none")
# In a DEMOTIONS section (or a line saying demoted/remove/take), the role listed is TAKEN AWAY
# instead of given. Set to False to make demotions give the listed role (demote *to* it).
DEMOTION_TAKES_ROLE = True
STAFF_ARROW_RE = re.compile(r"\s*(?:-+>|=+>|[-–]+>|→|➜|➡️?)\s*")

db.execute("""CREATE TABLE IF NOT EXISTS staff_updates_done (
    guild_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, message_id)
)""")
db.commit()


def can_run_staff_updates(member):
    return bool(
        member is not None
        and (
            member.id in SPECIAL_USERS
            or member.id == getattr(member.guild, "owner_id", None)
            or member_role_ids(member) & STAFF_UPDATE_ROLE_IDS
        )
    )


def _norm_name(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", str(text or ""))).strip().casefold()


def _message_plain_text(message):
    parts = [message.content or ""]
    for emb in message.embeds:
        if emb.title:
            parts.append(emb.title)
        if emb.description:
            parts.append(emb.description)
        for field in emb.fields:
            parts.append(f"{field.name}\n{field.value}")
    return "\n".join(parts)


def parse_staff_update_text(text):
    """Return [{'section','who','target','line'}] for every 'name --> role' line."""
    entries, section = [], None
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        has_arrow = bool(STAFF_ARROW_RE.search(line))
        low = line.casefold()
        if not has_arrow:
            # A header line (no pings in it) just switches the section.
            if "<@" not in line and "promotion" in low:
                section = "promotion"
                continue
            if "<@" not in line and "demotion" in low:
                section = "demotion"
                continue
            # No arrow: keep the line, it gets split into person + role later.
            entries.append({"section": section, "who": None, "target": None, "line": line, "arrow": False})
            continue
        left, right = STAFF_ARROW_RE.split(line, maxsplit=1)
        left = re.sub(r"^[\s>*\-•·#~`]+", "", left).strip(" *~`")
        right = right.strip()
        if left and right:
            entries.append({"section": section, "who": left, "target": right, "line": line, "arrow": True})
    return entries


_LOOSE_FILLER_WORDS = {
    "is", "now", "to", "as", "a", "an", "the", "promoted", "demoted", "promote", "demote",
    "gets", "get", "got", "will", "be", "becomes", "become", "moved", "move", "new", "role",
    "rank", "of",
}


def _split_loose_line(guild, line):
    """Split a line with NO arrow into (person, role-text), or None if it isn't a staff change.

    Works for things like:
      @Geek @Trial Moderator        @Geek Trial Moderator        @Geek - trial mod
      Geek Trial Moderator          Geek is now Head Admin       @Astral off staff team
    """
    text = re.sub(r"^[\s>*\-•·#~`]+", "", line).strip(" *~`")

    # 1) A user ping: that's the person, everything else is the role text.
    user_ping = re.search(r"<@!?(\d{15,22})>", text)
    if user_ping:
        rest = (text[:user_ping.start()] + " " + text[user_ping.end():]).strip()
        rest = re.sub(r"^[\s:,\-–-]+|[\s:,\-–-]+$", "", rest)
        return (user_ping.group(0), rest) if rest else None

    # 2) A role ping (ignoring the Staff Team ping): the name before it is the person.
    for role_ping in re.finditer(r"<@&(\d{15,22})>", text):
        if int(role_ping.group(1)) == STAFF_TEAM_ROLE_ID:
            continue
        who = re.sub(r"[\s:,\-–-]+$", "", text[:role_ping.start()]).strip()
        return (who, text[role_ping.start():]) if who else None

    # 3) Plain text: find a staff role name (or "off staff team") inside the line.
    cleaned = _norm_name(text)
    if not cleaned:
        return None
    phrases = []
    for kw in STAFF_REMOVE_KEYWORDS:
        if kw != "none":
            phrases.append(_norm_name(kw))
    abbreviations = {"moderator": "mod", "senior": "sr", "junior": "jr", "assistant": "asst"}
    for rid in PROMOTION_LADDER:
        role = guild.get_role(rid)
        if role is None or not _norm_name(role.name):
            continue
        variants = [[]]
        for word in _norm_name(role.name).split():
            options = [word] + ([abbreviations[word]] if word in abbreviations else [])
            variants = [v + [o] for v in variants for o in options]
        phrases.extend(" ".join(v) for v in variants)

    best = None  # (start, -length, end)
    for phrase in phrases:
        if not phrase:
            continue
        found = re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", cleaned)
        if found:
            candidate = (found.start(), -len(phrase), found.end())
            if best is None or candidate < best:
                best = candidate
    if best is None:
        return None
    words = cleaned[:best[0]].split()
    while words and words[-1] in _LOOSE_FILLER_WORDS:
        words.pop()
    who = " ".join(words)
    return (who, cleaned[best[0]:]) if who else None


async def _resolve_staff_member(guild, who):
    """Find the member for a mention / ID / name (names are searched among Staff Team holders)."""
    found = re.search(r"<@!?(\d{15,22})>", who) or re.fullmatch(r"(\d{15,22})", who.strip())
    if found:
        uid = int(found.group(1))
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                member = None
        return member, (None if member else "that user isn't in the server")

    staff_role = guild.get_role(STAFF_TEAM_ROLE_ID)
    pool = list(staff_role.members) if staff_role else []
    if not pool:
        return None, "I can't see anyone with the Staff Team role (is the role ID right?)"
    wanted = _norm_name(who)
    if not wanted:
        return None, "no name given"

    def names(m):
        return {_norm_name(x) for x in (m.display_name, m.name, getattr(m, "global_name", None)) if x}

    for matcher in (
        lambda n: wanted == n,
        lambda n: n.startswith(wanted),
        lambda n: wanted in n,
    ):
        hits = [m for m in pool if any(matcher(n) for n in names(m))]
        if len(hits) == 1:
            return hits[0], None
        if len(hits) > 1:
            return None, "more than one staff member matches that name (use a mention or ID)"
    return None, "no Staff Team member found with that name"


def _resolve_target_roles(guild, target_text):
    """Return (roles, remove_all, error) for the text after the arrow."""
    roles = []
    for rid in re.findall(r"<@&(\d{15,22})>", target_text):
        role = guild.get_role(int(rid))
        if role:
            roles.append(role)
    if roles:
        return roles, False, None
    low = target_text.casefold()
    if any(k in low for k in STAFF_STRONG_REMOVE_KEYWORDS):
        return [], True, None

    # No role ping: match the typed text against the staff ladder role names.
    # Handles "Trial Moderator", "trial mod", "sr mod", "jr admin", "promoted to head admin", etc.
    aliases = {"mod": "moderator", "mods": "moderator", "sr": "senior", "jr": "junior", "asst": "assistant"}
    cleaned = " ".join(aliases.get(w, w) for w in _norm_name(target_text).split())
    ladder = []
    for rid in PROMOTION_LADDER:
        role = guild.get_role(rid)
        if role and _norm_name(role.name):
            ladder.append((role, _norm_name(role.name)))
    for role, name in ladder:
        if name == cleaned:
            return [role], False, None
    inside = [
        (role, name) for role, name in ladder
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", cleaned)
    ]
    if inside:
        # "senior moderator" beats "moderator" when both appear in the text
        return [max(inside, key=lambda pair: len(pair[1]))[0]], False, None
    if any(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", low) for k in ("removed", "remove", "none")):
        return [], True, None
    return [], False, "I couldn't tell which role that is (use the role's name after the arrow)"


async def _apply_staff_change(guild, member, new_role, remove_all, take_away=False):
    """Give new_role (if any), then take away old ladder roles. Returns (ok, detail).

    take_away=True (demotions): new_role is TAKEN AWAY from the member and nothing is given.
    """
    me = guild.me
    if me is None:
        return False, "I couldn't resolve my own member"
    if not me.guild_permissions.manage_roles:
        return False, "I need the **Manage Roles** permission"

    if take_away and new_role is not None:
        if new_role.id not in PROMOTION_LADDER:
            return False, f"{new_role.mention} isn't a role this system can take away"
        if new_role not in member.roles:
            return True, f"they don't have {new_role.mention}, nothing to remove"
        if new_role.managed or new_role >= me.top_role:
            return False, f"my bot role must be **above** {new_role.mention} to remove it"
        try:
            await member.remove_roles(new_role, reason="Staff demotion (auto)")
        except discord.Forbidden:
            return False, "Discord blocked the role change (check my role is above theirs)"
        except discord.HTTPException:
            logger.exception("Staff demotion failed for %s", member.id)
            return False, "Discord couldn't complete the role change"
        return True, f"removed {new_role.mention}"

    ladder = [r for r in (guild.get_role(rid) for rid in PROMOTION_LADDER) if r]
    staff_role = guild.get_role(STAFF_TEAM_ROLE_ID)

    if new_role is not None:
        if new_role.id not in PROMOTION_LADDER:
            return False, f"{new_role.mention} isn't a role this system can hand out"
        if new_role.managed or new_role >= me.top_role:
            return False, f"my bot role must be **above** {new_role.mention} to give it"

    to_remove = [r for r in ladder if r in member.roles and r != new_role]
    if remove_all and staff_role is not None and staff_role in member.roles:
        to_remove.append(staff_role)
    removable = [r for r in to_remove if not r.managed and r < me.top_role]
    skipped = [r for r in to_remove if r not in removable]

    reason = "Staff promotion/demotion (auto)"
    try:
        # Give the new role first so nobody is ever left with no staff role mid-change.
        if new_role is not None and new_role not in member.roles:
            await member.add_roles(new_role, reason=reason)
        if removable:
            await member.remove_roles(*removable, reason=reason)
    except discord.Forbidden:
        return False, "Discord blocked the role change (check my role is above theirs)"
    except discord.HTTPException:
        logger.exception("Staff role change failed for %s", member.id)
        return False, "Discord couldn't complete the role change"

    parts = []
    if new_role is not None:
        parts.append(f"gave {new_role.mention}")
    if removable:
        parts.append("removed " + ", ".join(r.mention for r in removable))
    if not parts:
        parts.append("nothing to change")
    detail = "; ".join(parts)
    if skipped:
        detail += " (couldn't remove " + ", ".join(r.mention for r in skipped) + " - my role is too low)"
    return True, detail


async def process_staff_update_message(message, *, announce=True):
    """Run every 'name --> role' line in a message. Returns number of lines handled, or None if already done."""
    guild = message.guild
    entries = parse_staff_update_text(_message_plain_text(message))
    if not entries:
        return 0
    claim = db.execute(
        "INSERT OR IGNORE INTO staff_updates_done(guild_id, message_id) VALUES(?,?)",
        (guild.id, message.id),
    )
    db.commit()
    if claim.rowcount == 0:
        return None

    lines, ok_count, attempted = [], 0, 0
    for entry in entries:
        loose = not entry.get("arrow", True)
        who, target = entry["who"], entry["target"]
        if loose:
            # No arrow on this line. Only act when both a person and a role are clear;
            # ordinary chat lines are ignored silently.
            split = _split_loose_line(guild, entry["line"])
            if split is None:
                continue
            who, target = split
        shown = discord.utils.escape_markdown(discord.utils.escape_mentions(who))[:60]
        member, err = await _resolve_staff_member(guild, who)
        if member is None:
            if not loose:
                attempted += 1
                lines.append(f"⚠️ **{shown}** - {err}")
            continue
        roles, remove_all, role_err = _resolve_target_roles(guild, target)
        if role_err:
            if not loose:
                attempted += 1
                lines.append(f"⚠️ {member.mention} - {role_err}")
            continue
        attempted += 1
        if len(roles) > 1:
            lines.append(f"⚠️ {member.mention} - more than one role was pinged; use one role per line")
            continue
        new_role = roles[0] if roles else None
        take_away = bool(
            DEMOTION_TAKES_ROLE and new_role is not None and not remove_all
            and (
                entry["section"] == "demotion"
                or re.search(r"(?<!\w)(demot\w*|take|taken|remove|removed)(?!\w)", entry["line"], re.I)
            )
        )
        ok, detail = await _apply_staff_change(guild, member, new_role, remove_all, take_away=take_away)
        if ok:
            ok_count += 1
            if remove_all:
                tag = "off staff team"
            elif take_away:
                tag = "demotion"
            else:
                tag = "promotion" if entry["section"] == "promotion" else "update"
            lines.append(f"✅ {member.mention} - {tag}: {detail}")
        else:
            lines.append(f"⚠️ {member.mention} - {detail}")

    if attempted == 0:
        # Nothing in this message was a staff change (just chat), so don't mark it as used.
        db.execute("DELETE FROM staff_updates_done WHERE guild_id=? AND message_id=?", (guild.id, message.id))
        db.commit()
        return 0

    # The summary goes to the logs channel only; nothing is posted in the promotions channel.
    summary = discord.Embed(
        title="RNG  /  STAFF UPDATE",
        description=("\n".join(lines)[:3700] + f"\n\n[Jump to post]({message.jump_url})"),
        color=SUCCESS_COLOR if ok_count == attempted else WARN_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    summary.set_footer(text=f"RNG  ·  {ok_count}/{attempted} applied  ·  STAFF LOG")
    asyncio.create_task(send_mod_log(guild, summary))
    return attempted


async def _staff_update_listener(message):
    """Auto-detect promotion/demotion posts in the configured channel (Co-Owner+ posters only)."""
    if message.guild is None or message.author.bot:
        return
    if message.channel.id != PROMOTION_CHANNEL_ID:
        return
    if (message.content or "").startswith(PREFIX):
        return
    member = message.guild.get_member(message.author.id)
    if not can_run_staff_updates(member):
        return
    try:
        await process_staff_update_message(message)
    except Exception:
        logger.exception("Automatic staff update failed for message %s", message.id)


bot.add_listener(_staff_update_listener, "on_message")


def require_staff_update_access():
    async def predicate(ctx):
        return ctx.guild is not None and can_run_staff_updates(ctx.author)
    return commands.check(predicate)


@bot.command(name="staffupdate", aliases=["promote", "promotions", "demotions", "staffchanges"])
@commands.guild_only()
@require_staff_update_access()
async def staffupdate_cmd(ctx, message_ref: str = None):
    """Co-Owner+: apply a promotions/demotions post. Reply to it, or give its message ID/link."""
    target = None
    try:
        if ctx.message.reference and ctx.message.reference.message_id:
            target = await ctx.channel.fetch_message(ctx.message.reference.message_id)
        elif message_ref:
            found = re.findall(r"\d{15,22}", message_ref)
            if found:
                msg_id = int(found[-1])
                for channel in (ctx.channel, await fetch_guild_text_channel(ctx.guild, PROMOTION_CHANNEL_ID)):
                    if channel is None:
                        continue
                    try:
                        target = await channel.fetch_message(msg_id)
                        break
                    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                        continue
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        target = None
    if target is None:
        return await ctx.send(
            f"Reply to the promotions post with `{PREFIX}staffupdate`, "
            f"or use `{PREFIX}staffupdate <message id or link>`."
        )
    result = await process_staff_update_message(target)
    if result is None:
        return await ctx.send("That post was already processed, so I didn't change any roles again.")
    if result == 0:
        return await ctx.send(
            "I couldn't find any `name --> role` lines in that message."
        )
    try:
        await ctx.message.add_reaction("✅")
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        pass

# #############################################################################
# PART 7: NATURAL-LANGUAGE "give role"
# Paste this block ABOVE the line:   if not TOKEN:
#
# Staff (Perm 6 only - Main Founder / Founder / Co-Owner, plus specials/owner).
# +addrole stays Perm 5+. Natural chat phrases only:
#   give @user Trial Moderator          give role @user Event Host
#   give Trial Moderator to @user       give @Event Host @user   (role ping + user ping)
#   give Geek Trial Moderator           (person by name, role by exact name)
#   give Geek the Event Host role       (reply to someone: "give Event Host")
# If the bot can't tell WHO and WHICH ROLE, it stays silent (normal chat is ignored).
# Role hierarchy / permission checks are the same ones +addrole uses.
# ############################################################################# 
from types import SimpleNamespace

NATURAL_GIVE_RE = re.compile(
    r"^\s*(?:pls\s+|please\s+)?(?:give|grant|add)\s+(?:the\s+)?(?:role\s+)?(.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _clean_give_text(text):
    text = re.sub(r"<@!?\d{15,22}>|<@&\d{15,22}>", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" :,-–-")
    # trim connector words from both ends: "Event Host to" / "to Event Host"
    while True:
        new = re.sub(r"^(?:to|for|the|role)\s+|\s+(?:to|for|role)$", "", text, flags=re.I).strip(" :,-–-")
        if new == text:
            return text
        text = new


def _find_member_by_name(guild, name):
    wanted = _norm_name(name)
    if not wanted:
        return None

    def names(m):
        return {_norm_name(x) for x in (m.display_name, m.name, getattr(m, "global_name", None)) if x}

    for matcher in (lambda n: n == wanted, lambda n: n.startswith(wanted)):
        hits = [m for m in guild.members if not m.bot and any(matcher(n) for n in names(m))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return None  # ambiguous, so don't guess
    return None


def _find_role_exact(guild, name):
    wanted = _norm_name(name)
    if not wanted:
        return None
    hits = [r for r in guild.roles if not r.is_default() and _norm_name(r.name) == wanted]
    return hits[0] if len(hits) == 1 else None


def _role_similarity(wanted, name):
    """0..1 similarity that forgives typos and a cut-off ending ("manage" for "manager")."""
    import difflib
    scores = [difflib.SequenceMatcher(None, wanted, name).ratio()]
    if len(name) > len(wanted):
        scores.append(difflib.SequenceMatcher(None, wanted, name[: len(wanted) + 1]).ratio())
    return max(scores)


def _find_role_typo(guild, name):
    """Closest role name when the text has typos (e.g. "assitant staff manage" -> ASISTANT STAFF MANAGER).
    Only answers when ONE role is clearly the best match, so it never guesses between two."""
    wanted = _norm_name(name)
    if len(wanted) < 4:
        return None
    scored = []
    for r in guild.roles:
        if r.is_default() or r.managed:
            continue
        rn = _norm_name(r.name)
        if rn:
            scored.append((_role_similarity(wanted, rn), r))
    if not scored:
        return None
    scored.sort(key=lambda t: t[0], reverse=True)
    best = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    if best[0] >= 0.80 and best[0] - second >= 0.08:
        return best[1]
    return None


def _find_role_fuzzy(guild, name, typo=True):
    """Exact role name first, then (3+ letters) a unique 'starts with', then a unique 'contains',
    then (typo=True) the clearly closest spelling. Ambiguous partials return None so the bot never
    guesses between two roles."""
    exact = _find_role_exact(guild, name)
    if exact is not None:
        return exact
    wanted = _norm_name(name)
    if len(wanted) < 3:
        return None
    roles = [r for r in guild.roles if not r.is_default() and not r.managed]
    for tier in (lambda n: n.startswith(wanted), lambda n: wanted in n):
        hits = [r for r in roles if tier(_norm_name(r.name))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            return _find_role_typo(guild, name) if typo else None
    return _find_role_typo(guild, name) if typo else None


async def _find_member_fuzzy(guild, text):
    """Member by partial name (nickname / display name / username), same rules as the commands.
    Needs 3+ letters unless it is an exact name. Ambiguous -> None."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        found = await _fuzzy_member(guild, text)
    except commands.BadArgument:
        return None
    if found is None or found.bot:
        return None
    if len(_norm_name(text)) < 3 and _norm_name(text) not in {_norm_name(n) for n in (found.nick, found.display_name, found.global_name, found.name) if n}:
        return None
    return found


async def _natural_give_parse(message, rest):
    """Return (member, role) or (None, None)."""
    guild = message.guild
    ctx_like = SimpleNamespace(guild=guild)

    role = None
    for rid in re.findall(r"<@&(\d{15,22})>", rest):
        r = guild.get_role(int(rid))
        if r is not None:
            role = r
            break

    member = None
    user_ping = re.search(r"<@!?(\d{15,22})>", rest)
    if user_ping:
        uid = int(user_ping.group(1))
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                member = None

    leftover = _clean_give_text(rest)

    # Role ping + user ping
    if member is not None and role is not None:
        return member, role
    # User ping, role typed by name
    if member is not None:
        if leftover:
            role = _find_role_fuzzy(guild, leftover) or await find_role_by_name(ctx_like, leftover)
        return (member, role) if role else (None, None)
    # Role ping, person typed by name (or reply)
    if role is not None:
        if leftover:
            member = await _find_member_fuzzy(guild, leftover)
        if member is None and message.reference and message.reference.message_id:
            member = await _replied_member(message)
        return (member, role) if member else (None, None)

    # Nothing pinged: work it out from plain words.
    if not leftover:
        return None, None
    is_reply = bool(message.reference and message.reference.message_id)
    pairs = []
    to_split = re.split(r"\s+to\s+", leftover, flags=re.I)
    if len(to_split) >= 2:                      # "<role> to <person>"
        pairs.append((to_split[-1], " to ".join(to_split[:-1])))
    words = leftover.split()
    for i in range(1, len(words)):               # "<person> <role>"
        pairs.append((" ".join(words[:i]), " ".join(words[i:])))
    # Reply + the whole text is exactly a role ("give Event Host")
    if is_reply:
        r = _find_role_exact(guild, leftover)
        if r:
            m = await _replied_member(message)
            if m:
                return m, r
    # Strict spelling first, then forgive typos ("give assitant staff manage").
    for typo in (False, True):
        if typo and is_reply:
            r = _find_role_fuzzy(guild, leftover, typo=True)
            if r:
                m = await _replied_member(message)
                if m:
                    return m, r
        for person_text, role_text in pairs:
            r = _find_role_fuzzy(guild, _clean_give_text(role_text), typo=typo)
            m = await _find_member_fuzzy(guild, person_text) if r else None
            if m and r:
                return m, r
        if not typo and is_reply:
            r = _find_role_fuzzy(guild, leftover, typo=False)
            if r:
                m = await _replied_member(message)
                if m:
                    return m, r
    return None, None


async def _replied_member(message):
    try:
        ref = message.reference.resolved
        if ref is None:
            ref = await message.channel.fetch_message(message.reference.message_id)
        author = getattr(ref, "author", None)
        if author is None or author.bot:
            return None
        member = message.guild.get_member(author.id)
        if member is None:
            member = await message.guild.fetch_member(author.id)
        return member
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, AttributeError):
        return None


# DRC, Senior DRC and Head Director may also use the typed "give" / "take" phrases.
NATURAL_ROLE_EXTRA_IDS = {ROLE_IDS["spongebob"], ROLE_IDS["marcelthegoat"], ROLE_IDS["server_manager"]}


async def _natural_give_listener(message):
    if message.guild is None or message.author.bot:
        return
    content = message.content or ""
    if not content or content.startswith(PREFIX):
        return
    match = NATURAL_GIVE_RE.match(content)
    if not match:
        return

    author = message.guild.get_member(message.author.id)
    if author is None:
        return
    # Perm 6 only (Founder/Co-Owner ladder), special users, or the server owner.
    # +addrole / +delrole remain Perm 5+.
    if not (
        author.id in SPECIAL_USERS
        or author.id == message.guild.owner_id
        or has_staff_rank(author, 6)
        or has_any_role(author, NATURAL_ROLE_EXTRA_IDS)
    ):
        return

    try:
        member, role = await _natural_give_parse(message, match.group(1))
        if member is None or role is None:
            return  # couldn't tell who/what: probably just chat
        ctx = await bot.get_context(message, cls=RNGContext)
        # Reuses all the hierarchy checks, logging and replies from +addrole.
        await update_member_role(ctx, member, str(role.id), adding=True)
    except Exception:
        logger.exception("Natural-language role give failed for message %s", message.id)


bot.add_listener(_natural_give_listener, "on_message")
# #############################################################################
# PART 8: NATURAL-LANGUAGE "take role"
# Paste this block BELOW Part 7 (natural_role_give.py) and above:  if not TOKEN:
# It reuses helpers from Part 7, so Part 7 must be in the file too.
#
# Staff (Perm 6 only - Main Founder / Founder / Co-Owner, plus specials/owner).
# +delrole stays Perm 5+. Natural chat phrases only:
#   take @user Trial Moderator          take role @user Event Host
#   take Event Host from @user          remove Event Host from Geek
#   take @Event Host @user              (role ping + user ping)
#   take Geek Trial Moderator           (person by name, role by exact name)
#   reply to someone:  take Event Host
# Silent if it can't tell WHO and WHICH ROLE.
# #############################################################################
NATURAL_TAKE_RE = re.compile(
    r"^\s*(?:pls\s+|please\s+)?(?:take|remove|revoke|strip)\s+(?:the\s+)?(?:role\s+)?(.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _clean_take_text(text):
    text = re.sub(r"<@!?\d{15,22}>|<@&\d{15,22}>", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" :,-–-")
    while True:
        new = re.sub(r"^(?:from|off|the|role)\s+|\s+(?:from|off|role)$", "", text, flags=re.I).strip(" :,-–-")
        if new == text:
            return text
        text = new


async def _natural_take_parse(message, rest):
    """Return (member, role) or (None, None)."""
    guild = message.guild
    ctx_like = SimpleNamespace(guild=guild)

    role = None
    for rid in re.findall(r"<@&(\d{15,22})>", rest):
        r = guild.get_role(int(rid))
        if r is not None:
            role = r
            break

    member = None
    user_ping = re.search(r"<@!?(\d{15,22})>", rest)
    if user_ping:
        uid = int(user_ping.group(1))
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                member = None

    leftover = _clean_take_text(rest)

    if member is not None and role is not None:
        return member, role
    if member is not None:
        if leftover:
            role = _find_role_fuzzy(guild, leftover) or await find_role_by_name(ctx_like, leftover)
        return (member, role) if role else (None, None)
    if role is not None:
        if leftover:
            member = await _find_member_fuzzy(guild, leftover)
        if member is None and message.reference and message.reference.message_id:
            member = await _replied_member(message)
        return (member, role) if member else (None, None)

    if not leftover:
        return None, None
    is_reply = bool(message.reference and message.reference.message_id)
    pairs = []
    from_split = re.split(r"\s+(?:from|off)\s+", leftover, flags=re.I)
    if len(from_split) >= 2:                     # "<role> from <person>"
        pairs.append((from_split[-1], " from ".join(from_split[:-1])))
    words = leftover.split()
    for i in range(1, len(words)):               # "<person> <role>"
        pairs.append((" ".join(words[:i]), " ".join(words[i:])))
    if is_reply:
        r = _find_role_exact(guild, leftover)
        if r:
            m = await _replied_member(message)
            if m:
                return m, r
    for typo in (False, True):
        if typo and is_reply:
            r = _find_role_fuzzy(guild, leftover, typo=True)
            if r:
                m = await _replied_member(message)
                if m:
                    return m, r
        for person_text, role_text in pairs:
            r = _find_role_fuzzy(guild, _clean_take_text(role_text), typo=typo)
            m = await _find_member_fuzzy(guild, person_text) if r else None
            if m and r:
                return m, r
        if not typo and is_reply:
            r = _find_role_fuzzy(guild, leftover, typo=False)
            if r:
                m = await _replied_member(message)
                if m:
                    return m, r
    return None, None


async def _natural_take_listener(message):
    if message.guild is None or message.author.bot:
        return
    content = message.content or ""
    if not content or content.startswith(PREFIX):
        return
    match = NATURAL_TAKE_RE.match(content)
    if not match:
        return

    author = message.guild.get_member(message.author.id)
    if author is None:
        return
    if not (
        author.id in SPECIAL_USERS
        or author.id == message.guild.owner_id
        or has_staff_rank(author, 6)
        or has_any_role(author, NATURAL_ROLE_EXTRA_IDS)
    ):
        return

    try:
        member, role = await _natural_take_parse(message, match.group(1))
        if member is None or role is None:
            return
        ctx = await bot.get_context(message, cls=RNGContext)
        await update_member_role(ctx, member, str(role.id), adding=False)
    except Exception:
        logger.exception("Natural-language role take failed for message %s", message.id)


bot.add_listener(_natural_take_listener, "on_message")

# #############################################################################
# PART 9: LOA (leave of absence) + STAFF MESSAGE LOGS
#
#  +loa                   Opens a form (time, reason, handoff notes). Or type it: +loa 3d family trip | Sam covers
#                         - report goes to the LOA channel with Extend / End buttons (edited in place)
#                         - adds [LOA] to their current nickname, restored when they return
#                         - auto-return, DM reminder 24h before the end, pings on them get an "on LOA" notice
#  +loaextend <time>      Add time (Perm 5+ can do it for others)     /loa  slash version
#  +loaend [@staff]       Come back early (Perm 5+ can end someone else's LOA)
#  +loalist / +loahistory Who is away now / past LOAs and 90-day totals
#
#  Message logs: every deleted/edited message is posted to the message-logs
#  channel (and saved for 14 days). Staff (Perm 1+) can look them up with
#  +msglogs / /msglogs, and ONLY the staff member sees the result
#  (/msglogs is ephemeral, +msglogs deletes the command and DMs the result).
# #############################################################################
LOA_CHANNEL_ID = 1565476371273097258  # loa
MESSAGE_LOG_CHANNEL_ID = 1565476371436802166  # logs (shared)
LOA_TAG = "[LOA]"
LOA_MAX_SECONDS = 90 * 86400
LOA_END_WORDS = {"end", "return", "back", "over", "done", "finish", "off"}
LOA_DURATION_RE = re.compile(
    r"\d+(?:\.\d+)?(?:s|sec|secs|m|min|mins|h|hr|hrs|d|day|days|w|wk|wks|week|weeks)", re.IGNORECASE
)
MSGLOG_KEEP_DAYS = 14

db.execute("""CREATE TABLE IF NOT EXISTS loa (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    original_nick TEXT,
    loa_nick TEXT,
    nick_changed INTEGER NOT NULL DEFAULT 0,
    started_at REAL NOT NULL,
    ends_at REAL,
    PRIMARY KEY (guild_id, user_id)
)""")
db.execute("""CREATE TABLE IF NOT EXISTS message_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    message_id INTEGER,
    kind TEXT NOT NULL,
    before_text TEXT,
    after_text TEXT,
    created_at REAL NOT NULL
)""")
db.execute("CREATE INDEX IF NOT EXISTS idx_message_logs_lookup ON message_logs(guild_id, user_id, created_at)")
db.commit()


# ------------------------------- LOA ---------------------------------------
LOA_ROLE_ID = 1565476366521212953  # loa role
LOA_MIN_SECONDS = 3600             # shortest LOA: 1 hour
LOA_REMINDER_SECONDS = 86400       # DM a "your LOA ends soon" reminder this long before the end
LOA_REMINDER_MIN_TOTAL = 2 * 86400 # only LOAs at least this long get that reminder
LOA_NOTICE_COOLDOWN = 45           # seconds between "X is on LOA" notices per person per channel

for _col in (
    "notes TEXT", "report_channel_id INTEGER", "report_message_id INTEGER",
    "rank_role_id INTEGER", "reminded INTEGER NOT NULL DEFAULT 0",
):
    try:
        db.execute(f"ALTER TABLE loa ADD COLUMN {_col}")
    except sqlite3.OperationalError:
        pass  # column already exists
db.execute("""CREATE TABLE IF NOT EXISTS loa_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    reason TEXT,
    started_at REAL NOT NULL,
    ended_at REAL NOT NULL,
    auto INTEGER NOT NULL DEFAULT 0
)""")
db.execute("CREATE INDEX IF NOT EXISTS idx_loa_history_lookup ON loa_history(guild_id, user_id, ended_at)")
db.commit()

_LOA_UNIT = r"(?:weeks?|wks?|w|days?|d|hours?|hrs?|h|minutes?|mins?|m)"
_LOA_PART = rf"\d+(?:\.\d+)?\s*{_LOA_UNIT}(?![a-z])"
LOA_PART_RE = re.compile(rf"(\d+(?:\.\d+)?)\s*({_LOA_UNIT})(?![a-z])", re.IGNORECASE)
LOA_LEAD_RE = re.compile(rf"^\s*((?:{_LOA_PART}\s*(?:(?:,|and|&)\s*(?=\d))?\s*)+)", re.IGNORECASE)


def _loa_seconds(duration_text):
    total = 0.0
    for number, unit in LOA_PART_RE.findall(duration_text):
        unit = unit.lower()
        mult = 604800 if unit.startswith("w") else 86400 if unit.startswith("d") else 3600 if unit.startswith("h") else 60
        total += float(number) * mult
    return int(round(total))


def split_loa_duration(text):
    """Pull a leading duration like '3d', '1w2d' or '2 weeks and 3 days' off a string.

    Returns (seconds or None, the rest of the text)."""
    text = (text or "").strip()
    match = LOA_LEAD_RE.match(text)
    if not match:
        return None, text
    return _loa_seconds(match.group(1)), text[match.end():].strip()


def parse_loa_duration_exact(text):
    """The whole string must be a duration. Raises ValueError otherwise."""
    seconds, rest = split_loa_duration(text)
    if seconds is None or rest:
        raise ValueError("not a duration")
    return seconds


def nick_edit_blocker(guild, member):
    """Why the bot can't rename this member (None if it should be able to).
    Discord itself forbids bots from renaming the server owner or anyone whose highest role is
    equal to or above the bot's highest role. No code can get around that."""
    me = guild.me
    if me is None:
        return None
    if member.id == guild.owner_id:
        return "Discord never lets a bot rename the server owner"
    if not me.guild_permissions.manage_nicknames and not me.guild_permissions.administrator:
        return "I'm missing the Manage Nicknames permission"
    if member.top_role >= me.top_role:
        return f"their highest role ({member.top_role.name}) is above mine - drag my bot role higher in Server Settings > Roles"
    return None


def build_loa_nick(current_name):
    """Current name + ' [LOA]', trimmed so it fits Discord's 32-character nickname limit."""
    suffix = f" {LOA_TAG}"
    base = (current_name or "").strip()
    if base.endswith(suffix):
        return base
    room = 32 - len(suffix)
    if len(base) > room:
        base = base[: room - 1].rstrip() + "…"
    return base + suffix


LOA_COLUMNS = (
    "user_id", "reason", "original_nick", "loa_nick", "nick_changed", "started_at", "ends_at",
    "notes", "report_channel_id", "report_message_id", "rank_role_id", "reminded",
)


def get_loa(guild_id, user_id):
    row = db.execute(
        f"SELECT {', '.join(LOA_COLUMNS)} FROM loa WHERE guild_id=? AND user_id=?", (guild_id, user_id)
    ).fetchone()
    return dict(zip(LOA_COLUMNS, row)) if row else None


def _loa_when(ts):
    return f"<t:{int(ts)}:F>  ·  <t:{int(ts)}:R>"


def _safe_text(text, limit=1024):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(text or "")))[:limit]


def build_loa_report_embed(member, rec, *, ended_at=None, ended_by_text=None, nick_text=None):
    """One embed used for the live report AND (edited in place) for the ended report."""
    active = ended_at is None
    uid = rec["user_id"]
    mention = member.mention if member is not None else f"<@{uid}>"
    embed = discord.Embed(
        title="RNG  /  LEAVE OF ABSENCE",
        description=(f"{mention} is on leave of absence." if active
                     else f"{mention} is back from their leave of absence."),
        color=GALAXY_ACCENT if active else SUCCESS_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    if member is not None:
        embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="Staff member", value=f"{mention}\n`{uid}`", inline=True)
    rank = f"<@&{rec['rank_role_id']}>" if rec.get("rank_role_id") else "Unknown"
    embed.add_field(name="Rank", value=rank, inline=True)
    embed.add_field(name="Status", value="🟣 **On LOA**" if active else "🟢 **Ended**", inline=True)
    embed.add_field(name="Started", value=_loa_when(rec["started_at"]), inline=False)
    if active:
        if rec.get("ends_at"):
            total = fmt_remaining(rec["ends_at"] - rec["started_at"])
            embed.add_field(name="Returning", value=f"{_loa_when(rec['ends_at'])}\n*(total length: {total})*", inline=False)
        else:
            embed.add_field(name="Returning", value="No set date. Back when they use `+loaend`.", inline=False)
    else:
        embed.add_field(
            name="Ended",
            value=f"{_loa_when(ended_at)}\nAway for **{fmt_remaining(max(0, ended_at - rec['started_at']))}** · ended by {ended_by_text}",
            inline=False,
        )
    embed.add_field(name="Reason", value=_safe_text(rec["reason"]) or "-", inline=False)
    if rec.get("notes"):
        embed.add_field(name="Handoff notes", value=_safe_text(rec["notes"]), inline=False)
    if nick_text is None:
        nick_text = f"`{rec['loa_nick']}`" if rec.get("nick_changed") else "Not changed"
    embed.add_field(name="Nickname", value=nick_text, inline=False)
    embed.set_footer(text="RNG  ·  LOA REPORTS" + ("" if active else "  ·  closed"))
    return embed


async def _edit_loa_report(guild, rec, embed, view):
    """Edit the report message in place. Returns True if it worked."""
    channel_id, message_id = rec.get("report_channel_id"), rec.get("report_message_id")
    if not channel_id or not message_id:
        return False
    channel = await fetch_guild_text_channel(guild, int(channel_id))
    if channel is None:
        return False
    try:
        msg = await channel.fetch_message(int(message_id))
        await msg.edit(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
        return True
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return False


async def _post_loa_report(guild, embed, view=None):
    """Post a new report. Returns the sent message or None."""
    channel = await fetch_guild_text_channel(guild, LOA_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        logger.warning("LOA channel %s is unavailable in guild %s", LOA_CHANNEL_ID, guild.id)
        return None
    try:
        return await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not post LOA report in channel %s", LOA_CHANNEL_ID)
        return None


async def _dm_member(member, embed):
    if member is None:
        return
    try:
        await member.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        pass


async def _loa_role(guild, member, add):
    if not LOA_ROLE_ID or member is None:
        return
    role = guild.get_role(LOA_ROLE_ID)
    if role is None:
        return
    try:
        if add:
            await member.add_roles(role, reason="Leave of absence")
        else:
            await member.remove_roles(role, reason="Leave of absence ended")
    except (discord.Forbidden, discord.HTTPException):
        logger.warning("Could not update the LOA role for %s", member.id)


async def _fetch_member(guild, user_id):
    member = guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            member = None
    return member


# -- start / extend / end -----------------------------------------------------
async def start_loa(guild, member, seconds, reason, notes=None):
    """Put a staff member on LOA. Returns (ok, embed_or_text)."""
    if get_loa(guild.id, member.id):
        return False, f"You're already on LOA. Use `{PREFIX}loaend` when you're back, or `{PREFIX}loaextend <time>` to add time."
    reason = (reason or "").strip()[:500]
    notes = (notes or "").strip()[:500] or None
    if not reason:
        return False, "A reason is required."

    original_nick = member.nick
    new_nick = build_loa_nick(member.display_name)
    nick_changed = False
    nick_block = None
    try:
        await member.edit(nick=new_nick, reason="Leave of absence")
        nick_changed = True
    except (discord.Forbidden, discord.HTTPException):
        nick_block = nick_edit_blocker(guild, member) or "check my Manage Nicknames permission and role order"
    await _loa_role(guild, member, True)

    now = time.time()
    ends_at = now + seconds if seconds else None
    reminded = 0 if (seconds and seconds >= LOA_REMINDER_MIN_TOTAL) else 1
    db.execute(
        "INSERT OR REPLACE INTO loa(guild_id,user_id,reason,original_nick,loa_nick,nick_changed,started_at,ends_at,"
        "notes,rank_role_id,reminded) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (guild.id, member.id, reason, original_nick, new_nick if nick_changed else None, int(nick_changed),
         now, ends_at, notes, member.top_role.id, reminded),
    )
    db.commit()

    rec = get_loa(guild.id, member.id)
    nick_text = f"`{new_nick}`" if nick_changed else f"Couldn't change it ({nick_block})."
    msg = await _post_loa_report(guild, build_loa_report_embed(member, rec, nick_text=nick_text), LoaReportView())
    if msg is not None:
        db.execute(
            "UPDATE loa SET report_channel_id=?, report_message_id=? WHERE guild_id=? AND user_id=?",
            (msg.channel.id, msg.id, guild.id, member.id),
        )
        db.commit()

    confirm = discord.Embed(
        title="RNG  /  LOA STARTED",
        description=(
            f"{member.mention} you're now on leave of absence.\n\n"
            + (f"**Returning:** {discord.utils.format_dt(discord.utils.utcnow() + timedelta(seconds=seconds), style='F')} "
               f"({discord.utils.format_dt(discord.utils.utcnow() + timedelta(seconds=seconds), style='R')})\n"
               if seconds else f"**Returning:** when you use `{PREFIX}loaend`\n")
            + f"**Nickname:** {'tagged with ' + LOA_TAG if nick_changed else 'unchanged (' + str(nick_block) + ')'}\n"
            + ("**Report:** sent to the LOA channel. Use its buttons to extend or end your LOA."
               if msg is not None else "⚠️ I couldn't post in the LOA channel. Check my access to it.")
        ),
        color=SUCCESS_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    confirm.set_footer(text="RNG  ·  LOA REPORTS")
    asyncio.create_task(send_mod_log(
        guild,
        f"🏖️ **LOA started**\nStaff: {member} (`{member.id}`)\nUntil: "
        + (f"<t:{int(ends_at)}:F>" if ends_at else "further notice") + f"\nReason: {reason}",
    ))
    return True, confirm


async def extend_loa(guild, user_id, add_seconds, by):
    """Add time to an LOA (or give an open-ended one a return date). Returns (ok, text)."""
    rec = get_loa(guild.id, user_id)
    if not rec:
        return False, "That person isn't on LOA."
    if add_seconds < LOA_MIN_SECONDS:
        return False, "Add at least **1 hour**."
    now = time.time()
    base = rec["ends_at"] if rec["ends_at"] and rec["ends_at"] > now else now
    new_end = base + add_seconds
    if new_end - now > LOA_MAX_SECONDS:
        return False, "An LOA can't run more than **90 days** from now."
    reminded = 0 if (new_end - now) > LOA_REMINDER_SECONDS + 120 else 1
    db.execute(
        "UPDATE loa SET ends_at=?, reminded=? WHERE guild_id=? AND user_id=?",
        (new_end, reminded, guild.id, user_id),
    )
    db.commit()
    rec = get_loa(guild.id, user_id)
    member = await _fetch_member(guild, user_id)
    embed = build_loa_report_embed(member, rec)
    if not await _edit_loa_report(guild, rec, embed, LoaReportView()):
        msg = await _post_loa_report(guild, embed, LoaReportView())
        if msg is not None:
            db.execute("UPDATE loa SET report_channel_id=?, report_message_id=? WHERE guild_id=? AND user_id=?",
                       (msg.channel.id, msg.id, guild.id, user_id))
            db.commit()
    asyncio.create_task(send_mod_log(
        guild, f"⏳ **LOA extended**\nStaff: <@{user_id}> (`{user_id}`)\nBy: {by} (`{by.id}`)\nNew return: <t:{int(new_end)}:F>",
    ))
    return True, f"LOA extended. New return: <t:{int(new_end)}:F> (<t:{int(new_end)}:R>)."


async def finish_loa(guild, user_id, *, ended_by=None, auto=False):
    """End an LOA: restore the nickname, update the report in place, DM the member. False if not on LOA."""
    rec = get_loa(guild.id, user_id)
    if not rec:
        return False
    db.execute("DELETE FROM loa WHERE guild_id=? AND user_id=?", (guild.id, user_id))
    now = time.time()
    db.execute(
        "INSERT INTO loa_history(guild_id,user_id,reason,started_at,ended_at,auto) VALUES(?,?,?,?,?,?)",
        (guild.id, user_id, rec["reason"], rec["started_at"], now, int(auto)),
    )
    db.commit()

    member = await _fetch_member(guild, user_id)
    nick_note = "Member is no longer in the server."
    if member is not None:
        nick_note = "Nickname was not changed."
        if rec["nick_changed"]:
            suffix = f" {LOA_TAG}"
            current = member.nick
            new_nick, should_edit = None, False
            if current == rec["loa_nick"]:
                new_nick, should_edit = rec["original_nick"], True
            elif current and current.endswith(suffix):
                new_nick, should_edit = (current[: -len(suffix)].rstrip() or None), True
            if should_edit:
                try:
                    await member.edit(nick=new_nick, reason="Leave of absence ended")
                    nick_note = "Nickname restored."
                except (discord.Forbidden, discord.HTTPException):
                    nick_note = "Couldn't restore the nickname (check my permissions and role order)."
            else:
                nick_note = "Nickname was changed manually, so I left it alone."
        await _loa_role(guild, member, False)

    if auto:
        who = "automatically (return date reached)"
    elif ended_by is not None and ended_by.id == user_id:
        who = "themselves"
    else:
        who = ended_by.mention if ended_by is not None else "staff"

    embed = build_loa_report_embed(member, rec, ended_at=now, ended_by_text=who, nick_text=nick_note)
    if not await _edit_loa_report(guild, rec, embed, None):
        await _post_loa_report(guild, embed)

    # Quick stats for the logs: how often / how long they've been away lately.
    since = now - 90 * 86400
    count, total = db.execute(
        "SELECT COUNT(*), COALESCE(SUM(ended_at - started_at), 0) FROM loa_history "
        "WHERE guild_id=? AND user_id=? AND ended_at >= ?", (guild.id, user_id, since),
    ).fetchone()
    asyncio.create_task(send_mod_log(
        guild,
        f"🏁 **LOA ended**\nStaff: <@{user_id}> (`{user_id}`)\nEnded by: {who}\n"
        f"Away: {fmt_remaining(max(0, now - rec['started_at']))}\n"
        f"Last 90 days: **{int(count)}** LOA(s), **{fmt_remaining(total)}** total",
    ))
    if member is not None and (auto or (ended_by is not None and ended_by.id != user_id)):
        dm = build_rng_embed(
            f"Your leave of absence in **{discord.utils.escape_markdown(guild.name)}** has ended"
            + (" because your return date was reached." if auto else f" (ended by {ended_by}).")
            + "\nWelcome back!",
            title="RNG  /  WELCOME BACK", color=SUCCESS_COLOR, footer="RNG  ·  LOA REPORTS",
        )
        await _dm_member(member, dm)
    return True


# -- buttons + forms ------------------------------------------------------------
class LoaExtendModal(discord.ui.Modal, title="Extend LOA"):
    amount = discord.ui.TextInput(
        label="How much time to add?", placeholder="e.g. 1d, 3d, 1w, 1w2d, 36h", required=True, max_length=30,
    )

    def __init__(self, user_id):
        super().__init__()
        self.user_id = user_id

    async def on_submit(self, interaction: discord.Interaction):
        try:
            seconds = parse_loa_duration_exact(str(self.amount))
        except ValueError:
            return await interaction.response.send_message(
                "I couldn't read that time. Try `3d`, `1w` or `1w2d`.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        ok, text = await extend_loa(interaction.guild, self.user_id, seconds, interaction.user)
        await interaction.followup.send(("✅ " if ok else "❌ ") + text, ephemeral=True)


class LoaReportView(discord.ui.View):
    """Buttons under every LOA report. Persistent: they keep working after a restart."""

    def __init__(self):
        super().__init__(timeout=None)

    async def _target(self, interaction: discord.Interaction):
        row = db.execute(
            "SELECT user_id FROM loa WHERE guild_id=? AND report_message_id=?",
            (interaction.guild.id, interaction.message.id),
        ).fetchone()
        if not row:
            await interaction.response.send_message("This LOA has already ended.", ephemeral=True)
            return None
        uid = int(row[0])
        user = interaction.user
        allowed = (
            user.id == uid or user.id in SPECIAL_USERS or user.id == interaction.guild.owner_id
            or has_staff_rank(user, 5)
        )
        if not allowed:
            await interaction.response.send_message(
                "Only the person on LOA, or Perm 5+ staff, can use these buttons.", ephemeral=True)
            return None
        return uid

    @discord.ui.button(label="Extend", emoji="⏳", style=discord.ButtonStyle.secondary, custom_id="loa:extend")
    async def extend_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = await self._target(interaction)
        if uid is not None:
            await interaction.response.send_modal(LoaExtendModal(uid))

    @discord.ui.button(label="End LOA", emoji="🏁", style=discord.ButtonStyle.danger, custom_id="loa:end")
    async def end_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = await self._target(interaction)
        if uid is None:
            return
        await interaction.response.defer(ephemeral=True)
        ok = await finish_loa(interaction.guild, uid, ended_by=interaction.user)
        await interaction.followup.send("✅ LOA ended." if ok else "That LOA had already ended.", ephemeral=True)


class LoaRequestModal(discord.ui.Modal, title="Leave of Absence"):
    duration = discord.ui.TextInput(
        label="How long? (blank = until you return)", placeholder="e.g. 3d, 1w, 1w2d, 36h",
        required=False, max_length=30,
    )
    reason = discord.ui.TextInput(
        label="Reason", style=discord.TextStyle.paragraph, placeholder="Why are you going on LOA?",
        required=True, max_length=500,
    )
    notes = discord.ui.TextInput(
        label="Handoff notes (optional)", style=discord.TextStyle.paragraph,
        placeholder="Who covers for you / anything staff should know", required=False, max_length=500,
    )

    async def on_submit(self, interaction: discord.Interaction):
        seconds = None
        raw = str(self.duration).strip()
        if raw:
            try:
                seconds = parse_loa_duration_exact(raw)
            except ValueError:
                return await interaction.response.send_message(
                    "I couldn't read that time. Try `3d`, `1w` or `1w2d`, or leave it blank.", ephemeral=True)
            if not LOA_MIN_SECONDS <= seconds <= LOA_MAX_SECONDS:
                return await interaction.response.send_message(
                    "An LOA has to be between **1 hour and 90 days**.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        ok, result = await start_loa(interaction.guild, interaction.user, seconds, str(self.reason), str(self.notes))
        if isinstance(result, discord.Embed):
            await interaction.followup.send(embed=result, ephemeral=True)
        else:
            await interaction.followup.send(result, ephemeral=True)


class LoaRequestView(discord.ui.View):
    """The panel shown by a bare +loa."""

    def __init__(self, author_id):
        super().__init__(timeout=180)
        self.author_id = author_id
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("This isn't your panel. Run `+loa` yourself.", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for child in self.children:
            child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.HTTPException):
                pass

    @discord.ui.button(label="File my LOA", emoji="🏖️", style=discord.ButtonStyle.primary)
    async def open_form(self, interaction: discord.Interaction, button: discord.ui.Button):
        if get_loa(interaction.guild.id, interaction.user.id):
            return await interaction.response.send_message(
                f"You're already on LOA. Use `{PREFIX}loaend` or the buttons on your report.", ephemeral=True)
        await interaction.response.send_modal(LoaRequestModal())


# -- scheduler (auto-return + reminders) -----------------------------------------
async def loa_scheduler():
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            now = time.time()
            for guild_id, user_id in db.execute(
                "SELECT guild_id, user_id FROM loa WHERE ends_at IS NOT NULL AND ends_at <= ?", (now,)
            ).fetchall():
                guild = bot.get_guild(int(guild_id))
                if guild is not None:
                    await finish_loa(guild, int(user_id), auto=True)
            for guild_id, user_id, ends_at in db.execute(
                "SELECT guild_id, user_id, ends_at FROM loa WHERE ends_at IS NOT NULL AND reminded=0 AND ends_at - ? <= ?",
                (now, LOA_REMINDER_SECONDS),
            ).fetchall():
                db.execute("UPDATE loa SET reminded=1 WHERE guild_id=? AND user_id=?", (guild_id, user_id))
                db.commit()
                guild = bot.get_guild(int(guild_id))
                member = await _fetch_member(guild, int(user_id)) if guild else None
                if member is not None:
                    await _dm_member(member, build_rng_embed(
                        f"Your leave of absence ends <t:{int(ends_at)}:R> (<t:{int(ends_at)}:F>).\n"
                        f"Need more time? Press **Extend** on your LOA report or use `{PREFIX}loaextend <time>`.",
                        title="RNG  /  LOA ENDING SOON", color=WARN_COLOR, footer="RNG  ·  LOA REPORTS",
                    ))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("LOA scheduler pass failed")
        await asyncio.sleep(60)


async def _loa_on_ready():
    if not getattr(bot, "_loa_view_added", False):
        bot.add_view(LoaReportView())   # keeps old report buttons working after restarts
        bot._loa_view_added = True
    task = getattr(bot, "loa_task", None)
    if task is None or task.done():
        bot.loa_task = asyncio.create_task(loa_scheduler())


bot.add_listener(_loa_on_ready, "on_ready")


# People pinging someone on LOA get a short notice (the reason stays private).
_loa_notice_last = {}


async def _loa_mention_listener(message):
    if message.guild is None or message.author.bot or not message.mentions:
        return
    now = time.time()
    notices = []
    for user in message.mentions[:5]:
        if user.id == message.author.id or user.bot:
            continue
        key = (message.channel.id, user.id)
        if now - _loa_notice_last.get(key, 0) < LOA_NOTICE_COOLDOWN:
            continue
        rec = get_loa(message.guild.id, user.id)
        if not rec:
            continue
        _loa_notice_last[key] = now
        back = f"back <t:{int(rec['ends_at'])}:R>" if rec["ends_at"] else "no return date set"
        notices.append(f"**{_safe_text(user.display_name, 60)}** is on leave of absence ({back}).")
    if len(_loa_notice_last) > 500:
        _loa_notice_last.clear()
    if notices:
        try:
            await send_panel(message.channel, "\n".join(notices), title="RNG  /  ON LOA", color=WARN_COLOR, delete_after=20)
        except (discord.Forbidden, discord.HTTPException):
            pass


bot.add_listener(_loa_mention_listener, "on_message")


# -- commands ---------------------------------------------------------------------
LOA_USAGE = (
    f"**File an LOA**\n"
    f"`{PREFIX}loa` · opens a form (reason, time, handoff notes)\n"
    f"`{PREFIX}loa 3d family trip` · back automatically in 3 days\n"
    f"`{PREFIX}loa 1w2d exams | Sam covers my tickets` · text after `|` = handoff notes\n"
    f"`{PREFIX}loa school break` · no time = until `{PREFIX}loaend`\n\n"
    f"**Manage it**\n"
    f"`{PREFIX}loaextend 2d` · add time  ·  `{PREFIX}loaend` · come back  ·  `{PREFIX}loalist` · who's away\n"
    f"`{PREFIX}loahistory [@user]` · past LOAs\n\n"
    "Times: `h` hours · `d` days · `w` weeks, and they can be combined (`1w2d`). Min **1 hour**, max **90 days**."
)


@bot.command(name="loa", aliases=["leaveofabsence"])
@commands.guild_only()
@require_perm1()
async def loa_cmd(ctx, *, args: str = None):
    """Go on leave of absence. Run +loa on its own for a form, or +loa [time] <reason> | [notes]."""
    text = (args or "").strip()
    first = text.split(None, 1)[0].lower() if text else ""
    if first in LOA_END_WORDS and len(text.split()) == 1:
        return await _end_own_loa(ctx)
    if first in {"extend", "add"}:
        return await loaextend_cmd(ctx, args=text.split(None, 1)[1] if len(text.split()) > 1 else "")
    if first in {"help", "?"}:
        return await ctx.send(embed=build_rng_embed(LOA_USAGE, title="RNG  /  LOA", color=GALAXY_COLOR, footer="RNG  ·  LOA REPORTS"))

    if get_loa(ctx.guild.id, ctx.author.id):
        return await ctx.send(f"You're already on LOA. Use `{PREFIX}loaend` when you're back, or `{PREFIX}loaextend <time>`.")

    if not text:
        view = LoaRequestView(ctx.author.id)
        view.message = await ctx.send(embed=build_rng_embed(
            "Press the button to fill out your leave of absence.\n\n"
            "You'll pick how long you'll be away, give a reason, and can leave handoff notes. "
            f"Prefer typing? `{PREFIX}loa 3d family trip` works too (`{PREFIX}loa help` for more).",
            title="RNG  /  LEAVE OF ABSENCE", color=GALAXY_ACCENT, footer="RNG  ·  LOA REPORTS",
        ), view=view)
        return

    seconds, rest = split_loa_duration(text)
    reason, _, notes = rest.partition("|")
    reason, notes = reason.strip(), notes.strip()
    if not reason:
        return await ctx.send(embed=build_rng_embed(
            "Add a reason too.\nExample: `" + PREFIX + "loa " + (text.split()[0] if seconds else "3d") + " family trip`",
            title="RNG  /  LOA", color=WARN_COLOR, footer="RNG  ·  LOA REPORTS"))
    if seconds is not None and not LOA_MIN_SECONDS <= seconds <= LOA_MAX_SECONDS:
        return await ctx.send("An LOA has to be between **1 hour and 90 days**.")
    ok, result = await start_loa(ctx.guild, ctx.author, seconds, reason, notes)
    if isinstance(result, discord.Embed):
        await ctx.send(embed=result)
    else:
        await ctx.send(result)


async def _end_own_loa(ctx):
    ok = await finish_loa(ctx.guild, ctx.author.id, ended_by=ctx.author)
    if not ok:
        return await ctx.send("You're not on LOA right now.")
    await ctx.send(embed=build_rng_embed(
        f"{ctx.author.mention} welcome back. Your LOA has ended and your nickname was restored.",
        title="RNG  /  LOA ENDED", color=SUCCESS_COLOR, footer="RNG  ·  LOA REPORTS",
    ))


def _can_manage_other_loa(member):
    return member.id in SPECIAL_USERS or member.id == member.guild.owner_id or has_staff_rank(member, 5)


@bot.command(name="loaend", aliases=["unloa", "loareturn", "endloa"])
@commands.guild_only()
@require_perm1()
async def loaend_cmd(ctx, who: FlexibleMember = None):
    """End your LOA early. Perm 5+ can end someone else's: +loaend @user"""
    if who is None or who.id == ctx.author.id:
        return await _end_own_loa(ctx)
    if not _can_manage_other_loa(ctx.author):
        return await ctx.send("Only Perm 5+ staff can end someone else's LOA.")
    if not await finish_loa(ctx.guild, who.id, ended_by=ctx.author):
        return await ctx.send(f"{who.display_name} isn't on LOA.")
    await ctx.send(embed=build_rng_embed(
        f"{who.mention}'s LOA was ended by {ctx.author.mention}.",
        title="RNG  /  LOA ENDED", color=SUCCESS_COLOR, footer="RNG  ·  LOA REPORTS",
    ))


@bot.command(name="loaextend", aliases=["extendloa", "loaadd"])
@commands.guild_only()
@require_perm1()
async def loaextend_cmd(ctx, *, args: str = ""):
    """Add time to your LOA: +loaextend 2d  (Perm 5+: +loaextend @user 2d)"""
    text = args.strip()
    target_id = ctx.author.id
    found = re.match(r"^(?:<@!?(\d{15,22})>|(\d{15,22}))\s+(.*)$", text, re.S)
    if found:
        target_id = int(found.group(1) or found.group(2))
        text = found.group(3).strip()
    try:
        seconds = parse_loa_duration_exact(text)
    except ValueError:
        return await ctx.send(f"Tell me how much time to add. Example: `{PREFIX}loaextend 2d` (or `1w`, `36h`).")
    if target_id != ctx.author.id and not _can_manage_other_loa(ctx.author):
        return await ctx.send("Only Perm 5+ staff can extend someone else's LOA.")
    ok, result = await extend_loa(ctx.guild, target_id, seconds, ctx.author)
    await ctx.send(("✅ " if ok else "❌ ") + result)


@bot.command(name="loalist", aliases=["loas", "onloa"])
@commands.guild_only()
@require_perm1()
async def loalist_cmd(ctx):
    """Everyone currently on LOA, soonest return first."""
    rows = db.execute(
        "SELECT user_id, reason, started_at, ends_at FROM loa WHERE guild_id=? "
        "ORDER BY ends_at IS NULL, ends_at ASC, started_at ASC",
        (ctx.guild.id,),
    ).fetchall()
    embed = discord.Embed(title="RNG  /  ACTIVE LOAS", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    if not rows:
        embed.description = "Nobody is on leave of absence right now. 🎉"
    else:
        lines = []
        for user_id, reason, started_at, ends_at in rows:
            back = f"back <t:{int(ends_at)}:R>" if ends_at else "no return date"
            lines.append(f"<@{user_id}> · since <t:{int(started_at)}:R> · **{back}**\n┗ {_safe_text(reason, 120)}")
        embed.description = "\n\n".join(lines)[:4000]
    embed.set_footer(text=f"RNG  ·  {len(rows)} on LOA")
    await ctx.send(embed=embed)


@bot.command(name="loahistory", aliases=["loalog", "loastats"])
@commands.guild_only()
@require_perm1()
async def loahistory_cmd(ctx, who: FlexibleMember = None):
    """Past LOAs for you (or someone else)."""
    target = who or ctx.author
    now = time.time()
    rows = db.execute(
        "SELECT reason, started_at, ended_at, auto FROM loa_history WHERE guild_id=? AND user_id=? "
        "ORDER BY id DESC LIMIT 10", (ctx.guild.id, target.id),
    ).fetchall()
    count, total = db.execute(
        "SELECT COUNT(*), COALESCE(SUM(ended_at - started_at), 0) FROM loa_history "
        "WHERE guild_id=? AND user_id=? AND ended_at >= ?", (ctx.guild.id, target.id, now - 90 * 86400),
    ).fetchone()
    current = get_loa(ctx.guild.id, target.id)
    embed = discord.Embed(title="RNG  /  LOA HISTORY", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    embed.set_author(name=target.display_name, icon_url=target.display_avatar.url)
    embed.description = f"{target.mention} · `{target.id}`"
    embed.add_field(name="Last 90 days", value=f"**{int(count)}** LOA(s) · **{fmt_remaining(total)}** away", inline=True)
    embed.add_field(
        name="Right now",
        value=(f"On LOA" + (f", back <t:{int(current['ends_at'])}:R>" if current["ends_at"] else ", no return date")) if current else "Not on LOA",
        inline=True,
    )
    if rows:
        lines = [
            f"<t:{int(s)}:d> → <t:{int(e)}:d> · **{fmt_remaining(e - s)}**{' · auto' if a else ''}\n┗ {_safe_text(r, 100)}"
            for r, s, e, a in rows
        ]
        embed.add_field(name="Recent LOAs", value="\n".join(lines)[:1024], inline=False)
    else:
        embed.add_field(name="Recent LOAs", value="No finished LOAs on record.", inline=False)
    embed.set_footer(text="RNG  ·  LOA REPORTS")
    await ctx.send(embed=embed)


@bot.tree.command(name="loa", description="Staff only: go on leave of absence.")
@discord.app_commands.guild_only()
@discord.app_commands.describe(
    reason="Why you're going on LOA",
    duration="How long, e.g. 3d, 1w, 1w2d (leave empty = until you return)",
    notes="Handoff notes: who covers you, anything staff should know",
)
async def loa_slash(interaction: discord.Interaction, reason: str, duration: str = None, notes: str = None):
    if not isinstance(interaction.user, discord.Member) or not has_perm1(interaction.user):
        return await interaction.response.send_message("Staff only.", ephemeral=True)
    seconds = None
    if duration and duration.strip():
        try:
            seconds = parse_loa_duration_exact(duration)
        except ValueError:
            return await interaction.response.send_message("I couldn't read that time. Try `3d`, `1w` or `1w2d`.", ephemeral=True)
        if not LOA_MIN_SECONDS <= seconds <= LOA_MAX_SECONDS:
            return await interaction.response.send_message("An LOA has to be between **1 hour and 90 days**.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    ok, result = await start_loa(interaction.guild, interaction.user, seconds, reason, notes)
    if isinstance(result, discord.Embed):
        await interaction.followup.send(embed=result, ephemeral=True)
    else:
        await interaction.followup.send(result, ephemeral=True)


# --------------------------- MESSAGE LOGS ----------------------------------
def _clip(text, limit):
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _resolve_mention_label(guild, user_id, resolved=None):
    """Best display label for a user id: @DisplayName, never a bare raw id blob."""
    user = resolved
    if user is None and guild is not None:
        user = guild.get_member(user_id)
    if user is None:
        user = bot.get_user(user_id)
    if user is None:
        return f"@unknown (`{user_id}`)"
    name = getattr(user, "display_name", None) or getattr(user, "global_name", None) or user.name
    return f"@{name}"


def _humanize_message_content(content, message=None, guild=None):
    """Turn <@id> / <@!id> tokens into @DisplayName so logs are readable.

    Uses message.mentions when available, then guild cache / bot user cache.
    Does not ping — this is plain text for embeds only.
    """
    text = content or ""
    if not text:
        return text
    guild = guild or (getattr(message, "guild", None) if message is not None else None)
    resolved = {}
    if message is not None:
        for u in getattr(message, "mentions", []) or []:
            resolved[u.id] = u

    def repl(match):
        uid = int(match.group(1))
        return _resolve_mention_label(guild, uid, resolved.get(uid))

    # User mentions
    text = re.sub(r"<@!?(\d{15,22})>", repl, text)

    # Role mentions -> @RoleName when possible
    def role_repl(match):
        rid = int(match.group(1))
        role = guild.get_role(rid) if guild is not None else None
        if role is not None:
            return f"@{role.name}"
        return f"@role(`{rid}`)"

    text = re.sub(r"<@&(\d{15,22})>", role_repl, text)

    # Channel mentions stay as #name when possible
    def chan_repl(match):
        cid = int(match.group(1))
        ch = guild.get_channel(cid) if guild is not None else None
        if ch is not None:
            return f"#{getattr(ch, 'name', cid)}"
        return f"#channel(`{cid}`)"

    text = re.sub(r"<#(\d{15,22})>", chan_repl, text)
    return text


def _mentioned_user_labels(message):
    """Readable list of who was pinged in a message (for a Pinged field)."""
    labels = []
    seen = set()
    for u in getattr(message, "mentions", []) or []:
        if u.id in seen:
            continue
        seen.add(u.id)
        labels.append(_resolve_mention_label(message.guild, u.id, u))
    # Catch raw IDs that did not resolve into message.mentions
    for raw in USER_MENTION_PATTERN.findall(message.content or ""):
        uid = int(raw)
        if uid in seen:
            continue
        seen.add(uid)
        labels.append(_resolve_mention_label(message.guild, uid))
    return labels


def _msglog_store(message, kind, before_text, after_text):
    cutoff = time.time() - MSGLOG_KEEP_DAYS * 86400
    db.execute("DELETE FROM message_logs WHERE created_at < ?", (cutoff,))
    db.execute(
        "INSERT INTO message_logs(guild_id,channel_id,user_id,message_id,kind,before_text,after_text,created_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (message.guild.id, message.channel.id, message.author.id, message.id, kind,
         before_text, after_text, time.time()),
    )
    db.commit()


async def _post_message_log(guild, embed):
    channel = await fetch_guild_text_channel(guild, MESSAGE_LOG_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        logger.warning("Message logs channel %s is unavailable in guild %s", MESSAGE_LOG_CHANNEL_ID, guild.id)
        return
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not post to the message logs channel")


async def log_deleted_message(message, *, post=True):
    """Save a deleted message and (unless it came from +clear) post it to the message logs channel."""
    if not message.guild or message.author.bot or message.channel.id == MESSAGE_LOG_CHANNEL_ID:
        return
    attachments = [a.url for a in message.attachments[:4]]
    if not (message.content or "").strip() and not attachments:
        return
    raw_content = (message.content or "").strip()
    # Humanize so logs show @DisplayName instead of <@id>
    human = _humanize_message_content(raw_content, message=message, guild=message.guild)
    stored = human
    if attachments:
        stored = (stored + "\n" + "\n".join(attachments)).strip()
    _msglog_store(message, "delete", stored, None)
    if not post:
        return
    desc = _clip(human, 3500) or "*No text (attachment only).*"
    desc = discord.utils.escape_mentions(desc)
    embed = discord.Embed(
        title="RNG  /  MESSAGE DELETED",
        description=desc,
        color=ERROR_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(name=str(message.author), icon_url=message.author.display_avatar.url)
    embed.add_field(name="Author", value=f"{message.author.mention}\n`{message.author.id}`", inline=True)
    embed.add_field(name="Channel", value=message.channel.mention, inline=True)
    embed.add_field(name="Sent", value=discord.utils.format_dt(message.created_at, style="R"), inline=True)
    pinged = _mentioned_user_labels(message)
    if pinged:
        embed.add_field(
            name="Pinged",
            value=discord.utils.escape_mentions(", ".join(pinged))[:1024],
            inline=False,
        )
    if attachments:
        embed.add_field(name="Attachments", value="\n".join(attachments)[:1024], inline=False)
    embed.set_footer(text="RNG  ·  MESSAGE LOGS")
    await _post_message_log(message.guild, embed)


async def log_edited_message(before, after):
    if not after.guild or after.author.bot or after.channel.id == MESSAGE_LOG_CHANNEL_ID:
        return
    old, new = (before.content or "").strip(), (after.content or "").strip()
    if old == new:
        return
    human_old = _humanize_message_content(old, message=before, guild=after.guild)
    human_new = _humanize_message_content(new, message=after, guild=after.guild)
    _msglog_store(after, "edit", human_old, human_new)
    embed = discord.Embed(
        title="RNG  /  MESSAGE EDITED",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_author(name=str(after.author), icon_url=after.author.display_avatar.url)
    embed.add_field(
        name="Before",
        value=discord.utils.escape_mentions(_clip(human_old, 1000)) or "*empty*",
        inline=False,
    )
    embed.add_field(
        name="After",
        value=discord.utils.escape_mentions(_clip(human_new, 1000)) or "*empty*",
        inline=False,
    )
    embed.add_field(name="Author", value=f"{after.author.mention}\n`{after.author.id}`", inline=True)
    embed.add_field(name="Channel", value=after.channel.mention, inline=True)
    embed.add_field(name="Jump", value=f"[Open message]({after.jump_url})", inline=True)
    pinged = _mentioned_user_labels(after)
    if pinged:
        embed.add_field(
            name="Pinged",
            value=discord.utils.escape_mentions(", ".join(pinged))[:1024],
            inline=False,
        )
    embed.set_footer(text="RNG  ·  MESSAGE LOGS")
    await _post_message_log(after.guild, embed)


def build_msglogs_embed(guild, user_id=None, count=10):
    count = max(1, min(int(count), 25))
    query = "SELECT kind, user_id, channel_id, before_text, after_text, created_at FROM message_logs WHERE guild_id=?"
    params = [guild.id]
    if user_id is not None:
        query += " AND user_id=?"
        params.append(user_id)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(count)
    rows = db.execute(query, params).fetchall()

    embed = discord.Embed(title="RNG  /  MESSAGE LOGS", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    scope = f"<@{user_id}>" if user_id is not None else "the whole server"
    if not rows:
        embed.description = f"No logged deletes or edits for {scope} in the last {MSGLOG_KEEP_DAYS} days."
    else:
        lines, used = [], 0
        for kind, uid, channel_id, before_text, after_text, created_at in rows:
            def flat(value):
                return discord.utils.escape_mentions(_clip(" ".join((value or "").split()), 200)).replace("`", "'")
            if kind == "edit":
                body = f"✏️ **Edited** · <t:{int(created_at)}:R> · <@{uid}> · <#{channel_id}>\n> `{flat(before_text)}` → `{flat(after_text)}`"
            else:
                body = f"🗑️ **Deleted** · <t:{int(created_at)}:R> · <@{uid}> · <#{channel_id}>\n> {flat(before_text) or '*empty*'}"
            if used + len(body) > 3900:
                break
            lines.append(body)
            used += len(body) + 2
        embed.description = "\n\n".join(lines)
    embed.set_footer(text=f"RNG  ·  {len(rows)} shown for {('user' if user_id else 'server')}  ·  only you can see this")
    return embed


@bot.tree.command(name="msglogs", description="Staff only: see recent deleted/edited messages (only you can see it).")
@discord.app_commands.guild_only()
@discord.app_commands.describe(user="Only show this member's messages", count="How many entries (1-25)")
async def msglogs_slash(interaction: discord.Interaction, user: discord.User = None, count: int = 10):
    if not isinstance(interaction.user, discord.Member) or not has_perm1(interaction.user):
        return await interaction.response.send_message("Staff only.", ephemeral=True)
    await interaction.response.send_message(
        embed=build_msglogs_embed(interaction.guild, user.id if user else None, count),
        ephemeral=True,
    )


@bot.command(name="msglogs", aliases=["messagelogs", "mlogs"])
@commands.guild_only()
@require_perm1()
async def msglogs_cmd(ctx, *, args: str = ""):
    """+msglogs [@user] [count]. The command is deleted and the result is DMed to you only."""
    user_id, count = None, 10
    for token in args.split():
        found = re.fullmatch(r"<@!?(\d{15,22})>|(\d{15,22})", token)
        if found:
            user_id = int(found.group(1) or found.group(2))
        elif token.isdigit():
            count = int(token)
    embed = build_msglogs_embed(ctx.guild, user_id, count)
    try:
        await ctx.message.delete()
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        pass
    try:
        await ctx.author.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        await ctx.send(
            f"{ctx.author.mention} I couldn't DM you. Open your DMs or use `/msglogs` (only you can see it).",
            delete_after=10,
        )



# #############################################################################
# PART 10: EXTRA COMMANDS
#
#  Staff notes      +note @user <text>   +notes @user (DMed to you)   +delnote <id> (Perm 2+)
#  +stafflist       Staff team by permission level, with an LOA marker (Perm 1+)
#  +profile         Wallet, bank, rank and every cooldown in one panel (everyone)
#  +cooldowns       Just the cooldown timers (everyone)
#  +rps             Rock paper scissors, optionally for coins (everyone)
#  +inrole <role>   Who has a role (Perm 1+)
#  +channelinfo     Details about a channel (Perm 1+)
#  +bllist          Everyone on the blacklist (Perm 4+)
#  +announce        Post a clean announcement panel in any channel (Perm 5+)
# #############################################################################
MEMBER_ALLOWED_COMMANDS.update({"profile", "wallet", "stats", "cooldowns", "cooldown", "cd", "rps", "rockpaperscissors"})
AUTO_DELETE_COMMANDS.update({"note", "notes", "delnote", "announce"})

db.execute("""CREATE TABLE IF NOT EXISTS staff_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    author_id INTEGER NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
)""")
db.execute("CREATE INDEX IF NOT EXISTS idx_staff_notes_lookup ON staff_notes(guild_id, user_id)")
db.commit()


def _db_time_label(raw):
    """SQLite 'YYYY-MM-DD HH:MM:SS' (UTC) -> Discord timestamp text."""
    try:
        ts = int(datetime.strptime(str(raw), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
        return f"<t:{ts}:d>"
    except (TypeError, ValueError):
        return f"`{raw}`"


# ------------------------------ STAFF NOTES --------------------------------
@bot.command(name="note", aliases=["addnote"])
@commands.guild_only()
@require_perm1()
async def note_cmd(ctx, member: FlexibleMember, *, text: str):
    """Save a private staff note about someone. +note @user <text>"""
    text = text.strip()[:900]
    if not text:
        return await ctx.send(f"Write the note too. Example: `{PREFIX}note @user keeps arguing about the rules`")
    cursor = db.execute(
        "INSERT INTO staff_notes(guild_id,user_id,author_id,note) VALUES(?,?,?,?)",
        (ctx.guild.id, member.id, ctx.author.id, text),
    )
    db.commit()
    count = db.execute(
        "SELECT COUNT(*) FROM staff_notes WHERE guild_id=? AND user_id=?", (ctx.guild.id, member.id)
    ).fetchone()[0]
    await ctx.send(embed=build_rng_embed(
        f"📝 Note **#{cursor.lastrowid}** saved for {member.mention}. They now have **{count}** note(s).\n"
        f"Read them with `{PREFIX}notes @user` (sent to your DMs).",
        title="RNG  /  NOTE SAVED", color=SUCCESS_COLOR, footer="RNG  ·  STAFF NOTES",
    ), delete_after=12)
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"📝 **Staff note #{cursor.lastrowid}**\nAbout: {member} (`{member.id}`)\nBy: {ctx.author} (`{ctx.author.id}`)\nNote: {text}",
    ))


@bot.command(name="notes", aliases=["viewnotes", "shownotes"])
@commands.guild_only()
@require_perm1()
async def notes_cmd(ctx, member: FlexibleMember):
    """Read the staff notes about someone. The result is DMed to you only."""
    rows = db.execute(
        "SELECT id, author_id, note, created_at FROM staff_notes WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 15",
        (ctx.guild.id, member.id),
    ).fetchall()
    embed = discord.Embed(title="RNG  /  STAFF NOTES", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    embed.set_author(name=str(member), icon_url=member.display_avatar.url)
    embed.description = f"{member.mention} · `{member.id}`"
    if not rows:
        embed.add_field(name="Notes", value="No staff notes on file.", inline=False)
    else:
        lines, used = [], 0
        for note_id, author_id, note, created_at in rows:
            block = (f"**#{note_id}** · {_db_time_label(created_at)} · <@{author_id}>\n"
                     f"> {discord.utils.escape_mentions(note)}")
            if used + len(block) > 3700:
                break
            lines.append(block)
            used += len(block) + 2
        embed.description += "\n\n" + "\n\n".join(lines)
    embed.set_footer(text=f"RNG  ·  {len(rows)} shown  ·  only you can see this")
    try:
        await ctx.author.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        await ctx.send(f"{ctx.author.mention} I couldn't DM you. Open your DMs so I can send the notes privately.", delete_after=10)


@bot.command(name="delnote", aliases=["removenote"])
@commands.guild_only()
@require_staff_rank(2)
async def delnote_cmd(ctx, note_id: int):
    """Delete a staff note by its number (Perm 2+)."""
    row = db.execute(
        "SELECT user_id, note FROM staff_notes WHERE guild_id=? AND id=?", (ctx.guild.id, note_id)
    ).fetchone()
    if not row:
        return await ctx.send("I couldn't find a note with that number.", delete_after=10)
    db.execute("DELETE FROM staff_notes WHERE guild_id=? AND id=?", (ctx.guild.id, note_id))
    db.commit()
    await ctx.send(f"🗑️ Deleted note **#{note_id}** about <@{row[0]}>.", delete_after=10)
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"🗑️ **Staff note deleted**\nNote: #{note_id} about <@{row[0]}> (`{row[0]}`)\nBy: {ctx.author} (`{ctx.author.id}`)\nWas: {row[1]}",
    ))


# ------------------------------ STAFF LIST ---------------------------------
STAFF_LEVEL_LABELS = {
    6: "OWNERSHIP",
    5: "LEADERSHIP",
    4: "SENIOR STAFF",
    3: "ADMINISTRATION",
    2: "SENIOR MODERATION",
    1: "MODERATION",
}


@bot.command(name="stafflist", aliases=["staffteam", "staff"])
@commands.guild_only()
@require_perm1()
async def stafflist_cmd(ctx):
    """The whole staff team by permission level. 🏖️ = on LOA."""
    on_loa = {int(r[0]) for r in db.execute("SELECT user_id FROM loa WHERE guild_id=?", (ctx.guild.id,)).fetchall()}
    by_level = {level: [] for level in STAFF_LEVEL_LABELS}
    for m in ctx.guild.members:
        if m.bot:
            continue
        # No staff role = not on the list, even if they still hold a leftover rank role.
        if not any(r.id == STAFF_TEAM_ROLE_ID for r in m.roles):
            continue
        rank = max((ROLE_RANK.get(r.id, 0) for r in m.roles), default=0)
        if rank:
            by_level[rank].append(m)

    total = sum(len(v) for v in by_level.values())
    away = sum(1 for v in by_level.values() for m in v if m.id in on_loa)
    embed = discord.Embed(
        title="RNG  /  STAFF TEAM",
        description=f"**{total}** staff members · **{away}** on LOA 🏖️",
        color=GALAXY_ACCENT, timestamp=discord.utils.utcnow(),
    )
    for level in sorted(STAFF_LEVEL_LABELS, reverse=True):
        members = sorted(by_level[level], key=lambda m: m.display_name.casefold())
        if not members:
            continue
        shown, used = [], 0
        for m in members:
            piece = m.mention + (" 🏖️" if m.id in on_loa else "")
            if used + len(piece) + 3 > 930:
                break
            shown.append(piece)
            used += len(piece) + 3
        extra = len(members) - len(shown)
        value = " · ".join(shown) + (f"\n*+{extra} more*" if extra > 0 else "")
        embed.add_field(name=f"PERM {level}  /  {STAFF_LEVEL_LABELS[level]}  ({len(members)})", value=value, inline=False)
    embed.set_footer(text="RNG  ·  STAFF TEAM")
    await ctx.send(embed=embed)


# ------------------------- PROFILE / COOLDOWNS ------------------------------
# ---------------------------------- RPS -------------------------------------
RPS_EMOJI = {"rock": "🪨", "paper": "📄", "scissors": "✂️"}
RPS_ALIASES = {
    "r": "rock", "rock": "rock", "p": "paper", "paper": "paper",
    "s": "scissors", "scissor": "scissors", "scissors": "scissors",
}
RPS_BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}


# ------------------------------ LOOKUP TOOLS --------------------------------
@bot.command(name="inrole", aliases=["rolemembers"])
@commands.guild_only()
@require_perm1()
async def inrole_cmd(ctx, *, role_name: str = None):
    """List who has a role. +inrole Event Host"""
    if not role_name:
        return await ctx.send(f"Tell me which role. Example: `{PREFIX}inrole Event Host`")
    role = await find_role_by_name(ctx, role_name)
    if role is None:
        return await ctx.send("I couldn't find that role. Ping it, use the name, or paste the role ID.")
    members = sorted(role.members, key=lambda m: m.display_name.casefold())
    embed = discord.Embed(
        title="RNG  /  ROLE MEMBERS",
        color=role.color if role.color.value else GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    shown, used = [], 0
    for m in members:
        if used + len(m.mention) + 3 > 3800:
            break
        shown.append(m.mention)
        used += len(m.mention) + 3
    extra = len(members) - len(shown)
    embed.description = (
        f"{role.mention} · **{len(members):,}** member(s)\n\n"
        + (" · ".join(shown) if shown else "Nobody has this role.")
        + (f"\n\n*+{extra:,} more*" if extra > 0 else "")
    )
    embed.set_footer(text="RNG  ·  LOOKUP")
    await ctx.send(embed=embed)


@bot.command(name="channelinfo", aliases=["ci", "chinfo"])
@commands.guild_only()
@require_perm1()
async def channelinfo_cmd(ctx, channel: discord.abc.GuildChannel = None):
    """Details about a channel. +channelinfo [#channel]"""
    channel = channel or ctx.channel
    embed = discord.Embed(title="RNG  /  CHANNEL INFO", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    embed.description = f"{channel.mention} · **{discord.utils.escape_markdown(channel.name)}**"
    embed.add_field(name="ID", value=f"`{channel.id}`", inline=True)
    embed.add_field(name="Type", value=type(channel).__name__.replace("Channel", " channel"), inline=True)
    embed.add_field(name="Category", value=channel.category.name if getattr(channel, "category", None) else "None", inline=True)
    embed.add_field(name="Created", value=discord.utils.format_dt(channel.created_at, style="R"), inline=True)
    embed.add_field(name="Position", value=f"**{channel.position}**", inline=True)
    slow = getattr(channel, "slowmode_delay", None)
    if slow is not None:
        embed.add_field(name="Slowmode", value=format_duration_label(slow) if slow else "Off", inline=True)
    if getattr(channel, "is_nsfw", None) and channel.is_nsfw():
        embed.add_field(name="NSFW", value="Yes", inline=True)
    if getattr(channel, "bitrate", None):
        embed.add_field(name="Bitrate", value=f"{channel.bitrate // 1000} kbps", inline=True)
        embed.add_field(name="User limit", value=str(channel.user_limit) if channel.user_limit else "Unlimited", inline=True)
    topic = getattr(channel, "topic", None)
    if topic:
        embed.add_field(name="Topic", value=discord.utils.escape_mentions(topic)[:1024], inline=False)
    embed.set_footer(text="RNG  ·  LOOKUP")
    await ctx.send(embed=embed)


@bot.command(name="bllist", aliases=["blacklisted", "blacklistlist"])
@commands.guild_only()
@require_staff_rank(4)
async def bllist_cmd(ctx):
    """Everyone on the blacklist (Perm 4+)."""
    rows = db.execute(
        "SELECT user_id, moderator_id, reason, created_at FROM blacklist WHERE guild_id=? ORDER BY created_at DESC LIMIT 25",
        (ctx.guild.id,),
    ).fetchall()
    embed = discord.Embed(title="RNG  /  BLACKLIST", color=ERROR_COLOR, timestamp=discord.utils.utcnow())
    if not rows:
        embed.description = "Nobody is blacklisted."
    else:
        lines, used = [], 0
        for user_id, mod_id, reason, created_at in rows:
            block = (f"<@{user_id}> (`{user_id}`) · {_db_time_label(created_at)} · by <@{mod_id}>\n"
                     f"┗ {_safe_text(reason, 150)}")
            if used + len(block) > 3900:
                break
            lines.append(block)
            used += len(block) + 2
        embed.description = "\n\n".join(lines)
    embed.set_footer(text=f"RNG  ·  {len(rows)} shown  ·  {PREFIX}unbl <id> to remove")
    await ctx.send(embed=embed)


# -------------------------------- ANNOUNCE ----------------------------------

# --------------------------- STAFF GUIDELINES PANEL ------------------------
def build_staff_guidelines_embed():
    """Formal staff guidelines panel for #staff-guidelines."""
    embed = discord.Embed(
        title="RNG  /  STAFF GUIDELINES",
        description=(
            "Read this guide carefully before moderating.\n"
            "All staff are expected to follow these standards."
        ),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(
        name="Warnings",
        value=(
            "Issue a warning for:\n"
            "• Spamming - first offense\n"
            "• Harassment or bullying - first offense\n"
            "• Channel misuse\n"
            "• Self-promotion (including advertising in DMs to members of this server)\n"
            "• Starting drama - first offense\n"
            "• Bringing up old drama - second offense\n\n"
            f"**Escalation:** **4 warnings = ban.**"
        ),
        inline=False,
    )
    embed.add_field(
        name="Mutes / Timeouts",
        value=(
            "Use a mute or timeout for:\n"
            "• Spamming or flooding - second offense\n"
            "• Harassment or bullying - second offense\n"
            "• Starting drama after being told to stop - second offense"
        ),
        inline=False,
    )
    embed.add_field(
        name="Bans",
        value=(
            "Ban only for valid, serious violations:\n"
            "• NSFW content\n"
            "• Homophobic content\n"
            "• Racism or hate speech\n"
            "• Being underage in violation of Discord’s Terms of Service "
            "(under 13 - do **not** ban solely for age if the member is 13 or older)"
        ),
        inline=False,
    )
    embed.add_field(
        name="Commands",
        value=(
            f"Use **SAG Moderation Bot** with the `{PREFIX}` prefix for all moderation:\n"
            f"`{PREFIX}warn <user> <reason>`\n"
            f"`{PREFIX}mute` / `{PREFIX}timeout <user> <duration> <reason>`\n"
            f"`{PREFIX}kick <user> <reason>`\n"
            f"`{PREFIX}ban <user> <reason>`\n\n"
            "Always use the correct command for the action you intend."
        ),
        inline=False,
    )
    embed.add_field(
        name="Staff expectations",
        value=(
            "• After every moderation action, take a screenshot and send it to **Brawlka** or **Rgx** first.\n"
            "• Only ban members for a valid reason.\n"
            "• If you are unsure, ask another moderator before acting.\n"
            "• Do **not** ping Brawlka or Rgx unless the situation is urgent.\n"
            "• SAG Moderation Bot is the required moderation tool until further notice."
        ),
        inline=False,
    )
    embed.add_field(
        name="Acknowledgement",
        value=(
            "React with ✅ once you have read and understood this guide.\n"
            "Staff will be notified if these guidelines change."
        ),
        inline=False,
    )
    embed.set_footer(text="RNG  ·  STAFF GUIDELINES")
    return embed


def _get_staff_guidelines_message_id(guild_id):
    row = db.execute(
        "SELECT staff_guidelines_message_id FROM galaxy_meta WHERE guild_id=?",
        (guild_id,),
    ).fetchone()
    return int(row[0]) if row and row[0] else None


def _set_staff_guidelines_message_id(guild_id, message_id):
    db.execute(
        "INSERT INTO galaxy_meta(guild_id, staff_guidelines_message_id) VALUES(?, ?) "
        "ON CONFLICT(guild_id) DO UPDATE SET staff_guidelines_message_id=excluded.staff_guidelines_message_id",
        (guild_id, int(message_id)),
    )
    db.commit()


async def _find_own_panel(channel, title):
    """Newest panel with this title that the bot already posted, or None."""
    async for message in channel.history(limit=200):
        if message.author.id == bot.user.id and message.embeds and message.embeds[0].title == title:
            return message
    return None


async def ensure_staff_guidelines_panel(guild, *, force_ping=False):
    """Post the staff guidelines panel once, or edit the existing message in place.

    - First time (no stored message): send with role ping + ✅ reaction, save message id.
    - Later startups / updates: edit the same message only (no new post, no re-ping)
      unless force_ping=True.
    """
    if guild is None:
        return None
    channel = await fetch_guild_text_channel(guild, STAFF_GUIDELINES_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        logger.warning(
            "Staff guidelines channel %s unavailable in guild %s",
            STAFF_GUIDELINES_CHANNEL_ID, getattr(guild, "id", "?"),
        )
        return None
    me_perms = channel.permissions_for(guild.me)
    if not (me_perms.view_channel and me_perms.send_messages and me_perms.embed_links):
        logger.warning(
            "Missing permissions to post staff guidelines in #%s (%s)",
            getattr(channel, "name", "?"), channel.id,
        )
        return None

    embed = build_staff_guidelines_embed()
    existing_id = _get_staff_guidelines_message_id(guild.id)

    if existing_id and not force_ping:
        try:
            msg = await channel.fetch_message(existing_id)
            await msg.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            logger.info("Staff guidelines panel updated in place (message %s)", existing_id)
            return msg
        except discord.NotFound:
            logger.info("Stored staff guidelines message %s was deleted or moved", existing_id)
        except discord.HTTPException:
            # A temporary error is not a missing panel, so don't post another one.
            logger.exception("Could not update staff guidelines panel; not reposting")
            return None

    # The saved ID can be lost (new server or database), so look in the channel first.
    if not force_ping:
        try:
            msg = await _find_own_panel(channel, embed.title)
            if msg is not None:
                _set_staff_guidelines_message_id(guild.id, msg.id)
                await msg.edit(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                return msg
        except discord.HTTPException:
            logger.exception("Could not check for an existing staff guidelines panel; not posting")
            return None

    ping = f"<@&{STAFF_GUIDELINES_PING_ROLE_ID}>"
    allowed = discord.AllowedMentions(roles=[discord.Object(id=STAFF_GUIDELINES_PING_ROLE_ID)])
    try:
        msg = await channel.send(content=ping, embed=embed, allowed_mentions=allowed)
        _set_staff_guidelines_message_id(guild.id, msg.id)
        try:
            await msg.add_reaction("✅")
        except (discord.Forbidden, discord.HTTPException):
            pass
        logger.info("Staff guidelines panel posted (message %s)", msg.id)
        return msg
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not post staff guidelines panel")
        return None


@bot.command(name="staffguide", aliases=["staffguidelines", "guidelines", "postguidelines"])
@commands.guild_only()
@require_staff_rank(5)
async def staffguide_cmd(ctx, *, mode: str = ""):
    """Manually refresh the staff guidelines panel (Perm 5+).

    Default: edit in place (or post once if missing).
    `+staffguide ping` - post a fresh message and ping the staff role again.
    """
    force_ping = mode.strip().lower() in {"ping", "repost", "new", "force"}
    msg = await ensure_staff_guidelines_panel(ctx.guild, force_ping=force_ping)
    if msg is None:
        return await ctx.send(
            embed=build_rng_embed(
                "Could not post or update the staff guidelines panel. Check channel permissions.",
                title="RNG  /  STAFF GUIDELINES", color=ERROR_COLOR, footer="RNG  ·  STAFF",
            ),
            delete_after=12,
        )
    action = "reposted with a role ping" if force_ping else "updated (same message, no repost)"
    await ctx.send(
        embed=build_rng_embed(
            f"Staff guidelines **{action}** in <#{STAFF_GUIDELINES_CHANNEL_ID}>.",
            title="RNG  /  STAFF GUIDELINES", color=SUCCESS_COLOR, footer="RNG  ·  STAFF",
        ),
        delete_after=10,
    )


@bot.command(name="announce", aliases=["announcement"])
@commands.guild_only()
@require_staff_rank(5)
async def announce_cmd(ctx, *, args: str = ""):
    """Post a clean announcement panel. +announce [#channel] <text>"""
    text, channel = args.strip(), ctx.channel
    found = re.match(r"^<#(\d{15,22})>\s*(.*)$", text, re.S)
    if found:
        channel = await fetch_guild_text_channel(ctx.guild, int(found.group(1)))
        text = found.group(2).strip()
        if channel is None or not hasattr(channel, "send"):
            return await ctx.send("I can't post in that channel.", delete_after=10)
    if not text:
        return await ctx.send(f"Usage: `{PREFIX}announce [#channel] <text>`", delete_after=10)
    me_perms = channel.permissions_for(ctx.guild.me)
    if not (me_perms.view_channel and me_perms.send_messages):
        return await ctx.send(f"I don't have permission to post in {channel.mention}.", delete_after=10)
    if not channel.permissions_for(ctx.author).send_messages and ctx.author.id not in SPECIAL_USERS:
        return await ctx.send(f"You can't post in {channel.mention} yourself.", delete_after=10)
    embed = build_rng_embed(
        text[:3900], title="RNG  /  ANNOUNCEMENT", color=GALAXY_ACCENT,
        footer=f"Posted by {ctx.author.display_name}  ·  RNG",
    )
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException):
        return await ctx.send("Discord wouldn't let me post that announcement.", delete_after=10)
    if channel.id != ctx.channel.id:
        await ctx.send(f"✅ Announcement posted in {channel.mention}.", delete_after=8)
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"📢 **Announcement**\nBy: {ctx.author} (`{ctx.author.id}`)\nChannel: {channel.mention}\nText: {text[:900]}",
    ))


# #############################################################################
# PART 11: MORE STAFF + MEMBER COMMANDS
#
#  STAFF
#   +tempban @user <time> [reason]   Ban that unbans itself on schedule        (Perm 5+)
#   +tempbans                        Everyone with an active temp ban          (Perm 4+)
#   +baninfo <user id>               Ban reason / temp-ban timer / blacklist   (Perm 4+)
#   +vckick @user [reason]           Disconnect someone from voice             (Perm 2+)
#   +vcmove @user <voice channel>    Move someone to another voice channel     (Perm 2+)
#   +hide / +unhide [#channel]       Hide or show a channel for @everyone      (Perm 2+)
#   +case <id>                       Look up one sanction by its case number   (Perm 1+)
#   +reason <id> <new reason>        Edit the reason on a case                 (Perm 2+)
#   +mutelist                        Who is timed out right now                (Perm 1+)
#   +dm @user <message>              DM a member through the bot (logged)      (Perm 3+)
#   +say [#channel] <text>           Make the bot post a message (logged)      (Perm 5+)
#  MEMBER (everyone)
#   +icon  +banner [@user]  +ship  +rate  +hug  +pat  +calc  +timestamp  +color  +boosters
# #############################################################################
import ast
import hashlib
import operator
from typing import Optional

PART11_MEMBER_COMMANDS = {
    "icon", "servericon", "guildicon", "banner", "ship", "rate", "hug", "pat",
    "calc", "calculate", "math", "timestamp", "ts", "color", "colour",
    "boosters", "boosts",
}
MEMBER_ALLOWED_COMMANDS.update(PART11_MEMBER_COMMANDS)
AUTO_DELETE_COMMANDS.update({"say", "dm"})

db.execute("""CREATE TABLE IF NOT EXISTS temp_bans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    moderator_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    UNIQUE(guild_id, user_id)
)""")
db.commit()

TEMPBAN_MAX_SECONDS = 365 * 86400


def clear_temp_ban(guild_id, user_id):
    """Forget a scheduled auto-unban (called when someone is perma-banned, blacklisted or unbanned)."""
    db.execute("DELETE FROM temp_bans WHERE guild_id=? AND user_id=?", (guild_id, user_id))
    db.commit()


async def tempban_scheduler():
    """Every 30s: unban anyone whose temporary ban has run out. Survives restarts (stored in the DB)."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        try:
            now_ts = int(datetime.now(timezone.utc).timestamp())
            rows = db.execute(
                "SELECT id, guild_id, user_id, moderator_id, reason FROM temp_bans WHERE expires_at<=?",
                (now_ts,),
            ).fetchall()
            for row_id, guild_id, user_id, mod_id, reason in rows:
                guild = bot.get_guild(guild_id)
                if guild is None:
                    continue  # not in that server right now; try again next pass
                try:
                    await guild.unban(discord.Object(id=user_id), reason="Temporary ban expired")
                except discord.NotFound:
                    pass  # they were already unbanned by hand
                except (discord.Forbidden, discord.HTTPException):
                    logger.exception("Could not auto-unban %s in guild %s", user_id, guild_id)
                    continue
                db.execute("DELETE FROM temp_bans WHERE id=?", (row_id,))
                db.commit()
                await dm_mod_action(
                    discord.Object(id=user_id), action="Temporary ban ended", moderator=bot.user,
                    reason="Your temporary ban has expired. You are welcome to rejoin the server.",
                    guild=guild, color=SUCCESS_COLOR,
                )
                await send_mod_log(
                    guild,
                    f"♻️ **Temp ban expired (auto-unban)**\nUser ID: `{user_id}`\n"
                    f"Original mod: <@{mod_id}>\nOriginal reason: {reason}",
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("tempban_scheduler pass failed")
        await asyncio.sleep(30)


# ------------------------------ STAFF: TEMPBAN -----------------------------
@bot.command(name="tempban", aliases=["tban"])
@commands.guild_only()
@require_staff_rank(5)
async def tempban_cmd(ctx, user: FlexibleUser, duration: str, *, reason="No reason provided"):
    """Ban someone for a set time, then unban them automatically. +tempban @user 7d reason"""
    try:
        seconds = parse_duration_seconds(duration)
    except ValueError:
        return await ctx.send(
            "Invalid duration. Examples: `12h`, `3d`, `2w` (max **365 days**). A bare number means minutes."
        )
    if seconds < 60 or seconds > TEMPBAN_MAX_SECONDS:
        return await ctx.send("A temporary ban must be between **1 minute and 365 days**.")
    reason = (reason or "No reason provided").strip()[:900] or "No reason provided"
    member = ctx.guild.get_member(user.id)
    if member is not None and not can_moderate_target(ctx, member):
        return await ctx.send("You can’t ban that member because of role hierarchy.")
    label = format_duration_label(seconds)
    expires_at = int(datetime.now(timezone.utc).timestamp()) + seconds

    # DM first: once banned they usually can't be reached any more.
    dm_msg = await dm_mod_action(
        user, action="Temporary ban", moderator=ctx.author, reason=reason, guild=ctx.guild,
        duration=label, color=ERROR_COLOR,
        note=f"You will be unbanned automatically <t:{expires_at}:R>.",
    )
    try:
        await ctx.guild.ban(discord.Object(id=user.id), reason=f"Tempban ({label}) by {ctx.author}: {reason}")
    except discord.Forbidden:
        await _undo_dm(dm_msg)
        return await ctx.send("I don’t have permission to ban that user. Check my role is above theirs and I have Ban Members.")
    except discord.HTTPException:
        await _undo_dm(dm_msg)
        logger.exception("Tempban failed for %s", user.id)
        return await ctx.send("Discord blocked the ban. Please try again.")

    db.execute(
        "INSERT OR REPLACE INTO temp_bans(guild_id,user_id,moderator_id,reason,expires_at) VALUES(?,?,?,?,?)",
        (ctx.guild.id, user.id, ctx.author.id, reason, expires_at),
    )
    db.commit()
    sanction_id = record_sanction(ctx.guild.id, user.id, ctx.author.id, "Tempban", reason,
                                  details=f"Duration: {label}")
    panel = build_mod_action_embed(
        action_title="Member temporarily banned",
        member_display=f"<@{user.id}>\n`{user.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=[
            ("Duration", f"**{label}**", True),
            ("Unbans", f"<t:{expires_at}:R>", True),
            dm_status_field(dm_msg),
        ],
        color=ERROR_COLOR,
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"⏱️ **Temp ban**\nUser: {user} (`{user.id}`)\nDuration: {label}\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}\nCase: #{sanction_id}",
    )


@bot.command(name="tempbans", aliases=["tbans", "activetempbans"])
@commands.guild_only()
@require_ban()
async def tempbans_cmd(ctx):
    """List every active temporary ban and when it ends."""
    rows = db.execute(
        "SELECT user_id, moderator_id, reason, expires_at FROM temp_bans "
        "WHERE guild_id=? ORDER BY expires_at LIMIT 25",
        (ctx.guild.id,),
    ).fetchall()
    embed = discord.Embed(title="RNG  /  ACTIVE TEMP BANS", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    if not rows:
        embed.description = "Nobody is temp banned right now."
    else:
        lines = []
        for user_id, mod_id, reason, expires_at in rows:
            safe = discord.utils.escape_markdown(discord.utils.escape_mentions(reason or "No reason"))[:120]
            lines.append(f"<@{user_id}> (`{user_id}`) · ends <t:{expires_at}:R>\n┗ by <@{mod_id}> · {safe}")
        embed.description = "\n".join(lines)[:4000]
    embed.set_footer(text=f"RNG  ·  {len(rows)} active  ·  STAFF ACTION")
    await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="baninfo", aliases=["checkban"])
@commands.guild_only()
@require_ban()
async def baninfo_cmd(ctx, user_id: int):
    """Look up why someone is banned. +baninfo <user id>"""
    try:
        entry = await ctx.guild.fetch_ban(discord.Object(id=user_id))
    except discord.NotFound:
        return await ctx.send("That user isn’t banned in this server.")
    except (discord.Forbidden, discord.HTTPException):
        return await ctx.send("I couldn’t read the ban list. I need the **Ban Members** permission.")
    embed = discord.Embed(title="RNG  /  BAN INFO", color=ERROR_COLOR, timestamp=discord.utils.utcnow())
    embed.add_field(name="User", value=f"{entry.user}\n`{entry.user.id}`", inline=True)
    embed.add_field(
        name="Reason",
        value=discord.utils.escape_markdown(discord.utils.escape_mentions(entry.reason or "No reason recorded"))[:1024],
        inline=False,
    )
    temp = db.execute(
        "SELECT expires_at FROM temp_bans WHERE guild_id=? AND user_id=?", (ctx.guild.id, user_id)
    ).fetchone()
    if temp:
        embed.add_field(name="Temp ban", value=f"Unbans <t:{temp[0]}:R>", inline=True)
    if db.execute("SELECT 1 FROM blacklist WHERE guild_id=? AND user_id=?", (ctx.guild.id, user_id)).fetchone():
        embed.add_field(name="Blacklisted", value="Yes - re-banned automatically if unbanned by hand.", inline=False)
    embed.set_thumbnail(url=entry.user.display_avatar.url)
    embed.set_footer(text="RNG  ·  STAFF ACTION")
    await ctx.send(embed=embed)


# ------------------------------ STAFF: VOICE -------------------------------
@bot.command(name="vckick", aliases=["vcdisconnect", "disconnect"])
@commands.guild_only()
@require_staff_rank(2)
async def vckick_cmd(ctx, member: FlexibleMember, *, reason="No reason provided"):
    """Disconnect someone from their voice channel. +vckick @user [reason]"""
    if not isinstance(member, discord.Member):
        return await ctx.send("I couldn't find that member in this server.")
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t VC kick that member because of role hierarchy.")
    if member.voice is None or member.voice.channel is None:
        return await ctx.send(f"{member.display_name} isn’t in a voice channel.",
                              allowed_mentions=discord.AllowedMentions.none())
    reason = (reason or "No reason provided").strip()[:900] or "No reason provided"
    channel_name = member.voice.channel.name
    try:
        await member.move_to(None, reason=f"{ctx.author}: {reason}")
    except discord.Forbidden:
        return await ctx.send("I can’t disconnect them. I need **Move Members** and a higher role.")
    except discord.HTTPException:
        logger.exception("vckick failed for %s", member.id)
        return await ctx.send("Discord couldn’t disconnect them. Are they still in voice?")
    sanction_id = record_sanction(ctx.guild.id, member.id, ctx.author.id, "VC Kick", reason,
                                  details=f"Disconnected from {channel_name}")
    dm_msg = await dm_mod_action(member, action="Voice kick (disconnected)", moderator=ctx.author,
                                 reason=reason, guild=ctx.guild, case_id=sanction_id)
    panel = build_mod_action_embed(
        action_title="Disconnected from voice",
        member_display=f"{member.mention}\n`{member.id}`",
        reason=reason,
        moderator=f"{ctx.author.mention}\n`{ctx.author.id}`",
        case_id=sanction_id,
        extra_fields=[("Was in", f"**{discord.utils.escape_markdown(channel_name)}**", True), dm_status_field(dm_msg)],
        color=WARN_COLOR,
        thumbnail_url=getattr(member.display_avatar, "url", None),
    )
    await ctx.send(embed=panel)
    await send_mod_log(
        ctx.guild,
        f"🔌 **VC kick**\nUser: {member} (`{member.id}`)\nFrom: {channel_name}\n"
        f"Moderator: {ctx.author} (`{ctx.author.id}`)\nReason: {reason}\nCase: #{sanction_id}",
    )


@bot.command(name="vcmove", aliases=["movevc", "vcm"])
@commands.guild_only()
@require_staff_rank(2)
async def vcmove_cmd(ctx, member: FlexibleMember, *, channel: discord.VoiceChannel):
    """Move someone to another voice channel. +vcmove @user <voice channel name/id>"""
    if not isinstance(member, discord.Member):
        return await ctx.send("I couldn't find that member in this server.")
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can’t move that member because of role hierarchy.")
    if member.voice is None or member.voice.channel is None:
        return await ctx.send(f"{member.display_name} isn’t in a voice channel.",
                              allowed_mentions=discord.AllowedMentions.none())
    if member.voice.channel.id == channel.id:
        return await ctx.send("They’re already in that voice channel.")
    origin = member.voice.channel.name
    try:
        await member.move_to(channel, reason=f"Moved by {ctx.author}")
    except discord.Forbidden:
        return await ctx.send("I can’t move them there. I need **Move Members** and access to that channel.")
    except discord.HTTPException:
        logger.exception("vcmove failed for %s", member.id)
        return await ctx.send("Discord couldn’t move them. Are they still in voice?")
    await ctx.send(
        embed=build_rng_embed(
            f"Moved {member.mention} from **{discord.utils.escape_markdown(origin)}** to {channel.mention}.",
            title="RNG  /  VC MOVE", color=SUCCESS_COLOR, footer="RNG  ·  STAFF ACTION",
        ),
        allowed_mentions=discord.AllowedMentions.none(),
    )
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"🔀 **VC move**\nUser: {member} (`{member.id}`)\n{origin} → {channel.name}\n"
        f"By: {ctx.author} (`{ctx.author.id}`)",
    ))


# ------------------------------ STAFF: CHANNELS ----------------------------
@bot.command(name="hide", aliases=["hidechannel"])
@commands.guild_only()
@require_staff_rank(2)
async def hide_cmd(ctx, channel: Optional[discord.TextChannel] = None):
    """Hide a channel from @everyone. +hide [#channel]"""
    channel = channel or ctx.channel
    overwrite = channel.overwrites_for(ctx.guild.default_role)
    if overwrite.view_channel is False:
        return await ctx.send(f"{channel.mention} is already hidden.")
    overwrite.view_channel = False
    try:
        await channel.set_permissions(ctx.guild.default_role, overwrite=overwrite,
                                      reason=f"Hidden by {ctx.author}")
    except discord.Forbidden:
        return await ctx.send("I don’t have permission to edit that channel. I need **Manage Channels / Permissions**.")
    except discord.HTTPException:
        return await ctx.send("Discord couldn’t hide that channel. Please try again.")
    await ctx.send(f"🙈 {channel.mention} is now hidden from @everyone.")
    asyncio.create_task(send_mod_log(
        ctx.guild, f"🙈 **Channel hidden**\nChannel: {channel.mention}\nBy: {ctx.author} (`{ctx.author.id}`)"))


@bot.command(name="unhide", aliases=["unhidechannel"])
@commands.guild_only()
@require_staff_rank(2)
async def unhide_cmd(ctx, channel: Optional[discord.TextChannel] = None):
    """Make a hidden channel visible to @everyone again. +unhide [#channel]"""
    channel = channel or ctx.channel
    overwrite = channel.overwrites_for(ctx.guild.default_role)
    if overwrite.view_channel is not False:
        return await ctx.send(f"{channel.mention} isn’t hidden.")
    overwrite.view_channel = None
    try:
        await channel.set_permissions(ctx.guild.default_role, overwrite=overwrite,
                                      reason=f"Unhidden by {ctx.author}")
    except discord.Forbidden:
        return await ctx.send("I don’t have permission to edit that channel. I need **Manage Channels / Permissions**.")
    except discord.HTTPException:
        return await ctx.send("Discord couldn’t unhide that channel. Please try again.")
    await ctx.send(f"👀 {channel.mention} is visible again.")
    asyncio.create_task(send_mod_log(
        ctx.guild, f"👀 **Channel unhidden**\nChannel: {channel.mention}\nBy: {ctx.author} (`{ctx.author.id}`)"))


# ------------------------------ STAFF: CASES -------------------------------
@bot.command(name="case", aliases=["sanction", "lookupcase"])
@commands.guild_only()
@require_staff_rank(1)
async def case_cmd(ctx, case_id: int):
    """Look up one sanction by its case number. +case 123"""
    row = db.execute(
        "SELECT id, user_id, moderator_id, sanction_type, reason, details, created_at "
        "FROM sanctions WHERE guild_id=? AND id=?",
        (ctx.guild.id, case_id),
    ).fetchone()
    if row is None:
        return await ctx.send("I couldn’t find a case with that number.")
    cid, user_id, mod_id, kind, reason, details, created_at = row
    embed = discord.Embed(title=f"RNG  /  CASE #{cid}", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    embed.add_field(name="Type", value=f"**{kind}**", inline=True)
    embed.add_field(name="Member", value=f"<@{user_id}>\n`{user_id}`", inline=True)
    embed.add_field(name="Staff", value=f"<@{mod_id}>\n`{mod_id}`", inline=True)
    embed.add_field(name="Date", value=_db_time_label(created_at), inline=True)
    embed.add_field(
        name="Reason",
        value=discord.utils.escape_markdown(discord.utils.escape_mentions(reason or "No reason"))[:1024],
        inline=False,
    )
    if details:
        embed.add_field(name="Details", value=discord.utils.escape_mentions(str(details))[:1024], inline=False)
    embed.set_footer(text="RNG  ·  STAFF ACTION")
    await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="reason", aliases=["editreason", "casereason"])
@commands.guild_only()
@require_staff_rank(2)
async def reason_cmd(ctx, case_id: int, *, new_reason: str):
    """Change the reason on a case. +reason <case id> <new reason>"""
    new_reason = new_reason.strip()[:900]
    if not new_reason:
        return await ctx.send(f"Write the new reason too. Example: `{PREFIX}reason 123 spamming in #general`")
    row = db.execute(
        "SELECT user_id, sanction_type, reason, source_warning_id FROM sanctions WHERE guild_id=? AND id=?",
        (ctx.guild.id, case_id),
    ).fetchone()
    if row is None:
        return await ctx.send("I couldn’t find a case with that number.")
    user_id, kind, old_reason, warning_id = row
    db.execute("UPDATE sanctions SET reason=? WHERE guild_id=? AND id=?", (new_reason, ctx.guild.id, case_id))
    if warning_id:
        db.execute("UPDATE warnings SET reason=? WHERE guild_id=? AND id=?", (new_reason, ctx.guild.id, warning_id))
    db.commit()
    await ctx.send(
        embed=build_rng_embed(
            f"Case **#{case_id}** ({kind}) for <@{user_id}> now reads:\n> "
            f"{discord.utils.escape_markdown(discord.utils.escape_mentions(new_reason))}",
            title="RNG  /  REASON UPDATED", color=SUCCESS_COLOR, footer="RNG  ·  STAFF ACTION",
        ),
        allowed_mentions=discord.AllowedMentions.none(),
    )
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"✏️ **Case reason edited**\nCase: #{case_id} ({kind}) · User ID: `{user_id}`\n"
        f"By: {ctx.author} (`{ctx.author.id}`)\nOld: {old_reason}\nNew: {new_reason}",
    ))


@bot.command(name="mutelist", aliases=["timeouts", "muted"])
@commands.guild_only()
@require_staff_rank(1)
async def mutelist_cmd(ctx):
    """Everyone who is timed out right now, including long mutes."""
    now = discord.utils.utcnow()
    now_ts = time.time()
    muted = [m for m in ctx.guild.members if m.timed_out_until and m.timed_out_until > now]
    muted.sort(key=lambda m: m.timed_out_until or now)
    long_rows = {
        int(uid): float(ends)
        for uid, ends in db.execute(
            "SELECT user_id, ends_at FROM long_mutes WHERE guild_id=? AND ends_at > ?",
            (ctx.guild.id, now_ts),
        ).fetchall()
    }
    embed = discord.Embed(title="RNG  /  ACTIVE TIMEOUTS", color=GALAXY_ACCENT, timestamp=now)
    lines = []
    seen = set()
    for m in muted[:25]:
        seen.add(m.id)
        if m.id in long_rows:
            ends = int(long_rows[m.id])
            lines.append(
                f"{m.mention} (`{m.id}`) · long mute ends <t:{ends}:R> "
                f"(current chunk <t:{int(m.timed_out_until.timestamp())}:R>)"
            )
        else:
            lines.append(f"{m.mention} (`{m.id}`) · ends <t:{int(m.timed_out_until.timestamp())}:R>")
    # long mutes not currently showing a timeout (e.g. mid-refresh)
    for uid, ends in sorted(long_rows.items(), key=lambda kv: kv[1]):
        if uid in seen:
            continue
        lines.append(f"<@{uid}> (`{uid}`) · long mute ends <t:{int(ends)}:R>")
        if len(lines) >= 25:
            break
    if not lines:
        embed.description = "Nobody is muted / timed out right now."
    else:
        extra = max(0, len(muted) + len([u for u in long_rows if u not in seen]) - len(lines))
        if extra:
            lines.append(f"…and **{extra}** more.")
        embed.description = "\n".join(lines)
    total = len(set(m.id for m in muted) | set(long_rows))
    embed.set_footer(text=f"RNG  ·  {total} muted  ·  STAFF ACTION")
    await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


# ------------------------------ STAFF: MESSAGING ---------------------------
@bot.command(name="dm", aliases=["dmuser"])
@commands.guild_only()
@require_staff_rank(3)
async def dm_cmd(ctx, member: FlexibleMember, *, text: str):
    """DM a member through the bot. It shows who sent it, and it's logged. +dm @user <message>"""
    # This user is explicitly blocked from +dm, regardless of staff roles,
    # Administrator permission, or server ownership bypasses in the command check.
    if ctx.author.id in SPECIAL_USERS:  # was a hardcoded founder ID
        return await ctx.send("You aren't allowed to use the +dm command.", delete_after=10)
    if not isinstance(member, discord.Member):
        return await ctx.send("I couldn't find that member in this server.", delete_after=10)
    if member.bot:
        return await ctx.send("I can’t DM bots.", delete_after=10)
    # Members with the Main Founder role cannot be reached via this command.
    if any(role.id == ROLE_IDS["spongebob"] for role in member.roles):
        return await ctx.send(f"I couldn’t DM {member.display_name}.", delete_after=10,
                              allowed_mentions=discord.AllowedMentions.none())
    text = text.strip()[:1800]
    if not text:
        return await ctx.send(f"Write a message too. Example: `{PREFIX}dm @user hey, please check your tickets`",
                              delete_after=10)
    embed = discord.Embed(
        title="RNG  /  STAFF MESSAGE",
        description=discord.utils.escape_mentions(text),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(name="Server", value=discord.utils.escape_markdown(ctx.guild.name), inline=True)
    embed.add_field(name="Sent by", value=f"{discord.utils.escape_markdown(ctx.author.display_name)} (`{ctx.author.id}`)", inline=True)
    embed.set_footer(text="RNG  ·  STAFF MESSAGE")
    try:
        await member.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        return await ctx.send(f"{ctx.author.mention} I couldn’t DM {member.display_name}. Their DMs are closed.",
                              delete_after=10, allowed_mentions=discord.AllowedMentions.none())
    await ctx.send(f"✅ Sent your message to **{discord.utils.escape_markdown(member.display_name)}**.", delete_after=8)
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"💬 **Staff DM**\nTo: {member} (`{member.id}`)\nBy: {ctx.author} (`{ctx.author.id}`)\nMessage: {text[:900]}",
    ))


@bot.command(name="say", aliases=["echo"])
@commands.guild_only()
@require_staff_rank(5)
async def say_cmd(ctx, channel: Optional[discord.TextChannel] = None, *, text: str):
    """Make the bot post a plain message. It's logged. +say [#channel] <text>"""
    channel = channel or ctx.channel
    text = text.strip()[:1900]
    if not text:
        return await ctx.send(f"Usage: `{PREFIX}say [#channel] <text>`", delete_after=10)
    perms = channel.permissions_for(ctx.guild.me)
    if not (perms.view_channel and perms.send_messages):
        return await ctx.send(f"I don’t have permission to post in {channel.mention}.", delete_after=10)
    try:
        await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException):
        return await ctx.send("Discord wouldn’t let me post that.", delete_after=10)
    if channel.id != ctx.channel.id:
        await ctx.send(f"✅ Posted in {channel.mention}.", delete_after=8)
    asyncio.create_task(send_mod_log(
        ctx.guild,
        f"🗣️ **Say**\nBy: {ctx.author} (`{ctx.author.id}`)\nChannel: {channel.mention}\nText: {text[:900]}",
    ))


# ------------------------------ MEMBER: SERVER -----------------------------
@bot.command(name="icon", aliases=["servericon", "guildicon"])
@commands.guild_only()
async def icon_cmd(ctx):
    """Show the server icon in full size."""
    if ctx.guild.icon is None:
        return await ctx.send("This server doesn’t have an icon.")
    embed = discord.Embed(title=f"{ctx.guild.name}  ·  server icon", color=GALAXY_ACCENT)
    embed.set_image(url=ctx.guild.icon.with_size(1024).url)
    embed.set_footer(text="Random RNG Game")
    await ctx.send(embed=embed)


@bot.command(name="boosters", aliases=["boosts"])
@commands.guild_only()
async def boosters_cmd(ctx):
    """Who is boosting the server."""
    boosters = sorted(
        ctx.guild.premium_subscribers,
        key=lambda m: m.premium_since or discord.utils.utcnow(),
    )
    embed = discord.Embed(title="RNG  /  SERVER BOOSTERS", color=GALAXY_ACCENT, timestamp=discord.utils.utcnow())
    embed.add_field(name="Boosts", value=f"**{ctx.guild.premium_subscription_count}**", inline=True)
    embed.add_field(name="Level", value=f"**{ctx.guild.premium_tier}**", inline=True)
    if boosters:
        lines = [
            f"{m.mention}" + (f" · since <t:{int(m.premium_since.timestamp())}:D>" if m.premium_since else "")
            for m in boosters[:30]
        ]
        if len(boosters) > 30:
            lines.append(f"…and **{len(boosters) - 30}** more.")
        embed.add_field(name=f"Boosters ({len(boosters)})", value="\n".join(lines)[:1024], inline=False)
    else:
        embed.add_field(name="Boosters", value="Nobody is boosting right now.", inline=False)
    embed.set_footer(text="Random RNG Game")
    await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


# ------------------------------ MEMBER: PROFILE ----------------------------
@bot.command(name="banner")
@commands.guild_only()
async def banner_cmd(ctx, target_input: str = None):
    """Show someone's profile banner. +banner [@user]"""
    if target_input is None:
        user = ctx.author
    else:
        user = await resolve_user_arg(ctx, target_input)
    try:
        user = await bot.fetch_user(user.id)  # banners are only on the full user object
    except (discord.NotFound, discord.HTTPException):
        return await ctx.send("I couldn’t look that user up.")
    if user.banner is None:
        return await ctx.send(
            f"**{discord.utils.escape_markdown(user.display_name)}** doesn’t have a profile banner.",
            allowed_mentions=discord.AllowedMentions.none(),
        )
    embed = discord.Embed(title=f"{user.display_name}  ·  banner", color=user.accent_color or GALAXY_ACCENT)
    embed.set_image(url=user.banner.with_size(1024).url)
    embed.set_footer(text="Random RNG Game")
    await ctx.send(embed=embed)


# ------------------------------ MEMBER: FUN --------------------------------
def _clean_name(value):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))


@bot.command(name="ship")
@commands.guild_only()
async def ship_cmd(ctx, first: FlexibleMember, second: FlexibleMember = None):
    """Check the compatibility of two people. +ship @a [@b]"""
    if second is None:
        first, second = ctx.author, first
    low, high = sorted((first.id, second.id))
    percent = int(hashlib.md5(f"{low}:{high}".encode()).hexdigest(), 16) % 101  # same pair, same result
    if percent >= 90:
        verdict = "Soulmates. Plan the wedding. 💍"
    elif percent >= 70:
        verdict = "Something is definitely there. 💕"
    elif percent >= 50:
        verdict = "Could work with a little effort. 🙂"
    elif percent >= 30:
        verdict = "Better as friends. 🤝"
    else:
        verdict = "Yeah… no. 💀"
    filled = percent // 10
    bar = "█" * filled + "░" * (10 - filled)
    name_a, name_b = first.display_name, second.display_name
    ship_name = name_a[: max(1, len(name_a) // 2)] + name_b[len(name_b) // 2:]
    embed = discord.Embed(
        title="RNG  /  SHIP",
        description=(
            f"**{_clean_name(name_a)}** × **{_clean_name(name_b)}**\n"
            f"Ship name: **{_clean_name(ship_name)}**\n\n`{bar}` **{percent}%**\n{verdict}"
        ),
        color=GALAXY_ACCENT,
    )
    embed.set_footer(text="RNG  ·  just for fun")
    await ctx.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="rate")
@commands.guild_only()
async def rate_cmd(ctx, *, thing: str):
    """Rate anything out of 10. +rate pineapple pizza"""
    thing = thing.strip()[:100]
    if not thing:
        return await ctx.send(f"Tell me what to rate. Example: `{PREFIX}rate pineapple pizza`")
    score = int(hashlib.md5(thing.lower().encode()).hexdigest(), 16) % 11  # same thing, same score
    emoji = "💀" if score <= 2 else "😬" if score <= 4 else "🙂" if score <= 6 else "🔥" if score <= 9 else "👑"
    await ctx.send(
        f"{emoji} I rate **{_clean_name(thing)}** a **{score}/10**.",
        allowed_mentions=discord.AllowedMentions.none(),
    )


HUG_LINES = [
    "{a} gives {b} a big warm hug 🤗",
    "{a} wraps {b} in the comfiest hug ever 💜",
    "{a} sneaks up and hugs {b} 🫂",
    "{a} hugs {b} and refuses to let go 🥹",
]
PAT_LINES = [
    "{a} gently pats {b} on the head ✨",
    "{a} gives {b} some well-deserved headpats 💫",
    "{a} pats {b} - good job! 🌟",
    "{a} pat pat pats {b} 🐾",
]


async def _send_interaction_line(ctx, member, lines, color):
    a, b = _clean_name(ctx.author.display_name), _clean_name(member.display_name)
    if member.id == ctx.author.id:
        text = f"{a} treats themselves to some self-care 💖"
    elif member.bot:
        text = f"{a} tries it on **{b}**. The bot appreciates it. 🤖"
    else:
        text = random.choice(lines).format(a=f"**{a}**", b=f"**{b}**")
    await ctx.send(embed=discord.Embed(description=text, color=color),
                   allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="hug")
@commands.guild_only()
async def hug_cmd(ctx, member: FlexibleMember):
    """Give someone a hug. +hug @user"""
    await _send_interaction_line(ctx, member, HUG_LINES, GALAXY_ACCENT)


@bot.command(name="pat", aliases=["headpat"])
@commands.guild_only()
async def pat_cmd(ctx, member: FlexibleMember):
    """Give someone a headpat. +pat @user"""
    await _send_interaction_line(ctx, member, PAT_LINES, GALAXY_ACCENT)


# ------------------------------ MEMBER: TOOLS ------------------------------
_CALC_BIN = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_CALC_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _calc_eval(node, depth=0):
    """Evaluate a tiny arithmetic expression safely (no names, calls or attributes)."""
    if depth > 30:
        raise ValueError("Too deeply nested")
    if isinstance(node, ast.Expression):
        return _calc_eval(node.body, depth + 1)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _CALC_UN:
        return _CALC_UN[type(node.op)](_calc_eval(node.operand, depth + 1))
    if isinstance(node, ast.BinOp) and type(node.op) in _CALC_BIN:
        left = _calc_eval(node.left, depth + 1)
        right = _calc_eval(node.right, depth + 1)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("Exponent too large")
        result = _CALC_BIN[type(node.op)](left, right)
        if isinstance(result, int) and result.bit_length() > 4096:
            raise ValueError("Result too large")
        return result
    raise ValueError("Only numbers and + - * / // % ** ( ) are allowed")


@bot.command(name="calc", aliases=["calculate", "math"])
async def calc_cmd(ctx, *, expression: str):
    """Quick calculator. +calc (12 + 8) * 3 / 2   (use ^ or ** for powers)"""
    cleaned = expression.strip().replace("^", "**").replace("×", "*").replace("÷", "/").replace(",", "")
    if not cleaned or len(cleaned) > 200:
        return await ctx.send("Give me a short math expression, e.g. `+calc (12 + 8) * 3 / 2`.")
    try:
        result = _calc_eval(ast.parse(cleaned, mode="eval"))
    except ZeroDivisionError:
        return await ctx.send("You can’t divide by zero. 🙃")
    except (ValueError, SyntaxError, OverflowError, RecursionError, TypeError):
        return await ctx.send("I couldn’t work that out. I only understand numbers and `+ - * / // % ** ( )`.")
    if isinstance(result, float):
        if result != result or result in (float("inf"), float("-inf")):
            return await ctx.send("That result is too big to show.")
        shown = f"{int(result):,}" if result.is_integer() and abs(result) < 1e15 else f"{result:,.10g}"
    else:
        shown = f"{result:,}"
    await ctx.send(
        embed=build_rng_embed(
            f"`{discord.utils.escape_markdown(expression.strip()[:150])}`\n= **{shown[:200]}**",
            title="RNG  /  CALCULATOR", color=GALAXY_ACCENT, footer="Random RNG Game",
        ),
        allowed_mentions=discord.AllowedMentions.none(),
    )


@bot.command(name="timestamp", aliases=["ts"])
async def timestamp_cmd(ctx, *, when: str = "now"):
    """Make Discord timestamps. +timestamp 2h  /  +timestamp 3d  /  +timestamp now"""
    text = (when or "now").strip().lower()
    if text.startswith("in "):
        text = text[3:].strip()
    base = int(datetime.now(timezone.utc).timestamp())
    if text == "now":
        ts = base
    else:
        try:
            ts = base + parse_duration_seconds(text)
        except ValueError:
            return await ctx.send("Try a length of time from now, like `30m`, `2h`, `3d` or `1w` (or just `now`).")
    formats = [("t", "Short time"), ("T", "Long time"), ("d", "Short date"), ("D", "Long date"),
               ("f", "Short date & time"), ("F", "Full date & time"), ("R", "Relative")]
    lines = [f"**{label}** · <t:{ts}:{code}>\n`<t:{ts}:{code}>`" for code, label in formats]
    embed = discord.Embed(title="RNG  /  TIMESTAMPS", description="\n".join(lines), color=GALAXY_ACCENT)
    embed.set_footer(text="Copy the code in the box to use it in any message")
    await ctx.send(embed=embed)


@bot.command(name="color", aliases=["colour"])
async def color_cmd(ctx, hex_code: str):
    """Preview a colour. +color #6f42c1"""
    match = re.fullmatch(r"#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})", hex_code.strip())
    if not match:
        return await ctx.send("Give me a hex colour, like `#6f42c1` or `#fff`.")
    digits = match.group(1)
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    value = int(digits, 16)
    r, g, b = (value >> 16) & 255, (value >> 8) & 255, value & 255
    embed = discord.Embed(
        title=f"#{digits.upper()}",
        description=f"**RGB** `{r}, {g}, {b}`\n**Decimal** `{value}`",
        color=discord.Color(value),
    )
    embed.set_footer(text="Random RNG Game")
    await ctx.send(embed=embed)




# #############################################################################
# #############################################################################
# APPLICATIONS SYSTEM - staff & tester
#
#  /apppanel type:staff|tester   Perm 5+ posts the panel (no auto-post)
#  Apply → bot DMs the questions one by one (Appy-style)
#  Submit → pending channel + manager ping
#  Accept / Deny → only Manager Team role (or special/owner)
#    staff accept  → Trial Moderator
#    tester accept → Tester + Staff Team
#  Accepted / denied copies go to their channels; applicant is DMed
#  /appstatus type state       Perm 5+ opens/closes applications (panel updates live)
#  Panels show Open/Closed + pending count; "My status" button; 7-day deny cooldown
#  Applicants review answers (Submit / Restart / Cancel) before it reaches managers
# #############################################################################

APP_PANEL_CHANNEL_ID = 1565476370606202944  # apps post channel
APP_PENDING_CHANNEL_ID = 1565476371436802162
APP_ACCEPTED_CHANNEL_ID = 1565476371436802163
APP_DENIED_CHANNEL_ID = 1565476371436802160
APP_TICKET_CATEGORY_ID = 1578608340056014991  # ticket category
MANAGER_TEAM_ROLE_ID = STAFF_APP_PING_ROLE_ID  # manager team
STAFF_TEAM_ROLE_ID = 1565476366521212957  # staff team
TESTER_ROLE_ID = 1565476366521212956  # Tester (same as ROLE_IDS["tester"]); given when an application is accepted
# Channels accepted applicants (staff + tester) are told to go to
STAFF_GUIDELINES_APP_CHANNEL_ID = 1565476371076087866
STAFF_COMMANDS_CHANNEL_ID = 1565476371273097259
STAFF_ALERTS_CHANNEL_ID = 1565476371076087863
APP_STARTED_GREEN = discord.Color.from_rgb(87, 242, 135)

# Each question is (short label shown to managers, full question shown to the applicant).
STAFF_APP_QUESTIONS = [
    ("About you",
     "How old are you, what's your timezone, and roughly how many hours a week can you realistically "
     "give to staff duties?"),
    ("Time in server",
     "How long have you been in Random RNG Game, and what do you usually do here? "
     "Tell us how you already contribute to the community."),
    ("Experience",
     "What moderation or staff experience do you have (Discord servers, Roblox groups, games)? "
     "Say what you handled and what you learned. If you have none, say so - honesty is fine."),
    ("Why staff",
     "Why do you want to be staff here specifically? Skip the generic answer - "
     "what do you want to protect or improve in this community?"),
    ("Scenario: spam & toxicity",
     "SCENARIO - A member is spamming and insulting others in chat. Other members already asked them "
     "to stop and it didn't work. Walk us through exactly what you would do, step by step."),
    ("Scenario: friend breaks rules",
     "SCENARIO - Your close friend breaks a server rule right in front of you and begs you to let it slide. "
     "What do you do?"),
    ("Scenario: public argument",
     "SCENARIO - You punish a member and they start arguing in public chat, calling you unfair while "
     "everyone watches. How do you handle it?"),
    ("Scenario: staff abuse report",
     "SCENARIO - A member DMs you saying another staff member abused their power. You have no proof yet. "
     "What do you do?"),
    ("Scenario: raid",
     "SCENARIO - A raid starts: a dozen new accounts flood chat with invite links and nobody senior is "
     "online. What are your first three moves?"),
    ("Weakness & growth",
     "Name one real weakness you have and what you're doing to improve it. Then tell us about one mistake "
     "you've made in a community and what it taught you."),
    ("Your idea",
     "Give one concrete idea to help the server grow or stay active (an event, a system, a change) "
     "and how you would help make it happen."),
    ("Agreement",
     "Do you understand and agree that: leaking staff-only information gets you demoted, 3 active staff "
     "strikes get you demoted, you must follow server rules, Roblox TOS and Discord TOS, you will tell the "
     "Manager Team if you'll be inactive, and Trial Moderators are supervised and can be removed at any time?\n\n"
     "Type **I agree** and add anything else we should know."),
]

TESTER_APP_QUESTIONS = [
    ("About you",
     "How old are you, what's your timezone, and what hours are you usually online to test?"),
    ("Game experience",
     "How long have you been playing Random RNG Game, and what do you know about how it works "
     "(rolling, luck, rarities, progression)? Explain it like you're teaching a new player (4-6 sentences)."),
    ("Why test",
     "Why do you want to be a Tester for Random RNG Game? Skip the generic answer - what excites you "
     "about trying updates before everyone else?"),
    ("Testing experience",
     "Have you tested games, updates or bots before (Roblox, Discord, beta programs)? What did you do? "
     "If not, tell us how you already help improve the game."),
    ("Scenario: new update",
     "SCENARIO - A new update is on the test server. Walk us through how you would test it: what do you "
     "try first, and how do you make sure you didn't miss anything?"),
    ("Scenario: bug report",
     "SCENARIO - You find a bug. Write the exact report you would post: title, steps to reproduce, what "
     "you expected, what happened, and anything else a developer needs."),
    ("Scenario: free glitch",
     "SCENARIO - You discover a glitch that gives free rolls, luck or items. Testers must never abuse bugs. "
     "What exactly do you do?"),
    ("Scenario: leaks",
     "SCENARIO - A friend keeps asking you for screenshots or info about the update you're testing before "
     "it's announced. How do you respond?"),
    ("Scenario: can't reproduce",
     "SCENARIO - You report a bug, but another tester says they can't reproduce it. How do you handle it?"),
    ("Feedback",
     "Pick one thing in the game you think could be better and give constructive feedback on it, "
     "including how you'd test your idea."),
    ("Time & reliability",
     "How much time per week can you give to testing, and how will you let us know if you'll be away?"),
    ("Agreement",
     "Do you understand that Testers are not moderators and cannot warn, timeout, kick or ban, that you must "
     "keep unreleased content private, never abuse bugs, follow server rules, Roblox TOS and Discord TOS, "
     "and that you can be removed if you're inactive or misuse the role?\n\n"
     "Type **I agree** and add anything else we should know."),
]

db.execute("""CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    app_type TEXT NOT NULL,
    answers TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    reviewer_id INTEGER,
    message_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    reviewed_at TEXT
)""")
db.execute(
    "CREATE INDEX IF NOT EXISTS idx_apps_user ON applications(guild_id, user_id, app_type, status)"
)
db.commit()

# In-progress DM questionnaires: user_id -> state dict
_active_app_sessions = {}

APP_DENY_COOLDOWN_DAYS = 7              # denied applicants must wait this long to reapply
APP_SESSION_TIMEOUT_SECONDS = 30 * 60   # DM questionnaire expires after this much silence
APP_MAX_ANSWER_LENGTH = 1000
APP_EMBED_ANSWER_LIMIT = 350            # per-answer preview size inside review embeds (6000 char embed cap)

db.execute("""CREATE TABLE IF NOT EXISTS app_settings (
    guild_id INTEGER NOT NULL,
    app_type TEXT NOT NULL,
    is_open INTEGER NOT NULL DEFAULT 1,
    panel_channel_id INTEGER,
    panel_message_id INTEGER,
    PRIMARY KEY (guild_id, app_type)
)""")
db.commit()
# Helper applications are now Tester applications: carry old rows and open/closed state over.
db.execute("UPDATE applications SET app_type='tester' WHERE app_type='helper'")
db.execute("UPDATE OR IGNORE app_settings SET app_type='tester' WHERE app_type='helper'")
db.execute("DELETE FROM app_settings WHERE app_type='helper'")
db.commit()


def _app_label(app_type):
    return "Staff Application" if app_type == "staff" else "Tester Application"


def _app_is_open(guild_id, app_type):
    row = db.execute(
        "SELECT is_open FROM app_settings WHERE guild_id=? AND app_type=?", (guild_id, app_type)
    ).fetchone()
    return True if row is None else bool(row[0])


def _app_set_open(guild_id, app_type, is_open):
    db.execute(
        "INSERT INTO app_settings(guild_id, app_type, is_open) VALUES(?,?,?) "
        "ON CONFLICT(guild_id, app_type) DO UPDATE SET is_open=excluded.is_open",
        (guild_id, app_type, 1 if is_open else 0),
    )
    db.commit()


def _app_set_panel(guild_id, app_type, channel_id, message_id):
    db.execute(
        "INSERT INTO app_settings(guild_id, app_type, panel_channel_id, panel_message_id) VALUES(?,?,?,?) "
        "ON CONFLICT(guild_id, app_type) DO UPDATE SET "
        "panel_channel_id=excluded.panel_channel_id, panel_message_id=excluded.panel_message_id",
        (guild_id, app_type, channel_id, message_id),
    )
    db.commit()


def _app_pending_count(guild_id, app_type):
    return db.execute(
        "SELECT COUNT(*) FROM applications WHERE guild_id=? AND app_type=? AND status='pending'",
        (guild_id, app_type),
    ).fetchone()[0]


def _app_queue_position(guild_id, app_type, app_id):
    return db.execute(
        "SELECT COUNT(*) FROM applications WHERE guild_id=? AND app_type=? AND status='pending' AND id<=?",
        (guild_id, app_type, app_id),
    ).fetchone()[0]


def _app_db_time(text):
    """sqlite CURRENT_TIMESTAMP text -> unix seconds (or None)."""
    try:
        return int(datetime.strptime(str(text), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError):
        return None


def _app_cooldown_until(guild_id, user_id, app_type):
    """Unix time when a denied applicant may reapply, or None if they can apply now."""
    row = db.execute(
        "SELECT reviewed_at FROM applications WHERE guild_id=? AND user_id=? AND app_type=? "
        "AND status='denied' ORDER BY id DESC LIMIT 1",
        (guild_id, user_id, app_type),
    ).fetchone()
    denied_at = _app_db_time(row[0]) if row else None
    if denied_at is None:
        return None
    until = denied_at + APP_DENY_COOLDOWN_DAYS * 86400
    return until if until > time.time() else None


def _add_answer_fields(embed, answers):
    """Add answers as fields, trimmed so the embed stays under Discord's 6000-char cap.
    The per-answer size adapts to how many questions there are.
    Returns True if anything was trimmed (caller should attach the full text file)."""
    names_len = sum(min(len(str(n)), 256) for n in answers)
    budget = max(0, 4300 - names_len)
    limit = max(120, min(APP_EMBED_ANSWER_LIMIT, budget // max(1, len(answers))))
    trimmed = False
    for name, value in answers.items():
        text = discord.utils.escape_mentions(str(value))
        if len(text) > limit:
            text = text[:limit].rstrip() + "…"
            trimmed = True
        embed.add_field(name=str(name)[:256], value=text or "-", inline=False)
    return trimmed


def _app_answers_file(app_id, answers):
    from io import BytesIO
    lines = [f"Application #{app_id}", ""]
    for name, value in answers.items():
        lines += [str(name), str(value), ""]
    return discord.File(BytesIO("\n".join(lines).encode("utf-8")), filename=f"application-{app_id}.txt")


def _app_can_post_panel(member):
    if member is None:
        return False
    return (
        getattr(member, "id", None) in SPECIAL_USERS
        or getattr(member, "id", None) == getattr(member.guild, "owner_id", None)
        or (getattr(member, "guild_permissions", None) and member.guild_permissions.administrator)
        or has_staff_rank(member, 5)
    )


def _app_can_review(member):
    """Manager Team role (or special / owner / admin) may accept or deny."""
    if member is None:
        return False
    if getattr(member, "id", None) in SPECIAL_USERS:
        return True
    if getattr(member, "id", None) == getattr(member.guild, "owner_id", None):
        return True
    if getattr(member, "guild_permissions", None) and member.guild_permissions.administrator:
        return True
    return MANAGER_TEAM_ROLE_ID in member_role_ids(member)


def build_staff_app_panel_embed():
    embed = discord.Embed(
        title="🛡️  Staff Applications",
        description=(
            "Want a real say in how **Random RNG Game** is run?\n"
            "We're recruiting dependable members to join the staff team as **Trial Moderators**.\n\n"
            "Staff keep the community safe, fair and fun - and the people who do it well move up."
        ),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(
        name="🎁  What you get",
        value=(
            "• **Trial Moderator** and **Staff Team** roles\n"
            "• Access to the staff guidelines, commands and alerts channels\n"
            "• Moderation tools, plus guidance from the Manager Team while you're on trial\n"
            f"• A fair strike system - strikes expire after **{STAFF_STRIKE_EXPIRE_DAYS} days**"
        ),
        inline=False,
    )
    embed.add_field(
        name="📈  Growth path",
        value=(
            "Trial Moderator → Moderator → Senior Moderator → Head Moderator → Admin and beyond.\n"
            "Reliable, high-quality work gets noticed."
        ),
        inline=False,
    )
    embed.add_field(
        name="✅  What we look for",
        value=(
            "• Consistent activity and a good reputation in the server\n"
            "• Solid knowledge of the rules and Discord's Terms of Service\n"
            "• Calm, fair judgment under pressure\n"
            "• Honesty, maturity and teamwork"
        ),
        inline=False,
    )
    embed.add_field(
        name="📝  How it works",
        value=(
            f"1. Press **Apply** - the bot DMs you **{len(STAFF_APP_QUESTIONS)}** questions "
            "(about 10–15 minutes, including real scenarios)\n"
            "2. Review your answers, then submit\n"
            "3. The Manager Team reviews it and you get the decision by DM"
        ),
        inline=False,
    )
    embed.add_field(
        name="⚠️  Before you apply",
        value=(
            "Be honest and detailed. Copy-pasted, rushed or low-effort applications are denied. "
            f"If denied, you can reapply after **{APP_DENY_COOLDOWN_DAYS} days**."
        ),
        inline=False,
    )
    embed.set_footer(text="RNG  ·  ROLE MANAGEMENT")
    return embed


def build_tester_app_panel_embed():
    embed = discord.Embed(
        title="🧪  Tester Applications",
        description=(
            "Love trying new things before everyone else? Become a **Tester** and help make "
            "**Random RNG Game** better with every update.\n\n"
            "This is **not** a moderation position - Testers try things out and report what they "
            "find; they don't warn, timeout, kick or ban."
        ),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(
        name="🎁  What you get",
        value=(
            "• **Tester** and **Staff Team** roles\n"
            "• Access to the staff guidelines, commands and alerts channels\n"
            "• A real say in how the game gets polished\n"
            "• A place on the team where reliable work gets noticed"
        ),
        inline=False,
    )
    embed.add_field(
        name="🔬  What Testers do",
        value=(
            "• Try out new features and updates and give honest feedback\n"
            "• Report bugs with clear steps so they can be fixed fast\n"
            "• Keep unreleased content private until it's announced\n"
            "• Never abuse bugs - report them to staff instead"
        ),
        inline=False,
    )
    embed.add_field(
        name="✅  What we look for",
        value=(
            "• Clear, detailed and honest bug reports\n"
            "• Good knowledge of the game, the rules and the server layout\n"
            "• Reliability and a consistent presence in the community"
        ),
        inline=False,
    )
    embed.add_field(
        name="📝  How it works",
        value=(
            f"1. Press **Apply** - the bot DMs you **{len(TESTER_APP_QUESTIONS)}** questions "
            "(about 10 minutes, including real scenarios)\n"
            "2. Review your answers, then submit\n"
            "3. The Manager Team reviews it and you get the decision by DM"
        ),
        inline=False,
    )
    embed.add_field(
        name="⚠️  Before you apply",
        value=(
            "Answer honestly and in detail. Rushed or low-effort applications are denied. "
            f"If denied, you can reapply after **{APP_DENY_COOLDOWN_DAYS} days**."
        ),
        inline=False,
    )
    embed.set_footer(text="RNG  ·  ROLE MANAGEMENT")
    return embed


def build_app_panel(kind, guild):
    """Panel embed + view with a live Open/Closed status and pending count."""
    embed = build_staff_app_panel_embed() if kind == "staff" else build_tester_app_panel_embed()
    is_open = _app_is_open(guild.id, kind)
    pending = _app_pending_count(guild.id, kind)
    status = (
        "🟢 **Open** - applications are being accepted"
        if is_open else
        "🔴 **Closed** - not accepting applications right now"
    )
    embed.insert_field_at(0, name="Status", value=f"{status}\n📥 **{pending}** awaiting review", inline=False)
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    view_cls = StaffAppPanelView if kind == "staff" else TesterAppPanelView
    return embed, view_cls(closed=not is_open)


async def _refresh_app_panel(guild, kind):
    """Re-render the posted panel so its status / pending count stay current."""
    row = db.execute(
        "SELECT panel_channel_id, panel_message_id FROM app_settings WHERE guild_id=? AND app_type=?",
        (guild.id, kind),
    ).fetchone()
    if not row or not row[0] or not row[1]:
        return
    try:
        channel = await fetch_guild_text_channel(guild, row[0])
        if channel is None:
            return
        msg = await channel.fetch_message(row[1])
        embed, view = build_app_panel(kind, guild)
        await msg.edit(embed=embed, view=view)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass
    except Exception:
        logger.exception("Could not refresh %s application panel", kind)


def _app_questions(app_type):
    return STAFF_APP_QUESTIONS if app_type == "staff" else TESTER_APP_QUESTIONS


async def _dm_app_question(user, session):
    """Send the current question (or finish) to the applicant via DM."""
    questions = session["questions"]
    idx = session["index"]
    total = len(questions)
    if idx >= total:
        return await _send_app_review(user, session)

    short, q = questions[idx]
    label = "Staff Application" if session["app_type"] == "staff" else "Tester Application"
    filled = round((idx + 1) / total * 10)
    bar = "▰" * filled + "▱" * (10 - filled)
    embed = discord.Embed(
        title=f"RNG  /  {label.upper()}",
        description=f"`{bar}`  **Question {idx + 1} of {total}**\n\n**{short}**\n{q}",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="Reply in this DM · type cancel to stop · RNG · ROLE MANAGEMENT")
    try:
        await user.send(embed=embed)
        return True
    except (discord.Forbidden, discord.HTTPException):
        _active_app_sessions.pop(user.id, None)
        return False


async def _send_app_review(user, session):
    """Show the applicant their answers with Submit / Restart / Cancel before anything is posted."""
    session["stage"] = "review"
    session["last_activity"] = time.time()
    embed = discord.Embed(
        title=f"RNG  /  REVIEW YOUR {_app_label(session['app_type']).upper()}",
        description=(
            "Check your answers below.\n"
            "✅ **Submit** sends it to the Manager Team\n"
            "🔄 **Restart** lets you answer everything again\n"
            "✖️ **Cancel** withdraws it"
        ),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    for i, ((q_short, _full), a) in enumerate(zip(session["questions"], session["answers"]), start=1):
        a_text = discord.utils.escape_mentions(a)
        if len(a_text) > 250:
            a_text = a_text[:250].rstrip() + "…"
        embed.add_field(name=f"{i}. {q_short}", value=a_text or "-", inline=False)
    embed.set_footer(text="RNG  ·  ROLE MANAGEMENT")
    view = AppConfirmView(user.id)
    try:
        view.message = await user.send(embed=embed, view=view)
    except (discord.Forbidden, discord.HTTPException):
        _active_app_sessions.pop(user.id, None)
        return False
    session["review_view"] = view
    return True


class AppConfirmView(discord.ui.View):
    """DM buttons shown after the last question."""

    def __init__(self, user_id):
        super().__init__(timeout=APP_SESSION_TIMEOUT_SECONDS)
        self.user_id = user_id
        self.message = None

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("This isn’t your application.", ephemeral=True)
            return False
        return True

    def _session(self):
        sess = _active_app_sessions.get(self.user_id)
        return sess if sess and sess.get("stage") == "review" else None

    async def _lock(self, interaction):
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(view=self)
        self.stop()

    @discord.ui.button(label="Submit", emoji="✅", style=discord.ButtonStyle.success)
    async def submit_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = self._session()
        await self._lock(interaction)
        if session is None:
            return await interaction.followup.send("This application is no longer active.", ephemeral=True)
        await _finish_app_session(interaction.user, session)

    @discord.ui.button(label="Restart", emoji="🔄", style=discord.ButtonStyle.secondary)
    async def restart_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        session = self._session()
        await self._lock(interaction)
        if session is None:
            return await interaction.followup.send("This application is no longer active.", ephemeral=True)
        session["answers"] = []
        session["index"] = 0
        session["stage"] = "questions"
        session["last_activity"] = time.time()
        await _dm_app_question(interaction.user, session)

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.danger)
    async def cancel_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        _active_app_sessions.pop(self.user_id, None)
        await self._lock(interaction)
        await interaction.followup.send(embed=build_rng_embed(
            "Application cancelled. You can start again from the panel anytime.",
            title="RNG  /  APPLICATION",
            color=WARN_COLOR,
            footer="RNG  ·  ROLE MANAGEMENT",
        ))

    async def on_timeout(self):
        sess = _active_app_sessions.get(self.user_id)
        if sess is not None and sess.get("review_view") is self:
            _active_app_sessions.pop(self.user_id, None)
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass


async def _finish_app_session(user, session):
    """All questions answered - post to pending and confirm to the user."""
    _active_app_sessions.pop(user.id, None)
    guild = bot.get_guild(session["guild_id"])
    if guild is None:
        try:
            await user.send("Couldn’t find the server anymore. Tell staff your answers were lost.")
        except (discord.Forbidden, discord.HTTPException):
            pass
        return False

    answers = {}
    questions = session["questions"]
    for i, ans in enumerate(session["answers"]):
        label = questions[i][0] if i < len(questions) else f"Q{i + 1}"
        # Keep field names short for embeds
        short = label if len(label) <= 250 else label[:247] + "..."
        answers[f"{i + 1}. {short}"] = ans

    answers_json = json.dumps(answers, ensure_ascii=False)
    app_type = session["app_type"]
    cursor = db.execute(
        "INSERT INTO applications(guild_id, user_id, app_type, answers, status) VALUES(?,?,?,?, 'pending')",
        (guild.id, user.id, app_type, answers_json),
    )
    db.commit()
    app_id = cursor.lastrowid

    pending = await fetch_guild_text_channel(guild, APP_PENDING_CHANNEL_ID)
    if pending is None or not hasattr(pending, "send"):
        try:
            await user.send(
                "Your answers were saved but the pending channel is unavailable. "
                "Please contact staff with your application ID: "
                f"**#{app_id}**."
            )
        except (discord.Forbidden, discord.HTTPException):
            pass
        return False

    title = "STAFF APPLICATION" if app_type == "staff" else "TESTER APPLICATION"
    embed = discord.Embed(
        title=f"RNG  /  {title}",
        description=f"From <@{user.id}> (`{user.id}`)",
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    try:
        embed.set_thumbnail(url=user.display_avatar.url)
    except Exception:
        pass
    _trimmed = _add_answer_fields(embed, answers)
    _prev = db.execute(
        "SELECT status, COUNT(*) FROM applications WHERE guild_id=? AND user_id=? AND id<>? GROUP BY status",
        (guild.id, user.id, app_id),
    ).fetchall()
    _prev_txt = " · ".join(f"{n} {st}" for st, n in _prev) or "none"
    _m = guild.get_member(user.id)
    _joined = (
        f"<t:{int(_m.joined_at.timestamp())}:R>" if _m is not None and _m.joined_at else "unknown"
    )
    embed.add_field(
        name="Submission stats",
        value=(
            f"UserId: `{user.id}`\n"
            f"Username: `{user.name}`\n"
            f"User: <@{user.id}>\n"
            f"Joined guild: {_joined}\n"
            f"Account created: <t:{int(user.created_at.timestamp())}:R>\n"
            f"Previous applications: {_prev_txt}\n"
            f"Submitted: <t:{int(time.time())}:R>"
        ),
        inline=False,
    )
    embed.set_footer(text=f"{app_id}  ·  PENDING  ·  RNG  ·  ROLE MANAGEMENT")

    ping = f"<@&{MANAGER_TEAM_ROLE_ID}>"
    allowed = discord.AllowedMentions(roles=[discord.Object(id=MANAGER_TEAM_ROLE_ID)])
    try:
        msg = await pending.send(
            content=(
                f"{ping} - new **{app_type}** application from <@{user.id}>. "
                f"Review with the buttons below."
            ),
            embed=embed,
            view=ApplicationReviewView(),
            allowed_mentions=allowed,
            **({"file": _app_answers_file(app_id, answers)} if _trimmed else {}),
        )
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Failed to post application #%s to pending", app_id)
        try:
            await user.send(
                f"Couldn’t post your application to the review channel. "
                f"Tell staff - application ID **#{app_id}**."
            )
        except (discord.Forbidden, discord.HTTPException):
            pass
        return False

    db.execute("UPDATE applications SET message_id=? WHERE id=?", (msg.id, app_id))
    db.commit()
    asyncio.create_task(_refresh_app_panel(guild, app_type))

    try:
        await user.send(embed=build_rng_embed(
            f"Your application **#{app_id}** has been submitted.\n"
            f"Queue position: **{_app_queue_position(guild.id, app_type, app_id)}**\n"
            "You’ll get a DM here when it’s accepted or denied - sit tight.",
            title="RNG  /  APPLICATION SUBMITTED",
            color=SUCCESS_COLOR,
            footer="RNG  ·  ROLE MANAGEMENT",
        ))
    except (discord.Forbidden, discord.HTTPException):
        pass
    return True


def _app_start_dm_embed(app_type: str):
    total = len(_app_questions(app_type))
    embed = discord.Embed(
        title="RNG  /  STAFF APPLICATION" if app_type == "staff" else "RNG  /  TESTER APPLICATION",
        description=(
            f"Your application has started.\n\n"
            f"You'll answer **{total}** questions in this DM - take your time and write in full sentences. "
            f"Honest, detailed answers get accepted far more often than quick ones.\n\n"
            f"• Each answer can be up to {APP_MAX_ANSWER_LENGTH} characters\n"
            f"• You'll review everything before it's submitted\n"
            f"• Type `cancel` at any time to withdraw"
        ),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  ROLE MANAGEMENT")
    return embed


async def _show_my_app_status(interaction: discord.Interaction, app_type: str):
    """Ephemeral card: the applicant's recent applications of this type."""
    if interaction.guild is None:
        return await interaction.response.send_message("Server only.", ephemeral=True)
    rows = db.execute(
        "SELECT id, status, created_at FROM applications WHERE guild_id=? AND user_id=? AND app_type=? "
        "ORDER BY id DESC LIMIT 5",
        (interaction.guild.id, interaction.user.id, app_type),
    ).fetchall()
    icons = {"pending": "🟡", "accepted": "🟢", "denied": "🔴"}
    lines = []
    for app_id, status, created in rows:
        ts = _app_db_time(created)
        when = f"<t:{ts}:R>" if ts else "-"
        lines.append(f"{icons.get(status, '⚪')} **#{app_id}** · {status.title()} · submitted {when}")
    if not lines:
        lines = [f"You haven’t submitted a {_app_label(app_type).lower()} yet. Press **Apply** to start one."]
    cooldown = _app_cooldown_until(interaction.guild.id, interaction.user.id, app_type)
    if cooldown:
        lines.append(f"\n⏳ You can reapply <t:{cooldown}:R>.")
    if not _app_is_open(interaction.guild.id, app_type):
        lines.append("\n🔴 Applications are currently **closed**.")
    await interaction.response.send_message(
        embed=build_rng_embed(
            "\n".join(lines),
            title=f"RNG  /  YOUR {_app_label(app_type).upper()}S",
            color=GALAXY_ACCENT,
            footer="RNG  ·  ROLE MANAGEMENT",
        ),
        ephemeral=True,
    )


async def _open_application_modal(interaction: discord.Interaction, app_type: str):
    """Start a DM questionnaire after the Apply button is pressed."""
    if app_type not in ("staff", "tester"):
        return await interaction.response.send_message("This panel is broken. Tell staff.", ephemeral=True)
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message(
            "Applications have to be started from inside the server.", ephemeral=True
        )

    if not _app_is_open(interaction.guild.id, app_type):
        return await interaction.response.send_message(
            embed=build_rng_embed(
                "Applications for this role are **closed** right now. Check back later.",
                title="RNG  /  APPLICATIONS CLOSED",
                color=ERROR_COLOR,
                footer="RNG  ·  ROLE MANAGEMENT",
            ),
            ephemeral=True,
        )
    cooldown = _app_cooldown_until(interaction.guild.id, interaction.user.id, app_type)
    if cooldown:
        return await interaction.response.send_message(
            embed=build_rng_embed(
                f"Your last application was denied. You can reapply <t:{cooldown}:R> (<t:{cooldown}:f>).",
                title="RNG  /  APPLICATION COOLDOWN",
                color=WARN_COLOR,
                footer="RNG  ·  ROLE MANAGEMENT",
            ),
            ephemeral=True,
        )

    existing = db.execute(
        "SELECT id FROM applications WHERE guild_id=? AND user_id=? AND app_type=? AND status='pending'",
        (interaction.guild.id, interaction.user.id, app_type),
    ).fetchone()
    if existing:
        return await interaction.response.send_message(
            "You already have a pending application of this type. Wait for a decision.",
            ephemeral=True,
        )

    role_id = ROLE_IDS["trial_moderator"] if app_type == "staff" else TESTER_ROLE_ID
    if any(r.id == role_id for r in interaction.user.roles):
        label = "Trial Moderator" if app_type == "staff" else "Tester"
        return await interaction.response.send_message(
            f"You already have the **{label}** role.",
            ephemeral=True,
        )

    _old = _active_app_sessions.get(interaction.user.id)
    if _old is not None and time.time() - _old.get("last_activity", 0) > APP_SESSION_TIMEOUT_SECONDS:
        _active_app_sessions.pop(interaction.user.id, None)  # abandoned - let them start fresh
        _old = None
    if _old is not None:
        return await interaction.response.send_message(
            "You already have an application in progress in your DMs. "
            "Finish it or type `cancel` there first.",
            ephemeral=True,
        )

    # Open / verify DM before claiming the session
    try:
        dm_message = await interaction.user.send(embed=_app_start_dm_embed(app_type))
    except (discord.Forbidden, discord.HTTPException):
        return await interaction.response.send_message(
            "I can’t DM you. Open your DMs (Privacy Settings → allow server members / messages from bots) and try again.",
            ephemeral=True,
        )

    session = {
        "guild_id": interaction.guild.id,
        "app_type": app_type,
        "questions": list(_app_questions(app_type)),
        "answers": [],
        "index": 0,
        "stage": "questions",
        "last_activity": time.time(),
    }
    _active_app_sessions[interaction.user.id] = session
    started_embed = discord.Embed(
        title="RNG  /  APPLICATION STARTED",
        description="Application has been started in your direct messages!",
        color=APP_STARTED_GREEN,
    )
    jump_view = discord.ui.View()
    jump_view.add_item(discord.ui.Button(
        label="Jump to application",
        emoji="↗️",
        style=discord.ButtonStyle.link,
        url=f"https://discord.com/channels/@me/{dm_message.channel.id}",
    ))
    await interaction.response.send_message(embed=started_embed, view=jump_view, ephemeral=True)
    ok = await _dm_app_question(interaction.user, session)
    if not ok:
        await interaction.followup.send(
            "Couldn’t send the first question. Check your DMs and try again.",
            ephemeral=True,
        )


class StaffAppPanelView(discord.ui.View):
    def __init__(self, closed=False):
        super().__init__(timeout=None)
        self.apply_button.disabled = closed

    @discord.ui.button(
        label="Apply", emoji="📝", style=discord.ButtonStyle.primary,
        custom_id="galaxy_app:apply:staff",
    )
    async def apply_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _open_application_modal(interaction, "staff")

    @discord.ui.button(
        label="My status", emoji="📋", style=discord.ButtonStyle.secondary,
        custom_id="galaxy_app:status:staff",
    )
    async def status_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _show_my_app_status(interaction, "staff")


# NOTE: the button ids below keep their old "helper" suffix on purpose so panels that were
# already posted keep working. Re-post with /apppanel whenever you like.
class TesterAppPanelView(discord.ui.View):
    def __init__(self, closed=False):
        super().__init__(timeout=None)
        self.apply_button.disabled = closed

    @discord.ui.button(
        label="Apply", emoji="📝", style=discord.ButtonStyle.primary,
        custom_id="galaxy_app:apply:helper",
    )
    async def apply_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _open_application_modal(interaction, "tester")

    @discord.ui.button(
        label="My status", emoji="📋", style=discord.ButtonStyle.secondary,
        custom_id="galaxy_app:status:helper",
    )
    async def status_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _show_my_app_status(interaction, "tester")


async def _repost_app_decision(guild, *, app_id, app_type, user_id, answers_json, status, reviewer, roles_note):
    """Send a copy of the application to the accepted or denied channel."""
    channel_id = APP_ACCEPTED_CHANNEL_ID if status == "accepted" else APP_DENIED_CHANNEL_ID
    channel = await fetch_guild_text_channel(guild, channel_id)
    if channel is None or not hasattr(channel, "send"):
        return
    try:
        answers = json.loads(answers_json) if answers_json else {}
    except (TypeError, json.JSONDecodeError):
        answers = {"Raw": str(answers_json)[:1000]}
    title = "STAFF APPLICATION" if app_type == "staff" else "TESTER APPLICATION"
    color = SUCCESS_COLOR if status == "accepted" else ERROR_COLOR
    embed = discord.Embed(
        title=f"RNG  /  {title} · {status.upper()}",
        description=f"Applicant: <@{user_id}> (`{user_id}`)",
        color=color,
        timestamp=discord.utils.utcnow(),
    )
    trimmed = _add_answer_fields(embed, dict(list(answers.items())[:15]))
    embed.add_field(
        name="Decision",
        value=f"**{status.title()}** by {reviewer.mention}\n{roles_note}",
        inline=False,
    )
    embed.set_footer(text=f"#{app_id}  ·  RNG  ·  ROLE MANAGEMENT")
    try:
        await channel.send(
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
            **({"file": _app_answers_file(app_id, answers)} if trimmed else {}),
        )
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not post %s application #%s", status, app_id)


class AppTicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Close ticket", emoji="🔒", style=discord.ButtonStyle.danger,
                       custom_id="galaxy_app:ticket_close")
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message("Server only.", ephemeral=True)
        if not _app_can_review(interaction.user):
            return await interaction.response.send_message(
                "Only the **Manager Team** can close this ticket.", ephemeral=True
            )
        await interaction.response.send_message(
            f"🔒 Ticket closed by {interaction.user.mention}. Deleting in 5 seconds…",
            allowed_mentions=discord.AllowedMentions.none(),
        )
        channel = interaction.channel
        asyncio.create_task(send_mod_log(
            interaction.guild,
            f"🔒 **Application ticket closed**\n"
            f"Channel: #{getattr(channel, 'name', '?')}\n"
            f"Closed by: {interaction.user} (`{interaction.user.id}`)",
        ))
        await asyncio.sleep(5)
        try:
            await channel.delete(reason=f"Application ticket closed by {interaction.user}")
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not delete application ticket channel")


class AppReasonModal(discord.ui.Modal):
    reason = discord.ui.TextInput(
        label="Reason",
        style=discord.TextStyle.paragraph,
        max_length=500,
        required=True,
    )

    def __init__(self, decision: str, message: discord.Message):
        super().__init__(title=f"{decision.title()} with reason")
        self.decision = decision
        self.message = message

    async def on_submit(self, interaction: discord.Interaction):
        view = ApplicationReviewView()
        data = await view._load(interaction, self.message)
        if data is None:
            return
        await interaction.response.defer(ephemeral=True)
        if self.decision == "accept":
            await view._do_accept(interaction, self.message, data, str(self.reason.value))
        else:
            await view._do_deny(interaction, self.message, data, str(self.reason.value))


class ApplicationReviewView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _load(self, interaction: discord.Interaction, message=None):
        message = message or interaction.message
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Server only.", ephemeral=True)
            return None
        if not _app_can_review(interaction.user):
            await interaction.response.send_message(
                "Only the **Manager Team** can review applications.",
                ephemeral=True,
            )
            return None
        row = db.execute(
            "SELECT id, user_id, app_type, status, answers FROM applications "
            "WHERE guild_id=? AND message_id=?",
            (interaction.guild.id, message.id),
        ).fetchone()
        if row is None:
            await interaction.response.send_message("Application record not found.", ephemeral=True)
            return None
        app_id, user_id, app_type, status, answers = row
        return {
            "id": int(app_id),
            "user_id": int(user_id),
            "app_type": app_type,
            "status": status,
            "answers": answers or "{}",
        }

    async def _load_pending(self, interaction, message=None):
        data = await self._load(interaction, message)
        if data is None:
            return None
        if data["status"] != "pending":
            await interaction.response.send_message(
                f"This application was already **{data['status']}**.",
                ephemeral=True,
            )
            return None
        return data

    @staticmethod
    async def _delete_pending_message(message):
        try:
            await message.delete()
        except discord.NotFound:
            pass
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not delete pending application message")

    async def _do_accept(self, interaction, message, data, reason=None):
        guild = interaction.guild
        member = guild.get_member(data["user_id"])
        if member is None:
            try:
                member = await guild.fetch_member(data["user_id"])
            except (discord.NotFound, discord.HTTPException):
                member = None

        roles_to_add = []
        if data["app_type"] == "staff":
            role = guild.get_role(ROLE_IDS["trial_moderator"])
            staff_team = guild.get_role(STAFF_TEAM_ROLE_ID)
            if role:
                roles_to_add.append(role)
            if staff_team:
                roles_to_add.append(staff_team)
            role_label = "Trial Moderator + Staff Team"
        else:
            tester = guild.get_role(TESTER_ROLE_ID)
            staff_team = guild.get_role(STAFF_TEAM_ROLE_ID)
            if tester:
                roles_to_add.append(tester)
            if staff_team:
                roles_to_add.append(staff_team)
            role_label = "Tester + Staff Team"

        role_ok = False
        role_error = None
        if member is None:
            role_error = "Member left the server - roles not assigned."
        elif not roles_to_add:
            role_error = "Target role(s) missing from the server."
        else:
            try:
                await member.add_roles(
                    *roles_to_add,
                    reason=f"{data['app_type']} application accepted by {interaction.user}",
                )
                role_ok = True
            except discord.Forbidden:
                role_error = "Missing permission / role hierarchy to assign the role(s)."
            except discord.HTTPException:
                role_error = "Discord rejected the role assignment."

        db.execute(
            "UPDATE applications SET status='accepted', reviewer_id=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
            (interaction.user.id, data["id"]),
        )
        db.commit()

        roles_note = (
            f"Roles: **{role_label}** · assigned."
            if role_ok
            else f"Roles: **{role_label}** · not assigned - {role_error}"
        )
        if reason:
            roles_note += f"\nReason: {reason}"

        # Repost to accepted channel FIRST, then remove it from pending
        await _repost_app_decision(
            guild,
            app_id=data["id"],
            app_type=data["app_type"],
            user_id=data["user_id"],
            answers_json=data["answers"],
            status="accepted",
            reviewer=interaction.user,
            roles_note=roles_note,
        )
        await self._delete_pending_message(message)
        asyncio.create_task(_refresh_app_panel(guild, data["app_type"]))

        if member is not None:
            try:
                note = (
                    f"Your **{data['app_type']}** application was **accepted**.\n"
                    f"You received: **{role_label}**."
                    if role_ok
                    else (
                        f"Your **{data['app_type']}** application was **accepted**.\n"
                        f"Staff still need to hand you **{role_label}** manually."
                    )
                )
                if reason:
                    note += f"\n\n**Reason:** {reason}"
                note += (
                    "\n\n**Go to these channels:**\n"
                    f"• <#{STAFF_GUIDELINES_APP_CHANNEL_ID}> - staff guidelines\n"
                    f"• <#{STAFF_COMMANDS_CHANNEL_ID}> - staff commands\n"
                    f"• <#{STAFF_ALERTS_CHANNEL_ID}> - staff alerts"
                )
                channel_view = discord.ui.View()
                for _label, _cid in (
                    ("Staff Guidelines", STAFF_GUIDELINES_APP_CHANNEL_ID),
                    ("Staff Commands", STAFF_COMMANDS_CHANNEL_ID),
                    ("Staff Alerts", STAFF_ALERTS_CHANNEL_ID),
                ):
                    channel_view.add_item(discord.ui.Button(
                        label=_label,
                        style=discord.ButtonStyle.link,
                        url=f"https://discord.com/channels/{guild.id}/{_cid}",
                    ))
                await member.send(embed=build_rng_embed(
                    note,
                    title="RNG  /  APPLICATION ACCEPTED",
                    color=SUCCESS_COLOR,
                    footer="RNG  ·  ROLE MANAGEMENT",
                ), view=channel_view)
            except (discord.Forbidden, discord.HTTPException):
                pass

        await interaction.followup.send(
            f"Accepted **#{data['id']}**."
            + (" Roles assigned." if role_ok else f" Role issue: {role_error}"),
            ephemeral=True,
        )
        asyncio.create_task(send_mod_log(
            guild,
            f"✅ **Application accepted**\n"
            f"Type: {data['app_type']}\n"
            f"Applicant: <@{data['user_id']}> (`{data['user_id']}`)\n"
            f"Reviewer: {interaction.user} (`{interaction.user.id}`)\n"
            f"{roles_note}",
        ))

    async def _do_deny(self, interaction, message, data, reason=None):
        guild = interaction.guild

        db.execute(
            "UPDATE applications SET status='denied', reviewer_id=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
            (interaction.user.id, data["id"]),
        )
        db.commit()

        note = "No roles assigned."
        if reason:
            note += f"\nReason: {reason}"

        await _repost_app_decision(
            guild,
            app_id=data["id"],
            app_type=data["app_type"],
            user_id=data["user_id"],
            answers_json=data["answers"],
            status="denied",
            reviewer=interaction.user,
            roles_note=note,
        )
        await self._delete_pending_message(message)
        asyncio.create_task(_refresh_app_panel(guild, data["app_type"]))

        member = guild.get_member(data["user_id"])
        if member is not None:
            try:
                text = (
                    f"Your **{data['app_type']}** application was **denied**.\n"
                    f"You can apply again <t:{int(time.time()) + APP_DENY_COOLDOWN_DAYS * 86400}:R>."
                )
                if reason:
                    text += f"\n\n**Reason:** {reason}"
                await member.send(embed=build_rng_embed(
                    text,
                    title="RNG  /  APPLICATION DENIED",
                    color=ERROR_COLOR,
                    footer="RNG  ·  ROLE MANAGEMENT",
                ))
            except (discord.Forbidden, discord.HTTPException):
                pass

        await interaction.followup.send(f"Denied **#{data['id']}**.", ephemeral=True)
        asyncio.create_task(send_mod_log(
            guild,
            f"✖️ **Application denied**\n"
            f"Type: {data['app_type']}\n"
            f"Applicant: <@{data['user_id']}> (`{data['user_id']}`)\n"
            f"Reviewer: {interaction.user} (`{interaction.user.id}`)"
            + (f"\nReason: {reason}" if reason else ""),
        ))

    # ---- row 0: decisions -------------------------------------------------
    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success,
                       custom_id="galaxy_app:accept", row=0)
    async def accept_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = await self._load_pending(interaction)
        if data is None:
            return
        await interaction.response.defer(ephemeral=True)
        await self._do_accept(interaction, interaction.message, data)

    @discord.ui.button(label="Deny", style=discord.ButtonStyle.danger,
                       custom_id="galaxy_app:deny", row=0)
    async def deny_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = await self._load_pending(interaction)
        if data is None:
            return
        await interaction.response.defer(ephemeral=True)
        await self._do_deny(interaction, interaction.message, data)

    @discord.ui.button(label="Accept with reason", style=discord.ButtonStyle.success,
                       custom_id="galaxy_app:accept_reason", row=0)
    async def accept_reason_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = await self._load_pending(interaction)
        if data is None:
            return
        await interaction.response.send_modal(AppReasonModal("accept", interaction.message))

    @discord.ui.button(label="Deny with reason", style=discord.ButtonStyle.danger,
                       custom_id="galaxy_app:deny_reason", row=0)
    async def deny_reason_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = await self._load_pending(interaction)
        if data is None:
            return
        await interaction.response.send_modal(AppReasonModal("deny", interaction.message))

    # ---- row 1: tools -----------------------------------------------------
    @discord.ui.button(label="History", style=discord.ButtonStyle.primary,
                       custom_id="galaxy_app:history", row=1)
    async def history_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = await self._load(interaction)
        if data is None:
            return
        rows = db.execute(
            "SELECT id, app_type, status, created_at FROM applications "
            "WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 15",
            (interaction.guild.id, data["user_id"]),
        ).fetchall()
        lines = [
            f"**#{r[0]}** · {r[1]} · **{r[2]}** · {r[3]}" for r in rows
        ] or ["No applications."]
        embed = build_rng_embed(
            "\n".join(lines),
            title=f"RNG  /  APPLICATION HISTORY  ·  {data['user_id']}",
            color=GALAXY_ACCENT,
            footer="RNG  ·  ROLE MANAGEMENT",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Open ticket with user", emoji="🎫",
                       style=discord.ButtonStyle.secondary,
                       custom_id="galaxy_app:ticket", row=1)
    async def ticket_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = await self._load(interaction)
        if data is None:
            return
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        category = guild.get_channel(APP_TICKET_CATEGORY_ID)
        if category is None:
            try:
                category = await guild.fetch_channel(APP_TICKET_CATEGORY_ID)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                category = None
        if not isinstance(category, discord.CategoryChannel):
            return await interaction.followup.send(
                "Ticket category is missing or I can't see it.", ephemeral=True
            )

        applicant = guild.get_member(data["user_id"])
        if applicant is None:
            try:
                applicant = await guild.fetch_member(data["user_id"])
            except (discord.NotFound, discord.HTTPException):
                applicant = None
        if applicant is None:
            return await interaction.followup.send(
                "That user isn't in the server anymore.", ephemeral=True
            )

        # one ticket per application - reuse if it already exists
        marker = f"app-ticket:{data['id']}"
        for ch in category.text_channels:
            if ch.topic and marker in ch.topic:
                try:
                    await ch.set_permissions(
                        interaction.user, view_channel=True, send_messages=True,
                        read_message_history=True,
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass
                return await interaction.followup.send(
                    f"A ticket for this application already exists: {ch.mention}",
                    ephemeral=True,
                )

        allow = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True,
            attach_files=True, embed_links=True,
        )
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, manage_channels=True,
                manage_permissions=True, read_message_history=True, embed_links=True,
            ),
            interaction.user: allow,
            applicant: allow,
        }
        name = re.sub(r"[^a-z0-9-]", "", f"app-{applicant.name}".lower().replace(" ", "-"))[:90] or f"app-{data['id']}"
        try:
            channel = await guild.create_text_channel(
                name=name,
                category=category,
                overwrites=overwrites,
                topic=f"{marker} · applicant {applicant.id} · opened by {interaction.user.id}",
                reason=f"Application ticket opened by {interaction.user}",
            )
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not create application ticket")
            return await interaction.followup.send(
                "I couldn't create the ticket channel (check my Manage Channels permission in that category).",
                ephemeral=True,
            )

        try:
            await channel.send(
                content=f"{interaction.user.mention} {applicant.mention}",
                embed=build_rng_embed(
                    f"{interaction.user.mention} opened this ticket with {applicant.mention} "
                    f"about their **{data['app_type']}** application (#{data['id']}).",
                    title="RNG  /  APPLICATION TICKET",
                    color=GALAXY_ACCENT,
                    footer="RNG  ·  ROLE MANAGEMENT",
                ),
                view=AppTicketCloseView(),
                allowed_mentions=discord.AllowedMentions(users=[interaction.user, applicant]),
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

        await interaction.followup.send(f"Ticket opened: {channel.mention}", ephemeral=True)


@bot.tree.command(
    name="apppanel",
    description="Post the staff or tester application panel into the applications channel.",
)
@discord.app_commands.guild_only()
@discord.app_commands.describe(app_type="Which application panel to post")
@discord.app_commands.choices(app_type=[
    discord.app_commands.Choice(name="Staff applications", value="staff"),
    discord.app_commands.Choice(name="Tester applications", value="tester"),
])
async def apppanel_slash(interaction: discord.Interaction, app_type: discord.app_commands.Choice[str]):
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message(
            "Server only.", ephemeral=True
        )
    if not _app_can_post_panel(interaction.user):
        return await interaction.response.send_message(
            "Only senior staff can post application panels.",
            ephemeral=True,
        )

    kind = app_type.value
    channel = await fetch_guild_text_channel(interaction.guild, APP_PANEL_CHANNEL_ID)
    if channel is None or not hasattr(channel, "send"):
        return await interaction.response.send_message(
            "Applications panel channel is missing or inaccessible.", ephemeral=True
        )
    me_perms = channel.permissions_for(interaction.guild.me)
    if not (me_perms.view_channel and me_perms.send_messages and me_perms.embed_links):
        return await interaction.response.send_message(
            "I need View Channel, Send Messages, and Embed Links in the panel channel.",
            ephemeral=True,
        )

    embed, view = build_app_panel(kind, interaction.guild)

    try:
        panel_msg = await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
        _app_set_panel(interaction.guild.id, kind, channel.id, panel_msg.id)
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Failed to post %s application panel", kind)
        return await interaction.response.send_message(
            "Discord blocked posting the panel.", ephemeral=True
        )

    await interaction.response.send_message(
        f"**{kind.title()}** panel posted in <#{APP_PANEL_CHANNEL_ID}>.",
        ephemeral=True,
    )
    asyncio.create_task(send_mod_log(
        interaction.guild,
        f"📋 **Application panel posted**\n"
        f"Type: {kind}\n"
        f"By: {interaction.user} (`{interaction.user.id}`)\n"
        f"Channel: <#{APP_PANEL_CHANNEL_ID}>",
    ))


@bot.tree.command(
    name="appstatus",
    description="Open or close staff or tester applications (updates the panel).",
)
@discord.app_commands.guild_only()
@discord.app_commands.describe(app_type="Which applications", state="Open or closed")
@discord.app_commands.choices(
    app_type=[
        discord.app_commands.Choice(name="Staff applications", value="staff"),
        discord.app_commands.Choice(name="Tester applications", value="tester"),
    ],
    state=[
        discord.app_commands.Choice(name="Open", value="open"),
        discord.app_commands.Choice(name="Closed", value="closed"),
    ],
)
async def appstatus_slash(
    interaction: discord.Interaction,
    app_type: discord.app_commands.Choice[str],
    state: discord.app_commands.Choice[str],
):
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message("Server only.", ephemeral=True)
    if not _app_can_post_panel(interaction.user):
        return await interaction.response.send_message(
            "Only senior staff can open or close applications.", ephemeral=True
        )
    kind, is_open = app_type.value, state.value == "open"
    _app_set_open(interaction.guild.id, kind, is_open)
    await interaction.response.send_message(
        f"**{kind.title()}** applications are now **{'open' if is_open else 'closed'}**.",
        ephemeral=True,
    )
    asyncio.create_task(_refresh_app_panel(interaction.guild, kind))
    asyncio.create_task(send_mod_log(
        interaction.guild,
        f"📋 **Applications {'opened' if is_open else 'closed'}**\n"
        f"Type: {kind}\n"
        f"By: {interaction.user} (`{interaction.user.id}`)",
    ))


@bot.listen("on_message")
async def _application_dm_listener(message):
    """Collect answers for in-progress DM applications."""
    if message.guild is not None or message.author.bot:
        return
    session = _active_app_sessions.get(message.author.id)
    if session is None:
        return

    content = (message.content or "").strip()
    if not content:
        return
    if time.time() - session.get("last_activity", time.time()) > APP_SESSION_TIMEOUT_SECONDS:
        _active_app_sessions.pop(message.author.id, None)
        try:
            await message.channel.send(embed=build_rng_embed(
                "Your application timed out from inactivity. Start again from the panel anytime.",
                title="RNG  /  APPLICATION EXPIRED",
                color=WARN_COLOR,
                footer="RNG  ·  ROLE MANAGEMENT",
            ))
        except (discord.Forbidden, discord.HTTPException):
            pass
        return
    if content.lower() in {"cancel", "stop", "quit", "exit"}:
        _active_app_sessions.pop(message.author.id, None)
        try:
            await message.channel.send(embed=build_rng_embed(
                "Application cancelled. You can start again from the panel anytime.",
                title="RNG  /  APPLICATION",
                color=WARN_COLOR,
                footer="RNG  ·  ROLE MANAGEMENT",
            ))
        except (discord.Forbidden, discord.HTTPException):
            pass
        return

    if session.get("stage") == "review":
        try:
            await message.channel.send(
                "Use the buttons on your review message to **Submit**, **Restart**, or **Cancel**.",
                delete_after=8,
            )
        except (discord.Forbidden, discord.HTTPException):
            pass
        return

    session["last_activity"] = time.time()
    if len(content) > APP_MAX_ANSWER_LENGTH:
        content = content[:APP_MAX_ANSWER_LENGTH]
        try:
            await message.channel.send(
                f"Your answer was trimmed to {APP_MAX_ANSWER_LENGTH} characters.", delete_after=6
            )
        except (discord.Forbidden, discord.HTTPException):
            pass
    session["answers"].append(content)
    session["index"] += 1
    await _dm_app_question(message.author, session)


async def _applications_on_ready():
    if getattr(bot, "_app_views_added", False):
        return
    bot.add_view(StaffAppPanelView())
    bot.add_view(TesterAppPanelView())
    bot.add_view(ApplicationReviewView())
    bot.add_view(AppTicketCloseView())
    bot.add_view(PartnershipPanelView())
    bot.add_view(PartnershipTicketView())
    bot._app_views_added = True
    logger.info("Application + partnership panel views registered (persistent).")


bot.add_listener(_applications_on_ready, "on_ready")


# #############################################################################
#  EXTRA MODERATION COMMANDS
# #############################################################################
MANAGER_ALERT_PING = discord.AllowedMentions(
    everyone=False, users=False, roles=[discord.Object(id=1579318828700139520)]  # manager team
)

db.execute("CREATE TABLE IF NOT EXISTS custom_blocked_words (word TEXT PRIMARY KEY)")
db.execute("""CREATE TABLE IF NOT EXISTS lockdown_channels (
    guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL, previous INTEGER,
    PRIMARY KEY (guild_id, channel_id)
)""")
db.commit()
for (_word,) in db.execute("SELECT word FROM custom_blocked_words").fetchall():
    if _word not in BLACKLISTED_WORDS:
        BLACKLISTED_WORDS.append(_word)


async def _purge_matching(ctx, amount, check, label):
    if not 1 <= amount <= 10000:
        return await ctx.send("Please choose an amount between **1 and 10,000** messages.")

    def wanted(m):
        if m.id == ctx.message.id or m.pinned or not check(m):
            return False
        cleared_message_ids.add(m.id)
        return True

    try:
        # purge() already batches internally, but keep a high limit for big cleans
        deleted = await ctx.channel.purge(limit=amount, check=wanted, bulk=True)
    except discord.HTTPException:
        return await ctx.send("I couldn't delete messages. Check my Manage Messages permission.")
    await ctx.send(f"Deleted **{len(deleted)}** {label} from the last {amount} messages.", delete_after=8)


@bot.command(name="purgebots")
@commands.guild_only()
@require_admin_actions()
async def purge_bots(ctx, amount: int = 50):
    await _purge_matching(ctx, amount, lambda m: m.author.bot, "bot messages")


@bot.command(name="purgelinks")
@commands.guild_only()
@require_admin_actions()
async def purge_links(ctx, amount: int = 50):
    await _purge_matching(ctx, amount, lambda m: re.search(r"https?://|discord\.gg/", m.content, re.I), "link messages")


@bot.command(name="purgefiles")
@commands.guild_only()
@require_admin_actions()
async def purge_files(ctx, amount: int = 50):
    await _purge_matching(ctx, amount, lambda m: bool(m.attachments), "file messages")


@bot.command(name="purgecontains")
@commands.guild_only()
@require_admin_actions()
async def purge_contains(ctx, *, text: str):
    await _purge_matching(ctx, 100, lambda m: text.casefold() in m.content.casefold(), "matching messages")


async def _pin_replied(ctx, pin):
    ref = ctx.message.reference
    if not ref or not ref.message_id:
        return await ctx.send("Reply to the message you want to pin or unpin.")
    try:
        message = await ctx.channel.fetch_message(ref.message_id)
        if pin:
            await message.pin(reason=f"By {ctx.author}")
        else:
            await message.unpin(reason=f"By {ctx.author}")
    except discord.HTTPException:
        return await ctx.send("I couldn't do that. Check my pin permission.")
    await ctx.send("Message pinned." if pin else "Message unpinned.")


@bot.command(name="pin")
@commands.guild_only()
@require_perm1()
async def pin_cmd(ctx):
    await _pin_replied(ctx, True)


@bot.command(name="unpin")
@commands.guild_only()
@require_perm1()
async def unpin_cmd(ctx):
    await _pin_replied(ctx, False)


@bot.command(name="lockdown")
@commands.guild_only()
@require_founder_or_coowner()
async def lockdown_cmd(ctx):
    """Lock every public text channel. +unlockdown restores them."""
    everyone = ctx.guild.default_role
    count = failed = 0
    for channel in ctx.guild.text_channels:
        overwrite = channel.overwrites_for(everyone)
        # Leave hidden and already-locked channels alone.
        if overwrite.view_channel is False or overwrite.send_messages is False:
            continue
        previous = None if overwrite.send_messages is None else 1
        overwrite.send_messages = False
        try:
            await channel.set_permissions(everyone, overwrite=overwrite, reason=f"Lockdown by {ctx.author}")
        except discord.HTTPException:
            failed += 1
            continue
        db.execute("INSERT OR REPLACE INTO lockdown_channels VALUES(?,?,?)", (ctx.guild.id, channel.id, previous))
        db.commit()
        count += 1
    await ctx.send(f"Lockdown on: **{count}** channels locked, {failed} failed. Use `{PREFIX}unlockdown` to undo.")


@bot.command(name="unlockdown")
@commands.guild_only()
@require_founder_or_coowner()
async def unlockdown_cmd(ctx):
    everyone = ctx.guild.default_role
    count = failed = 0
    rows = db.execute(
        "SELECT channel_id, previous FROM lockdown_channels WHERE guild_id=?", (ctx.guild.id,)
    ).fetchall()
    for channel_id, previous in rows:
        channel = ctx.guild.get_channel(channel_id)
        if channel is not None:
            overwrite = channel.overwrites_for(everyone)
            overwrite.send_messages = None if previous is None else bool(previous)
            try:
                await channel.set_permissions(everyone, overwrite=overwrite, reason=f"Unlockdown by {ctx.author}")
                count += 1
            except discord.HTTPException:
                failed += 1
                continue
        db.execute("DELETE FROM lockdown_channels WHERE guild_id=? AND channel_id=?", (ctx.guild.id, channel_id))
        db.commit()
    await ctx.send(f"Lockdown off: **{count}** channels restored, {failed} failed.")


@bot.command(name="addword")
@commands.guild_only()
@require_staff_strike_access()
async def add_word(ctx, *, word: str):
    word = word.strip().strip("|").lower()
    if not word or len(word) > 60:
        return await ctx.send("Give a word or phrase of up to 60 characters.")
    if word in BLACKLISTED_WORDS:
        return await ctx.send("That is already blocked.")
    db.execute("INSERT OR IGNORE INTO custom_blocked_words VALUES(?)", (word,))
    db.commit()
    BLACKLISTED_WORDS.append(word)
    await ctx.send("Added to the blocked words.")


@bot.command(name="removeword")
@commands.guild_only()
@require_staff_strike_access()
async def remove_word(ctx, *, word: str):
    word = word.strip().strip("|").lower()
    if not db.execute("DELETE FROM custom_blocked_words WHERE word=?", (word,)).rowcount:
        return await ctx.send(f"Only words added with `{PREFIX}addword` can be removed this way.")
    db.commit()
    if word in BLACKLISTED_WORDS:
        BLACKLISTED_WORDS.remove(word)
    await ctx.send("Removed from the blocked words.")


@bot.command(name="report")
@commands.guild_only()
@commands.cooldown(1, 120, commands.BucketType.user)
async def report_cmd(ctx, member: FlexibleMember, *, reason: str):
    """Anyone can report a member to the Manager Team. +report @user reason"""
    safe = discord.utils.escape_mentions(reason)[:1000]
    embed = discord.Embed(
        title="RNG  /  REPORT",
        description=(
            f"{ctx.author.mention} reported {member.mention} in {ctx.channel.mention}.\n"
            f"**Reason:** {safe}\n[Jump to report]({ctx.message.jump_url})"
        ),
        color=WARN_COLOR,
    )
    await ctx.send(content=f"<@&{MANAGER_TEAM_ROLE_ID}>" if MANAGER_TEAM_ROLE_ID else None, embed=embed, allowed_mentions=MANAGER_ALERT_PING)


@bot.command(name="newmembers")
@commands.guild_only()
@require_perm1()
async def new_members(ctx):
    members = sorted((m for m in ctx.guild.members if m.joined_at), key=lambda m: m.joined_at, reverse=True)[:10]
    lines = [f"{m.mention} joined <t:{int(m.joined_at.timestamp())}:R>" for m in members]
    await ctx.send("\n".join(lines) or "No members found.")


@bot.command(name="vcmoveall")
@commands.guild_only()
@require_admin_actions()
async def vc_move_all(ctx, source: discord.VoiceChannel, destination: discord.VoiceChannel):
    moved = 0
    for member in list(source.members):
        try:
            await member.move_to(destination, reason=f"By {ctx.author}")
            moved += 1
        except discord.HTTPException:
            pass
    await ctx.send(f"Moved **{moved}** members to {destination.mention}.")


@bot.command(name="resetnick")
@commands.guild_only()
@require_perm1()
async def reset_nick(ctx, member: FlexibleMember):
    if not can_moderate_target(ctx, member):
        return await ctx.send("You can't change that member's nickname.")
    try:
        await member.edit(nick=None, reason=f"By {ctx.author}")
    except discord.HTTPException:
        return await ctx.send("I couldn't reset that nickname. Check my role position.")
    await ctx.send(f"Reset the nickname for {member.mention}.")


async def _edit_thread(ctx, **changes):
    if not isinstance(ctx.channel, discord.Thread):
        return await ctx.send("Use this inside a thread.")
    try:
        await ctx.send("Done.")
        await ctx.channel.edit(**changes, reason=f"By {ctx.author}")
    except discord.HTTPException:
        await ctx.send("I couldn't change this thread. Check my Manage Threads permission.")


@bot.command(name="lockthread")
@commands.guild_only()
@require_perm1()
async def lock_thread(ctx):
    await _edit_thread(ctx, locked=True)


@bot.command(name="archivethread")
@commands.guild_only()
@require_perm1()
async def archive_thread(ctx):
    await _edit_thread(ctx, archived=True)


@bot.command(name="modhelp")
@commands.guild_only()
@require_perm1()
async def mod_help(ctx):
    p = PREFIX
    await ctx.send(
        f"**Cleanup:** `{p}purgebots` `{p}purgelinks` `{p}purgefiles` `{p}purgecontains <text>`\n"
        f"**Channels:** `{p}pin` `{p}unpin` (reply) `{p}lockthread` `{p}archivethread`\n"
        f"**Server:** `{p}lockdown` `{p}unlockdown`\n"
        f"**Members:** `{p}newmembers` `{p}resetnick @user` `{p}vcmoveall <from> <to>`\n"
        f"**Word filter:** `{p}addword <word>` `{p}removeword <word>`\n"
        f"**Everyone:** `{p}report @user <reason>`"
    )


# #############################################################################
#  g.m  -> message counts, copied from Giveaway Boat's "messages" panels
#  This bot can't read Giveaway Boat's database. It saves the numbers whenever
#  Giveaway Boat posts a visible panel, and shows the latest saved ones.
# #############################################################################
MESSAGE_STAT_LABELS = ("Today", "This Week", "This Month", "Total")
db.execute("""CREATE TABLE IF NOT EXISTS giveaway_message_stats (
    guild_id INTEGER NOT NULL, username TEXT NOT NULL,
    today INTEGER, week INTEGER, month INTEGER, total INTEGER, seen_at REAL,
    PRIMARY KEY (guild_id, username)
)""")
db.commit()


def parse_message_stats(embed):
    """Return (username, [today, week, month, total]) or None."""
    parts = [embed.author.name, embed.title, embed.description]
    parts += [f"{field.name}: {field.value}" for field in embed.fields]
    text = "\n".join(str(part) for part in parts if part).replace("*", "").replace("`", "")
    name = re.search(r"^\W*([\w.]{2,32})[’']s Messages", text, re.I | re.M)
    if not name:
        return None
    values = []
    for label in MESSAGE_STAT_LABELS:
        found = re.search(rf"\b{label}\s*:\s*([\d,]+)", text, re.I)
        if not found:
            return None
        values.append(int(found.group(1).replace(",", "")))
    return name.group(1).lower(), values


def save_message_stats(message):
    if message.guild is None or message.author.id != GIVEAWAY_BOT_ID:
        return
    seen_at = (message.edited_at or message.created_at).timestamp()
    for embed in message.embeds:
        parsed = parse_message_stats(embed)
        if not parsed:
            continue
        username, values = parsed
        # Never let an older panel replace newer numbers.
        db.execute(
            "INSERT INTO giveaway_message_stats VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(guild_id, username) DO UPDATE SET today=excluded.today, week=excluded.week, "
            "month=excluded.month, total=excluded.total, seen_at=excluded.seen_at "
            "WHERE excluded.seen_at >= giveaway_message_stats.seen_at",
            (message.guild.id, username, *values, seen_at),
        )
        db.commit()


def get_message_stats(guild_id, username):
    return db.execute(
        "SELECT today, week, month, total, seen_at FROM giveaway_message_stats "
        "WHERE guild_id=? AND username=?", (guild_id, username.lower())
    ).fetchone()


# "Today" is counted by this bot and starts over at 9 PM US Eastern.
try:
    from zoneinfo import ZoneInfo
    GM_TIMEZONE = ZoneInfo("America/New_York")
except Exception:
    GM_TIMEZONE = timezone(timedelta(hours=-5))
    logger.warning("No timezone data; g.m Today resets at 9 PM EST all year")

# Message counts are counted by this bot itself, one row per person per "message day".
# Day, week and month all roll over at 9 PM US Eastern (the same moment the day starts over),
# so nothing has to be reset by hand: a new day / week / month simply starts a fresh count.
#   week  = Monday -> Sunday   (set GM_WEEK_STARTS_MONDAY = False for Sunday -> Saturday)
#   month = 1st -> last day of the month
GM_WEEK_STARTS_MONDAY = True
GM_KEEP_DAYS = 120   # daily rows older than this are deleted (the running total is kept separately)

db.execute("""CREATE TABLE IF NOT EXISTS gm_counts (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id, day)
)""")
db.execute("""CREATE TABLE IF NOT EXISTS gm_totals (
    guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
)""")
db.execute("CREATE TABLE IF NOT EXISTS gm_meta (key TEXT PRIMARY KEY, value TEXT)")
db.commit()


def gm_day(moment):
    """The message day a time belongs to (ISO date). A new day begins at 9 PM Eastern."""
    # 9 PM is 3 hours before midnight, so shift the wall clock forward 3 hours.
    return (moment.astimezone(GM_TIMEZONE) + timedelta(hours=3)).date().isoformat()


def gm_period_starts(moment):
    """(today, first day of this week, first day of this month) as ISO dates."""
    today = datetime.fromisoformat(gm_day(moment)).date()
    back = today.weekday() if GM_WEEK_STARTS_MONDAY else (today.weekday() + 1) % 7
    return today.isoformat(), (today - timedelta(days=back)).isoformat(), today.replace(day=1).isoformat()


# One-time move of the old "today only" counts into the new tables.
try:
    if not db.execute("SELECT 1 FROM gm_meta WHERE key='today_migrated'").fetchone():
        try:
            for _g, _u, _d, _c in db.execute("SELECT guild_id, user_id, day, count FROM gm_today").fetchall():
                db.execute("INSERT INTO gm_counts VALUES(?,?,?,?) ON CONFLICT(guild_id, user_id, day) DO NOTHING",
                           (_g, _u, _d, _c))
                db.execute("INSERT INTO gm_totals VALUES(?,?,?) ON CONFLICT(guild_id, user_id) "
                           "DO UPDATE SET count=count+excluded.count", (_g, _u, _c))
        except sqlite3.OperationalError:
            pass   # no old table: fresh install
        db.execute("INSERT OR IGNORE INTO gm_meta VALUES('today_migrated', '1')")
    db.execute("INSERT OR IGNORE INTO gm_meta VALUES('counting_since', ?)", (gm_day(datetime.now(timezone.utc)),))
    db.commit()
except Exception:
    logger.exception("g.m: could not prepare the message count tables")

_gm_last_prune = None


def gm_prune(today_label):
    global _gm_last_prune
    if _gm_last_prune == today_label:
        return
    _gm_last_prune = today_label
    cutoff = (datetime.fromisoformat(today_label).date() - timedelta(days=GM_KEEP_DAYS)).isoformat()
    db.execute("DELETE FROM gm_counts WHERE day < ?", (cutoff,))


def gm_count_message(guild_id, user_id, moment):
    day = gm_day(moment)
    db.execute(
        "INSERT INTO gm_counts VALUES(?,?,?,1) ON CONFLICT(guild_id, user_id, day) DO UPDATE SET count=count+1",
        (guild_id, user_id, day))
    db.execute(
        "INSERT INTO gm_totals VALUES(?,?,1) ON CONFLICT(guild_id, user_id) DO UPDATE SET count=count+1",
        (guild_id, user_id))
    gm_prune(day)
    db.commit()


def gm_get_counts(guild_id, user_id, moment):
    """-> (today, this week, this month, total)"""
    today, week_start, month_start = gm_period_starts(moment)
    rows = db.execute("SELECT day, count FROM gm_counts WHERE guild_id=? AND user_id=? AND day>=?",
                      (guild_id, user_id, min(week_start, month_start))).fetchall()
    day_n = sum(c for d, c in rows if d == today)
    week_n = sum(c for d, c in rows if week_start <= d <= today)
    month_n = sum(c for d, c in rows if month_start <= d <= today)
    row = db.execute("SELECT count FROM gm_totals WHERE guild_id=? AND user_id=?", (guild_id, user_id)).fetchone()
    return day_n, week_n, month_n, int(row[0]) if row else 0


GM_TOP_PERIODS = {
    "today": "Today", "day": "Today", "d": "Today",
    "week": "This Week", "w": "This Week",
    "month": "This Month", "m": "This Month",
    "total": "Total", "all": "Total", "t": "Total",
}


def gm_top(guild_id, period_label, moment, limit=10):
    today, week_start, month_start = gm_period_starts(moment)
    if period_label == "Total":
        return db.execute("SELECT user_id, count FROM gm_totals WHERE guild_id=? ORDER BY count DESC LIMIT ?",
                          (guild_id, limit)).fetchall()
    start = {"Today": today, "This Week": week_start, "This Month": month_start}[period_label]
    return db.execute(
        "SELECT user_id, SUM(count) AS c FROM gm_counts WHERE guild_id=? AND day BETWEEN ? AND ? "
        "GROUP BY user_id ORDER BY c DESC LIMIT ?", (guild_id, start, today, limit)).fetchall()


_gm_last_used = {}
# g.m                 -> your messages          g.m @user | g.m 1390060633856409745 | g.m username
# (reply to someone)  -> g.m                    g.m top [today|week|month|total]   (also: g.top week)
_GM_CMD_RE = re.compile(r"\s*g\.(m|top)\b(?:\s+(.*?))?\s*", re.I | re.S)


async def _gm_resolve_target(message, arg):
    """Who is being looked up? -> (user_id, name, avatar_url) or None."""
    guild = message.guild
    arg = (arg or "").strip()
    if not arg:   # nothing typed: the person you replied to, else yourself
        ref = message.reference.resolved if message.reference else None
        who = ref.author if isinstance(ref, discord.Message) else message.author
        return who.id, who.name, who.display_avatar.url
    found = re.fullmatch(r"<@!?(\d{15,22})>|(\d{15,22})", arg)
    if found:   # mention or plain user ID (works for people who left the server too)
        uid = int(found.group(1) or found.group(2))
        who = guild.get_member(uid)
        if who is None:
            try:
                who = await bot.fetch_user(uid)
            except discord.HTTPException:
                return None
        return uid, who.name, who.display_avatar.url
    wanted = arg.lstrip("@").lower()
    exact = [m for m in guild.members
             if wanted in {m.name.lower(), m.display_name.lower(), (m.global_name or "").lower()}]
    if not exact:
        exact = [m for m in guild.members
                 if m.name.lower().startswith(wanted) or m.display_name.lower().startswith(wanted)]
    if len(exact) != 1:
        return None
    return exact[0].id, exact[0].name, exact[0].display_avatar.url


async def _gm_send_counts(message, arg):
    target = await _gm_resolve_target(message, arg)
    if target is None:
        return await message.channel.send(
            "I couldn't find that person. Use a mention, their user ID, or their exact username.", delete_after=15)
    uid, name, avatar = target
    values = gm_get_counts(message.guild.id, uid, discord.utils.utcnow())
    if uid == message.author.id:   # this g.m message is counted right after the panel is sent
        values = tuple(v + 1 for v in values)
    lines = [f"{label}: **{value:,}**" for label, value in zip(MESSAGE_STAT_LABELS, values)]
    since = db.execute("SELECT value FROM gm_meta WHERE key='counting_since'").fetchone()
    embed = discord.Embed(description="Messages Sent:\n\n" + "\n".join(lines),
                          color=discord.Color.from_rgb(160, 196, 255), timestamp=discord.utils.utcnow())
    embed.set_author(name=f"{name}'s Messages", icon_url=avatar)
    embed.set_thumbnail(url=avatar)
    embed.set_footer(text=(f"Counting since {since[0]} · " if since else "") + "Day, week and month reset at 9 PM Eastern")
    await message.channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


async def _gm_send_top(message, arg):
    label = GM_TOP_PERIODS.get((arg or "").strip().lower().split(" ")[0] or "month")
    if label is None:
        return await message.channel.send("Use `g.m top today`, `week`, `month` or `total`.", delete_after=15)
    rows = gm_top(message.guild.id, label, discord.utils.utcnow())
    if not rows:
        return await message.channel.send("Nobody has any messages counted for that yet.", delete_after=15)
    lines = [f"**{i}.** <@{uid}> · {count:,}" for i, (uid, count) in enumerate(rows, start=1)]
    embed = discord.Embed(title=f"RNG  /  TOP MESSAGES  ·  {label.upper()}", description="\n".join(lines),
                          color=discord.Color.from_rgb(160, 196, 255), timestamp=discord.utils.utcnow())
    embed.set_footer(text="Day, week and month reset at 9 PM Eastern")
    await message.channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())


async def _gm_answer(message):
    if message.author.id in COMMAND_BANNED_USER_IDS:
        return
    match = _GM_CMD_RE.fullmatch(message.content or "")
    if not match:
        return
    now = time.time()
    if now - _gm_last_used.get(message.author.id, 0) < 3:   # just enough to stop spam
        return
    _gm_last_used[message.author.id] = now
    kind, arg = match.group(1).lower(), (match.group(2) or "").strip()
    if kind == "m" and arg.split(None, 1)[:1] == ["top"]:
        kind, arg = "top", arg[3:].strip()
    try:
        if kind == "top":
            await _gm_send_top(message, arg)
        else:
            await _gm_send_counts(message, arg)
    except discord.HTTPException:
        logger.exception("g.m failed in channel %s", message.channel.id)
    except Exception:
        logger.exception("g.m crashed in channel %s", message.channel.id)


async def _message_stats_listener(message):
    if message.guild is None:
        return
    if message.author.id == GIVEAWAY_BOT_ID:
        return save_message_stats(message)
    if message.author.bot:
        return
    # The panel goes out immediately in the same channel; counting happens after it is sent.
    await _gm_answer(message)
    try:
        gm_count_message(message.guild.id, message.author.id, message.created_at)
    except Exception:
        logger.exception("g.m: could not count a message")


async def _message_stats_edit_listener(before, after):
    save_message_stats(after)  # slash replies are often filled in by an edit


bot.add_listener(_message_stats_listener, "on_message")
bot.add_listener(_message_stats_edit_listener, "on_message_edit")


# #############################################################################
#  MEMBER ENTERTAINMENT COMMANDS  (Member role; staff can use them too)
# #############################################################################
FUN_JOKES = [
    "Why don't aliens eat clowns? They taste funny.",
    "How do you organize a space party? You planet.",
    "Why did the star go to school? To get a little brighter.",
    "What's an astronaut's favorite key? The space bar.",
    "I'm reading a book about anti-gravity. I can't put it down.",
]
FUN_FACTS = [
    "A day on Venus is longer than its year.",
    "Octopuses have three hearts.",
    "Honey can stay good for thousands of years when sealed.",
    "Neutron stars can spin hundreds of times a second.",
    "Sharks have been around longer than trees.",
]
FUN_WYR = [
    "Would you rather be able to fly or be invisible?",
    "Would you rather explore space or the deep ocean?",
    "Would you rather always win coinflips or always solve riddles?",
    "Would you rather have a pet dragon or a pet robot?",
    "Would you rather pause time or rewind it?",
]
FUN_TRUTHS = [
    "What's the last thing that made you laugh really hard?",
    "What game have you spent the most time on?",
    "What's a food you pretend to like?",
    "What's your most used emoji?",
    "What's a skill you wish you had?",
]
FUN_DARES = [
    "Type your next message without using the letter E.",
    "Compliment the last person who chatted.",
    "Describe your day using only emojis.",
    "Talk like a pirate for your next three messages.",
    "Make up a name for a new galaxy.",
]
FUN_COOKIES = [
    "A lucky surprise is closer than you think.",
    "Your next idea will be a good one.",
    "Someone is glad you're here.",
    "Patience will pay off this week.",
    "Try the thing you keep putting off.",
]
FUN_COMPLIMENTS = [
    "makes this server better",
    "has great energy",
    "is a legend of the galaxy",
    "is way cooler than they think",
    "always shows up when it counts",
]
FUN_SCRAMBLE_WORDS = ["galaxy", "planet", "rocket", "comet", "meteor", "nebula", "asteroid", "orbit", "saturn", "eclipse", "random", "rng", "jackpot", "lucky", "strawberry", "brainrot", "admin", "abuse", "giveaway", "discord"]
FUN_COMMAND_NAMES = {
    "fun", "joke", "fact", "wyr", "truth", "dare", "fortunecookie",
    "compliment", "highfive", "iq", "aura", "guess", "scramble",
    "ship", "coinflip", "flip", "dice", "roll", "hug", "pat", "slap",
    "roast", "rate", "howgay", "rizz", "sigma", "reverse", "mock",
    "emojify", "cookie", "trivia", "rpsfun", "lucky", "color", "pp",
    "kill", "dance", "bonk", "yeet", "simp", "based",
}
MEMBER_ALLOWED_COMMANDS.update(FUN_COMMAND_NAMES)
_fun_games = set()  # (channel_id, user_id) with a game running


def members_only():
    async def predicate(ctx):
        return ctx.guild is not None and (
            has_any_role(ctx.author, {MEMBER_ROLE_ID}) or is_staff_member(ctx.author)
        )
    return commands.check(predicate)


def _fun_command(name):
    """Register a members-only command with a short cooldown."""
    def wrap(func):
        func = members_only()(func)
        func = commands.cooldown(1, 5, commands.BucketType.user)(func)
        return bot.command(name=name)(func)
    return wrap


@_fun_command("fun")
async def fun_menu(ctx):
    lines = [
        "Stuff members can spam (nicely).",
        "",
        "**Games**",
        f"`{PREFIX}guess` `{PREFIX}scramble` `{PREFIX}trivia` `{PREFIX}rpsfun` `{PREFIX}dice` `{PREFIX}coinflip`",
        "",
        "**Social**",
        f"`{PREFIX}hug` `{PREFIX}pat` `{PREFIX}slap` `{PREFIX}highfive` `{PREFIX}cookie` `{PREFIX}bonk` `{PREFIX}yeet` `{PREFIX}kill` `{PREFIX}dance`",
        "",
        "**Meters & chaos**",
        f"`{PREFIX}ship` `{PREFIX}rate` `{PREFIX}howgay` `{PREFIX}rizz` `{PREFIX}sigma` `{PREFIX}simp` `{PREFIX}iq` `{PREFIX}aura` `{PREFIX}pp` `{PREFIX}based`",
        "",
        "**Random**",
        f"`{PREFIX}joke` `{PREFIX}fact` `{PREFIX}wyr` `{PREFIX}truth` `{PREFIX}dare` `{PREFIX}fortunecookie` `{PREFIX}roast` `{PREFIX}lucky` `{PREFIX}color`",
        "",
        "**Text toys**",
        f"`{PREFIX}reverse` `{PREFIX}mock` `{PREFIX}emojify` `{PREFIX}compliment`",
    ]
    embed = discord.Embed(
        title="RNG  /  FUN COMMANDS",
        description="\n".join(lines),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  just for fun")
    await ctx.send(embed=embed)


@_fun_command("joke")
async def joke_cmd(ctx):
    await ctx.send(random.choice(FUN_JOKES))


@_fun_command("fact")
async def fact_cmd(ctx):
    await ctx.send(random.choice(FUN_FACTS))


@_fun_command("wyr")
async def wyr_cmd(ctx):
    await ctx.send(random.choice(FUN_WYR))


@_fun_command("truth")
async def truth_cmd(ctx):
    await ctx.send(random.choice(FUN_TRUTHS))


@_fun_command("dare")
async def dare_cmd(ctx):
    await ctx.send(random.choice(FUN_DARES))


@_fun_command("fortunecookie")
async def fortune_cookie_cmd(ctx):
    await ctx.send(f"🥠 {random.choice(FUN_COOKIES)}")


@_fun_command("compliment")
async def compliment_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    await ctx.send(f"{member.mention} {random.choice(FUN_COMPLIMENTS)}.")


@_fun_command("highfive")
async def highfive_cmd(ctx, member: FlexibleMember):
    await ctx.send(f"🙌 {ctx.author.mention} high-fived {member.mention}!")


@_fun_command("iq")
async def iq_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    await ctx.send(f"🧠 {member.mention}'s totally scientific IQ: **{random.randint(80, 200)}**")


@_fun_command("aura")
async def aura_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    await ctx.send(f"✨ {member.mention} has **{random.randint(-1000, 10000):,}** aura.")


async def _fun_wait(ctx, check, timeout):
    def mine(m):
        return m.author == ctx.author and m.channel == ctx.channel and check(m.content.strip())
    try:
        return (await bot.wait_for("message", check=mine, timeout=timeout)).content.strip()
    except asyncio.TimeoutError:
        return None


@_fun_command("guess")
async def guess_cmd(ctx):
    key = (ctx.channel.id, ctx.author.id)
    if key in _fun_games:
        return await ctx.send("Finish your current game first.")
    _fun_games.add(key)
    try:
        number = random.randint(1, 50)
        await ctx.send("I picked a number from **1 to 50**. You have 6 tries. Type your guess.")
        for left in range(5, -1, -1):
            answer = await _fun_wait(ctx, str.isdecimal, 30)
            if answer is None:
                break
            if int(answer) == number:
                return await ctx.send("🎉 You got it!")
            if left:
                await ctx.send(f"{'Higher' if int(answer) < number else 'Lower'}. {left} tries left.")
        await ctx.send(f"Game over. The number was **{number}**.")
    finally:
        _fun_games.discard(key)


@_fun_command("scramble")
async def scramble_cmd(ctx):
    key = (ctx.channel.id, ctx.author.id)
    if key in _fun_games:
        return await ctx.send("Finish your current game first.")
    _fun_games.add(key)
    try:
        word = random.choice(FUN_SCRAMBLE_WORDS)
        mixed = word
        while mixed == word:
            mixed = "".join(random.sample(word, len(word)))
        await ctx.send(f"Unscramble this space word in 30 seconds: **{mixed}**")
        answer = await _fun_wait(ctx, lambda text: text.lower() == word, 30)
        await ctx.send("🎉 Correct!" if answer else f"Time's up. It was **{word}**.")
    finally:
        _fun_games.discard(key)


def _fun_bar(score, size=10):
    score = max(0, min(100, int(score)))
    filled = round(score / 100 * size)
    return "█" * filled + "░" * (size - filled)


def _fun_pair(ctx, a, b):
    a = a or ctx.author
    b = b or ctx.author
    return a, b


FUN_HUGS = [
    "gave a warm hug to", "wrapped their arms around", "pulled in for a big hug",
    "sent virtual hugs to", "bear-hugged",
]
FUN_PATS = [
    "gently patted", "gave headpats to", "patted", "booped and patted",
]
FUN_SLAPS = [
    "slapped", "lightly slapped", "bonked with a newspaper", "smacked",
]
FUN_ROASTS = [
    "your Wi-Fi password is stronger than your comebacks",
    "you bring everyone so much joy… when you leave the room",
    "somewhere out there a tree is working hard to replace the oxygen you waste",
    "you're proof that evolution can go in reverse",
    "if clutter had a face, it would be yours",
    "you have something on your chin… no, the third one down",
    "I'd agree with you but then we'd both be wrong",
    "you're not stupid; you just have bad luck thinking",
    "your secrets are always safe with me. I never even listen when you tell me them",
    "you are like a cloud. when you disappear, it's a beautiful day",
]
FUN_TRIVIA = [
    ("How many sides does a hexagon have?", ["6", "six"]),
    ("What planet is known as the Red Planet?", ["mars"]),
    ("What is 12 x 12?", ["144"]),
    ("What gas do plants breathe in?", ["carbon dioxide", "co2"]),
    ("How many continents are there?", ["7", "seven"]),
    ("What is the largest mammal?", ["blue whale", "whale"]),
    ("What language is spoken in Brazil?", ["portuguese"]),
    ("How many minutes are in a day?", ["1440"]),
    ("What is H2O?", ["water"]),
    ("Who painted the Mona Lisa?", ["leonardo da vinci", "da vinci", "leonardo"]),
    ("What is the capital of Japan?", ["tokyo"]),
    ("How many colors in a rainbow?", ["7", "seven"]),
]
FUN_EMOJIFY_MAP = {
    "a": "🇦", "b": "🇧", "c": "🇨", "d": "🇩", "e": "🇪", "f": "🇫", "g": "🇬",
    "h": "🇭", "i": "🇮", "j": "🇯", "k": "🇰", "l": "🇱", "m": "🇲", "n": "🇳",
    "o": "🇴", "p": "🇵", "q": "🇶", "r": "🇷", "s": "🇸", "t": "🇹", "u": "🇺",
    "v": "🇻", "w": "🇼", "x": "🇽", "y": "🇾", "z": "🇿",
    "0": "0️⃣", "1": "1️⃣", "2": "2️⃣", "3": "3️⃣", "4": "4️⃣",
    "5": "5️⃣", "6": "6️⃣", "7": "7️⃣", "8": "8️⃣", "9": "9️⃣",
    " ": "  ",
}


@_fun_command("ship")
async def ship_cmd(ctx, user1: FlexibleMember = None, user2: FlexibleMember = None):
    """Love calculator. +ship @a @b"""
    if user1 is None:
        user1 = ctx.author
        members = [m for m in ctx.guild.members if not m.bot and m.id != ctx.author.id]
        user2 = random.choice(members) if members else ctx.author
    elif user2 is None:
        user2 = ctx.author
    # stable-ish score from ids so the same pair is consistent-ish with a daily twist
    day = int(time.time()) // 86400
    seed = (min(user1.id, user2.id) ^ max(user1.id, user2.id) ^ day) % 101
    score = seed
    bar = _fun_bar(score)
    if score >= 90:
        line = "Soulmates. Go get married already."
    elif score >= 70:
        line = "Strong vibes. Something's cooking."
    elif score >= 50:
        line = "There's potential… if you both try."
    elif score >= 30:
        line = "It's complicated. Very complicated."
    else:
        line = "The universe said no. Respectfully."
    name = (user1.display_name[:4] + user2.display_name[-3:]).replace(" ", "")
    embed = discord.Embed(
        title="RNG  /  SHIP",
        description=(
            f"{user1.mention}  ×  {user2.mention}\n\n"
            f"**{score}%**  `{bar}`\n"
            f"Ship name: **{name}**\n"
            f"{line}"
        ),
        color=GALAXY_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  just for fun")
    await ctx.send(embed=embed)


@_fun_command("coinflip")
async def coinflip_cmd(ctx, choice: str = None):
    """Flip a coin. Optional: +coinflip heads|tails"""
    result = random.choice(["heads", "tails"])
    emoji = "🪙"
    if choice:
        pick = choice.strip().lower()
        if pick not in ("heads", "tails", "h", "t"):
            return await ctx.send(f"Pick `heads` or `tails`. Example: `{PREFIX}coinflip heads`")
        pick = "heads" if pick in ("heads", "h") else "tails"
        win = pick == result
        return await ctx.send(
            f"{emoji} **{result.upper()}** — you picked **{pick}**. "
            + ("You win!" if win else "You lose.")
        )
    await ctx.send(f"{emoji} **{result.upper()}**")


@_fun_command("flip")
async def flip_alias_cmd(ctx, choice: str = None):
    await coinflip_cmd(ctx, choice)


_DICE_FACES = {1: "⚀", 2: "⚁", 3: "⚂", 4: "⚃", 5: "⚄", 6: "⚅"}


def _format_die_face(value, sides):
    """Pretty die face: real pips on d6, otherwise a branded tile."""
    if sides == 6 and value in _DICE_FACES:
        return _DICE_FACES[value]
    return f"`[{value}]`"


@_fun_command("dice")
async def dice_cmd(ctx, notation: str = "1d6"):
    """Roll dice with visible faces. +dice · +dice 2d6 · +dice 1d20"""
    raw = (notation or "1d6").lower().replace(" ", "")
    if raw.isdigit():
        sides = max(2, min(1000, int(raw)))
        count = 1
        rolls = [random.randint(1, sides)]
    else:
        m = re.fullmatch(r"(\d{1,2})d(\d{1,4})", raw)
        if not m:
            return await ctx.send(f"Use `{PREFIX}dice`, `{PREFIX}dice 2d6`, or `{PREFIX}dice 1d20`.")
        count = max(1, min(20, int(m.group(1))))
        sides = max(2, min(1000, int(m.group(2))))
        rolls = [random.randint(1, sides) for _ in range(count)]

    faces = "  ".join(_format_die_face(v, sides) for v in rolls)
    total = sum(rolls)
    numbers = ", ".join(str(v) for v in rolls)

    if sides == 6:
        body = f"{faces}\n\n**{count}d{sides}** → **{total}**"
    else:
        body = f"🎲 {faces}\n\n**{count}d{sides}** (`{numbers}`) → **{total}**"

    embed = discord.Embed(
        title="RNG  /  DICE",
        description=body,
        color=GALAXY_COLOR,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text=f"Rolled by {ctx.author.display_name} · RNG")
    await ctx.send(embed=embed)


@_fun_command("roll")
async def roll_alias_cmd(ctx, notation: str = "1d6"):
    await dice_cmd(ctx, notation)


@_fun_command("hug")
async def hug_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    if member.id == ctx.author.id:
        return await ctx.send(f"🤗 {ctx.author.mention} hugged themselves. Self-care.")
    await ctx.send(f"🤗 {ctx.author.mention} {random.choice(FUN_HUGS)} {member.mention}!")


@_fun_command("pat")
async def pat_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    await ctx.send(f"🫶 {ctx.author.mention} {random.choice(FUN_PATS)} {member.mention}.")


@_fun_command("slap")
async def slap_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    if member.id == ctx.author.id:
        return await ctx.send("You slapped yourself. Bold strategy.")
    await ctx.send(f"👋 {ctx.author.mention} {random.choice(FUN_SLAPS)} {member.mention}!")


@_fun_command("bonk")
async def bonk_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    await ctx.send(f"🔨 {ctx.author.mention} bonked {member.mention} into the horny jail.")


@_fun_command("yeet")
async def yeet_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    dist = random.randint(3, 500)
    await ctx.send(f"💨 {ctx.author.mention} yeeted {member.mention} **{dist}m** away.")


@_fun_command("kill")
async def kill_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    ways = [
        "with kindness", "with a rubber duck", "in Minecraft", "with bad Wi-Fi",
        "using pure aura", "with a skill issue", "with a lag spike",
    ]
    await ctx.send(f"💀 {ctx.author.mention} eliminated {member.mention} {random.choice(ways)}.")


@_fun_command("dance")
async def dance_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    moves = ["did the robot", "hit the griddy", "broke it down", "moonwalked", "started a rave"]
    if member.id == ctx.author.id:
        await ctx.send(f"💃 {ctx.author.mention} {random.choice(moves)}!")
    else:
        await ctx.send(f"💃 {ctx.author.mention} pulled {member.mention} onto the floor and {random.choice(moves)}!")


@_fun_command("cookie")
async def cookie_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    await ctx.send(f"🍪 {ctx.author.mention} gave {member.mention} a cookie. Wholesome.")


@_fun_command("roast")
async def roast_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    await ctx.send(f"🔥 {member.mention}, {random.choice(FUN_ROASTS)}.")


@_fun_command("rate")
async def rate_cmd(ctx, *, thing: str = None):
    if not thing:
        return await ctx.send(f"Rate something. Example: `{PREFIX}rate my vibes`")
    score = random.randint(0, 100)
    await ctx.send(f"📊 Rating for **{discord.utils.escape_markdown(thing[:80])}**: **{score}/100** `{_fun_bar(score)}`")


@_fun_command("howgay")
async def howgay_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    score = random.randint(0, 100)
    await ctx.send(f"🌈 {member.mention} is **{score}%** gay today. `{_fun_bar(score)}`")


@_fun_command("rizz")
async def rizz_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    score = random.randint(0, 100)
    label = "W rizz" if score >= 70 else ("mid rizz" if score >= 40 else "L rizz")
    await ctx.send(f"😎 {member.mention} has **{score}** rizz — **{label}**. `{_fun_bar(score)}`")


@_fun_command("sigma")
async def sigma_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    score = random.randint(0, 100)
    await ctx.send(f"🐺 {member.mention}'s sigma level: **{score}**. `{_fun_bar(score)}`")


@_fun_command("simp")
async def simp_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    score = random.randint(0, 100)
    await ctx.send(f"🥺 {member.mention} is **{score}%** simp. `{_fun_bar(score)}`")


@_fun_command("based")
async def based_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    score = random.randint(0, 100)
    await ctx.send(f"🗿 {member.mention} is **{score}%** based. `{_fun_bar(score)}`")


@_fun_command("pp")
async def pp_cmd(ctx, member: FlexibleMember = None):
    member = member or ctx.author
    size = random.randint(0, 15)
    await ctx.send(f"📏 {member.mention}'s pp: 8{'=' * size}D")


@_fun_command("reverse")
async def reverse_cmd(ctx, *, text: str = None):
    if not text:
        return await ctx.send(f"Give me text. Example: `{PREFIX}reverse hello`")
    await ctx.send(discord.utils.escape_markdown(text[::-1][:1500]))


@_fun_command("mock")
async def mock_cmd(ctx, *, text: str = None):
    if not text:
        return await ctx.send(f"Give me text. Example: `{PREFIX}mock I am very serious`")
    out = "".join(c.upper() if i % 2 else c.lower() for i, c in enumerate(text[:500]))
    await ctx.send(discord.utils.escape_markdown(out))


@_fun_command("emojify")
async def emojify_cmd(ctx, *, text: str = None):
    if not text:
        return await ctx.send(f"Give me text. Example: `{PREFIX}emojify rng`")
    out = " ".join(FUN_EMOJIFY_MAP.get(c.lower(), c) for c in text[:40])
    await ctx.send(out[:2000] if out.strip() else "Nothing to emojify.")


@_fun_command("lucky")
async def lucky_cmd(ctx):
    n = random.randint(1, 100)
    if n == 100:
        msg = "JACKPOT energy. Touch some grass and also buy a lottery ticket."
    elif n >= 85:
        msg = "Today is a W. Go do the scary thing."
    elif n >= 50:
        msg = "Decent luck. Don't push it."
    elif n >= 20:
        msg = "Mid day. Stay hydrated."
    else:
        msg = "Unlucky aura detected. Maybe don't gamble."
    await ctx.send(f"🍀 Luck roll: **{n}/100** `{_fun_bar(n)}`\n{msg}")


@_fun_command("color")
async def color_cmd(ctx):
    value = random.randint(0, 0xFFFFFF)
    hex_code = f"#{value:06X}"
    embed = discord.Embed(
        title="RNG  /  RANDOM COLOR",
        description=f"**{hex_code}**",
        color=value,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  just for fun")
    await ctx.send(embed=embed)


@_fun_command("trivia")
async def trivia_cmd(ctx):
    key = (ctx.channel.id, ctx.author.id)
    if key in _fun_games:
        return await ctx.send("Finish your current game first.")
    _fun_games.add(key)
    try:
        q, answers = random.choice(FUN_TRIVIA)
        await ctx.send(f"🧠 **Trivia** (15s)\n{q}")
        def ok(text):
            return text.lower().strip() in answers
        answer = await _fun_wait(ctx, ok, 15)
        if answer:
            await ctx.send("🎉 Correct!")
        else:
            await ctx.send(f"Time's up. Answer: **{answers[0]}**")
    finally:
        _fun_games.discard(key)


@_fun_command("rpsfun")
async def rpsfun_cmd(ctx, choice: str = None):
    """Rock paper scissors, no bets. +rpsfun rock|paper|scissors"""
    options = {"rock": "🪨", "paper": "📄", "scissors": "✂️", "r": "🪨", "p": "📄", "s": "✂️"}
    if not choice or choice.lower() not in options:
        return await ctx.send(f"Pick one: `{PREFIX}rpsfun rock` / `paper` / `scissors`")
    you = choice.lower()
    you_full = {"r": "rock", "p": "paper", "s": "scissors"}.get(you, you)
    bot_pick = random.choice(["rock", "paper", "scissors"])
    beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
    if you_full == bot_pick:
        result = "Tie!"
    elif beats[you_full] == bot_pick:
        result = "You win!"
    else:
        result = "You lose!"
    await ctx.send(
        f"You {options[you_full]} **{you_full}** vs me {options[bot_pick]} **{bot_pick}** — **{result}**"
    )


# #############################################################################
#  UPDATE ANNOUNCEMENTS
#  Bot update:    +botupdate [your text]   (nothing is ever sent automatically)
#  Server update: +serverupdate [#channel] your text
# #############################################################################
UPDATE_CHANNEL_ID = 1577504377390895134
UPDATE_PING_ROLE_ID = 1565476366076354623
UPDATE_TEAM = [
    "bloxxboy.", "rgxvrz", "spoodermanistuff", "9xbix",
    "marceldagoat67", "kyancreates", "mr.a.the.goat",
]

BOT_UPDATE_SECTIONS = [
    ("🎮  Fun Commands",
     "Jokes, would you rather, truth or dare, number guessing, word scramble and more. "
     "Type `+fun` to see them all."),
    ("💬  Message Count",
     "Type `g.m` to check your messages, or `g.m @user` / `g.m <user ID>` for someone else. "
     "Today, week and month counts reset on their own at 9 PM Eastern. `g.m top week` shows the leaderboard."),
    ("🛡️  Moderation",
     "Blacklisted words and Discord server invites are now removed, and the Manager Team is alerted."),
    ("🚨  Reports", "Use `+report @user reason` to reach the Manager Team."),
    ("🔧  Staff Tools", "New cleanup, lockdown, thread and word filter tools. Type `+modhelp`."),
    ("✅  Fixes", "Better protection for banked coins and fewer duplicate panels."),
]

def _update_team_text(guild):
    """Mention each helper if they're in the server, otherwise show their username."""
    names = []
    for username in UPDATE_TEAM:
        member = discord.utils.find(
            lambda m: m.name.lower() in (username, username.rstrip(".")), guild.members
        )
        names.append(member.mention if member else f"@{username}")
    return "\n".join(names)


def _build_update_embed(guild, title, intro, sections, footer):
    embed = discord.Embed(title=title, description=intro, color=GALAXY_ACCENT,
                          timestamp=discord.utils.utcnow())
    for name, value in sections:
        embed.add_field(name=name, value=value, inline=False)
    embed.add_field(name="👥  Made by", value=_update_team_text(guild), inline=False)
    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)
    embed.set_footer(text=footer)
    return embed


async def _send_update(channel, embed):
    return await channel.send(
        content=f"<@&{UPDATE_PING_ROLE_ID}>",
        embed=embed,
        allowed_mentions=discord.AllowedMentions(
            everyone=False, users=False, roles=[discord.Object(id=UPDATE_PING_ROLE_ID)]
        ),
    )


UPDATE_ALLOWED_USER_IDS = {
    # Role-based: manager team and above (checked separately). Extra user IDs:
    1015783849923457034,
    841710745897009212,
    1464807318637121618,
    1532561566271017009,
}


def update_users_only():
    # Manager team and above (perm 5+), special users, owner, admin. Silent on fail.
    async def predicate(ctx):
        if ctx.author.id in UPDATE_ALLOWED_USER_IDS:
            return True
        if ctx.guild and (
            ctx.author.id == ctx.guild.owner_id
            or ctx.author.guild_permissions.administrator
            or has_staff_rank(ctx.author, 5)
        ):
            return True
        return False
    return commands.check(predicate)


@bot.command(name="botupdate")
@commands.guild_only()
@update_users_only()
async def bot_update_cmd(ctx, *, text: str = None):
    """+botupdate [what changed]  (with no text it sends the built-in notes)"""
    channel = ctx.guild.get_channel(UPDATE_CHANNEL_ID)
    if channel is None:
        return await ctx.send("I couldn't find the update channel.")
    if text and len(text) > 3500:
        return await ctx.send("Please keep the update under 3,500 characters.")
    embed = _build_update_embed(
        ctx.guild, "🎲  Bot Update",
        text or "RNG Bot has been updated. Here's what's new.",
        [] if text else BOT_UPDATE_SECTIONS, "RNG  ·  BOT UPDATE",
    )
    try:
        await _send_update(channel, embed)
    except discord.HTTPException:
        return await ctx.send("I couldn't post it. Check my permissions in the update channel.")
    await ctx.send(f"Bot update posted in {channel.mention}.")


@bot.command(name="serverupdate")
@commands.guild_only()
@update_users_only()
async def server_update_cmd(ctx, channel: Optional[discord.TextChannel] = None, *, text: str):
    """+serverupdate [#channel] <what changed>"""
    channel = channel or ctx.guild.get_channel(UPDATE_CHANNEL_ID)
    if channel is None:
        return await ctx.send("I couldn't find that channel.")
    if len(text) > 3500:
        return await ctx.send("Please keep the update under 3,500 characters.")
    embed = _build_update_embed(
        ctx.guild, "📢  Server Update", text, [], "Random RNG Game  •  Server update"
    )
    try:
        await _send_update(channel, embed)
    except discord.HTTPException:
        return await ctx.send("I couldn't post there. Check my permissions in that channel.")
    await ctx.send(f"Server update posted in {channel.mention}.")


async def _arrows_on_ready():
    if len(ARROW_EMOJIS) < len(ARROW_IMAGES):
        await load_arrow_emojis()


bot.add_listener(_arrows_on_ready, "on_ready")


# #############################################################################
#  TEXT TO SPEECH - Random RNG Game / Galaxy
#  Engine: edge-tts (primary) with gTTS fallback. Needs ffmpeg/imageio-ffmpeg.
#  Host packages: discord.py PyNaCl davey edge-tts gTTS imageio-ffmpeg python-dotenv
#  Optional (only for /set target_lang translation): deep-translator
# #############################################################################
TTS_MAX_CHARS = 250
TTS_QUEUE_LIMIT = 20
TTS_DEFAULTS = {
    "language": "en",
    "tld": "com",                  # gTTS default domain = exactly what the reference bot uses
    "voice": "en-US-JennyNeural",  # edge-tts BACKUP voice (used only if Google is unreachable)
    "engine": "google",            # "google" = Google girl voice (gTTS), the default
    "say_names": True,
    "required_role_id": None,
    "required_prefix": None,
    "bot_ignore": True,
    "skip_emoji": True,
    "require_voice": True,   # only read people who are in the voice channel (/set require_voice)
    "target_lang": None,     # translate every message into this language (/set target_lang)
    "text_channel_id": None,
    "max_repeated": 3,
    "autojoin": False,  # OFF on every restart; turn on with /set autojoin
}
# Map short codes -> (edge voice used only as backup, gTTS lang, gTTS tld, label)
# Every entry below speaks with the GOOGLE GIRL voice (gTTS / Google Translate). The tld picks the
# accent. The edge voice in each entry is a female voice used only if Google is unreachable.
TTS_VOICES = {
    "en-us": ("en-US-JennyNeural", "en", "com", "Google girl - English (US)"),
    "en-uk": ("en-GB-SoniaNeural", "en", "co.uk", "Google girl - English (UK)"),
    "en-au": ("en-AU-NatashaNeural", "en", "com.au", "Google girl - English (Australia)"),
    "en-in": ("en-IN-NeerjaNeural", "en", "co.in", "Google girl - English (India)"),
    "en-ca": ("en-CA-ClaraNeural", "en", "ca", "Google girl - English (Canada)"),
    "en-ie": ("en-IE-EmilyNeural", "en", "ie", "Google girl - English (Ireland)"),
    "en-za": ("en-ZA-LeahNeural", "en", "co.za", "Google girl - English (South Africa)"),
    "en-ng": ("en-NG-EzinneNeural", "en", "com.ng", "Google girl - English (Nigeria)"),
    "es": ("es-ES-ElviraNeural", "es", "es", "Google girl - Spanish (Spain)"),
    "es-mx": ("es-MX-DaliaNeural", "es", "com.mx", "Google girl - Spanish (Mexico)"),
    "es-us": ("es-US-PalomaNeural", "es", "us", "Google girl - Spanish (US)"),
    "fr": ("fr-FR-DeniseNeural", "fr", "fr", "Google girl - French"),
    "fr-ca": ("fr-CA-SylvieNeural", "fr", "ca", "Google girl - French (Canada)"),
    "de": ("de-DE-KatjaNeural", "de", "de", "Google girl - German"),
    "it": ("it-IT-ElsaNeural", "it", "it", "Google girl - Italian"),
    "pt-br": ("pt-BR-FranciscaNeural", "pt", "com.br", "Google girl - Portuguese (Brazil)"),
    "pt": ("pt-PT-RaquelNeural", "pt", "pt", "Google girl - Portuguese (Portugal)"),
    "nl": ("nl-NL-ColetteNeural", "nl", "nl", "Google girl - Dutch"),
    "pl": ("pl-PL-ZofiaNeural", "pl", "pl", "Google girl - Polish"),
    "ru": ("ru-RU-SvetlanaNeural", "ru", "ru", "Google girl - Russian"),
    "uk": ("uk-UA-PolinaNeural", "uk", "com", "Google girl - Ukrainian"),
    "ja": ("ja-JP-NanamiNeural", "ja", "co.jp", "Google girl - Japanese"),
    "ko": ("ko-KR-SunHiNeural", "ko", "co.kr", "Google girl - Korean"),
    "zh-cn": ("zh-CN-XiaoxiaoNeural", "zh-CN", "com", "Google girl - Chinese (Simplified)"),
    "zh-tw": ("zh-TW-HsiaoChenNeural", "zh-TW", "com", "Google girl - Chinese (Traditional)"),
    "ar": ("ar-SA-ZariyahNeural", "ar", "com", "Google girl - Arabic"),
    "hi": ("hi-IN-SwaraNeural", "hi", "co.in", "Google girl - Hindi"),
    "tr": ("tr-TR-EmelNeural", "tr", "com.tr", "Google girl - Turkish"),
    "id": ("id-ID-GadisNeural", "id", "co.id", "Google girl - Indonesian"),
    "th": ("th-TH-PremwadeeNeural", "th", "com", "Google girl - Thai"),
    "vi": ("vi-VN-HoaiMyNeural", "vi", "com.vn", "Google girl - Vietnamese"),
    "sv": ("sv-SE-SofieNeural", "sv", "se", "Google girl - Swedish"),
    "da": ("da-DK-ChristelNeural", "da", "dk", "Google girl - Danish"),
    "fi": ("fi-FI-NooraNeural", "fi", "fi", "Google girl - Finnish"),
    "cs": ("cs-CZ-VlastaNeural", "cs", "cz", "Google girl - Czech"),
    "el": ("el-GR-AthinaNeural", "el", "gr", "Google girl - Greek"),
    "ro": ("ro-RO-AlinaNeural", "ro", "ro", "Google girl - Romanian"),
    "hu": ("hu-HU-NoemiNeural", "hu", "hu", "Google girl - Hungarian"),
    # Not Google: the Google voice has no male option, so this one uses the edge-tts male voice.
    "en-us-male": ("en-US-GuyNeural", "en", "us", "English (US, male - edge-tts, not Google)"),
}
TTS_EDGE_ONLY = {"en-us-male"}

_tts_sessions = {}  # guild_id -> session dict
_tts_settings = {}
_tts_nicks = {}
_tts_last_error = {}  # guild_id -> str

# ---- TTS persistence: survive kicks + host restarts until /leave ----
try:
    db.execute("""CREATE TABLE IF NOT EXISTS tts_sticky (
        guild_id INTEGER PRIMARY KEY,
        channel_id INTEGER NOT NULL,
        active INTEGER NOT NULL DEFAULT 1
    )""")
    db.commit()
except Exception:
    logger.exception("Could not create tts_sticky table")

# Per-person voice/accent: (guild_id, user_id) -> key of TTS_VOICES. Only that person's messages use it.
_tts_user_lang = {}
try:
    db.execute("""CREATE TABLE IF NOT EXISTS tts_user_lang (
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        voice_key TEXT NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    )""")
    db.commit()
    for _g, _u, _k in db.execute("SELECT guild_id, user_id, voice_key FROM tts_user_lang").fetchall():
        _tts_user_lang[(int(_g), int(_u))] = _k
except Exception:
    logger.exception("Could not set up tts_user_lang")


def _tts_user_lang_set(guild_id, user_id, key):
    try:
        if key is None:
            _tts_user_lang.pop((guild_id, user_id), None)
            db.execute("DELETE FROM tts_user_lang WHERE guild_id=? AND user_id=?", (guild_id, user_id))
        else:
            _tts_user_lang[(guild_id, user_id)] = key
            db.execute(
                "INSERT INTO tts_user_lang(guild_id, user_id, voice_key) VALUES(?,?,?) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET voice_key=excluded.voice_key",
                (guild_id, user_id, key),
            )
        db.commit()
    except Exception:
        logger.exception("tts_user_lang save failed")


# ---- more TTS persistence: settings, nicknames, per-person speed, blocked people, pronunciations ----
_tts_saved_settings = {}   # guild_id -> settings loaded from the database
_tts_user_speed = {}       # (guild_id, user_id) -> voice speed 0.5-2.0 (missing = normal)
_tts_banned = set()        # {(guild_id, user_id)} people blocked from TTS
_tts_pronounce = {}        # guild_id -> {word (lowercase): how to say it}
_tts_now = {}              # guild_id -> text being spoken right now
_tts_last_item = {}        # guild_id -> last queue item that was spoken (for /replay)


def _tts_db_run(sql, params=()):
    try:
        db.execute(sql, params)
        db.commit()
    except Exception:
        logger.exception("TTS database write failed: %s", sql[:60])


try:
    db.execute("""CREATE TABLE IF NOT EXISTS tts_guild_settings (
        guild_id INTEGER PRIMARY KEY,
        data TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS tts_nicks (
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS tts_user_speed (
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        speed REAL NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS tts_banned (
        guild_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        PRIMARY KEY (guild_id, user_id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS tts_pronounce (
        guild_id INTEGER NOT NULL,
        word TEXT NOT NULL,
        say_as TEXT NOT NULL,
        PRIMARY KEY (guild_id, word)
    )""")
    db.commit()
    for _g, _d in db.execute("SELECT guild_id, data FROM tts_guild_settings").fetchall():
        try:
            _tts_saved_settings[int(_g)] = json.loads(_d)
        except Exception:
            pass
    for _g, _u, _n in db.execute("SELECT guild_id, user_id, name FROM tts_nicks").fetchall():
        _tts_nicks[(int(_g), int(_u))] = _n
    for _g, _u, _sp in db.execute("SELECT guild_id, user_id, speed FROM tts_user_speed").fetchall():
        _tts_user_speed[(int(_g), int(_u))] = float(_sp)
    for _g, _u in db.execute("SELECT guild_id, user_id FROM tts_banned").fetchall():
        _tts_banned.add((int(_g), int(_u)))
    for _g, _w, _a in db.execute("SELECT guild_id, word, say_as FROM tts_pronounce").fetchall():
        _tts_pronounce.setdefault(int(_g), {})[_w] = _a
except Exception:
    logger.exception("Could not set up the extra TTS tables")


try:
    db.execute("""CREATE TABLE IF NOT EXISTS tts_last_played (
        guild_id INTEGER PRIMARY KEY,
        message_id INTEGER NOT NULL
    )""")
    db.commit()
except Exception:
    logger.exception("Could not create tts_last_played")


def _tts_mark_played(guild_id, message_id):
    """Remember the newest chat message that was spoken. Only ever moves forward."""
    if not message_id:
        return
    _tts_db_run(
        "INSERT INTO tts_last_played(guild_id, message_id) VALUES(?,?) "
        "ON CONFLICT(guild_id) DO UPDATE SET message_id=MAX(message_id, excluded.message_id)",
        (int(guild_id), int(message_id)),
    )


def _tts_settings_save(guild_id):
    """Save this server's TTS settings (autojoin is deliberately never saved: it starts OFF every restart)."""
    st = _tts_settings.get(guild_id)
    if st is None:
        return
    try:
        payload = json.dumps({k: v for k, v in st.items() if k != "autojoin"})
    except Exception:
        logger.exception("TTS settings could not be saved")
        return
    _tts_db_run(
        "INSERT INTO tts_guild_settings(guild_id, data) VALUES(?,?) "
        "ON CONFLICT(guild_id) DO UPDATE SET data=excluded.data",
        (int(guild_id), payload),
    )


def _tts_nick_set(guild_id, user_id, name):
    """Only changes the name the VOICE says. Never touches the person's Discord name."""
    if name:
        _tts_nicks[(guild_id, user_id)] = name
        _tts_db_run(
            "INSERT INTO tts_nicks(guild_id, user_id, name) VALUES(?,?,?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET name=excluded.name",
            (guild_id, user_id, name),
        )
    else:
        _tts_nicks.pop((guild_id, user_id), None)
        _tts_db_run("DELETE FROM tts_nicks WHERE guild_id=? AND user_id=?", (guild_id, user_id))


def _tts_speed_set(guild_id, user_id, speed):
    if speed is None:
        _tts_user_speed.pop((guild_id, user_id), None)
        _tts_db_run("DELETE FROM tts_user_speed WHERE guild_id=? AND user_id=?", (guild_id, user_id))
    else:
        _tts_user_speed[(guild_id, user_id)] = float(speed)
        _tts_db_run(
            "INSERT INTO tts_user_speed(guild_id, user_id, speed) VALUES(?,?,?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET speed=excluded.speed",
            (guild_id, user_id, float(speed)),
        )


def _tts_ban_set(guild_id, user_id, banned):
    if banned:
        _tts_banned.add((guild_id, user_id))
        _tts_db_run("INSERT OR IGNORE INTO tts_banned(guild_id, user_id) VALUES(?,?)", (guild_id, user_id))
    else:
        _tts_banned.discard((guild_id, user_id))
        _tts_db_run("DELETE FROM tts_banned WHERE guild_id=? AND user_id=?", (guild_id, user_id))


def _tts_pronounce_set(guild_id, word, say_as):
    table = _tts_pronounce.setdefault(guild_id, {})
    if say_as:
        table[word] = say_as
        _tts_db_run(
            "INSERT INTO tts_pronounce(guild_id, word, say_as) VALUES(?,?,?) "
            "ON CONFLICT(guild_id, word) DO UPDATE SET say_as=excluded.say_as",
            (guild_id, word, say_as),
        )
    else:
        table.pop(word, None)
        _tts_db_run("DELETE FROM tts_pronounce WHERE guild_id=? AND word=?", (guild_id, word))


def _tts_apply_pronounce(guild_id, text):
    """Swap words for how this server wants them said (e.g. 'randomrng' -> 'galactic rot')."""
    table = _tts_pronounce.get(guild_id)
    if not table or not text:
        return text
    pat = re.compile(
        r"(?<![\w'])(" + "|".join(sorted(map(re.escape, table), key=len, reverse=True)) + r")(?![\w'])",
        re.I,
    )
    return pat.sub(lambda m: table.get(m.group(1).lower(), m.group(0)), text)


# ---- translation (server-wide /set target_lang) ----
_tts_translate_cache = {}


def _tts_target_langs():
    """code -> label for every language the voice can actually speak."""
    out = {}
    for key, (_ev, lang, _tld, label) in TTS_VOICES.items():
        if key in TTS_EDGE_ONLY:
            continue
        out.setdefault(lang, label.split("- ", 1)[-1])
    return out


def _tts_voice_for_lang(code):
    for key, (ev, lang, tld, _label) in TTS_VOICES.items():
        if key not in TTS_EDGE_ONLY and lang.lower() == str(code).lower():
            return ev, lang, tld
    return None


def _tts_translate_sync(text, target):
    from deep_translator import GoogleTranslator
    return GoogleTranslator(source="auto", target=target).translate(text)


async def _tts_translate(text, target):
    key = (target, text)
    if key in _tts_translate_cache:
        return _tts_translate_cache[key]
    try:
        out = await asyncio.wait_for(asyncio.to_thread(_tts_translate_sync, text, target), timeout=6)
    except Exception as e:
        logger.warning("TTS translate failed (%s): %s: %s", target, type(e).__name__, e)
        return text   # never stay silent: read the original instead
    out = (out or "").strip() or text
    if len(_tts_translate_cache) > 200:
        _tts_translate_cache.pop(next(iter(_tts_translate_cache)))
    _tts_translate_cache[key] = out
    return out


_tts_last_speaker = {}  # guild_id -> (user_id, time of their last read message)
_TTS_NAME_GAP = 120  # seconds of quiet after which a name is announced again


def _tts_needs_name(guild_id, user_id):
    """Say "<name> says" only when the speaker changes (or after a pause)."""
    now = time.time()
    last = _tts_last_speaker.get(guild_id)
    _tts_last_speaker[guild_id] = (user_id, now)
    return not (last and last[0] == user_id and now - last[1] < _TTS_NAME_GAP)


async def _tts_announce(channel, text):
    """Post a short text note in the voice channel's own chat (never spoken aloud)."""
    try:
        me = channel.guild.me
        if me is not None and not channel.permissions_for(me).send_messages:
            return
        await channel.send(f"🔊 {text}")
    except Exception:
        pass


def _tts_pack(text, guild_id, user_id, body=None, mid=None):
    """Queue item: the text, that person's own voice key (or None) and their personal speed."""
    return {
        "text": text,
        "key": _tts_user_lang.get((guild_id, user_id)),
        "speed": _tts_user_speed.get((guild_id, user_id)),
        "body": body if body is not None else text,   # the message without "name said" (used by /replay)
        "mid": mid,                                   # Discord message id (used to catch up after a restart)
    }


def _tts_apply_user_voice(settings, key):
    if not key or key not in TTS_VOICES:
        return settings
    edge_v, lang, tld, _label = TTS_VOICES[key]
    merged = dict(settings)
    merged["voice"], merged["language"], merged["tld"] = edge_v, lang, tld
    merged["engine"] = "edge" if key in TTS_EDGE_ONLY else "google"
    return merged


_tts_shutting_down = False  # True while the bot is stopping for an update/restart
_tts_manual_leave = set()  # guild_ids that explicitly left - do not auto-rejoin
_tts_rejoin_tasks = {}  # guild_id -> asyncio.Task


def _tts_sticky_save(guild_id, channel_id):
    try:
        db.execute(
            "INSERT INTO tts_sticky(guild_id, channel_id, active) VALUES(?,?,1) "
            "ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id, active=1",
            (int(guild_id), int(channel_id)),
        )
        db.commit()
    except Exception:
        logger.exception("tts_sticky save failed")


def _tts_sticky_clear(guild_id):
    try:
        db.execute("UPDATE tts_sticky SET active=0 WHERE guild_id=?", (int(guild_id),))
        db.commit()
    except Exception:
        logger.exception("tts_sticky clear failed")


def _tts_sticky_all_active():
    try:
        rows = db.execute("SELECT guild_id, channel_id FROM tts_sticky WHERE active=1").fetchall()
        return [(int(g), int(c)) for g, c in rows]
    except Exception:
        logger.exception("tts_sticky load failed")
        return []


async def _tts_connect_channel(guild, channel):
    """Connect or move into channel without ending sticky state."""
    voice = guild.voice_client
    if voice and voice.is_connected():
        if voice.channel and voice.channel.id == channel.id:
            return True
        try:
            await voice.move_to(channel)
            return True
        except Exception:
            try:
                await voice.disconnect(force=True)
            except Exception:
                pass
    try:
        await channel.connect(timeout=30, reconnect=True, self_deaf=False, self_mute=False)
        return True
    except Exception:
        logger.exception("TTS connect failed guild=%s channel=%s", guild.id, channel.id)
        return False


TTS_CATCHUP_MAX_MESSAGES = 15
TTS_CATCHUP_MAX_AGE_MIN = 5


async def _tts_catch_up(guild, channel_id):
    """After a restart/disconnect, read the chat that was typed while the bot was away (newest 5 minutes only)."""
    try:
        row = db.execute("SELECT message_id FROM tts_last_played WHERE guild_id=?", (guild.id,)).fetchone()
        if not row:
            return
        last_id = int(row[0])
        cutoff = discord.utils.utcnow() - timedelta(minutes=TTS_CATCHUP_MAX_AGE_MIN)
        st = tts_get_settings(guild.id)
        channel_ids = {channel_id}
        if st.get("text_channel_id"):
            channel_ids.add(st["text_channel_id"])
        missed = []
        for cid in channel_ids:
            ch = guild.get_channel(cid)
            if ch is None or not hasattr(ch, "history"):
                continue
            try:
                async for m in ch.history(limit=TTS_CATCHUP_MAX_MESSAGES, after=discord.Object(id=last_id)):
                    if m.created_at >= cutoff:
                        missed.append(m)
            except Exception as e:
                logger.warning("TTS catch-up could not read %s: %s: %s", cid, type(e).__name__, e)
        missed.sort(key=lambda m: m.id)
        for m in missed[-TTS_CATCHUP_MAX_MESSAGES:]:
            _tts_queue_message(m)   # same filters as live messages (bots, bans, prefix, required voice...)
        if missed:
            logger.info("TTS catch-up: queued up to %s missed message(s) in guild %s", len(missed), guild.id)
    except Exception:
        logger.exception("TTS catch-up failed guild=%s", guild.id)


async def _tts_rejoin_loop(guild_id, channel_id):
    """Keep trying to sit in the sticky channel until leave or success."""
    delay = 2
    try:
        while guild_id not in _tts_manual_leave:
            guild = bot.get_guild(guild_id)
            if guild is None:
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            channel = guild.get_channel(channel_id)
            if channel is None:
                try:
                    channel = await bot.fetch_channel(channel_id)
                except Exception:
                    channel = None
            if channel is None:
                logger.warning("TTS sticky channel %s missing in guild %s", channel_id, guild_id)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            if guild_id in _tts_joining:
                await asyncio.sleep(1)
                continue
            voice = guild.voice_client
            if voice and voice.is_connected() and voice.channel and voice.channel.id == channel_id:
                _tts_ensure_session(guild, channel_id)
                return
            ok = await _tts_connect_channel(guild, channel)
            if ok:
                _tts_ensure_session(guild, channel_id)
                logger.info("TTS re-joined sticky channel %s in guild %s", channel_id, guild_id)
                asyncio.create_task(_tts_catch_up(guild, channel_id))
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("TTS rejoin loop crashed guild=%s", guild_id)
    finally:
        _tts_rejoin_tasks.pop(guild_id, None)


def _tts_schedule_rejoin(guild_id, channel_id):
    if guild_id in _tts_manual_leave:
        return
    existing = _tts_rejoin_tasks.get(guild_id)
    if existing and not existing.done():
        return
    _tts_rejoin_tasks[guild_id] = asyncio.create_task(
        _tts_rejoin_loop(guild_id, channel_id), name=f"tts-rejoin-{guild_id}"
    )




_tts_ffmpeg_cached = None
_tts_ffmpeg_resolved = False

def tts_ffmpeg_path():
    global _tts_ffmpeg_cached, _tts_ffmpeg_resolved
    if _tts_ffmpeg_resolved:
        return _tts_ffmpeg_cached
    found = shutil.which("ffmpeg")
    if found:
        _tts_ffmpeg_cached = found
        _tts_ffmpeg_resolved = True
        return found
    try:
        import imageio_ffmpeg
        _tts_ffmpeg_cached = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        _tts_ffmpeg_cached = None
    _tts_ffmpeg_resolved = True
    return _tts_ffmpeg_cached


def _voice_try_import(module_name):
    """Return (ok, detail). Prefer a real import over find_spec — some hosts list
    packages in the UI but the module is not on the bot process sys.path yet."""
    try:
        __import__(module_name)
        return True, None
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        try:
            import importlib.util
            if importlib.util.find_spec(module_name) is not None:
                return False, f"found on path but import failed ({detail})"
        except Exception:
            pass
        return False, detail


def tts_opus_ready():
    """Make sure libopus is loaded (discord.py cannot send audio without it)."""
    try:
        if discord.opus.is_loaded():
            return True
    except Exception:
        pass
    import ctypes.util
    candidates = []
    found = ctypes.util.find_library("opus")
    if found:
        candidates.append(found)
    # Common system library names. Do NOT rely on pip packages named "libopus"/"opus"
    # — those rarely ship the real C library the host OS must provide.
    candidates += [
        "libopus.so.0", "libopus.so", "libopus-0.dll", "libopus.0.dylib",
        "opus", "/usr/lib/libopus.so.0", "/usr/lib/x86_64-linux-gnu/libopus.so.0",
        "/usr/lib64/libopus.so.0", "/lib/x86_64-linux-gnu/libopus.so.0",
    ]
    for name in candidates:
        try:
            discord.opus.load_opus(name)
            if discord.opus.is_loaded():
                logger.info("Loaded Opus library: %s", name)
                return True
        except Exception:
            continue
    return False


def tts_davey_problem():
    """davey 0.2+ with discord.py <= 2.7.1 gives SILENT voice (DAVE never becomes ready).
    Returns a human string if that combination is installed, else None."""
    try:
        from importlib.metadata import version
        dv = version("davey")
    except Exception:
        return None
    try:
        nums = [int(x) for x in re.findall(r"\d+", dv)[:3]]
        while len(nums) < 3:
            nums.append(0)
        dpy = tuple(discord.version_info[:3])
    except Exception:
        return None
    if tuple(nums) >= (0, 2, 0) and dpy <= (2, 7, 1):
        return (
            f"davey {dv} is too new for discord.py {discord.__version__} and makes the bot silent. "
            f"In your host Packages replace `davey` with `davey==0.1.7`, then restart."
        )
    return None


def tts_engine_status():
    """Which TTS engines can actually be imported right now."""
    has_gtts, gtts_err = _voice_try_import("gtts")
    has_edge, edge_err = _voice_try_import("edge_tts")
    return {
        "gtts": has_gtts,
        "gtts_error": gtts_err,
        "edge": has_edge,
        "edge_error": edge_err,
    }


def tts_diagnostics():
    """Plain facts about the voice stack, shown in /debug info and /debug test."""
    has_davey, _ = _voice_try_import("davey")
    has_nacl, _ = _voice_try_import("nacl")
    engines = tts_engine_status()
    info = {
        "discord.py": getattr(discord, "__version__", "?"),
        "dave_ok": has_davey
        and tuple(getattr(discord, "version_info", (0, 0, 0))[:2]) >= (2, 7)
        and tts_davey_problem() is None,
        "nacl": has_nacl,
        "opus": tts_opus_ready(),
        "ffmpeg": tts_ffmpeg_path(),
        "gtts": engines["gtts"],
        "edge_tts": engines["edge"],
    }
    return info


def tts_missing_requirements():
    """Hard requirements that block /join. Soft items (one TTS engine missing) are
    reported only when BOTH engines fail to import — either engine is enough to speak."""
    missing = []
    try:
        if tuple(discord.version_info[:2]) < (2, 7):
            missing.append(f"discord.py 2.7+ (you have {discord.__version__})")
    except Exception:
        pass
    _dv = tts_davey_problem()
    if _dv:
        missing.append("**davey version** - " + _dv)
    if not tts_opus_ready():
        missing.append(
            "libopus (system Opus library — remove pip packages named `libopus`/`opus` "
            "if present; the host OS must provide libopus0/opus)"
        )
    has_nacl, nacl_err = _voice_try_import("nacl")
    if not has_nacl:
        missing.append(f"PyNaCl (import failed: {nacl_err})" if nacl_err else "PyNaCl")
    has_davey, davey_err = _voice_try_import("davey")
    if not has_davey:
        missing.append(
            f"davey==0.1.7 (import failed: {davey_err})" if davey_err else "davey==0.1.7"
        )
    engines = tts_engine_status()
    if not engines["gtts"] and not engines["edge"]:
        # Only block when nothing can speak. Prefer gTTS; edge-tts is a full backup.
        bits = []
        if engines["gtts_error"]:
            bits.append(f"gTTS ({engines['gtts_error']})")
        else:
            bits.append("gTTS (not installed — add `gTTS` to Packages)")
        if engines["edge_error"]:
            bits.append(f"edge-tts ({engines['edge_error']})")
        else:
            bits.append("edge-tts (not installed — add `edge-tts` to Packages)")
        missing.append("TTS engine — need at least one of: " + "; ".join(bits))
    if tts_ffmpeg_path() is None:
        missing.append("ffmpeg / imageio-ffmpeg (add `imageio-ffmpeg` to Packages)")
    return missing


def tts_log_startup_diagnostics():
    """Print a clear voice-stack summary once at boot so host console shows what's wrong."""
    try:
        info = tts_diagnostics()
        engines = tts_engine_status()
        missing = tts_missing_requirements()
        logger.info(
            "Voice stack: discord.py=%s | nacl=%s | davey_ok=%s | opus=%s | ffmpeg=%s | gTTS=%s | edge-tts=%s",
            info.get("discord.py"),
            info.get("nacl"),
            info.get("dave_ok"),
            info.get("opus"),
            bool(info.get("ffmpeg")),
            engines["gtts"],
            engines["edge"],
        )
        if not engines["gtts"] and engines["gtts_error"]:
            logger.warning("gTTS import failed: %s", engines["gtts_error"])
        if not engines["edge"] and engines["edge_error"]:
            logger.warning("edge-tts import failed: %s", engines["edge_error"])
        if missing:
            logger.warning("Voice still blocked until fixed: %s", "; ".join(missing))
        else:
            logger.info("Voice requirements OK — TTS/music can connect.")
    except Exception:
        logger.exception("Voice startup diagnostics failed")


def tts_get_settings(guild_id):
    if guild_id not in _tts_settings:
        merged = dict(TTS_DEFAULTS)
        merged.update(_tts_saved_settings.get(guild_id, {}))
        merged["autojoin"] = False   # always OFF after a restart; turn on with /set autojoin
        _tts_settings[guild_id] = merged
    return _tts_settings[guild_id]


def _tts_clean_name(name):
    """Make a display name readable for a voice: no emoji, [tags], | bars or fancy symbols."""
    import unicodedata
    name = unicodedata.normalize("NFKC", str(name or ""))   # fancy letters (𝕭𝖎𝖝, ＢＩＸ) -> plain letters
    name = re.sub(r"[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E0-\U0001F1FF\uFE0F\u200d]+", " ", name)
    name = re.sub(r"[\[\(\{<][^\]\)\}>]*[\]\)\}>]", " ", name)      # [TAG] (tag) {tag}
    name = re.sub(r"[|/\\_~*`#@:;=+^<>]+", " ", name)
    name = re.sub(r"[^\w\s'.\-]", " ", name)                            # leftover symbols / fancy punctuation
    name = re.sub(r"\s+", " ", name).strip(" .-'")
    return name


def tts_spoken_name(guild_id, member):
    nick = _tts_nicks.get((guild_id, member.id))
    if nick:
        return nick
    for raw in (member.display_name, getattr(member, "global_name", None), member.name):
        cleaned = _tts_clean_name(raw)
        if len(cleaned) >= 2:
            return cleaned[:32]
    return "Someone"


def tts_limit_repeats(text, max_rep):
    if max_rep is None or max_rep <= 0:
        return text
    out, prev, count = [], None, 0
    for ch in text:
        if ch == prev:
            count += 1
            if count <= max_rep:
                out.append(ch)
        else:
            prev, count = ch, 1
            out.append(ch)
    return "".join(out)


_TTS_SLANG = {
    "lol": "L O L", "lmao": "L M A O", "lmfao": "L M F A O", "omg": "oh my god", "brb": "be right back",
    "idk": "I don't know", "idc": "I don't care", "ty": "thank you", "thx": "thanks", "np": "no problem",
    "ngl": "not gonna lie", "tbh": "to be honest", "imo": "in my opinion", "rn": "right now",
    "wyd": "what are you doing", "ig": "I guess", "smh": "shaking my head", "nvm": "never mind",
    "pls": "please", "plz": "please", "u": "you", "ur": "your", "gg": "good game", "wtf": "what the",
    "afk": "away from keyboard", "dm": "D M", "dms": "D Ms", "gn": "good night", "gm": "good morning",
    "bc": "because", "cuz": "because", "tho": "though", "ik": "I know", "ily": "I love you",
}
_TTS_SLANG_RE = re.compile(r"(?<![\w'])(" + "|".join(sorted(map(re.escape, _TTS_SLANG), key=len, reverse=True)) + r")(?![\w'])", re.I)


def _tts_expand_slang(text):
    return _TTS_SLANG_RE.sub(lambda m: _TTS_SLANG[m.group(1).lower()], text)


def tts_clean_text(text, settings=None):
    settings = settings or TTS_DEFAULTS
    if not text:
        return ""
    if DISCORD_GG_INVITE_PATTERN.search(text) or any(
        contains_blocked_phrase(text, word) for word in BLACKLISTED_WORDS
    ):
        return ""
    import unicodedata
    text = unicodedata.normalize("NFKC", text)   # fancy letters read as normal words
    text = re.sub(r"https?://\S+", " link ", text)
    text = re.sub(r"<a?:(\w+):\d+>", r"\1", text)
    text = re.sub(r"<@!?(\d+)>", " someone ", text)
    text = re.sub(r"<@&(\d+)>", " role ", text)
    text = re.sub(r"<#(\d+)>", " channel ", text)
    if settings.get("skip_emoji"):
        text = re.sub(
            r"[\U0001F300-\U0001FAFF\U00002700-\U000027BF\U0001F1E0-\U0001F1FF]+",
            " ",
            text,
        )
    text = re.sub(r"[*_~`|>#]+", " ", text)
    text = re.sub(r"([!?.,])\1{1,}", r"\1", text)  # "!!!!" / "????" -> one
    text = re.sub(r"\s+", " ", text).strip()
    text = tts_limit_repeats(text, settings.get("max_repeated", 3))
    text = _tts_expand_slang(text)
    try:
        limit = int(settings.get("msg_length") or TTS_MAX_CHARS)
    except Exception:
        limit = TTS_MAX_CHARS
    return text[:limit]


_tts_engine_info = {"engine": None, "gtts_error": None}
_tts_gtts_skip_until = 0.0  # only set after EVERY gTTS retry failed; kept short so Google comes back fast

# --- Google girl voice (gTTS = the Google Translate voice) -------------------------------------
# How it works now:
#   1. The message is cut into short natural pieces (sentences packed up to ~110 characters).
#   2. Every piece is fetched from Google AT THE SAME TIME (one request each, no slow
#      one-after-another downloads), and repeated pieces come straight from a cache.
#   3. Each piece is decoded on its own, trimmed of dead air, and joined with a tiny natural pause,
#      so it sounds like one smooth sentence instead of choppy clips.
#   4. If Google ever fails, a female edge-tts voice covers so the channel is never silent.
TTS_GOOGLE_CHUNK_CHARS = 100
TTS_GOOGLE_PARALLEL = 6
TTS_GOOGLE_TEMPO = 1.0     # 1.0 = Google's own speed (reference bot has speaking_rate None). Raise to 1.1 for faster.
TTS_EDGE_TEMPO = 1.0       # edge voices are already brisk
TTS_CACHE_MAX = 300        # remembered Google pieces (name announcements and repeated phrases are instant)
_tts_mp3_cache = {}        # (lang, tld, piece) -> mp3 bytes   (oldest dropped first)


def _tts_cache_get(key):
    data = _tts_mp3_cache.pop(key, None)
    if data is not None:
        _tts_mp3_cache[key] = data  # move to newest
    return data


def _tts_cache_put(key, data):
    _tts_mp3_cache.pop(key, None)
    _tts_mp3_cache[key] = data
    while len(_tts_mp3_cache) > TTS_CACHE_MAX:
        _tts_mp3_cache.pop(next(iter(_tts_mp3_cache)))


def _tts_split_pieces(text, limit=TTS_GOOGLE_CHUNK_CHARS):
    """Cut text into pieces <= limit chars. Sentences stay whole when they fit, short ones are packed
    together, long ones are cut at commas and then at spaces."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…。！？])\s+", text) if s.strip()]
    units = []
    for s in sentences:
        if len(s) <= limit:
            units.append(s)
            continue
        clauses = [c.strip() for c in re.split(r"(?<=[,;:，、])\s+", s) if c.strip()]
        for c in clauses:
            if len(c) <= limit:
                units.append(c)
                continue
            line = ""
            for word in c.split(" "):
                while len(word) > limit:           # one giant word (spam): hard cut
                    if line:
                        units.append(line)
                        line = ""
                    units.append(word[:limit])
                    word = word[limit:]
                if not line:
                    line = word
                elif len(line) + 1 + len(word) <= limit:
                    line += " " + word
                else:
                    units.append(line)
                    line = word
            if line:
                units.append(line)
    pieces, cur = [], ""
    for u in units:
        if not cur:
            cur = u
        elif len(cur) + 1 + len(u) <= limit:
            cur += " " + u
        else:
            pieces.append(cur)
            cur = u
    if cur:
        pieces.append(cur)
    return pieces


def _tts_piece_pause_ms(piece):
    end = piece.rstrip()[-1:]
    if end in ".!?…。！？":
        return 170
    if end in ",;:，、":
        return 110
    return 70


def _tts_gtts_fetch_sync(piece, lang, tld):
    """One Google request for one short piece -> mp3 bytes."""
    from gtts import gTTS
    buf = io.BytesIO()
    gTTS(
        text=piece,
        lang=lang,
        tld=tld,
        slow=False,
        lang_check=False,
        tokenizer_func=lambda t: [t],   # one request per piece (gTTS would otherwise split again)
        timeout=6,
    ).write_to_fp(buf)
    return buf.getvalue()


async def _tts_google_pieces(text, settings):
    """Fetch every piece from Google in parallel. Returns [(mp3_bytes, pause_ms), ...] or raises."""
    lang = settings.get("language", "en")
    tld = settings.get("tld", "com")
    pieces = _tts_split_pieces(text)
    if not pieces:
        raise RuntimeError("nothing to say")
    sem = asyncio.Semaphore(TTS_GOOGLE_PARALLEL)

    async def one(piece):
        key = (lang, tld, piece)
        cached = _tts_cache_get(key)
        if cached:
            return cached
        last = None
        async with sem:
            for attempt in (1, 2, 3):
                try:
                    data = await asyncio.wait_for(
                        asyncio.to_thread(_tts_gtts_fetch_sync, piece, lang, tld), timeout=7
                    )
                    if data and len(data) > 64:
                        _tts_cache_put(key, data)
                        return data
                    last = RuntimeError("empty audio")
                except Exception as e:
                    last = e
                    logger.warning("Google TTS attempt %s failed: %s: %s", attempt, type(e).__name__, e)
                await asyncio.sleep(0.1 * attempt)
        raise last or RuntimeError("Google TTS failed")

    results = await asyncio.gather(*(one(p) for p in pieces))
    return [(data, _tts_piece_pause_ms(p)) for data, p in zip(results, pieces)]


async def _tts_edge_pieces(text, settings):
    import edge_tts
    handle, path = None, None
    import tempfile
    handle, path = tempfile.mkstemp(suffix=".mp3")
    os.close(handle)
    try:
        voice = settings.get("voice") or "en-US-JennyNeural"
        communicate = edge_tts.Communicate(text, voice)
        await asyncio.wait_for(communicate.save(path), timeout=15)
        with open(path, "rb") as fh:
            data = fh.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if len(data) <= 64:
        raise RuntimeError("edge-tts wrote empty file")
    return [(data, 0)]


async def _tts_synthesize(text, settings):
    """Return (pieces, engine_name, tempo). pieces = [(mp3_bytes, pause_ms), ...].
    Google girl voice first (unless that person's voice is an edge-only one); female edge voice as backup."""
    global _tts_gtts_skip_until
    errors = []
    engines = tts_engine_status()
    has_gtts = engines["gtts"]
    has_edge = engines["edge"]
    prefer_edge = settings.get("engine") == "edge" and has_edge

    async def google():
        global _tts_gtts_skip_until
        if not has_gtts:
            err = engines.get("gtts_error") or "not installed"
            errors.append(f"gTTS unavailable ({err})")
            return None
        if time.time() < _tts_gtts_skip_until:
            errors.append("Google skipped (failed a moment ago)")
            return None
        try:
            pieces = await _tts_google_pieces(text, settings)
            _tts_engine_info.update(engine="Google girl (gTTS)", gtts_error=None)
            return pieces, "gTTS", TTS_GOOGLE_TEMPO
        except Exception as e:
            _tts_engine_info["gtts_error"] = f"{type(e).__name__}: {str(e)[:120]}"
            errors.append(f"gTTS: {type(e).__name__}: {e}")
            _tts_gtts_skip_until = time.time() + 15
            return None

    async def edge():
        if not has_edge:
            err = engines.get("edge_error") or "not installed"
            errors.append(f"edge-tts unavailable ({err})")
            return None
        try:
            pieces = await _tts_edge_pieces(text, settings)
            _tts_engine_info["engine"] = "edge-tts" + ("" if prefer_edge else " (backup)")
            return pieces, "edge-tts", TTS_EDGE_TEMPO
        except Exception as e:
            logger.exception("edge-tts failed")
            errors.append(f"edge-tts: {type(e).__name__}: {e}")
            return None

    for engine in ((edge, google) if prefer_edge else (google, edge)):
        got = await engine()
        if got:
            return got
    raise RuntimeError(" | ".join(errors) if errors else "TTS engine failed")


_tts_last_peak = {}  # guild_id -> peak (0-32767) of the last clip we played
_tts_joining = set()  # guild_ids currently inside tts_join (rejoin loop waits)
_TTS_FRAME = 3840  # 20ms of 48kHz stereo s16le


# Voice polish. Google's voice is boxy/"phone-like" (nearly all its energy sits at 300-1000 Hz), so we
# cut the rumble and the boxy low-mids and lift the clarity range where consonants live.
TTS_VOICE_EQ = ""   # "" = raw Google voice, exactly like the reference bot. (Old crisp EQ is kept below in TTS_VOICE_EQ_CRISP.)
TTS_VOICE_EQ_CRISP = (
    "highpass=f=95,"
    "equalizer=f=140:t=q:w=0.9:g=-2.5,"
    "equalizer=f=450:t=q:w=1.0:g=-3,"
    "equalizer=f=2800:t=q:w=0.9:g=4,"
    "equalizer=f=4800:t=q:w=1.0:g=4.5,"
    "treble=g=3:f=7000"
)
TTS_NORMALIZE = False  # False = play Google's own volume (matches the reference). True = level every clip to a steady loudness.


async def _tts_decode_pcm(data, tempo=1.0):
    """Decode mp3 bytes to raw s16le / 48kHz / stereo PCM in memory, with silence trimmed off both ends."""
    exe = tts_ffmpeg_path()
    if not exe:
        raise RuntimeError("ffmpeg not found. Add the imageio-ffmpeg package on the host.")
    trim = "silenceremove=start_periods=1:start_threshold=-48dB:detection=peak"
    parts = []
    if abs(tempo - 1.0) > 0.001:
        parts.append(f"atempo={tempo:.3f}")
    if TTS_VOICE_EQ:
        parts.append(TTS_VOICE_EQ)
    parts += [trim, "areverse", trim, "areverse"]
    chain = ",".join(parts)
    proc = await asyncio.create_subprocess_exec(
        exe, "-nostdin", "-loglevel", "error", "-i", "pipe:0",
        "-vn", "-af", chain,
        "-f", "s16le", "-ac", "2", "-ar", "48000", "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(input=data), timeout=40)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        raise RuntimeError("ffmpeg decode timed out")
    if proc.returncode != 0 or not out:
        raise RuntimeError("ffmpeg decode failed: " + (err or b"").decode("utf-8", "ignore")[:200])
    return out


def _tts_pcm_peak(pcm):
    from array import array
    import sys
    usable = len(pcm) - (len(pcm) % 2)
    arr = array("h")
    arr.frombytes(pcm[:usable])
    if sys.byteorder == "big":
        arr.byteswap()
    if not arr:
        return 0
    return max(max(arr), -min(arr))


def _tts_normalize_pcm(pcm, target_rms=0.20, ceiling=0.85, knee=0.50, max_gain=12.0):
    """Level the clip to a steady speech loudness, then round off the peaks with a soft limiter.
    (The old version stretched every clip until its single loudest sample hit 85% and let the rest
    flat-top, which is what made the voice crackle/clip.)"""
    import math
    from array import array
    import sys
    usable = len(pcm) - (len(pcm) % 2)
    arr = array("h")
    arr.frombytes(pcm[:usable])
    if sys.byteorder == "big":
        arr.byteswap()
    if not arr:
        return pcm
    gate = 0.01 * 32767              # only measure the speech, not the gaps
    total, count = 0.0, 0
    for x in arr[::3]:
        if x > gate or x < -gate:
            total += x * x
            count += 1
    if count == 0:
        return pcm
    rms = math.sqrt(total / count) / 32767.0
    gain = max(0.25, min(max_gain, target_rms / rms))
    span = ceiling - knee
    tanh = math.tanh
    out = array("h", bytes(len(arr) * 2))
    for i, x in enumerate(arr):
        v = x * gain / 32767.0
        a = -v if v < 0 else v
        if a > knee:
            a = knee + span * tanh((a - knee) / span)
        out[i] = int((-a if v < 0 else a) * 32767)
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def _tts_pad_pcm(pcm):
    """Add silence at both ends so Discord never clips the first/last syllable."""
    lead = b"\x00" * (_TTS_FRAME * 1)    # ~20ms (speech starts almost instantly)
    tail = b"\x00" * (_TTS_FRAME * 3)    # ~60ms
    body = pcm[: len(pcm) - (len(pcm) % _TTS_FRAME)]
    rest = pcm[len(body):]
    if rest:
        body += rest + b"\x00" * (_TTS_FRAME - len(rest))
    return lead + body + tail


_tts_self_reconnect = set()  # guild_ids where WE are deliberately reconnecting voice
_tts_dave_retry_at = {}  # guild_id -> loop time of last forced reconnect


def _tts_dave_ready(voice):
    """True/False for the DAVE session, None when no DAVE session exists."""
    conn = getattr(voice, "_connection", None)
    sess = getattr(conn, "dave_session", None)
    if sess is None:
        return None
    try:
        return bool(getattr(sess, "ready", True))
    except Exception:
        return None


async def _tts_wait_dave(voice, timeout):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        state = _tts_dave_ready(voice)
        if state is None or state:
            return True
        await asyncio.sleep(0.25)
    return False


_tts_dave_checked = {}  # guild_id -> id() of the voice client we already waited on


async def _tts_ensure_dave(guild, voice):
    """Give the encryption session a brief moment ONCE per connection; never block later clips."""
    if _tts_dave_checked.get(guild.id) == id(voice):
        return voice
    _tts_dave_checked[guild.id] = id(voice)
    if not await _tts_wait_dave(voice, 2.0):
        logger.warning("TTS: DAVE not reported ready in guild %s (playing anyway)", guild.id)
    return voice


async def _tts_prepare(guild, item):
    """Turn a queue item into ready-to-play PCM (runs while the previous clip is still playing)."""
    if isinstance(item, dict):
        text, user_key = item.get("text") or "", item.get("key")
        speed = item.get("speed") or 1.0
    else:
        text, user_key, speed = str(item), None, 1.0
    if not text:
        return None
    base_settings = tts_get_settings(guild.id)
    settings = _tts_apply_user_voice(base_settings, user_key)
    target = base_settings.get("target_lang")
    if target:
        text = await _tts_translate(text, target)
        v = _tts_voice_for_lang(target)
        if v and str(settings.get("language", "")).lower() != str(target).lower():
            settings = dict(settings)   # speak the translation with a voice that matches its language
            settings["voice"], settings["language"], settings["tld"] = v
            settings["engine"] = "google"
    pieces, engine, tempo = await _tts_synthesize(text, settings)
    tempo = max(0.5, min(2.0, tempo * float(speed)))
    decoded = await asyncio.gather(*(_tts_decode_pcm(data, tempo) for data, _pause in pieces))
    parts = []
    for (_data, pause_ms), chunk in zip(pieces, decoded):
        chunk = chunk[: len(chunk) - (len(chunk) % 4)]
        if not chunk:
            continue
        parts.append(chunk)
        if pause_ms:
            parts.append(b"\x00" * (int(48000 * pause_ms / 1000) * 4))
    pcm = b"".join(parts)
    if len(pcm) < _TTS_FRAME * 5:
        raise RuntimeError("decoded audio is empty/too short")
    peak = await asyncio.to_thread(_tts_pcm_peak, pcm)
    _tts_last_peak[guild.id] = peak
    if peak < 40:
        raise RuntimeError(f"synthesized audio is silent (peak {peak}); TTS engine returned no sound")
    if TTS_NORMALIZE:
        pcm = await asyncio.to_thread(_tts_normalize_pcm, pcm)
    return {"pcm": _tts_pad_pcm(pcm), "engine": engine, "peak": peak, "text": text, "item": item}


async def _tts_player(guild, queue, skip_event):
    loop = asyncio.get_running_loop()
    pending = None  # look-ahead: next clip is built while the current one plays
    try:
        while True:
            if pending is None:
                item = await queue.get()
                pending = asyncio.create_task(_tts_prepare(guild, item))
            current, pending = pending, None
            voice = guild.voice_client
            try:
                ready = await current
                if ready is None:
                    continue
                if _music_blocks_tts(guild.id):
                    continue   # music is playing: stay quiet, never talk over it
                waited = 0.0
                while (voice is None or not voice.is_connected()) and waited < 15:
                    await asyncio.sleep(0.25)
                    waited += 0.25
                    voice = guild.voice_client
                if voice is None or not voice.is_connected():
                    raise RuntimeError("not connected to voice when trying to speak")
                voice = await _tts_ensure_dave(guild, voice)
                if voice.is_playing():
                    voice.stop()
                    await asyncio.sleep(0.1)

                done = asyncio.Event()
                skip_event.clear()

                def finished(error):
                    if error:
                        logger.error("TTS playback error: %s", error)
                        _tts_last_error[guild.id] = f"playback: {error}"
                    loop.call_soon_threadsafe(done.set)

                pcm = ready["pcm"]
                seconds = len(pcm) / (_TTS_FRAME * 50)
                _tts_now[guild.id] = ready["text"]
                if isinstance(ready.get("item"), dict):
                    _tts_last_item[guild.id] = ready["item"]
                    _tts_mark_played(guild.id, ready["item"].get("mid"))
                voice.play(discord.PCMAudio(io.BytesIO(pcm)), after=finished)
                logger.info("TTS [%s] guild=%s %.1fs peak=%s text=%s",
                            ready["engine"], guild.id, seconds, ready["peak"], ready["text"][:80])

                deadline = loop.time() + seconds + 10
                while not done.is_set() and loop.time() < deadline:
                    if pending is None and not queue.empty():
                        pending = asyncio.create_task(_tts_prepare(guild, queue.get_nowait()))
                    try:
                        await asyncio.wait_for(skip_event.wait(), timeout=0.1)
                        if voice.is_playing():
                            voice.stop()
                        skip_event.clear()
                        break
                    except asyncio.TimeoutError:
                        continue
                try:
                    await asyncio.wait_for(done.wait(), timeout=2)
                except asyncio.TimeoutError:
                    if voice.is_playing():
                        voice.stop()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.exception("TTS failed")
                _tts_last_error[guild.id] = f"{type(e).__name__}: {e}"
                try:
                    if voice and voice.is_playing():
                        voice.stop()
                except Exception:
                    pass
            finally:
                _tts_now.pop(guild.id, None)
    finally:
        if pending is not None:
            pending.cancel()


def _tts_end_session(guild_id):
    session = _tts_sessions.pop(guild_id, None)
    if not session:
        return
    try:
        session["skip"].set()
    except Exception:
        pass
    try:
        session["task"].cancel()
    except Exception:
        pass


def _tts_can_use(member, settings):
    role_id = settings.get("required_role_id")
    if role_id is None:
        return True
    return any(r.id == role_id for r in getattr(member, "roles", []))


def _tts_voice_label(settings):
    voice = settings.get("voice") or ""
    for key, (ev, _l, _t, label) in TTS_VOICES.items():
        if ev == voice:
            return label
    return voice or "English (US)"


def _tts_ensure_session(guild, channel_id):
    session = _tts_sessions.get(guild.id)
    if session:
        session["channel_id"] = channel_id
        task = session.get("task")
        if task is None or task.done():
            # Player died - restart it with the same queue
            skip_event = session.get("skip") or asyncio.Event()
            session["skip"] = skip_event
            session["task"] = asyncio.create_task(
                _tts_player(guild, session["queue"], skip_event),
                name=f"tts-{guild.id}",
            )
            logger.warning("TTS player restarted for guild %s", guild.id)
        return session
    queue = asyncio.Queue(maxsize=TTS_QUEUE_LIMIT)
    skip_event = asyncio.Event()
    task = asyncio.create_task(_tts_player(guild, queue, skip_event), name=f"tts-{guild.id}")
    session = {"queue": queue, "task": task, "skip": skip_event, "channel_id": channel_id}
    _tts_sessions[guild.id] = session
    return session


async def tts_join(member):
    if (member.guild.id, member.id) in _tts_banned:
        return False, "You're blocked from using TTS in this server."
    channel = member.voice.channel if member.voice else None
    if channel is None:
        return False, "Join a voice channel first, then try again."
    missing = tts_missing_requirements()
    if missing:
        return False, (
            "Voice isn't set up on the host yet. Missing:\n• "
            + "\n• ".join(missing)
            + "\n\nOn the host **Packages** tab keep exactly:\n"
            "`discord.py>=2.7`, `PyNaCl`, `davey==0.1.7`, `edge-tts`, `gTTS`, `imageio-ffmpeg`.\n"
            "Do **not** list pip packages named `libopus` or `opus` — those don't provide the C library. "
            "The host OS must supply system `libopus0` / `opus`.\n"
            "After changing Packages, fully **stop** then **start** the server (not just restart) "
            "and check the console for the `Voice stack:` log line."
        )
    guild = member.guild
    settings = tts_get_settings(guild.id)
    if not _tts_can_use(member, settings) and not is_staff_member(member):
        role = guild.get_role(settings["required_role_id"])
        need = role.mention if role else "the required role"
        return False, f"You need {need} to use TTS here."

    if guild.id in _music_sessions:
        _vc = guild.voice_client
        if not (_vc and _vc.is_connected() and _vc.channel and _vc.channel.id == channel.id):
            _where = _vc.channel.mention if _vc and _vc.channel else "a voice channel"
            return False, f"🎵 Music is playing in {_where}. Join that channel to turn on TTS there."
        _tts_manual_leave.discard(guild.id)
        _tts_sticky_save(guild.id, channel.id)
        _tts_ensure_session(guild, channel.id)
        return True, (f"✅ 🔊 TTS is on in {channel.mention}. I stay quiet while music plays "
                      f"and read chat again when the music stops.")

    # Stop the background rejoin loop so it cannot fight with this manual join
    _old = _tts_rejoin_tasks.pop(guild.id, None)
    if _old and not _old.done():
        _old.cancel()
    _tts_joining.add(guild.id)
    try:
        return await _tts_join_inner(member, channel, guild, settings)
    finally:
        _tts_joining.discard(guild.id)


async def _tts_join_inner(member, channel, guild, settings):
    voice = guild.voice_client
    if (
        voice and voice.is_connected() and voice.channel
        and voice.channel.id == channel.id and guild.id in _tts_sessions
    ):
        names = "on" if settings.get("say_names") else "off"
        return True, (
            f"✅ 🔊 Already in {channel.mention}. I'll keep reading everything sent in "
            f"{channel.mention} out loud.\n"
            f"Language: **{_tts_voice_label(settings)}** • Names: **{names}** • `/leave` to stop."
        )

    if voice and voice.is_connected() and voice.channel and voice.channel.id != channel.id:
        if any(not m.bot for m in voice.channel.members):
            return False, f"I'm already being used in {voice.channel.mention}."
        try:
            await voice.move_to(channel)
        except Exception as error:
            logger.exception("TTS move failed")
            return False, f"I couldn't move to that channel ({type(error).__name__})."
    else:
        permissions = channel.permissions_for(guild.me)
        if not (permissions.view_channel and permissions.connect and permissions.speak):
            return False, "I need **View Channel**, **Connect**, and **Speak** in that voice channel."
        try:
            if voice and voice.is_connected():
                await voice.disconnect(force=True)
            await channel.connect(timeout=30, reconnect=True, self_deaf=False, self_mute=False)
        except Exception as error:
            logger.exception("TTS could not connect to voice")
            if guild.voice_client:
                try:
                    await guild.voice_client.disconnect(force=True)
                except Exception:
                    pass
            return False, f"I couldn't connect to voice ({type(error).__name__}). Check the console."

    _tts_manual_leave.discard(guild.id)
    _tts_sticky_save(guild.id, channel.id)
    session = _tts_ensure_session(guild, channel.id)
    # Clear previous error and prove audio works
    _tts_last_error.pop(guild.id, None)
    # TTS is live as soon as the bot is in the channel; nothing is spoken on join.
    asyncio.create_task(_tts_announce(channel, "I joined, so I'm reading this voice channel's chat now."))
    names = "on" if settings.get("say_names") else "off"
    mine = _tts_user_lang.get((guild.id, member.id))
    voice_name = TTS_VOICES[mine][3] if mine in TTS_VOICES else _tts_voice_label(settings)
    return True, (
        f"✅ 🔊 Joined {channel.mention}. Just type in {channel.mention} and I'll read it out loud.\n"
        f"Your voice: **{voice_name}** • Names: **{names}** • `/set voice` to change yours • `/leave` to stop."
    )


async def tts_leave(member):
    guild = member.guild
    voice = guild.voice_client
    if voice is None or not voice.is_connected():
        _tts_end_session(guild.id)
        return False, "I'm not in a voice channel."
    channel = voice.channel
    in_same = member.voice and member.voice.channel and member.voice.channel.id == channel.id
    if not in_same and not is_staff_member(member):
        return False, "Join my voice channel to make me leave."
    ch_mention = channel.mention if channel else "the voice channel"
    if guild.id in _music_sessions:
        _tts_manual_leave.add(guild.id)
        _tts_sticky_clear(guild.id)
        _task = _tts_rejoin_tasks.pop(guild.id, None)
        if _task and not _task.done():
            _task.cancel()
        _tts_end_session(guild.id)
        return True, "✅ 🔇 TTS is off. The music keeps playing, use `/music stop` to end it."
    # Explicit leave - do not auto-rejoin until someone joins again
    _tts_manual_leave.add(guild.id)
    _tts_sticky_clear(guild.id)
    task = _tts_rejoin_tasks.pop(guild.id, None)
    if task and not task.done():
        task.cancel()
    _tts_end_session(guild.id)
    try:
        await voice.disconnect(force=True)
    except Exception:
        logger.exception("TTS leave disconnect failed")
    return True, (
        f"✅ 🔇 Left {ch_mention}. I won't read chat out loud anymore.\n"
        f"Use `/join` when you want me back."
    )


async def tts_skip(member):
    session = _tts_sessions.get(member.guild.id)
    voice = member.guild.voice_client
    if not session or voice is None or not voice.is_connected():
        return False, "Nothing is being read right now."
    if not (member.voice and member.voice.channel == voice.channel) and not is_staff_member(member):
        return False, "Join the voice channel (or be staff) to skip."
    session["skip"].set()
    return True, "⏭️ Skipped the current message."


async def tts_clear(member):
    session = _tts_sessions.get(member.guild.id)
    if not session:
        return False, "There is no TTS session active."
    if not is_staff_member(member):
        voice = member.guild.voice_client
        if not (voice and member.voice and member.voice.channel == voice.channel):
            return False, "Join the voice channel (or be staff) to clear the queue."
    q = session["queue"]
    cleared = 0
    while not q.empty():
        try:
            q.get_nowait()
            cleared += 1
        except asyncio.QueueEmpty:
            break
    session["skip"].set()
    return True, f"🗑️ Cleared **{cleared}** message(s) from the queue."


async def tts_say(member, text: str):
    text = (text or "").strip()
    if not text:
        return False, "What should I say?"
    if len(text) > TTS_MAX_CHARS:
        return False, f"Keep it under {TTS_MAX_CHARS} characters."
    guild = member.guild
    voice = guild.voice_client
    session = _tts_sessions.get(guild.id)
    if not session or voice is None or not voice.is_connected():
        return False, "I'm not in a voice channel. Use `/join` first."
    if _music_blocks_tts(guild.id):
        return False, "🎵 Music is playing, so TTS is paused until it stops."
    settings = tts_get_settings(guild.id)
    if (guild.id, member.id) in _tts_banned:
        return False, "You're blocked from using TTS in this server."
    if not _tts_can_use(member, settings) and not is_staff_member(member):
        return False, "You don't have the required role to use TTS."
    cleaned = tts_clean_text(text, settings)
    if not cleaned:
        return False, "That message can't be read (blocked content)."
    if session["queue"].full():
        return False, "The queue is full. Wait a bit or `/clear`."
    name = tts_spoken_name(guild.id, member) if (
        settings.get("say_names") and _tts_needs_name(guild.id, member.id)
    ) else None
    cleaned = _tts_apply_pronounce(guild.id, cleaned)
    spoken = f"{name} said {cleaned}" if name else cleaned
    session["queue"].put_nowait(_tts_pack(spoken, guild.id, member.id, body=cleaned))
    return True, f"📢 Queued: *{cleaned[:80]}{'…' if len(cleaned) > 80 else ''}*"


def _tts_voice_facts(guild):
    """Mute state + DAVE encryption state of the live voice connection."""
    facts = []
    try:
        from importlib.metadata import version as _ver
        facts.append(f"davey={_ver('davey')}")
    except Exception:
        facts.append("davey=NOT INSTALLED")
    me = guild.me
    vs = getattr(me, "voice", None)
    if vs is not None:
        facts.append(
            f"server-mute={vs.mute} self-mute={vs.self_mute} server-deaf={vs.deaf} suppressed={vs.suppress}"
        )
    voice = guild.voice_client
    conn = getattr(voice, "_connection", None)
    for obj, label in ((conn, "conn"), (voice, "vc")):
        if obj is None:
            continue
        for name in dir(obj):
            if "dave" not in name.lower():
                continue
            try:
                val = getattr(obj, name)
            except Exception:
                continue
            if callable(val):
                continue
            if name.lower().endswith("session") and val is not None:
                for sub in ("ready", "protocol_version", "epoch", "status"):
                    try:
                        sv = getattr(val, sub)
                        if not callable(sv):
                            facts.append(f"{label}.{name}.{sub}={sv}")
                    except Exception:
                        pass
            facts.append(f"{label}.{name}={str(val)[:40]}")
    return facts


async def tts_test(member):
    guild = member.guild
    voice = guild.voice_client
    session = _tts_sessions.get(guild.id)
    if not session or voice is None or not voice.is_connected():
        return False, "I'm not in a voice channel. Use `/join` first."
    if _music_blocks_tts(guild.id):
        return False, "🎵 Music is playing, so TTS is paused until it stops."
    diag = tts_diagnostics()
    _tts_last_error.pop(guild.id, None)
    _tts_last_peak.pop(guild.id, None)
    try:
        session["queue"].put_nowait(_tts_pack("Audio test. If you can hear this, text to speech is working.", guild.id, member.id))
    except asyncio.QueueFull:
        return False, "The queue is full. Try `/clear` first."
    for _ in range(90):
        await asyncio.sleep(0.5)
        if _tts_last_error.get(guild.id) or (guild.id in _tts_last_peak and not voice.is_playing()):
            break
    err = _tts_last_error.get(guild.id)
    peak = _tts_last_peak.get(guild.id)
    _eng = _tts_engine_info.get("engine") or "?"
    if _tts_engine_info.get("gtts_error"):
        _eng += f" (gTTS failed: {_tts_engine_info['gtts_error']})"
    report = (
        f"Voice engine: **{_eng}**\n"
        f"discord.py `{diag['discord.py']}` • DAVE {'ok' if diag['dave_ok'] else '**MISSING/too old**'} • "
        f"Opus {'ok' if diag['opus'] else '**NOT LOADED**'} • ffmpeg {'ok' if diag['ffmpeg'] else '**MISSING**'}"
    )
    facts = _tts_voice_facts(guild)
    logger.info("TTS voice facts guild=%s: %s", guild.id, facts)
    if facts:
        report += "\n`" + " | ".join(facts)[:900] + "`"
    if err:
        return False, f"❌ Audio test failed: `{err[:200]}`\n{report}"
    return True, (
        f"🔊 Test clip sent (loudness {peak}/32767). If you heard nothing, the problem is the "
        f"voice link (usually discord.py older than 2.7 / DAVE or Opus), not the TTS engine.\n{report}"
    )


def _tts_status_embed(guild):
    settings = tts_get_settings(guild.id)
    session = _tts_sessions.get(guild.id)
    voice = guild.voice_client
    role = guild.get_role(settings["required_role_id"]) if settings.get("required_role_id") else None
    text_ch = guild.get_channel(settings["text_channel_id"]) if settings.get("text_channel_id") else None
    err = _tts_last_error.get(guild.id)
    lines = [
        f"**Voice channel:** {voice.channel.mention if voice and voice.is_connected() else 'Not connected'}",
        f"**Speaking now:** {'yes' if voice and voice.is_playing() else 'no'}",
        f"**Queue:** {session['queue'].qsize() if session else 0} / {TTS_QUEUE_LIMIT}",
        f"**Language / voice:** {_tts_voice_label(settings)}",
        f"**Say names:** {'on' if settings.get('say_names') else 'off'}",
        f"**Required role:** {role.mention if role else 'none (everyone)'}",
        f"**Required prefix:** `{settings['required_prefix']}`" if settings.get("required_prefix") else "**Required prefix:** none",
        f"**Ignore bots:** {'on' if settings.get('bot_ignore') else 'off'}",
        f"**Skip emoji:** {'on' if settings.get('skip_emoji') else 'off'}",
        f"**Require voice:** {'on' if settings.get('require_voice') else 'off'}",
        f"**Translate to:** {settings['target_lang']}" if settings.get("target_lang") else "**Translate to:** off",
        f"**Extra text channel:** {text_ch.mention if text_ch else 'none'}",
        f"**ffmpeg:** `{tts_ffmpeg_path() or 'MISSING - add imageio-ffmpeg'}`",
    ]
    diag = tts_diagnostics()
    lines.append(f"**discord.py:** `{diag['discord.py']}` • **DAVE (davey):** {'ok' if diag['dave_ok'] else 'MISSING/too old'}")
    lines.append(f"**Opus:** {'loaded' if diag['opus'] else 'NOT LOADED'}")
    _dr = _tts_dave_ready(voice) if voice and voice.is_connected() else None
    lines.append(f"**Voice encryption ready:** {'n/a' if _dr is None else ('yes' if _dr else 'NO - audio will be silent')}")
    _eng = _tts_engine_info.get("engine")
    if _eng:
        extra = f" - gTTS failed: `{_tts_engine_info['gtts_error']}`" if _tts_engine_info.get("gtts_error") else ""
        lines.append(f"**Voice engine in use:** {_eng}{extra}")
    peak = _tts_last_peak.get(guild.id)
    if peak is not None:
        lines.append(f"**Last clip loudness:** {peak}/32767")
    if err:
        lines.append(f"**Last error:** `{err[:200]}`")
    embed = discord.Embed(
        title="RNG  /  TTS STATUS",
        description="\n".join(lines),
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  TTS")
    return embed


def _rs_opt(value, wrap=None):
    """Print a value the way the other bot's debug panel does: Some(x) / None."""
    if value is None:
        return "None"
    return f"Some({wrap(value) if wrap else value})"


def _tts_debug_embed(guild, user):
    st = tts_get_settings(guild.id)
    session = _tts_sessions.get(guild.id)
    voice = guild.voice_client
    connected = bool(voice and voice.is_connected() and voice.channel)
    vc = (f"Some(VoiceDebug {{ is_open: true, channel_id: ChannelId({voice.channel.id}) }})"
          if connected else "None")
    key = _tts_user_lang.get((guild.id, user.id))
    if key in TTS_VOICES:
        _ev, u_lang, u_tld, _label = TTS_VOICES[key]
    else:
        u_lang, u_tld = st.get("language", "en"), st.get("tld", "com")
    guild_mode = "edge-tts" if st.get("engine") == "edge" else "gTTS"
    user_mode = "edge-tts" if key in TTS_EDGE_ONLY else guild_mode
    speed = _tts_user_speed.get((guild.id, user.id))
    flags = " | ".join(name for name, on in (
        ("XSAID", st.get("say_names")), ("BOT_IGNORE", st.get("bot_ignore")),
        ("REQUIRE_VOICE", st.get("require_voice")), ("SKIP_EMOJI", st.get("skip_emoji")),
        ("AUTOJOIN", st.get("autojoin")),
    ) if on) or "(none)"
    nick = _tts_nicks.get((guild.id, user.id))
    try:
        msg_len = int(st.get("msg_length") or TTS_MAX_CHARS)
    except Exception:
        msg_len = TTS_MAX_CHARS
    diag = tts_diagnostics()
    peak = _tts_last_peak.get(guild.id)
    err = _tts_last_error.get(guild.id)
    lines = [
        f"Shard ID: `{guild.shard_id if guild.shard_id is not None else 0}`",
        f"Voice Connection: `{vc}`",
        f"Voice Engine: `{_tts_engine_info.get('engine') or 'not used yet'}`",
        "",
        "Server Data: `GuildRow { "
        f"channel: {_rs_opt(st.get('text_channel_id'), lambda v: f'ChannelId({v})')}, "
        f"required_role: {_rs_opt(st.get('required_role_id'), lambda v: f'RoleId({v})')}, "
        f"msg_length: {msg_len}, "
        f"repeated_chars: {_rs_opt(st.get('max_repeated') or None)}, "
        f"prefix: \"{PREFIX}\", "
        f"target_lang: {_rs_opt(st.get('target_lang'), lambda v: chr(34) + v + chr(34))}, "
        f"required_prefix: {_rs_opt(st.get('required_prefix'), lambda v: chr(34) + v + chr(34))}, "
        f"voice_mode: {guild_mode}, flags: {flags} }}`",
        f"User Data: `UserRow {{ bot_banned: {'true' if (guild.id, user.id) in _tts_banned else 'false'}, "
        f"voice_mode: {user_mode}, speaking_rate: {_rs_opt(speed)} }}`",
        f"Nickname Data: `NicknameRow {{ name: {_rs_opt(nick, lambda v: chr(34) + v + chr(34))} }}`",
        f"User Voice Data: `UserVoiceRow {{ user_id: Some(UserId({user.id})), mode: {user_mode}, "
        f"voice: Some(\"{u_lang}\"), tld: \"{u_tld}\", speaking_rate: {_rs_opt(speed)} }}`",
        f"Guild Voice Data: `GuildVoiceRow {{ guild_id: Some(GuildId({guild.id})), mode: {guild_mode}, "
        f"voice: \"{st.get('language', 'en')}\" }}`",
        "",
        f"Queue: `{session['queue'].qsize() if session else 0}/{TTS_QUEUE_LIMIT}` • "
        f"Speaking: `{'yes' if voice and voice.is_playing() else 'no'}`",
        f"discord.py: `{diag['discord.py']}` • DAVE: `{'ok' if diag['dave_ok'] else 'MISSING/too old'}` • "
        f"Opus: `{'ok' if diag['opus'] else 'NOT LOADED'}` • ffmpeg: `{'ok' if diag['ffmpeg'] else 'MISSING'}`",
        f"gTTS: `{'ok' if diag.get('gtts') else 'MISSING'}` • edge-tts: `{'ok' if diag.get('edge_tts') else 'MISSING'}` • "
        f"PyNaCl: `{'ok' if diag.get('nacl') else 'MISSING'}`",
        f"Blocked from TTS: `{sum(1 for g, _u in _tts_banned if g == guild.id)}` • "
        f"Custom pronunciations: `{len(_tts_pronounce.get(guild.id, {}))}`",
    ]
    hard = tts_missing_requirements()
    if hard:
        lines.append("Blocked: `" + "; ".join(hard)[:300] + "`")
    if peak is not None:
        lines.append(f"Last clip loudness: `{peak}/32767`")
    if err:
        lines.append(f"Last error: `{err[:200]}`")
    embed = discord.Embed(
        title="RNG  /  TTS DEBUG",
        description="\n".join(lines)[:4000],
        color=GALAXY_ACCENT,
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="RNG  ·  TTS")
    return embed


def _tts_embed(worked, text):
    return discord.Embed(
        description=text,
        color=SUCCESS_COLOR if worked else ERROR_COLOR,
        timestamp=discord.utils.utcnow(),
    )


def _tts_staff_only(member):
    return (is_staff_member(member) or member.guild_permissions.manage_guild
            or any(r.id == STAFF_TEAM_ROLE_ID for r in member.roles))


def _tts_manager_only(member):
    """Manager and above (Perm 5+). Owner, Discord administrators and special users also pass, like the other commands."""
    guild = getattr(member, "guild", None)
    return bool(
        member.id in SPECIAL_USERS
        or (guild is not None and member.id == guild.owner_id)
        or member.guild_permissions.administrator
        or has_staff_rank(member, 5)
    )


set_group = discord.app_commands.Group(
    name="set",
    description="Change your TTS voice and the server's TTS settings",
    guild_only=True,
)
debug_group = discord.app_commands.Group(
    name="debug",
    description="TTS debug tools",
    guild_only=True,
)


async def _tts_slash_safe(interaction: discord.Interaction, coro):
    """Always acknowledge the interaction, even if the handler crashes."""
    deferred = False
    try:
        if not interaction.response.is_done():
            await interaction.response.defer()
            deferred = True
    except Exception:
        pass
    try:
        ok, msg = await coro
        if ok and interaction.guild_id:
            _tts_settings_save(interaction.guild_id)   # keep settings through restarts
        embed = _tts_embed(ok, msg)
        if deferred or interaction.response.is_done():
            await interaction.followup.send(embed=embed)
        else:
            await interaction.response.send_message(embed=embed)
    except Exception as e:
        logger.exception("TTS slash command failed")
        err_embed = _tts_embed(False, f"Something went wrong: `{type(e).__name__}: {e}`")
        try:
            if deferred or interaction.response.is_done():
                await interaction.followup.send(embed=err_embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=err_embed, ephemeral=True)
        except Exception:
            pass


@bot.tree.command(name="join", description="Join your voice channel and read its chat out loud")
@discord.app_commands.guild_only()
async def tts_join_slash(interaction: discord.Interaction):
    await _tts_slash_safe(interaction, tts_join(interaction.user))


@bot.tree.command(name="leave", description="Stop reading and leave the voice channel")
@discord.app_commands.guild_only()
async def tts_leave_slash(interaction: discord.Interaction):
    await _tts_slash_safe(interaction, tts_leave(interaction.user))


@bot.tree.command(name="skip", description="Skip the message being read right now")
@discord.app_commands.guild_only()
async def tts_skip_slash(interaction: discord.Interaction):
    await _tts_slash_safe(interaction, tts_skip(interaction.user))


@bot.tree.command(name="clear", description="Clear the TTS message queue")
@discord.app_commands.guild_only()
async def tts_clear_slash(interaction: discord.Interaction):
    await _tts_slash_safe(interaction, tts_clear(interaction.user))


@bot.tree.command(name="say", description="Say something out loud in the voice channel")
@discord.app_commands.guild_only()
@discord.app_commands.describe(text="What the bot should read")
async def tts_say_slash(interaction: discord.Interaction, text: str):
    await _tts_slash_safe(interaction, tts_say(interaction.user, text))


@debug_group.command(name="test", description="Play a test clip and report what's wrong if it's silent")
async def tts_test_slash(interaction: discord.Interaction):
    await _tts_slash_safe(interaction, tts_test(interaction.user))


@debug_group.command(name="info", description="Show TTS debug info (shard, voice link, server/user data)")
async def tts_status_slash(interaction: discord.Interaction):
    # Answer Discord IMMEDIATELY so it never shows "did not respond"
    try:
        await interaction.response.defer()
    except Exception:
        try:
            await interaction.response.send_message("Loading status…", ephemeral=True)
        except Exception:
            return
    try:
        embed = _tts_debug_embed(interaction.guild, interaction.user)
        await interaction.followup.send(embed=embed)
    except Exception as e:
        logger.exception("TTS status failed")
        try:
            await interaction.followup.send(f"Status failed: `{type(e).__name__}: {e}`", ephemeral=True)
        except Exception:
            pass



def _tts_set_my_language(guild_id, user_id, raw, other=None):
    """Shared by slash + prefix. Changes ONLY one person's voice (yours, or `other` when staff picks someone)."""
    whose = f"{other.mention}'s" if other else "Your"
    their = "their" if other else "your"
    key = (raw or "").strip().lower().replace("_", "-")
    if key in ("", "show", "current"):
        mine = _tts_user_lang.get((guild_id, user_id))
        label = TTS_VOICES[mine][3] if mine in TTS_VOICES else "default (English US)"
        return True, f"🗣️ {whose} TTS voice is **{label}**. Use `/voices` to see the options."
    if key in ("reset", "default", "off", "none"):
        _tts_user_lang_set(guild_id, user_id, None)
        return True, f"🗣️ {whose} TTS voice is back to the default. This only affected {'them' if other else 'you'}."
    if key not in TTS_VOICES:
        sample = ", ".join(list(TTS_VOICES.keys())[:12]) + ", …"
        return False, f"Unknown voice `{raw}`. Try: {sample}\nUse `/voices` for the full list."
    _tts_user_lang_set(guild_id, user_id, key)
    return True, (
        f"🗣️ {whose} TTS voice is now **{TTS_VOICES[key][3]}** (`{key}`). I'll still read English, just "
        f"with that accent - and only **{their}** messages change, nobody else's."
    )


def _tts_pick_target(interaction, user):
    """Returns (member, error). Anyone can edit themselves; only staff can pick someone else."""
    if user is None or user.id == interaction.user.id:
        return interaction.user, None
    if not _tts_staff_only(interaction.user):
        return None, "Only staff can change TTS settings for another person."
    if user.bot:
        return None, "Bots don't have TTS settings."
    return user, None


@set_group.command(name="voice", description="Change your voice accent (staff can pick another person)")
@discord.app_commands.describe(voice="Language code, e.g. en-us, en-uk, es, fr, ja - or 'reset'",
                               user="Staff only: set it for this person instead of yourself")
async def tts_language_slash(interaction: discord.Interaction, voice: str, user: discord.Member = None):
    async def _run():
        target, err = _tts_pick_target(interaction, user)
        if err:
            return False, err
        return _tts_set_my_language(interaction.guild_id, target.id, voice,
                                    other=target if target.id != interaction.user.id else None)
    await _tts_slash_safe(interaction, _run())


@tts_language_slash.autocomplete("voice")
async def tts_language_autocomplete(interaction: discord.Interaction, current: str):
    current = (current or "").lower()
    choices = []
    for key, (_, _, _, label) in TTS_VOICES.items():
        if current in key or current in label.lower():
            choices.append(discord.app_commands.Choice(name=f"{label} ({key})", value=key))
        if len(choices) >= 25:
            break
    if not choices:
        choices = [
            discord.app_commands.Choice(name=f"{label} ({key})", value=key)
            for key, (_, _, _, label) in list(TTS_VOICES.items())[:25]
        ]
    return choices


@set_group.command(name="autojoin", description="Join voice channels automatically when someone joins")
@discord.app_commands.describe(enabled="Turn auto-join on or off")
@discord.app_commands.choices(enabled=[
    discord.app_commands.Choice(name="on", value="on"),
    discord.app_commands.Choice(name="off", value="off"),
])
async def tts_autojoin_slash(interaction: discord.Interaction, enabled: discord.app_commands.Choice[str]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        on = enabled.value == "on"
        tts_get_settings(interaction.guild_id)["autojoin"] = on
        return True, f"Auto-join is now **{'on' if on else 'off'}**."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="xsaid", description="Say who sent each message (\"Name said …\")")
@discord.app_commands.describe(enabled="Turn name announcements on or off")
@discord.app_commands.choices(enabled=[
    discord.app_commands.Choice(name="on", value="on"),
    discord.app_commands.Choice(name="off", value="off"),
])
async def tts_names_slash(interaction: discord.Interaction, enabled: discord.app_commands.Choice[str]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        on = enabled.value == "on"
        tts_get_settings(interaction.guild_id)["say_names"] = on
        return True, f"Names are now **{'on' if on else 'off'}**."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="required_role", description="Require a role to use TTS (leave empty to allow everyone)")
@discord.app_commands.describe(role="Required role, or omit to clear")
async def tts_role_slash(interaction: discord.Interaction, role: discord.Role = None):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        settings = tts_get_settings(interaction.guild_id)
        settings["required_role_id"] = role.id if role else None
        if role:
            return True, f"TTS now requires {role.mention}."
        return True, "TTS is open to everyone again."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="required_prefix", description="Only read messages that start with this prefix (empty = off)")
@discord.app_commands.describe(prefix="Prefix text, or leave empty to disable")
async def tts_prefix_slash(interaction: discord.Interaction, prefix: str = None):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        settings = tts_get_settings(interaction.guild_id)
        cleaned = (prefix or "").strip() or None
        settings["required_prefix"] = cleaned
        if cleaned:
            return True, f"Only messages starting with `{cleaned}` will be read."
        return True, "Prefix filter disabled - all messages can be read."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="botignore", description="Ignore messages from bots and webhooks")
@discord.app_commands.describe(enabled="on = ignore bots, off = read bots too")
@discord.app_commands.choices(enabled=[
    discord.app_commands.Choice(name="on", value="on"),
    discord.app_commands.Choice(name="off", value="off"),
])
async def tts_botignore_slash(interaction: discord.Interaction, enabled: discord.app_commands.Choice[str]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        on = enabled.value == "on"
        tts_get_settings(interaction.guild_id)["bot_ignore"] = on
        return True, f"Bot ignore is **{'on' if on else 'off'}**."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="skip_emoji", description="Strip emoji from messages before reading")
@discord.app_commands.describe(enabled="on = skip emoji, off = try to read them")
@discord.app_commands.choices(enabled=[
    discord.app_commands.Choice(name="on", value="on"),
    discord.app_commands.Choice(name="off", value="off"),
])
async def tts_skip_emoji_slash(interaction: discord.Interaction, enabled: discord.app_commands.Choice[str]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        on = enabled.value == "on"
        tts_get_settings(interaction.guild_id)["skip_emoji"] = on
        return True, f"Skip emoji is **{'on' if on else 'off'}**."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="audience_ignore", description="Same as /set require_voice (only read people in the voice channel)")
@discord.app_commands.describe(enabled="on = must be in VC, off = anyone in the text chat")
@discord.app_commands.choices(enabled=[
    discord.app_commands.Choice(name="on", value="on"),
    discord.app_commands.Choice(name="off", value="off"),
])
async def tts_require_voice_slash(interaction: discord.Interaction, enabled: discord.app_commands.Choice[str]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        on = enabled.value == "on"
        tts_get_settings(interaction.guild_id)["require_voice"] = on
        return True, f"Require voice is **{'on' if on else 'off'}**."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="channel", description="Also read messages from a specific text channel (or clear)")
@discord.app_commands.describe(channel="Text channel to read, or omit to clear")
async def tts_setup_slash(interaction: discord.Interaction, channel: discord.TextChannel = None):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        settings = tts_get_settings(interaction.guild_id)
        settings["text_channel_id"] = channel.id if channel else None
        if channel:
            return True, f"I'll also read messages from {channel.mention} while in voice."
        return True, "Extra text channel cleared - only the voice channel chat is read."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="nick", description="Set how a name is spoken (\"Name said …\") - staff can pick another person")
@discord.app_commands.describe(name="Spoken name, or leave empty to reset to the display name",
                               user="Staff only: set it for this person instead of yourself")
async def tts_nick_slash(interaction: discord.Interaction, name: str = None, user: discord.Member = None):
    async def _run():
        target, err = _tts_pick_target(interaction, user)
        if err:
            return False, err
        other = target.id != interaction.user.id
        cleaned = (name or "").strip()
        if not cleaned:
            _tts_nick_set(interaction.guild_id, target.id, None)
            who = f"{target.mention}'s" if other else "Your"
            return True, f"{who} spoken name was reset to the display name. (Discord name was not changed.)"
        if len(cleaned) > 32:
            return False, "Keep the spoken name under 32 characters."
        _tts_nick_set(interaction.guild_id, target.id, cleaned)
        who = f"{target.mention}" if other else "you"
        return True, f"I'll call {who} **{cleaned}** when reading messages. Only the voice uses it; the Discord name stays the same."
    await _tts_slash_safe(interaction, _run())


@bot.tree.command(name="voices", description="List available TTS languages and accents")
@discord.app_commands.guild_only()
async def tts_voices_slash(interaction: discord.Interaction):
    try:
        if not interaction.response.is_done():
            await interaction.response.defer()
    except Exception:
        pass
    try:
        lines = [f"`{key}` - {label}" for key, (_, _, _, label) in TTS_VOICES.items()]
        embed = discord.Embed(
            title="RNG  /  TTS VOICES",
            description="Use `/set voice` to switch.\n\n" + "\n".join(lines),
            color=GALAXY_ACCENT,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_footer(text="RNG  ·  TTS")
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed)
        else:
            await interaction.response.send_message(embed=embed)
    except Exception as e:
        logger.exception("TTS voices failed")
        try:
            msg = _tts_embed(False, f"Failed: `{type(e).__name__}: {e}`")
            if interaction.response.is_done():
                await interaction.followup.send(embed=msg, ephemeral=True)
            else:
                await interaction.response.send_message(embed=msg, ephemeral=True)
        except Exception:
            pass


@set_group.command(name="server_voice", description="Staff: change the server's default voice/accent")
@discord.app_commands.describe(voice="Language code, e.g. en-us, en-uk, es, fr, ja")
async def tts_server_voice_slash(interaction: discord.Interaction, voice: str):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change the server voice."
        key = voice.strip().lower().replace("_", "-")
        if key not in TTS_VOICES:
            return False, f"Unknown voice `{voice}`. Use `/voices` for the list."
        edge_v, lang, tld, label = TTS_VOICES[key]
        st = tts_get_settings(interaction.guild_id)
        st["voice"], st["language"], st["tld"] = edge_v, lang, tld
        return True, f"🗣️ Server default voice is now **{label}**. People who used `/set voice` keep their own."
    await _tts_slash_safe(interaction, _run())


@tts_server_voice_slash.autocomplete("voice")
async def tts_server_voice_autocomplete(interaction: discord.Interaction, current: str):
    return await tts_language_autocomplete(interaction, current)


@set_group.command(name="msg_length", description="Staff: max characters read per message (10-250)")
@discord.app_commands.describe(length="Maximum characters per message")
async def tts_msg_length_slash(interaction: discord.Interaction, length: discord.app_commands.Range[int, 10, 250]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        tts_get_settings(interaction.guild_id)["msg_length"] = int(length)
        return True, f"Messages are now cut off after **{int(length)}** characters."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="repeated_chars", description="Staff: max repeated characters (0 = off)")
@discord.app_commands.describe(count="Allow this many of the same character in a row")
async def tts_repeated_chars_slash(interaction: discord.Interaction, count: discord.app_commands.Range[int, 0, 20]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        tts_get_settings(interaction.guild_id)["max_repeated"] = int(count)
        return True, "Repeated-character limit is **off**." if count == 0 else f"Repeated characters are limited to **{int(count)}** in a row."
    await _tts_slash_safe(interaction, _run())


@bot.tree.command(name="channel", description="Shows the current setup channel")
@discord.app_commands.guild_only()
async def tts_channel_slash(interaction: discord.Interaction):
    async def _run():
        st = tts_get_settings(interaction.guild_id)
        cid = st.get("text_channel_id")
        voice = interaction.guild.voice_client
        parts = []
        if voice and voice.is_connected() and voice.channel:
            parts.append(f"I read the chat of {voice.channel.mention}.")
        if cid:
            parts.append(f"I also read <#{cid}>.")
        if not parts:
            parts.append("No channel is set up. Use `/join`, or `/set channel` (staff).")
        return True, " ".join(parts)
    await _tts_slash_safe(interaction, _run())


@bot.tree.command(name="settings", description="Show all TTS settings (same as /debug info)")
@discord.app_commands.guild_only()
async def tts_settings_slash(interaction: discord.Interaction):
    try:
        if not interaction.response.is_done():
            await interaction.response.defer()
    except Exception:
        pass
    try:
        embed = _tts_status_embed(interaction.guild)
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed)
        else:
            await interaction.response.send_message(embed=embed)
    except Exception as e:
        logger.exception("TTS settings failed")
        err = _tts_embed(False, f"Settings failed: `{type(e).__name__}: {e}`")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(embed=err, ephemeral=True)
            else:
                await interaction.response.send_message(embed=err, ephemeral=True)
        except Exception:
            pass


@bot.tree.command(name="help", description="Show Random RNG Game TTS commands")
@discord.app_commands.guild_only()
async def tts_help_slash(interaction: discord.Interaction):
    try:
        if not interaction.response.is_done():
            await interaction.response.defer()
    except Exception:
        pass
    try:
        embed = discord.Embed(
            title="RNG  /  TTS HELP",
            description=(
                "**Main**\n"
                "`/join` - Join your voice channel and read its chat\n"
                "`/leave` - Leave and stop\n"
                "`/skip` - Skip the current message\n"
                "`/clear` - Clear the message queue\n"
                "`/say <text>` - Queue a custom line\n"
                "`/channel` - Shows the current setup channel\n"
                "`/settings` - Shows the current settings\n"
                "`/voices` - List the available voices/accents\n\n"
                "**Personal**\n"
                "`/set voice` - Pick YOUR accent (only changes your messages)\n"
                "`/set nick` - How your name is spoken (your Discord name is never changed)\n"
                "`/set speed` - How fast YOUR voice talks (0.5-2.0)\n"
                "`/queue` - See what's being read and what's waiting\n"
                "`/replay` - Read the last message again\n"
                "`/set pronunciations` - See how special words are said\n\n"
                "**Staff settings**\n"
                "`/set server_voice` · `/set autojoin` · `/set xsaid` · `/set botignore`\n"
                "`/set skip_emoji` · `/set audience_ignore` · `/set required_role`\n"
                "`/set required_prefix` · `/set msg_length` · `/set repeated_chars` · `/set channel`\n"
                "`/set require_voice` · `/set target_lang` · `/set pronounce`\n"
                "`/tts ban` · `/tts unban` · `/tts banned`\n\n"
                "**Debug**\n"
                "`/debug info` - Debug panel (shard, voice link, server + your data)\n"
                "`/debug test` - Play a test clip and show what's wrong if silent"
            ),
            color=GALAXY_ACCENT,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_footer(text="RNG  ·  TTS")
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed)
        else:
            await interaction.response.send_message(embed=embed)
    except Exception as e:
        logger.exception("TTS help failed")
        try:
            msg = _tts_embed(False, f"Failed: `{type(e).__name__}: {e}`")
            if interaction.response.is_done():
                await interaction.followup.send(embed=msg, ephemeral=True)
            else:
                await interaction.response.send_message(embed=msg, ephemeral=True)
        except Exception:
            pass



# ============================ extra TTS commands ============================
@set_group.command(name="speed", description="Change how fast a voice talks (0.5 slow - 2.0 fast) - staff can pick another person")
@discord.app_commands.describe(rate="0.5 to 2.0. Use 1.0 to go back to normal",
                               user="Staff only: set it for this person instead of yourself")
async def tts_speed_slash(interaction: discord.Interaction, rate: discord.app_commands.Range[float, 0.5, 2.0],
                          user: discord.Member = None):
    async def _run():
        target, err = _tts_pick_target(interaction, user)
        if err:
            return False, err
        who = f"{target.mention}'s" if target.id != interaction.user.id else "Your"
        r = round(float(rate), 2)
        if abs(r - 1.0) < 0.001:
            _tts_speed_set(interaction.guild_id, target.id, None)
            return True, f"⏩ {who} voice speed is back to normal (1.0x)."
        _tts_speed_set(interaction.guild_id, target.id, r)
        return True, f"⏩ {who} voice speed is now **{r}x**."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="require_voice", description="Staff: only read messages from people who are in the voice channel")
@discord.app_commands.describe(enabled="on = must be in the voice channel, off = anyone in the text chat")
@discord.app_commands.choices(enabled=[
    discord.app_commands.Choice(name="on", value="on"),
    discord.app_commands.Choice(name="off", value="off"),
])
async def tts_require_voice_named_slash(interaction: discord.Interaction, enabled: discord.app_commands.Choice[str]):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        on = enabled.value == "on"
        tts_get_settings(interaction.guild_id)["require_voice"] = on
        return True, ("Now I only read people who are **in the voice channel**." if on
                      else "Now I read **anyone** typing in the chat.")
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="target_lang", description="Staff: translate every message into a language before reading (off = no translation)")
@discord.app_commands.describe(language="Language code like es, fr, ja, de - or 'off'")
async def tts_target_lang_slash(interaction: discord.Interaction, language: str):
    async def _run():
        import importlib.util
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change this setting."
        st = tts_get_settings(interaction.guild_id)
        raw = (language or "").strip()
        if raw.lower() in ("", "off", "none", "reset", "disable", "disabled"):
            st["target_lang"] = None
            return True, "🌐 Translation is **off**. Messages are read as written."
        langs = _tts_target_langs()
        match = next((c for c in langs if c.lower() == raw.lower().replace("_", "-")), None)
        if match is None:
            sample = ", ".join(sorted(langs)[:20])
            return False, f"I can't speak `{raw}`. Try one of: {sample}"
        if importlib.util.find_spec("deep_translator") is None:
            return False, ("Translation needs the `deep-translator` package. Add `deep-translator` to the host "
                           "packages, restart the bot, then run this again.")
        st["target_lang"] = match
        return True, f"🌐 Every message will now be translated to **{langs[match]}** (`{match}`) before it's read."
    await _tts_slash_safe(interaction, _run())


@tts_target_lang_slash.autocomplete("language")
async def tts_target_lang_autocomplete(interaction: discord.Interaction, current: str):
    current = (current or "").lower()
    out = [discord.app_commands.Choice(name="Off (no translation)", value="off")]
    for code, label in sorted(_tts_target_langs().items(), key=lambda kv: kv[1]):
        if not current or current in code.lower() or current in label.lower():
            out.append(discord.app_commands.Choice(name=f"{label} ({code})", value=code))
        if len(out) >= 25:
            break
    return out


@set_group.command(name="pronounce", description="Staff: teach me how to say a word (leave 'say_as' empty to remove it)")
@discord.app_commands.describe(word="The word as people type it", say_as="How it should be spoken (empty = remove)")
async def tts_pronounce_slash(interaction: discord.Interaction, word: str, say_as: str = None):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can change pronunciations."
        w = (word or "").strip().lower()
        if not re.fullmatch(r"[\w'\-\.]{1,30}", w):
            return False, "Give me a single word (letters/numbers, up to 30 characters)."
        table = _tts_pronounce.get(interaction.guild_id, {})
        spoken = re.sub(r"\s+", " ", (say_as or "")).strip()
        if not spoken:
            if w not in table:
                return False, f"`{w}` doesn't have a custom pronunciation."
            _tts_pronounce_set(interaction.guild_id, w, None)
            return True, f"🗑️ Removed the pronunciation for `{w}`."
        if len(spoken) > 60:
            return False, "Keep the pronunciation under 60 characters."
        if w not in table and len(table) >= 50:
            return False, "This server already has 50 pronunciations. Remove one first."
        _tts_pronounce_set(interaction.guild_id, w, spoken)
        return True, f"🔤 I'll say **{w}** as **{spoken}**."
    await _tts_slash_safe(interaction, _run())


@set_group.command(name="pronunciations", description="Show the custom pronunciations for this server")
async def tts_pronunciations_slash(interaction: discord.Interaction):
    async def _run():
        table = _tts_pronounce.get(interaction.guild_id, {})
        if not table:
            return True, "No custom pronunciations yet. Staff can add one with `/set pronounce`."
        rows = [f"`{w}` → {discord.utils.escape_markdown(a)}" for w, a in sorted(table.items())]
        return True, "🔤 **Custom pronunciations**\n" + "\n".join(rows)[:3800]
    await _tts_slash_safe(interaction, _run())


@bot.tree.command(name="queue", description="Show what's being read now and what's waiting")
@discord.app_commands.guild_only()
async def tts_queue_slash(interaction: discord.Interaction):
    async def _run():
        guild = interaction.guild
        session = _tts_sessions.get(guild.id)
        if not session:
            return False, "I'm not reading chat right now. Use `/join` first."

        def tidy(t):
            return discord.utils.escape_markdown(discord.utils.escape_mentions(str(t)))[:80]

        lines = []
        now = _tts_now.get(guild.id)
        if now:
            lines.append(f"🔊 **Now:** {tidy(now)}")
        items = list(session["queue"]._queue)
        for i, it in enumerate(items[:10], 1):
            lines.append(f"`{i}.` {tidy(it.get('text') if isinstance(it, dict) else it)}")
        if len(items) > 10:
            lines.append(f"…and **{len(items) - 10}** more")
        if not lines:
            return True, "Nothing is being read and the queue is empty."
        lines.append(f"\n{len(items)}/{TTS_QUEUE_LIMIT} waiting")
        return True, "\n".join(lines)
    await _tts_slash_safe(interaction, _run())


@bot.tree.command(name="replay", description="Read the last message again")
@discord.app_commands.guild_only()
async def tts_replay_slash(interaction: discord.Interaction):
    async def _run():
        member = interaction.user
        guild = interaction.guild
        session = _tts_sessions.get(guild.id)
        voice = guild.voice_client
        if not session or voice is None or not voice.is_connected():
            return False, "I'm not in a voice channel. Use `/join` first."
        if (guild.id, member.id) in _tts_banned:
            return False, "You're blocked from using TTS in this server."
        if not (member.voice and member.voice.channel == voice.channel) and not is_staff_member(member):
            return False, "Join the voice channel (or be staff) to replay."
        last = _tts_last_item.get(guild.id)
        if not last:
            return False, "There's nothing to replay yet."
        if session["queue"].full():
            return False, "The queue is full. Wait a bit or `/clear`."
        again = dict(last)
        again.pop("mid", None)
        again["text"] = last.get("body") or last.get("text") or ""
        if not again["text"]:
            return False, "There's nothing to replay yet."
        session["queue"].put_nowait(again)
        return True, "🔁 Replaying the last message."
    await _tts_slash_safe(interaction, _run())


tts_group = discord.app_commands.Group(
    name="tts",
    description="Managers and above: block people from TTS",
    guild_only=True,
)


@tts_group.command(name="ban", description="Managers+: stop a person's messages from being read and block them from /join and /say")
@discord.app_commands.describe(user="The person to block")
async def tts_ban_slash(interaction: discord.Interaction, user: discord.Member):
    async def _run():
        if not _tts_manager_only(interaction.user):
            return False, "Only managers and above can block people from TTS."
        if user.bot:
            return False, "Bots can't be blocked here. Use `/set botignore` instead."
        if user.id == interaction.user.id:
            return False, "You can't block yourself."
        if (effective_staff_rank(user) >= effective_staff_rank(interaction.user)
                and not interaction.user.guild_permissions.administrator
                and interaction.user.id != interaction.guild.owner_id
                and interaction.user.id not in SPECIAL_USERS):
            return False, "You can't block someone who has the same staff rank as you or higher."
        if (interaction.guild_id, user.id) in _tts_banned:
            return False, f"{user.mention} is already blocked."
        _tts_ban_set(interaction.guild_id, user.id, True)
        return True, f"🚫 {user.mention} is blocked from TTS. Their messages won't be read."
    await _tts_slash_safe(interaction, _run())


@tts_group.command(name="unban", description="Managers+: let a blocked person use TTS again")
@discord.app_commands.describe(user="The person to unblock")
async def tts_unban_slash(interaction: discord.Interaction, user: discord.User):
    async def _run():
        if not _tts_manager_only(interaction.user):
            return False, "Only managers and above can unblock people."
        if (interaction.guild_id, user.id) not in _tts_banned:
            return False, f"{user.mention} isn't blocked."
        _tts_ban_set(interaction.guild_id, user.id, False)
        return True, f"✅ {user.mention} can use TTS again."
    await _tts_slash_safe(interaction, _run())


@tts_group.command(name="userinfo", description="Staff: see one person's TTS settings")
@discord.app_commands.describe(user="Whose TTS settings to show")
async def tts_userinfo_slash(interaction: discord.Interaction, user: discord.Member):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can see this."
        k = (interaction.guild_id, user.id)
        v = _tts_user_lang.get(k)
        voice = TTS_VOICES[v][3] if v in TTS_VOICES else "default"
        nick = _tts_nicks.get(k) or "(display name)"
        spd = _tts_user_speed.get(k)
        spd = f"{spd}x" if spd else "1.0x (normal)"
        blocked = "yes 🚫" if k in _tts_banned else "no"
        return True, (f"🎙️ **TTS settings for {user.mention}**\n"
                      f"Voice: **{voice}**\nSpoken name: **{nick}**\nSpeed: **{spd}**\nBlocked: **{blocked}**")
    await _tts_slash_safe(interaction, _run())


@tts_group.command(name="reset", description="Staff: reset one person's voice, spoken name and speed")
@discord.app_commands.describe(user="Whose personal TTS settings to reset")
async def tts_reset_slash(interaction: discord.Interaction, user: discord.Member):
    async def _run():
        if not _tts_staff_only(interaction.user):
            return False, "Only staff can do this."
        _tts_user_lang_set(interaction.guild_id, user.id, None)
        _tts_nick_set(interaction.guild_id, user.id, None)
        _tts_speed_set(interaction.guild_id, user.id, None)
        return True, f"♻️ Reset {user.mention}'s voice, spoken name and speed to defaults."
    await _tts_slash_safe(interaction, _run())


@tts_group.command(name="banned", description="Managers+: list the people blocked from TTS")
async def tts_banned_slash(interaction: discord.Interaction):
    async def _run():
        if not _tts_manager_only(interaction.user):
            return False, "Only managers and above can see this list."
        ids = sorted(u for g, u in _tts_banned if g == interaction.guild_id)
        if not ids:
            return True, "Nobody is blocked from TTS."
        return True, "🚫 **Blocked from TTS**\n" + "\n".join(f"<@{u}> (`{u}`)" for u in ids[:40])
    await _tts_slash_safe(interaction, _run())



bot.tree.add_command(set_group)
bot.tree.add_command(debug_group)
bot.tree.add_command(tts_group)


@bot.command(name="tts")
@commands.guild_only()
@commands.cooldown(1, 5, commands.BucketType.user)
async def tts_prefix(ctx, *, rest: str = None):
    """TTS is slash-only now; this just points people to the slash commands."""
    await ctx.send(embed=_tts_embed(
        False,
        "TTS now uses slash commands only: `/join`, `/leave`, `/set voice`, `/help`.",
    ))


MEMBER_ALLOWED_COMMANDS.add("tts")


def _tts_queue_message(message):
    """Shared path used by the on_message listener."""
    if message.guild is None:
        return
    if _music_blocks_tts(message.guild.id):
        return   # music is playing: TTS stays quiet until it stops
    if message.author.id in COMMAND_BANNED_USER_IDS:
        return
    if bot.user and message.author.id == bot.user.id:
        return
    if (message.guild.id, message.author.id) in _tts_banned:
        return

    session = _tts_sessions.get(message.guild.id)
    voice = message.guild.voice_client
    joining = message.guild.id in _tts_joining
    if not session or (not joining and (voice is None or not voice.is_connected())):
        return

    settings = tts_get_settings(message.guild.id)
    allowed = set()
    if voice is not None and voice.channel is not None:
        allowed.add(voice.channel.id)
    if session.get("channel_id"):
        allowed.add(session["channel_id"])
    if settings.get("text_channel_id"):
        allowed.add(settings["text_channel_id"])
    if message.channel.id not in allowed:
        return

    if settings.get("bot_ignore") and message.author.bot:
        return
    content_raw = message.content or ""
    if content_raw.startswith(PREFIX) or re.match(r"\s*g\.(m|top)\b", content_raw, re.I):
        return
    if not _tts_can_use(message.author, settings) and not is_staff_member(message.author):
        return
    if settings.get("require_voice"):
        av = message.author.voice
        if not (av and av.channel and session.get("channel_id") == av.channel.id):
            return

    content = message.clean_content or content_raw
    prefix = settings.get("required_prefix")
    if prefix:
        if not content.startswith(prefix):
            return
        content = content[len(prefix):].lstrip()

    text = tts_clean_text(content, settings)
    if not text or session["queue"].full():
        return
    text = _tts_apply_pronounce(message.guild.id, text)
    if settings.get("say_names") and _tts_needs_name(message.guild.id, message.author.id):
        name = tts_clean_text(tts_spoken_name(message.guild.id, message.author), settings) or "Someone"
        spoken = f"{name} said {text}"
    else:
        spoken = text
    try:
        session["queue"].put_nowait(_tts_pack(spoken, message.guild.id, message.author.id, body=text, mid=message.id))
        logger.info("TTS queued guild=%s: %s", message.guild.id, spoken[:80])
    except asyncio.QueueFull:
        pass


async def _tts_message_listener(message):
    try:
        _tts_queue_message(message)
    except Exception:
        logger.exception("TTS message listener error")


async def _tts_autojoin_check(member, before, after):
    """A human joined a voice channel: hop in on our own so their chat gets read."""
    try:
        if member.bot or after.channel is None:
            return
        if before.channel is not None and before.channel.id == after.channel.id:
            return  # mute/deafen/etc, not a join
        guild = member.guild
        if guild.id in _music_sessions:
            return   # music is playing: don't pull the bot away
        settings = tts_get_settings(guild.id)
        if not settings.get("autojoin", False):
            return
        if guild.id in _tts_manual_leave or guild.id in _tts_joining or guild.id in _tts_self_reconnect:
            return
        if not _tts_can_use(member, settings) and not is_staff_member(member):
            return
        channel = after.channel
        voice = guild.voice_client
        if voice and voice.is_connected():
            current = voice.channel
            # Already somewhere with people in it -> stay put
            if current is None or any(not m.bot for m in current.members):
                return
            if current.id == channel.id:
                return
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.connect and perms.speak):
            return
        if tts_missing_requirements():
            return
        task = _tts_rejoin_tasks.pop(guild.id, None)
        if task and not task.done():
            task.cancel()
        _tts_joining.add(guild.id)
        _tts_ensure_session(guild, channel.id)  # so chat typed while we connect is queued, not lost
        try:
            if not await _tts_connect_channel(guild, channel):
                _tts_end_session(guild.id)
                return
            _tts_sticky_save(guild.id, channel.id)
            logger.info("TTS auto-joined %s in guild %s", channel.id, guild.id)
            asyncio.create_task(_tts_announce(channel, "I joined, so I'm reading this voice channel's chat now."))
        finally:
            _tts_joining.discard(guild.id)
    except Exception:
        logger.exception("TTS autojoin failed")


async def _tts_voice_listener(member, before, after):
    """Never stay disconnected while sticky is active.

    - /leave sets manual leave and clears sticky → stay out
    - Discord kick / move-out / network drop → auto-rejoin sticky channel
    - Host restart → on_ready restores sticky channels
    Other bot commands never disconnect TTS.
    """
    guild = member.guild
    if bot.user is None:
        return
    if _tts_shutting_down:
        return   # we are leaving voice on purpose for an update; sticky stays on so we rejoin after
    if member.id != bot.user.id:
        await _tts_autojoin_check(member, before, after)
        return
    if guild.id in _tts_self_reconnect:
        return
    # Bot moved to another channel - keep session pointed there
    if after.channel is not None:
        session = _tts_sessions.get(guild.id)
        if session:
            moved = session.get("channel_id") != after.channel.id
            session["channel_id"] = after.channel.id
            _tts_sticky_save(guild.id, after.channel.id)
            if moved:
                asyncio.create_task(_tts_announce(after.channel, "I moved here, so I'm reading this voice channel's chat now."))
        return
    # after.channel is None → bot left voice
    if guild.id in _tts_manual_leave:
        _tts_end_session(guild.id)
        return
    # Still sticky - schedule rejoin instead of giving up
    channel_id = None
    session = _tts_sessions.get(guild.id)
    if session:
        channel_id = session.get("channel_id")
    if channel_id is None:
        try:
            row = db.execute(
                "SELECT channel_id FROM tts_sticky WHERE guild_id=? AND active=1",
                (guild.id,),
            ).fetchone()
            if row:
                channel_id = int(row[0])
        except Exception:
            pass
    _tts_end_session(guild.id)  # stop player; connection is already gone
    if channel_id is not None:
        logger.info("TTS disconnected externally - rejoining channel %s guild %s", channel_id, guild.id)
        _tts_schedule_rejoin(guild.id, channel_id)




bot.add_listener(_tts_message_listener, "on_message")
bot.add_listener(_tts_voice_listener, "on_voice_state_update")

async def _tts_on_ready_restore():
    """After host restart / reconnect, sit back in every sticky TTS channel."""
    try:
        tts_opus_ready()   # voice needs Opus loaded before we connect
    except Exception:
        pass
    await asyncio.sleep(1)  # rejoin loop keeps retrying if the guilds are not cached yet
    _problem = tts_davey_problem()
    if _problem:
        logger.error("TTS VOICE WILL BE SILENT: %s", _problem)
        print("[TTS] WARNING: " + _problem, flush=True)
    for guild_id, channel_id in _tts_sticky_all_active():
        if guild_id in _tts_manual_leave:
            continue
        logger.info("TTS restore: guild=%s channel=%s", guild_id, channel_id)
        _tts_schedule_rejoin(guild_id, channel_id)
    try:  # pre-load engines while we reconnect so the first message is read instantly
        await asyncio.to_thread(lambda: (__import__("gtts"), tts_ffmpeg_path()))
        try:
            import edge_tts  # noqa: F401
        except Exception:
            pass
    except Exception:
        pass


bot.add_listener(_tts_on_ready_restore, "on_ready")




# #############################################################################
# NATIVE GIVEAWAYS  -  /giveaway create | end | reroll | cancel | list
#
#  /giveaway create  duration winners prize  [channel] [host] [description] [required_role]
#                    [bypass_role] [winner_role] [extra_entries] [require_boost] [min_server_days]
#                    [min_account_days] [ping_role] [dm_winners] [image] [thumbnail] [color] [end_color]
#  Prefix quick form:  +gcreate 1h 2 Nitro Classic     (duration, winners, prize)
#                      +gend <id>  +greroll <id> [count]  +gcancel <id>  +glist
#
#  * Members join with the 🎉 button (press again to leave). Everything is saved in the database,
#    so giveaways survive restarts and finish on time even if the bot was offline.
#  * If the prize reads like points ("5000 points", "10k coins") the winners are PAID
#    AUTOMATICALLY when it ends (and on reroll, the new winners are paid).
#  * extra_entries format:  @VIP:3, @Booster:5   (the member gets that many entries in total)
#  * Who can use it: staff roles + role GIVEAWAY_EXTRA_ROLE_ID (plus the server owner / special users).
# #############################################################################
GW_BUTTON_ID = "galaxy_gw:enter"
GW_MIN_SECONDS = 10
GW_MAX_SECONDS = 90 * 86400
GW_DEFAULT_COLOR = 0x8A63FF
GW_END_COLOR = 0x4B4658

db.execute("""CREATE TABLE IF NOT EXISTS native_giveaways (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER,
    host_id INTEGER NOT NULL,
    creator_id INTEGER NOT NULL,
    prize TEXT NOT NULL,
    winners INTEGER NOT NULL DEFAULT 1,
    ends_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    config TEXT NOT NULL DEFAULT '{}',
    winner_ids TEXT NOT NULL DEFAULT '[]',
    coin_amount INTEGER,
    created_at REAL NOT NULL
)""")
db.execute("""CREATE TABLE IF NOT EXISTS native_giveaway_entries (
    giveaway_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    entries INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (giveaway_id, user_id)
)""")
db.commit()

_GW_COLS = ("id, guild_id, channel_id, message_id, host_id, creator_id, prize, winners, ends_at, "
            "status, config, winner_ids, coin_amount, created_at")


def _gw_row(raw):
    if not raw:
        return None
    keys = [c.strip() for c in _GW_COLS.split(",")]
    row = dict(zip(keys, raw))
    try:
        row["config"] = json.loads(row["config"] or "{}")
    except Exception:
        row["config"] = {}
    try:
        row["winner_ids"] = [int(x) for x in json.loads(row["winner_ids"] or "[]")]
    except Exception:
        row["winner_ids"] = []
    return row


def _gw_get(gid):
    return _gw_row(db.execute(f"SELECT {_GW_COLS} FROM native_giveaways WHERE id=?", (int(gid),)).fetchone())


def _gw_by_message(message_id):
    return _gw_row(db.execute(
        f"SELECT {_GW_COLS} FROM native_giveaways WHERE message_id=?", (int(message_id),)).fetchone())


def _gw_entry_count(gid):
    row = db.execute("SELECT COUNT(*), COALESCE(SUM(entries),0) FROM native_giveaway_entries WHERE giveaway_id=?",
                     (int(gid),)).fetchone()
    return int(row[0]), int(row[1])


GIVEAWAY_EXTRA_ROLE_ID = 1565476366508359747  # giveaway hoster


def _gw_can_manage(member):
    """Staff roles (any rank on the staff ladder) and the giveaway role. Nobody else."""
    if member is None or getattr(member, "guild", None) is None:
        return False
    return (
        member.id in SPECIAL_USERS
        or member.id == member.guild.owner_id
        or has_staff_rank(member, 1)
        or has_any_role(member, PERM1_ROLE_IDS)
        or has_any_role(member, {GIVEAWAY_EXTRA_ROLE_ID})
    )


def require_giveaway_access():
    async def predicate(ctx):
        return ctx.guild is not None and _gw_can_manage(ctx.author)
    return commands.check(predicate)


def _gw_parse_duration(text):
    """'1h', '30m', '2d', '1d 12h', '1h30m', or a bare number (= minutes)."""
    text = (text or "").strip().lower()
    tokens = re.findall(r"\d+(?:\.\d+)?\s*[a-z]+|\d+", text)
    if not tokens or re.sub(r"[\s,]+", "", "".join(tokens)) != re.sub(r"[\s,]+", "", text):
        raise ValueError("Use a duration like `30m`, `2h`, `1d`, or `1d 12h`.")
    total = sum(parse_duration_seconds(t.replace(" ", "")) for t in tokens)
    if total < GW_MIN_SECONDS:
        raise ValueError(f"The giveaway has to last at least {GW_MIN_SECONDS} seconds.")
    if total > GW_MAX_SECONDS:
        raise ValueError("The giveaway can't last longer than 90 days.")
    return total


def _gw_parse_color(text, default):
    text = (text or "").strip().lstrip("#")
    if not text:
        return default
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        raise ValueError("Colors must be a hex code like `#8A63FF`.")
    return int(text, 16)


def _gw_parse_extra_entries(text):
    """'@VIP:3, @Booster:5' -> {role_id: total_entries}. Raises ValueError on junk."""
    out = {}
    if not text or not text.strip():
        return out
    for part in re.split(r"[,\n;]+", text):
        part = part.strip()
        if not part:
            continue
        m = re.search(r"<@&(\d{15,22})>\s*[:=x*]?\s*(\d{1,2})", part) or re.search(r"(\d{15,22})\s*[:=x*]\s*(\d{1,2})", part)
        if not m:
            raise ValueError("extra_entries looks like `@VIP:3, @Booster:5` (role, then total entries).")
        out[str(int(m.group(1)))] = max(1, min(50, int(m.group(2))))
    return out


def _gw_url_ok(url):
    return bool(url) and re.match(r"^https?://\S+$", url.strip()) is not None


def _gw_requirement_lines(cfg):
    lines = []
    req = cfg.get("required_roles") or []
    if req:
        lines.append("Must have " + " and ".join(f"<@&{r}>" for r in req))
    if cfg.get("require_boost"):
        lines.append("Must be a **server booster**")
    if cfg.get("min_server_days"):
        lines.append(f"In the server for **{cfg['min_server_days']}+ days**")
    if cfg.get("min_account_days"):
        lines.append(f"Discord account **{cfg['min_account_days']}+ days** old")
    bypass = cfg.get("bypass_roles") or []
    if lines and bypass:
        lines.append("Bypass: " + ", ".join(f"<@&{r}>" for r in bypass))
    extra = cfg.get("extra_entries") or {}
    if extra:
        lines.append("Bonus entries: " + ", ".join(f"<@&{r}> **{n}x**" for r, n in extra.items()))
    return lines


def _gw_embed(row, *, state="active", n_entries=None):
    """state: active | ended | cancelled"""
    cfg = row["config"]
    ends = int(row["ends_at"])
    color = discord.Color(cfg.get("color", GW_DEFAULT_COLOR) if state == "active"
                          else cfg.get("end_color", GW_END_COLOR))
    title = (row["prize"] or "Giveaway")[:250]
    if state == "ended":
        title = "🎉 " + title
    elif state == "cancelled":
        title = "🚫 " + title
    lines = []
    if cfg.get("description"):
        lines.append(cfg["description"][:900])
        lines.append("")
    if state == "active":
        lines.append(f"Click **🎉 Enter Giveaway** below to join!")
        lines.append("")
        lines.append(f"**Ends:** <t:{ends}:R> (<t:{ends}:f>)")
    elif state == "ended":
        lines.append(f"**Ended:** <t:{ends}:R>")
    else:
        lines.append("**This giveaway was cancelled.**")
    lines.append(f"**Hosted by:** <@{row['host_id']}>")
    lines.append(f"**Winners:** {row['winners']}")
    if n_entries is None:
        n_entries = _gw_entry_count(row["id"])[0]
    lines.append(f"**Entries:** {n_entries}")
    if state == "ended":
        wins = row["winner_ids"]
        lines.append("**Winner" + ("s" if len(wins) != 1 else "") + ":** " +
                     (", ".join(f"<@{u}>" for u in wins) if wins else "No valid entries"))
    reqs = _gw_requirement_lines(cfg)
    if reqs and state == "active":
        lines.append("")
        lines.append("**Requirements**")
        lines.extend(f"• {r}" for r in reqs)
    embed = discord.Embed(title=title, description="\n".join(lines)[:4000], color=color)
    embed.timestamp = datetime.fromtimestamp(row["ends_at"], tz=timezone.utc)
    embed.set_footer(text=f"RNG  ·  GIVEAWAY  ·  ID {row['id']}  ·  " + ("Ends" if state == "active" else "Ended"))
    if cfg.get("image"):
        embed.set_image(url=cfg["image"])
    if cfg.get("thumbnail"):
        embed.set_thumbnail(url=cfg["thumbnail"])
    return embed


class GiveawayEnterView(discord.ui.View):
    """One persistent button shared by every giveaway (looked up by the message it sits on)."""

    def __init__(self, disabled=False):
        super().__init__(timeout=None)
        self.enter_button.disabled = disabled
        if disabled:
            self.enter_button.label = "Giveaway ended"

    @discord.ui.button(label="Enter Giveaway", emoji="🎉", style=discord.ButtonStyle.primary, custom_id=GW_BUTTON_ID)
    async def enter_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await _gw_handle_enter(interaction)
        except Exception:
            logger.exception("Giveaway enter failed")
            try:
                if interaction.response.is_done():
                    await interaction.followup.send("Something went wrong entering. Try again in a moment.", ephemeral=True)
                else:
                    await interaction.response.send_message("Something went wrong entering. Try again in a moment.", ephemeral=True)
            except Exception:
                pass


class _GwLeaveView(discord.ui.View):
    def __init__(self, gid, user_id):
        super().__init__(timeout=60)
        self.gid, self.user_id = gid, user_id

    @discord.ui.button(label="Leave giveaway", style=discord.ButtonStyle.danger)
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message("This button isn't yours.", ephemeral=True)
        row = _gw_get(self.gid)
        if not row or row["status"] != "active":
            return await interaction.response.edit_message(content="That giveaway has already ended.", view=None)
        db.execute("DELETE FROM native_giveaway_entries WHERE giveaway_id=? AND user_id=?", (self.gid, self.user_id))
        db.commit()
        _gw_refresh_soon(self.gid)
        await interaction.response.edit_message(content="You left the giveaway.", view=None)


def _gw_check_entry(member, cfg):
    """Returns (ok, reason, entries)."""
    role_ids = {r.id for r in member.roles}
    bonus = 1
    for rid, n in (cfg.get("extra_entries") or {}).items():
        if int(rid) in role_ids:
            bonus = max(bonus, int(n))
    if role_ids & {int(r) for r in (cfg.get("bypass_roles") or [])}:
        return True, "", bonus
    missing = [int(r) for r in (cfg.get("required_roles") or []) if int(r) not in role_ids]
    if missing:
        return False, "You need " + " and ".join(f"<@&{r}>" for r in missing) + " to enter.", 0
    if cfg.get("require_boost") and not member.premium_since:
        return False, "This giveaway is for **server boosters** only.", 0
    now = datetime.now(timezone.utc)
    if cfg.get("min_server_days") and member.joined_at:
        have = (now - member.joined_at).days
        if have < int(cfg["min_server_days"]):
            return False, f"You need to be in the server for **{cfg['min_server_days']}+ days** (you're at {have}).", 0
    if cfg.get("min_account_days"):
        have = (now - member.created_at).days
        if have < int(cfg["min_account_days"]):
            return False, f"Your Discord account must be **{cfg['min_account_days']}+ days** old.", 0
    return True, "", bonus


async def _gw_handle_enter(interaction):
    if interaction.guild is None or interaction.message is None:
        return
    row = _gw_by_message(interaction.message.id)
    if row is None:
        return await interaction.response.send_message("I can't find this giveaway any more.", ephemeral=True)
    if row["status"] != "active" or row["ends_at"] <= time.time():
        return await interaction.response.send_message("This giveaway has already ended.", ephemeral=True)
    member = interaction.user if isinstance(interaction.user, discord.Member) else interaction.guild.get_member(interaction.user.id)
    if member is None or member.bot:
        return await interaction.response.send_message("You can't enter this giveaway.", ephemeral=True)
    ok, reason, entries = _gw_check_entry(member, row["config"])
    if not ok:
        return await interaction.response.send_message("❌ " + reason, ephemeral=True,
                                                        allowed_mentions=discord.AllowedMentions.none())
    already = db.execute("SELECT entries FROM native_giveaway_entries WHERE giveaway_id=? AND user_id=?",
                         (row["id"], member.id)).fetchone()
    if already:
        return await interaction.response.send_message(
            f"You're already in this giveaway ({int(already[0])} {'entry' if int(already[0]) == 1 else 'entries'}).",
            ephemeral=True, view=_GwLeaveView(row["id"], member.id))
    db.execute("INSERT OR REPLACE INTO native_giveaway_entries(giveaway_id, user_id, entries) VALUES(?,?,?)",
               (row["id"], member.id, entries))
    db.commit()
    _gw_refresh_soon(row["id"])
    extra = f" You have **{entries} entries**!" if entries > 1 else ""
    await interaction.response.send_message(f"✅ You're in! Good luck 🍀{extra}", ephemeral=True)


_gw_refresh_pending = set()


def _gw_refresh_soon(gid):
    """Update the entry count on the giveaway message (batched so a rush of clicks is one edit)."""
    if gid in _gw_refresh_pending:
        return
    _gw_refresh_pending.add(gid)
    asyncio.create_task(_gw_refresh_later(gid))


async def _gw_fetch_message(row):
    guild = bot.get_guild(row["guild_id"])
    channel = guild.get_channel(row["channel_id"]) if guild else None
    if channel is None or not row.get("message_id"):
        return None, channel
    try:
        return await channel.fetch_message(row["message_id"]), channel
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None, channel


async def _gw_refresh_later(gid):
    try:
        await asyncio.sleep(8)
    finally:
        _gw_refresh_pending.discard(gid)
    try:
        row = _gw_get(gid)
        if not row or row["status"] != "active":
            return
        msg, _ch = await _gw_fetch_message(row)
        if msg:
            await msg.edit(embed=_gw_embed(row))
    except Exception:
        logger.exception("Giveaway refresh failed for %s", gid)


def _gw_weighted_sample(pool, k):
    pool = list(pool)
    picked = []
    while pool and len(picked) < k:
        total = sum(n for _u, n in pool)
        roll = random.uniform(0, total)
        acc = 0
        for i, (uid, n) in enumerate(pool):
            acc += n
            if roll <= acc:
                picked.append(uid)
                pool.pop(i)
                break
        else:
            picked.append(pool.pop()[0])
    return picked


async def gw_finish(gid, *, reroll=False, count=None):
    """End a giveaway (or reroll an ended one). Returns the list of winner ids, or None if nothing happened."""
    row = _gw_get(gid)
    if row is None:
        return None
    if reroll:
        if row["status"] != "ended":
            return None
    else:
        cur = db.execute("UPDATE native_giveaways SET status='ended' WHERE id=? AND status='active'", (int(gid),))
        db.commit()
        if cur.rowcount != 1:
            return None   # someone else already ended it
        row = _gw_get(gid)

    guild = bot.get_guild(row["guild_id"])
    cfg = row["config"]
    entries = db.execute("SELECT user_id, entries FROM native_giveaway_entries WHERE giveaway_id=?",
                         (row["id"],)).fetchall()
    previous = set(int(x) for x in cfg.get("all_winners", [])) if reroll else set()
    pool = []
    for uid, n in entries:
        if int(uid) in previous:
            continue
        member = guild.get_member(int(uid)) if guild else None
        if member is None or member.bot:
            continue   # left the server
        pool.append((int(uid), int(n)))
    want = int(count or row["winners"])
    winners = _gw_weighted_sample(pool, want)

    cfg["all_winners"] = sorted(previous | set(winners))
    db.execute("UPDATE native_giveaways SET winner_ids=?, config=? WHERE id=?",
               (json.dumps(winners), json.dumps(cfg), row["id"]))
    db.commit()
    row = _gw_get(gid)

    paid_text = ""  # coin prizes removed

    # ---- winner role ----
    role_id = cfg.get("winner_role")
    if role_id and guild:
        role = guild.get_role(int(role_id))
        if role:
            for uid in winners:
                m = guild.get_member(uid)
                if m:
                    try:
                        await m.add_roles(role, reason=f"Won giveaway #{row['id']}")
                    except (discord.Forbidden, discord.HTTPException):
                        logger.warning("Giveaway %s: could not give winner role to %s", gid, uid)

    msg, channel = await _gw_fetch_message(row)
    n_entries = len(entries)
    if msg:
        try:
            await msg.edit(content=None, embed=_gw_embed(row, state="ended", n_entries=n_entries),
                           view=GiveawayEnterView(disabled=True))
        except (discord.Forbidden, discord.HTTPException):
            logger.warning("Giveaway %s: could not edit the ended message", gid)

    if channel:
        try:
            if winners:
                mentions = ", ".join(f"<@{u}>" for u in winners)
                head = "🔁 **Reroll!**" if reroll else "🎉"
                await channel.send(
                    f"{head} Congratulations {mentions}! You won **{row['prize']}**!{paid_text}",
                    reference=msg if msg else None,
                    allowed_mentions=discord.AllowedMentions(users=True),
                )
            else:
                await channel.send(
                    f"😔 No valid entries for **{row['prize']}**, so there is no winner.",
                    reference=msg if msg else None, allowed_mentions=discord.AllowedMentions.none())
        except (discord.Forbidden, discord.HTTPException):
            logger.warning("Giveaway %s: could not post the winner message", gid)

    if cfg.get("dm_winners", True) and msg:
        for uid in winners:
            user = guild.get_member(uid) if guild else None
            if user:
                try:
                    await user.send(embed=build_rng_embed(
                        f"🎉 You won **{row['prize']}** in **{guild.name}**!\n[Jump to the giveaway]({msg.jump_url})"
                        + paid_text,
                        title="RNG  /  YOU WON", color=SUCCESS_COLOR, footer="RNG  ·  GIVEAWAY"))
                except (discord.Forbidden, discord.HTTPException):
                    pass

    if guild:
        try:
            await send_mod_log(guild, f"🎁 **Giveaway {'rerolled' if reroll else 'ended'}** (#{row['id']})\n"
                                      f"Prize: {row['prize']}\nWinners: {', '.join(str(u) for u in winners) or 'none'}")
        except Exception:
            pass
    return winners


async def gw_create(guild, creator, channel, *, duration, winners, prize, host=None, description=None,
                    required_role=None, bypass_role=None, winner_role=None, extra_entries=None,
                    require_boost=False, min_server_days=0, min_account_days=0, ping_role=None,
                    dm_winners=True, image=None, thumbnail=None, color=None, end_color=None):
    """Shared by /giveaway create and +gcreate. Returns (ok, text_or_message)."""
    try:
        seconds = _gw_parse_duration(duration)
        color_v = _gw_parse_color(color, GW_DEFAULT_COLOR)
        end_color_v = _gw_parse_color(end_color, GW_END_COLOR)
        extra = _gw_parse_extra_entries(extra_entries)
    except ValueError as exc:
        return False, str(exc)
    prize = re.sub(r"\s+", " ", prize or "").strip()
    if not prize:
        return False, "Tell me what the prize is."
    if len(prize) > 200:
        return False, "Keep the prize under 200 characters."
    if not 1 <= int(winners) <= 50:
        return False, "Winners must be between 1 and 50."
    if image and not _gw_url_ok(image):
        return False, "`image` must be a direct link starting with http(s)://."
    if thumbnail and not _gw_url_ok(thumbnail):
        return False, "`thumbnail` must be a direct link starting with http(s)://."
    me = guild.me
    perms = channel.permissions_for(me)
    if not (perms.send_messages and perms.embed_links and perms.view_channel):
        return False, f"I need **View Channel, Send Messages and Embed Links** in {channel.mention}."
    if winner_role and winner_role >= me.top_role:
        return False, f"I can't hand out {winner_role.mention} (it is above my highest role). Move my role above it first."

    cfg = {
        "description": (description or "").strip()[:900] or None,
        "required_roles": [required_role.id] if required_role else [],
        "bypass_roles": [bypass_role.id] if bypass_role else [],
        "winner_role": winner_role.id if winner_role else None,
        "extra_entries": extra,
        "require_boost": bool(require_boost),
        "min_server_days": int(min_server_days or 0),
        "min_account_days": int(min_account_days or 0),
        "dm_winners": bool(dm_winners),
        "image": image.strip() if image else None,
        "thumbnail": thumbnail.strip() if thumbnail else None,
        "color": color_v,
        "end_color": end_color_v,
    }
    coin_amount = parse_galaxy_coin_amount(prize)
    ends_at = time.time() + seconds
    host_id = (host or creator).id
    cur = db.execute(
        "INSERT INTO native_giveaways(guild_id, channel_id, host_id, creator_id, prize, winners, ends_at, status, "
        "config, winner_ids, coin_amount, created_at) VALUES(?,?,?,?,?,?,?,'active',?,'[]',?,?)",
        (guild.id, channel.id, host_id, creator.id, prize, int(winners), ends_at, json.dumps(cfg),
         coin_amount, time.time()),
    )
    db.commit()
    gid = cur.lastrowid
    row = _gw_get(gid)
    # Always ping the giveaway ping role (or the role chosen in ping_role) when the giveaway is posted.
    if ping_role is not None:
        ping_text = ping_role.mention
    else:
        _default_ping = guild.get_role(GIVEAWAY_PING_ROLE_ID)
        ping_text = _default_ping.mention if _default_ping else f"<@&{GIVEAWAY_PING_ROLE_ID}>"
    try:
        msg = await channel.send(
            content=ping_text,
            embed=_gw_embed(row, n_entries=0),
            view=GiveawayEnterView(),
            allowed_mentions=discord.AllowedMentions(roles=True, users=False, everyone=False),
        )
    except (discord.Forbidden, discord.HTTPException) as exc:
        db.execute("DELETE FROM native_giveaways WHERE id=?", (gid,))
        db.commit()
        return False, f"I couldn't post the giveaway in {channel.mention}: {exc}"
    db.execute("UPDATE native_giveaways SET message_id=? WHERE id=?", (msg.id, gid))
    db.commit()
    try:
        await send_mod_log(guild, f"🎁 **Giveaway started** (#{gid})\nPrize: {prize}\nWinners: {winners}\n"
                                  f"Ends: <t:{int(ends_at)}:f>\nBy: {creator} (`{creator.id}`)\n{msg.jump_url}")
    except Exception:
        pass
    note = ""
    if coin_amount:
        note = f"\n💰 The prize reads as **{coin_amount:,} points**, so winners get paid automatically."
    return True, (msg, gid, note)


def _gw_resolve(guild_id, text):
    """Accepts the giveaway ID, the message ID, or a message link."""
    text = (text or "").strip()
    nums = re.findall(r"\d+", text)
    if not nums:
        return None
    n = int(nums[-1])
    row = _gw_by_message(n) if len(str(n)) >= 15 else _gw_get(n)
    if row is None and len(str(n)) < 15:
        row = _gw_by_message(n)
    if row is None or row["guild_id"] != guild_id:
        return None
    return row


async def _gw_cancel(gid):
    cur = db.execute("UPDATE native_giveaways SET status='cancelled' WHERE id=? AND status='active'", (int(gid),))
    db.commit()
    if cur.rowcount != 1:
        return False
    row = _gw_get(gid)
    msg, _ch = await _gw_fetch_message(row)
    if msg:
        try:
            await msg.edit(content=None, embed=_gw_embed(row, state="cancelled"), view=GiveawayEnterView(disabled=True))
        except (discord.Forbidden, discord.HTTPException):
            pass
    return True


async def gw_scheduler():
    await bot.wait_until_ready()
    while True:
        try:
            due = db.execute("SELECT id FROM native_giveaways WHERE status='active' AND ends_at<=?",
                             (time.time(),)).fetchall()
            for (gid,) in due:
                try:
                    await gw_finish(gid)
                except Exception:
                    logger.exception("Giveaway %s failed to finish", gid)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Giveaway scheduler pass failed")
        await asyncio.sleep(5)


async def _gw_on_ready():
    if not getattr(bot, "_gw_view_added", False):
        bot.add_view(GiveawayEnterView())   # keeps the Enter button working after restarts
        bot._gw_view_added = True
    task = getattr(bot, "gw_task", None)
    if task is None or task.done():
        bot.gw_task = asyncio.create_task(gw_scheduler())


bot.add_listener(_gw_on_ready, "on_ready")


# ------------------------------ slash commands ------------------------------
giveaway_group = discord.app_commands.Group(name="giveaway", description="Create and manage giveaways", guild_only=True)


async def _gw_slash_guard(interaction):
    if not _gw_can_manage(interaction.user):
        await interaction.response.send_message("You don't have permission to manage giveaways.", ephemeral=True)
        return False
    return True


@giveaway_group.command(name="create", description="Start a giveaway")
@discord.app_commands.describe(
    duration="How long it lasts: 30m, 2h, 1d, 1d 12h ...",
    winners="How many winners (1-50)",
    prize="The prize. Coin prizes like '5000 points' are paid out automatically",
    channel="Where to post it (default: this channel)",
    host="Who is hosting (default: you)",
    description="Extra text shown on the giveaway",
    required_role="Members must have this role to enter",
    bypass_role="Members with this role skip all requirements",
    winner_role="Role handed to the winners",
    extra_entries="Bonus entries, e.g. @VIP:3, @Booster:5 (total entries for that role)",
    require_boost="Only server boosters can enter",
    min_server_days="Must have been in the server this many days",
    min_account_days="Discord account must be this many days old",
    ping_role="Role to ping when it starts (default: the giveaway ping role)",
    dm_winners="DM the winners (default yes)",
    image="Image link shown at the bottom of the giveaway",
    thumbnail="Image link shown in the top corner",
    color="Embed color as hex, e.g. #8A63FF",
    end_color="Embed color once it ends, as hex",
)
async def giveaway_create_slash(
    interaction: discord.Interaction,
    duration: str,
    winners: discord.app_commands.Range[int, 1, 50],
    prize: str,
    channel: discord.TextChannel = None,
    host: discord.Member = None,
    description: str = None,
    required_role: discord.Role = None,
    bypass_role: discord.Role = None,
    winner_role: discord.Role = None,
    extra_entries: str = None,
    require_boost: bool = False,
    min_server_days: discord.app_commands.Range[int, 0, 3650] = 0,
    min_account_days: discord.app_commands.Range[int, 0, 3650] = 0,
    ping_role: discord.Role = None,
    dm_winners: bool = True,
    image: str = None,
    thumbnail: str = None,
    color: str = None,
    end_color: str = None,
):
    if not await _gw_slash_guard(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    target = channel or interaction.channel
    if not isinstance(target, (discord.TextChannel, discord.Thread)):
        return await interaction.followup.send("Pick a normal text channel for the giveaway.", ephemeral=True)
    ok, result = await gw_create(
        interaction.guild, interaction.user, target, duration=duration, winners=winners, prize=prize,
        host=host, description=description, required_role=required_role, bypass_role=bypass_role,
        winner_role=winner_role, extra_entries=extra_entries, require_boost=require_boost,
        min_server_days=min_server_days, min_account_days=min_account_days, ping_role=ping_role,
        dm_winners=dm_winners, image=image, thumbnail=thumbnail, color=color, end_color=end_color,
    )
    if not ok:
        return await interaction.followup.send("❌ " + result, ephemeral=True)
    msg, gid, note = result
    await interaction.followup.send(f"✅ Giveaway **#{gid}** started in {target.mention}: {msg.jump_url}{note}",
                                    ephemeral=True)


async def _gw_autocomplete(interaction: discord.Interaction, current: str, statuses):
    marks = ",".join("?" for _ in statuses)
    rows = db.execute(
        f"SELECT id, prize, status FROM native_giveaways WHERE guild_id=? AND status IN ({marks}) "
        "ORDER BY id DESC LIMIT 25", (interaction.guild_id, *statuses)).fetchall()
    current = (current or "").lower()
    out = []
    for gid, prize, status in rows:
        label = f"#{gid} · {prize} ({status})"[:100]
        if current and current not in label.lower():
            continue
        out.append(discord.app_commands.Choice(name=label, value=str(gid)))
    return out[:25]


@giveaway_group.command(name="end", description="End a giveaway right now and pick the winners")
@discord.app_commands.describe(giveaway="The giveaway (pick from the list, or paste its ID / message link)")
async def giveaway_end_slash(interaction: discord.Interaction, giveaway: str):
    if not await _gw_slash_guard(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    row = _gw_resolve(interaction.guild_id, giveaway)
    if row is None:
        return await interaction.followup.send("I can't find that giveaway.", ephemeral=True)
    if row["status"] != "active":
        return await interaction.followup.send(f"Giveaway #{row['id']} is already {row['status']}.", ephemeral=True)
    winners = await gw_finish(row["id"])
    await interaction.followup.send(f"✅ Ended giveaway **#{row['id']}**. Winners: "
                                    + (", ".join(f"<@{u}>" for u in winners) if winners else "none (no valid entries)"),
                                    ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


@giveaway_end_slash.autocomplete("giveaway")
async def _giveaway_end_ac(interaction: discord.Interaction, current: str):
    return await _gw_autocomplete(interaction, current, ("active",))


@giveaway_group.command(name="reroll", description="Pick new winner(s) for a giveaway that already ended")
@discord.app_commands.describe(giveaway="The ended giveaway", count="How many new winners (default: the original number)")
async def giveaway_reroll_slash(interaction: discord.Interaction, giveaway: str,
                                count: discord.app_commands.Range[int, 1, 50] = None):
    if not await _gw_slash_guard(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    row = _gw_resolve(interaction.guild_id, giveaway)
    if row is None:
        return await interaction.followup.send("I can't find that giveaway.", ephemeral=True)
    if row["status"] != "ended":
        return await interaction.followup.send("Only giveaways that have ended can be rerolled.", ephemeral=True)
    winners = await gw_finish(row["id"], reroll=True, count=count)
    if not winners:
        return await interaction.followup.send("There is nobody left to pick (everyone eligible already won).", ephemeral=True)
    await interaction.followup.send("✅ Rerolled: " + ", ".join(f"<@{u}>" for u in winners), ephemeral=True,
                                    allowed_mentions=discord.AllowedMentions.none())


@giveaway_reroll_slash.autocomplete("giveaway")
async def _giveaway_reroll_ac(interaction: discord.Interaction, current: str):
    return await _gw_autocomplete(interaction, current, ("ended",))


@giveaway_group.command(name="cancel", description="Cancel a running giveaway without picking winners")
@discord.app_commands.describe(giveaway="The running giveaway")
async def giveaway_cancel_slash(interaction: discord.Interaction, giveaway: str):
    if not await _gw_slash_guard(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    row = _gw_resolve(interaction.guild_id, giveaway)
    if row is None:
        return await interaction.followup.send("I can't find that giveaway.", ephemeral=True)
    if not await _gw_cancel(row["id"]):
        return await interaction.followup.send(f"Giveaway #{row['id']} isn't running.", ephemeral=True)
    await interaction.followup.send(f"🚫 Cancelled giveaway **#{row['id']}**.", ephemeral=True)


@giveaway_cancel_slash.autocomplete("giveaway")
async def _giveaway_cancel_ac(interaction: discord.Interaction, current: str):
    return await _gw_autocomplete(interaction, current, ("active",))


@giveaway_group.command(name="list", description="Show the running giveaways")
async def giveaway_list_slash(interaction: discord.Interaction):
    rows = db.execute(
        f"SELECT {_GW_COLS} FROM native_giveaways WHERE guild_id=? AND status='active' ORDER BY ends_at LIMIT 15",
        (interaction.guild_id,)).fetchall()
    if not rows:
        return await interaction.response.send_message("No giveaways are running right now.", ephemeral=True)
    lines = []
    for raw in rows:
        r = _gw_row(raw)
        link = f"https://discord.com/channels/{r['guild_id']}/{r['channel_id']}/{r['message_id']}"
        lines.append(f"**#{r['id']}** [{r['prize'][:60]}]({link}) · {r['winners']} winner(s) · ends <t:{int(r['ends_at'])}:R> "
                     f"· {_gw_entry_count(r['id'])[0]} entries")
    await interaction.response.send_message(
        embed=build_rng_embed("\n".join(lines), title="RNG  /  RUNNING GIVEAWAYS", color=GALAXY_COLOR,
                                 footer="RNG  ·  GIVEAWAY"), ephemeral=True)


bot.tree.add_command(giveaway_group)


# ------------------------------ prefix versions ------------------------------
@bot.command(name="gcreate", aliases=["gstart", "gw"])
@commands.guild_only()
@require_giveaway_access()
async def gcreate_prefix(ctx, duration: str = None, winners: str = None, *, prize: str = None):
    """+gcreate <duration> <winners> <prize>   e.g.  +gcreate 1h 2 5000 points"""
    usage = f"Use: `{PREFIX}gcreate <duration> <winners> <prize>`  e.g. `{PREFIX}gcreate 1h 2 5000 points`\nFor every option use **/giveaway create**."
    if not duration or not winners or not prize:
        return await ctx.send(usage)
    m = re.fullmatch(r"(\d{1,2})w?", winners.strip().lower())
    if not m:
        return await ctx.send(usage)
    ok, result = await gw_create(ctx.guild, ctx.author, ctx.channel, duration=duration, winners=int(m.group(1)), prize=prize)
    if not ok:
        return await ctx.send("❌ " + result)
    msg, gid, note = result
    try:
        await ctx.message.add_reaction("✅")
    except (discord.Forbidden, discord.NotFound, discord.HTTPException):
        pass
    if note:
        await ctx.send(f"Giveaway **#{gid}** started.{note}", delete_after=15)


@bot.command(name="gend")
@commands.guild_only()
@require_giveaway_access()
async def gend_prefix(ctx, *, giveaway: str = None):
    row = _gw_resolve(ctx.guild.id, giveaway or "")
    if row is None:
        return await ctx.send(f"Use: `{PREFIX}gend <giveaway id or message link>`")
    if row["status"] != "active":
        return await ctx.send(f"Giveaway #{row['id']} is already {row['status']}.")
    await gw_finish(row["id"])


@bot.command(name="greroll")
@commands.guild_only()
@require_giveaway_access()
async def greroll_prefix(ctx, giveaway: str = None, count: int = None):
    row = _gw_resolve(ctx.guild.id, giveaway or "")
    if row is None:
        return await ctx.send(f"Use: `{PREFIX}greroll <giveaway id or message link> [winners]`")
    if row["status"] != "ended":
        return await ctx.send("Only giveaways that have ended can be rerolled.")
    winners = await gw_finish(row["id"], reroll=True, count=max(1, min(50, count)) if count else None)
    if not winners:
        await ctx.send("There is nobody left to pick (everyone eligible already won).")


@bot.command(name="gcancel")
@commands.guild_only()
@require_giveaway_access()
async def gcancel_prefix(ctx, *, giveaway: str = None):
    row = _gw_resolve(ctx.guild.id, giveaway or "")
    if row is None:
        return await ctx.send(f"Use: `{PREFIX}gcancel <giveaway id or message link>`")
    if await _gw_cancel(row["id"]):
        await ctx.send(f"🚫 Cancelled giveaway **#{row['id']}**.")
    else:
        await ctx.send(f"Giveaway #{row['id']} isn't running.")


@bot.command(name="glist")
@commands.guild_only()
@require_giveaway_access()
async def glist_prefix(ctx):
    rows = db.execute(
        f"SELECT {_GW_COLS} FROM native_giveaways WHERE guild_id=? AND status='active' ORDER BY ends_at LIMIT 15",
        (ctx.guild.id,)).fetchall()
    if not rows:
        return await ctx.send("No giveaways are running right now.")
    lines = []
    for raw in rows:
        r = _gw_row(raw)
        link = f"https://discord.com/channels/{r['guild_id']}/{r['channel_id']}/{r['message_id']}"
        lines.append(f"**#{r['id']}** [{r['prize'][:60]}]({link}) · ends <t:{int(r['ends_at'])}:R> · {_gw_entry_count(r['id'])[0]} entries")
    await ctx.send("\n".join(lines))


# #############################################################################
# MUSIC PLAYER  -  /music play | skip | stop | pause | resume | queue | nowplaying
#                               loop | volume | shuffle | remove | clear
#
#  • Only members with MUSIC_ROLE_ID, or any staff role / admin / owner, can use it.
#  • Plays YouTube, SoundCloud, Bandcamp, Twitch, Mixcloud, direct mp3 / radio streams and
#    any other site yt-dlp supports (links, playlists and albums), or a plain text search.
#  • Spotify track / album / playlist links are read and each song is found on YouTube
#    (Spotify itself can't be streamed by bots).
#  • On demand, not 24/7: it joins when someone uses /music play, and leaves by itself when the
#    queue ends, when everyone has left the channel, or on /music stop.
#  • Works with the TTS reader: TTS stays quiet while a song is loaded/playing and starts reading
#    chat again when the music stops. Chat typed during the music is not read (no backlog).
#    If TTS is already in a channel, music plays in that same channel (and stays when music ends).
#  • Needs on the host:  yt-dlp[default]  PyNaCl  davey==0.1.7  imageio-ffmpeg  (+ libopus)
#    YouTube also needs a JavaScript runtime (Deno, or Node 22+) installed on the host.
#  • Optional env vars: MUSIC_IDLE_SECONDS, MUSIC_EMPTY_SECONDS, MUSIC_COOKIES_FILE (cookies.txt for YouTube blocks / age limits),
#    MUSIC_JS_RUNTIME (e.g. node), MUSIC_MAX_QUEUE, MUSIC_MAX_PLAYLIST.
# #############################################################################
import shlex

MUSIC_ROLE_ID = 1565476366521212954  # no mic (same as TTS)
MUSIC_MAX_QUEUE = int(os.getenv("MUSIC_MAX_QUEUE", "500"))
MUSIC_MAX_PLAYLIST = int(os.getenv("MUSIC_MAX_PLAYLIST", "200"))
MUSIC_DEFAULT_VOLUME = 0.5
MUSIC_FFMPEG_BEFORE = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 -nostdin"
MUSIC_AUDIO_FILTER = (os.getenv("MUSIC_AUDIO_FILTER") or "loudnorm=I=-16:TP=-1.5:LRA=11").strip()
if MUSIC_AUDIO_FILTER.lower() in ("off", "none", "0", "false"):
    MUSIC_AUDIO_FILTER = ""   # set MUSIC_AUDIO_FILTER=off on the host to turn the loudness levelling off
MUSIC_FFMPEG_OPTIONS = "-vn" + (f' -af "{MUSIC_AUDIO_FILTER}"' if MUSIC_AUDIO_FILTER else "")
MUSIC_FOOTER = "RNG  ·  MUSIC"
MUSIC_IDLE_SECONDS = int(os.getenv("MUSIC_IDLE_SECONDS", "120"))     # leave this long after the queue ends
MUSIC_EMPTY_SECONDS = int(os.getenv("MUSIC_EMPTY_SECONDS", "180"))   # leave this long after everyone left

class MusicSession:
    """Everything the player remembers for one server."""

    def __init__(self, guild_id, channel_id, text_channel_id=None):
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.text_channel_id = text_channel_id
        self.queue = []              # upcoming tracks
        self.current = None          # track being played
        self.loop = "off"            # off | track | queue
        self.volume = MUSIC_DEFAULT_VOLUME
        self.wake = asyncio.Event()  # set when something is added to the queue
        self.skip_requested = False
        self.stopping = False
        self.task = None
        self.source = None           # live audio source (for volume changes)
        self.started_at = None       # monotonic time the current track started
        self.paused_at = None
        self.paused_total = 0.0
        self.fail_streak = 0
        self.connect_failures = 0
        self.connected_once = False
        self.idle_since = None
        self.empty_since = None
        self.leave_reason = None
        self.last_notice = -1e9


_music_sessions = {}   # guild_id -> MusicSession


# ----------------------------------------------------------------------------- permissions
def music_can_use(member):
    """Music role, or any staff role / admin / server owner / special user."""
    if member is None or not hasattr(member, "roles"):
        return False
    if any(r.id == MUSIC_ROLE_ID for r in member.roles):
        return True
    return is_staff_member(member)


async def _music_guard(interaction):
    """Return True if this person may use the music player, else tell them why (privately)."""
    if interaction.guild is None:
        await interaction.response.send_message("The music player only works inside a server.", ephemeral=True)
        return False
    if not music_can_use(interaction.user):
        await interaction.response.send_message(
            f"🎵 You need <@&{MUSIC_ROLE_ID}> or a staff role to use the music player.", ephemeral=True)
        return False
    return True


def _music_embed(text, title="RNG  /  MUSIC"):
    return build_rng_embed(text, title=title, color=GALAXY_ACCENT, footer=MUSIC_FOOTER)


# ----------------------------------------------------------------------------- small helpers
def _music_fmt_duration(seconds):
    if not seconds:
        return "live / ?"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _music_trim(text, n=70):
    text = str(text or "").replace("\n", " ").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def _music_elapsed(session):
    if session.started_at is None:
        return 0
    now = time.monotonic()
    paused = session.paused_total + ((now - session.paused_at) if session.paused_at else 0.0)
    return max(0, int(now - session.started_at - paused))


def _music_blocks_tts(guild_id):
    """True while a song is loaded / playing / paused: TTS must not talk over it."""
    s = _music_sessions.get(guild_id)
    return bool(s and s.current is not None)


def _music_tts_conflict(guild):
    """TTS wants the bot in a channel (sticky) but has no live session: rare, ask them to /leave."""
    if guild.id in _tts_sessions:
        return False
    try:
        row = db.execute("SELECT 1 FROM tts_sticky WHERE guild_id=? AND active=1", (guild.id,)).fetchone()
        return row is not None
    except Exception:
        return False


def _music_opus_kwargs(voice):
    """Opus encoder settings for music: full bandwidth, music mode, and as many kbps as the channel allows."""
    try:
        kbps = int((getattr(voice.channel, "bitrate", 0) or 96000) // 1000)
    except Exception:
        kbps = 96
    kbps = max(64, min(kbps, 510))
    return dict(application="audio", bitrate=kbps, fec=True, expected_packet_loss=0.05,
                bandwidth="full", signal_type="music")


def _music_missing_requirements():
    missing = []
    has_ytdlp, ytdlp_err = _voice_try_import("yt_dlp")
    if not has_ytdlp:
        missing.append(
            f"yt-dlp (add `yt-dlp` to Packages"
            + (f"; import failed: {ytdlp_err}" if ytdlp_err else "")
            + ")"
        )
    has_nacl, nacl_err = _voice_try_import("nacl")
    if not has_nacl:
        missing.append(f"PyNaCl (import failed: {nacl_err})" if nacl_err else "PyNaCl")
    dv = tts_davey_problem()
    if dv:
        missing.append(dv)
    try:
        if not tts_opus_ready():
            missing.append(
                "libopus (system Opus library — remove pip `libopus`/`opus`; host OS must provide libopus0)"
            )
    except Exception:
        missing.append("libopus (system Opus library)")
    if tts_ffmpeg_path() is None:
        missing.append("ffmpeg (add `imageio-ffmpeg` to the host Packages)")
    return missing


# ----------------------------------------------------------------------------- Spotify (links -> song names)
_SPOTIFY_URL_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z]{2,3}(?:-[a-z]{2,4})?/)?(?:embed/)?(?:user/[^/\s]+/)?"
    r"(track|album|playlist)/([A-Za-z0-9]{22})", re.I)
_SPOTIFY_URI_RE = re.compile(r"spotify:(?:user:[^:\s]+:)?(track|album|playlist):([A-Za-z0-9]{22})", re.I)
_SPOTIFY_SHORT_RE = re.compile(r"https?://(?:spotify\.link|spotify\.app\.link)/\S+", re.I)


def _music_parse_spotify(text):
    """('track'|'album'|'playlist', id) for a Spotify link / URI, else None."""
    m = _SPOTIFY_URL_RE.search(text) or _SPOTIFY_URI_RE.search(text)
    if not m:
        return None
    return m.group(1).lower(), m.group(2)


def _music_parse_spotify_html(html):
    """Read the song list out of Spotify's public embed page. -> (name, [(title, artist), ...])"""
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        raise RuntimeError("I couldn't read that Spotify link. Is the playlist public?")
    data = json.loads(m.group(1))
    entity = (((data.get("props") or {}).get("pageProps") or {}).get("state") or {}).get("data", {}).get("entity") or {}
    if not entity:
        raise RuntimeError("Spotify didn't give me any songs for that link. Is it public?")

    def clean(s):
        return re.sub(r"\s+", " ", str(s or "").replace("\xa0", " ")).strip()

    items = []
    for t in entity.get("trackList") or []:
        title, artist = clean(t.get("title")), clean(t.get("subtitle"))
        if title:
            items.append((title, artist))
    if not items:   # a single track
        title = clean(entity.get("title") or entity.get("name"))
        artists = entity.get("artists") or []
        artist = clean(entity.get("subtitle")) or ", ".join(clean(a.get("name")) for a in artists if isinstance(a, dict))
        if title:
            items.append((title, artist))
    name = clean(entity.get("name") or entity.get("title")) or "Spotify"
    return name, items


async def _music_spotify_items(kind, sid):
    import aiohttp
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
        "Accept-Language": "en-US,en;q=0.9",
    }
    async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as http:
        async with http.get(f"https://open.spotify.com/embed/{kind}/{sid}") as resp:
            if resp.status != 200:
                raise RuntimeError(f"Spotify answered HTTP {resp.status} for that link.")
            html = await resp.text()
    return _music_parse_spotify_html(html)


async def _music_follow_short_link(url):
    import aiohttp
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
            async with http.get(url, allow_redirects=True) as resp:
                return str(resp.url)
    except Exception:
        return url


# ----------------------------------------------------------------------------- yt-dlp (everything else)
def _music_ydl_opts():
    opts = {
        "format": "bestaudio[acodec^=opus]/bestaudio/best",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "ignoreerrors": False,
        "socket_timeout": 20,
        "retries": 3,
        "cachedir": False,
        "source_address": "0.0.0.0",   # IPv4: YouTube often rejects hosts' IPv6 ranges
    }
    cookies = (os.getenv("MUSIC_COOKIES_FILE") or "").strip()
    if cookies and os.path.exists(cookies):
        opts["cookiefile"] = cookies
    runtime = (os.getenv("MUSIC_JS_RUNTIME") or "").strip()
    if runtime:   # only needed when Deno isn't on PATH (e.g. "node")
        opts["js_runtimes"] = {runtime: {}}
        opts["remote_components"] = ["ejs:github"]
    return opts


def _music_extract_blocking(query, flat):
    import yt_dlp
    opts = _music_ydl_opts()
    if flat:
        radio_mix = "list=RD" in query or "start_radio" in query
        opts.update({"extract_flat": "in_playlist", "noplaylist": bool(radio_mix),
                     "playlistend": MUSIC_MAX_PLAYLIST})
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(query, download=False)


def _music_tracks_from_info(info, requester_id):
    """yt-dlp result (single video, playlist or search) -> list of track dicts."""
    if not info:
        return []
    entries = info.get("entries")
    if entries is None:
        entries = [info]
    tracks = []
    for e in entries:
        if not e:
            continue
        url = e.get("webpage_url") or e.get("url")
        if not url and e.get("id") and str(e.get("ie_key") or "").lower() == "youtube":
            url = f"https://www.youtube.com/watch?v={e['id']}"
        if not url or not str(url).startswith(("http://", "https://")):
            continue
        dur = e.get("duration")
        tracks.append({
            "title": str(e.get("title") or url),
            "query": url,
            "duration": int(dur) if isinstance(dur, (int, float)) and dur else None,
            "requester": requester_id,
        })
    return tracks


def _music_resolve_blocking(query):
    """Get a fresh stream URL for a track right before it plays (stream URLs expire)."""
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL(_music_ydl_opts()) as ydl:
            info = ydl.extract_info(query, download=False)
    except Exception:
        if str(query).lower().startswith(("http://", "https://")):
            # not a site yt-dlp knows: maybe a plain mp3 / radio stream, let ffmpeg try it directly
            return {"stream_url": query, "title": None, "duration": None, "page_url": query, "headers": {}}
        raise
    if info and info.get("entries"):
        info = next((e for e in info["entries"] if e), None)
    if not info:
        raise RuntimeError("No results.")
    stream = info.get("url")
    if not stream:
        fmts = [f for f in (info.get("formats") or []) if f.get("url") and f.get("acodec") not in (None, "none")]
        if not fmts:
            raise RuntimeError("No playable audio found.")
        stream = fmts[-1]["url"]
    return {
        "stream_url": stream,
        "title": info.get("title"),
        "duration": info.get("duration"),
        "page_url": info.get("webpage_url") or query,
        "headers": info.get("http_headers") or {},
    }


async def _music_expand(raw, requester_id, search_source="youtube"):
    """Turn what the person typed into (label, [tracks]). Raises RuntimeError with a friendly message."""
    raw = (raw or "").strip()
    if _SPOTIFY_SHORT_RE.search(raw):
        raw = await _music_follow_short_link(_SPOTIFY_SHORT_RE.search(raw).group(0))
    sp = _music_parse_spotify(raw)
    if sp:
        kind, sid = sp
        name, items = await _music_spotify_items(kind, sid)
        if not items:
            raise RuntimeError("That Spotify link has no songs I can read.")
        items = items[:MUSIC_MAX_PLAYLIST]
        tracks = []
        for title, artist in items:
            label = f"{artist} - {title}" if artist else title
            tracks.append({"title": label, "query": f"ytsearch1:{label}", "duration": None, "requester": requester_id})
        label = f"Spotify {kind} **{_music_trim(name, 60)}**" if kind != "track" else f"**{_music_trim(tracks[0]['title'], 80)}**"
        return label, tracks

    is_url = bool(re.match(r"https?://", raw, re.I))
    if is_url:
        query = raw
    else:
        query = ("scsearch1:" if search_source == "soundcloud" else "ytsearch1:") + raw
    try:
        info = await asyncio.wait_for(asyncio.to_thread(_music_extract_blocking, query, True), timeout=90)
    except asyncio.TimeoutError:
        raise RuntimeError("That took too long to load. Try again.")
    except Exception as exc:
        if is_url:   # unknown site / direct stream: let ffmpeg try it as-is
            return f"**{_music_trim(raw, 80)}**", [{"title": raw, "query": raw, "duration": None, "requester": requester_id}]
        raise RuntimeError(f"Search failed: {_music_trim(exc, 150)}")
    tracks = _music_tracks_from_info(info, requester_id)
    if not tracks:
        raise RuntimeError("I couldn't find anything for that.")
    tracks = tracks[:MUSIC_MAX_PLAYLIST]
    if len(tracks) == 1:
        return f"**{_music_trim(tracks[0]['title'], 80)}**", tracks
    return f"playlist **{_music_trim(info.get('title') or 'playlist', 60)}**", tracks


# ----------------------------------------------------------------------------- voice + player loop
async def _music_connect(guild, channel):
    try:
        tts_opus_ready()
    except Exception:
        pass
    voice = guild.voice_client
    try:
        if voice and voice.is_connected():
            if voice.channel and voice.channel.id == channel.id:
                return True
            await voice.move_to(channel)
            return True
        if voice:   # half-dead connection
            try:
                await voice.disconnect(force=True)
            except Exception:
                pass
        await channel.connect(timeout=30, reconnect=True, self_deaf=True)
        if isinstance(channel, discord.StageChannel):
            try:
                await guild.me.edit(suppress=False)
            except Exception:
                pass
        return True
    except Exception:
        logger.exception("music connect failed guild=%s channel=%s", guild.id, channel.id)
        return False


async def _music_notice(session, text):
    """Tell the text channel something went wrong (at most once a minute, so it can't spam)."""
    if time.monotonic() - session.last_notice < 60 or not session.text_channel_id:
        return
    session.last_notice = time.monotonic()
    ch = bot.get_channel(session.text_channel_id)
    if ch is not None:
        try:
            await ch.send(embed=_music_embed(text), delete_after=60)
        except Exception:
            pass


async def _music_release_voice(guild):
    """Music is over: stop the audio. Leave the channel unless the TTS reader still needs it."""
    voice = guild.voice_client if guild is not None else None
    if voice is None:
        return
    try:
        voice.stop()
    except Exception:
        pass
    if guild.id in _tts_sessions:
        return   # TTS keeps this connection and starts talking again
    try:
        await voice.disconnect(force=True)
    except Exception:
        pass


async def _music_finish(session, guild, reason=None):
    """The player ended by itself (queue over, alone, lost connection): leave and clean up."""
    if _music_sessions.get(session.guild_id) is session:
        _music_sessions.pop(session.guild_id, None)
    session.stopping = True
    session.queue.clear()
    session.current = None
    await _music_release_voice(guild)
    if reason:
        await _music_notice(session, reason)


def _music_alone_too_long(session, guild):
    voice = guild.voice_client
    ch = voice.channel if voice else None
    if ch is None or any(not m.bot for m in ch.members):
        session.empty_since = None
        return False
    if session.empty_since is None:
        session.empty_since = time.monotonic()
        return False
    return time.monotonic() - session.empty_since >= MUSIC_EMPTY_SECONDS


async def _music_ensure_voice(session, guild):
    """Join the channel (a few tries). If we get disconnected later, the music ends."""
    voice = guild.voice_client
    if voice and voice.is_connected() and voice.channel:
        if voice.channel.id != session.channel_id:   # someone dragged the bot: follow the move
            session.channel_id = voice.channel.id
        session.connected_once = True
        session.connect_failures = 0
        return True
    if session.connected_once:
        await _music_finish(session, guild, "I lost the voice connection, so the music has stopped.")
        return False
    channel = guild.get_channel(session.channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(session.channel_id)
        except Exception:
            channel = None
    if channel is not None:
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.connect and perms.speak):
            await _music_finish(session, guild, f"I need **View Channel**, **Connect** and **Speak** in {channel.mention} to play music.")
            return False
        if await _music_connect(guild, channel):
            session.connected_once = True
            session.connect_failures = 0
            return True
    session.connect_failures += 1
    if session.connect_failures >= 3:
        await _music_finish(session, guild, "I couldn't join the voice channel, so the music has stopped.")
        return False
    await asyncio.sleep(3)
    return False


async def _music_player_loop(session):
    guild_id = session.guild_id
    loop = asyncio.get_running_loop()
    try:
        while not session.stopping:
            guild = bot.get_guild(guild_id)
            if guild is None:
                _music_sessions.pop(guild_id, None)
                return
            if not await _music_ensure_voice(session, guild):
                continue
            if _music_alone_too_long(session, guild):
                session.leave_reason = "Everyone left the voice channel, so I stopped the music."
                break

            if session.current is None:
                if not session.queue:
                    now = time.monotonic()
                    if session.idle_since is None:
                        session.idle_since = now
                    elif now - session.idle_since >= MUSIC_IDLE_SECONDS:
                        session.leave_reason = "The queue ended, so I left the voice channel. Use `/music play` to start again."
                        break
                    session.wake.clear()
                    try:
                        await asyncio.wait_for(session.wake.wait(), timeout=10)
                    except asyncio.TimeoutError:
                        pass
                    continue
                session.current = session.queue.pop(0)
            session.idle_since = None
            track = session.current

            try:
                resolved = await asyncio.wait_for(asyncio.to_thread(_music_resolve_blocking, track["query"]), timeout=75)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                session.fail_streak += 1
                logger.warning("music resolve failed (%s): %s", track.get("query"), exc)
                await _music_notice(session, f"⚠️ I couldn't play **{_music_trim(track.get('title'), 60)}** "
                                             f"and skipped it.\n`{_music_trim(exc, 160)}`")
                session.current = None   # bad tracks drop out, even in loop mode
                if session.fail_streak >= 3:   # everything failing (blocked IP, no JS runtime...): slow down
                    await asyncio.sleep(min(5 * session.fail_streak, 30))
                continue

            if resolved.get("title"):
                track["title"] = resolved["title"]
            if resolved.get("duration"):
                track["duration"] = int(resolved["duration"])
            track["page_url"] = resolved.get("page_url")

            voice = guild.voice_client
            if voice is None or not voice.is_connected():
                continue   # ensure_voice decides what happens next
            if voice.is_playing() or voice.is_paused():
                voice.stop()

            hdrs = {k: v for k, v in (resolved.get("headers") or {}).items()
                    if k.lower() in ("user-agent", "referer", "origin", "cookie", "authorization")}
            before = MUSIC_FFMPEG_BEFORE
            if hdrs:
                before += " -headers " + shlex.quote("".join(f"{k}: {v}\r\n" for k, v in hdrs.items()))
            try:
                raw_source = discord.FFmpegPCMAudio(
                    resolved["stream_url"], executable=tts_ffmpeg_path() or "ffmpeg",
                    before_options=before, options=MUSIC_FFMPEG_OPTIONS)
                source = discord.PCMVolumeTransformer(raw_source, volume=session.volume)
            except Exception as exc:
                logger.exception("music could not start ffmpeg")
                session.fail_streak += 1
                session.current = None
                await _music_notice(session, f"⚠️ I couldn't start ffmpeg: `{_music_trim(exc, 160)}`")
                await asyncio.sleep(5)
                continue

            done = asyncio.Event()

            def _after(err, _done=done):
                if err:
                    logger.warning("music playback error: %s", err)
                loop.call_soon_threadsafe(_done.set)

            session.skip_requested = False
            session.source = source
            session.paused_at = None
            session.paused_total = 0.0
            session.started_at = time.monotonic()
            try:
                voice.play(source, after=_after, **_music_opus_kwargs(voice))
            except TypeError:   # older discord.py without the encoder options
                voice.play(source, after=_after)
            while not done.is_set():
                try:
                    await asyncio.wait_for(done.wait(), timeout=15)
                except asyncio.TimeoutError:
                    if _music_alone_too_long(session, guild):   # nobody is listening any more
                        session.leave_reason = "Everyone left the voice channel, so I stopped the music."
                        session.stopping = True
                        try:
                            voice.stop()
                        except Exception:
                            pass

            played_for = time.monotonic() - session.started_at
            finished = session.current
            session.current = None
            session.source = None
            session.started_at = None
            if session.stopping:
                break

            vc_now = guild.voice_client
            dropped = vc_now is None or not vc_now.is_connected()
            if played_for < 3 and not session.skip_requested and not dropped:
                session.fail_streak += 1     # stream died right away
                await asyncio.sleep(2)
            else:
                session.fail_streak = 0

            if finished and not dropped:
                if session.fail_streak >= 1 and played_for < 3:
                    pass                                        # broken stream: drop it
                elif session.loop == "track" and not session.skip_requested:
                    session.queue.insert(0, finished)
                elif session.loop == "queue":
                    session.queue.append(finished)

        # we left the loop by ourselves (idle / alone): leave the channel and clean up
        if _music_sessions.get(guild_id) is session:
            await _music_finish(session, bot.get_guild(guild_id), session.leave_reason)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("music player loop crashed guild=%s", guild_id)
        if not session.stopping and _music_sessions.get(guild_id) is session:
            await asyncio.sleep(3)
            session.task = asyncio.create_task(_music_player_loop(session), name=f"music-{guild_id}")


def _music_start_session(guild_id, channel_id, text_channel_id=None):
    session = MusicSession(guild_id, channel_id, text_channel_id)
    _music_sessions[guild_id] = session
    session.task = asyncio.create_task(_music_player_loop(session), name=f"music-{guild_id}")
    return session


async def _music_end_session(guild):
    session = _music_sessions.pop(guild.id, None)
    if session is None:
        return False
    session.stopping = True
    session.queue.clear()
    session.wake.set()
    session.current = None
    if session.task and not session.task.done():
        session.task.cancel()
    await _music_release_voice(guild)
    return True


# ----------------------------------------------------------------------------- /music commands
music_group = discord.app_commands.Group(
    name="music",
    description="Music player (music role + staff only)",
    guild_only=True,
)


@music_group.command(name="play", description="Play a song, link or playlist (YouTube, SoundCloud, Spotify, any site...)")
@discord.app_commands.describe(
    query="A link (YouTube / SoundCloud / Spotify / website / playlist) or words to search for",
    source="Where to search when you type words instead of a link",
    channel="Voice channel to play in (default: your voice channel, or where I already am)",
    loop="Repeat: the song, the whole queue, or off",
    play_next="Put it at the front of the queue instead of the end",
    shuffle="Shuffle the songs of a playlist before adding them",
)
@discord.app_commands.rename(play_next="next")
@discord.app_commands.choices(
    source=[
        discord.app_commands.Choice(name="YouTube", value="youtube"),
        discord.app_commands.Choice(name="SoundCloud", value="soundcloud"),
    ],
    loop=[
        discord.app_commands.Choice(name="Song (repeat this song)", value="track"),
        discord.app_commands.Choice(name="Queue (repeat everything)", value="queue"),
        discord.app_commands.Choice(name="Off (play once)", value="off"),
    ],
)
async def music_play_slash(interaction: discord.Interaction, query: str,
                           source: Optional[discord.app_commands.Choice[str]] = None,
                           channel: Optional[discord.VoiceChannel] = None,
                           loop: Optional[discord.app_commands.Choice[str]] = None,
                           play_next: bool = False,
                           shuffle: bool = False):
    if not await _music_guard(interaction):
        return
    guild = interaction.guild
    missing = _music_missing_requirements()
    if missing:
        return await interaction.response.send_message(
            "🎵 The music player isn't set up on the host yet. Missing: " + ", ".join(missing), ephemeral=True)
    voice = guild.voice_client
    tts_here = guild.id in _tts_sessions
    if tts_here and (voice is None or not voice.is_connected()):
        return await interaction.response.send_message(
            "🎵 The TTS reader is reconnecting. Try again in a few seconds.", ephemeral=True)
    if _music_tts_conflict(guild):
        return await interaction.response.send_message(
            "🎵 TTS is set to rejoin its voice channel. Try again in a few seconds, or use `/leave` to turn TTS off first.",
            ephemeral=True)

    session = _music_sessions.get(guild.id)
    target = channel
    if tts_here and voice is not None and voice.channel is not None:
        # TTS already holds the bot in a channel: play in that same channel, for people who are in it
        mine = interaction.user.voice.channel if interaction.user.voice else None
        if mine is None or mine.id != voice.channel.id:
            return await interaction.response.send_message(
                f"I'm reading chat in {voice.channel.mention}. Join it to play music there "
                f"(TTS pauses while the music plays).", ephemeral=True)
        target = voice.channel
    elif target is None and session is None:
        target = interaction.user.voice.channel if interaction.user.voice else None
        if target is None:
            return await interaction.response.send_message(
                "Join a voice channel first, or pick one with the `channel` option.", ephemeral=True)
    if target is not None:
        perms = target.permissions_for(guild.me)
        if not (perms.view_channel and perms.connect and perms.speak):
            return await interaction.response.send_message(
                f"I need **View Channel**, **Connect** and **Speak** in {target.mention}.", ephemeral=True)

    await interaction.response.defer()
    try:
        label, tracks = await _music_expand(query, interaction.user.id, source.value if source else "youtube")
    except RuntimeError as exc:
        return await interaction.followup.send(f"❌ {exc}", ephemeral=True)
    except Exception as exc:
        logger.exception("music expand failed")
        return await interaction.followup.send(f"❌ Something went wrong: `{_music_trim(exc, 160)}`", ephemeral=True)

    if shuffle:
        random.shuffle(tracks)
    session = _music_sessions.get(guild.id)   # may have been created while we were loading
    if session is None:
        session = _music_start_session(guild.id, target.id, interaction.channel_id)
    elif target is not None and target.id != session.channel_id:
        session.channel_id = target.id            # move the player to the chosen channel
        voice = guild.voice_client
        if voice and voice.is_connected():
            try:
                await voice.move_to(target)
            except Exception:
                pass
    session.text_channel_id = interaction.channel_id
    if loop is not None:
        session.loop = loop.value

    room = MUSIC_MAX_QUEUE - len(session.queue)
    if room <= 0:
        return await interaction.followup.send(f"❌ The queue is full ({MUSIC_MAX_QUEUE} songs).", ephemeral=True)
    added = tracks[:room]
    if play_next:
        session.queue[0:0] = added
    else:
        session.queue.extend(added)
    session.wake.set()

    ahead = (0 if play_next else len(session.queue) - len(added)) + (1 if session.current else 0)
    where = "Playing now" if ahead == 0 else f"Added to the queue (position {ahead + 1})"
    extra = f"\n⚠️ Queue limit reached, added {len(added)} of {len(tracks)}." if len(added) < len(tracks) else ""
    count = f" · {len(added)} songs" if len(added) > 1 else ""
    loop_note = f"\n🔁 Loop: **{session.loop}**" if session.loop != "off" else ""
    tts_note = "\n🔇 TTS is paused until the music stops." if guild.id in _tts_sessions else ""
    await interaction.followup.send(embed=_music_embed(
        f"🎵 {where}: {label}{count}{extra}{loop_note}{tts_note}\nRequested by {interaction.user.mention}"))


@music_group.command(name="skip", description="Skip the current song")
@discord.app_commands.describe(amount="How many songs to skip (default 1)")
async def music_skip_slash(interaction: discord.Interaction, amount: discord.app_commands.Range[int, 1, 50] = 1):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    voice = interaction.guild.voice_client
    if session is None or session.current is None or voice is None:
        return await interaction.response.send_message("Nothing is playing right now.", ephemeral=True)
    title = _music_trim(session.current.get("title"), 70)
    if amount > 1:   # drop the next (amount-1) songs from the queue; in queue-loop they go to the back
        skipped = session.queue[: amount - 1]
        del session.queue[: amount - 1]
        if session.loop == "queue":
            session.queue.extend(skipped)
    session.skip_requested = True
    voice.stop()
    await interaction.response.send_message(embed=_music_embed(
        f"⏭️ Skipped **{title}**" + (f" and {amount - 1} more" if amount > 1 else "") + f"\nBy {interaction.user.mention}"))


@music_group.command(name="stop", description="Stop the music, clear the queue and leave the voice channel")
async def music_stop_slash(interaction: discord.Interaction):
    if not await _music_guard(interaction):
        return
    if not await _music_end_session(interaction.guild):
        return await interaction.response.send_message("The music player isn't running.", ephemeral=True)
    tail = "TTS is reading chat again." if interaction.guild.id in _tts_sessions else "I left the voice channel."
    await interaction.response.send_message(embed=_music_embed(
        f"⏹️ Stopped the music. {tail}\nBy {interaction.user.mention}"))


@music_group.command(name="pause", description="Pause the music")
async def music_pause_slash(interaction: discord.Interaction):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    voice = interaction.guild.voice_client
    if session is None or voice is None or not voice.is_playing():
        return await interaction.response.send_message("Nothing is playing right now.", ephemeral=True)
    voice.pause()
    session.paused_at = time.monotonic()
    await interaction.response.send_message(embed=_music_embed(f"⏸️ Paused by {interaction.user.mention}"))


@music_group.command(name="resume", description="Resume the music")
async def music_resume_slash(interaction: discord.Interaction):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    voice = interaction.guild.voice_client
    if session is None or voice is None or not voice.is_paused():
        return await interaction.response.send_message("The music isn't paused.", ephemeral=True)
    voice.resume()
    if session.paused_at:
        session.paused_total += time.monotonic() - session.paused_at
        session.paused_at = None
    await interaction.response.send_message(embed=_music_embed(f"▶️ Resumed by {interaction.user.mention}"))


@music_group.command(name="nowplaying", description="Show the song that's playing right now")
async def music_nowplaying_slash(interaction: discord.Interaction):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    if session is None or session.current is None:
        return await interaction.response.send_message("Nothing is playing right now.", ephemeral=True)
    t = session.current
    title = _music_trim(t.get("title"), 90)
    link = t.get("page_url")
    name = f"[{title}]({link})" if link and str(link).startswith("http") else title
    dur, elapsed = t.get("duration"), _music_elapsed(session)
    if dur:
        pos = min(9, int(elapsed / dur * 10))
        bar = "▬" * pos + "🔘" + "▬" * (9 - pos)
        timing = f"`{_music_fmt_duration(elapsed)}` {bar} `{_music_fmt_duration(dur)}`"
    else:
        timing = f"`{_music_fmt_duration(elapsed)}` · live / unknown length"
    requester = f"<@{t['requester']}>" if t.get("requester") else "?"
    state = "⏸️ Paused" if session.paused_at else "🎵 Playing"
    channel = interaction.guild.get_channel(session.channel_id)
    text = (f"{state}: {name}\n{timing}\n\nRequested by {requester}\n"
            f"Loop: **{session.loop}** · Volume: **{int(session.volume * 100)}%** · "
            f"Up next: **{len(session.queue)}**" + (f"\nChannel: {channel.mention}" if channel else ""))
    await interaction.response.send_message(embed=_music_embed(text, title="RNG  /  NOW PLAYING"))


@music_group.command(name="queue", description="Show the songs coming up")
@discord.app_commands.describe(page="Page number")
async def music_queue_slash(interaction: discord.Interaction, page: discord.app_commands.Range[int, 1, 100] = 1):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    if session is None or (session.current is None and not session.queue):
        return await interaction.response.send_message("The queue is empty. Use `/music play` to add something.", ephemeral=True)
    per = 10
    pages = max(1, (len(session.queue) + per - 1) // per)
    page = min(page, pages)
    lines = []
    if session.current:
        lines.append(f"**Now:** {_music_trim(session.current.get('title'), 70)}")
    start = (page - 1) * per
    for i, t in enumerate(session.queue[start:start + per], start=start + 1):
        lines.append(f"`{i}.` {_music_trim(t.get('title'), 70)}  ·  {_music_fmt_duration(t.get('duration'))}")
    if not session.queue:
        lines.append("_Nothing queued after this._")
    known = sum(t.get("duration") or 0 for t in session.queue)
    lines.append(f"\n{len(session.queue)} queued · {_music_fmt_duration(known)} known · loop **{session.loop}** · page {page}/{pages}")
    await interaction.response.send_message(embed=_music_embed("\n".join(lines), title="RNG  /  QUEUE"))


@music_group.command(name="loop", description="Repeat the current song, the whole queue, or nothing")
@discord.app_commands.describe(mode="Off (default): each song plays once, then I leave when the queue ends")
@discord.app_commands.choices(mode=[
    discord.app_commands.Choice(name="Off (play each song once)", value="off"),
    discord.app_commands.Choice(name="Song (repeat the current song)", value="track"),
    discord.app_commands.Choice(name="Queue (repeat everything)", value="queue"),
])
async def music_loop_slash(interaction: discord.Interaction, mode: discord.app_commands.Choice[str]):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    if session is None:
        return await interaction.response.send_message("The music player isn't running.", ephemeral=True)
    session.loop = mode.value
    await interaction.response.send_message(embed=_music_embed(f"🔁 Loop set to **{mode.name}** by {interaction.user.mention}"))


@music_group.command(name="volume", description="Change the volume")
@discord.app_commands.describe(percent="1 to 150 (default 50)")
async def music_volume_slash(interaction: discord.Interaction, percent: discord.app_commands.Range[int, 1, 150]):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    if session is None:
        return await interaction.response.send_message("The music player isn't running.", ephemeral=True)
    session.volume = percent / 100
    if session.source is not None:
        try:
            session.source.volume = session.volume
        except Exception:
            pass
    await interaction.response.send_message(embed=_music_embed(f"🔊 Volume set to **{percent}%** by {interaction.user.mention}"))


@music_group.command(name="shuffle", description="Shuffle the queue")
async def music_shuffle_slash(interaction: discord.Interaction):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    if session is None or len(session.queue) < 2:
        return await interaction.response.send_message("There aren't enough songs in the queue to shuffle.", ephemeral=True)
    random.shuffle(session.queue)
    await interaction.response.send_message(embed=_music_embed(f"🔀 Shuffled {len(session.queue)} songs ({interaction.user.mention})"))


@music_group.command(name="remove", description="Remove a song from the queue")
@discord.app_commands.describe(position="Its number in /music queue")
async def music_remove_slash(interaction: discord.Interaction, position: discord.app_commands.Range[int, 1, 1000]):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    if session is None or position > len(session.queue):
        return await interaction.response.send_message("There's no song at that position.", ephemeral=True)
    removed = session.queue.pop(position - 1)
    await interaction.response.send_message(embed=_music_embed(
        f"🗑️ Removed **{_music_trim(removed.get('title'), 70)}** ({interaction.user.mention})"))


@music_group.command(name="clear", description="Clear the queue (the current song keeps playing)")
async def music_clear_slash(interaction: discord.Interaction):
    if not await _music_guard(interaction):
        return
    session = _music_sessions.get(interaction.guild_id)
    if session is None or not session.queue:
        return await interaction.response.send_message("The queue is already empty.", ephemeral=True)
    count = len(session.queue)
    session.queue.clear()
    await interaction.response.send_message(embed=_music_embed(f"🧹 Cleared {count} songs ({interaction.user.mention})"))


bot.tree.add_command(music_group)


if not TOKEN:
    raise SystemExit(
        "RNG Bot cannot start: no bot token found. "
        "Set DISCORD_TOKEN in your host environment variables or in a .env file, then restart."
    )

# Exit right away when the host says stop/restart, so it can't hang on "Stopping".
_stop_requested = False


async def _tts_graceful_shutdown():
    """Let the sentence that is being spoken finish, then leave voice cleanly.
    Sticky stays on, so the bot rejoins by itself as soon as the update is done."""
    global _tts_shutting_down
    _tts_shutting_down = True
    try:
        clients = [g.voice_client for g in bot.guilds if g.voice_client is not None]
        waited = 0.0
        while waited < 3.0 and any(vc.is_playing() for vc in clients):
            await asyncio.sleep(0.2)
            waited += 0.2
        await asyncio.wait_for(
            asyncio.gather(*(vc.disconnect(force=True) for vc in clients), return_exceptions=True), timeout=2
        )
    except Exception:
        pass


def _exit_now(*_):
    global _stop_requested
    print("Stop requested, shutting down.", flush=True)
    if _stop_requested:
        os._exit(0)   # second stop signal: go right now
    _stop_requested = True
    import threading
    hard = threading.Timer(5.0, lambda: os._exit(0))   # never hang the host's "Stopping" state
    hard.daemon = True
    hard.start()
    loop = getattr(bot, "loop", None)
    if not isinstance(loop, asyncio.AbstractEventLoop) or not loop.is_running():
        os._exit(0)
    try:
        fut = asyncio.run_coroutine_threadsafe(_tts_graceful_shutdown(), loop)
        fut.add_done_callback(lambda _f: os._exit(0))   # saved (committed) data is already on disk
    except Exception:
        os._exit(0)


signal.signal(signal.SIGINT, _exit_now)
signal.signal(signal.SIGTERM, _exit_now)

bot.run(TOKEN)
