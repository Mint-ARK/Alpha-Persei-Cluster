"""Native function-call envelopes for the model transports."""

import json

from ai_game_tools import TOOLS


class ToolsUnavailable(RuntimeError):
    """The configured endpoint cannot accept the tool protocol."""

    def __init__(self, *, missing_reasoning=False, http_status=None):
        super().__init__("当前模型端点拒绝原生工具请求")
        self.missing_reasoning = missing_reasoning
        self.http_status = http_status


def add_request_fields(payload, protocol, session):
    if not session:
        return
    frames = session["frames"]
    allow = session["allow_calls"]
    if protocol == "anthropic":
        payload["messages"].extend(frames)
        payload["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in TOOLS]
        payload["tool_choice"] = {"type": "auto" if allow else "none"}
    elif protocol == "gemini_native":
        payload["contents"].extend(frames)
        payload["tools"] = [{"functionDeclarations": [
            {"name": t["name"], "description": t["description"], "parametersJsonSchema": t["parameters"]} for t in TOOLS
        ]}]
        payload["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO" if allow else "NONE"}}
    else:
        payload["messages"].extend(frames)
        payload["tools"] = [{"type": "function", "function": t} for t in TOOLS]
        payload["tool_choice"] = "auto" if allow else "none"


def capture(result, protocol, message):
    if result is None:
        return
    for key in ("tool_calls", "tool_frame", "protocol"):
        result.pop(key, None)
    if protocol == "anthropic":
        blocks = message if isinstance(message, list) else []
        calls = [(b.get("id"), b.get("name"), b.get("input"))
                 for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
        frame = {"role": "assistant", "content": blocks}
    elif protocol == "gemini_native":
        if not isinstance(message, dict):
            return
        calls = [(b.get("id"), b.get("name"), b.get("args", {})) for part in message.get("parts", ())
                 if isinstance(part, dict) and isinstance(b := part.get("functionCall"), dict)]
        frame = {**message, "role": "model"}
    else:
        if not isinstance(message, dict):
            return
        native = message.get("tool_calls") or []
        calls = [(b.get("id"), f.get("name"), f.get("arguments"))
                 for b in native if isinstance(b, dict) and b.get("type") == "function"
                 and isinstance(f := b.get("function"), dict)]
        if len(calls) != len(native):
            raise ValueError("模型返回了无法识别的原生工具调用")
        frame = {"role": "assistant", "content": message.get("content"), "tool_calls": native}
        if isinstance(message.get("reasoning_content"), str):
            frame["reasoning_content"] = message["reasoning_content"]
    if calls:
        if any(not isinstance(name, str) or not name or (protocol != "gemini_native" and not call_id)
               or (call_id is not None and not isinstance(call_id, str)) for call_id, name, _ in calls):
            raise ValueError("模型返回的工具名称或调用 ID 无效")
        explicit_ids = [call_id for call_id, _, _ in calls if call_id]
        if len(explicit_ids) != len(set(explicit_ids)):
            raise ValueError("模型返回了重复的工具调用 ID")
        result.update(tool_calls=calls, tool_frame=frame, protocol=protocol)


def arguments(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw) if len(raw) <= 16_000 else None
        except (ValueError, RecursionError):
            return None
    return raw


def append_results(session, result, values):
    frames = session["frames"]
    frames.append(result["tool_frame"])
    calls = result["tool_calls"]
    protocol = result["protocol"]
    if protocol == "anthropic":
        frames.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": json.dumps(value, ensure_ascii=False),
             "is_error": not value["ok"]}
            for (call_id, _, _), value in zip(calls, values)
        ]})
    elif protocol == "gemini_native":
        frames.append({"role": "user", "parts": [
            {"functionResponse": {"name": name, "response": value, **({"id": call_id} if call_id else {})}}
            for (call_id, name, _), value in zip(calls, values)
        ]})
    else:
        frames.extend({"role": "tool", "tool_call_id": call_id, "content": json.dumps(value, ensure_ascii=False)}
                      for (call_id, _, _), value in zip(calls, values))
