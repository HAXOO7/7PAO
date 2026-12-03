#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""协议客户端：设备指纹、请求头签名、收发与解密。移植自 pace-forge src/api/client.rs。

一次请求的完整形态：
  设备头 + timeStamp + nonce + uid + token
    → tokenSign  = MD5(排序拼接 + 盐)
    → headerSign = seal(上述全部头组成的 JSON)   ← 注意：是把 header 自身加密成信封
    → body       = seal(业务 JSON)

设备指纹按账号隔离并持久化（同账号永远同一 device_id，避免被判新设备撞 10121）。
硬件头默认发空串（7.4.21 的 getHeaderMap 把这五项硬编码成 ""）。
"""

import base64
import hashlib
import json
import os
import time
import uuid as _uuid

import requests

from .const import CODE_OK, HOSTS, REQ_RSA_PKCS1_B64
from .envelope import SessionKeys, seal, open_response
from .sign import token_sign

# 真机装的就是 7.4.20/code 411（2026-11 实机取）；发旧版本号等于自报老客户端。
DEFAULT_APP_VERSION = "7.4.21"

# 设备标识文件（与数据目录同级、带账号 scope 摘要）
_DEVICE_ID_FILE = ".codex007-device-id"


def uuid_v4() -> str:
    return str(_uuid.uuid4())


def _to_uuid_v4_upper(device_id: str) -> str:
    """把持久化的 32 位（或 36 位）裸 device_id 规范化成 Neko 的
    uuid v4 大写带横线（36 字符）。已有 36 位直接大写；32 位裸 hex 补横线。"""
    s = (device_id or "").strip().upper()
    s = s.replace("-", "")
    if len(s) == 32:
        s = "%s-%s-%s-%s-%s" % (s[0:8], s[8:12], s[12:16], s[16:20], s[20:32])
    return s


def short_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]


def _luhn_check_digit(body_digits: list) -> int:
    total = 0
    for i, d in enumerate(reversed(body_digits)):
        v = d
        if i % 2 == 0:
            v *= 2
            if v > 9:
                v -= 9
        total += v
    return ((10 - total % 10) % 10)


def _sha256_hex(seed: str, salt: str) -> str:
    h = hashlib.sha256()
    h.update(seed.encode("utf-8"))
    h.update(salt.encode("utf-8"))
    return h.hexdigest()


def _derive_mac(seed: str, salt: str) -> str:
    x = _sha256_hex(seed, salt)
    b = [x[i*2:i*2+2] for i in range(6)]
    first = int(b[0], 16) | 0x02  # 本地管理位
    b[0] = format(first, "02x")
    return ":".join(b)


class DeviceProfile:
    """设备指纹。首次运行随机生成 device_id 后持久化，否则易被判异常设备。"""

    def __init__(self, base_dir: str = None, scope: str = "",
                 app_version: str = DEFAULT_APP_VERSION, hw_headers: str = "empty",
                 preset: str = None, custom: object = None):
        # 外壳：默认预设 / 指定预设 / 自定义 DevicePreset。
        # 核心是 device_id 持久化（按账号 scope）；这里只是机型外壳，安全稳定。
        from . import device_profiles as dp
        profile = (custom or dp.get_preset(preset or dp.DEFAULT_PRESET))
        self.platform = profile.platform
        self.app_version = app_version or profile.app_version
        self.physic_pixel = profile.physic_pixel
        self.logic_pixel = profile.logic_pixel
        self.install_days = profile.install_days
        self.is_root = "0"
        self.os_type = "0" if profile.platform == "android" else "1"
        self.device_name = profile.device_name
        self.os_version = profile.os_version
        self.user_agent = profile.user_agent
        self.cpu_model = profile.cpu_model
        self.android_id = ""
        self.bl_mac = ""
        self.wifi_mac = ""
        self.imei = ""
        self.custom_device_id = ""
        # 识别真机 / 选中历史设备时，显式覆盖 DeviceId 用的 device_id（默认空=用持久化）。
        # 与 custom_device_id（派生字段，勿混用）区分。
        self.device_id_override = ""
        # device_id 上传形态（关联性，有后手）：原样保留 / 转小写32 / 转Neko大写带横线36。
        # 默认「原样」——直接保留你粘入/识别到的格式，不做硬归一；
        # 但带一道安全兜底：空/非 hex 值回退本机持久化 device_id，绝不发畸形。
        self.device_id_form = "raw"
        self.app_install_time = 0
        self.app_update_time = 0
        self.cpu_model = "arm64-v8a"
        self.hw_headers = hw_headers
        base = base_dir or os.path.join(os.path.expanduser("~"), ".codex007")
        os.makedirs(base, exist_ok=True)
        self._base_dir = base
        self.scope = scope
        self.device_id = self._persistent_device_id(base, scope)
        self._fill_derived_identity()
        self.device_id_path = os.path.join(
            base, _DEVICE_ID_FILE if not scope else "%s-%s" % (_DEVICE_ID_FILE, short_hash(scope)))

    def _persistent_device_id(self, base: str, scope: str) -> str:
        name = _DEVICE_ID_FILE if not scope else "%s-%s" % (_DEVICE_ID_FILE, short_hash(scope))
        path = os.path.join(base, name)
        if os.path.exists(path):
            t = open(path).read().strip()
            # 兼容旧 32 位裸 hex 与 Neko UUID v4 大写（带横线）两种既有格式
            if len(t) in (32, 36) and t.upper().replace("-", "").isalnum() and all(
                c in "0123456789ABCDEF- " for c in t.upper()):
                return t
        # 对齐 Neko：uuid::new_v4().to_string().to_uppercase() → 36 位大写带横线
        import uuid as _uuid
        did = _uuid.uuid4().hex.upper()  # 32 位大写裸 hex（保持持久化文件 32 位不变）
        try:
            with open(path, "w") as f:
                f.write(did)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        except OSError:
            print("[client] 设备标识写盘失败 %s" % path)
        return did

    def _fill_derived_identity(self):
        """由 device_id 派生其余设备标识：全部确定性，同一账号每次跑完全一致。"""
        seed = self.device_id

        def h(salt):
            return _sha256_hex(seed, salt)

        self.android_id = h("android_id")[:16]
        self.custom_device_id = h("custom")[:32]
        self.wifi_mac = _derive_mac(seed, "wifi")
        self.bl_mac = _derive_mac(seed, "bt")
        # IMEI：15 位 = "86" + 12 位数字 + Luhn 校验位
        digits = [d for d in h("imei") if d.isdigit()][:12]
        while len(digits) < 12:
            digits.append(0)
        body = [8, 6] + [int(d) for d in digits]
        check = _luhn_check_digit(body)
        self.imei = "".join(str(d) for d in body) + str(check)
        # 安装时间按平台惯例（iOS 3 天 / Android 90 天），逐请求不漂移。
        # 加确定性小偏移（按 device_id），同账号恒定、跨账号不同。
        off = int(h("inst")[:8], 16)
        import time as _time
        now_ms = int(_time.time() * 1000)
        install_days = getattr(self, "install_days", 90)
        self.app_install_time = now_ms - install_days * 86_400_000 - (off % 3_600_000)
        self.app_update_time = self.app_install_time + off % (7 * 86_400_000)

    def hw(self, value: str) -> str:
        """硬件头开关：默认空串（7.4.21 硬编码），设 'derived' 才发派生假值。"""
        return "" if self.hw_headers == "empty" else value


class Credentials:
    def __init__(self, uid=None, token=None, unid=None):
        self.uid = uid
        self.token = token
        self.unid = unid


class Client:
    """协议客户端。默认不强制验签（部分接口返回明文无 s 字段）。"""

    def __init__(self, device: DeviceProfile, egress_proxy: str = None,
                 require_signature: bool = False, timeout: int = 20):
        self.device = device
        self.creds = Credentials()
        self.require_signature = require_signature
        self.timeout = timeout
        self.agent = requests.Session()
        self.agent.headers["User-Agent"] = device.user_agent
        if egress_proxy:
            self.agent.proxies = {"http": egress_proxy, "https": egress_proxy}

    def with_credentials(self, uid=None, token=None, unid=None) -> "Client":
        self.creds.uid = uid
        self.creds.token = token
        self.creds.unid = unid
        return self

    # ---- token 持久化（登录前自动登出旧会话，解 10121 死锁）----

    def _token_path_for(self, did_file: str) -> str:
        """token 文件路径：与 device_id 文件同目录同名 .token。"""
        return did_file + ".token"

    def load_persisted_token(self) -> str:
        """读该 scope 持久化的旧 token（若有）。读失败返回空串。"""
        p = self._token_path_for(self.device.device_id_path)
        try:
            with open(p, "r", encoding="utf-8") as f:
                txt = f.read().strip()
            # 兼容：JSON {"uid":..,"token":..} 或纯 token 旧格式
            if txt.startswith("{"):
                try:
                    import json as _j
                    return (_j.loads(txt).get("token") or "").strip()
                except ValueError:
                    return ""
            return txt
        except OSError:
            return ""

    def load_persisted_creds(self) -> tuple:
        """读该 scope 持久化的 (uid, token)。无文件返回 ("", "")。"""
        p = self._token_path_for(self.device.device_id_path)
        try:
            txt = open(p, "r", encoding="utf-8").read().strip()
            if txt.startswith("{"):
                import json as _j
                d = _j.loads(txt)
                return (str(d.get("uid") or ""), (d.get("token") or "").strip())
            return ("", txt)  # 旧格式：只有 token，uid 未知
        except (OSError, ValueError):
            return ("", "")

    def save_persisted_token(self, token: str) -> None:
        """登录成功后持久化 token（JSON 存 uid+token），供下次自动登出旧会话。"""
        p = self._token_path_for(self.device.device_id_path)
        try:
            os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
            import json as _j
            with open(p, "w", encoding="utf-8") as f:
                f.write(_j.dumps({"uid": self.creds.uid or "", "token": token or ""},
                                 separators=(",", ":")))
            try:
                os.chmod(p, 0o600)
            except OSError:
                pass
        except OSError as e:
            print("[client] token 持久化失败 %s: %r" % (p, e))

    def clear_persisted_token(self) -> None:
        p = self._token_path_for(self.device.device_id_path)
        try:
            if os.path.exists(p):
                os.remove(p)
        except OSError:
            pass

    def logout_old_session(self, log=print) -> bool:
        """登录前：若有该 scope 的旧 token，先带它发 /logout 把旧会话踢下线。

        解 10121 死锁：同 device_id 重连时先登出自己再登进来。
        无论服务端 logout 成功与否，本地 token 文件都清掉，避免带旧 token 进新登录。
        返回是否成功发出服务端 logout。
        """
        old = self.load_persisted_token()
        if not old:
            return False
        # 用持久化的真实 uid+token 发 logout（tokenSign 验签要匹配真实 uid，
        # 而不是登录前的占位手机号）
        puid, ptok = self.load_persisted_creds()
        self.creds.uid = puid or self.creds.uid or "0"
        self.creds.token = ptok or old
        # 先清本地，无论服务端 logout 成败都不带旧 token 进新登录
        self.clear_persisted_token()
        try:
            from . import const as c
            raw = self.request("POST", c.HOSTS["run"] + c.LOGIN_LOGOUT_PATH, {})
            ok = expect_ok(raw).get("error") == c.CODE_OK
            log("[login] 已自动登出旧会话（服务端踢下线）" if ok
                else "[login] 旧会话登出未确认（可能已超时），继续登录")
            return bool(ok)
        except Exception as e:  # noqa: BLE001
            log("[login] 旧会话登出异常（%s），继续登录" % e)
            return False
        finally:
            self.creds.token = None

    def build_headers(self):
        """组装设备头 + 鉴权头 + tokenSign + headerSign。返回 (headers, session)。"""
        now_ms = int(time.time() * 1000)
        nonce = uuid_v4()
        d = self.device
        # DeviceId 发持久化的原样 32 位裸 hex（与 3.2.10 一致）。
        # 3.2.11 曾改成 uuid v4 大写带横线，服务端把新格式当陌生设备触发 10121 锁号，
        # 现回退：保持 32 位裸 hex，服务端认得旧设备，不触发异地风控。
        # 识别到的真机 / 选中的历史设备 device_id 覆盖（custom_device_id 非空时优先），
        # 让"套用设备历史"真正用于提交指纹（安全稳定）。
        _did = (getattr(d, "device_id_override", "") or "").strip() or d.device_id
        # 关联性「有后手」：默认原样保留（不硬归一，Neko 自身也原样发 36 位大写带横线），
        # 可选自定义转换形态 device_id_form：
        #   raw      原样保留（默认）
        #   lower    去横线 + 全小写（32 位裸 hex，老 3.2.10 口径）
        #   neko     去横线后转 Neko 的 uuid v4 大写带横线（36 位）
        # 安全兜底：无论哪种形态，去横线后不是合法 hex（32 位）则回退本机持久化 device_id，
        # 绝不把畸形值发上去触发 10121。
        _form = getattr(d, "device_id_form", "raw")
        _norm = _did.replace("-", "").lower()
        _hex_ok = len(_norm) == 32 and all(c in "0123456789abcdef" for c in _norm)
        if not _hex_ok:
            _did = d.device_id  # 畸形/空 → 持久化兜底
        elif _form == "lower":
            _did = _norm
        elif _form == "neko":
            _up = _norm.upper()
            _did = "%s-%s-%s-%s-%s" % (
                _up[0:8], _up[8:12], _up[12:16], _up[16:20], _up[20:32])
        else:
            _did = _did.strip()
        # 关联性：DeviceId 头 与 派生硬件(MAC/IMEI/androidId) 必须用同一份 device_id。
        # override 生效时，把派生种子也改成 _did（归一后），保证 设备身份 与 硬件指纹 自洽。
        _seed_saved = d.device_id
        if _did != _seed_saved:
            d.device_id = _did
            d._fill_derived_identity()
            d.device_id = _seed_saved
        _suffix = "iOS" if d.platform == "ios" else "android"
        _custom = "%s_%s_sportsWorld_campus" % (_did, _suffix)
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "appVersion": d.app_version,
            "physicPixel": d.physic_pixel,
            "logicPixel": d.logic_pixel,
            "isRoot": d.is_root,
            "osType": d.os_type,
            "cpuModel": d.cpu_model,
            "deviceName": d.device_name,
            "DeviceId": _did,
            "osVersion": d.os_version,
            "timeStamp": str(now_ms),
            "nonce": nonce,
            "androidId": d.hw(d.android_id),
            "blMac": d.hw(d.bl_mac),
            "wifiMac": d.hw(d.wifi_mac),
            "IMEI": d.hw(d.imei),
            "appInstallTime": str(d.app_install_time),
            "appUpdateTime": str(d.app_update_time),
            "CustomDeviceId": _custom,
        }
        if self.creds.uid:
            headers["uid"] = str(self.creds.uid)
            # 对齐 Neko：studentId 恒等于 uid（Android/iOS 请求头键集都有）
            headers["studentId"] = str(self.creds.uid)
        if self.creds.token:
            headers["token"] = str(self.creds.token)

        sign_fields = {
            "timeStamp": str(now_ms),
            "token": self.creds.token or "",
            "uid": self.creds.uid or "",
        }
        headers["tokenSign"] = token_sign(sign_fields)

        header_json = json.dumps(headers, separators=(",", ":"))
        env = seal(header_json)
        headers["headerSign"] = env.wire
        return headers, env.session

    def request(self, method: str, url: str, body=None, extra_headers=None) -> str:
        """发请求并解密响应，返回业务 JSON 原文。

        POST body 同样打信封（encryptBody）；响应用 headerSign 的会话密钥解密。
        """
        headers, session = self.build_headers()
        for k, v in (extra_headers or {}).items():
            headers[k] = v
        text = ""
        if method.upper() == "POST" and body is not None:
            body_env = seal(json.dumps(body, separators=(",", ":")))
            resp = self.agent.post(url, headers=headers, data=body_env.wire,
                                   timeout=self.timeout)
        elif method.upper() == "GET":
            resp = self.agent.get(url, headers=headers, timeout=self.timeout)
        else:
            raise ValueError("不支持的 method: %s" % method)
        # 用原始 bytes 手动解码：明文接口若服务端发 GBK 中文，resp.text 按 latin-1
        # 解会乱码（如 "成功"→"????"）。先 UTF-8，再 GBK 兜底。
        text = _decode_response(resp.content)

        if text.strip() == "":
            raise ProtocolError("HTTP %d 响应为空" % resp.status_code)
        if _is_server_fault(text):
            raise ProtocolError(_server_fault_msg(text, resp.status_code))

        looks_encrypted = ('"r"' in text) and ('"v"' in text)
        if not looks_encrypted:
            return text  # 明文接口（decryptResponse=false）
        return open_response(text, session, require_signature=self.require_signature)


def _decode_response(content: bytes) -> str:
    """解码明文响应 body。优先 UTF-8；若含替换字符（GBK 中文被误判）退回 GBK。
    服务端部分接口明文 JSON 里中文走 GBK，requests 的 resp.text 默认 latin-1 会乱码。"""
    if not content:
        return ""
    try:
        t = content.decode("utf-8")
        # UTF-8 解出大量替换符（\ufffd）说明其实是 GBK
        if "\ufffd" in t:
            return content.decode("gbk", "replace")
        return t
    except UnicodeDecodeError:
        return content.decode("gbk", "replace")


class ProtocolError(Exception):
    pass


def _is_server_fault(text: str) -> bool:
    return ("-10000" in text) or ("Forbid consumer" in text) or ("registry access list" in text)


def _server_fault_msg(text: str, status: int) -> str:
    return ("服务端集群故障（error=-10000，HTTP %d），跟你这边无关，别折腾本地环境：\n"
            "%s\n\n这是对方后端内部服务调用被注册中心白名单拦下后原样透传，"
            "登录/查记录/拉策略会一起失败。换网络、换账号、重装都没有用——等后端恢复即可。"
            % (status, text[:200]))


def expect_ok(body: str) -> dict:
    """解析业务 JSON 并检查 error 字段；10000 通过，否则抛 ProtocolError。"""
    v = json.loads(body)
    code = v.get("error")
    if code == CODE_OK:
        return v
    msg = v.get("message") or "未知错误"
    if code == -10000:
        raise ProtocolError(_server_fault_msg(msg, 200))
    raise ProtocolError("业务错误 error=%s message=%s" % (code, msg))
