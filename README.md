# DOUYINAUTO

Desktop automation tool for:

1. reading keywords from text files
2. searching Douyin videos in a persistent browser session
3. preferring newer, higher-like, short-form videos
4. downloading videos through SaveTik browser automation
5. rendering caption/title text from templates
6. uploading to Instagram Web with the original ratio

## Features

- plain-text inputs in `input/`
- persistent Douyin and Instagram browser sessions
- anti-bot wait flow for Douyin and SaveTik
- weighted Douyin candidate selection
- hard duration cap for long videos
- placeholder-based caption and title rendering
- Instagram upload flow with `Original` crop selection
- fresh-run launcher via `run_fresh.bat`

## Project Layout

- `input/keywords.txt`
- `input/caption_template.txt`
- `input/title_template.txt`
- `input/settings.txt`
- `output/videos/`
- `output/metadata/`
- `output/rendered/`
- `state/`
- `logs/`

## Commands

```powershell
python -m douyinauto session-init
python -m douyinauto instagram-session-init
python -m douyinauto dry-run
python -m douyinauto run
.\run_fresh.bat
```

## Setup

1. Install the package:

```powershell
pip install -e .[dev]
```

2. Install Playwright Chromium:

```powershell
python -m playwright install chromium
```

3. Log into Douyin once:

```powershell
python -m douyinauto session-init
```

4. Log into Instagram once:

```powershell
python -m douyinauto instagram-session-init
```

## Templates

Supported placeholders:

- `[author]`
- `[title]`
- `[keyword]`
- `[url]`

Example `caption_template.txt`:

```text
[title]

片源/SOURCE: 抖音/Douyin
COSPLAY姐姐/COSPLAYER: @[author]
```

## Important Settings

- `top_n`
- `candidate_pool_multiplier`
- `max_video_duration_seconds`
- `downloader_backend`
- `download_timeout_seconds`
- `savetik_retry_attempts`
- `savetik_retry_wait_seconds`
- `instagram_publish_enabled`
- `instagram_publish_timeout_seconds`

## Runtime Notes

- browser login sessions are local runtime data and are intentionally ignored by git
- generated videos, metadata, logs, and rendered text are runtime artifacts and are ignored by git
- `run_fresh.bat` cleans artifacts and logs, but keeps `processed_videos.json`

## Current Backend

- Douyin search: Playwright browser automation
- Downloader: SaveTik browser automation
- Instagram publish: Playwright browser automation
