"""Restore account-owned battle teams and the chips needed by their loadouts."""

from collections import Counter
import json
from types import SimpleNamespace

from chip_service import CHIP_UNLOCK_CFG, ChipService
from cooperation_skill_server import CooperationSkillServer
from team_server import TeamServer


CHIP_LISTS = (
    ("unlock_kernel_chip", "kernel", 1),
    ("unlock_secondary_chip", "secondary", 2),
    ("unlock_hero_chip", "hero", 3),
    ("unlock_reviser_chip", "reviser", 4),
)


def restore_team_chips(db, uid, packet, catalog, owned_heroes, gaps):
    service = ChipService(db)
    unlocked = {}
    for field, category, chip_type in CHIP_LISTS:
        for chip_id in dict.fromkeys(packet.get(field, [])):
            config = catalog.get(chip_id)
            if not config or config["type_id"] != chip_type:
                gaps.setdefault("unknown_chips", {}).setdefault(field, []).append(chip_id)
                continue
            service._store_unlocked_chip(db, uid, chip_id, config, category)
            unlocked[chip_id] = config

    states = packet.get("hero_chip_state", [])
    occurrences = Counter(row["hero_id"] for row in states)
    equipped = 0
    for row in states:
        hero_id = row["hero_id"]
        slots = row.get("secondary", [])
        if hero_id not in owned_heroes or len(slots) > 4 or occurrences[hero_id] != 1:
            gaps.setdefault("invalid_character_chip_rows", []).append(hero_id)
            continue
        state = {}
        for slot, chip_id in enumerate(slots, 1):
            config = unlocked.get(chip_id, {})
            if chip_id and (config.get("type_id"), config.get("spec_char"), config.get("role_type_id")) != (3, hero_id, slot):
                gaps.setdefault("invalid_character_chip_slots", []).append([hero_id, slot, chip_id])
                continue
            state[str(slot)] = chip_id
        if state:
            db.upsert("hero", uid, dict(id=hero_id, chip_state=json.dumps(state)), keys=("uid", "id"))
            equipped += 1
    if packet.get("proposals"):
        gaps["chip_proposals"] = len(packet["proposals"])
    return unlocked, equipped


def validated_loadout(team, roster, combo_roles, unlocked):
    rejected = {}
    combo = team.get("cooperate_unique_skill_id", 0)
    if combo and (not combo_roles.get(combo) or not roster.issuperset(combo_roles[combo])):
        rejected["cooperate_unique_skill_id"] = combo
        combo = 0
    config = team.get("mimir_info", {})
    mimir = config.get("mimir_id", 0)
    if mimir and unlocked.get(mimir, {}).get("type_id") != 1:
        rejected["mimir_id"] = mimir
        mimir = 0
    base = config.get("hero_id", 0)
    if base and unlocked.get(base, {}).get("role_type_id") != 5:
        rejected["hero_id"] = base
        base = 0
    chips = []
    for chip_id in config.get("chip_list", []):
        chip = unlocked.get(chip_id, {})
        if chip.get("type_id") == 2 or (chip.get("type_id") == 3 and chip.get("spec_char") in roster):
            chips.append(chip_id)
        elif chip_id:
            rejected.setdefault("chip_list", []).append(chip_id)
    hero_chips = []
    for chip_id in config.get("hero_chip_list", []):
        chip = unlocked.get(chip_id, {})
        if base and chip.get("role_type_id") == 6 and chip.get("base_id") == base:
            hero_chips.append(chip_id)
        elif chip_id:
            rejected.setdefault("hero_chip_list", []).append(chip_id)
    return dict(cooperate_skill=combo, mimir_id=mimir, hero_chip_id=base,
                mimir_chips=",".join(map(str, chips)), hero_chips=",".join(map(str, hero_chips))), rejected


def restore_captured_teams(db, uid, snapshots, report):
    gaps = report["unmapped"]["teams"] = {}
    owned_heroes = {row["id"] for row in db.query("SELECT id FROM hero WHERE uid=? AND unlock=1", (uid,))}
    chip_catalog = {int(key): config for key, config in CHIP_UNLOCK_CFG.get("chips", {}).items()}
    unlocked, chip_states = restore_team_chips(db, uid, snapshots.get(50001, {}), chip_catalog, owned_heroes, gaps)
    team_packet = snapshots.get(63005, {})
    for field in ("chess_teams_info_list", "solo_challenge_teams_info_list", "formation_teams_info_list"):
        if team_packet.get(field):
            gaps[field] = len(team_packet[field])
    by_key = {}
    conflicts = set()
    for group in team_packet.get("teams_info_list", []):
        for stage in group.get("cont_teams", []):
            for team in stage.get("teams", []):
                key = (group["team_type"], stage["cont_id"], team["team_index"])
                if key in by_key and by_key[key] != team:
                    conflicts.add(key)
                by_key[key] = team
    if conflicts:
        gaps["conflicting_teams"] = sorted(conflicts)

    team_server = TeamServer()
    context = SimpleNamespace(db=db)
    combo_roles = CooperationSkillServer()._load_combo_roles()
    restored = 0
    for key, team in sorted(by_key.items()):
        if key in conflicts:
            continue
        stage_type, activity_id, index = key
        slots = list(team.get("hero_list", []))
        while slots and not slots[-1].get("hero_id") and not slots[-1].get("owner_id"):
            slots.pop()
        if any(slot.get("hero_type", 1) != 1 or slot.get("owner_id") for slot in slots):
            gaps.setdefault("teams_with_nonlocal_slots", []).append(key)
            continue
        hero_ids = [slot.get("hero_id", 0) for slot in slots]
        if (not all(0 <= part < 0xffffffff for part in key) or not 1 <= len(hero_ids) <= 3
                or len(hero_ids) != len(set(hero_ids)) or not owned_heroes.issuperset(hero_ids)):
            gaps.setdefault("invalid_teams", []).append(key)
            continue
        loadout, rejected = validated_loadout(team, set(hero_ids), combo_roles, unlocked)
        if rejected:
            gaps.setdefault("unverified_team_loadouts", []).append(dict(team=list(key), fields=rejected))
        # sc_63005 already carries the native reserve keys, including valid cont_id=0.
        team_server.record_stage_team(context, uid, stage_type, 0, heroes=hero_ids,
                                      activity_key=activity_id, team_index=index, **loadout)
        restored += 1
    return dict(battle_teams=restored, unlocked_chips=len(unlocked), hero_chip_layouts=chip_states)
