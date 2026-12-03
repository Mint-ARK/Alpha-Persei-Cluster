"""Native sticker catalog and the shared game unlock rules."""

import base64
from io import BytesIO
import json
import logging
from functools import lru_cache
from pathlib import Path


_ROOT = Path(__file__).resolve().parent
_IMAGES = _ROOT / "static_web" / "extracted_assets" / "stickers"
_BASE_UNLOCKED = (
    343, 240, 346, 227, 349, 352, 339, 207, 342, 239, 345, 242, 226, 348,
    351, 338, 206, 341, 344, 241, 225, 347, 228, 350, 353, 321, 205, 340,
)


@lru_cache(maxsize=1)
def sticker_catalog():
    with (_ROOT / "data" / "ai_sticker_emotion_map.json").open(encoding="utf-8") as stream:
        return {int(key): row for key, row in json.load(stream).items()}


@lru_cache(maxsize=1)
def _sticker_prompt_map():
    try:
        with (_ROOT / "data" / "ai_sticker_prompt_map.json").open(encoding="utf-8") as stream:
            data = json.load(stream)
        if isinstance(data, dict):
            return {key: row for key, row in data.items() if isinstance(row, dict)}
    except (OSError, ValueError):
        pass
    logging.getLogger(__name__).warning("无法读取 ai_sticker_prompt_map.json，沿用表情基础描述")
    return {}


def unlocked_sticker_ids(db, uid):
    """Keep the native sc_12039 order and account/material compatibility."""
    unlocked = dict.fromkeys(_BASE_UNLOCKED)
    for row in db.query("SELECT emoji_id FROM chat_sticker WHERE uid=?", (uid,)) or ():
        emoji_id = int(row["emoji_id"])
        if emoji_id < 90000:
            unlocked[emoji_id] = None
    try:
        from inventory_service import get_sticker_item_map
        item_map = get_sticker_item_map()
    except Exception:
        item_map = {}
    for row in db.query(
        "SELECT id FROM material WHERE uid=? AND id>=90000 AND id<92000 AND num>0", (uid,)
    ) or ():
        emoji_id = item_map.get(int(row["id"]), int(row["id"]))
        if emoji_id < 90000:
            unlocked[emoji_id] = None
    return list(unlocked)


def available_stickers(db, uid):
    unlocked = set(unlocked_sticker_ids(db, uid))
    return {
        sticker_id: sticker for sticker_id, sticker in sticker_catalog().items()
        if sticker_id in unlocked or (sticker.get("free") == 1 and sticker.get("display_type") != 1)
    }


def sticker_icon_url(sticker_id):
    filename = f"{sticker_id}.webp"
    return f"extracted_assets/stickers/{filename}" if (_IMAGES / filename).is_file() else ""


def sticker_content(sticker_id):
    sticker = sticker_catalog().get(sticker_id)
    return f"[表情：{sticker['name']}]" if sticker else f"[表情 #{sticker_id}]"


def sticker_model_text(sticker_id):
    prompt = _sticker_prompt_map().get(str(sticker_id), {}).get("prompt_text")
    if isinstance(prompt, str) and prompt.strip():
        return prompt.strip()
    sticker = sticker_catalog().get(sticker_id, {})
    action = sticker.get("action")
    emotion = sticker.get("emotion_tag")
    details = "，".join(part for part in (
        f"动作或文字为「{action}」" if action else "",
        f"可能表达{emotion}" if emotion else "",
    ) if part)
    return f"[玩家发送一张表情，{details}]" if details else "[玩家发送一张表情]"


def sticker_model_vision_text(sticker_id):
    text = "玩家发送了一张表情。请结合前面的对话理解它，并自然回复。"
    description = _sticker_prompt_map().get(str(sticker_id), {}).get("visual_desc")
    if isinstance(description, str) and description.strip():
        text += f"辅助描述为「{description.strip()}」。如有出入，请以图片为准。"
    return text


def sticker_model_image(sticker_id):
    """Read only catalog assets. Send one image, with chronological frames for GIFs."""
    sticker = sticker_catalog().get(sticker_id)
    if not sticker:
        return None
    webp = _IMAGES / f"{sticker_id}.webp"
    gif = _IMAGES / f"{sticker_id}.gif"
    try:
        from PIL import Image
    except ImportError:
        # Portable runtimes without Pillow can still pass through the static preview.
        try:
            raw = webp.read_bytes()
        except OSError:
            return None
        return ("image/webp", base64.b64encode(raw).decode("ascii"))

    path = gif if sticker["type"] == 2 and gif.is_file() else webp
    with Image.open(path) as asset:
        last = min(asset.n_frames - 1, 120)
        indices = sorted({0, last // 3, 2 * last // 3, last})
        image = Image.new("RGB", (224 * len(indices), 224), "white")
        for column, frame_index in enumerate(indices):
            asset.seek(frame_index)
            frame = asset.convert("RGBA")
            frame.thumbnail((216, 216))
            x = 224 * column + (224 - frame.width) // 2
            y = (224 - frame.height) // 2
            image.paste(frame, (x, y), frame)
    with BytesIO() as output:
        image.save(output, format="PNG")
        return ("image/png", base64.b64encode(output.getvalue()).decode("ascii"))
