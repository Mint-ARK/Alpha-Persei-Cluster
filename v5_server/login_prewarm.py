"""Startup prewarming for the login shop configuration payload."""

from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from hashlib import sha256
import json
from multiprocessing import get_context
import os
from pathlib import Path
from threading import Event, Lock, Thread
from typing import NamedTuple

from account_db import AccountDB
from login_prewarm_policy import plan_login_prewarm


class _ShopInputs(NamedTuple):
    template: list
    rows: list
    native_goods: tuple
    deprecated_shops: tuple


def _shop_inputs(db, version):
    from activity_content_service import catalog
    from res_version_manager import get_version_config
    from shop_service import ShopService
    from skin_draw_service import metadata

    template = ShopService._get_shop_cfg_base_template()
    return _ShopInputs(
        template,
        ShopService._read_shop_cfg_rows(db, template),
        tuple(sorted({int(gid) for gid in metadata()["ticket_goods"]}
                     | {int(gid) for gid in catalog(version)["goods"]})),
        tuple(sorted(set(get_version_config(version).get("deprecated_shops", ())))),
    )


def _fingerprint(inputs):
    # Preserve dictionary insertion order, which is visible in the protobuf payload.
    return sha256(json.dumps(inputs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).digest()


def _encode_shop(inputs):
    from codec import encode
    from shop_service import ShopService

    native_goods = set(inputs.native_goods)
    deprecated_shops = set(inputs.deprecated_shops)
    shops = []
    for shop in ShopService._build_shop_cfg(inputs.template, inputs.rows):
        if int(shop["shop_id"]) in deprecated_shops:
            continue
        goods = [item for item in shop["goods_list"] if int(item["goods_id"]) not in native_goods]
        if goods:
            shops.append(dict(shop, goods_list=goods))
    return encode("sc_20007", {"shop_item_cfg_list": shops})


def _lower_worker_priority():
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32")
            get_process = kernel.GetCurrentProcess
            get_process.argtypes = []
            get_process.restype = wintypes.HANDLE
            set_priority = kernel.SetPriorityClass
            set_priority.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            set_priority.restype = wintypes.BOOL
            below_normal_priority_class = 0x00004000
            set_priority(get_process(), below_normal_priority_class)
        elif hasattr(os, "nice"):
            os.nice(5)
    except OSError:
        pass


class LoginPrewarm:
    """Own the startup job and retain only completed payloads and input fingerprints."""

    def __init__(self):
        self._payloads = {}
        self._lock = Lock()
        self._stop = Event()
        self._thread = None

    def start(self, default_path, registered_paths, version, log):
        self._thread = Thread(
            target=self._run, args=(default_path, registered_paths, str(version), log),
            name="login-prewarm", daemon=True,
        )
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join()
        with self._lock:
            self._payloads.clear()

    def shop_payload(self, db, version):
        path = getattr(db, "path", None)
        if not path or path == ":memory:":
            return None
        key = (os.path.normcase(os.path.abspath(path)), str(version))
        with self._lock:
            entry = self._payloads.get(key)
        if entry is None:
            return None
        try:
            if _fingerprint(_shop_inputs(db, version)) == entry[0]:
                return entry[1]
        except Exception:
            # A cache validation failure leaves the normal generator in charge.
            return None
        with self._lock:
            if self._payloads.get(key) is entry:
                self._payloads.pop(key, None)
        return None

    def _run(self, default_path, registered_paths, version, log):
        def prepare(path):
            db = AccountDB.open_existing(path, readonly=True)
            try:
                return _shop_inputs(db, version)
            finally:
                db.close()

        try:
            if self._stop.is_set() or not Path(default_path).is_file():
                return
            paths = dict.fromkeys(
                os.path.normcase(os.path.abspath(path))
                for path in (default_path, *registered_paths())
                if Path(path).is_file()
            )
            plan = plan_login_prewarm(len(paths))
            if self._stop.is_set() or not plan.worker_count:
                return
            log(f"[login-prewarm] sc_20007 Build {version}，{plan.target_count} 档，"
                f"{plan.worker_count} 个后台进程", "INFO")
            targets = iter(list(paths)[:plan.target_count])
            pending = {}
            exhausted = False
            with ProcessPoolExecutor(
                max_workers=plan.worker_count, mp_context=get_context("spawn"),
                initializer=_lower_worker_priority,
            ) as pool:
                while not self._stop.is_set():
                    for _ in range(plan.worker_count - len(pending)):
                        if exhausted or self._stop.is_set():
                            break
                        path = next(targets, None)
                        if path is None:
                            exhausted = True
                            break
                        try:
                            inputs = prepare(path)
                        except Exception as error:
                            log(f"[login-prewarm] {Path(path).name} 读取失败: {error}", "WARN")
                            continue
                        if not self._stop.is_set():
                            pending[pool.submit(_encode_shop, inputs)] = (path, _fingerprint(inputs))
                    if not pending:
                        if exhausted:
                            break
                        continue
                    for future in wait(pending, return_when=FIRST_COMPLETED).done:
                        path, signature = pending.pop(future)
                        try:
                            payload = future.result()
                        except Exception as error:
                            log(f"[login-prewarm] {Path(path).name} 编码失败: {error}", "WARN")
                            continue
                        if payload and not self._stop.is_set():
                            with self._lock:
                                self._payloads[(path, version)] = (signature, payload)
                for future in pending:
                    future.cancel()
            log(f"[login-prewarm] sc_20007 已就绪 {len(self._payloads)}/{plan.target_count} 档", "INFO")
        except Exception as error:
            log(f"[login-prewarm] 启动预热失败，后续按需组帧: {error}", "WARN")
