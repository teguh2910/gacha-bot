import asyncio
import logging
import os
import sys

import discord
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
PREFIX = os.getenv("COMMAND_PREFIX", "!")


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


class MusicBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        intents.voice_states = True
        super().__init__(command_prefix=PREFIX, intents=intents)

    async def setup_hook(self) -> None:
        await self.load_extension("music")
        synced = await self.tree.sync()
        print(f"Slash commands tersinkronisasi: {len(synced)} perintah")

    async def on_ready(self) -> None:
        if self.user:
            print(f"Bot online sebagai {self.user} (ID: {self.user.id})")
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.listening, name="/play"
            )
        )


async def main() -> None:
    configure_logging()
    if not TOKEN or TOKEN == "masukkan_token_bot_discord_di_sini":
        print(
            "ERROR: DISCORD_TOKEN belum diatur.\n"
            "Salin .env.example menjadi .env lalu isi token bot Discord kamu.",
            file=sys.stderr,
        )
        sys.exit(1)

    bot = MusicBot()
    async with bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nBot dihentikan.")
