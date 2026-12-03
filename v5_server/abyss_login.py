"""Project the permanent Abyss login snapshot from its save tables."""


def snapshot(db, uid):
    rows = db.query("SELECT * FROM abyss WHERE uid=? ORDER BY update_ts DESC, activity_id DESC", (uid,))
    if rows:
        cycle = rows[0]
    else:
        from new_player_service import config
        initial = config()["abyss_initial"]
        cycle = dict(activity_id=initial["activity_id"], history_max_layer=initial["layer"],
                     last_version_max_unlock_layer=initial["layer"])

    layers = {}
    rewards = []
    # Older saves do not attach an activity ID to layer or reward rows.
    # With multiple periods present their association cannot be recovered.
    if len(rows) == 1:
        for row in db.query(
                "SELECT layer_id,stage_id,is_completed FROM abyss_layer_stage "
                "WHERE uid=? ORDER BY layer_id,stage_id", (uid,)):
            layers.setdefault(row["layer_id"], []).append(
                dict(stage_id=row["stage_id"], is_completed=bool(row["is_completed"])))
        rewards = [row["reward_id"] for row in db.query(
            "SELECT reward_id FROM abyss_reward WHERE uid=? ORDER BY reward_id", (uid,))]

    return dict(
        activity_id=cycle["activity_id"],
        is_back=bool(cycle.get("is_back")),
        history_max_layer=int(cycle.get("history_max_layer") or 0),
        layer_reset_time=int(cycle.get("layer_reset_time") or 0),
        stage_reset_time=int(cycle.get("stage_reset_time") or 0),
        last_version_max_unlock_layer=int(cycle.get("last_version_max_unlock_layer") or 0),
        refresh_timestamp=int(cycle.get("refresh_timestamp") or 0),
        got_layer_reward_list=rewards,
        layer_info_list=[dict(layer_id=layer, stage_info_list=stages) for layer, stages in layers.items()],
    )
