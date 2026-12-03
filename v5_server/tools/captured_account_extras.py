"""Restore settings and durable rewards from optional login snapshots."""

import json
from pathlib import Path

from login_account_snapshots import DRAW_STATS, SKULD_TRAVEL_KEY, normalize_skuld_travel
from minigame_point_service import CATALOG, rewards_for
from minigame_service import MiniGameService
from profile_rules import valid_birthday
from quanzhou_collection import CHILD_ACTIVITY, SEA_SKILLS, SEA_STAGES, save as save_voyage
from rogueteam_service import RogueTeamConfig, RogueTeamConst
from sphero_leisure_service import PUZZLES


ACCOUNT_EXTRA_SNAPSHOTS = {
    12029, 12033, 12039, 12089, 13057, 24017, 24019, 24051, 83021, 86035, 86037, 88305, 88309, 89601,
}


def restore_account_extras(db, uid, snapshots, report, now_ts):
    counts = {}
    settings = {}
    if 12029 in snapshots and snapshots[12029].get("id", 0) > 0:
        settings["bgm_id"] = snapshots[12029]["id"]
    if 12033 in snapshots:
        birthday = snapshots[12033]
        month, day = birthday.get("month", 0), birthday.get("day", 0)
        if valid_birthday(month, day):
            settings.update(birth_month=month, birth_day=day)
        elif month or day:
            report["unmapped"]["invalid_player_birthday"] = True
    if 12089 in snapshots:
        settings.update({key: snapshots[12089].get(key, 0) for key in DRAW_STATS})
    if settings:
        db.upsert("game_user", uid, settings)
        counts["account_setting_fields"] = len(settings)
    if 12039 in snapshots:
        ids = {item for item in snapshots[12039].get("unlocked_emoji_list", []) if 0 < item < 90000}
        for emoji_id in sorted(ids):
            db.upsert("chat_sticker", uid, {"emoji_id": emoji_id}, keys=("uid", "emoji_id"))
        counts["chat_emojis"] = len(ids)
    if 13057 in snapshots:
        types = set(snapshots[13057].get("type_list", []))
        accepted = types & {1, 2}
        for kind in sorted(accepted):
            db.upsert("ops_common", uid, {"kind": "auto_decompose", "item_id": str(kind),
                      "value_json": '{"sign": 1}'}, keys=("uid", "kind", "item_id"))
        counts["equip_auto_decompose_types"] = len(accepted)
        if types - accepted:
            report["unmapped"]["equip_auto_decompose_types"] = sorted(types - accepted)
    if 24017 in snapshots:
        path = Path(__file__).resolve().parents[1] / "chapter_star_rewards.json"
        chapters = {int(chapter_id) for chapter_id in json.loads(path.read_text(encoding="utf-8"))}
        claims = {(row["id"], reward["reward_order"]) for row in snapshots[24017].get("gain_list", [])
                  for reward in row.get("reward_list", []) if reward.get("is_received") == 1}
        accepted = {(chapter, order) for chapter, order in claims if chapter in chapters and 1 <= order <= 3}
        for chapter, order in sorted(accepted):
            db.upsert("chapter_star_reward", uid, {
                "chapter_id": chapter, "reward_order": order, "receive_time": now_ts,
            }, keys=("uid", "chapter_id", "reward_order"))
        counts["chapter_star_rewards_claimed"] = len(accepted)
        if claims - accepted:
            report["unmapped"]["chapter_star_reward_ids"] = sorted(claims - accepted)
    counts.update(restore_resident_activity(db, uid, snapshots, report, now_ts))
    return counts


def restore_resident_activity(db, uid, snapshots, report, now_ts):
    counts = {}
    if 24019 in snapshots:
        packet = snapshots[24019]
        if packet.get("_errors"):
            report["unmapped"]["invalid_skuld_travel_snapshot"] = True
        else:
            travel = normalize_skuld_travel(packet)
            if travel["travel_state"] or travel["plot_id"]:
                # The local client can display history, but cannot resume an official trip.
                report["unmapped"]["skuld_travel_active_run"] = {
                    key: travel[key] for key in ("travel_state", "plot_id")
                }
                travel.update(travel_state=0, plot_id=0)
            kind, item_id = SKULD_TRAVEL_KEY
            db.upsert("ops_common", uid, {
                "kind": kind, "item_id": item_id, "value_json": json.dumps(travel),
            }, keys=("uid", "kind", "item_id"))
            counts.update(skuld_travel_plots=len(travel["plot_list"]),
                          skuld_travel_endings=len(travel["complete_ending"]),
                          skuld_travel_tasks=len(travel["complete_task"]))
    if 24051 in snapshots:
        counts.update(restore_skuld_system(db, uid, snapshots[24051], report, now_ts))
    if 83021 in snapshots:
        recorded = set(snapshots[83021].get("stage_completed_list", []))
        cleared = sorted(recorded & PUZZLES.keys())
        db.upsert("sp_hero_puzzle_progress", uid, {
            "activity_id": 242871, "cleared_stage_list": json.dumps(cleared), "update_ts": now_ts,
        }, keys=("uid", "activity_id"))
        counts["sphero_puzzles_cleared"] = len(cleared)
        if recorded - PUZZLES.keys():
            report["unmapped"]["sphero_puzzle_ids"] = sorted(recorded - PUZZLES.keys())
    if 86035 in snapshots:
        packet = snapshots[86035].get("data", {})
        stages = set(packet.get("stage_id_list", []))
        skills = set(packet.get("affix", []))
        completed = sorted(stages & SEA_STAGES.keys())
        unlocked = sorted(skills & SEA_SKILLS.keys())
        save_voyage(db, uid, dict(version=1, completed=completed, skills=unlocked, imported_skills=unlocked))
        counts.update(quanzhou_voyages=len(completed), quanzhou_crew_skills=len(unlocked))
        if stages - SEA_STAGES.keys() or skills - SEA_SKILLS.keys():
            report["unmapped"].update(quanzhou_voyage_ids=sorted(stages - SEA_STAGES.keys()),
                                      quanzhou_crew_skill_ids=sorted(skills - SEA_SKILLS.keys()))
    if 86037 in snapshots:
        packet = snapshots[86037]
        claims = set(packet.get("reward_list", []))
        accepted = {i for i in claims if packet.get("activity_id") == CHILD_ACTIVITY
                    and CATALOG.get(str(i), {}).get("activity_id") == CHILD_ACTIVITY}
        for reward_id in sorted(accepted):
            db.upsert("activity_point_reward", uid, {
                "activity_id": CHILD_ACTIVITY, "reward_id": reward_id, "update_ts": now_ts,
            }, keys=("uid", "activity_id", "reward_id"))
        counts["quanzhou_booklet_rewards_claimed"] = len(accepted)
        if claims - accepted:
            report["unmapped"]["quanzhou_booklet_reward_ids"] = sorted(claims - accepted)
    if snapshots.keys() & {88305, 88309}:
        counts.update(restore_rogue_team(db, uid, snapshots, report, now_ts))
    if 89601 in snapshots:
        packet = snapshots[89601]
        story, challenge = packet.get("story", {}), packet.get("challenge", {})
        record = {key: story.get(key, []) for key in (
            "finish_thread_list", "like_thread_list", "view_thread_list", "post_thread_list")}
        record.update({key: packet.get(key, []) for key in (
            "gather_card_list", "gather_enhance_list", "gather_weal_woe_list")})
        record["challenge_status_list"] = challenge.get("status_list", [])
        MiniGameService.get_instance(db=db).save_rogue_card(db, uid, record)
        counts.update(rogue_card_threads_completed=len(record["finish_thread_list"]),
                      rogue_card_cards_collected=len(record["gather_card_list"]),
                      rogue_card_decks_completed=len(record["challenge_status_list"]))
        if story.get("thread_state") or challenge.get("state"):
            report["unmapped"]["rogue_card_active_run"] = True
    return counts


def restore_skuld_system(db, uid, packet, report, now_ts):
    from inventory_service import InventoryService
    from skuld_service import ACTIVITY, CFG, NODES, save

    if packet.get("_errors") or packet.get("activity_id") != ACTIVITY:
        report["unmapped"]["invalid_skuld_system_snapshot"] = True
        return {}

    marks = set(packet.get("client_opt", []))
    claims = set(packet.get("reward_list", []))
    accepted_marks = marks & set(CFG["marks"])
    accepted_claims = claims & rewards_for(ACTIVITY).keys()
    missions = {}
    rejected_missions = 0
    for mission in packet.get("mission_list", []):
        if not isinstance(mission, dict):
            rejected_missions += 1
            continue
        node, times = mission.get("id"), mission.get("times")
        if type(node) is int and node in NODES and type(times) is int and 0 < times <= 0xffffffff:
            missions[node] = max(missions.get(node, 0), times)
        else:
            rejected_missions += 1

    point = InventoryService.get_item_balance(db, uid, 76)[1]
    if "point" in packet and packet["point"] != point:
        report["unmapped"]["skuld_point_mismatch"] = {"snapshot": packet["point"], "inventory": point}
    if marks - accepted_marks or claims - accepted_claims or rejected_missions:
        report["unmapped"]["skuld_system"] = {
            "mark_ids": sorted(marks - accepted_marks), "reward_ids": sorted(claims - accepted_claims),
            "invalid_missions": rejected_missions,
        }
    save(db, uid, dict(client_opt_list=sorted(accepted_marks), point=point,
                      mission_list=[dict(id=node, times=times) for node, times in sorted(missions.items())],
                      reward_list=sorted(accepted_claims)))
    for reward_id in sorted(accepted_claims):
        db.upsert("activity_point_reward", uid, {
            "activity_id": ACTIVITY, "reward_id": reward_id, "update_ts": now_ts,
        }, keys=("uid", "activity_id", "reward_id"))
    return dict(skuld_marks=len(accepted_marks), skuld_missions=len(missions),
                skuld_rewards_claimed=len(accepted_claims))


def restore_rogue_team(db, uid, snapshots, report, now_ts):
    template_id = RogueTeamConst.TEMPLATE_ID
    columns = {"template_id": template_id, "update_ts": now_ts}
    counts = {}
    for cmd in (88305, 88309):
        packet = snapshots.get(cmd)
        if packet is not None and packet.get("template_id") != template_id:
            report["unmapped"].setdefault("rogue_team_template_ids", {})[cmd] = packet.get("template_id")
            continue
        if cmd == 88305 and packet is not None:
            counts.update(restore_rogue_team_collection(db, uid, packet, report, now_ts, columns))
        if cmd == 88309 and packet is not None:
            claims = set(packet.get("reward_list", []))
            accepted = {reward for reward in claims if CATALOG.get(str(reward), {}).get("activity_id") == 1101}
            columns.update(point=packet.get("point", 0), rewarded_list_json=json.dumps(sorted(accepted)))
            counts["rogue_team_rewards_claimed"] = len(accepted)
            if claims - accepted:
                report["unmapped"]["rogue_team_reward_ids"] = sorted(claims - accepted)
    if counts:
        db.upsert("rogueteam_user", uid, columns, keys=("uid", "template_id"))
    return counts


def restore_rogue_team_collection(db, uid, packet, report, now_ts, columns):
    template_id = columns["template_id"]
    config = RogueTeamConfig.get()
    difficulty_ids = {row["id"] for row in config.cfg["difficulties"]}
    endings = {int(key) for key in config.cfg["endings"]}
    difficulties = [row for row in packet.get("his_difficult", []) if row["key"] in difficulty_ids]
    ending_history = [row for row in packet.get("his_avg", []) if row["key"] in endings]
    db.upsert("rogueteam_history", uid, {
        "template_id": template_id, "diff_clear_json": json.dumps(difficulties),
        "ending_pass_json": json.dumps(ending_history), "update_ts": now_ts,
    }, keys=("uid", "template_id"))
    highest_clear = max((row["key"] for row in difficulties if row["value"] > 0), default=0)
    # The local settlement unlocks the next difficulty after a successful run.
    columns.update(max_difficult=min(highest_clear + 1, max(difficulty_ids)), last_score_id=packet.get("last_id", 0))
    nodes = set(packet.get("tree_list", []))
    accepted_nodes = {node for node in nodes if config.get_skill_node(node)}
    for node in sorted(accepted_nodes):
        db.upsert("rogueteam_tree", uid, {
            "template_id": template_id, "node_id": node, "unlock_ts": now_ts,
        }, keys=("uid", "template_id", "node_id"))
    if nodes - accepted_nodes:
        report["unmapped"]["rogue_team_tree_ids"] = sorted(nodes - accepted_nodes)
    # Wire collection categories differ from the types in RogueTeamItemCfg.
    item_types = {1: 4, 3: 3, 4: 2}
    viewed = set(packet.get("view_collection", []))
    collected = set()
    unknown = set()
    for group in packet.get("collection_list", []):
        kind = group["type"]
        for item in group.get("item_list", []):
            if (kind in item_types and config.items.get(str(item), {}).get("type") == item_types[kind]
                    or kind == 2 and str(item) in config.cfg["events"]
                    or kind == 5 and item in endings):
                db.upsert("rogueteam_illustrated", uid, {
                    "template_id": template_id, "item_id": item, "item_type": kind,
                    "is_viewed": int(item in viewed), "unlock_ts": now_ts,
                }, keys=("uid", "template_id", "item_id"))
                collected.add(item)
            else:
                unknown.add(item)
    if unknown or viewed - collected:
        report["unmapped"].update(rogue_team_collection_ids=sorted(unknown),
                                  rogue_team_view_only_ids=sorted(viewed - collected))
    return dict(rogue_team_collection_entries=len(collected), rogue_team_tree_nodes=len(accepted_nodes))
