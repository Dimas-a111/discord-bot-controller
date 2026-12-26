import asyncio
import os
import time
import uuid
from collections import defaultdict
from typing import Any

import discord
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

class BotManager:
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True

        self.bot = commands.Bot(command_prefix="!", intents=intents)
        self.loop = None
        self.bot_task = None
        self.events = defaultdict(asyncio.Queue)
        self.clients = set()
        self.pending_interactions = {}
        self.dynamic_commands = set()
        self.started_at = None

        @self.bot.event
        async def on_ready():
            self.started_at = time.time()
            print(f"Discord bot connected as {self.bot.user}")

        @self.bot.event
        async def on_message(message):
            if message.author.bot:
                return
            event = {
                "id": str(uuid.uuid4()),
                "type": "message",
                "message_id": str(message.id),
                "guild_id": str(message.guild.id) if message.guild else None,
                "channel_id": str(message.channel.id),
                "author_id": str(message.author.id),
                "author": str(message.author),
                "content": message.content,
                "created_at": message.created_at.isoformat(),
            }
            await self._broadcast(event)
            await self.bot.process_commands(message)

    def register_client(self, client_id):
        self.clients.add(client_id)

    async def _broadcast(self, event):
        targets = self.clients or {"penguinmod"}
        for client_id in targets:
            await self.events[client_id].put(event)

    async def start(self):
        if self.bot.is_ready():
            return {"ok": True, "message": "Bot is already online"}
        if self.bot_task and not self.bot_task.done():
            return {"ok": True, "message": "Bot is starting"}
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            return {"ok": False, "error": "DISCORD_TOKEN is missing from environment"}
        self.bot_task = asyncio.create_task(self.bot.start(token))
        await asyncio.sleep(1)
        if self.bot_task.done():
            try:
                self.bot_task.result()
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        return {"ok": True, "message": "Bot start requested"}

    async def stop(self):
        if self.bot.is_closed():
            return {"ok": True, "message": "Bot is already offline"}
        await self.bot.close()
        return {"ok": True, "message": "Bot stopped"}

    def status(self):
        return {
            "ok": True,
            "online": self.bot.is_ready(),
            "connecting": bool(self.bot_task and not self.bot_task.done() and not self.bot.is_ready()),
        }

    def username(self):
        if not self.bot.user:
            return {"ok": True, "username": None}
        return {"ok": True, "username": str(self.bot.user), "id": str(self.bot.user.id)}

    def member_count(self, guild_id):
        guild = self.bot.get_guild(int(guild_id))
        if guild is None:
            return {"ok": False, "error": "Guild not found or bot is offline"}
        return {"ok": True, "guild_id": str(guild.id), "member_count": guild.member_count}

    def channel_name(self, channel_id):
        channel = self.bot.get_channel(int(channel_id))
        if channel is None:
            return {"ok": False, "error": "Channel not found or bot is offline"}
        return {"ok": True, "channel_id": str(channel.id), "name": getattr(channel, "name", str(channel))}

    async def next_event(self, client_id, timeout):
        self.register_client(client_id)
        try:
            return await asyncio.wait_for(self.events[client_id].get(), timeout=timeout) if timeout else self.events[client_id].get_nowait()
        except (asyncio.TimeoutError, asyncio.QueueEmpty):
            return None

    async def register_command(self, data: dict[str, Any]):
        if not self.bot.is_ready():
            return {"ok": False, "error": "Start the bot before registering commands"}
        name = str(data.get("name", "")).strip().lower()
        description = str(data.get("description", "A command registered by the extension")).strip()
        if not name or len(name) > 32 or not name.replace("-", "").replace("_", "").isalnum():
            return {"ok": False, "error": "Command name must be 1-32 characters and contain only letters, numbers, - or _"}
        description = description[:100]
        if name in self.dynamic_commands:
            return {"ok": False, "error": "That command is already registered"}
        async def callback(interaction: discord.Interaction):
            await interaction.response.defer()
            interaction_id = str(interaction.id)
            self.pending_interactions[interaction_id] = interaction
            await self._broadcast({
                "id": str(uuid.uuid4()),
                "type": "slash_command",
                "interaction_id": interaction_id,
                "command": name,
                "user_id": str(interaction.user.id),
                "username": str(interaction.user),
                "guild_id": str(interaction.guild_id) if interaction.guild_id else None,
                "channel_id": str(interaction.channel_id) if interaction.channel_id else None,
                "options": {opt.name: opt.value for opt in interaction.data.get("options", [])},
            })
        command = discord.app_commands.Command(name=name, description=description, callback=callback)
        self.bot.tree.add_command(command)
        try:
            await self.bot.tree.sync()
        except Exception as exc:
            self.bot.tree.remove_command(name)
            return {"ok": False, "error": f"Command sync failed: {exc}"}
        self.dynamic_commands.add(name)
        return {"ok": True, "message": f"/{name} registered"}

    async def reply_to_command(self, data):
        interaction_id = str(data.get("interaction_id", ""))
        message = str(data.get("message", ""))
        if not interaction_id or not message:
            return {"ok": False, "error": "interaction_id and message are required"}
        interaction = self.pending_interactions.pop(interaction_id, None)
        if interaction is None:
            return {"ok": False, "error": "Interaction not found or reply already sent"}
        try:
            await interaction.followup.send(message[:2000])
            return {"ok": True, "message": "Command reply sent"}
        except discord.DiscordException as exc:
            return {"ok": False, "error": str(exc)}

    async def send_message(self, data):
        channel_id = data.get("channel_id")
        message = str(data.get("message", ""))
        if not channel_id or not message:
            return {"ok": False, "error": "channel_id and message are required"}
        channel = self.bot.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(channel_id))
            except discord.DiscordException as exc:
                return {"ok": False, "error": f"Channel unavailable: {exc}"}
        if not hasattr(channel, "send"):
            return {"ok": False, "error": "This channel cannot receive messages"}
        try:
            sent = await channel.send(message[:2000])
            return {"ok": True, "message_id": str(sent.id)}
        except discord.DiscordException as exc:
            return {"ok": False, "error": str(exc)}
