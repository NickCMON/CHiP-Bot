"""Administrator-only, read-only export of legacy Discord Hero Guide threads.

Preserves raw text, embeds, attachments and Discord source links. It does not
edit or delete original posts or attempt to infer equipment/weapon statistics.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import discord
from discord import app_commands

log = logging.getLogger("chip.hero_export")
ZIP_LIMIT = 7 * 1024 * 1024
ATTACHMENT_LIMIT = 30 * 1024 * 1024
TOTAL_ATTACHMENT_LIMIT = 600 * 1024 * 1024
THREAD_LIMIT = 500
ID_PATTERN = re.compile(r"^\d{8}T\d{6}Z_[a-f0-9]{8}$")
SEASON_PATTERN = re.compile(r"\bS(?:eason[\s_-]*)?(10|[1-9])\b", re.IGNORECASE)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def dump(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_filename(filename: str) -> str:
    return (re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(filename).name).strip("._")[:96]
            or "attachment")


def season_hint(name: str) -> str | None:
    match = SEASON_PATTERN.search(name)
    return f"S{match.group(1)}" if match else None


async def find_threads(
    guild: discord.Guild, channel: discord.TextChannel
) -> tuple[list[discord.Thread], list[str]]:
    threads: dict[int, discord.Thread] = {}
    warnings: list[str] = []
    try:
        for thread in await guild.active_threads():
            if thread.parent_id == channel.id:
                threads[thread.id] = thread
    except (discord.Forbidden, discord.HTTPException) as exc:
        warnings.append(f"Unable to list all active threads: {exc}")

    async def archived(private: bool, joined: bool = False) -> None:
        try:
            async for thread in channel.archived_threads(
                limit=None, private=private, joined=joined
            ):
                threads[thread.id] = thread
        except (discord.Forbidden, discord.HTTPException) as exc:
            warnings.append(
                f"Cannot list archived threads (private={private}, joined={joined}): {exc}"
            )

    await archived(private=False)
    perms = channel.permissions_for(guild.me) if guild.me else None
    if perms is not None and perms.manage_threads:
        await archived(private=True)
    else:
        await archived(private=True, joined=True)
        warnings.append(
            "CHiP lacks Manage Threads; private threads CHiP has not joined "
            "may not be included."
        )
    ordered = sorted(threads.values(), key=lambda t: (t.name.lower(), t.id))
    if len(ordered) > THREAD_LIMIT:
        warnings.append(
            f"Thread limit reached: {len(ordered) - THREAD_LIMIT} threads omitted."
        )
    return ordered[:THREAD_LIMIT], warnings


async def capture_thread(
    channel: discord.TextChannel,
    thread: discord.Thread,
    payload: Path,
    total_bytes: list[int],
    warnings: list[str],
) -> dict:
    season = season_hint(thread.name)
    folder = f"heroes/{season or 'unclassified'}/{thread.id}"
    messages: list[discord.Message] = []
    try:
        async for message in thread.history(limit=None, oldest_first=True):
            messages.append(message)
    except (discord.Forbidden, discord.HTTPException) as exc:
        warnings.append(f"Unable to read thread {thread.name} ({thread.id}): {exc}")

    # Existing-message thread starters can live in the parent text channel.
    try:
        starter = await channel.fetch_message(thread.id)
        if all(message.id != starter.id for message in messages):
            messages.insert(0, starter)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass

    records = []
    for message in messages:
        record = {
            "id": str(message.id),
            "created_at": message.created_at.isoformat(),
            "edited_at": message.edited_at.isoformat() if message.edited_at else None,
            "author_id": str(message.author.id),
            "author_name": message.author.display_name,
            "jump_url": message.jump_url,
            "content": message.content,
            "embeds": [e.to_dict() for e in message.embeds],
            "attachments": [],
        }
        for attachment in message.attachments:
            item = {
                "id": str(attachment.id),
                "filename": attachment.filename,
                "size": attachment.size,
                "content_type": attachment.content_type,
                "url": attachment.url,
                "saved_as": None,
                "status": "unavailable",
            }
            if attachment.size > ATTACHMENT_LIMIT:
                item["status"] = "too_large_for_download"
                warnings.append(
                    f"{thread.name}: {attachment.filename} exceeds per-file limit."
                )
            elif total_bytes[0] + attachment.size > TOTAL_ATTACHMENT_LIMIT:
                item["status"] = "total_download_limit_reached"
                warnings.append(
                    f"{thread.name}: {attachment.filename} exceeds total download limit."
                )
            else:
                relative = (
                    f"{folder}/attachments/{message.id}_{attachment.id}_"
                    f"{safe_filename(attachment.filename)}"
                )
                destination = payload / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                try:
                    await attachment.save(destination, use_cached=False)
                    total_bytes[0] += destination.stat().st_size
                    item["saved_as"] = relative
                    item["status"] = "downloaded"
                except (discord.Forbidden, discord.HTTPException, OSError) as exc:
                    destination.unlink(missing_ok=True)
                    item["status"] = f"download_failed_{type(exc).__name__}"
                    warnings.append(
                        f"{thread.name}: unable to download {attachment.filename}: {exc}"
                    )
            record["attachments"].append(item)
        records.append(record)

    output = {
        "thread_id": str(thread.id),
        "title": thread.name,
        "season_hint_from_title": season,
        "source_url": f"https://discord.com/channels/{channel.guild.id}/{thread.id}",
        "parent_channel_id": str(channel.id),
        "archived": thread.archived,
        "message_count": len(records),
        "messages": records,
    }
    dump(payload / folder / "thread.json", output)
    lines = [
        f"# {thread.name}", "",
        f"Source: {output['source_url']}",
        f"Season from title: {season or 'unclassified'}", "",
    ]
    for message in records:
        lines.extend([
            f"## {message['author_name']} — {message['created_at']}",
            message["jump_url"], "",
            message["content"] or "(No message text)", "",
        ])
        for attachment in message["attachments"]:
            lines.append(
                f"Attachment: {attachment['filename']} | {attachment['status']} | "
                f"{attachment['saved_as'] or attachment['url']}"
            )
        for embed in message["embeds"]:
            lines.append(
                "Embed JSON: " + json.dumps(embed, ensure_ascii=False, sort_keys=True)
            )
        lines.append("")
    guide_path = payload / folder / "guide.md"
    guide_path.write_text("\n".join(lines), encoding="utf-8")
    return output


def package_parts(
    payload: Path, export_folder: Path, export_id: str, warnings: list[str]
) -> list[str]:
    files = sorted(
        (p for p in payload.rglob("*") if p.is_file()),
        key=lambda p: ("/attachments/" in p.as_posix(), p.as_posix()),
    )
    per_part = ZIP_LIMIT - 512 * 1024
    batches: list[list[Path]] = [[]]
    current = 0
    for file in files:
        size = file.stat().st_size
        if size > per_part:
            warnings.append(
                f"File too big for ZIP part: {file.relative_to(payload).as_posix()}. "
                "It remains on the CHiP server; original attachment URL is in records."
            )
            continue
        if batches[-1] and current + size > per_part:
            batches.append([])
            current = 0
        batches[-1].append(file)
        current += size

    # Ensure the manifest inside the ZIP includes packaging warnings too.
    manifest_path = payload / "manifest.json"
    manifest = load(manifest_path)
    manifest["warnings"] = warnings
    dump(manifest_path, manifest)
    names = []
    for i, batch in enumerate(batches, 1):
        name = f"CHiP_Hero_Guides_{export_id}_part_{i:02d}.zip"
        destination = export_folder / name
        with zipfile.ZipFile(
            destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as archive:
            archive.writestr(
                "README_FIRST.txt",
                f"CHiP legacy Hero Guide export — {export_id}\n"
                f"Part {i} of {len(batches)}. Download ALL parts.\n"
                "Extract each ZIP into the same destination folder.\n"
                "Part 1 contains the text index and complete raw records.\n"
                "These are unverified source records, not final game statistics.\n"
                "Check manifest.json for missing/inaccessible media.\n",
            )
            for file in batch:
                archive.write(file, file.relative_to(payload).as_posix())
        if destination.stat().st_size > ZIP_LIMIT:
            raise RuntimeError(f"ZIP part exceeded size limit: {name}")
        names.append(name)
    return names


async def export_job(
    guild: discord.Guild,
    channel: discord.TextChannel,
    folder: Path,
    export_id: str,
) -> None:
    status_path = folder / "status.json"
    payload = folder / "payload"
    payload.mkdir(parents=True, exist_ok=True)
    progress = load(status_path)
    warnings: list[str] = []
    records: list[dict] = []
    total_bytes = [0]
    try:
        threads, warnings = await find_threads(guild, channel)
        progress.update({"phase": "reading", "thread_count": len(threads)})
        dump(status_path, progress)
        for index, thread in enumerate(threads, 1):
            records.append(
                await capture_thread(channel, thread, payload, total_bytes, warnings)
            )
            progress.update({
                "threads_processed": index,
                "attachment_bytes": total_bytes[0],
            })
            dump(status_path, progress)

        manifest = {
            "export_id": export_id,
            "created_at": now(),
            "guild_id": str(guild.id),
            "channel_id": str(channel.id),
            "channel_name": channel.name,
            "thread_count": len(records),
            "attachment_bytes_downloaded": total_bytes[0],
            "seasons_in_thread_titles": sorted(
                {r["season_hint_from_title"] for r in records
                 if r["season_hint_from_title"]},
                key=lambda season: int(season[1:]),
            ),
            "warnings": warnings,
            "note": (
                "Raw guide source, not verified hero statistics. "
                "No equipment or special-weapon data is inferred."
            ),
        }
        dump(payload / "records.json", records)
        dump(payload / "manifest.json", manifest)
        lines = [
            "# CHiP Hero Guide source index",
            f"Export: {export_id}",
            f"Channel: {channel.name}",
            f"Threads: {len(records)}", "",
        ]
        for entry in records:
            lines.append(
                f"- {entry['title']} | "
                f"{entry['season_hint_from_title'] or 'Unclassified'} | "
                f"{entry['message_count']} messages | {entry['source_url']}"
            )
        (payload / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        progress["phase"] = "packaging"
        dump(status_path, progress)
        parts = await asyncio.to_thread(
            package_parts, payload, folder, export_id, warnings
        )
        progress.update({
            "phase": "completed",
            "completed_at": now(),
            "part_count": len(parts),
            "archive_names": parts,
            "warnings_count": len(warnings),
        })
        dump(status_path, progress)
        log.info(
            "Hero export %s complete: %s threads, %s ZIP parts.",
            export_id, len(records), len(parts),
        )
    except Exception as exc:
        log.exception("Hero export %s failed", export_id)
        progress.update({
            "phase": "failed", "error": f"{type(exc).__name__}: {exc}"
        })
        dump(status_path, progress)


def register(bot: discord.Client, data_dir: Path) -> None:
    root = data_dir / "hero_exports"
    jobs: dict[int, asyncio.Task] = {}

    def folder_for(guild_id: int, export_id: str) -> Path:
        if not ID_PATTERN.fullmatch(export_id):
            raise ValueError("Invalid export ID")
        return root / str(guild_id) / export_id

    def latest(guild_id: int) -> str | None:
        path = root / str(guild_id) / "latest.json"
        return load(path).get("export_id") if path.is_file() else None

    group = app_commands.Group(
        name="hero-export",
        description="Admin-only archive of original hero-guide threads and media.",
    )

    @group.command(name="run", description="Archive every accessible hero thread and attachment.")
    @app_commands.describe(
        channel="The ORIGINAL text channel containing the Hero Guide threads."
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def run(interaction: discord.Interaction, channel: discord.TextChannel):
        guild = interaction.guild
        if guild is None or channel.guild.id != guild.id:
            await interaction.response.send_message(
                "Select a text channel in this server.", ephemeral=True
            )
            return
        if guild.me is None:
            await interaction.response.send_message(
                "CHiP could not verify channel permissions.", ephemeral=True
            )
            return
        permissions = channel.permissions_for(guild.me)
        if not permissions.view_channel or not permissions.read_message_history:
            await interaction.response.send_message(
                "CHiP needs View Channel and Read Message History in the source channel.",
                ephemeral=True,
            )
            return
        task = jobs.get(guild.id)
        if task is not None and not task.done():
            await interaction.response.send_message(
                "An export is already in progress. Use /hero-export status.",
                ephemeral=True,
            )
            return

        export_id = (
            datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + "_" + uuid.uuid4().hex[:8]
        )
        folder = folder_for(guild.id, export_id)
        folder.mkdir(parents=True, exist_ok=False)
        dump(folder / "status.json", {
            "export_id": export_id, "started_at": now(), "phase": "queued",
            "source_channel": str(channel.id), "threads_processed": 0,
        })
        dump(root / str(guild.id) / "latest.json", {"export_id": export_id})
        jobs[guild.id] = asyncio.create_task(
            export_job(guild, channel, folder, export_id),
            name=f"chip-hero-export-{export_id}",
        )
        await interaction.response.send_message(
            "🍪 Hero Guide export started (READ-ONLY).\n"
            f"Source channel: {channel.mention}\nExport ID: {export_id}\n"
            "Active and accessible archived threads will be collected with "
            "their text, images, and original links. "
            "Check /hero-export status, then /hero-export download for each ZIP part. "
            "Nothing is posted publicly.",
            ephemeral=True,
        )

    @group.command(name="status", description="Check progress of the latest hero export.")
    @app_commands.describe(export_id="Optional specific export ID.")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def status(interaction: discord.Interaction, export_id: str = ""):
        guild = interaction.guild
        if guild is None:
            return
        target = export_id.strip() or latest(guild.id)
        if not target or not ID_PATTERN.fullmatch(target):
            await interaction.response.send_message(
                "No valid export found yet.", ephemeral=True
            )
            return
        status_file = folder_for(guild.id, target) / "status.json"
        if not status_file.is_file():
            await interaction.response.send_message(
                "Export ID not found.", ephemeral=True
            )
            return
        result = load(status_file)
        phase = result.get("phase", "unknown")
        active = jobs.get(guild.id)
        if phase in ("queued", "reading", "packaging") and (
            active is None or active.done()
        ):
            phase = "interrupted (CHiP may have restarted)"
        summary = (
            f"🍪 Hero Guide export {target}\n"
            f"State: {phase}\n"
            f"Threads: {result.get('threads_processed', 0)}"
            f"/{result.get('thread_count', '?')}\n"
            f"Media downloaded: {result.get('attachment_bytes', 0) / 1048576:.1f} MiB\n"
            f"ZIP parts: {result.get('part_count', 0)}\n"
            f"Warnings: {result.get('warnings_count', 0)}"
        )
        if result.get("error"):
            summary += f"\nError: {str(result['error'])[:400]}"
        await interaction.response.send_message(summary, ephemeral=True)

    @group.command(name="download", description="Download a completed ZIP part privately.")
    @app_commands.describe(
        part="ZIP part number starting at 1.",
        export_id="Optional specific export ID (defaults to latest).",
    )
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def download(
        interaction: discord.Interaction,
        part: app_commands.Range[int, 1, 1000] = 1,
        export_id: str = "",
    ):
        guild = interaction.guild
        if guild is None:
            return
        target = export_id.strip() or latest(guild.id)
        if not target or not ID_PATTERN.fullmatch(target):
            await interaction.response.send_message(
                "No export found.", ephemeral=True
            )
            return
        folder = folder_for(guild.id, target)
        status_file = folder / "status.json"
        if not status_file.is_file():
            await interaction.response.send_message(
                "Export ID not found.", ephemeral=True
            )
            return
        result = load(status_file)
        if result.get("phase") != "completed":
            await interaction.response.send_message(
                "Export is not complete; check /hero-export status.",
                ephemeral=True,
            )
            return
        names = result.get("archive_names", [])
        if part > len(names):
            await interaction.response.send_message(
                f"Choose a ZIP part between 1 and {len(names)}.",
                ephemeral=True,
            )
            return
        archive = folder / names[part - 1]
        if not archive.is_file():
            await interaction.response.send_message(
                "ZIP file missing on CHiP storage.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await interaction.followup.send(
                f"📦 Hero Guide export {target}: ZIP part {part}/{len(names)}. "
                "Download all parts to get all available images and stats.",
                file=discord.File(archive),
                ephemeral=True,
            )
        except discord.HTTPException:
            log.exception("Unable to send hero guide ZIP part %s", part)
            await interaction.followup.send(
                "Discord rejected this ZIP download; inspect the Railway logs.",
                ephemeral=True,
            )

    bot.tree.add_command(group)
