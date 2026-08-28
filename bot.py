import discord
import aiohttp
from discord.ext import commands, tasks
import asyncio
import os
import json
import time
import re
import random
import io
import threading
from datetime import timedelta, datetime
from dotenv import load_dotenv
import mcstatus
from sqlalchemy import create_engine, Column, Integer, String, Float, Text
from sqlalchemy.orm import sessionmaker, declarative_base
import matplotlib.pyplot as plt
import pandas as pd

# ---------- Загрузка .env ----------
load_dotenv()
DISCORD_TOKEN = os.getenv('DISCORD_TOKEN')
MINECRAFT_SERVER_IP = os.getenv('MINECRAFT_SERVER_IP')
LOG_CHANNEL_ID = int(os.getenv('LOG_CHANNEL_ID', '0'))
APPEAL_CHANNEL_ID = os.getenv('APPEAL_CHANNEL_ID')
if APPEAL_CHANNEL_ID:
    APPEAL_CHANNEL_ID = int(APPEAL_CHANNEL_ID)
FLASK_PORT = int(os.getenv('FLASK_PORT', '5000'))

# ---------- База данных ----------
DATABASE_URL = 'sqlite:///bot_data.db'
engine = create_engine(DATABASE_URL, echo=False)
Session = sessionmaker(bind=engine)
Base = declarative_base()

class WarningDB(Base):
    __tablename__ = 'warnings'
    id = Column(Integer, primary_key=True)
    guild_id = Column(String)
    user_id = Column(String)
    moderator = Column(String)
    reason = Column(String)
    timestamp = Column(Float)

class ReputationDB(Base):
    __tablename__ = 'reputation'
    id = Column(Integer, primary_key=True)
    guild_id = Column(String)
    user_id = Column(String)
    points = Column(Integer, default=0)

class UserLevelDB(Base):
    __tablename__ = 'levels'
    id = Column(Integer, primary_key=True)
    guild_id = Column(String)
    user_id = Column(String)
    xp = Column(Integer, default=0)
    level = Column(Integer, default=1)
    last_message = Column(Float, default=0.0)

class ServerStatsDB(Base):
    __tablename__ = 'server_stats'
    id = Column(Integer, primary_key=True)
    timestamp = Column(Float)
    players = Column(Integer)

class JokeDB(Base):
    __tablename__ = 'jokes'
    id = Column(Integer, primary_key=True)
    author_id = Column(String)
    content = Column(Text, default='')
    attachment_url = Column(Text, default='')
    status = Column(String, default='pending')
    joke_id = Column(Integer, nullable=True)
    created_at = Column(Float, default=lambda: time.time())

class QuoteDB(Base):
    __tablename__ = 'quotes'
    id = Column(Integer, primary_key=True)
    author_id = Column(String)
    content = Column(Text)
    created_at = Column(Float, default=lambda: time.time())
    
class NoteDB(Base):
    __tablename__ = 'notes'
    id = Column(Integer, primary_key=True)
    guild_id = Column(String)
    user_id = Column(String)
    author_id = Column(String)
    content = Column(Text)
    created_at = Column(Float, default=lambda: time.time())

Base.metadata.create_all(engine)

# ---------- Intents ----------
intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)

# ---------- Конфигурация ----------
CONFIG_FILE = 'bot_config.json'
DEFAULT_CONFIG = {
    'maintenance_mode': False,
    'game_chat_channel_id': None,
    'server_alert_channel_id': None,
    'server_alert_enabled': True,
    'server_alert_ping_here': False,
    'require_check_before_ban': True,
    'log_channel': LOG_CHANNEL_ID if LOG_CHANNEL_ID != 0 else None,
    'logging_enabled': True,
    'log_events': {
        'member_join': True, 'member_leave': True,
        'ban': True, 'kick': True, 'mute': True, 'warn': True,
        'errors': True, 'message_delete': True, 'message_edit': True
    },
    'auto_role_id': None,
    'welcome_channel_id': None,
    'welcome_message': 'Добро пожаловать, {member.mention}!',
    'moderation': {
        'swear_words': ['негр'],
        'swear_action': 'warn',
        'spam_limit': 5,
        'spam_action': 'mute'
    },
    'appeal_channel': APPEAL_CHANNEL_ID,
    'ticket_category_id': None,
    'watchlist': [],
    'reaction_roles': {},
    'chat_filter_channel_id': None,
    'auto_mute_immune_role_id': None,
    'currency_name': 'монет',
    'daily_bonus': 10,
    'shop_roles': {},
    'temp_vc_trigger_id': None,
    'temp_vc_category_id': None,
    'private_vc_control_channel_id': None,
    'admin_panel_channel_id': None,
    'admin_panel_friend_id': None,
    'mod_role_id': None,
    'admin_role_id': None,
    'owner_role_id': None,
    'announcement_channel_id': 1476990077191065713,
    'interrogation_channels': [],
    'lockdown_state': False,
    'admin_panel_message_id': None,
    'blocked_file_extensions': ['.exe', '.bat', '.sh', '.apk']
}

config = DEFAULT_CONFIG.copy()

def load_config():
    global config
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            loaded = json.load(f)
            for key, value in DEFAULT_CONFIG.items():
                if key not in loaded:
                    loaded[key] = value
            config = loaded
            save_config()
    except (FileNotFoundError, json.JSONDecodeError):
        config = DEFAULT_CONFIG.copy()
        save_config()

def save_config():
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=4, ensure_ascii=False)

async def log_to_channel(message_or_embed, guild: discord.Guild = None):
    if not config['logging_enabled'] or not config['log_channel']:
        return
    if guild is None:
        for g in bot.guilds:
            guild = g
            break
    if guild is None:
        return
    channel = guild.get_channel(config['log_channel'])
    if channel:
        try:
            if isinstance(message_or_embed, discord.Embed):
                await channel.send(embed=message_or_embed)
            else:
                await channel.send(message_or_embed)
        except Exception as e:
            print(f'Ошибка лога: {e}')

# ---------- Вспомогательные функции ----------
def parse_duration(duration_str: str):
    if not duration_str:
        return None
    duration_str = duration_str.strip().lower()
    if duration_str.isdigit():
        return timedelta(minutes=int(duration_str))
    pattern = r'(\d+)\s*(сек|сек\.|с|мин|мин\.|м|час|ч|ч\.|день|дн|д|нед|неделя|мес|месяц|часа|часов|минуты|минут|секунды|секунд)'
    match = re.match(pattern, duration_str)
    if not match:
        return None
    value = int(match.group(1))
    unit = match.group(2)
    if unit in ('сек', 'сек.', 'с', 'секунды', 'секунд'):
        return timedelta(seconds=value)
    elif unit in ('мин', 'мин.', 'м', 'минуты', 'минут'):
        return timedelta(minutes=value)
    elif unit in ('час', 'ч', 'ч.', 'часа', 'часов'):
        return timedelta(hours=value)
    elif unit in ('день', 'дн', 'д'):
        return timedelta(days=value)
    elif unit in ('нед', 'неделя'):
        return timedelta(weeks=value)
    elif unit in ('мес', 'месяц'):
        return timedelta(days=value * 30)
    return None
    
def format_timedelta(delta: timedelta) -> str:
    total_seconds = int(delta.total_seconds())
    if total_seconds < 60:
        return f'{total_seconds} сек.'
    elif total_seconds < 3600:
        return f'{total_seconds // 60} мин.'
    elif total_seconds < 86400:
        return f'{total_seconds // 3600} ч.'
    else:
        return f'{total_seconds // 86400} дн.'

def can_mute(member: discord.Member) -> bool:
    if member.id == member.guild.owner_id:
        return False
    immune_role_id = config.get('auto_mute_immune_role_id')
    if immune_role_id:
        role = member.guild.get_role(immune_role_id)
        if role and role in member.roles:
            return False
    return True

# ---------- Aternos ----------
async def get_server_status():
    return {'online': server_online}

# ---------- Временные баны ----------
TEMP_BANS_FILE = 'temp_bans.json'
temp_bans = {}
last_check = {}
server_online = False

def load_temp_bans():
    global temp_bans
    try:
        with open(TEMP_BANS_FILE, 'r', encoding='utf-8') as f:
            temp_bans = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        temp_bans = {}

def save_temp_bans():
    with open(TEMP_BANS_FILE, 'w', encoding='utf-8') as f:
        json.dump(temp_bans, f, indent=4, ensure_ascii=False)

async def schedule_unban(guild_id: int, user_id: int, end_time: float):
    now = time.time()
    wait = end_time - now
    if wait > 0:
        await asyncio.sleep(wait)
    guild = bot.get_guild(guild_id)
    if guild:
        try:
            user = await bot.fetch_user(user_id)
            await guild.unban(user, reason="Временный бан истёк.")
            if str(guild_id) in temp_bans and str(user_id) in temp_bans[str(guild_id)]:
                del temp_bans[str(guild_id)][str(user_id)]
                save_temp_bans()
            print(f'Разбанен {user} в {guild}')
        except discord.NotFound:
            print(f'Пользователь {user_id} не забанен или уже разбанен.')
        except Exception as e:
            print(f'Ошибка при разбане {user_id}: {e}')

def restore_temp_bans():
    now = time.time()
    for guild_id, users in temp_bans.items():
        for user_id, data in list(users.items()):
            end_time = data['end_time']
            if end_time > now:
                asyncio.create_task(schedule_unban(int(guild_id), int(user_id), end_time))
            else:
                del temp_bans[guild_id][user_id]
    save_temp_bans()

# ---------- АДМИН-ПАНЕЛЬ ----------
from discord import app_commands
from discord.ui import Modal, TextInput, Select, View, Button
from discord import PermissionOverwrite

admin_panel_message_id = None

# ---------- Вспомогательные функции ----------
async def resolve_member(interaction: discord.Interaction, raw: str) -> discord.Member:
    raw = raw.strip()
    guild = interaction.guild
    if raw.startswith('<@') and raw.endswith('>'):
        uid = raw.strip('<@!>')
        try:
            return guild.get_member(int(uid))
        except:
            pass
    try:
        member = guild.get_member(int(raw))
        if member:
            return member
    except:
        pass
    raw_lower = raw.lower()
    for member in guild.members:
        if raw_lower == member.name.lower() or (member.nick and raw_lower == member.nick.lower()):
            return member
    for member in guild.members:
        if member.name.lower().startswith(raw_lower) or (member.nick and member.nick.lower().startswith(raw_lower)):
            return member
    return None

async def resolve_channel(interaction: discord.Interaction, raw: str) -> discord.TextChannel:
    raw = raw.strip()
    guild = interaction.guild
    if raw.startswith('<#') and raw.endswith('>'):
        raw = raw[2:-1]
        try:
            ch = guild.get_channel(int(raw))
            if isinstance(ch, discord.TextChannel):
                return ch
        except:
            pass
    try:
        ch = guild.get_channel(int(raw))
        if isinstance(ch, discord.TextChannel):
            return ch
    except:
        pass
    for channel in guild.text_channels:
        if raw.lower() == channel.name.lower():
            return channel
    return None

# ---------- Модальные окна ----------
class AddRoleModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Добавить роль")
        self.guild = guild
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        all_roles = [r for r in self.guild.roles if r.name != "@everyone"]
        if not all_roles:
            return await interaction.response.send_message("❌ Нет доступных ролей.", ephemeral=True)
        options = [discord.SelectOption(label=r.name, value=str(r.id)) for r in all_roles[:25]]
        view = View()
        view.add_item(RoleSelectForAdd(self.guild, member, options))
        await interaction.response.send_message("Выберите роль для добавления:", view=view, ephemeral=True)

class RoleSelectForAdd(Select):
    def __init__(self, guild, member, options):
        super().__init__(placeholder="Выберите роль...", options=options)
        self.guild = guild
        self.member = member
    async def callback(self, interaction: discord.Interaction):
        role = self.guild.get_role(int(self.values[0]))
        if not role:
            return await interaction.response.send_message("❌ Роль не найдена.", ephemeral=True)
        try:
            await self.member.add_roles(role)
            await interaction.response.send_message(f"✅ Роль {role.mention} добавлена {self.member.mention}.", ephemeral=True)
            await log_to_channel(f'➕ {interaction.user} добавил роль {role.name} пользователю {self.member}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class RemoveRoleModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Удалить роль")
        self.guild = guild
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        removable = [r for r in member.roles if r.name != "@everyone"]
        if not removable:
            return await interaction.response.send_message("❌ У участника нет ролей.", ephemeral=True)
        options = [discord.SelectOption(label=r.name, value=str(r.id)) for r in removable[:25]]
        view = View()
        view.add_item(RoleSelectForRemove(self.guild, member, options))
        await interaction.response.send_message("Выберите роль для удаления:", view=view, ephemeral=True)

class RoleSelectForRemove(Select):
    def __init__(self, guild, member, options):
        super().__init__(placeholder="Выберите роль для снятия...", options=options)
        self.guild = guild
        self.member = member
    async def callback(self, interaction: discord.Interaction):
        role = self.guild.get_role(int(self.values[0]))
        if not role:
            return await interaction.response.send_message("❌ Роль не найдена.", ephemeral=True)
        try:
            await self.member.remove_roles(role)
            await interaction.response.send_message(f"✅ Роль {role.mention} снята с {self.member.mention}.", ephemeral=True)
            await log_to_channel(f'➖ {interaction.user} снял роль {role.name} с {self.member}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class KickModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Кикнуть участника")
        self.guild = guild
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)
        self.reason_input = TextInput(label="Причина", required=False, max_length=512)
        self.add_item(self.reason_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        reason = self.reason_input.value or "Не указана"
        try:
            await member.kick(reason=reason)
            await interaction.response.send_message(f"👢 {member.mention} кикнут. Причина: {reason}", ephemeral=True)
            await log_to_channel(f'👢 {interaction.user} кикнул {member}. Причина: {reason}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class BanModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Забанить участника")
        self.guild = guild
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)
        self.duration_input = TextInput(label="Длительность (например, 3д, 1ч, пусто=навсегда)", required=False)
        self.add_item(self.duration_input)
        self.reason_input = TextInput(label="Причина", required=False, max_length=512)
        self.add_item(self.reason_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        reason = self.reason_input.value or "Не указана"
        dur_str = self.duration_input.value.strip()
        delta = parse_duration(dur_str) if dur_str else None
        try:
            await member.ban(reason=reason)
            if delta:
                end_time = time.time() + delta.total_seconds()
                guild_id = str(interaction.guild_id)
                user_id = str(member.id)
                temp_bans.setdefault(guild_id, {})[user_id] = {'end_time': end_time, 'reason': reason}
                save_temp_bans()
                asyncio.create_task(schedule_unban(interaction.guild_id, member.id, end_time))
                dur_text = format_timedelta(delta)
            else:
                dur_text = "Навсегда"
            await interaction.response.send_message(f"🔨 {member.mention} забанен. Длительность: {dur_text}. Причина: {reason}", ephemeral=True)
            await log_to_channel(f'🔨 {interaction.user} забанил {member} на {dur_text}. Причина: {reason}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class MuteModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Замутить участника")
        self.guild = guild
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)
        self.duration_input = TextInput(label="Длительность (10м, 1ч, 1д)", required=True)
        self.add_item(self.duration_input)
        self.reason_input = TextInput(label="Причина", required=False, max_length=512)
        self.add_item(self.reason_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        delta = parse_duration(self.duration_input.value.strip())
        if not delta:
            return await interaction.response.send_message("❌ Неверный формат длительности.", ephemeral=True)
        reason = self.reason_input.value or "Не указана"
        try:
            await member.timeout(delta, reason=reason)
            await interaction.response.send_message(f"🔇 {member.mention} замучен на {format_timedelta(delta)}. Причина: {reason}", ephemeral=True)
            await log_to_channel(f'🔇 {interaction.user} замутил {member} на {format_timedelta(delta)}. Причина: {reason}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class UnmuteModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Размутить участника")
        self.guild = guild
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        try:
            await member.timeout(None)
            await interaction.response.send_message(f"🔈 Тайм-аут с {member.mention} снят.", ephemeral=True)
            await log_to_channel(f'🔈 {interaction.user} снял тайм-аут с {member}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class ClearMessagesModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Очистка чата")
        self.guild = guild
        self.channel_input = TextInput(label="ID канала или #упоминание", required=True)
        self.add_item(self.channel_input)
        self.amount_input = TextInput(label="Количество сообщений (1-100)", required=True)
        self.add_item(self.amount_input)

    async def on_submit(self, interaction: discord.Interaction):
        channel = await resolve_channel(interaction, self.channel_input.value)
        if not channel:
            return await interaction.response.send_message("❌ Канал не найден.", ephemeral=True)
        try:
            amount = int(self.amount_input.value)
        except:
            return await interaction.response.send_message("❌ Введите число.", ephemeral=True)
        if not 1 <= amount <= 100:
            return await interaction.response.send_message("❌ Число от 1 до 100.", ephemeral=True)
        try:
            deleted = await channel.purge(limit=amount)
            await interaction.response.send_message(f"✅ Удалено {len(deleted)} сообщений в {channel.mention}.", ephemeral=True)
            await log_to_channel(f'🗑️ {interaction.user} очистил {len(deleted)} сообщений в #{channel.name}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class AnnouncementModal(Modal):
    def __init__(self):
        super().__init__(title="Отправить объявление")
        self.title_input = TextInput(label="Заголовок", required=True)
        self.add_item(self.title_input)
        self.desc_input = TextInput(label="Описание", style=discord.TextStyle.long, required=False)
        self.add_item(self.desc_input)
        self.fields_input = TextInput(label="Поля (field1|value1; field2|value2)", required=False)
        self.add_item(self.fields_input)
        self.color_input = TextInput(label="Цвет (HEX, без #)", required=False, default="blue")
        self.add_item(self.color_input)
        self.image_input = TextInput(label="Ссылка на картинку", required=False)
        self.add_item(self.image_input)

    async def on_submit(self, interaction: discord.Interaction):
        embed = discord.Embed(title=self.title_input.value, description=self.desc_input.value, color=discord.Color.blue())
        try:
            if self.color_input.value:
                embed.color = discord.Color(int(self.color_input.value.strip('#'), 16))
        except:
            pass
        if self.fields_input.value:
            for pair in self.fields_input.value.split(';'):
                if '|' in pair:
                    name, value = pair.split('|', 1)
                    embed.add_field(name=name.strip(), value=value.strip(), inline=False)
        if self.image_input.value:
            embed.set_image(url=self.image_input.value)
        channel = interaction.guild.get_channel(config.get('announcement_channel_id'))
        if not channel:
            return await interaction.response.send_message("❌ Канал объявлений не найден.", ephemeral=True)
        try:
            await channel.send(embed=embed)
            await interaction.response.send_message("✅ Объявление отправлено.", ephemeral=True)
            await log_to_channel(f'📢 {interaction.user} отправил объявление в #{channel.name}', interaction.guild)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class PollModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Создать опрос")
        self.guild = guild
        self.question_input = TextInput(label="Вопрос", required=True)
        self.add_item(self.question_input)
        self.options_input = TextInput(label="Варианты через запятую (макс. 9)", required=True)
        self.add_item(self.options_input)
        self.duration_input = TextInput(label="Длительность (например, 10м)", required=False)
        self.add_item(self.duration_input)
        self.channel_input = TextInput(label="ID канала или #упоминание", required=True)
        self.add_item(self.channel_input)

    async def on_submit(self, interaction: discord.Interaction):
        channel = await resolve_channel(interaction, self.channel_input.value)
        if not channel:
            return await interaction.response.send_message("❌ Канал не найден.", ephemeral=True)
        options = [opt.strip() for opt in self.options_input.value.split(',') if opt.strip()]
        if len(options) < 2 or len(options) > 9:
            return await interaction.response.send_message("❌ Нужно от 2 до 9 вариантов.", ephemeral=True)
        delta = None
        if self.duration_input.value:
            delta = parse_duration(self.duration_input.value.strip())
        emoji_list = ['1️⃣','2️⃣','3️⃣','4️⃣','5️⃣','6️⃣','7️⃣','8️⃣','9️⃣']
        embed = discord.Embed(title='📊 Опрос', description=self.question_input.value, color=discord.Color.blue())
        for i, opt in enumerate(options):
            embed.add_field(name=f'{emoji_list[i]} {opt}', value='\u200b', inline=False)
        if delta:
            embed.set_footer(text=f'Опрос закончится через {format_timedelta(delta)}')
        msg = await channel.send(embed=embed)
        for i in range(len(options)):
            await msg.add_reaction(emoji_list[i])
        await interaction.response.send_message("✅ Опрос создан.", ephemeral=True)

class NotesModal(Modal):
    def __init__(self, guild: discord.Guild, action: str):
        super().__init__(title=f"Заметки: {action}")
        self.guild = guild
        self.action = action
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)
        if action == "add":
            self.note_input = TextInput(label="Текст заметки", style=discord.TextStyle.long, required=True)
            self.add_item(self.note_input)
        elif action == "delete":
            self.note_id_input = TextInput(label="ID заметки для удаления", required=True)
            self.add_item(self.note_id_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        session = Session()
        if self.action == "add":
            note = NoteDB(guild_id=str(interaction.guild_id), user_id=str(member.id), author_id=str(interaction.user.id), content=self.note_input.value)
            session.add(note)
            session.commit()
            await interaction.response.send_message(f"✅ Заметка добавлена для {member.mention}.", ephemeral=True)
            await log_to_channel(f'📝 {interaction.user} добавил заметку для {member}: {self.note_input.value[:50]}...', interaction.guild)
        elif self.action == "delete":
            try:
                note_id = int(self.note_id_input.value)
                note = session.query(NoteDB).filter_by(id=note_id, guild_id=str(interaction.guild_id)).first()
                if not note:
                    return await interaction.response.send_message("❌ Заметка не найдена.", ephemeral=True)
                session.delete(note)
                session.commit()
                await interaction.response.send_message("✅ Заметка удалена.", ephemeral=True)
                await log_to_channel(f'📝 {interaction.user} удалил заметку #{note_id}', interaction.guild)
            except ValueError:
                await interaction.response.send_message("❌ Неверный ID.", ephemeral=True)
        elif self.action == "view":
            notes = session.query(NoteDB).filter_by(guild_id=str(interaction.guild_id), user_id=str(member.id)).all()
            if not notes:
                return await interaction.response.send_message("Нет заметок.", ephemeral=True)
            text = "\n".join([f"**{n.id}.** {n.content} (от <@{n.author_id}>, <t:{int(n.created_at)}:R>)" for n in notes])
            await interaction.response.send_message(f"Заметки для {member.mention}:\n{text[:2000]}", ephemeral=True)
        session.close()

class InterrogationModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Режим допроса")
        self.guild = guild
        self.member_input = TextInput(label="Участник (@упоминание или ID)", required=True)
        self.add_item(self.member_input)
        self.reason_input = TextInput(label="Причина допроса", required=True)
        self.add_item(self.reason_input)

    async def on_submit(self, interaction: discord.Interaction):
        member = await resolve_member(interaction, self.member_input.value)
        if not member:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        overwrites = {
            interaction.guild.default_role: PermissionOverwrite(view_channel=False, connect=False),
            interaction.guild.me: PermissionOverwrite(view_channel=True, connect=True, manage_channels=True),
            member: PermissionOverwrite(view_channel=True, connect=True)
        }
        category = interaction.guild.get_channel(config.get('temp_vc_category_id'))
        try:
            channel = await interaction.guild.create_voice_channel('꒰🎭꒱-⑅-допрос', overwrites=overwrites, category=category)
        except Exception as e:
            return await interaction.response.send_message(f"❌ Не удалось создать канал: {e}", ephemeral=True)
        try:
            await member.edit(roles=[])
        except Exception as e:
            await channel.delete()
            return await interaction.response.send_message(f"❌ Не удалось изменить роли: {e}", ephemeral=True)
        for ch in interaction.guild.text_channels:
            await ch.set_permissions(member, send_messages=False, add_reactions=False)
        try:
            await member.move_to(channel)
        except:
            pass
        embed = discord.Embed(title="🎭 Режим допроса", description=f"Участник {member.mention} помещён в допрос.", color=discord.Color.red())
        embed.add_field(name="Причина", value=self.reason_input.value)
        embed.add_field(name="Канал", value=channel.mention)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        await log_to_channel(f'🎭 {interaction.user} поместил {member} в допрос. Причина: {self.reason_input.value}', interaction.guild)

class LogsModal(Modal):
    def __init__(self, guild: discord.Guild):
        super().__init__(title="Просмотр логов")
        self.guild = guild
        self.action_input = TextInput(label="Тип действия (ban, kick, mute, clear...)", required=False)
        self.add_item(self.action_input)
        self.limit_input = TextInput(label="Количество записей (макс. 50)", required=False, default="10")
        self.add_item(self.limit_input)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            limit = int(self.limit_input.value or 10)
            limit = min(limit, 50)
        except:
            return await interaction.response.send_message("❌ Неверное число.", ephemeral=True)
        action_filter = self.action_input.value.strip().lower() if self.action_input.value else None
        try:
            entries = []
            async for entry in self.guild.audit_logs(limit=limit):
                if action_filter and action_filter not in entry.action.name.lower():
                    continue
                entries.append(entry)
            if not entries:
                return await interaction.response.send_message("Нет записей.", ephemeral=True)
            log_text = "\n".join([f"`{entry.action.name}` от {entry.user} на {entry.target} ({discord.utils.format_dt(entry.created_at)})" for entry in entries[:10]])
            await interaction.response.send_message(f"Последние логи:\n{log_text[:2000]}", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ У бота нет прав на просмотр журнала аудита.", ephemeral=True)

# ---------- Кнопки панели ----------
class AdminPanelView(View):
    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=None)
        self.guild = guild

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        allowed = [self.guild.owner_id, config.get('admin_panel_friend_id')]
        if interaction.user.id not in allowed:
            await interaction.response.send_message("❌ У вас нет доступа к админ-панели.", ephemeral=True)
            return False
        return True

    @discord.ui.button(emoji="➕", style=discord.ButtonStyle.success, custom_id="admin_add_role")
    async def btn_add_role(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(AddRoleModal(self.guild))

    @discord.ui.button(emoji="➖", style=discord.ButtonStyle.danger, custom_id="admin_remove_role")
    async def btn_remove_role(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(RemoveRoleModal(self.guild))

    @discord.ui.button(emoji="👢", style=discord.ButtonStyle.primary, custom_id="admin_kick")
    async def btn_kick(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(KickModal(self.guild))

    @discord.ui.button(emoji="🔨", style=discord.ButtonStyle.danger, custom_id="admin_ban")
    async def btn_ban(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(BanModal(self.guild))

    @discord.ui.button(emoji="🔇", style=discord.ButtonStyle.primary, custom_id="admin_mute")
    async def btn_mute(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(MuteModal(self.guild))

    @discord.ui.button(emoji="🔈", style=discord.ButtonStyle.primary, custom_id="admin_unmute")
    async def btn_unmute(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(UnmuteModal(self.guild))

    @discord.ui.button(emoji="🗑️", style=discord.ButtonStyle.secondary, custom_id="admin_clear")
    async def btn_clear(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(ClearMessagesModal(self.guild))

    @discord.ui.button(emoji="📢", style=discord.ButtonStyle.success, custom_id="admin_announce")
    async def btn_announce(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(AnnouncementModal())

    @discord.ui.button(emoji="🔄", style=discord.ButtonStyle.danger, custom_id="admin_restart")
    async def btn_restart(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_message("Перезагружаю бота...", ephemeral=True)
        await bot.close()

    @discord.ui.button(emoji="📜", style=discord.ButtonStyle.primary, custom_id="admin_logs")
    async def btn_logs(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(LogsModal(self.guild))

    @discord.ui.button(emoji="📊", style=discord.ButtonStyle.primary, custom_id="admin_poll")
    async def btn_poll(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(PollModal(self.guild))

    @discord.ui.button(emoji="📝", style=discord.ButtonStyle.primary, custom_id="admin_notes")
    async def btn_notes(self, interaction: discord.Interaction, button: Button):
        options = [
            discord.SelectOption(label="Добавить заметку", value="add"),
            discord.SelectOption(label="Удалить заметку", value="delete"),
            discord.SelectOption(label="Посмотреть заметки", value="view")
        ]
        select = Select(placeholder="Выберите действие", options=options)
        async def notes_callback(interaction: discord.Interaction):
            await interaction.response.send_modal(NotesModal(self.guild, select.values[0]))
        select.callback = notes_callback
        view = View()
        view.add_item(select)
        await interaction.response.send_message("Выберите действие с заметками:", view=view, ephemeral=True)

    @discord.ui.button(emoji="🎭", style=discord.ButtonStyle.danger, custom_id="admin_interrogate")
    async def btn_interrogate(self, interaction: discord.Interaction, button: Button):
        await interaction.response.send_modal(InterrogationModal(self.guild))

    @discord.ui.button(emoji="🛡️", style=discord.ButtonStyle.danger, custom_id="admin_lockdown")
    async def btn_lockdown(self, interaction: discord.Interaction, button: Button):
        await toggle_lockdown(interaction)

async def toggle_lockdown(interaction: discord.Interaction):
    guild = interaction.guild
    lockdown = config.get('lockdown_state', False)
    if lockdown:
        for channel in guild.text_channels:
            await channel.set_permissions(guild.default_role, overwrite=PermissionOverwrite(send_messages=True, read_messages=True))
        config['lockdown_state'] = False
        await interaction.response.send_message("🔓 Режим тишины отключён. Каналы открыты.", ephemeral=True)
    else:
        for channel in guild.text_channels:
            await channel.set_permissions(guild.default_role, send_messages=False)
        config['lockdown_state'] = True
        await interaction.response.send_message("🔒 Режим тишины активирован. Все каналы закрыты для @everyone.", ephemeral=True)
    save_config()

# ---------- АДМИН-ПАНЕЛЬ (восстановление) ----------
async def restore_admin_panel(guild: discord.Guild):
    global admin_panel_message_id
    channel_id = config.get('admin_panel_channel_id')
    if not channel_id:
        return
    channel = guild.get_channel(int(channel_id))
    if not channel:
        return

    saved_msg_id = config.get('admin_panel_message_id')
    if saved_msg_id:
        try:
            old_msg = await channel.fetch_message(int(saved_msg_id))
            view = AdminPanelView(guild)
            bot.add_view(view, message_id=old_msg.id)
            admin_panel_message_id = old_msg.id
            print(f"✅ Админ-панель восстановлена в #{channel.name}")
            return
        except:
            pass

    embed = discord.Embed(
        title="🔧 Админ-панель",
        description=(
            "**Управление сервером без команд**\n"
            "➕ — Добавить роль\n"
            "➖ — Удалить роль\n"
            "👢 — Кикнуть\n"
            "🔨 — Забанить\n"
            "🔇 — Замутить\n"
            "🔈 — Размутить\n"
            "🗑️ — Очистить чат\n"
            "📢 — Отправить объявление\n"
            "🔄 — Перезагрузить бота\n"
            "📜 — Просмотр логов\n"
            "📊 — Создать опрос\n"
            "📝 — Заметки об участнике\n"
            "🎭 — Режим допроса\n"
            "🛡️ — Режим тишины (Lockdown)"
        ),
        color=discord.Color.dark_purple()
    )
    view = AdminPanelView(guild)
    try:
        msg = await channel.send(embed=embed, view=view)
        admin_panel_message_id = msg.id
        bot.add_view(view, message_id=msg.id)
        config['admin_panel_message_id'] = msg.id
        save_config()
        print(f"✅ Админ-панель создана в #{channel.name}")
    except Exception as e:
        print(f"❌ Ошибка создания панели: {e}")

# ---------- Команды ----------
@bot.command(name='setadminpanel')
@commands.has_permissions(administrator=True)
async def set_admin_panel_channel(ctx, channel: discord.TextChannel):
    config['admin_panel_channel_id'] = channel.id
    config['admin_panel_message_id'] = None
    save_config()
    await ctx.send(f'✅ Канал админ-панели: {channel.mention}')
    await restore_admin_panel(ctx.guild)

@bot.command(name='adminpanel')
async def show_admin_panel(ctx):
    allowed_ids = [ctx.guild.owner_id, config.get('admin_panel_friend_id')]
    if ctx.author.id not in allowed_ids:
        return await ctx.send("❌ У вас нет доступа к админ-панели.")
    await restore_admin_panel(ctx.guild)

# ---------- События ----------
@bot.event
async def on_ready():
    print(f'RWBot запущен.')
    load_config()
    
    print(f'Количество серверов: {len(bot.guilds)}')
    for guild in bot.guilds:
        print(f'Работает на сервере = {guild.name}')
    
    load_temp_bans()
    restore_temp_bans()
    
    if not server_alert_loop.is_running():
        server_alert_loop.start()
    if not watchlist_check.is_running():
        watchlist_check.start()
    if not record_server_stats.is_running():
        record_server_stats.start()

    for guild in bot.guilds:
        await restore_admin_panel(guild)
        
    print("Инициализация Aternos...")
    print("Успешно.")

# ---------- Оповещения о сервере ----------
async def relay_server_alert(content: str, online: bool):
    global server_online
    server_online = online

    if not config.get('server_alert_enabled', True):
        return
    alert_channel_id = config.get('server_alert_channel_id')
    if not alert_channel_id:
        return
    channel = bot.get_channel(int(alert_channel_id))
    if not channel:
        return
    if online:
        embed = discord.Embed(
            title='🟢 Сервер Aternos запущен!',
            description='Сервер теперь онлайн. Можно заходить!',
            color=discord.Color.green()
        )
        if config.get('server_alert_ping_here', False):
            embed.description = '@here ' + embed.description
    else:
        embed = discord.Embed(
            title='🔴 Сервер Aternos выключен',
            description='Сервер остановлен.',
            color=discord.Color.red()
        )
        if config.get('server_alert_ping_here', False):
            embed.description = '@here ' + embed.description
    try:
        await channel.send(embed=embed)
    except Exception as e:
        print(f'Ошибка отправки оповещения: {e}')

@bot.command(name='setconsolechannel')
@commands.has_permissions(administrator=True)
async def set_console_channel(ctx, channel: discord.TextChannel):
    config['console_channel_id'] = channel.id
    save_config()
    await ctx.send(f'✅ Консольный канал установлен: {channel.mention}')

@bot.command(name='serveralertchannel')
@commands.has_permissions(administrator=True)
async def set_server_alert_channel(ctx, channel: discord.TextChannel):
    config['server_alert_channel_id'] = channel.id
    save_config()
    await ctx.send(f'✅ Канал для оповещений о сервере: {channel.mention}')

@bot.command(name='toggleserveralert')
@commands.has_permissions(administrator=True)
async def toggle_server_alert(ctx):
    config['server_alert_enabled'] = not config.get('server_alert_enabled', True)
    save_config()
    state = 'включены' if config['server_alert_enabled'] else 'выключены'
    await ctx.send(f'✅ Оповещения о сервере {state}.')

@bot.command(name='setgamechatchannel')
@commands.has_permissions(administrator=True)
async def set_game_chat_channel(ctx, channel: discord.TextChannel):
    config['game_chat_channel_id'] = channel.id
    save_config()
    await ctx.send(f'✅ Игровой чат (и оповещения) теперь отслеживаются в {channel.mention}')
    
@bot.command(name='togglealertping')
@commands.has_permissions(administrator=True)
async def toggle_alert_ping(ctx):
    config['server_alert_ping_here'] = not config.get('server_alert_ping_here', False)
    save_config()
    state = 'включен' if config['server_alert_ping_here'] else 'выключен'
    await ctx.send(f'✅ Пинг @here в оповещениях {state}.')

@bot.event
async def on_member_join(member):
    if config.get('auto_role_id'):
        role = member.guild.get_role(config['auto_role_id'])
        if role:
            try:
                await member.add_roles(role)
            except:
                pass
    if config.get('welcome_channel_id'):
        channel = member.guild.get_channel(config['welcome_channel_id'])
        if channel:
            await channel.send(config['welcome_message'].format(member=member))
    if config['logging_enabled'] and config['log_channel'] and config['log_events'].get('member_join', False):
        await log_to_channel(f'📥 **{member}** присоединился.', member.guild)

@bot.event
async def on_member_remove(member):
    if config['logging_enabled'] and config['log_channel'] and config['log_events'].get('member_leave', False):
        await log_to_channel(f'📤 **{member}** покинул сервер.', member.guild)

@bot.event
async def on_message_delete(message):
    if not config['logging_enabled'] or not config['log_events'].get('message_delete', False):
        return
    if message.author.bot:
        return
    content = message.content or '*[вложение или пусто]*'
    embed = discord.Embed(title='🗑️ Сообщение удалено', color=discord.Color.red())
    embed.add_field(name='Автор', value=f'{message.author} ({message.author.id})')
    embed.add_field(name='Канал', value=message.channel.mention)
    embed.add_field(name='Содержимое', value=content[:1024], inline=False)
    await log_to_channel(embed=embed, guild=message.guild)

@bot.event
async def on_message_edit(before, after):
    if not config['logging_enabled'] or not config['log_events'].get('message_edit', False):
        return
    if before.author.bot:
        return
    if before.content == after.content:
        return
    embed = discord.Embed(title='✏️ Сообщение отредактировано', color=discord.Color.gold())
    embed.add_field(name='Автор', value=f'{before.author} ({before.author.id})')
    embed.add_field(name='Канал', value=before.channel.mention)
    embed.add_field(name='До', value=before.content[:1024], inline=False)
    embed.add_field(name='После', value=after.content[:1024], inline=False)
    await log_to_channel(embed=embed, guild=before.guild)

@bot.event
async def on_raw_reaction_add(payload):
    if str(payload.message_id) in config.get('reaction_roles', {}):
        guild = bot.get_guild(payload.guild_id)
        if guild:
            member = guild.get_member(payload.user_id)
            if member and not member.bot:
                roles_data = config['reaction_roles'][str(payload.message_id)]
                role_id = roles_data.get(str(payload.emoji))
                if role_id:
                    role = guild.get_role(int(role_id))
                    if role:
                        try:
                            await member.add_roles(role)
                        except:
                            pass
    if str(payload.emoji) == '🚩':
        channel = bot.get_channel(payload.channel_id)
        if channel:
            message = await channel.fetch_message(payload.message_id)
            if message and not message.author.bot:
                embed = discord.Embed(title='🚩 Жалоба на сообщение', color=discord.Color.red())
                embed.add_field(name='Автор сообщения', value=f'{message.author} ({message.author.id})')
                embed.add_field(name='Канал', value=message.channel.mention)
                embed.add_field(name='Содержимое', value=message.content[:1024] or '*пусто*', inline=False)
                embed.add_field(name='Жалобу отправил', value=f'<@{payload.user_id}>')
                await log_to_channel(embed=embed, guild=message.guild)

@bot.event
async def on_raw_reaction_remove(payload):
    if str(payload.message_id) in config.get('reaction_roles', {}):
        guild = bot.get_guild(payload.guild_id)
        if guild:
            member = guild.get_member(payload.user_id)
            if member and not member.bot:
                role_id = config['reaction_roles'][str(payload.message_id)].get(str(payload.emoji))
                if role_id:
                    role = guild.get_role(int(role_id))
                    if role and role in member.roles:
                        try:
                            await member.remove_roles(role)
                        except:
                            pass

# ---------- Приватные голосовые каналы ----------
temp_vc_owners = {}
temp_vc_messages = {}

class RenameModal(Modal):
    def __init__(self, channel: discord.VoiceChannel):
        super().__init__(title="Переименовать комнату")
        self.channel = channel
        self.name_input = TextInput(label="Новое название", max_length=100, required=True)
        self.add_item(self.name_input)

    async def on_submit(self, interaction: discord.Interaction):
        new_name = self.name_input.value.strip()
        if not new_name:
            return await interaction.response.send_message("❌ Название не может быть пустым.", ephemeral=True)
        try:
            await self.channel.edit(name=new_name)
            await interaction.response.send_message(f"✅ Комната переименована в **{new_name}**", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class LimitModal(Modal):
    def __init__(self, channel: discord.VoiceChannel):
        super().__init__(title="Лимит участников")
        self.channel = channel
        self.limit_input = TextInput(label="Новый лимит (0 — без ограничений)", required=True)
        self.add_item(self.limit_input)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            limit = int(self.limit_input.value)
            if limit < 0:
                return await interaction.response.send_message("❌ Лимит не может быть отрицательным.", ephemeral=True)
            await self.channel.edit(user_limit=limit)
            await interaction.response.send_message(f"✅ Лимит установлен: {limit if limit > 0 else 'без ограничений'}", ephemeral=True)
        except ValueError:
            await interaction.response.send_message("❌ Введите число.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class TransferOwnerSelect(Select):
    def __init__(self, channel: discord.VoiceChannel):
        self.channel = channel
        options = [discord.SelectOption(label=m.display_name, value=str(m.id)) for m in channel.members if not m.bot]
        super().__init__(placeholder="Выберите нового владельца", options=options)

    async def callback(self, interaction: discord.Interaction):
        new_owner_id = int(self.values[0])
        new_owner = interaction.guild.get_member(new_owner_id)
        if not new_owner:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        temp_vc_owners[self.channel.id] = new_owner.id
        await self.channel.set_permissions(new_owner, connect=True, manage_channels=True, manage_permissions=True)
        await interaction.response.send_message(f"✅ Владелец комнаты теперь {new_owner.mention}", ephemeral=True)

class KickSelect(Select):
    def __init__(self, channel: discord.VoiceChannel):
        self.channel = channel
        options = [discord.SelectOption(label=m.display_name, value=str(m.id)) for m in channel.members if not m.bot]
        super().__init__(placeholder="Выберите кого выгнать", options=options)

    async def callback(self, interaction: discord.Interaction):
        target_id = int(self.values[0])
        target = interaction.guild.get_member(target_id)
        if not target:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        try:
            await target.move_to(None)
            await interaction.response.send_message(f"👢 {target.mention} выгнан из комнаты.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {e}", ephemeral=True)

class MuteSelect(Select):
    def __init__(self, channel: discord.VoiceChannel):
        self.channel = channel
        options = [discord.SelectOption(label=m.display_name, value=str(m.id)) for m in channel.members if not m.bot]
        super().__init__(placeholder="Выберите, кого заглушить", options=options, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        target_id = int(self.values[0])
        target = interaction.guild.get_member(target_id)
        if not target:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        try:
            await self.channel.set_permissions(target, speak=False)
            await interaction.response.send_message(f"🔇 {target.mention} больше не может говорить.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Не удалось заглушить: {e}", ephemeral=True)

class UnmuteSelect(Select):
    def __init__(self, channel: discord.VoiceChannel):
        self.channel = channel
        options = [discord.SelectOption(label=m.display_name, value=str(m.id)) for m in channel.members if not m.bot]
        super().__init__(placeholder="Выберите, кого разглушить", options=options, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        target_id = int(self.values[0])
        target = interaction.guild.get_member(target_id)
        if not target:
            return await interaction.response.send_message("❌ Участник не найден.", ephemeral=True)
        try:
            await self.channel.set_permissions(target, speak=True)
            await interaction.response.send_message(f"🔈 {target.mention} снова может говорить.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Не удалось разглушить: {e}", ephemeral=True)

class PrivateVCView(View):
    def __init__(self, channel: discord.VoiceChannel):
        super().__init__(timeout=None)
        self.channel = channel

    @discord.ui.button(emoji="👑", style=discord.ButtonStyle.primary, custom_id="transfer_owner")
    async def transfer_owner(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может передавать права.", ephemeral=True)
        view = View()
        view.add_item(TransferOwnerSelect(self.channel))
        await interaction.response.send_message("Выберите нового владельца:", view=view, ephemeral=True)

    @discord.ui.button(emoji="👥", style=discord.ButtonStyle.primary, custom_id="limit_users")
    async def limit_users(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может менять лимит.", ephemeral=True)
        await interaction.response.send_modal(LimitModal(self.channel))

    @discord.ui.button(emoji="🔒", style=discord.ButtonStyle.primary, custom_id="lock_room")
    async def lock_room(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может закрывать комнату.", ephemeral=True)
        overwrites = self.channel.overwrites
        everyone = interaction.guild.default_role
        current = overwrites.get(everyone, discord.PermissionOverwrite())
        if current.connect is False:
            await self.channel.set_permissions(everyone, connect=True)
            await interaction.response.send_message("🔓 Комната открыта для всех.", ephemeral=True)
        else:
            await self.channel.set_permissions(everyone, connect=False)
            await interaction.response.send_message("🔒 Комната закрыта для новых участников.", ephemeral=True)

    @discord.ui.button(emoji="✏️", style=discord.ButtonStyle.primary, custom_id="rename")
    async def rename(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может переименовывать комнату.", ephemeral=True)
        await interaction.response.send_modal(RenameModal(self.channel))

    @discord.ui.button(emoji="👁️", style=discord.ButtonStyle.primary, custom_id="hide_room")
    async def hide_room(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может скрывать комнату.", ephemeral=True)
        overwrites = self.channel.overwrites
        everyone = interaction.guild.default_role
        current = overwrites.get(everyone, discord.PermissionOverwrite())
        if current.view_channel is False:
            await self.channel.set_permissions(everyone, view_channel=True)
            await interaction.response.send_message("👁️ Комната теперь видна всем.", ephemeral=True)
        else:
            await self.channel.set_permissions(everyone, view_channel=False)
            await interaction.response.send_message("🙈 Комната скрыта от всех.", ephemeral=True)

    @discord.ui.button(emoji="👢", style=discord.ButtonStyle.primary, custom_id="kick_user")
    async def kick_user(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может выгонять.", ephemeral=True)
        view = View()
        view.add_item(KickSelect(self.channel))
        await interaction.response.send_message("Выберите, кого выгнать:", view=view, ephemeral=True)

    @discord.ui.button(emoji="🔇", style=discord.ButtonStyle.primary, custom_id="mute_user")
    async def mute_user_button(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может управлять голосом.", ephemeral=True)
        view = View()
        view.add_item(MuteSelect(self.channel))
        await interaction.response.send_message("Выберите, кому запретить говорить:", view=view, ephemeral=True)

    @discord.ui.button(emoji="🔈", style=discord.ButtonStyle.primary, custom_id="unmute_user")
    async def unmute_user_button(self, interaction: discord.Interaction, button: Button):
        if interaction.user.id != temp_vc_owners.get(self.channel.id):
            return await interaction.response.send_message("❌ Только владелец может управлять голосом.", ephemeral=True)
        view = View()
        view.add_item(UnmuteSelect(self.channel))
        await interaction.response.send_message("Выберите, кому разрешить говорить:", view=view, ephemeral=True)

    @discord.ui.button(emoji="🗑️", style=discord.ButtonStyle.danger, custom_id="delete_room")
    async def delete_room(self, interaction: discord.Interaction, button: Button):
        owner_id = temp_vc_owners.get(self.channel.id)
        if interaction.user.id != owner_id:
            return await interaction.response.send_message("❌ Только владелец может удалить комнату.", ephemeral=True)
        try:
            await self.channel.delete()
            temp_vc_owners.pop(self.channel.id, None)
            await interaction.response.send_message("✅ Комната удалена.", ephemeral=True)
        except discord.NotFound:
            temp_vc_owners.pop(self.channel.id, None)
            await interaction.response.send_message("ℹ️ Канал уже не существует.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка при удалении: {e}", ephemeral=True)

# --- Создание комнаты при заходе в триггер ---
@bot.event
async def on_voice_state_update(member, before, after):
    if after.channel and after.channel.id == config.get('temp_vc_trigger_id'):
        guild = member.guild
        category = guild.get_channel(config.get('temp_vc_category_id'))
        if category is None:
            return

        existing_channel = None
        for ch_id, owner_id in temp_vc_owners.items():
            if owner_id == member.id:
                existing_channel = guild.get_channel(ch_id)
                break

        if existing_channel:
            try:
                await member.move_to(existing_channel)
            except:
                pass
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(connect=True),
            member: discord.PermissionOverwrite(connect=True, manage_channels=True, manage_permissions=True)
        }
        try:
            channel = await guild.create_voice_channel(f'🔊 {member.display_name}', category=category, overwrites=overwrites)
            await member.move_to(channel)
            temp_vc_owners[channel.id] = member.id

            embed = discord.Embed(
                title="🔊 Приватная комната",
                description=(
                    "**Управление комнатой**\n"
                    "👑 – Передать права\n"
                    "👥 – Лимит участников\n"
                    "🔒 – Закрыть/открыть доступ\n"
                    "✏️ – Переименовать\n"
                    "👁️ – Скрыть/показать\n"
                    "👢 – Выгнать участника\n"
                    "🔇 – Запретить говорить\n"
                    "🔈 – Разрешить говорить\n"
                    "🗑️ – Удалить комнату"
                ),
                color=discord.Color.blue()
            )
            embed.set_footer(text="Нажмите на кнопку, чтобы выполнить действие.")
            view = PrivateVCView(channel)
            try:
                await member.send(embed=embed, view=view)
            except:
                pass
        except Exception as e:
            print(f"Ошибка создания приватной комнаты: {e}")

    if before.channel and before.channel.id in temp_vc_owners:
        await asyncio.sleep(10)
        channel = before.channel
        if len(channel.members) == 0:
            try:
                await channel.delete()
                temp_vc_owners.pop(channel.id, None)
            except:
                pass

# ---------- Основной обработчик сообщений On_Message ----------
@bot.event
async def on_message(message):
    if message.content.startswith('!'):
        await bot.process_commands(message)
        return

    # --- DiscordSRV ---
    game_chat_channel_id = config.get('game_chat_channel_id')
    if message.author.bot and game_chat_channel_id and message.channel.id == game_chat_channel_id:
        content = message.content
        if not content and message.embeds:
            emb = message.embeds[0]
            content = (emb.title or '') + ' ' + (emb.description or '')
        if 'started' in content.lower():
            await relay_server_alert(content, online=True)
        elif 'stopped' in content.lower():
            await relay_server_alert(content, online=False)
        return

    if message.author.bot:
        return

    # --- XP ---
    session = Session()
    user_lvl = session.query(UserLevelDB).filter_by(guild_id=str(message.guild.id), user_id=str(message.author.id)).first()
    if not user_lvl:
        user_lvl = UserLevelDB(guild_id=str(message.guild.id), user_id=str(message.author.id))
        session.add(user_lvl)
    now = time.time()
    if now - user_lvl.last_message > 60:
        user_lvl.xp += random.randint(10, 20)
        user_lvl.last_message = now
        new_level = int((user_lvl.xp ** 0.5) / 10)
        if new_level > user_lvl.level:
            user_lvl.level = new_level
            await message.channel.send(f'🎉 {message.author.mention} достиг уровня {new_level}!')
    session.commit()
    session.close()

    # --- Анти-пинг (во всех каналах) ---
    if message.mentions:
        real_mentions = [m for m in message.mentions if m != message.author and not m.bot]
        if real_mentions and not (message.reference and message.type == discord.MessageType.reply):
            if can_mute(message.author):
                await auto_mute(message.author, message.guild, message.channel, '10мин', 'Упоминание участника')
                await message.delete()
                await log_to_channel(f'🚫 {message.author} получил мут за пинг (сообщение удалено)', message.guild)
            else:
                await message.delete()
                await log_to_channel(f'🚫 {message.author} (иммунный) отправил пинг – сообщение удалено', message.guild)
            return

    # --- Фильтр ссылок/медиа/стикеров (только в целевом канале) ---
    # Получаем ID канала из конфига
    filter_channel_id = config.get('chat_filter_channel_id')
    target_channel = None
    if filter_channel_id:
        target_channel = message.guild.get_channel(filter_channel_id)
        if target_channel is None:
            print(f"[WARN] Канал с ID {filter_channel_id} не найден на сервере {message.guild.name}")
    else:
        # Если ID не задан, пробуем по имени (можно убрать, если не нужно)
        if message.channel.name == '꒰💬꒱-⑅-чат':
            target_channel = message.channel
            print(f"[INFO] Использую канал по имени: #{message.channel.name}")

    # Если канал найден и сообщение в нём – применяем фильтр
    if target_channel and message.channel.id == target_channel.id:
        has_media = bool(message.attachments) or bool(message.stickers)
        # Расширенная проверка ссылок
        content = message.content
        url_pattern = re.compile(r'(https?://\S+|www\.\S+|\S+\.\S+/\S+|\S+\.\S{2,}(?:\s|$))', re.IGNORECASE)
        has_link = bool(url_pattern.search(content))
        blocked_ext = False
        for attachment in message.attachments:
            ext = os.path.splitext(attachment.filename)[1].lower()
            if ext in config.get('blocked_file_extensions', []):
                blocked_ext = True
                break

        if has_media or has_link or blocked_ext:
            # Всегда удаляем сообщение
            try:
                await message.delete()
            except:
                pass
            reason = 'ссылки, файлы или стикеры' if has_link or has_media else f'запрещённый тип файла'
            if can_mute(message.author):
                await auto_mute(message.author, message.guild, message.channel, '10мин', f'Нарушение в чате: {reason}')
                await log_to_channel(f'🚫 {message.author} нарушил правило ({reason}) – удалено, мут', message.guild)
            else:
                await log_to_channel(f'🚫 {message.author} (иммунный) нарушил правило ({reason}) – удалено', message.guild)
            return
    else:
        # Для отладки: если фильтр не применяется, можно вывести причину (раскомментировать при необходимости)
        # print(f"[DEBUG] Фильтр не применяется: target_channel={target_channel}, channel_id={message.channel.id}")
        pass

    # --- Мат ---
    if config['moderation'].get('swear_words'):
        content_lower = message.content.lower()
        for word in config['moderation']['swear_words']:
            if re.search(rf'\b{re.escape(word)}\b', content_lower):
                try:
                    await message.delete()
                except:
                    pass
                if can_mute(message.author):
                    await auto_mute(message.author, message.guild, message.channel, '10мин', 'Мат')
                    await log_to_channel(f'🚫 {message.author} использовал мат – удалено, мут', message.guild)
                else:
                    await log_to_channel(f'🚫 {message.author} (иммунный) использовал мат – удалено', message.guild)
                await message.channel.send(f'❌ {message.author.mention}, N-ворды запрещены!', delete_after=10)
                break

    # --- Анти-спам ---
    if not hasattr(bot, 'user_message_times'):
        bot.user_message_times = {}
    now = time.time()
    bot.user_message_times.setdefault(message.author.id, []).append(now)
    bot.user_message_times[message.author.id] = [t for t in bot.user_message_times[message.author.id] if now - t < 5]
    if len(bot.user_message_times[message.author.id]) > config['moderation'].get('spam_limit', 5):
        try:
            await message.delete()
        except:
            pass
        if can_mute(message.author):
            await auto_mute(message.author, message.guild, message.channel, '10мин', 'Спам')
            await log_to_channel(f'🚫 {message.author} заспамил – удалено, мут', message.guild)
        else:
            await log_to_channel(f'🚫 {message.author} (иммунный) заспамил – удалено', message.guild)
        await message.channel.send(f'❌ {message.author.mention}, спам запрещён!', delete_after=10)
        bot.user_message_times[message.author.id] = []
        return

# ---------- Авто-мут ----------
async def auto_mute(member, guild, channel, duration_str, reason):
    if not can_mute(member):
        return
    if member.id == guild.owner_id:
        print(f'[auto_mute] Пропускаем владельца сервера {member}')
        return

    delta = parse_duration(duration_str)
    if not delta:
        return
    max_timeout = timedelta(days=28)
    if delta > max_timeout:
        delta = max_timeout
    try:
        await member.timeout(delta, reason=reason)
    except Exception as e:
        print(f'Не удался автомут: {e}')
        return
    dur_text = format_timedelta(delta)
    embed = discord.Embed(title='🔇 Мут', description=f'Выдан мут участнику {member.mention}', color=discord.Color.greyple())
    embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
    embed.add_field(name='🕒 Время', value=dur_text, inline=False)
    embed.add_field(name='📣 Выдан', value='Ботом', inline=False)
    embed.add_field(name='💬 Причина', value=reason, inline=False)
    await channel.send(embed=embed)

# ---------- Обработка ошибок команд ----------
@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, commands.MissingPermissions):
        await ctx.send('❌ У вас недостаточно прав.')
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send('❌ Участник не найден.')
    elif isinstance(error, commands.UserNotFound):
        await ctx.send('❌ Пользователь не найден.')
    elif isinstance(error, commands.BadArgument):
        await ctx.send('❌ Неверный аргумент.')
    else:
        await ctx.send(f'❌ Ошибка: {error}')
    if config['logging_enabled'] and config['log_events'].get('errors', False):
        await log_to_channel(f'⚠️ Ошибка команды `{ctx.command}` от {ctx.author}: {error}', ctx.guild)

# ---------- Команды статуса ----------
@bot.command(name='status', aliases=['server'])
async def server_status(ctx):
    data = await get_server_status()
    if data is None:
        return await ctx.send('Не удалось получить статус.')
    online = data.get('online', False)
    color = discord.Color.green() if online else discord.Color.red()
    embed = discord.Embed(title='🖥️ Статус сервера Aternos', color=color)
    embed.add_field(name='Статус', value='🟢 Онлайн' if online else '🔴 Офлайн')
    await ctx.send(embed=embed)
    
@bot.command(name='players')
async def players_online(ctx):
    data = await get_server_status()
    if not data or not data.get('online'):
        return await ctx.send('❌ Сервер офлайн или недоступен.')
    await ctx.send(f'🎮 Игроков онлайн: {data["players_online"]}/{data["players_max"]}')

# ---------- Режим тех. работ ----------
@bot.command(name='maintenance')
@commands.has_permissions(administrator=True)
async def maintenance(ctx, action: str = None):
    if action and action.lower() == 'off':
        config['maintenance_mode'] = False
        save_config()
        await ctx.send('✅ Режим технических работ **выключен**. Бот снова доступен всем.')
    else:
        config['maintenance_mode'] = True
        save_config()
        await ctx.send('🔧 Режим технических работ **включён**. Команды доступны только администраторам.')

# ---------- Модерация ----------
@bot.command(name='togglecheckban')
@commands.has_permissions(administrator=True)
async def toggle_check_ban(ctx):
    config['require_check_before_ban'] = not config.get('require_check_before_ban', False)
    save_config()
    state = 'включена' if config['require_check_before_ban'] else 'выключена'
    await ctx.send(f'✅ Обязательная проверка перед баном {state}.')

@bot.command(name='ban')
@commands.has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, duration_str: str = None, *, reason='Не указана'):
    global last_check
    
    if not ctx.guild.me.guild_permissions.ban_members:
        return await ctx.send('❌ У бота нет прав банить.')
    if member == ctx.author:
        return await ctx.send('❌ Нельзя забанить себя.')
    if member.top_role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
        return await ctx.send('❌ Недостаточно прав.')

    if config.get('require_check_before_ban', False):
        guild_id = str(ctx.guild.id)
        mod_id = str(ctx.author.id)
        target_id = str(member.id)
        last_time = last_check.get(guild_id, {}).get(mod_id, {}).get(target_id, 0)
        if time.time() - last_time > 300:
            return await ctx.send(f'❌ Сначала выполните `!check {member.mention}` для просмотра профиля.')

    delta = None
    if duration_str:
        delta = parse_duration(duration_str)
        if delta is None:
            reason = duration_str + ' ' + reason
            duration_str = None

    try:
        await member.ban(reason=reason)
        if delta:
            end_time = time.time() + delta.total_seconds()
            guild_id = str(ctx.guild.id)
            user_id = str(member.id)
            temp_bans.setdefault(guild_id, {})[user_id] = {'end_time': end_time, 'reason': reason}
            save_temp_bans()
            asyncio.create_task(schedule_unban(ctx.guild.id, member.id, end_time))
            dur_text = format_timedelta(delta)
        else:
            dur_text = 'Навсегда'

        embed = discord.Embed(title='🔨 Бан', description=f'Выдан бан участнику {member.mention}', color=discord.Color.dark_red())
        embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
        embed.add_field(name='🕒 Время', value=dur_text, inline=False)
        embed.add_field(name='📣 Выдан', value=ctx.author.mention, inline=False)
        embed.add_field(name='💬 Причина', value=reason, inline=False)
        await ctx.send(embed=embed)

        if config['log_events'].get('ban', False):
            await log_to_channel(f'🔨 {ctx.author} забанил {member}. Длительность: {dur_text}. Причина: {reason}', ctx.guild)
    except Exception as e:
        await ctx.send(f'❌ Ошибка: {e}')

@bot.command(name='unban')
@commands.has_permissions(ban_members=True)
async def unban(ctx, user_id: int, *, reason='Не указана'):
    if not ctx.guild.me.guild_permissions.ban_members:
        return await ctx.send('❌ У бота нет прав разбанивать.')
    try:
        user = await bot.fetch_user(user_id)
        await ctx.guild.unban(user, reason=reason)
        await ctx.send(f'🔓 {user} разбанен.')
        gid = str(ctx.guild.id)
        uid = str(user_id)
        if gid in temp_bans and uid in temp_bans[gid]:
            del temp_bans[gid][uid]
            save_temp_bans()
        if config['log_events'].get('ban', False):
            await log_to_channel(f'🔓 {ctx.author} разбанил {user}.', ctx.guild)
    except discord.NotFound:
        await ctx.send('❌ Пользователь с таким ID не забанен.')
    except Exception as e:
        await ctx.send(f'❌ Ошибка: {e}')

@bot.command(name='kick')
@commands.has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason='Не указана'):
    if not ctx.guild.me.guild_permissions.kick_members:
        return await ctx.send('❌ У бота нет прав кикать.')
    if member.top_role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
        return await ctx.send('❌ Недостаточно прав.')
    try:
        await member.kick(reason=reason)
        embed = discord.Embed(title='👢 Кик', description=f'Участник {member.mention} выгнан.', color=discord.Color.orange())
        embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
        embed.add_field(name='📣 Выдан', value=ctx.author.mention, inline=False)
        embed.add_field(name='💬 Причина', value=reason, inline=False)
        await ctx.send(embed=embed)
        if config['log_events'].get('kick', False):
            await log_to_channel(f'👢 {ctx.author} кикнул {member}. Причина: {reason}', ctx.guild)
    except Exception as e:
        await ctx.send(f'❌ Ошибка: {e}')

@bot.command(name='mute')
@commands.has_permissions(moderate_members=True)
async def mute(ctx, member: discord.Member, duration_str: str, *, reason='Не указана'):
    if not ctx.guild.me.guild_permissions.moderate_members:
        return await ctx.send('❌ У бота нет прав налагать тайм-ауты.')
    if member == ctx.author:
        return await ctx.send('❌ Нельзя замутить себя.')
    if member.top_role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
        return await ctx.send('❌ Недостаточно прав.')
    delta = parse_duration(duration_str)
    if delta is None:
        return await ctx.send('❌ Неверный формат длительности.')
    max_timeout = timedelta(days=28)
    if delta > max_timeout:
        delta = max_timeout
    try:
        await member.timeout(delta, reason=reason)
        dur_text = format_timedelta(delta)
        embed = discord.Embed(title='🔇 Мут', description=f'Выдан мут участнику {member.mention}', color=discord.Color.greyple())
        embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
        embed.add_field(name='🕒 Время', value=dur_text, inline=False)
        embed.add_field(name='📣 Выдан', value=ctx.author.mention, inline=False)
        embed.add_field(name='💬 Причина', value=reason, inline=False)
        await ctx.send(embed=embed)
        if config['log_events'].get('mute', False):
            await log_to_channel(f'🔇 {ctx.author} замутил {member} на {dur_text}. Причина: {reason}', ctx.guild)
    except Exception as e:
        await ctx.send(f'❌ Ошибка: {e}')

@bot.command(name='unmute')
@commands.has_permissions(moderate_members=True)
async def unmute(ctx, member: discord.Member):
    if not ctx.guild.me.guild_permissions.moderate_members:
        return await ctx.send('❌ У бота нет прав снимать тайм-ауты.')
    try:
        await member.timeout(None)
        await ctx.send(f'🔈 Тайм-аут с {member.mention} снят.')
        if config['log_events'].get('mute', False):
            await log_to_channel(f'🔈 {ctx.author} снял тайм-аут с {member}.', ctx.guild)
    except Exception as e:
        await ctx.send(f'❌ Ошибка: {e}')

@bot.command(name='clear')
@commands.has_permissions(manage_messages=True)
async def clear_messages(ctx, amount: int):
    if amount < 1 or amount > 100:
        return await ctx.send('❌ Введите число от 1 до 100.')
    deleted = await ctx.channel.purge(limit=amount + 1)
    await ctx.send(f'✅ Удалено {len(deleted)-1} сообщений.', delete_after=5)

@bot.command(name='user')
async def user_info(ctx, member: discord.Member = None):
    member = member or ctx.author
    embed = discord.Embed(title=f'Информация о {member.display_name}', color=member.color)
    embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
    embed.add_field(name='ID', value=member.id)
    embed.add_field(name='Присоединился', value=member.joined_at.strftime('%d.%m.%Y %H:%M'))
    embed.add_field(name='Аккаунт создан', value=member.created_at.strftime('%d.%m.%Y %H:%M'))
    roles = [r.mention for r in member.roles[1:]]
    embed.add_field(name=f'Роли ({len(roles)})', value=' '.join(roles) if roles else 'Нет', inline=False)
    await ctx.send(embed=embed)
    
@bot.command(name='check', aliases=['cp'])
@commands.has_permissions(manage_messages=True)
async def check_player(ctx, member: discord.Member):
    global last_check
    
    guild_id = str(ctx.guild.id)
    mod_id = str(ctx.author.id)
    target_id = str(member.id)
    last_check.setdefault(guild_id, {}).setdefault(mod_id, {})[target_id] = time.time()

    session = Session()
    warns = session.query(WarningDB).filter_by(
        guild_id=guild_id, user_id=target_id
    ).order_by(WarningDB.timestamp.desc()).all()
    session.close()

    embed = discord.Embed(
        title=f'📋 Профиль: {member.display_name}',
        color=member.color if member.color.value != 0 else discord.Color.blue()
    )
    embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
    embed.add_field(name='ID', value=member.id)
    embed.add_field(name='Присоединился', value=member.joined_at.strftime('%d.%m.%Y %H:%M') if member.joined_at else 'Неизвестно')
    embed.add_field(name='Аккаунт создан', value=member.created_at.strftime('%d.%m.%Y %H:%M'))
    roles = [r.mention for r in member.roles[1:]]
    embed.add_field(name=f'Роли ({len(roles)})', value=' '.join(roles) if roles else 'Нет', inline=False)

    if warns:
        warn_text = ''
        for i, w in enumerate(warns[:5], 1):
            warn_text += f'**{i}.** {w.reason} (от {w.moderator}, <t:{int(w.timestamp)}:R>)\n'
        if len(warns) > 5:
            warn_text += f'... и ещё {len(warns) - 5} предупреждений'
        embed.add_field(name=f'⚠️ Предупреждения ({len(warns)})', value=warn_text, inline=False)
    else:
        embed.add_field(name='⚠️ Предупреждения', value='Нет', inline=False)

    try:
        bans = [entry async for entry in ctx.guild.bans()]
        banned_entry = discord.utils.get(bans, user__id=member.id)
        if banned_entry:
            embed.add_field(name='🔨 Бан', value=f'Забанен по причине: {banned_entry.reason or "Не указана"}', inline=False)
        else:
            embed.add_field(name='🔨 Бан', value='Не забанен', inline=False)
    except:
        embed.add_field(name='🔨 Бан', value='Не удалось проверить', inline=False)

    await ctx.send(embed=embed)

# ---------- Предупреждения ----------
@bot.command(name='warn')
@commands.has_permissions(manage_messages=True)
async def warn(ctx, member: discord.Member, *, reason='Не указана'):
    if member.bot:
        return await ctx.send('❌ Ботов предупреждать нельзя.')
    session = Session()
    warn = WarningDB(guild_id=str(ctx.guild.id), user_id=str(member.id), moderator=str(ctx.author), reason=reason, timestamp=time.time())
    session.add(warn)
    session.commit()
    count = session.query(WarningDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).count()
    session.close()
    embed = discord.Embed(title='⚠️ Предупреждение', description=f'Выдано устное предупреждение участнику {member.mention}', color=discord.Color.gold())
    embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
    embed.add_field(name='🕒 Время', value='1 неделя', inline=False)
    embed.add_field(name='📣 Выдан', value=ctx.author.mention, inline=False)
    embed.add_field(name='💬 Причина', value=reason, inline=False)
    embed.set_footer(text=f'Предупреждений всего: {count}')
    await ctx.send(embed=embed)
    if config['log_events'].get('warn', False):
        await log_to_channel(f'⚠️ {ctx.author} выдал предупреждение {member}. Причина: {reason}', ctx.guild)

@bot.command(name='warnings', aliases=['warns'])
async def show_warnings(ctx, member: discord.Member = None):
    member = member or ctx.author
    session = Session()
    warns = session.query(WarningDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).all()
    session.close()
    if not warns:
        return await ctx.send(f'У {member.mention} нет предупреждений.')
    embed = discord.Embed(title=f'⚠️ Предупреждения {member.display_name}', color=discord.Color.orange())
    for i, w in enumerate(warns, 1):
        embed.add_field(name=f'{i}. Модератор: {w.moderator}', value=f'Причина: {w.reason}\nДата: <t:{int(w.timestamp)}:f>', inline=False)
    await ctx.send(embed=embed)

@bot.command(name='clearwarns')
@commands.has_permissions(administrator=True)
async def clear_warns(ctx, member: discord.Member):
    session = Session()
    deleted = session.query(WarningDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).delete()
    session.commit()
    session.close()
    if deleted:
        await ctx.send(f'🧹 Предупреждения {member.mention} очищены.')
    else:
        await ctx.send(f'У {member.mention} нет предупреждений.')
    
# ---------- Приватные комнаты ---------- 
@bot.command(name='setvctrigger')
@commands.has_permissions(administrator=True)
async def set_vc_trigger(ctx, channel: discord.VoiceChannel):
    config['temp_vc_trigger_id'] = channel.id
    save_config()
    await ctx.send(f'✅ Триггерный канал для приватных комнат: {channel.mention}')

@bot.command(name='setvccategory')
@commands.has_permissions(administrator=True)
async def set_vc_category(ctx, category: discord.CategoryChannel):
    config['temp_vc_category_id'] = category.id
    save_config()
    await ctx.send(f'✅ Категория для приватных комнат: **{category.name}**')

# ---------- Репутация ----------
@bot.command(name='rep')
async def give_rep(ctx, member: discord.Member):
    if member == ctx.author:
        return await ctx.send('❌ Нельзя повышать репутацию себе.')
    session = Session()
    rep = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    if not rep:
        rep = ReputationDB(guild_id=str(ctx.guild.id), user_id=str(member.id), points=1)
        session.add(rep)
    else:
        rep.points += 1
    session.commit()
    await ctx.send(f'⭐ {ctx.author.mention} повысил репутацию {member.mention}! Теперь у него {rep.points}.')
    session.close()

@bot.command(name='toprep')
async def top_rep(ctx):
    session = Session()
    tops = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id)).order_by(ReputationDB.points.desc()).limit(10).all()
    session.close()
    if not tops:
        return await ctx.send('Нет данных.')
    embed = discord.Embed(title='🏆 Топ по репутации', color=discord.Color.gold())
    for i, r in enumerate(tops, 1):
        user = bot.get_user(int(r.user_id))
        name = user.display_name if user else f'ID {r.user_id}'
        embed.add_field(name=f'{i}. {name}', value=f'Репутация: {r.points}', inline=False)
    await ctx.send(embed=embed)

# ---------- Тикеты ----------
@bot.command(name='ticket')
async def create_ticket(ctx, *, reason='Без причины'):
    guild = ctx.guild
    category_id = config.get('ticket_category_id')
    category = guild.get_channel(category_id) if category_id else None
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(read_messages=False),
        ctx.author: discord.PermissionOverwrite(read_messages=True, send_messages=True),
        guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True)
    }
    for role in guild.roles:
        if role.permissions.administrator or role.permissions.manage_guild:
            overwrites[role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)
    channel = await guild.create_text_channel(f'ticket-{ctx.author.name}', category=category, overwrites=overwrites)
    embed = discord.Embed(title='🎫 Тикет создан', description=f'Причина: {reason}', color=discord.Color.blue())
    embed.set_footer(text='Для закрытия используйте !close')
    await channel.send(f'{ctx.author.mention}', embed=embed)
    await ctx.send(f'✅ Ваш тикет создан: {channel.mention}')

@bot.command(name='close')
async def close_ticket(ctx):
    if not ctx.channel.name.startswith('ticket-'):
        return await ctx.send('❌ Эта команда только в канале тикета.')
    if not (ctx.author.guild_permissions.administrator or ctx.author.guild_permissions.manage_channels):
        return await ctx.send('❌ У вас нет прав.')
    await ctx.send('Тикет будет удалён через 5 секунд...')
    await asyncio.sleep(5)
    await ctx.channel.delete()

# ---------- Напоминания ----------
reminders = []
@bot.command(name='remind')
async def remind(ctx, duration_str: str, *, text: str):
    delta = parse_duration(duration_str)
    if not delta:
        return await ctx.send('❌ Неверный формат времени.')
    end_time = time.time() + delta.total_seconds()
    reminder = {'user_id': ctx.author.id, 'channel_id': ctx.channel.id, 'text': text, 'end_time': end_time}
    reminders.append(reminder)
    await ctx.send(f'✅ Напомню через {format_timedelta(delta)}: {text}')
    asyncio.create_task(remind_task(reminder))

async def remind_task(reminder):
    wait = reminder['end_time'] - time.time()
    if wait > 0:
        await asyncio.sleep(wait)
    if reminder in reminders:
        reminders.remove(reminder)
        user = bot.get_user(reminder['user_id'])
        if user:
            try:
                await user.send(f'⏰ Напоминание: {reminder["text"]}')
            except:
                pass

# ---------- Голосования ----------
polls = {}
@bot.command(name='poll')
@commands.has_permissions(manage_messages=True)
async def create_poll(ctx, *, args: str):
    parts = [p.strip() for p in args.split('|')]
    if len(parts) < 3:
        return await ctx.send('❌ Используйте: `!poll [время] | вопрос | вариант1 | вариант2 ...`')
    duration_str = parts[0]
    delta = parse_duration(duration_str)
    if delta:
        question = parts[1]
        options = parts[2:]
    else:
        delta = None
        question = parts[0]
        options = parts[1:]
    if len(options) > 9:
        return await ctx.send('❌ Максимум 9 вариантов.')
    emoji_list = ['1️⃣','2️⃣','3️⃣','4️⃣','5️⃣','6️⃣','7️⃣','8️⃣','9️⃣']
    embed = discord.Embed(title='📊 Голосование', description=question, color=discord.Color.blue())
    for i, opt in enumerate(options):
        embed.add_field(name=f'{emoji_list[i]} {opt}', value='\u200b', inline=False)
    if delta:
        embed.set_footer(text=f'Завершится через {format_timedelta(delta)}')
    msg = await ctx.send(embed=embed)
    polls[str(msg.id)] = {'channel_id': ctx.channel.id, 'options': options, 'emojis': emoji_list[:len(options)], 'question': question}
    for emoji in emoji_list[:len(options)]:
        await msg.add_reaction(emoji)
    if delta:
        asyncio.create_task(auto_end_poll(str(msg.id), delta.total_seconds()))

async def auto_end_poll(message_id, delay):
    await asyncio.sleep(delay)
    poll = polls.pop(message_id, None)
    if poll:
        channel = bot.get_channel(poll['channel_id'])
        if channel:
            try:
                msg = await channel.fetch_message(int(message_id))
                results = []
                for emoji_name in poll['emojis']:
                    reaction = discord.utils.get(msg.reactions, emoji=emoji_name)
                    count = reaction.count - 1 if reaction else 0
                    results.append((emoji_name, count))
                embed = discord.Embed(title='📊 Голосование завершено', description=poll['question'], color=discord.Color.green())
                for emoji, count in results:
                    option = poll['options'][poll['emojis'].index(emoji)]
                    embed.add_field(name=f'{emoji} {option}', value=f'Голосов: {count}', inline=False)
                await channel.send(embed=embed)
            except:
                pass

@bot.command(name='pollend')
@commands.has_permissions(manage_messages=True)
async def end_poll(ctx, message_id: int):
    poll = polls.pop(str(message_id), None)
    if not poll:
        return await ctx.send('❌ Голосование не найдено.')
    channel = bot.get_channel(poll['channel_id'])
    try:
        msg = await channel.fetch_message(message_id)
        results = []
        for emoji_name in poll['emojis']:
            reaction = discord.utils.get(msg.reactions, emoji=emoji_name)
            count = reaction.count - 1 if reaction else 0
            results.append((emoji_name, count))
        embed = discord.Embed(title='📊 Результаты', description=poll['question'], color=discord.Color.green())
        for emoji, count in results:
            option = poll['options'][poll['emojis'].index(emoji)]
            embed.add_field(name=f'{emoji} {option}', value=f'Голосов: {count}', inline=False)
        await ctx.send(embed=embed)
    except:
        pass

# ---------- Апелляции ----------
appeals = {}
@bot.command(name='ubrequest')
async def unban_request(ctx, user_id: int, *, reason='Не указана'):
    if not config.get('appeal_channel'):
        return await ctx.send('❌ Канал для заявок не настроен.')
    appeal_channel = ctx.guild.get_channel(config['appeal_channel'])
    if not appeal_channel:
        return await ctx.send('❌ Канал для заявок не найден.')
    try:
        bans = [entry async for entry in ctx.guild.bans()]
        banned_user = discord.utils.get(bans, user__id=user_id)
        if not banned_user:
            return await ctx.send('❌ Пользователь с таким ID не забанен.')
    except:
        return await ctx.send('❌ Не удалось проверить список банов.')
    user = banned_user.user
    embed = discord.Embed(title='📨 Заявка на разбан', description=f'Пользователь {ctx.author.mention} хочет разбанить {user} (ID: {user_id})', color=discord.Color.orange())
    embed.add_field(name='Причина бана', value=banned_user.reason or 'Не указана', inline=False)
    embed.add_field(name='Причина заявки', value=reason, inline=False)
    embed.set_footer(text=f'Решение: !ubaccept {ctx.message.id} или !ubreject')
    msg = await appeal_channel.send(embed=embed)
    await msg.add_reaction('✅')
    await msg.add_reaction('❌')
    appeals[str(msg.id)] = {'guild_id': ctx.guild.id, 'channel_id': appeal_channel.id, 'author_id': ctx.author.id, 'user_id': user_id, 'reason': reason, 'original_ban_reason': banned_user.reason, 'message_id': msg.id}

@bot.command(name='ubaccept')
@commands.has_permissions(administrator=True)
async def accept_appeal(ctx, message_id: int):
    appeal = appeals.pop(str(message_id), None)
    if not appeal:
        return await ctx.send('❌ Заявка не найдена.')
    guild = ctx.guild
    try:
        user = await bot.fetch_user(appeal['user_id'])
        await guild.unban(user, reason=f'Апелляция принята {ctx.author}')
        await ctx.send(f'✅ Пользователь {user} разбанен.')
        channel = guild.get_channel(appeal['channel_id'])
        if channel:
            msg = await channel.fetch_message(message_id)
            await msg.delete()
    except Exception as e:
        await ctx.send(f'❌ Ошибка: {e}')

@bot.command(name='ubreject')
@commands.has_permissions(administrator=True)
async def reject_appeal(ctx, message_id: int, *, reject_reason='Без объяснения'):
    appeal = appeals.pop(str(message_id), None)
    if not appeal:
        return await ctx.send('❌ Заявка не найдена.')
    guild = ctx.guild
    channel = guild.get_channel(appeal['channel_id'])
    if channel:
        msg = await channel.fetch_message(message_id)
        embed = msg.embeds[0]
        embed.add_field(name='Отклонено', value=f'{ctx.author.mention}: {reject_reason}', inline=False)
        embed.color = discord.Color.red()
        await msg.edit(embed=embed)
        await msg.clear_reactions()
    await ctx.send(f'❌ Заявка отклонена.')

# ---------- Настройки ----------
@bot.command(name='logchannel')
@commands.has_permissions(administrator=True)
async def set_log_channel(ctx, channel: discord.TextChannel):
    config['log_channel'] = channel.id
    save_config()
    await ctx.send(f'✅ Лог-канал установлен: {channel.mention}')
    await log_to_channel('📋 Этот канал теперь используется для логов.', ctx.guild)

@bot.command(name='togglelogs')
@commands.has_permissions(administrator=True)
async def toggle_logs(ctx):
    config['logging_enabled'] = not config['logging_enabled']
    save_config()
    await ctx.send(f'✅ Логи {"включены" if config["logging_enabled"] else "выключены"}.')

@bot.command(name='setappealchannel')
@commands.has_permissions(administrator=True)
async def set_appeal_channel(ctx, channel: discord.TextChannel):
    config['appeal_channel'] = channel.id
    save_config()
    await ctx.send(f'✅ Канал для заявок: {channel.mention}')

@bot.command(name='setchatfilterchannel')
@commands.has_permissions(administrator=True)
async def set_chat_filter_channel(ctx, channel: discord.TextChannel):
    config['chat_filter_channel_id'] = channel.id
    save_config()
    await ctx.send(f'✅ Канал для фильтрации: {channel.mention}')

@bot.command(name='setimmunerole')
@commands.has_permissions(administrator=True)
async def set_immune_role(ctx, role: discord.Role):
    config['auto_mute_immune_role_id'] = role.id
    save_config()
    await ctx.send(f'✅ Иммунная роль: {role.mention}')

@bot.command(name='reactionrole')
@commands.has_permissions(administrator=True)
async def reaction_role(ctx, channel: discord.TextChannel):
    await ctx.send('Введите пары @роль 👍 и завершите done')
    roles = {}
    while True:
        msg = await bot.wait_for('message', check=lambda m: m.author == ctx.author and m.channel == ctx.channel)
        if msg.content.lower() == 'done':
            break
        parts = msg.content.split()
        if len(parts) != 2:
            await ctx.send('Неверный формат.')
            continue
        role_id = parts[0].strip('<@&>')
        emoji = parts[1]
        roles[emoji] = int(role_id)
    desc = '\n'.join([f'{emoji} - <@&{rid}>' for emoji, rid in roles.items()])
    embed = discord.Embed(title='Выберите роль', description=desc, color=discord.Color.blue())
    msg = await channel.send(embed=embed)
    for emoji in roles:
        await msg.add_reaction(emoji)
    config['reaction_roles'][str(msg.id)] = {str(e): rid for e, rid in roles.items()}
    save_config()
    await ctx.send('✅ Сообщение с ролями создано.')

@bot.command(name='autorole')
@commands.has_permissions(administrator=True)
async def set_autorole(ctx, role: discord.Role):
    config['auto_role_id'] = role.id
    save_config()
    await ctx.send(f'✅ Авто-роль: {role.mention}')

@bot.command(name='welcomechannel')
@commands.has_permissions(administrator=True)
async def set_welcome_channel(ctx, channel: discord.TextChannel):
    config['welcome_channel_id'] = channel.id
    save_config()
    await ctx.send(f'✅ Приветственный канал: {channel.mention}')

@bot.command(name='watch')
@commands.has_permissions(administrator=True)
async def watch_player(ctx, action: str, *, player_name: str):
    if action == 'add':
        if player_name not in config['watchlist']:
            config['watchlist'].append(player_name)
            save_config()
            await ctx.send(f'✅ Игрок `{player_name}` добавлен.')
    elif action == 'del':
        if player_name in config['watchlist']:
            config['watchlist'].remove(player_name)
            save_config()
            await ctx.send(f'✅ Игрок `{player_name}` удалён.')
    else:
        await ctx.send('Используйте `!watch add/del ник`')

@tasks.loop(minutes=1)
async def watchlist_check():
    if not config['watchlist']:
        return
    data = await get_server_status()
    if not data or not data.get('online'):
        return
    players = data.get('players', [])
    if not players:
        return
    online_names = [p.name for p in players]
    for name in config['watchlist']:
        if name in online_names:
            await log_to_channel(f'🎮 Игрок **{name}** зашёл на сервер!')

# ---------- Экономика ----------
@bot.command(name='balance', aliases=['bal'])
async def balance(ctx, member: discord.Member = None):
    member = member or ctx.author
    session = Session()
    rep = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    coins = rep.points if rep else 0
    session.close()
    await ctx.send(f'💰 Баланс {member.mention}: {coins} {config["currency_name"]}')

@bot.command(name='daily')
async def daily(ctx):
    session = Session()
    rep = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(ctx.author.id)).first()
    if not rep:
        rep = ReputationDB(guild_id=str(ctx.guild.id), user_id=str(ctx.author.id), points=0)
        session.add(rep)
    rep.points += config['daily_bonus']
    session.commit()
    await ctx.send(f'🎁 Вы получили {config["daily_bonus"]} {config["currency_name"]}! Теперь у вас {rep.points}.')
    session.close()

@bot.command(name='shop')
async def shop(ctx):
    if not config['shop_roles']:
        return await ctx.send('🏪 Магазин пуст.')
    items = '\n'.join([f'<@&{role_id}> - {price} {config["currency_name"]}' for role_id, price in config['shop_roles'].items()])
    await ctx.send(f'🏪 Магазин ролей:\n{items}')

@bot.command(name='buy')
async def buy_role(ctx, role: discord.Role):
    if str(role.id) not in config['shop_roles']:
        return await ctx.send('❌ Эту роль нельзя купить.')
    price = config['shop_roles'][str(role.id)]
    session = Session()
    rep = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(ctx.author.id)).first()
    if not rep or rep.points < price:
        session.close()
        return await ctx.send(f'❌ Недостаточно средств. Нужно {price} {config["currency_name"]}.')
    rep.points -= price
    try:
        await ctx.author.add_roles(role)
    except:
        session.close()
        return await ctx.send('❌ Не удалось выдать роль.')
    session.commit()
    await ctx.send(f'✅ Вы купили роль {role.mention} за {price} {config["currency_name"]}.')
    session.close()

@bot.command(name='givexp')
@commands.has_permissions(administrator=True)
async def give_xp(ctx, member: discord.Member, amount: int):
    if amount <= 0:
        return await ctx.send('❌ Укажите положительное число.')
    session = Session()
    user = session.query(UserLevelDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    if not user:
        user = UserLevelDB(guild_id=str(ctx.guild.id), user_id=str(member.id), xp=0, level=1)
        session.add(user)
    user.xp += amount
    new_level = int((user.xp ** 0.5) / 10)
    user.level = max(new_level, 1)
    final_xp = user.xp
    final_level = user.level
    session.commit()
    session.close()
    await ctx.send(f'✅ {member.mention} получил {amount} XP. Теперь у него {final_xp} XP (уровень {final_level}).')

@bot.command(name='removexp')
@commands.has_permissions(administrator=True)
async def remove_xp(ctx, member: discord.Member, amount: int):
    if amount <= 0:
        return await ctx.send('❌ Укажите положительное число.')
    session = Session()
    user = session.query(UserLevelDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    if not user:
        user = UserLevelDB(guild_id=str(ctx.guild.id), user_id=str(member.id), xp=0, level=1)
        session.add(user)
    user.xp = max(0, user.xp - amount)
    new_level = int((user.xp ** 0.5) / 10)
    user.level = max(new_level, 1)
    final_xp = user.xp
    final_level = user.level
    session.commit()
    session.close()
    await ctx.send(f'✅ У {member.mention} снято {amount} XP. Теперь {final_xp} XP (уровень {final_level}).')

@bot.command(name='setlevel')
@commands.has_permissions(administrator=True)
async def set_level(ctx, member: discord.Member, level: int):
    if level < 1:
        return await ctx.send('❌ Уровень должен быть 1 или выше.')
    session = Session()
    user = session.query(UserLevelDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    if not user:
        user = UserLevelDB(guild_id=str(ctx.guild.id), user_id=str(member.id), xp=0, level=1)
        session.add(user)
    new_xp = (level * 10) ** 2
    user.xp = new_xp
    user.level = level
    session.commit()
    session.close()
    await ctx.send(f'✅ Уровень {member.mention} установлен на **{level}** (XP: {new_xp}).')

@bot.command(name='addbal', aliases=['givebal'])
@commands.has_permissions(administrator=True)
async def add_balance(ctx, member: discord.Member, amount: int):
    if amount <= 0:
        return await ctx.send('❌ Укажите положительное число.')
    session = Session()
    rep = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    if not rep:
        rep = ReputationDB(guild_id=str(ctx.guild.id), user_id=str(member.id), points=0)
        session.add(rep)
    rep.points += amount
    final_points = rep.points
    session.commit()
    session.close()
    await ctx.send(f'✅ {member.mention} получил {amount} {config["currency_name"]}. Теперь баланс: {final_points}.')

@bot.command(name='removebal')
@commands.has_permissions(administrator=True)
async def remove_balance(ctx, member: discord.Member, amount: int):
    if amount <= 0:
        return await ctx.send('❌ Укажите положительное число.')
    session = Session()
    rep = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    if not rep:
        rep = ReputationDB(guild_id=str(ctx.guild.id), user_id=str(member.id), points=0)
        session.add(rep)
    rep.points = max(0, rep.points - amount)
    final_points = rep.points
    session.commit()
    session.close()
    await ctx.send(f'✅ У {member.mention} снято {amount} {config["currency_name"]}. Теперь баланс: {final_points}.')

@bot.command(name='setbal')
@commands.has_permissions(administrator=True)
async def set_balance(ctx, member: discord.Member, amount: int):
    if amount < 0:
        return await ctx.send('❌ Баланс не может быть отрицательным.')
    session = Session()
    rep = session.query(ReputationDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    if not rep:
        rep = ReputationDB(guild_id=str(ctx.guild.id), user_id=str(member.id), points=amount)
        session.add(rep)
    else:
        rep.points = amount
    session.commit()
    session.close()
    await ctx.send(f'✅ Баланс {member.mention} установлен на **{amount}** {config["currency_name"]}.')

# ---------- XP и ранг ----------
@bot.command(name='rank')
async def rank(ctx, member: discord.Member = None):
    member = member or ctx.author
    session = Session()
    user = session.query(UserLevelDB).filter_by(guild_id=str(ctx.guild.id), user_id=str(member.id)).first()
    session.close()
    if not user:
        return await ctx.send('❌ Участник ещё не имеет опыта.')
    await ctx.send(f'🎖️ {member.mention}: Уровень {user.level} | XP: {user.xp}')

# ---------- Мини-игры ----------
@bot.command(name='roll')
async def roll(ctx, sides: int = 6):
    await ctx.send(f'🎲 Выпало: {random.randint(1, sides)}')

@bot.command(name='flip')
async def flip(ctx):
    await ctx.send(f'🪙 Монетка: {random.choice(["Орёл", "Решка"])}')

# ---------- Статистика сервера ----------
@tasks.loop(minutes=5)
async def record_server_stats():
    data = await get_server_status()
    if data and data.get('online'):
        session = Session()
        session.add(ServerStatsDB(timestamp=time.time(), players=data.get('players_online', 0)))
        session.commit()
        session.close()

@bot.command(name='serverstats')
async def server_stats(ctx, hours: int = 24):
    session = Session()
    cutoff = time.time() - hours * 3600
    rows = session.query(ServerStatsDB.timestamp, ServerStatsDB.players).filter(ServerStatsDB.timestamp >= cutoff).all()
    session.close()
    if not rows:
        return await ctx.send('Нет данных.')
    df = pd.DataFrame(rows, columns=['timestamp', 'players'])
    df['time'] = pd.to_datetime(df['timestamp'], unit='s')
    plt.figure(figsize=(10, 4))
    plt.plot(df['time'], df['players'], marker='o')
    plt.title(f'Онлайн сервера за последние {hours} ч.')
    plt.xlabel('Время')
    plt.ylabel('Игроков')
    plt.grid(True)
    buf = io.BytesIO()
    plt.savefig(buf, format='png')
    buf.seek(0)
    await ctx.send(file=discord.File(buf, 'stats.png'))

# ---------- Инфо ----------
@bot.command(name='botinfo')
async def bot_info(ctx):
    embed = discord.Embed(title='ℹ️ Информация о боте', color=discord.Color.blue())
    embed.add_field(name='Задержка', value=f'{round(bot.latency * 1000)} мс')
    embed.add_field(name='Серверов', value=len(bot.guilds))
    
    log_ch = config.get('log_channel')
    embed.add_field(name='Лог-канал', value=f'<#{log_ch}>' if log_ch else 'Не задан')
    
    embed.add_field(name='Логирование', value='Включено' if config.get('logging_enabled') else 'Выключено')
    
    appeal_ch = config.get('appeal_channel')
    embed.add_field(name='Канал заявок', value=f'<#{appeal_ch}>' if appeal_ch else 'Не задан')
    
    auto_role = config.get('auto_role_id')
    embed.add_field(name='Авто-роль', value=f'<@&{auto_role}>' if auto_role else 'Не задана')
    
    welcome_ch = config.get('welcome_channel_id')
    embed.add_field(name='Приветственный канал', value=f'<#{welcome_ch}>' if welcome_ch else 'Не задан')
    
    filter_ch = config.get('chat_filter_channel_id')
    embed.add_field(name='Канал фильтрации', value=f'<#{filter_ch}>' if filter_ch else 'Не задан')
    
    immune_role = config.get('auto_mute_immune_role_id')
    embed.add_field(name='Иммунная роль', value=f'<@&{immune_role}>' if immune_role else 'Не задана')
    
    game_chat_ch = config.get('game_chat_channel_id')
    embed.add_field(name='Игровой чат (оповещения)', value=f'<#{game_chat_ch}>' if game_chat_ch else 'Не задан')
    
    alert_ch = config.get('server_alert_channel_id')
    embed.add_field(name='Канал оповещений о сервере', value=f'<#{alert_ch}>' if alert_ch else 'Не задан')
    
    alert_enabled = config.get('server_alert_enabled', True)
    embed.add_field(name='Оповещения о сервере', value='Включены' if alert_enabled else 'Выключены')
    
    alert_ping = config.get('server_alert_ping_here', False)
    embed.add_field(name='Пинг @here в оповещениях', value='Включен' if alert_ping else 'Выключен')
    
    embed.add_field(name='Режим тех. работ', value='🔧 Включён' if config.get('maintenance_mode') else '✅ Выключен')
    
    vc_trigger = config.get('temp_vc_trigger_id')
    embed.add_field(name='Триггер приватных комнат', value=f'<#{vc_trigger}>' if vc_trigger else 'Не задан')
    vc_category = config.get('temp_vc_category_id')
    embed.add_field(name='Категория приватных комнат', value=f'<#{vc_category}>' if vc_category else 'Не задана')
    
    await ctx.send(embed=embed)

@bot.command(name='ping')
async def ping(ctx):
    await ctx.send(f'🏓 Понг! {round(bot.latency * 1000)} мс')

# ---------- Справка ----------
async def send_help(ctx, command_name=None):
    if command_name is None:
        embed = discord.Embed(
            title='📋 Команды бота',
            description='Используйте `!help <команда>` для подробностей.',
            color=discord.Color.blue()
        )
        embed.add_field(name='📋 Информация', value='`!status`, `!players`, `!user`, `!botinfo`, `!ping`, `!help`, `!serverstats`', inline=False)
        embed.add_field(name='🖥️ Сервер и оповещения', value='`!serveralertchannel`, `!setgamechatchannel`, `!toggleserveralert`, `!togglealertping`, `!watch`', inline=False)
        embed.add_field(name='🛡️ Модерирование и поддержка', value='`!ban`, `!unban`, `!kick`, `!mute`, `!unmute`, `!clear`, `!warn`, `!warnings`, `!clearwarns`, `!check`, `!ubrequest`, `!ubaccept`, `!ubreject`, `!ticket`, `!close`', inline=False)
        embed.add_field(name='🏆 Рейтинг и экономика', value='`!rep`, `!toprep`, `!balance`, `!daily`, `!shop`, `!buy`, `!addbal`, `!removebal`, `!setbal`, `!rank`, `!givexp`, `!removexp`, `!setlevel`', inline=False)
        embed.add_field(name='😄 Развлечения', value='`!roll`, `!flip`, `!8ball`, `!choose`, `!calc`, `!fact`, `!addjoke`, `!randomjoke`, `!getjoke`, `!listjokes`, `!listapproved`, `!approvejoke`, `!rejectjoke`, `!deletejoke`, `!addquote`, `!quote`, `!poll`, `!pollend`', inline=False)
        embed.add_field(name='🔧 Утилиты', value='`!remind`, `!say`', inline=False)
        embed.add_field(name='⚙️ Настройки', value='`!logchannel`, `!setappealchannel`, `!reactionrole`, `!autorole`, `!welcomechannel`, `!setchatfilterchannel`, `!setimmunerole`, `!setconsolechannel`', inline=False)
        embed.add_field(name='🔩 Администрирование', value='`!togglelogs`, `!togglecheckban`, `!toggleserveralert`, `!togglealertping`, `!maintenance`, `!setvctrigger`, `!setvccategory`', inline=False)
        embed.set_footer(text="kalk productions")
        await ctx.send(embed=embed)
    else:
        cmd = bot.get_command(command_name)
        if cmd is None:
            await ctx.send('❌ Команда не найдена.')
            return
        embed = discord.Embed(title=f'Команда: !{cmd.name}', color=discord.Color.green())
        desc = {
            'status': 'Показывает статус сервера Aternos.\n**Использование:** `!status`',
            'players': 'Показывает количество игроков онлайн.\n**Использование:** `!players`',
            'user': 'Информация об участнике.\n**Использование:** `!user [@участник]`',
            'botinfo': 'Информация о боте.',
            'ping': 'Проверить задержку бота.\n**Использование:** `!ping`',
            'help': 'Эта справка.',
            'serverstats': 'График онлайна сервера за N часов.\n**Использование:** `!serverstats [часы]`',
            'serveralertchannel': 'Установить канал для оповещений о запуске/остановке сервера.\n**Использование:** `!serveralertchannel #канал`',
            'setgamechatchannel': 'Установить канал, куда DiscordSRV пересылает чат игры.\n**Использование:** `!setgamechatchannel #канал`',
            'toggleserveralert': 'Включить/выключить оповещения о сервере.\n**Использование:** `!toggleserveralert`',
            'togglealertping': 'Включить/выключить пинг @here в оповещениях о сервере.\n**Использование:** `!togglealertping`',
            'watch': 'Добавить/удалить игрока в отслеживание.\n**Использование:** `!watch add/del ник`',
            'ban': 'Банит участника (можно временно).\n**Использование:** `!ban @участник [длительность] [причина]`',
            'unban': 'Разбанить пользователя по ID.\n**Использование:** `!unban <ID> [причина]`',
            'kick': 'Кикает участника.\n**Использование:** `!kick @участник [причина]`',
            'mute': 'Мутит участника на время.\n**Использование:** `!mute @участник <длительность> [причина]`',
            'unmute': 'Снимает тайм-аут.\n**Использование:** `!unmute @участник`',
            'clear': 'Удаляет сообщения.\n**Использование:** `!clear <количество>`',
            'warn': 'Выдаёт устное предупреждение.\n**Использование:** `!warn @участник [причина]`',
            'warnings': 'Список предупреждений.\n**Использование:** `!warnings [@участник]`',
            'clearwarns': 'Очищает предупреждения (админ).\n**Использование:** `!clearwarns @участник`',
            'check': 'Проверить историю нарушений и профиль участника перед баном.\n**Использование:** `!check @участник`',
            'ubrequest': 'Подать заявку на разбан.\n**Использование:** `!ubrequest <ID_пользователя> [причина]`',
            'ubaccept': 'Принять заявку на разбан.\n**Использование:** `!ubaccept <ID_сообщения>`',
            'ubreject': 'Отклонить заявку.\n**Использование:** `!ubreject <ID_сообщения> [причина]`',
            'ticket': 'Создать тикет.\n**Использование:** `!ticket <причина>`',
            'close': 'Закрыть тикет (в канале тикета).\n**Использование:** `!close`',
            'rep': 'Повысить репутацию участника.\n**Использование:** `!rep @участник`',
            'toprep': 'Топ по репутации.\n**Использование:** `!toprep`',
            'balance': 'Показать баланс валюты.\n**Использование:** `!balance [@участник]`',
            'daily': 'Получить ежедневный бонус.\n**Использование:** `!daily`',
            'shop': 'Список ролей для покупки.\n**Использование:** `!shop`',
            'buy': 'Купить роль.\n**Использование:** `!buy @роль`',
            'addbal': 'Выдать валюту участнику (админ).\n**Использование:** `!addbal @участник <сумма>`',
            'removebal': 'Снять валюту у участника (админ).\n**Использование:** `!removebal @участник <сумма>`',
            'setbal': 'Установить точный баланс участнику (админ).\n**Использование:** `!setbal @участник <сумма>`',
            'rank': 'Показать уровень и XP.\n**Использование:** `!rank [@участник]`',
            'givexp': 'Выдать XP участнику (админ).\n**Использование:** `!givexp @участник <количество>`',
            'removexp': 'Снять XP у участника (админ).\n**Использование:** `!removexp @участник <количество>`',
            'setlevel': 'Установить точный уровень участнику (админ).\n**Использование:** `!setlevel @участник <уровень>`',
            'roll': 'Бросить кубик.\n**Использование:** `!roll [грани]`',
            'flip': 'Подбросить монетку.\n**Использование:** `!flip`',
            '8ball': 'Магический шар (да/нет).\n**Использование:** `!8ball вопрос`',
            'choose': 'Выбрать из списка.\n**Использование:** `!choose вариант1 | вариант2 | ...`',
            'calc': 'Калькулятор.\n**Использование:** `!calc 2+2*3`',
            'fact': 'Случайный факт.\n**Использование:** `!fact`',
            'addjoke': 'Добавить шутку (требует модерации).\n**Использование:** `!addjoke` (бот запросит контент)',
            'randomjoke': 'Показать случайную одобренную шутку.\n**Использование:** `!randomjoke`',
            'getjoke': 'Показать шутку по ID.\n**Использование:** `!getjoke <номер>`',
            'listjokes': 'Список ожидающих проверки шуток (админ).\n**Использование:** `!listjokes`',
            'listapproved': 'Список одобренных шуток (админ).\n**Использование:** `!listapproved`',
            'approvejoke': 'Одобрить шутку (админ).\n**Использование:** `!approvejoke <внутренний_ID>`',
            'rejectjoke': 'Отклонить шутку (админ).\n**Использование:** `!rejectjoke <внутренний_ID>`',
            'deletejoke': 'Удалить шутку навсегда (админ).\n**Использование:** `!deletejoke <внутренний_ID>`',
            'addquote': 'Добавить цитату.\n**Использование:** `!addquote <текст>`',
            'quote': 'Показать случайную цитату или по ID.\n**Использование:** `!quote [ID]`',
            'poll': 'Создать голосование (можно с таймером).\n**Использование:** `!poll [время] | вопрос | вариант1 | вариант2 ...`',
            'pollend': 'Завершить голосование.\n**Использование:** `!pollend <ID_сообщения>`',
            'remind': 'Установить напоминание.\n**Использование:** `!remind <время> <текст>`',
            'say': 'Отправить сообщение от лица бота (администратор).\n**Использование:**\n`!say #канал текст`\n`!say #канал embed: Заголовок | Описание | Поле1 | Знач1 | Поле2 | Знач2 | ЦветHEX | КартинкаURL`',
            'logchannel': 'Установить лог-канал.\n**Использование:** `!logchannel #канал`',
            'setappealchannel': 'Установить канал для апелляций.\n**Использование:** `!setappealchannel #канал`',
            'reactionrole': 'Создать сообщение для выдачи ролей по реакции.\n**Использование:** `!reactionrole #канал`',
            'autorole': 'Установить роль для новых участников.\n**Использование:** `!autorole @роль`',
            'welcomechannel': 'Установить канал для приветствий.\n**Использование:** `!welcomechannel #канал`',
            'setchatfilterchannel': 'Установить канал для запрета медиа/ссылок.\n**Использование:** `!setchatfilterchannel #канал`',
            'setimmunerole': 'Установить роль, которую нельзя автоматически мутить.\n**Использование:** `!setimmunerole @роль`',
            'setconsolechannel': 'Установить канал для консоли сервера.\n**Использование:** `!setconsolechannel #канал`',
            'togglelogs': 'Вкл/выкл логирование.\n**Использование:** `!togglelogs`',
            'togglecheckban': 'Включить/выключить обязательную проверку перед баном.\n**Использование:** `!togglecheckban`',
            'maintenance': 'Включить/выключить режим технических работ (администратор).\n**Использование:** `!maintenance` (вкл) или `!maintenance off` (выкл)',
            'setvctrigger': 'Установить голосовой канал-триггер для приватных комнат.\n**Использование:** `!setvctrigger #канал`',
            'setvccategory': 'Установить категорию для приватных комнат.\n**Использование:** `!setvccategory НазваниеКатегории`',
        }
        embed.add_field(name='Описание', value=desc.get(cmd.name, 'Описание отсутствует.'), inline=False)
        embed.set_footer(text="kalk productions")
        await ctx.send(embed=embed)

@bot.command(name='help')
async def help_command(ctx, *, command_name=None):
    await send_help(ctx, command_name)
    
# ---------- Система шуток ----------
@bot.command(name='addjoke')
async def add_joke(ctx):
    await ctx.send('📸 Скиньте шутку (текст, картинку, гифку, стикер) в этот чат.')
    def check(m):
        return m.author == ctx.author and m.channel == ctx.channel
    try:
        msg = await bot.wait_for('message', timeout=60.0, check=check)
    except asyncio.TimeoutError:
        return await ctx.send('⏰ Время вышло.')

    content = msg.content.strip() or ''
    attachment_url = ''

    if msg.attachments:
        attachment_url = msg.attachments[0].url
        if content and '.' in content and not content.startswith('http'):
            content = ''
    elif msg.stickers:
        attachment_url = msg.stickers[0].url
    else:
        match = re.search(r'(https?://\S+)', content)
        if match:
            attachment_url = match.group(0)
            content = content.replace(attachment_url, '').strip()

    if not content and not attachment_url:
        return await ctx.send('❌ Вы не прислали ни текста, ни вложения.')

    session = Session()
    joke = JokeDB(
        author_id=str(ctx.author.id),
        content=content,
        attachment_url=attachment_url,
        status='pending',
        created_at=time.time()
    )
    session.add(joke)
    session.commit()
    session.close()

    await ctx.send('✅ Шутка отправлена на модерацию!')

@bot.command(name='approvejoke')
@commands.has_permissions(administrator=True)
async def approve_joke(ctx, db_id: int):
    session = Session()
    joke = session.query(JokeDB).filter_by(id=db_id).first()
    if not joke:
        session.close()
        return await ctx.send('❌ Шутка с таким ID не найдена.')
    if joke.status != 'pending':
        session.close()
        return await ctx.send('❌ Шутка уже обработана.')

    max_id = session.query(JokeDB.joke_id).filter(JokeDB.joke_id.isnot(None)).order_by(JokeDB.joke_id.desc()).limit(1).scalar()
    new_id = max_id + 1 if max_id is not None else 1

    joke.joke_id = new_id
    joke.status = 'approved'
    session.commit()
    session.close()
    await ctx.send(f'✅ Шутка одобрена! Её ID: **{new_id}**')

@bot.command(name='rejectjoke')
@commands.has_permissions(administrator=True)
async def reject_joke(ctx, db_id: int):
    session = Session()
    joke = session.query(JokeDB).filter_by(id=db_id).first()
    if not joke:
        session.close()
        return await ctx.send('❌ Шутка с таким ID не найдена.')
    joke.status = 'rejected'
    session.commit()
    session.close()
    await ctx.send('❌ Шутка отклонена.')

@bot.command(name='randomjoke')
async def random_joke(ctx):
    session = Session()
    jokes = session.query(JokeDB).filter_by(status='approved').all()
    if not jokes:
        session.close()
        return await ctx.send('😢 Нет одобренных шуток.')
    joke = random.choice(jokes)
    session.close()
    await send_joke(ctx, joke)

@bot.command(name='getjoke')
async def get_joke(ctx, joke_id: int):
    session = Session()
    joke = session.query(JokeDB).filter_by(joke_id=joke_id, status='approved').first()
    session.close()
    if not joke:
        return await ctx.send('❌ Шутка не найдена.')
    await send_joke(ctx, joke)

@bot.command(name='listjokes')
@commands.has_permissions(administrator=True)
async def list_jokes(ctx):
    session = Session()
    pending = session.query(JokeDB).filter_by(status='pending').all()
    session.close()
    if not pending:
        return await ctx.send('📭 Нет шуток на модерации.')
    lines = [f'ID {j.id}: {j.content[:50]}... от <@{j.author_id}>' for j in pending]
    await ctx.send('\n'.join(lines)[:2000])

async def send_joke(ctx, joke):
    embed = discord.Embed(color=discord.Color.gold())
    if joke.content:
        embed.description = joke.content
    if joke.attachment_url:
        embed.set_image(url=joke.attachment_url)
    embed.set_footer(text=f'Шутка #{joke.joke_id}')
    await ctx.send(embed=embed)
    
@bot.command(name='deletejoke')
@commands.has_permissions(administrator=True)
async def delete_joke(ctx, db_id: int):
    session = Session()
    joke = session.query(JokeDB).filter_by(id=db_id).first()
    if not joke:
        session.close()
        return await ctx.send('❌ Шутка с таким ID не найдена.')
    session.delete(joke)
    session.commit()
    session.close()
    await ctx.send(f'🗑️ Шутка (внутренний ID {db_id}) удалена.')

@bot.command(name='listapproved')
@commands.has_permissions(administrator=True)
async def list_approved(ctx):
    session = Session()
    jokes = session.query(JokeDB).filter_by(status='approved').order_by(JokeDB.joke_id).all()
    session.close()
    if not jokes:
        return await ctx.send('📭 Нет одобренных шуток.')
    lines = [f'#{j.joke_id} (внутр. ID {j.id}): {j.content[:40]}...' for j in jokes]
    await ctx.send('\n'.join(lines)[:2000])

# ---------- Система цитат ----------
@bot.command(name='addquote')
async def add_quote(ctx, *, text: str):
    session = Session()
    quote = QuoteDB(author_id=str(ctx.author.id), content=text, created_at=time.time())
    session.add(quote)
    session.commit()
    session.close()
    await ctx.send('✅ Цитата добавлена!')

@bot.command(name='quote')
async def random_quote(ctx, quote_id: int = None):
    session = Session()
    if quote_id is not None:
        quote = session.query(QuoteDB).filter_by(id=quote_id).first()
    else:
        quotes = session.query(QuoteDB).all()
        quote = random.choice(quotes) if quotes else None
    session.close()
    if not quote:
        return await ctx.send('❌ Цитата не найдена.')
    embed = discord.Embed(description=f'💬 *"{quote.content}"*', color=discord.Color.teal())
    embed.set_footer(text=f'Цитата #{quote.id} от <@{quote.author_id}>')
    await ctx.send(embed=embed)

# ---------- Мини-игры и полезности ----------
@bot.command(name='say')
@commands.has_permissions(administrator=True)
async def say(ctx, channel: discord.TextChannel, *, args: str = None):
    if args is None:
        return await ctx.send('❌ Укажите текст или параметры Embed.\n'
                              '**Текст:** `!say #канал Привет!`\n'
                              '**Embed:** `!say #канал embed: Заголовок | Описание | Поле1 | Знач1 | Поле2 | Знач2 | FF0000 | https://example.com/image.png`')

    if args.startswith('embed:'):
        parts = [p.strip() for p in args[6:].split('|')]
        if len(parts) < 1:
            return await ctx.send('❌ Укажите хотя бы заголовок для Embed.')

        title = parts[0] if len(parts) > 0 else None
        description = parts[1] if len(parts) > 1 else None
        fields = []
        i = 2
        while i + 1 < len(parts):
            if re.match(r'^[0-9A-Fa-f]{6}$', parts[i]) or parts[i].startswith('http'):
                break
            fields.append((parts[i], parts[i+1]))
            i += 2
        color = None
        if i < len(parts) and re.match(r'^[0-9A-Fa-f]{6}$', parts[i]):
            color = discord.Color(int(parts[i], 16))
            i += 1
        image_url = None
        if i < len(parts) and parts[i].startswith('http'):
            image_url = parts[i]

        embed = discord.Embed(
            title=title,
            description=description,
            color=color or discord.Color.blue()
        )
        for name, value in fields:
            embed.add_field(name=name, value=value, inline=False)
        if image_url:
            embed.set_thumbnail(url=image_url)

        try:
            await channel.send(embed=embed)
            await ctx.message.delete()
        except Exception as e:
            await ctx.send(f'❌ Ошибка при отправке Embed: {e}')
    else:
        try:
            await channel.send(args)
            await ctx.message.delete()
        except Exception as e:
            await ctx.send(f'❌ Ошибка при отправке сообщения: {e}')

@bot.command(name='8ball', aliases=['шар'])
async def eight_ball(ctx, *, question: str):
    answers = [
        'Бесспорно', 'Предрешено', 'Никаких сомнений', 'Определённо да',
        'Можешь быть уверен в этом', 'Мне кажется — да', 'Вероятнее всего',
        'Хорошие перспективы', 'Знаки говорят — да', 'Да',
        'Пока не ясно, попробуй снова', 'Спроси позже', 'Лучше не рассказывать',
        'Сейчас нельзя предсказать', 'Сконцентрируйся и спроси опять',
        'Даже не думай', 'Мой ответ — нет', 'По моим данным — нет',
        'Перспективы не очень хорошие', 'Весьма сомнительно'
    ]
    await ctx.send(f'🎱 {random.choice(answers)}')

@bot.command(name='choose', aliases=['выбери'])
async def choose(ctx, *, args: str):
    options = [opt.strip() for opt in args.split('|') if opt.strip()]
    if len(options) < 2:
        return await ctx.send('❌ Укажите хотя бы 2 варианта через `|`.')
    await ctx.send(f'🔀 Я выбираю: **{random.choice(options)}**')

@bot.command(name='calc', aliases=['калькулятор'])
async def calc(ctx, *, expression: str):
    try:
        allowed = re.sub(r'[^0-9+\-*/(). ]', '', expression)
        result = eval(allowed)
        await ctx.send(f'🧮 {expression} = **{result}**')
    except:
        await ctx.send('❌ Ошибка в выражении.')

@bot.command(name='fact')
async def fact(ctx):
    facts = [
        'Осьминоги имеют три сердца.',
        'Банан — это ягода, а клубника — нет.',
        'Средняя продолжительность жизни муравья — 30 дней.',
        'Сердце синего кита размером с автомобиль.',
        'Человеческий мозг на 75% состоит из воды.',
        'В году больше деревьев, чем звёзд в нашей галактике.',
        'Самый длинный полёт курицы составил 13 секунд.',
        'Морские выдры держатся за лапы, чтобы не расстаться во сне.',
        'В Японии существует остров кроликов.',
        'Пингвины делают предложение с помощью камешка.'
    ]
    await ctx.send(f'📌 Факт: {random.choice(facts)}')
    
# ---------- Документация Админ-панели ----------
@bot.command(name='apanel', aliases=['ap'])
async def admin_panel_help(ctx):
    allowed_ids = [ctx.guild.owner_id, config.get('admin_panel_friend_id')]
    if ctx.author.id not in allowed_ids:
        await ctx.message.delete()
        return

    embed = discord.Embed(
        title="🔧 Админ-панель — полная документация",
        description=(
            "Эта панель доступна только в специальном канале (настраивается командой `!setadminpanel #канал`).\n"
            "Ниже описаны все 14 кнопок и как ими пользоваться."
        ),
        color=discord.Color.dark_purple()
    )

    embed.add_field(
        name="1. ➕ Роль",
        value="**Добавить роль участнику**\n• Нажмите кнопку, введите @участника или его ID.\n• Появится выпадающий список со всеми ролями сервера (кроме @everyone).\n• Выберите нужную роль – она сразу выдастся.",
        inline=False
    )
    embed.add_field(
        name="2. ➖ Роль",
        value="**Удалить роль у участника**\n• Нажмите кнопку, введите @участника или его ID.\n• Появится список только тех ролей, которые есть у участника.\n• Выберите роль – она будет снята.",
        inline=False
    )
    embed.add_field(
        name="3. 👢 Кик",
        value="**Кикнуть участника с сервера**\n• Нажмите кнопку, введите @участника, при необходимости укажите причину.\n• Участник будет удалён с сервера (сможет зайти снова).",
        inline=False
    )
    embed.add_field(
        name="4. 🔨 Бан",
        value="**Забанить участника**\n• Нажмите кнопку, введите @участника.\n• Можно указать длительность (например, `3д`, `1ч`) и причину.\n• Если длительность не указана — бан навсегда.\n• Временные баны автоматически снимаются по истечении срока.",
        inline=False
    )
    embed.add_field(
        name="5. 🔇 Мут (тайм-аут)",
        value="**Замутить участника**\n• Нажмите кнопку, введите @участника.\n• Обязательно укажите длительность (например, `10м`, `1ч`, `1д`).\n• Можно добавить причину.",
        inline=False
    )
    embed.add_field(
        name="6. 🔈 Размут",
        value="**Снять тайм-аут с участника**\n• Нажмите кнопку, введите @участника.\n• Тайм-аут мгновенно снимается.",
        inline=False
    )
    embed.add_field(
        name="7. 🗑️ Очистка чата",
        value="**Удалить сообщения в канале**\n• Нажмите кнопку, введите ID или #упоминание канала.\n• Введите количество (от 1 до 100).",
        inline=False
    )
    embed.add_field(
        name="8. 📢 Объявление",
        value="**Отправить Embed‑объявление в канал #объявления**\n• Заполните форму: заголовок, описание, поля (Имя|Значение), цвет (HEX), картинка.",
        inline=False
    )
    embed.add_field(
        name="9. 🔄 Рестарт",
        value="**Перезагрузить бота**\n• Нажмите кнопку, бот перезапустится благодаря `bot_start.bat`.",
        inline=False
    )
    embed.add_field(
        name="10. 📜 Логи",
        value="**Просмотр журнала аудита Discord**\n• Нажмите кнопку, введите тип действия (или оставьте пустым) и количество записей.",
        inline=False
    )
    embed.add_field(
        name="11. 📊 Опрос",
        value="**Создать опрос с реакциями**\n• Заполните вопрос, варианты через запятую, длительность, канал.",
        inline=False
    )
    embed.add_field(
        name="12. 📝 Заметки",
        value="**Секретные заметки об участниках (видят только модераторы, админы, владелец)**\n• Выберите действие: добавить, удалить, посмотреть.",
        inline=False
    )
    embed.add_field(
        name="13. 🎭 Режим допроса",
        value="**Изолировать участника**\n• Создаётся канал `꒰🎭꒱-⑅-допрос`, участник лишается ролей и возможности писать.",
        inline=False
    )
    embed.add_field(
        name="14. 🛡️ Режим тишины (Lockdown)",
        value="**Закрыть/открыть все текстовые каналы для @everyone**\n• Первое нажатие – закрыть, второе – открыть.",
        inline=False
    )

    embed.set_footer(text="kalk productions • Все действия логируются в стандартном лог-канале")
    await ctx.send(embed=embed)

# ---------- Запуск ----------
async def main():
    async with bot:
        await bot.start(DISCORD_TOKEN)

if __name__ == '__main__':
    asyncio.run(main())