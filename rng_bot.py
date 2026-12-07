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
PING_BYPASS_EXTRA_ROLE_IDS = set()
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
        # Plain numbers default to minutes for timeout/tempmute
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
    }
    if unit not in multipliers:
        raise ValueError(f"Unknown duration unit: {unit}")
    return int(round(value * multipliers[unit]))


def format_duration_label(total_seconds):
    """Return a clean human-readable duration string."""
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
    # Partnership requirements panel is intentionally not auto-posted on startup.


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

    # Invite tracking only: welcome messages have intentionally been removed.
    inviter_text = await get_inviter_text(guild)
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
    entry = {
        "content": message.content or "",
        "author_name": str(message.author),
        "author_id": message.author.id,
        "avatar_url": message.author.display_avatar.url,
        "created_at": message.created_at,
        "deleted_at": discord.utils.utcnow(),
        "attachments": [attachment.url for attachment in message.attachments[:4]],
        "channel_id": message.channel.id,
        "message_id": message.id,
        # Save resolved mention names so +snipe shows who was pinged, not raw IDs.
        "mentioned_users": [
            f"{u.display_name} ({u.name})" if getattr(u, "display_name", None) != u.name else u.name
            for u in message.mentions
        ],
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
ARROW_IMAGES = {
    "rng_left": (
        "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"
        "YII="
    ),
    "rng_right": (
        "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
