"""Restore durable BackHome state from the login and optional detail snapshots."""

import json

from account_db import ARCHIVE_MAP
from backhome_service import IDOL_TRAINEE_RANK_POINTS


BACKHOME_SNAPSHOTS = {58001, 58063, 58169, 58189, 58191, 58195, 58203}


def restore_backhome(db, uid, snapshots, report, now_ts, *, detail=None):
    counts = {}
    if 58001 in snapshots or detail is not None:
        packet = snapshots.get(58001, {})
        detail_rooms = detail.get("dorms", []) if detail is not None else []
        rooms = {row["id"]: row for row in packet.get("dorm", [])}
        rooms.update((row["id"], row) for row in detail_rooms)
        inventory = detail or {}
        owned_archives = {db.get_archive_id(row["id"]) for row in db.query(
            "SELECT id FROM hero WHERE uid=? AND unlock=1", (uid,)
        )}
        db.upsert("backhome_meta", uid, {
            "last_fatigue_update_time": now_ts,
            "exhibition_id": inventory.get("exhibition_id", packet.get("exhibition_id", 5)),
            "share_is_open": int(packet.get("share_is_open", True)),
            "update_ts": now_ts,
        })
        counts.update(backhome_heroes=0, dorm_rooms=0, dorm_residents=0, dorm_gifts=0,
                      dorm_furniture=0, dorm_ingredients=0, dorm_suits=0)
        unknown_archives = set()
        for row in packet.get("backhome_hero", []):
            aid = row["archives_id"]
            if aid not in ARCHIVE_MAP:
                unknown_archives.add(aid)
                continue
            db.upsert("backhome_hero", uid, {
                "archives_id": aid, "hero_id": ARCHIVE_MAP[aid],
                "fatigue": row.get("fatigue", 120), "total_feed_times": row.get("total_feed_times", 0),
                "feed_times": 0, "is_lock": int(aid not in owned_archives or bool(row.get("is_lock", 0))),
                "update_ts": now_ts,
            }, keys=("uid", "archives_id"))
            counts["backhome_heroes"] += 1
        for row in rooms.values():
            dorm_id = row["id"]
            db.upsert("backhome_dorm", uid, {
                "dorm_id": dorm_id, "pos_id": row.get("pos_id", 0), "exp": row.get("exp", 0),
                "liked_num": row.get("liked_num", 0), "update_ts": now_ts,
            }, keys=("uid", "dorm_id"))
            counts["dorm_rooms"] += 1
            occupants = set(row.get("archives_id", []))
            residents = occupants & owned_archives & ARCHIVE_MAP.keys()
            unknown_archives.update(occupants - residents)
            for aid in sorted(residents):
                db.upsert("backhome_dorm_hero", uid, {
                    "dorm_id": dorm_id, "hero_id": aid, "update_ts": now_ts,
                }, keys=("uid", "dorm_id", "hero_id"))
                counts["dorm_residents"] += 1
            owner = next(iter(residents)) if len(residents) == 1 else 0
            for gift in row.get("give_furnitures", []):
                db.upsert("backhome_dorm_gift", uid, {
                    "dorm_id": dorm_id, "hero_id": owner, "furniture_id": gift["id"],
                    "num": gift["num"], "update_ts": now_ts,
                }, keys=("uid", "dorm_id", "furniture_id"))
                counts["dorm_gifts"] += 1
        for row in inventory.get("furnitures", packet.get("furnitures", [])):
            db.upsert("backhome_furniture", uid, {
                "furniture_id": row["furniture_id"], "num": row["num"],
                "give_num": row.get("give_num", 0), "update_ts": now_ts,
            }, keys=("uid", "furniture_id"))
            counts["dorm_furniture"] += 1
        for row in inventory.get("ingredients", packet.get("ingredients", [])):
            db.upsert("backhome_ingredient", uid, {
                "item_id": row["id"], "num": row["num"], "update_ts": now_ts,
            }, keys=("uid", "item_id"))
            counts["dorm_ingredients"] += 1
        suits = set(packet.get("backhome_suit_id_list", []))
        for suit_id in sorted(suits):
            db.upsert("backhome_suit", uid, {
                "suit_id": suit_id, "update_ts": now_ts,
            }, keys=("uid", "suit_id"))
        counts["dorm_suits"] = len(suits)
        counts.update(restore_canteen(db, uid, packet, report, now_ts))
        if unknown_archives:
            report["unmapped"]["backhome_archive_ids"] = sorted(unknown_archives)
        if detail is None:
            report["unmapped"]["dorm_detail_not_imported"] = True
        else:
            counts.update(restore_dorm_layouts(db, uid, detail_rooms, detail.get("template", []), report, now_ts))
            missing_layouts = sorted(rooms.keys() - {row["id"] for row in detail_rooms})
            if missing_layouts:
                report["unmapped"]["dorm_rooms_without_layout"] = missing_layouts

    if 58063 in snapshots:
        capacities = {2001: 5, 1001: 7}
        counts["dorm_notice_values"] = 0
        for row in snapshots[58063].get("content_list", []):
            info_id = row["id"]
            for index, param in enumerate(row.get("content_params", [])[:capacities.get(info_id, 0)], 1):
                if param == -1:
                    continue
                db.upsert("dorm_information", uid, {
                    "info_id": info_id, "param_idx": index, "param": param, "update_ts": now_ts,
                }, keys=("uid", "info_id", "param_idx"))
                counts["dorm_notice_values"] += 1
    counts.update(restore_dance(db, uid, snapshots, report, now_ts))
    return counts


def restore_dorm_layouts(db, uid, rooms, templates, report, now_ts):
    template_positions = {row["id"]: row.get("furniture_pos_list", []) for row in templates}
    if len(template_positions) != len(templates) or 0 in template_positions:
        raise ValueError("后宅详情含重复或无效的模板 ID")
    if len({row["id"] for row in rooms}) != len(rooms) or any(row["id"] == 0 for row in rooms):
        raise ValueError("后宅详情含重复或无效的房间 ID")

    for row in templates:
        db.upsert("backhome_dorm_template", uid, {
            "template_id": row["id"], "name": row["name"], "type": row["type"], "pos": row["pos"],
            "layout_json": json.dumps(template_positions[row["id"]], ensure_ascii=False), "update_ts": now_ts,
        }, keys=("uid", "template_id"))

    def placed_count(positions):
        return sum(len(group.get("furniture_pos", [])) for group in positions)

    captured_counts = {}
    for room in rooms:
        room_id, layout = room["id"], room["layout"]
        template_id = layout["temp_id"]
        positions = layout.get("furniture_pos_list", [])
        if template_id and not positions:
            if template_id not in template_positions:
                report["unmapped"].setdefault("dorm_missing_templates", {})[room_id] = template_id
            positions = template_positions.get(template_id, [])
        captured_counts[room_id] = placed_count(positions)
        db.upsert("backhome_dorm_layout", uid, {
            "dorm_id": room_id, "layout_json": json.dumps(layout, ensure_ascii=False), "update_ts": now_ts,
        }, keys=("uid", "dorm_id"))

    db.reconcile_all_dorm_layouts(uid)
    for row in db.query("SELECT dorm_id, layout_json FROM backhome_dorm_layout WHERE uid=?", (uid,)):
        room_id = row["dorm_id"]
        if room_id in captured_counts:
            placed = placed_count(json.loads(row["layout_json"]).get("furniture_pos_list", []))
            if placed < captured_counts[room_id]:
                report["unmapped"].setdefault("dorm_layout_furniture_trimmed", {})[room_id] = captured_counts[room_id] - placed
    return {"dorm_layouts": len(rooms), "dorm_templates": len(templates)}


def restore_canteen(db, uid, packet, report, now_ts):
    counts = dict(canteen_facilities=0, canteen_careers=0, canteen_dishes=0)
    for row in packet.get("canteen_furnitures", []):
        entity = row["uid"]
        if entity not in (1, 2, 3, 4, 10, 11, 12, 13, 14, 15, 16, 17):
            report["unmapped"].setdefault("canteen_facility_ids", []).append(entity)
            continue
        db.upsert("backhome_canteen_furniture", uid, {
            "entity_id": entity, "type_id": 941000 + entity, "level": row["level"], "update_ts": now_ts,
        }, keys=("uid", "entity_id"))
        counts["canteen_facilities"] += 1
    for row in packet.get("canteens", []):
        if row["id"] != 4:
            report["unmapped"].setdefault("canteen_ids", []).append(row["id"])
            continue
        # The concise frame contains cumulative earnings. Outstanding income is
        # available only in the detail response. Start new sales at local time.
        db.upsert("backhome_canteen_meta", uid, {
            "canteen_id": 4, "accruing_earnings": row.get("accruing_earnings", 0),
            "pending_earnings": 0, "update_ts": now_ts,
        }, keys=("uid", "canteen_id"))
        for career in row.get("careers", []):
            db.upsert("backhome_canteen_career", uid, {
                "ctype": career["type"], "hero_id": career["hero_id"], "update_ts": now_ts,
            }, keys=("uid", "ctype"))
            counts["canteen_careers"] += 1
        for dish in row.get("signature_dish", []):
            db.upsert("backhome_canteen_dish", uid, {
                "food_id": dish["food_id"], "sell_num": dish.get("sell_num", 0),
                "sold_num": dish.get("sold_num", 0), "sell_earnings": dish.get("sell_earnings", 0),
                "update_ts": now_ts,
            }, keys=("uid", "food_id"))
            counts["canteen_dishes"] += 1
        if row.get("entrust"):
            report["unmapped"]["canteen_entrust_reset"] = len(row["entrust"])
    return counts


def restore_dance(db, uid, snapshots, report, now_ts):
    counts = {}
    if 58169 in snapshots:
        overview = snapshots[58169]
        data = {"update_ts": now_ts,
                "camp_list": ",".join(map(str, overview.get("exercise_times_info", {}).get("camp_list", [])))}
        for side in ("attack", "defend"):
            lineup = overview.get(f"{side}_hero_id_list", [])
            if len(lineup) > 1:
                report["unmapped"][f"dance_{side}_lineup_remainder"] = lineup[1:]
            if lineup:
                data[f"{side}_hero_id"] = lineup[0]
        db.upsert("idol_trainee", uid, data)
        counts.update(dance_heroes=0, dance_positions=0)
        for row in overview.get("hero_list", []):
            attributes = row.get("attribute_list", [])
            if len(attributes) != 5 or any(value <= 0 for value in attributes):
                report["unmapped"].setdefault("dance_hero_attributes", []).append(row["hero_id"])
                continue
            db.upsert("idol_trainee_hero", uid, {
                "hero_id": row["hero_id"], "update_ts": now_ts,
                **{f"attr{index}": value for index, value in enumerate(attributes, 1)},
            }, keys=("uid", "hero_id"))
            counts["dance_heroes"] += 1
        for row in overview.get("hero_pos_list", []):
            db.upsert("idol_trainee_pos", uid, {
                "pos": row["pos"], "hero_id": row["hero_id"], "update_ts": now_ts,
            }, keys=("uid", "pos"))
            counts["dance_positions"] += 1
    if 58189 in snapshots:
        counts["dance_pve_stages"] = 0
        for chapter in snapshots[58189].get("chapter_list", []):
            for stage in chapter.get("stage_list", []):
                chapter_id, stage_id = chapter["chapter_id"], stage["stage_id"]
                if chapter_id != 1 or stage_id not in (101, 102, 103):
                    report["unmapped"].setdefault("dance_pve_stage_ids", []).append(stage_id)
                    continue
                db.upsert("idol_trainee_pve", uid, {
                    "chapter_id": chapter_id, "stage_id": stage_id, "score": stage.get("score", 0),
                    "is_clear": int(stage.get("is_clear", False)), "update_ts": now_ts,
                }, keys=("uid", "chapter_id", "stage_id"))
                counts["dance_pve_stages"] += 1
    if 58191 in snapshots:
        claimed = set(snapshots[58191].get("get_id_list", []))
        accepted = claimed & IDOL_TRAINEE_RANK_POINTS.keys()
        for rank in sorted(accepted):
            db.upsert("idol_trainee_rank_got", uid, {
                "rank_id": rank, "update_ts": now_ts,
            }, keys=("uid", "rank_id"))
        counts["dance_claimed_ranks"] = len(accepted)
        if claimed - accepted:
            report["unmapped"]["dance_rank_ids"] = sorted(claimed - accepted)
    if 58195 in snapshots:
        packet = snapshots[58195]
        counts["dance_sequences"] = 0
        for row in packet.get("sequence_list", []):
            sequence = row.get("base_sequence")
            if not sequence:
                continue
            db.upsert("dance_diy", uid, {
                "pos": row["pos"], "music_id": sequence.get("music_id", 0),
                "scene_id": sequence.get("scene_id", 0), "update_ts": now_ts,
                "action_list": ",".join(map(str, sequence.get("action_id_list", []))),
            }, keys=("uid", "pos"))
            counts["dance_sequences"] += 1
        if packet.get("shared_sequence_list"):
            report["unmapped"]["dance_shared_sequences"] = len(packet["shared_sequence_list"])
    if 58203 in snapshots:
        counts["dance_collection_types"] = 0
        for row in snapshots[58203].get("collection_list", []):
            if row["type"] not in (1, 2, 3):
                report["unmapped"].setdefault("dance_collection_type_ids", []).append(row["type"])
                continue
            db.upsert("idol_dance_collection", uid, {
                "collect_type": row["type"], "update_ts": now_ts,
                "viewed_id_list": ",".join(map(str, row.get("viewed_id_list", []))),
            }, keys=("uid", "collect_type"))
            counts["dance_collection_types"] += 1
    return counts
