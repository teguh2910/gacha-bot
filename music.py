from __future__ import annotations

import asyncio
import audioop
from collections import deque
from dataclasses import dataclass, field
import json
import math
import os
import shlex
import struct
import subprocess
import sys
from typing import Deque, Optional
import urllib.request

import discord
from discord import app_commands
from discord.ext import commands
import yt_dlp

# Konfigurasi yt-dlp untuk mengambil stream audio terbaik tanpa download file
YTDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "nocheckcertificate": True,
    "ignoreerrors": False,
    "logtostderr": False,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
    "extract_flat": False,
}

YTDL_PLAYLIST_OPTIONS = {
    **YTDL_OPTIONS,
    "noplaylist": False,
    "extract_flat": "in_playlist",
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}

IDLE_TIMEOUT_SECONDS = 300  # 5 menit idle sebelum bot keluar otomatis
MAX_PLAYLIST_ITEMS = 50  # Batas maksimal lagu yang dimuat dari satu playlist

ytdl = yt_dlp.YoutubeDL(YTDL_OPTIONS)
ytdl_playlist = yt_dlp.YoutubeDL(YTDL_PLAYLIST_OPTIONS)


@dataclass
class Track:
    """Metadata satu lagu dalam antrian."""

    title: str
    webpage_url: str
    stream_url: str
    duration: Optional[int]
    thumbnail: Optional[str]
    requester: discord.abc.User
    source_query: str
    http_headers: dict[str, str] = field(default_factory=dict)

    def format_duration(self) -> str:
        if self.duration is None:
            return "Live"
        minutes, seconds = divmod(int(self.duration), 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"


# Opsional: file cookies YouTube (berguna di VPS agar tidak kena blokir bot)
DEFAULT_COOKIES_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "cookies.txt"
)


def _get_cookies_file() -> Optional[str]:
    env_path = os.getenv("YTDLP_COOKIES_FILE", "").strip()
    if env_path and os.path.isfile(env_path):
        return env_path
    if os.path.isfile(DEFAULT_COOKIES_PATH):
        return DEFAULT_COOKIES_PATH
    return None


def _build_ytdl_options(*, playlist: bool = False) -> dict:
    opts = dict(YTDL_PLAYLIST_OPTIONS if playlist else YTDL_OPTIONS)
    cookies_file = _get_cookies_file()
    if cookies_file:
        opts["cookiefile"] = cookies_file
    return opts


def _is_bot_block_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "sign in to confirm" in msg
        or "not a bot" in msg
        or "http error 403" in msg
    )


def _extract_track_sync(query: str, requester: discord.abc.User) -> Track:
    """Ekstrak info audio dari URL atau kata kunci pencarian (dijalankan di executor)."""
    with yt_dlp.YoutubeDL(_build_ytdl_options(playlist=False)) as client:
        try:
            info = client.extract_info(query, download=False)
        except Exception as exc:
            # Fallback otomatis ke SoundCloud jika IP VPS diblokir bot check YouTube
            is_url = query.strip().lower().startswith(("http://", "https://"))
            if not is_url and _is_bot_block_error(exc):
                print(f"[Fallback] YouTube diblokir ({exc}), mencari di SoundCloud: {query}")
                info = client.extract_info(f"scsearch1:{query}", download=False)
            else:
                raise
    if info is None:
        raise ValueError("Lagu tidak ditemukan.")

    if "entries" in info:
        entries = [entry for entry in info["entries"] if entry]
        if not entries:
            raise ValueError("Tidak ada hasil pencarian yang ditemukan.")
        info = entries[0]

    stream_url = info.get("url")
    if not stream_url:
        raise ValueError("Gagal mendapatkan URL stream audio.")

    raw_headers = info.get("http_headers") or {}
    http_headers = {str(k): str(v) for k, v in raw_headers.items()}

    return Track(
        title=info.get("title") or "Tanpa Judul",
        webpage_url=info.get("webpage_url") or query,
        stream_url=stream_url,
        duration=info.get("duration"),
        thumbnail=info.get("thumbnail"),
        requester=requester,
        source_query=query,
        http_headers=http_headers,
    )


def _is_playlist_url(query: str) -> bool:
    lowered = query.strip().lower()
    if not lowered.startswith(("http://", "https://")):
        return False
    return "list=" in lowered or "/playlist" in lowered


def _build_entry_url(entry: dict) -> Optional[str]:
    url = entry.get("webpage_url") or entry.get("url")
    if url and str(url).startswith(("http://", "https://")):
        return str(url)
    entry_id = entry.get("id")
    if entry_id:
        return f"https://www.youtube.com/watch?v={entry_id}"
    return None


def _extract_playlist_sync(
    query: str, requester: discord.abc.User
) -> tuple[list[Track], Optional[str], int]:
    """Ekstrak daftar lagu dari URL playlist secara flat agar cepat."""
    with yt_dlp.YoutubeDL(_build_ytdl_options(playlist=True)) as client:
        info = client.extract_info(query, download=False)
    if info is None:
        raise ValueError("Playlist tidak ditemukan.")

    if "entries" not in info or not info.get("entries"):
        track = _extract_track_sync(query, requester)
        return [track], None, 1

    raw_entries = [entry for entry in info["entries"] if entry]
    total_found = len(raw_entries)
    if total_found == 0:
        raise ValueError("Playlist kosong atau tidak dapat diakses.")

    playlist_title = info.get("title") or "Playlist"
    tracks: list[Track] = []
    for entry in raw_entries[:MAX_PLAYLIST_ITEMS]:
        webpage_url = _build_entry_url(entry)
        if not webpage_url:
            continue
        tracks.append(
            Track(
                title=entry.get("title") or "Tanpa Judul",
                webpage_url=webpage_url,
                stream_url="",  # Diambil saat lagu mulai diputar
                duration=entry.get("duration"),
                thumbnail=entry.get("thumbnail"),
                requester=requester,
                source_query=webpage_url,
            )
        )

    if not tracks:
        raise ValueError("Tidak ada lagu valid di dalam playlist tersebut.")

    return tracks, playlist_title, total_found


def _fetch_top_indonesia_sync(
    limit: int, requester: discord.abc.User
) -> list[Track]:
    """Ambil daftar Top Songs Indonesia real-time dari iTunes RSS publik."""
    url = f"https://itunes.apple.com/id/rss/topsongs/limit={limit}/json"
    req = urllib.request.Request(url, headers={"User-Agent": "GachaMusicBot/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    entries = data.get("feed", {}).get("entry", [])
    if not isinstance(entries, list) or not entries:
        raise ValueError("Daftar Top Songs Indonesia tidak tersedia saat ini.")

    tracks: list[Track] = []
    for entry in entries[:limit]:
        name = (entry.get("im:name") or {}).get("label") or ""
        artist = (entry.get("im:artist") or {}).get("label") or ""
        if not name:
            continue
        display_title = f"{artist} - {name}" if artist else name
        link_info = entry.get("link")
        page_url = ""
        if isinstance(link_info, list) and link_info:
            page_url = (link_info[0].get("attributes") or {}).get("href") or ""
        elif isinstance(link_info, dict):
            page_url = (link_info.get("attributes") or {}).get("href") or ""
        images = entry.get("im:image") or []
        thumb = None
        if isinstance(images, list) and images:
            thumb = images[-1].get("label")
        tracks.append(
            Track(
                title=display_title,
                webpage_url=page_url or display_title,
                stream_url="",
                duration=None,
                thumbnail=thumb,
                requester=requester,
                source_query=display_title,
            )
        )
    if not tracks:
        raise ValueError("Tidak ada lagu valid di chart Top Songs Indonesia.")
    return tracks


async def fetch_top_indonesia(
    limit: int, requester: discord.abc.User
) -> list[Track]:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, _fetch_top_indonesia_sync, limit, requester
    )


async def fetch_track(query: str, requester: discord.abc.User) -> Track:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _extract_track_sync, query, requester)


async def fetch_tracks(
    query: str, requester: discord.abc.User
) -> tuple[list[Track], Optional[str], int]:
    loop = asyncio.get_running_loop()
    if _is_playlist_url(query):
        return await loop.run_in_executor(
            None, _extract_playlist_sync, query, requester
        )
    track = await loop.run_in_executor(None, _extract_track_sync, query, requester)
    return [track], None, 1


@dataclass
class GuildMusicState:
    """State pemutaran musik untuk satu server (guild)."""

    queue: Deque[Track] = field(default_factory=deque)
    current: Optional[Track] = None
    volume: float = 0.5  # 0.0 - 1.0
    loop_mode: str = "off"  # off | track | queue
    text_channel: Optional[discord.abc.Messageable] = None
    idle_task: Optional[asyncio.Task] = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class SineWaveSource(discord.AudioSource):
    """Sumber audio nada beep 440Hz murni (tanpa yt-dlp/ffmpeg) untuk tes suara."""

    def __init__(self, freq: float = 440.0, duration_sec: float = 3.0, volume: float = 0.25) -> None:
        self.freq = freq
        self.sample_rate = 48000
        self.frame_samples = 960  # 20ms @ 48kHz
        self.total_frames = int(duration_sec / 0.02)
        self.current_frame = 0
        self.volume = volume

    def read(self) -> bytes:
        if self.current_frame >= self.total_frames:
            return b""
        buf = bytearray()
        amp = int(32767 * self.volume)
        offset = self.current_frame * self.frame_samples
        for i in range(self.frame_samples):
            sample = int(amp * math.sin(2.0 * math.pi * self.freq * (offset + i) / self.sample_rate))
            # Stereo s16le (L + R)
            buf += struct.pack("<hh", sample, sample)
        self.current_frame += 1
        return bytes(buf)


class YTDLPPipeSource(discord.AudioSource):
    """Stream audio lewat pipe yt-dlp -> ffmpeg dengan fallback anti-403."""

    STRATEGIES = [
        ["-f", "bestaudio[ext=m4a]/bestaudio/best"],
        ["--extractor-args", "youtube:player_client=tv_embedded", "-f", "bestaudio/best"],
        ["-f", "bestaudio/best"],
    ]

    def __init__(self, url: str) -> None:
        self.url = url
        self.ytdl_proc: Optional[subprocess.Popen] = None
        self.ffmpeg_proc: Optional[subprocess.Popen] = None
        self._first_chunk: Optional[bytes] = None
        self._start_with_fallback()

    def _spawn(self, extra_args: list[str]) -> tuple[subprocess.Popen, subprocess.Popen]:
        cookies_args: list[str] = []
        cookies_file = _get_cookies_file()
        if cookies_file:
            cookies_args = ["--cookies", cookies_file]

        ytdl_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "yt_dlp",
                "-q",
                "--no-warnings",
                "--no-playlist",
                "--no-check-certificates",
                "--retries",
                "3",
                *cookies_args,
                *extra_args,
                "-o",
                "-",
                self.url,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        ffmpeg_proc = subprocess.Popen(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "warning",
                "-i",
                "pipe:0",
                "-f",
                "s16le",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-vn",
                "pipe:1",
            ],
            stdin=ytdl_proc.stdout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if ytdl_proc.stdout is not None:
            ytdl_proc.stdout.close()
        return ytdl_proc, ffmpeg_proc

    def _start_with_fallback(self) -> None:
        for idx, extra_args in enumerate(self.STRATEGIES):
            ytdl_proc, ffmpeg_proc = self._spawn(extra_args)
            self.ytdl_proc = ytdl_proc
            self.ffmpeg_proc = ffmpeg_proc
            # Baca frame pertama untuk memastikan stream benar-benar hidup (tidak 403)
            chunk = ffmpeg_proc.stdout.read(3840) if ffmpeg_proc.stdout else b""
            if len(chunk) == 3840:
                self._first_chunk = chunk
                return
            print(f"[YTDLPPipe] Strategi #{idx + 1} gagal ({extra_args}), mencoba fallback...")
            self.cleanup()

    def read(self) -> bytes:
        if self._first_chunk is not None:
            chunk = self._first_chunk
            self._first_chunk = None
            return chunk
        if self.ffmpeg_proc is None or self.ffmpeg_proc.stdout is None:
            return b""
        data = self.ffmpeg_proc.stdout.read(3840)
        if len(data) != 3840:
            return b""
        return data

    def is_opus(self) -> bool:
        return False

    def cleanup(self) -> None:
        for proc in (self.ffmpeg_proc, self.ytdl_proc):
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        for proc, name in ((self.ytdl_proc, "yt-dlp"), (self.ffmpeg_proc, "ffmpeg")):
            if proc is not None and proc.stderr is not None:
                try:
                    err = proc.stderr.read().decode("utf-8", errors="ignore").strip()
                    if err:
                        print(f"[{name} stderr] {err[:400]}")
                except Exception:
                    pass
                try:
                    proc.stderr.close()
                except Exception:
                    pass
        if self.ffmpeg_proc is not None and self.ffmpeg_proc.stdout is not None:
            try:
                self.ffmpeg_proc.stdout.close()
            except Exception:
                pass
        self.ffmpeg_proc = None
        self.ytdl_proc = None


class MonitoringSource(discord.AudioSource):
    """Wrapper untuk mencatat apakah audio PCM yang dikirim benar-benar berisi suara."""

    def __init__(
        self,
        source: discord.AudioSource,
        label: str,
        vc: Optional[discord.VoiceClient] = None,
    ) -> None:
        self.source = source
        self.label = label
        self.vc = vc
        self.frames = 0
        self.rms_sum = 0
        self.rms_max = 0

    def read(self) -> bytes:
        data = self.source.read()
        if data:
            self.frames += 1
            try:
                rms = audioop.rms(data, 2)
            except Exception:
                rms = 0
            self.rms_sum += rms
            if rms > self.rms_max:
                self.rms_max = rms
            if self.frames in (25, 150, 500):
                avg = self.rms_sum / max(self.frames, 1)
                dave_info = ""
                if self.vc is not None:
                    conn = getattr(self.vc, "_connection", None)
                    dave_sess = getattr(conn, "dave_session", None)
                    dave_ready = getattr(dave_sess, "ready", None) if dave_sess else None
                    can_enc = getattr(conn, "can_encrypt", None)
                    dave_info = f" can_encrypt={can_enc} dave_ready={dave_ready}"
                print(
                    f"[AudioDiag] {self.label}: frames={self.frames} "
                    f"avg_rms={avg:.1f} max_rms={self.rms_max}{dave_info}"
                )
        return data

    def is_opus(self) -> bool:
        return self.source.is_opus()

    def cleanup(self) -> None:
        self.source.cleanup()


class MusicCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.states: dict[int, GuildMusicState] = {}

    def get_state(self, guild_id: int) -> GuildMusicState:
        if guild_id not in self.states:
            self.states[guild_id] = GuildMusicState()
        return self.states[guild_id]

    def cancel_idle_timer(self, state: GuildMusicState) -> None:
        if state.idle_task and not state.idle_task.done():
            state.idle_task.cancel()
        state.idle_task = None

    def start_idle_timer(self, guild: discord.Guild, state: GuildMusicState) -> None:
        self.cancel_idle_timer(state)

        async def _disconnect_after_idle() -> None:
            try:
                await asyncio.sleep(IDLE_TIMEOUT_SECONDS)
                vc = guild.voice_client
                if vc and vc.is_connected() and not vc.is_playing() and not vc.is_paused():
                    if state.text_channel:
                        await state.text_channel.send(
                            "Tidak ada lagu diputar selama 5 menit, saya keluar dari voice channel."
                        )
                    await vc.disconnect()
                    state.current = None
                    state.queue.clear()
            except asyncio.CancelledError:
                pass

        state.idle_task = self.bot.loop.create_task(_disconnect_after_idle())

    async def ensure_voice(
        self, interaction: discord.Interaction
    ) -> Optional[discord.VoiceClient]:
        """Pastikan user ada di voice channel dan bot sudah terhubung."""
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.followup.send(
                "Perintah ini hanya bisa digunakan di dalam server.", ephemeral=True
            )
            return None

        user_voice = interaction.user.voice
        if not user_voice or not user_voice.channel:
            await interaction.followup.send(
                "Kamu harus masuk ke voice channel terlebih dahulu!", ephemeral=True
            )
            return None

        target_channel = user_voice.channel
        vc = interaction.guild.voice_client

        if vc is None:
            vc = await target_channel.connect()
        elif vc.channel != target_channel:
            await vc.move_to(target_channel)

        return vc

    def create_track_embed(self, title_label: str, track: Track) -> discord.Embed:
        embed = discord.Embed(
            title=title_label,
            description=f"[{track.title}]({track.webpage_url})",
            color=discord.Color.blurple(),
        )
        embed.add_field(name="Durasi", value=track.format_duration(), inline=True)
        embed.add_field(name="Diminta oleh", value=track.requester.mention, inline=True)
        if track.thumbnail:
            embed.set_thumbnail(url=track.thumbnail)
        return embed

    async def play_next(self, guild: discord.Guild) -> None:
        state = self.get_state(guild.id)
        async with state.lock:
            vc = guild.voice_client
            if not vc or not vc.is_connected():
                state.current = None
                return

            # Tangani mode loop
            previous = state.current
            if previous is not None:
                if state.loop_mode == "track":
                    try:
                        # Refresh stream URL karena URL YouTube bisa kedaluwarsa
                        next_track = await fetch_track(
                            previous.webpage_url, previous.requester
                        )
                    except Exception:
                        next_track = previous
                    state.current = next_track
                    self._start_audio(guild, vc, state, next_track)
                    return
                elif state.loop_mode == "queue":
                    state.queue.append(previous)

            if not state.queue:
                state.current = None
                self.start_idle_timer(guild, state)
                return

            next_track = state.queue.popleft()
            lookup_query = (
                next_track.source_query
                if (not next_track.stream_url and next_track.source_query)
                else next_track.webpage_url
            )
            try:
                # Ambil ulang stream URL agar tetap valid (dan wajib untuk item playlist/topid)
                next_track = await fetch_track(
                    lookup_query, next_track.requester
                )
            except Exception as exc:
                if not next_track.stream_url:
                    print(f"[Playlist Track Error] {next_track.title}: {exc}")
                    if state.text_channel:
                        try:
                            await state.text_channel.send(
                                f"Gagal memuat **{next_track.title}**, lanjut ke lagu berikutnya."
                            )
                        except discord.HTTPException:
                            pass
                    state.current = None
                    # Lepas lock dulu lewat task baru agar tidak deadlock
                    self.bot.loop.create_task(self.play_next(guild))
                    return

            state.current = next_track
            self.cancel_idle_timer(state)
            self._start_audio(guild, vc, state, next_track)

            if state.text_channel:
                embed = self.create_track_embed("Sedang Memutar", next_track)
                try:
                    await state.text_channel.send(embed=embed)
                except discord.HTTPException:
                    pass

    def _build_ffmpeg_options(self, track: Track) -> dict[str, str]:
        before_parts = [FFMPEG_OPTIONS["before_options"]]
        if track.http_headers:
            header_lines = "".join(
                f"{key}: {value}\r\n" for key, value in track.http_headers.items()
            )
            before_parts.append(f"-headers {shlex.quote(header_lines)}")
        return {
            "before_options": " ".join(before_parts),
            "options": FFMPEG_OPTIONS["options"],
        }

    def _log_voice_diag(self, vc: discord.VoiceClient, label: str) -> None:
        conn = getattr(vc, "_connection", None)
        dave_ver = getattr(conn, "dave_protocol_version", None)
        can_enc = getattr(conn, "can_encrypt", None)
        dave_sess = getattr(conn, "dave_session", None)
        dave_ready = getattr(dave_sess, "ready", None) if dave_sess else None
        print(
            f"[VoiceDiag] {label}: connected={vc.is_connected()} mode={vc.mode} "
            f"dave_ver={dave_ver} can_encrypt={can_enc} dave_ready={dave_ready} "
            f"dave_sess={dave_sess is not None} opus={discord.opus.is_loaded()}"
        )

    def _start_audio(
        self,
        guild: discord.Guild,
        vc: discord.VoiceClient,
        state: GuildMusicState,
        track: Track,
    ) -> None:
        self._log_voice_diag(vc, f"start '{track.title}'")
        raw_source = YTDLPPipeSource(track.webpage_url)
        vol_source = discord.PCMVolumeTransformer(raw_source, volume=state.volume)
        audio_source = MonitoringSource(vol_source, track.title, vc=vc)

        def _after_play(error: Optional[Exception]) -> None:
            if error:
                print(f"[Audio Error] Guild {guild.id}: {error}")
            fut = asyncio.run_coroutine_threadsafe(
                self.play_next(guild), self.bot.loop
            )
            try:
                fut.result(timeout=10)
            except Exception as exc:
                print(f"[Queue Error] Guild {guild.id}: {exc}")

        vc.play(audio_source, after=_after_play)

    @app_commands.command(
        name="play", description="Putar lagu atau playlist dari URL atau judul."
    )
    @app_commands.describe(query="Judul lagu, URL video, atau URL playlist YouTube")
    async def play(self, interaction: discord.Interaction, query: str) -> None:
        await interaction.response.defer()
        vc = await self.ensure_voice(interaction)
        if vc is None or interaction.guild is None:
            return

        state = self.get_state(interaction.guild.id)
        state.text_channel = interaction.channel

        try:
            tracks, playlist_title, total_found = await fetch_tracks(
                query, interaction.user
            )
        except Exception as exc:
            await interaction.followup.send(
                f"Gagal memutar lagu/playlist: `{exc}`", ephemeral=True
            )
            return

        # Mode satu lagu
        if len(tracks) == 1 and playlist_title is None:
            track = tracks[0]
            if not track.stream_url:
                try:
                    track = await fetch_track(track.webpage_url, interaction.user)
                except Exception as exc:
                    await interaction.followup.send(
                        f"Gagal memuat stream lagu: `{exc}`", ephemeral=True
                    )
                    return

            async with state.lock:
                is_busy = vc.is_playing() or vc.is_paused() or state.current is not None
                if is_busy:
                    state.queue.append(track)
                    embed = self.create_track_embed(
                        f"Ditambahkan ke Antrian (#{len(state.queue)})", track
                    )
                    await interaction.followup.send(embed=embed)
                else:
                    state.current = track
                    self.cancel_idle_timer(state)
                    self._start_audio(interaction.guild, vc, state, track)
                    embed = self.create_track_embed("Sedang Memutar", track)
                    await interaction.followup.send(embed=embed)
            return

        # Mode playlist
        first_to_play: Optional[Track] = None
        async with state.lock:
            is_busy = vc.is_playing() or vc.is_paused() or state.current is not None
            if is_busy:
                state.queue.extend(tracks)
            else:
                first_to_play = tracks[0]
                rest = tracks[1:]
                state.queue.extend(rest)

        if first_to_play is not None:
            try:
                first_to_play = await fetch_track(
                    first_to_play.webpage_url, first_to_play.requester
                )
            except Exception as exc:
                await interaction.followup.send(
                    f"Playlist ditemukan, tetapi gagal memuat lagu pertama: `{exc}`",
                    ephemeral=True,
                )
                return

            async with state.lock:
                state.current = first_to_play
                self.cancel_idle_timer(state)
                self._start_audio(interaction.guild, vc, state, first_to_play)

        embed = discord.Embed(
            title=f"Playlist Ditambahkan: {playlist_title or 'Playlist'}",
            description=f"**{len(tracks)} lagu** ditambahkan ke antrian.",
            color=discord.Color.blurple(),
        )
        if first_to_play is not None:
            embed.add_field(
                name="Sedang Memutar",
                value=f"[{first_to_play.title}]({first_to_play.webpage_url}) "
                f"(`{first_to_play.format_duration()}`)",
                inline=False,
            )
        if total_found > len(tracks):
            embed.set_footer(
                text=f"Dibatasi {MAX_PLAYLIST_ITEMS} lagu pertama dari {total_found} lagu di playlist."
            )
        await interaction.followup.send(embed=embed)

    @app_commands.command(name="pause", description="Jeda lagu yang sedang diputar.")
    async def pause(self, interaction: discord.Interaction) -> None:
        vc = interaction.guild.voice_client if interaction.guild else None
        if not vc or not vc.is_playing():
            await interaction.response.send_message(
                "Tidak ada lagu yang sedang diputar.", ephemeral=True
            )
            return
        vc.pause()
        await interaction.response.send_message("Lagu dijeda.")

    @app_commands.command(name="resume", description="Lanjutkan lagu yang dijeda.")
    async def resume(self, interaction: discord.Interaction) -> None:
        vc = interaction.guild.voice_client if interaction.guild else None
        if not vc or not vc.is_paused():
            await interaction.response.send_message(
                "Tidak ada lagu yang sedang dijeda.", ephemeral=True
            )
            return
        vc.resume()
        await interaction.response.send_message("Lagu dilanjutkan.")

    @app_commands.command(name="skip", description="Lewati lagu yang sedang diputar.")
    async def skip(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        vc = interaction.guild.voice_client
        if not vc or (not vc.is_playing() and not vc.is_paused()):
            await interaction.response.send_message(
                "Tidak ada lagu untuk dilewati.", ephemeral=True
            )
            return
        state = self.get_state(interaction.guild.id)
        if state.loop_mode == "track":
            state.loop_mode = "off"
        vc.stop()
        await interaction.response.send_message("Melewati lagu...")

    @app_commands.command(
        name="stop", description="Hentikan pemutaran dan kosongkan antrian."
    )
    async def stop(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        vc = interaction.guild.voice_client
        state = self.get_state(interaction.guild.id)
        state.queue.clear()
        state.current = None
        state.loop_mode = "off"
        if vc and (vc.is_playing() or vc.is_paused()):
            vc.stop()
        if vc and vc.is_connected():
            self.start_idle_timer(interaction.guild, state)
        await interaction.response.send_message("Musik dihentikan dan antrian dikosongkan.")

    @app_commands.command(name="queue", description="Lihat daftar antrian lagu.")
    async def queue_cmd(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        state = self.get_state(interaction.guild.id)
        if not state.current and not state.queue:
            await interaction.response.send_message(
                "Antrian kosong.", ephemeral=True
            )
            return

        embed = discord.Embed(title="Antrian Musik", color=discord.Color.blurple())
        if state.current:
            embed.add_field(
                name="Sedang Diputar",
                value=f"[{state.current.title}]({state.current.webpage_url}) "
                f"(`{state.current.format_duration()}`)",
                inline=False,
            )

        if state.queue:
            lines = []
            for idx, track in enumerate(list(state.queue)[:10], start=1):
                lines.append(
                    f"**{idx}.** [{track.title}]({track.webpage_url}) "
                    f"(`{track.format_duration()}`)"
                )
            if len(state.queue) > 10:
                lines.append(f"... dan {len(state.queue) - 10} lagu lainnya.")
            embed.add_field(
                name=f"Berikutnya ({len(state.queue)} lagu)",
                value="\n".join(lines),
                inline=False,
            )

        embed.set_footer(
            text=f"Volume: {int(state.volume * 100)}% | Loop: {state.loop_mode}"
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="nowplaying", description="Tampilkan lagu yang sedang diputar."
    )
    async def nowplaying(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        state = self.get_state(interaction.guild.id)
        if not state.current:
            await interaction.response.send_message(
                "Tidak ada lagu yang sedang diputar.", ephemeral=True
            )
            return
        embed = self.create_track_embed("Sedang Memutar", state.current)
        embed.set_footer(
            text=f"Volume: {int(state.volume * 100)}% | Loop: {state.loop_mode}"
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="volume", description="Atur volume pemutaran (1-100).")
    @app_commands.describe(level="Tingkat volume dari 1 sampai 100")
    async def volume(
        self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 100]
    ) -> None:
        if not interaction.guild:
            return
        state = self.get_state(interaction.guild.id)
        state.volume = level / 100.0
        vc = interaction.guild.voice_client
        if vc and isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = state.volume
        await interaction.response.send_message(f"Volume diatur ke **{level}%**.")

    @app_commands.command(name="loop", description="Atur mode pengulangan lagu.")
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="Mati", value="off"),
            app_commands.Choice(name="Ulangi lagu ini", value="track"),
            app_commands.Choice(name="Ulangi antrian", value="queue"),
        ]
    )
    async def loop_cmd(
        self, interaction: discord.Interaction, mode: app_commands.Choice[str]
    ) -> None:
        if not interaction.guild:
            return
        state = self.get_state(interaction.guild.id)
        state.loop_mode = mode.value
        await interaction.response.send_message(f"Mode loop diatur ke: **{mode.name}**.")

    @app_commands.command(
        name="shuffle", description="Acak urutan lagu di dalam antrian."
    )
    async def shuffle(self, interaction: discord.Interaction) -> None:
        import random

        if not interaction.guild:
            return
        state = self.get_state(interaction.guild.id)
        if len(state.queue) < 2:
            await interaction.response.send_message(
                "Minimal butuh 2 lagu di antrian untuk diacak.", ephemeral=True
            )
            return
        items = list(state.queue)
        random.shuffle(items)
        state.queue = deque(items)
        await interaction.response.send_message("Antrian berhasil diacak!")

    @app_commands.command(
        name="topid", description="Putar daftar lagu Top Indonesia saat ini."
    )
    @app_commands.describe(jumlah="Jumlah lagu Top Indonesia yang dimasukkan (1-25, default 10)")
    async def topid(
        self,
        interaction: discord.Interaction,
        jumlah: app_commands.Range[int, 1, 25] = 10,
    ) -> None:
        await interaction.response.defer()
        vc = await self.ensure_voice(interaction)
        if vc is None or interaction.guild is None:
            return

        state = self.get_state(interaction.guild.id)
        state.text_channel = interaction.channel

        try:
            tracks = await fetch_top_indonesia(int(jumlah), interaction.user)
        except Exception as exc:
            await interaction.followup.send(
                f"Gagal mengambil chart Top Indonesia: `{exc}`", ephemeral=True
            )
            return

        first_to_play: Optional[Track] = None
        async with state.lock:
            is_busy = vc.is_playing() or vc.is_paused() or state.current is not None
            if is_busy:
                state.queue.extend(tracks)
            else:
                first_to_play = tracks[0]
                state.queue.extend(tracks[1:])

        if first_to_play is not None:
            try:
                first_to_play = await fetch_track(
                    first_to_play.source_query, first_to_play.requester
                )
            except Exception as exc:
                await interaction.followup.send(
                    f"Chart Top Indonesia ditemukan, tetapi gagal memutar lagu pertama (**{first_to_play.title}**): `{exc}`",
                    ephemeral=True,
                )
                return

            async with state.lock:
                state.current = first_to_play
                self.cancel_idle_timer(state)
                self._start_audio(interaction.guild, vc, state, first_to_play)

        preview_lines = [
            f"**{idx}.** {t.title}" for idx, t in enumerate(tracks[:10], start=1)
        ]
        if len(tracks) > 10:
            preview_lines.append(f"... dan {len(tracks) - 10} lagu lainnya.")

        embed = discord.Embed(
            title=f"Top {len(tracks)} Lagu Indonesia",
            description="\n".join(preview_lines),
            color=discord.Color.red(),
        )
        if first_to_play is not None:
            embed.add_field(
                name="Sedang Memutar",
                value=f"[{first_to_play.title}]({first_to_play.webpage_url}) "
                f"(`{first_to_play.format_duration()}`)",
                inline=False,
            )
        embed.set_footer(text="Sumber chart: Apple Music / iTunes Indonesia")
        await interaction.followup.send(embed=embed)

    @app_commands.command(
        name="testaudio", description="Putar nada beep 440Hz selama 3 detik untuk tes suara."
    )
    async def testaudio(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        vc = await self.ensure_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        if vc.is_playing() or vc.is_paused():
            vc.stop()
        self._log_voice_diag(vc, "testaudio")
        source = MonitoringSource(SineWaveSource(), "testaudio-440Hz", vc=vc)
        vc.play(source)
        await interaction.followup.send(
            "Memutar nada beep **440Hz** selama 3 detik (tanpa YouTube/FFmpeg). Apakah terdengar?"
        )

    @app_commands.command(name="leave", description="Keluarkan bot dari voice channel.")
    async def leave(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            return
        vc = interaction.guild.voice_client
        state = self.get_state(interaction.guild.id)
        self.cancel_idle_timer(state)
        state.queue.clear()
        state.current = None
        state.loop_mode = "off"
        if vc and vc.is_connected():
            await vc.disconnect()
            await interaction.response.send_message("Keluar dari voice channel.")
        else:
            await interaction.response.send_message(
                "Bot tidak sedang berada di voice channel.", ephemeral=True
            )

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        # Bersihkan state jika bot di-kick / disconnect manual
        if self.bot.user and member.id == self.bot.user.id and after.channel is None:
            state = self.get_state(member.guild.id)
            self.cancel_idle_timer(state)
            state.current = None
            state.queue.clear()
            state.loop_mode = "off"
            return

        # Auto-disconnect jika bot sendirian di voice channel
        vc = member.guild.voice_client
        if vc and vc.channel and len([m for m in vc.channel.members if not m.bot]) == 0:
            state = self.get_state(member.guild.id)
            self.start_idle_timer(member.guild, state)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MusicCog(bot))
