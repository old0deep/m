#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
@deep_cpm Account COPY - Single-file Flask Web Panel (Frutiger Aero Circular Loader Edition)
Start Command: gunicorn --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:$PORT app:app
"""

import os
import sys
import time
import json
import hashlib
import struct
import zlib
import uuid
import base64
import random
import string
import re
import threading
import io

import requests
import urllib3
from flask import Flask, request, jsonify, Response, render_template_string

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

try:
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
except ImportError:
    sys.exit("Missing pycryptodome: pip install -r requirements.txt")

try:
    import brotli
except ImportError:
    sys.exit("Missing brotli: pip install -r requirements.txt")

# ═══════════════════════════════════════════════════════════
# SETTINGS
# ═══════════════════════════════════════════════════════════

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", 5000))
MIN_CLONE_PER_JOB = 1
MAX_CLONE_PER_JOB = 20

FK = "AIzaSyAe_aOVT1gSfmHKBrorFvX4fRwN5nODXVA"
LOAD_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/GetPlayerRecords3"
SAVE_URL = "https://europe-west1-cp-multiplayer.cloudfunctions.net/SavePlayerRecordsPartially8"
CPM_EU = "https://europe-west1-cp-multiplayer.cloudfunctions.net"
CPM_CARS_FETCH_URL = f"{CPM_EU}/GetAllCars2"
CPM_CARS_SAVE_URL = f"{CPM_EU}/SaveCarsPartially8"

GAME_HEADERS = {
    "Accept": "*/*",
    "Accept-Encoding": "gzip",
    "Content-Type": "application/json",
    "User-Agent": "UnityPlayer/2022.3.62f2 (UnityWebRequest/1.0, libcurl/8.10.1-DEV)",
    "X-Unity-Version": "2022.3.62f2",
}

# ═══════════════════════════════════════════════════════════
# BYTE CRYPTO
# ═══════════════════════════════════════════════════════════

def make_by_key(uid):
    chars = list(str(uid or ""))
    if len(chars) >= 9:
        chars[1], chars[8] = chars[8], chars[1]
    if len(chars) >= 3:
        chars.pop(2)
    if len(chars) >= 5:
        chars.append(chars[4])
    return "".join(chars).encode("utf-8") or b"0"

def by_xor(data, key):
    return bytes(data[i] ^ key[i % len(key)] for i in range(len(data)))

def by_decompress(data):
    try:
        return brotli.decompress(data)
    except Exception:
        pass
    for args in ((zlib.MAX_WBITS | 16,), tuple()):
        try:
            return zlib.decompress(data, *args)
        except Exception:
            pass
    return None

def _md5(t):
    return hashlib.md5(str(t).encode()).digest()

def _sha1(t):
    return hashlib.sha1(str(t).encode()).digest()[:16]

def by_decrypt_aes(data, key):
    try:
        cipher = AES.new(key[:16], AES.MODE_CBC, b"\x00" * 16)
        return unpad(cipher.decrypt(data), 16)
    except Exception:
        return None

def by_build_aes_keys(uid, password=None, email=None):
    keys = [_md5("olzhas_carparking")]
    if password:
        keys += [_md5(password), _sha1(password)]
    if uid:
        keys += [_md5(uid), _sha1(uid)]
    if email:
        keys.append(_md5(email))
    return keys

class ByReader:
    def __init__(self, data):
        self.by_buf = data
        self.by_pos = 0

    def by_has(self, n):
        return self.by_pos + n <= len(self.by_buf)

    def by_byte(self):
        if not self.by_has(1):
            return 0
        v = self.by_buf[self.by_pos]
        self.by_pos += 1
        return v

    def by_i(self):
        if not self.by_has(4):
            self.by_pos = len(self.by_buf)
            return 0
        v = struct.unpack_from("<i", self.by_buf, self.by_pos)[0]
        self.by_pos += 4
        return v

    def by_f(self):
        if not self.by_has(4):
            self.by_pos = len(self.by_buf)
            return 0.0
        v = struct.unpack_from("<f", self.by_buf, self.by_pos)[0]
        self.by_pos += 4
        return v

    def by_s(self):
        m = self.by_i()
        if m in (0, -1):
            return ""
        ln = (-m) - 1 if m < -1 else m
        if m < -1:
            self.by_i()
        ln = max(0, min(ln, 1000000))
        if not self.by_has(ln):
            return ""
        t = self.by_buf[self.by_pos:self.by_pos + ln].decode("utf-8", errors="replace")
        self.by_pos += ln
        return t.replace("\x00", "").strip()

    def by_lst(self, fn):
        n = self.by_i()
        if n <= 0 or n > 1000000:
            return []
        out = []
        for _ in range(n):
            if self.by_pos >= len(self.by_buf):
                break
            v = fn()
            if v is not None:
                out.append(v)
        return out

    def by_dct(self):
        n = self.by_i()
        if n <= 0 or n > 1000000:
            return {}
        out = {}
        for _ in range(n):
            if self.by_pos >= len(self.by_buf):
                break
            out[self.by_i()] = self.by_i()
        return out

    def by_equip(self):
        if self.by_byte() == 0:
            return None
        keys = [
            "hair", "face", "beard", "cap", "mask", "top",
            "gloves", "bag", "pants", "shoes", "glasses", "SelectedEquipments"
        ]
        d = {k: self.by_lst(self.by_i) for k in keys}
        d["Gender"] = self.by_i()
        return d

def by_parse_player(buf):
    r = ByReader(buf)
    if r.by_byte() == 0:
        return None
    p = {}
    p["Name"] = r.by_s()
    p["money"] = r.by_i()
    p["coin"] = r.by_i()
    p["localID"] = r.by_s()
    p["boughtFsos"] = r.by_lst(r.by_i)
    p["FriendsID"] = r.by_lst(
        lambda: (r.by_byte(), {"id": r.by_s(), "Name": r.by_s(), "accountID": r.by_s()})[1]
    )
    p["LevelsDoneTime"] = r.by_lst(r.by_f)
    p["floats"] = r.by_lst(r.by_f)
    p["integers"] = r.by_lst(r.by_i)
    p["fcar"] = r.by_lst(r.by_i)
    p["favouriteWheels"] = r.by_lst(r.by_i)
    p["favouriteVinyls"] = r.by_lst(r.by_i)
    p["favouriteEmojis"] = r.by_lst(r.by_i)
    p["personEquipmentsMale"] = r.by_equip()
    p["personEquipmentsFemale"] = r.by_equip()

    if r.by_byte() == 0:
        p["platesData"] = None
    else:
        def rv():
            fc = r.by_byte()
            return {
                "_fieldCount": fc,
                "vectors": r.by_lst(lambda: {"x": r.by_f(), "y": r.by_f(), "z": r.by_f()}),
                "v": r.by_lst(r.by_s),
                "floats": r.by_lst(r.by_f),
                "text": r.by_s(),
            }

        def rp():
            fc = r.by_byte()
            return {
                "_fieldCount": fc,
                "plateId": r.by_i(),
                "frontCarId": r.by_i(),
                "rearCarId": r.by_i(),
                "vinyls": r.by_lst(rv),
            }

        p["platesData"] = {"allPlates": r.by_lst(rp)}

    if r.by_byte() == 0:
        p["carIDnStatus"] = None
    else:
        p["carIDnStatus"] = {
            "carGeneratedIDs": r.by_lst(r.by_s),
            "carStatus": r.by_lst(r.by_i),
        }

    p["allData"] = r.by_s()
    p["flags"] = r.by_dct()
    p["animations"] = r.by_lst(r.by_i)
    p["emojiPacks"] = r.by_lst(r.by_i)
    p["wheels"] = r.by_lst(r.by_i)
    p["boughtPoliceLights"] = r.by_lst(r.by_i)
    p["boughtPoliceSirens"] = r.by_lst(r.by_i)
    return p

def by_try_parse(buf):
    cands = [buf]
    d1 = by_decompress(buf)
    if d1:
        cands.append(d1)
        d2 = by_decompress(d1)
        if d2:
            cands.append(d2)
    for c in cands:
        if not c:
            continue
        if c[0] in (17, 23, 24):
            try:
                p = by_parse_player(c)
                if p and p.get("Name") is not None:
                    return p
            except Exception:
                pass
        try:
            clean = c[3:] if len(c) >= 3 and c[:2] == b"\xef\xbb" else c
            if clean and clean[0] == 123:
                return json.loads(clean.decode("utf-8"))
        except Exception:
            pass
    return None

def by_decrypt_record(b64_text, uid, password=None, email=None):
    try:
        buf = base64.b64decode(b64_text)
    except Exception:
        return {"success": False, "message": "bad_base64"}
    if len(buf) < 10:
        return {"success": False, "message": "too_small"}
    direct = by_try_parse(buf)
    if direct:
        return {"success": True, "record": direct}
    try:
        decoded = by_decompress(by_xor(buf, make_by_key(uid)))
        if decoded:
            p = by_try_parse(decoded)
            if p:
                return {"success": True, "record": p}
    except Exception:
        pass
    for k in by_build_aes_keys(uid, password, email):
        plain = by_decrypt_aes(buf, k)
        if not plain:
            continue
        p = by_try_parse(plain)
        if p:
            return {"success": True, "record": p}
    return {"success": False, "message": "decrypt_failed"}

# ═══════════════════════════════════════════════════════════
# CLONE ENGINE
# ═══════════════════════════════════════════════════════════

FIELD_MAP = [
    (1, "localID"), (2, "money"), (3, "Name"), (4, "coin"), (5, "allData"),
    (6, "boughtFsos"), (7, "boughtPoliceLights"), (8, "boughtPoliceSirens"),
    (9, "FriendsID"), (10, "LevelsDoneTime"), (11, "floats"), (12, "integers"),
    (13, "fcar"), (14, "favouriteWheels"), (15, "favouriteVinyls"),
    (16, "favouriteEmojis"), (18, "emojiPacks"),
    (41, "personEquipmentsMale"), (42, "personEquipmentsFemale"),
    (43, "platesData"), (44, "carIDnStatus"), (45, "flags"),
    (46, "animations"), (48, "wheels"),
]
INT_LIST = {6, 7, 8, 12, 13, 14, 15, 16, 18, 46, 48}
FLOAT_LIST = {10, 11}

class CloneWriter:
    def __init__(self):
        self._p = []

    def write_byte(self, v):
        self._p.append(bytes([int(v or 0) & 0xFF]))

    def write_int(self, v):
        self._p.append(struct.pack("<i", int(v or 0)))

    def write_float(self, v):
        self._p.append(struct.pack("<f", float(v or 0.0)))

    def write_string(self, s):
        if s is None:
            self._p.append(struct.pack("<i", -1))
            return
        s = str(s)
        if s == "":
            self._p.append(struct.pack("<i", 0))
            return
        enc = s.encode("utf-8")
        self._p.append(struct.pack("<ii", -(len(enc)) - 1, len(s)) + enc)

    def write_list(self, lst, fn):
        if lst is None:
            self._p.append(struct.pack("<i", -1))
            return
        self._p.append(struct.pack("<i", len(lst)))
        for item in lst:
            fn(item)

    def write_equipment(self, data):
        if not data:
            self.write_byte(0)
            return
        self.write_byte(13)
        for key in [
            "hair", "face", "beard", "cap", "mask", "top",
            "gloves", "bag", "pants", "shoes", "glasses", "SelectedEquipments"
        ]:
            self.write_list(data.get(key, []), self.write_int)
        self.write_int(data.get("Gender", 0))

    def write_plates(self, data):
        if not data:
            self.write_byte(0)
            return
        self.write_byte(1)
        plates = data.get("allPlates", [])
        self._p.append(struct.pack("<i", len(plates)))
        for plate in plates:
            self.write_byte(int(plate.get("_fieldCount", 4) or 4))
            self.write_int(plate.get("plateId", 0))
            self.write_int(plate.get("frontCarId", 0))
            self.write_int(plate.get("rearCarId", 0))
            vinyls = plate.get("vinyls", [])
            self._p.append(struct.pack("<i", len(vinyls)))
            for vinyl in vinyls:
                self.write_byte(int(vinyl.get("_fieldCount", 4) or 4))
                vecs = vinyl.get("vectors", [])
                self._p.append(struct.pack("<i", len(vecs)))
                for vec in vecs:
                    self._p.append(struct.pack(
                        "<fff",
                        float(vec.get("x", 0) or 0),
                        float(vec.get("y", 0) or 0),
                        float(vec.get("z", 0) or 0),
                    ))
                self.write_list(vinyl.get("v", []), self.write_string)
                self.write_list(vinyl.get("floats", []), self.write_float)
                self.write_string(vinyl.get("text", ""))

    def write_car_id_status(self, data):
        if not data:
            self.write_byte(0)
            return
        self.write_byte(2)
        self.write_list(data.get("carGeneratedIDs", []), self.write_string)
        self.write_list(data.get("carStatus", []), self.write_int)

    def to_bytes(self):
        return b"".join(self._p)

def _field_modified(new_value, old_value):
    if new_value is None and old_value is None:
        return False
    if new_value is None or old_value is None:
        return True
    if type(new_value) != type(old_value):
        return True
    if isinstance(new_value, (dict, list)):
        return json.dumps(new_value, sort_keys=True) != json.dumps(old_value, sort_keys=True)
    return new_value != old_value

def clone_serialize_field(fid, value):
    w = CloneWriter()
    if fid in (1, 3, 5):
        w.write_string(value)
        return w.to_bytes()
    if fid in (2, 4):
        w.write_int(value or 0)
        return w.to_bytes()
    if fid == 9:
        friends = value or []
        w._p.append(struct.pack("<i", len(friends)))
        for friend in friends:
            friend = friend or {}
            w.write_byte(3)
            w.write_string(friend.get("id", ""))
            w.write_string(friend.get("Name", ""))
            w.write_string(friend.get("accountID", ""))
        return w.to_bytes()
    if fid in INT_LIST:
        w.write_list(value or [], w.write_int)
        return w.to_bytes()
    if fid in FLOAT_LIST:
        w.write_list(value or [], w.write_float)
        return w.to_bytes()
    if fid in (41, 42):
        w.write_equipment(value)
        return w.to_bytes()
    if fid == 43:
        w.write_plates(value)
        return w.to_bytes()
    if fid == 44:
        w.write_car_id_status(value)
        return w.to_bytes()
    if fid == 45:
        flags = value or {}
        w._p.append(struct.pack("<i", len(flags)))
        for key, val in flags.items():
            w.write_int(int(key))
            w.write_int(int(val))
        return w.to_bytes()
    return None

def clone_build_payload(record, uid, original=None, force_fields=None):
    force_fields = set(force_fields or [])
    fields = []
    for fid, key in FIELD_MAP:
        value = record.get(key)
        if value is None:
            continue
        if key == "allData":
            should_send = isinstance(value, str) and len(value) > 0
        elif key in force_fields:
            should_send = True
        elif original is not None:
            should_send = _field_modified(value, original.get(key))
        else:
            should_send = True
        if not should_send:
            continue
        raw = clone_serialize_field(fid, value)
        if raw is not None:
            fields.append((fid, raw))
    parts = [struct.pack("<i", len(fields))]
    for fid, raw in fields:
        parts.append(struct.pack("<hi", fid, len(raw)))
        parts.append(raw)
    combined = b"".join(parts)
    compressed = brotli.compress(combined)
    encrypted = by_xor(compressed, make_by_key(uid))
    return base64.b64encode(encrypted).decode("ascii")

class CloneClient:
    def _post_sync(self, url, payload, headers):
        try:
            clean_headers = {k: v for k, v in headers.items() if k.lower() != "host"}
            r = requests.post(url, json=payload, headers=clean_headers, timeout=60, verify=False)
            try:
                return r.json()
            except Exception:
                return {"raw": r.text, "status": r.status_code}
        except Exception:
            return None

    def login(self, email, password):
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FK}"
        headers = {
            "Accept": "*/*",
            "Content-Type": "application/json",
            "User-Agent": "UnityPlayer/2022.3.62f2",
            "X-Unity-Version": "2022.3.62f2",
        }
        payload = {
            "email": email,
            "password": password,
            "returnSecureToken": True,
            "clientType": "CLIENT_TYPE_ANDROID",
        }
        result = self._post_sync(url, payload, headers)
        if not result:
            return {"ok": False, "message": "NETWORK_ERROR"}
        if "idToken" in result:
            return {
                "ok": True,
                "message": "OK",
                "auth": result["idToken"],
                "refresh_token": result.get("refreshToken", ""),
                "firebase_uid": result.get("localId", ""),
            }
        err = str(result.get("error", {}).get("message", "")).upper()
        return {"ok": False, "message": f"LOGIN_FAILED: {err[:80]}"}

    def _ok(self, value):
        if value in (1, True):
            return True
        if value in (0, False, None):
            return False
        if isinstance(value, str):
            text = value.strip()
            if text == "1":
                return True
            if text == "0":
                return False
            try:
                return self._ok(json.loads(text))
            except Exception:
                return False
        if isinstance(value, dict):
            for key in ("result", "ok", "success"):
                if key in value:
                    return self._ok(value[key])
        return False

    def _send(self, auth, record, fuid, original=None, force_fields=None):
        if not fuid:
            return False, "NO_FIREBASE_UID"
        try:
            payload = clone_build_payload(record, fuid, original, force_fields=force_fields)
            result = self._post_sync(
                SAVE_URL,
                {"data": {"data": payload, "deviceId": fuid[:8]}},
                {
                    **GAME_HEADERS,
                    "Authorization": f"Bearer {auth}",
                    "Connection": "Keep-Alive",
                    "User-Agent": "Dalvik/2.1.0 (Linux; U; Android 12)",
                },
            )
            if result and self._ok(result):
                return True, "OK"
            return False, f"SAVE_FAILED: {str(result)[:160]}"
        except Exception as exc:
            return False, str(exc)

    def create_account(self, email, password, display_name="Player"):
        email = (email or "").strip().lower()
        password = (password or "").strip()
        display_name = (display_name or "Player").strip()[:32] or "Player"
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={FK}"
        h = {
            "Accept": "*/*",
            "Content-Type": "application/json",
            "User-Agent": "UnityPlayer/2022.3.62f2",
            "X-Unity-Version": "2022.3.62f2",
        }
        payload = {
            "email": email,
            "password": password,
            "returnSecureToken": True,
            "clientType": "CLIENT_TYPE_ANDROID",
        }
        try:
            r = requests.post(url, json=payload, headers=h, timeout=60, verify=False)
            data = r.json()
        except Exception:
            return {"ok": False, "message": "NETWORK_ERROR"}

        if "idToken" not in data:
            return {"ok": False, "message": "SIGNUP_FAILED"}

        auth = data["idToken"]
        fuid = data.get("localId", "")
        local_id = (
            fuid[:8] if fuid else "".join(random.choice("0123456789ABCDEF") for _ in range(8))
        ).upper()

        record = {
            "Name": display_name,
            "money": 50_000_000,
            "coin": 30_000,
            "localID": local_id,
            "boughtFsos": [],
            "FriendsID": [],
            "LevelsDoneTime": [],
            "floats": [0.0] * 54,
            "integers": [0] * 120,
            "fcar": [],
            "favouriteWheels": [],
            "favouriteVinyls": [],
            "favouriteEmojis": [],
            "personEquipmentsMale": None,
            "personEquipmentsFemale": None,
            "platesData": None,
            "carIDnStatus": None,
            "allData": "",
            "flags": {},
            "animations": [],
            "emojiPacks": [],
            "wheels": [],
            "boughtPoliceLights": [],
            "boughtPoliceSirens": [],
        }
        try:
            self._send(auth, record, fuid, original=None)
        except Exception:
            pass

        return {
            "ok": True,
            "auth": auth,
            "firebase_uid": fuid,
            "email": email,
            "localID": local_id,
            "Name": display_name,
        }

CPM_FIELD_NAMES = {
    1: "CarID", 2: "dataVersion", 3: "vectors", 4: "floats", 5: "gears",
    6: "typeToInstall", 7: "BoughtParts", 8: "texts", 9: "flagID",
    10: "fsoData", 11: "installedPoliceLights", 12: "Vynils", 13: "WindowVinyls",
}

http_session = requests.Session()
http_session.verify = True
_cpm_thread_local = threading.local()

def _get_cpm_http_session():
    session = getattr(_cpm_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        session.verify = True
        _cpm_thread_local.session = session
    return session

def cpm1_ios_headers(token):
    return {
        "accept": "*/*",
        "authorization": f"Bearer {token}",
        "content-type": "application/json; charset=utf-8",
        "user-agent": "CarParking/265 CFNetwork/3860.600.12 Darwin/25.5.0",
        "x-client-platform": "IOS",
        "x-client-version": "4.9.10",
        "x-client-deviceid": str(uuid.uuid4()).upper(),
        "x-request-nonce": str(uuid.uuid4()),
        "x-unity-version": "2022.3.62f2",
        "accept-encoding": "gzip",
        "connection": "Keep-Alive",
    }

def cpm1_write_memorypack_string(s):
    if s is None or s == "":
        return struct.pack("<i", 0)
    sb = str(s).encode("utf-8")
    return struct.pack("<ii", -len(sb) - 1, len(sb)) + sb

def cpm1_looks_like_base64(val):
    if not isinstance(val, str):
        return False
    if len(val) < 4 or len(val) % 4 != 0:
        return False
    return bool(re.match(r"^[A-Za-z0-9+/]+={0,2}$", val))

def cpm1_deserialize_string_list(b64):
    if not b64 or not isinstance(b64, str):
        return []
    try:
        compressed = base64.b64decode(b64)
    except Exception:
        return []
    try:
        decompressed = brotli.decompress(compressed)
    except Exception:
        try:
            decompressed = zlib.decompress(compressed, zlib.MAX_WBITS | 16)
        except Exception:
            decompressed = compressed
    if not decompressed or len(decompressed) < 4:
        return []
    out = []
    pos = 4
    count = struct.unpack_from("<i", decompressed, 0)[0]
    if count <= 0 or count > 100000:
        return []
    for _ in range(count):
        if pos + 4 > len(decompressed):
            break
        marker = struct.unpack_from("<i", decompressed, pos)[0]
        pos += 4
        if marker == 0:
            out.append("")
            continue
        if marker == -1:
            break
        if marker < -1:
            byte_len = -marker - 1
            if pos + 4 > len(decompressed):
                break
            pos += 4
        else:
            byte_len = marker
        if pos + byte_len > len(decompressed):
            break
        s = decompressed[pos:pos + byte_len].decode("utf-8", errors="replace")
        pos += byte_len
        out.append(s.replace("\x00", "").strip())
    return out

def cpm1_generate_random_cpm_id():
    letters = string.ascii_uppercase
    digits = string.digits
    return "".join(random.choice(letters) for _ in range(2)) + "".join(random.choice(digits) for _ in range(6))

def cpm1_generated_id_from_car(car):
    for k in ("generatedID", "generatedId", "carGeneratedID", "carGeneratedId"):
        v = car.get(k)
        if v and isinstance(v, str):
            return v
    texts = car.get("texts")
    if isinstance(texts, str):
        try:
            texts = cpm1_deserialize_string_list(texts)
        except Exception:
            texts = []
    if isinstance(texts, list):
        for v in texts:
            if v and isinstance(v, str) and "_" in v and re.search(r"\d", v):
                return v
    return None

def cpm1_build_car_entries(cars, cpm_id):
    entries = []
    for car in cars:
        try:
            cid = int(car.get("CarID"))
        except Exception:
            continue
        if cid < 0:
            continue
        gen = cpm1_generated_id_from_car(car) or f"{cpm_id}_{cid}XX000"
        entries.append([cid, gen])
    return entries

def cpm1_entries_to_sparse(car_entries):
    if not car_entries:
        return {"carGeneratedIDs": [], "carStatus": []}
    ids = [int(e[0]) for e in car_entries if int(e[0]) >= 0]
    if not ids:
        return {"carGeneratedIDs": [], "carStatus": []}
    max_id = max(ids)
    gen_ids = [""] * (max_id + 1)
    statuses = [0] * (max_id + 1)
    for e in car_entries:
        cid = int(e[0])
        if 0 <= cid <= max_id:
            gen_ids[cid] = str(e[1]) if e[1] is not None else ""
            statuses[cid] = 1
    return {"carGeneratedIDs": gen_ids, "carStatus": statuses}

def cpm1_replace_uid_in_value(value, src_uid, tgt_uid):
    if not src_uid or src_uid == tgt_uid:
        return value
    if isinstance(value, str):
        if cpm1_looks_like_base64(value):
            return value
        return value.replace(str(src_uid), str(tgt_uid))
    if isinstance(value, list):
        return [cpm1_replace_uid_in_value(v, src_uid, tgt_uid) for v in value]
    if isinstance(value, dict):
        return {k: cpm1_replace_uid_in_value(v, src_uid, tgt_uid) for k, v in value.items()}
    return value

def cpm1_prepare_car(stock_car, cpm_id, new_car_id=None):
    car_copy = json.loads(json.dumps(stock_car))
    car_id = int(car_copy.get("CarID") or 0)
    if new_car_id is not None:
        car_id = int(new_car_id)
        car_copy["CarID"] = car_id
    if isinstance(car_copy.get("Vynils"), dict):
        car_copy["Vynils"]["CarID"] = car_id
    texts = car_copy.get("texts")
    if isinstance(texts, str):
        try:
            texts = cpm1_deserialize_string_list(texts)
        except Exception:
            texts = []
    if not isinstance(texts, list):
        texts = []
    while len(texts) < 4:
        texts.append("")
    orig = texts[2]
    if isinstance(orig, str) and "_" in orig:
        texts[2] = f"{cpm_id}_" + "_".join(orig.split("_")[1:])
    else:
        texts[2] = f"{cpm_id}_{car_id}XX000"
    car_copy["texts"] = texts
    return car_copy

def cpm1_sanitize_car_for_encoding(car):
    clean = {}
    for key, value in car.items():
        if isinstance(value, str) and cpm1_looks_like_base64(value):
            clean[key] = value
            continue
        if key == "floats":
            arr = value if isinstance(value, list) else []
            clean[key] = [float(v) for v in arr] + [0.0] * (48 - len(arr))
        elif key == "gears":
            arr = value if isinstance(value, list) else []
            clean[key] = [float(v) if v is not None else -10.0 for v in arr]
        elif key == "vectors":
            arr = value if isinstance(value, list) else []
            clean[key] = [
                {"x": float(v.get("x") or 0), "y": float(v.get("y") or 0), "z": float(v.get("z") or 0)}
                if isinstance(v, dict) else {"x": 0, "y": 0, "z": 0}
                for v in arr
            ]
        elif key in ("typeToInstall", "BoughtParts", "fsoData", "installedPoliceLights"):
            arr = value if isinstance(value, list) else []
            clean[key] = [int(v) for v in arr if v is not None]
        elif key == "texts":
            arr = value if isinstance(value, list) else []
            clean[key] = [str(v) if v is not None else "" for v in arr]
        elif key == "Vynils":
            if isinstance(value, dict) and isinstance(value.get("allVynils"), list):
                nv = {
                    "_fieldCount": int(value.get("_fieldCount", 2)),
                    "allVynils": [],
                    "CarID": int(car.get("CarID", 0)),
                }
                for vinyl in value["allVynils"]:
                    if not isinstance(vinyl, dict):
                        continue
                    cv = {"_fieldCount": int(vinyl.get("_fieldCount", 6))}
                    for fn in ("position", "scaleRotation", "iconPosition"):
                        vec = vinyl.get(fn) or {}
                        cv[fn] = {
                            "x": float(vec.get("x") or 0),
                            "y": float(vec.get("y") or 0),
                            "z": float(vec.get("z") or 0),
                        } if isinstance(vec, dict) else {"x": 0, "y": 0, "z": 0}
                    cv["text"] = str(vinyl.get("text", "") or "")
                    cv["color"] = int(vinyl.get("color", 0) or 0)
                    cv["packedData"] = int(vinyl.get("packedData", 0) or 0)
                    nv["allVynils"].append(cv)
                clean[key] = nv
            else:
                clean[key] = value
        elif key in ("CarID", "dataVersion", "flagID"):
            clean[key] = int(value) if value is not None else 0
        else:
            clean[key] = value
    return clean

def cpm1_encode_field_value_binary(name, value):
    if name == "vectors":
        buf = struct.pack("<i", len(value))
        for vec in value:
            buf += struct.pack("<fff", vec["x"], vec["y"], vec["z"])
        return buf
    if name in ("floats", "gears"):
        buf = struct.pack("<i", len(value))
        for v in value:
            buf += struct.pack("<f", v)
        return buf
    if name in ("typeToInstall", "BoughtParts", "fsoData", "installedPoliceLights"):
        buf = struct.pack("<i", len(value))
        for v in value:
            buf += struct.pack("<i", v)
        return buf
    if name == "texts":
        buf = struct.pack("<i", len(value))
        for v in value:
            buf += cpm1_write_memorypack_string(v)
        return buf
    if name == "Vynils":
        if not isinstance(value, dict) or not isinstance(value.get("allVynils"), list):
            return b""
        fc = int(value.get("_fieldCount", 2))
        parts = [bytes([fc & 0xFF])]
        if fc == 0:
            return b"".join(parts)
        parts.append(struct.pack("<i", len(value["allVynils"])))
        for vinyl in value["allVynils"]:
            vfc = int(vinyl.get("_fieldCount", 6))
            parts.append(bytes([vfc & 0xFF]))
            if vfc == 0:
                continue
            for fn in ("position", "scaleRotation", "iconPosition"):
                parts.append(struct.pack("<fff", vinyl[fn]["x"], vinyl[fn]["y"], vinyl[fn]["z"]))
            parts.append(cpm1_write_memorypack_string(vinyl["text"]))
            parts.append(struct.pack("<I", vinyl["color"] & 0xFFFFFFFF))
            parts.append(struct.pack("<q", vinyl["packedData"]))
        if fc >= 2:
            parts.append(struct.pack("<i", value.get("CarID", 0)))
        return b"".join(parts)
    return b""

def cpm1_encode_car_to_memorypack(car):
    fields = [
        (fid, name, car[name])
        for fid, name in CPM_FIELD_NAMES.items()
        if name in car and car[name] is not None
    ]
    fields.sort(key=lambda x: x[0])
    parts = [struct.pack("<i", len(fields))]
    for fid, name, value in fields:
        parts.append(struct.pack("<h", fid))
        if name in ("CarID", "dataVersion", "flagID"):
            parts.append(cpm1_write_memorypack_string(str(int(value))))
        elif isinstance(value, str) and cpm1_looks_like_base64(value):
            parts.append(cpm1_write_memorypack_string(value))
        else:
            binv = cpm1_encode_field_value_binary(name, value)
            compressed = brotli.compress(binv, quality=4)
            parts.append(cpm1_write_memorypack_string(base64.b64encode(compressed).decode("ascii")))
    return b"".join(parts)

def cpm1_encrypt_car_for_save(car, uid):
    clean = cpm1_sanitize_car_for_encoding(car)
    mp = cpm1_encode_car_to_memorypack(clean)
    compressed = brotli.compress(mp, quality=4)
    return "__ver1__" + base64.b64encode(by_xor(compressed, make_by_key(uid))).decode("ascii")

def cpm1_fetch_cars_v2(token):
    try:
        resp = http_session.post(
            CPM_CARS_FETCH_URL,
            json={"data": ""},
            headers=cpm1_ios_headers(token),
            timeout=20,
            verify=False,
        )
        if resp.status_code < 200 or resp.status_code >= 300:
            return {"success": False, "error": f"HTTP {resp.status_code}", "cars": []}
        parsed = resp.json() if resp.text else {}
        if isinstance(parsed, str):
            parsed = json.loads(parsed)
        raw_result = (
            parsed.get("result") or parsed.get("data", {}).get("result")
            if isinstance(parsed, dict) else None
        )
        if raw_result is None:
            return {"success": True, "cars": []}
        cars = json.loads(raw_result) if isinstance(raw_result, str) else raw_result
        if not isinstance(cars, list):
            cars = []
        return {"success": True, "cars": cars}
    except Exception as e:
        return {"success": False, "error": str(e), "cars": []}

def cpm1_save_car_encrypted_v2(token, car, uid, retries=2):
    try:
        payload = cpm1_encrypt_car_for_save(car, uid)
    except Exception as e:
        return {"success": False, "error": str(e)}
    headers = cpm1_ios_headers(token)
    for _ in range(1, retries + 1):
        try:
            resp = _get_cpm_http_session().post(
                CPM_CARS_SAVE_URL,
                json={"data": payload},
                headers=headers,
                timeout=8,
                verify=False,
            )
            if resp.status_code < 300:
                return {"success": True, "status": resp.status_code, "data": resp.text}
        except Exception:
            pass
        time.sleep(1)
    return {"success": False, "error": "max_retries"}

def cpm1_save_car_status(auth, fuid, car_entries):
    sparse = cpm1_entries_to_sparse(car_entries)
    record = {
        "carIDnStatus": {
            "carGeneratedIDs": sparse["carGeneratedIDs"],
            "carStatus": sparse["carStatus"],
        }
    }
    try:
        payload = clone_build_payload(record, fuid, original=None, force_fields={"carIDnStatus"})
        headers = {**GAME_HEADERS, "Authorization": f"Bearer {auth}", "Connection": "Keep-Alive"}
        r = requests.post(
            SAVE_URL,
            json={"data": {"data": payload, "deviceId": fuid[:8]}},
            headers=headers,
            timeout=30,
            verify=False,
        )
        return {
            "success": r.status_code == 200,
            "message": "OK" if r.status_code == 200 else f"HTTP {r.status_code}",
        }
    except Exception as e:
        return {"success": False, "message": str(e)}

_clone_client = CloneClient()

# ═══════════════════════════════════════════════════════════
# SINGLE-FILE FRUTIGER AERO TEMPLATE (HTML + CSS + JS)
# ═══════════════════════════════════════════════════════════

INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, minimum-scale=1.0, user-scalable=no, viewport-fit=cover">
  <title>@deep_cpm Account COPY</title>
  <style>
    :root {
      --sky-top: #7dd3fc;
      --aqua-mid: #2dd4bf;
      --lime-glow: #a3e635;
      --glass: rgba(255, 255, 255, 0.52);
      --glass-strong: rgba(255, 255, 255, 0.78);
      --glass-border: rgba(255, 255, 255, 0.88);
      --text: #083344;
      --muted: #155e75;
      --ok: #10b981;
      --err: #ef4444;
      --shadow: 0 22px 60px rgba(8, 70, 108, 0.28), inset 0 1px 0 rgba(255, 255, 255, 0.92);
    }

    * {
      box-sizing: border-box;
      -webkit-tap-highlight-color: transparent;
      user-select: none;
    }

    input, pre {
      user-select: text;
    }

    html, body {
      margin: 0;
      padding: 0;
      width: 100vw;
      height: 100dvh;
      overflow: hidden;
      overscroll-behavior: none;
      touch-action: none;
      color: var(--text);
      font-family: "Segoe UI", ui-sans-serif, system-ui, -apple-system, Roboto, sans-serif;
      background:
        radial-gradient(circle at 18% 12%, rgba(255, 255, 255, 0.92) 0%, transparent 38%),
        radial-gradient(circle at 86% 22%, rgba(163, 230, 53, 0.52) 0%, transparent 42%),
        radial-gradient(circle at 50% 105%, rgba(14, 165, 233, 0.65) 0%, transparent 55%),
        linear-gradient(155deg, #bae6fd 0%, #5eead4 52%, #38bdf8 100%);
    }

    #bubbleCanvas {
      position: fixed;
      inset: 0;
      width: 100%;
      height: 100%;
      z-index: 0;
      pointer-events: none;
    }

    .aurora-orb {
      position: fixed;
      border-radius: 999px;
      filter: blur(28px);
      pointer-events: none;
      z-index: 0;
      opacity: 0.65;
      animation: orbFloat 12s ease-in-out infinite alternate;
    }

    .orb-1 {
      width: 280px;
      height: 280px;
      top: -60px;
      left: -50px;
      background: radial-gradient(circle, rgba(255,255,255,0.95), rgba(56,189,248,0.25));
    }

    .orb-2 {
      width: 320px;
      height: 320px;
      bottom: -90px;
      right: -70px;
      background: radial-gradient(circle, rgba(163,230,53,0.75), rgba(20,184,166,0.2));
      animation-delay: -5s;
    }

    @keyframes orbFloat {
      0% { transform: translate(0, 0) scale(1); }
      100% { transform: translate(24px, -18px) scale(1.08); }
    }

    .viewport-lock {
      position: relative;
      z-index: 1;
      width: 100vw;
      height: 100dvh;
      overflow: hidden;
      display: grid;
      place-items: center;
      padding: 16px;
    }

    .panel {
      position: relative;
      width: 100%;
      max-width: 448px;
      background: var(--glass);
      backdrop-filter: blur(22px) saturate(165%);
      -webkit-backdrop-filter: blur(22px) saturate(165%);
      border: 1.5px solid var(--glass-border);
      border-radius: 26px;
      padding: 24px;
      box-shadow: var(--shadow);
      overflow: hidden;
    }

    .panel::before {
      content: "";
      position: absolute;
      inset: 0 0 auto 0;
      height: 46%;
      background: linear-gradient(180deg, rgba(255, 255, 255, 0.62) 0%, rgba(255, 255, 255, 0.04) 100%);
      border-radius: 26px 26px 65% 65% / 26px 26px 32px 32px;
      pointer-events: none;
    }

    .panel-header, .step-form, .job-view, .error-banner {
      position: relative;
      z-index: 1;
    }

    .panel-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding-bottom: 16px;
      margin-bottom: 18px;
      border-bottom: 1px solid rgba(255, 255, 255, 0.65);
    }

    .brand-row {
      display: flex;
      align-items: center;
      gap: 10px;
    }

    .pulse-dot {
      width: 12px;
      height: 12px;
      border-radius: 999px;
      background: radial-gradient(circle at 35% 35%, #ffffff, #34d399 65%, #059669);
      box-shadow: 0 0 14px rgba(16, 185, 129, 0.9);
    }

    .brand-title {
      margin: 0;
      font-size: 16px;
      font-weight: 800;
      letter-spacing: 0.01em;
      text-shadow: 0 1px 0 rgba(255, 255, 255, 0.85);
    }

    .step-indicator {
      font-size: 11px;
      font-weight: 800;
      letter-spacing: 0.07em;
      color: var(--muted);
      background: rgba(255, 255, 255, 0.72);
      border: 1px solid rgba(255, 255, 255, 0.95);
      padding: 5px 10px;
      border-radius: 999px;
      box-shadow: inset 0 1px 0 #fff;
    }

    .step-form, .job-view {
      display: none;
    }

    .step-form.active, .job-view.active {
      display: block;
      animation: panelPop 0.28s cubic-bezier(0.22, 1, 0.36, 1);
    }

    @keyframes panelPop {
      from { opacity: 0; transform: translateY(8px) scale(0.985); }
      to { opacity: 1; transform: translateY(0) scale(1); }
    }

    .field-label {
      display: block;
      font-size: 13px;
      font-weight: 700;
      color: var(--muted);
      margin-bottom: 8px;
    }

    .field-input {
      width: 100%;
      height: 48px;
      padding: 0 15px;
      border-radius: 15px;
      border: 1.5px solid rgba(255, 255, 255, 0.92);
      background: var(--glass-strong);
      color: var(--text);
      font-size: 16px;
      outline: none;
      margin-bottom: 14px;
      box-shadow: inset 0 2px 6px rgba(14, 116, 144, 0.12), 0 4px 12px rgba(255, 255, 255, 0.45);
      transition: transform 0.16s ease, box-shadow 0.2s ease, border-color 0.2s ease;
    }

    .field-input:focus {
      border-color: #0284c7;
      transform: translateY(-1px);
      box-shadow: 0 0 0 4px rgba(56, 189, 248, 0.28), inset 0 2px 6px rgba(14, 116, 144, 0.12);
    }

    .summary-chip {
      font-size: 12px;
      font-weight: 700;
      color: var(--muted);
      background: rgba(255, 255, 255, 0.68);
      border: 1px solid rgba(255, 255, 255, 0.95);
      border-radius: 999px;
      padding: 8px 14px;
      margin-bottom: 14px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      box-shadow: inset 0 1px 0 #fff;
    }

    .stepper-row {
      display: grid;
      grid-template-columns: 54px 1fr 54px;
      gap: 8px;
      align-items: start;
    }

    .count-input {
      text-align: center;
      font-weight: 800;
      -moz-appearance: textfield;
    }

    .count-input::-webkit-outer-spin-button,
    .count-input::-webkit-inner-spin-button {
      -webkit-appearance: none;
      margin: 0;
    }

    .btn-row {
      display: flex;
      gap: 10px;
      margin-top: 4px;
      flex-wrap: wrap;
    }

    .aero-btn {
      position: relative;
      overflow: hidden;
      height: 46px;
      border-radius: 999px;
      font-size: 14px;
      font-weight: 800;
      letter-spacing: 0.01em;
      cursor: pointer;
      border: 1.5px solid rgba(255, 255, 255, 0.95);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      text-decoration: none;
      transition: transform 0.16s cubic-bezier(0.34, 1.56, 0.64, 1), box-shadow 0.2s ease, filter 0.2s ease;
    }

    .aero-btn::before {
      content: "";
      position: absolute;
      top: 2px;
      left: 10%;
      right: 10%;
      height: 46%;
      border-radius: 999px;
      background: linear-gradient(180deg, rgba(255, 255, 255, 0.85) 0%, rgba(255, 255, 255, 0.08) 100%);
      pointer-events: none;
    }

    .aero-btn:hover:not(:disabled) {
      transform: translateY(-2px) scale(1.015);
      filter: brightness(1.05);
    }

    .aero-btn:active:not(:disabled) {
      transform: translateY(1px) scale(0.96);
    }

    .btn-primary {
      width: 100%;
      color: #ffffff;
      background: linear-gradient(180deg, #38bdf8 0%, #0284c7 58%, #0369a1 100%);
      box-shadow: 0 10px 22px rgba(2, 132, 199, 0.36), inset 0 1px 0 rgba(255, 255, 255, 0.75);
    }

    .btn-ghost {
      flex: 1;
      color: var(--text);
      background: linear-gradient(180deg, rgba(255, 255, 255, 0.92) 0%, rgba(224, 242, 254, 0.72) 100%);
      box-shadow: 0 6px 16px rgba(14, 116, 144, 0.16), inset 0 1px 0 #fff;
    }

    .btn-step {
      width: 54px;
      color: var(--text);
      background: linear-gradient(180deg, rgba(255, 255, 255, 0.96) 0%, rgba(186, 230, 253, 0.78) 100%);
      font-size: 22px;
      box-shadow: 0 6px 16px rgba(14, 116, 144, 0.18), inset 0 1px 0 #fff;
    }

    .btn-download {
      flex: 1;
      color: #042f2e;
      background: linear-gradient(180deg, #bef264 0%, #34d399 58%, #059669 100%);
      box-shadow: 0 10px 22px rgba(16, 185, 129, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.85);
    }

    .btn-copy {
      width: 100%;
      color: #ffffff;
      background: linear-gradient(180deg, #2dd4bf 0%, #0d9488 60%, #0f766e 100%);
      box-shadow: 0 10px 22px rgba(13, 148, 136, 0.32), inset 0 1px 0 rgba(255, 255, 255, 0.8);
      margin-bottom: 8px;
    }

    .aero-btn:disabled {
      opacity: 0.5;
      cursor: not-allowed;
    }

    /* ═══════════════════════════════════════════════════════════
       CIRCULAR PROGRESS LOADER (FRUTIGER AERO - INSPIRED BY ID-1E3E-7-IMAGE.JPG)
       ═══════════════════════════════════════════════════════════ */
    .loader-container {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      margin: 14px 0 20px 0;
    }

    .circle-progress-wrapper {
      position: relative;
      width: 200px;
      height: 200px;
      display: flex;
      align-items: center;
      justify-content: center;
      border-radius: 50%;
      background: radial-gradient(circle, rgba(255, 255, 255, 0.95) 0%, rgba(224, 242, 254, 0.5) 75%, transparent 100%);
      box-shadow: 0 14px 35px rgba(14, 116, 144, 0.16), inset 0 2px 5px rgba(255, 255, 255, 0.95);
    }

    .circle-progress-wrapper svg {
      position: absolute;
      top: 0;
      left: 0;
      width: 100%;
      height: 100%;
      transform: rotate(-90deg);
    }

    .circle-bg {
      fill: none;
      stroke: rgba(186, 230, 253, 0.45);
      stroke-width: 5;
    }

    .circle-fill {
      fill: none;
      stroke: url(#progressGradient);
      stroke-width: 7;
      stroke-linecap: round;
      stroke-dasharray: 565.48; /* 2 * PI * 90 */
      stroke-dashoffset: 565.48;
      transition: stroke-dashoffset 0.4s cubic-bezier(0.4, 0, 0.2, 1);
    }

    .circle-inner-glass {
      position: absolute;
      width: 172px;
      height: 172px;
      border-radius: 50%;
      background: linear-gradient(135deg, rgba(255, 255, 255, 0.94) 0%, rgba(224, 242, 254, 0.4) 60%, rgba(56, 189, 248, 0.1) 100%);
      border: 1px solid rgba(255, 255, 255, 0.95);
      box-shadow: inset 0 4px 12px rgba(255, 255, 255, 0.95), 0 8px 24px rgba(14, 116, 144, 0.1);
      display: flex;
      align-items: center;
      justify-content: center;
      overflow: hidden;
    }

    .circle-inner-glass::before {
      content: "";
      position: absolute;
      top: 0;
      left: 0;
      right: 0;
      height: 48%;
      background: linear-gradient(180deg, rgba(255, 255, 255, 0.82) 0%, rgba(255, 255, 255, 0.05) 100%);
      border-radius: 50% 50% 50% 50% / 10% 10% 80% 80%;
      pointer-events: none;
    }

    .pct-display-box {
      display: flex;
      align-items: baseline;
      justify-content: center;
      font-family: "Segoe UI", ui-sans-serif, system-ui, sans-serif;
      color: #083344;
      text-shadow: 0 1px 0 rgba(255, 255, 255, 0.85);
      z-index: 2;
    }

    .pct-symbol {
      font-size: 26px;
      font-weight: 800;
      margin-right: 4px;
      opacity: 0.95;
    }

    .pct-number {
      font-size: 68px;
      font-weight: 800;
      line-height: 1;
      letter-spacing: -0.02em;
    }

    .loader-status-text {
      margin-top: 18px;
      font-size: 20px;
      font-weight: 800;
      color: #083344;
      text-align: center;
      letter-spacing: -0.01em;
      text-shadow: 0 1px 0 rgba(255, 255, 255, 0.85);
    }

    .loader-sub-text {
      margin-top: 6px;
      font-size: 13px;
      font-weight: 600;
      color: var(--muted);
      text-align: center;
    }

    .output-box {
      margin: 14px 0 12px;
      padding: 13px 15px;
      height: 132px;
      overflow: auto;
      overscroll-behavior: contain;
      touch-action: pan-y;
      background: rgba(255, 255, 255, 0.76);
      border: 1.5px solid rgba(255, 255, 255, 0.95);
      border-radius: 16px;
      font-size: 12px;
      line-height: 1.55;
      color: var(--text);
      box-shadow: inset 0 2px 8px rgba(14, 116, 144, 0.12);
    }

    .error-banner {
      margin-top: 12px;
      padding: 10px 14px;
      border-radius: 14px;
      border: 1.5px solid rgba(239, 68, 68, 0.55);
      background: rgba(254, 226, 226, 0.85);
      color: #991b1b;
      font-size: 13px;
      font-weight: 700;
    }

    .hidden {
      display: none !important;
    }
  </style>
</head>
<body>
  <div class="aurora-orb orb-1" aria-hidden="true"></div>
  <div class="aurora-orb orb-2" aria-hidden="true"></div>
  <canvas id="bubbleCanvas" aria-hidden="true"></canvas>

  <main class="viewport-lock">
    <section class="panel" aria-label="@deep_cpm Account COPY">
      <header class="panel-header">
        <div class="brand-row">
          <span class="pulse-dot" aria-hidden="true"></span>
          <h1 class="brand-title">@deep_cpm Account COPY</h1>
        </div>
        <div class="step-indicator" id="stepIndicator">STEP 1 / 3</div>
      </header>

      <!-- Step 1: Email -->
      <form class="step-form active" id="emailStep" autocomplete="off">
        <label class="field-label" for="emailInput">Source Account Email</label>
        <input
          id="emailInput"
          class="field-input"
          type="email"
          inputmode="email"
          placeholder="name@example.com"
          required
          autofocus
        >
        <button type="submit" class="aero-btn btn-primary">Continue</button>
      </form>

      <!-- Step 2: Password -->
      <form class="step-form" id="passwordStep" autocomplete="off">
        <div class="summary-chip" id="emailPreview"></div>
        <label class="field-label" for="passwordInput">Source Account Password</label>
        <input
          id="passwordInput"
          class="field-input"
          type="password"
          placeholder="Enter password"
          required
        >
        <div class="btn-row">
          <button type="button" class="aero-btn btn-ghost" id="backToEmailBtn">Back</button>
          <button type="submit" class="aero-btn btn-primary" style="flex:1;width:auto;">Next</button>
        </div>
      </form>

      <!-- Step 3: Quantity (1 - 20) -->
      <form class="step-form" id="countStep">
        <div class="summary-chip" id="credPreview"></div>
        <label class="field-label" for="countInput">How many copies do you want? (1 - 20)</label>
        <div class="stepper-row">
          <button type="button" class="aero-btn btn-step" id="decBtn" aria-label="Decrease">−</button>
          <input
            id="countInput"
            class="field-input count-input"
            type="number"
            min="1"
            max="20"
            value="1"
            required
          >
          <button type="button" class="aero-btn btn-step" id="incBtn" aria-label="Increase">+</button>
        </div>
        <div class="btn-row">
          <button type="button" class="aero-btn btn-ghost" id="backToPassBtn">Back</button>
          <button type="submit" class="aero-btn btn-primary" id="startBtn" style="flex:1;width:auto;">Start Copy</button>
        </div>
      </form>

      <!-- Step 4: Progress, Copy & TXT Download (Circular layout as requested) -->
      <section class="job-view" id="jobView" aria-live="polite">
        <div class="loader-container">
          <div class="circle-progress-wrapper">
            <svg viewBox="0 0 200 200">
              <defs>
                <linearGradient id="progressGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stop-color="#38bdf8" />
                  <stop offset="60%" stop-color="#2dd4bf" />
                  <stop offset="100%" stop-color="#a3e635" />
                </linearGradient>
              </defs>
              <circle class="circle-bg" cx="100" cy="100" r="90" />
              <circle class="circle-fill" id="progressCircle" cx="100" cy="100" r="90" />
            </svg>
            <div class="circle-inner-glass">
              <div class="pct-display-box">
                <span class="pct-symbol">%</span>
                <span class="pct-number" id="pctText">0</span>
              </div>
            </div>
          </div>
          <div class="loader-status-text" id="statusText">Hesaplar Kopyalanıyor...</div>
          <div class="loader-sub-text" id="subText">Kopyalanan: 0 / 1 Hesap</div>
        </div>

        <pre class="output-box" id="accountsBox"></pre>
        
        <button type="button" class="aero-btn btn-copy" id="copyAccountsBtn">Kopyala</button>
        <div class="btn-row">
          <a id="downloadLink" class="aero-btn btn-download hidden" href="#">Download .TXT</a>
          <button type="button" class="aero-btn btn-ghost" id="resetBtn">New Job</button>
        </div>
      </section>

      <div class="error-banner hidden" id="errorBanner" role="alert"></div>
    </section>
  </main>

  <script>
    (() => {
      const MIN_COUNT = 1;
      const MAX_COUNT = 20;

      // Ambient & click-burst Frutiger Aero bubbles
      const canvas = document.getElementById("bubbleCanvas");
      const ctx = canvas.getContext("2d");
      let ambientBubbles = [];
      let burstBubbles = [];

      function resizeCanvas() {
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.floor(window.innerWidth * dpr);
        canvas.height = Math.floor(window.innerHeight * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      }

      function createAmbientBubble(randomY = false) {
        const r = 10 + Math.random() * 34;
        return {
          x: Math.random() * window.innerWidth,
          y: randomY ? Math.random() * window.innerHeight : window.innerHeight + r + 10,
          r,
          vy: 0.45 + Math.random() * 1.15,
          drift: (Math.random() - 0.5) * 0.65,
          phase: Math.random() * Math.PI * 2,
          alpha: 0.25 + Math.random() * 0.38,
          hue: Math.random() > 0.72 ? "163, 230, 53" : "255, 255, 255",
        };
      }

      function initBubbles() {
        resizeCanvas();
        const count = Math.min(42, Math.max(18, Math.floor(window.innerWidth / 34)));
        ambientBubbles = Array.from({ length: count }, () => createAmbientBubble(true));
      }

      function spawnBubbleBurst(x, y, amount = 14) {
        for (let i = 0; i < amount; i++) {
          const angle = (Math.PI * 2 * i) / amount + (Math.random() - 0.5) * 0.45;
          const speed = 1.6 + Math.random() * 4.8;
          burstBubbles.push({
            x,
            y,
            vx: Math.cos(angle) * speed,
            vy: Math.sin(angle) * speed - 1.4,
            r: 4 + Math.random() * 11,
            life: 1,
            decay: 0.02 + Math.random() * 0.022,
            hue: Math.random() > 0.65 ? "125, 211, 252" : "163, 230, 53",
          });
        }
      }

      function drawBubble(x, y, r, alpha, rgb) {
        const grad = ctx.createRadialGradient(x - r * 0.32, y - r * 0.32, r * 0.08, x, y, r);
        grad.addColorStop(0, `rgba(255, 255, 255, ${Math.min(0.95, alpha * 1.35)})`);
        grad.addColorStop(0.55, `rgba(${rgb}, ${alpha * 0.35})`);
        grad.addColorStop(1, `rgba(56, 189, 248, ${alpha * 0.72})`);

        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fillStyle = grad;
        ctx.fill();
        ctx.lineWidth = 1.25;
        ctx.strokeStyle = `rgba(255, 255, 255, ${Math.min(0.95, alpha * 1.4)})`;
        ctx.stroke();

        ctx.beginPath();
        ctx.ellipse(x - r * 0.34, y - r * 0.34, r * 0.28, r * 0.14, -0.65, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(255, 255, 255, ${Math.min(0.9, alpha * 1.5)})`;
        ctx.fill();
      }

      function tickBubbles() {
        ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);

        for (let i = 0; i < ambientBubbles.length; i++) {
          const b = ambientBubbles[i];
          b.phase += 0.02;
          b.y -= b.vy;
          b.x += b.drift + Math.sin(b.phase) * 0.35;
          drawBubble(b.x, b.y, b.r, b.alpha, b.hue);
          if (b.y + b.r < -20) {
            ambientBubbles[i] = createAmbientBubble(false);
          }
        }

        for (let i = burstBubbles.length - 1; i >= 0; i--) {
          const p = burstBubbles[i];
          p.x += p.vx;
          p.y += p.vy;
          p.vy -= 0.04;
          p.vx *= 0.96;
          p.r *= 1.015;
          p.life -= p.decay;
          if (p.life <= 0) {
            burstBubbles.splice(i, 1);
            continue;
          }
          drawBubble(p.x, p.y, p.r, p.life * 0.85, p.hue);
        }

        requestAnimationFrame(tickBubbles);
      }

      window.addEventListener("resize", resizeCanvas);
      initBubbles();
      tickBubbles();

      document.addEventListener("pointerdown", (e) => {
        const isBtn = e.target.closest("button, a");
        spawnBubbleBurst(e.clientX, e.clientY, isBtn ? 18 : 7);
      });

      // Block pinch-zoom and gesture zoom
      document.addEventListener("gesturestart", (e) => e.preventDefault(), { passive: false });
      document.addEventListener("gesturechange", (e) => e.preventDefault(), { passive: false });
      document.addEventListener("gestureend", (e) => e.preventDefault(), { passive: false });

      let lastTouchEnd = 0;
      document.addEventListener("touchend", (e) => {
        const now = Date.now();
        if (now - lastTouchEnd <= 300) {
          e.preventDefault();
        }
        lastTouchEnd = now;
      }, { passive: false });

      document.addEventListener("wheel", (e) => {
        if (e.ctrlKey) {
          e.preventDefault();
        }
      }, { passive: false });

      const state = {
        email: "",
        password: "",
        count: 1,
        pollTimer: null,
      };

      const stepIndicator = document.getElementById("stepIndicator");
      const emailStep = document.getElementById("emailStep");
      const passwordStep = document.getElementById("passwordStep");
      const countStep = document.getElementById("countStep");
      const jobView = document.getElementById("jobView");

      const emailInput = document.getElementById("emailInput");
      const passwordInput = document.getElementById("passwordInput");
      const countInput = document.getElementById("countInput");

      const emailPreview = document.getElementById("emailPreview");
      const credPreview = document.getElementById("credPreview");

      const backToEmailBtn = document.getElementById("backToEmailBtn");
      const backToPassBtn = document.getElementById("backToPassBtn");
      const decBtn = document.getElementById("decBtn");
      const incBtn = document.getElementById("incBtn");
      const startBtn = document.getElementById("startBtn");
      const copyAccountsBtn = document.getElementById("copyAccountsBtn");
      const resetBtn = document.getElementById("resetBtn");

      const statusText = document.getElementById("statusText");
      const subText = document.getElementById("subText");
      const pctText = document.getElementById("pctText");
      const progressCircle = document.getElementById("progressCircle");
      const accountsBox = document.getElementById("accountsBox");
      const downloadLink = document.getElementById("downloadLink");
      const errorBanner = document.getElementById("errorBanner");

      function updateCircleProgress(pct) {
        pct = Math.min(100, Math.max(0, pct));
        pctText.textContent = pct;
        const radius = 90;
        const circumference = 2 * Math.PI * radius; // ~565.48
        const offset = circumference - (pct / 100) * circumference;
        progressCircle.style.strokeDashoffset = offset;
      }

      function showError(msg) {
        errorBanner.textContent = msg;
        errorBanner.classList.remove("hidden");
      }

      function clearError() {
        errorBanner.textContent = "";
        errorBanner.classList.add("hidden");
      }

      function setStep(step) {
        clearError();
        emailStep.classList.toggle("active", step === 1);
        passwordStep.classList.toggle("active", step === 2);
        countStep.classList.toggle("active", step === 3);
        jobView.classList.toggle("active", step === 4);

        if (step === 1) {
          stepIndicator.textContent = "STEP 1 / 3";
          emailInput.focus();
        } else if (step === 2) {
          stepIndicator.textContent = "STEP 2 / 3";
          emailPreview.textContent = `Account: ${state.email}`;
          passwordInput.focus();
        } else if (step === 3) {
          stepIndicator.textContent = "STEP 3 / 3";
          credPreview.textContent = `${state.email} • Password set`;
          countInput.focus();
        } else {
          stepIndicator.textContent = "RUNNING";
        }
      }

      function clampCount(val) {
        const n = Number.parseInt(val, 10);
        if (Number.isNaN(n)) return MIN_COUNT;
        return Math.min(MAX_COUNT, Math.max(MIN_COUNT, n));
      }

      emailStep.addEventListener("submit", (e) => {
        e.preventDefault();
        const val = emailInput.value.trim();
        if (!val) {
          showError("Please enter a valid email address.");
          return;
        }
        state.email = val;
        setStep(2);
      });

      passwordStep.addEventListener("submit", (e) => {
        e.preventDefault();
        const val = passwordInput.value;
        if (!val) {
          showError("Please enter the account password.");
          return;
        }
        state.password = val;
        setStep(3);
      });

      backToEmailBtn.addEventListener("click", () => setStep(1));
      backToPassBtn.addEventListener("click", () => setStep(2));

      decBtn.addEventListener("click", () => {
        countInput.value = String(clampCount(Number(countInput.value || 1) - 1));
      });

      incBtn.addEventListener("click", () => {
        countInput.value = String(clampCount(Number(countInput.value || 1) + 1));
      });

      countInput.addEventListener("change", () => {
        countInput.value = String(clampCount(countInput.value));
      });

      countStep.addEventListener("submit", async (e) => {
        e.preventDefault();
        clearInterval(state.pollTimer);
        state.count = clampCount(countInput.value);
        countInput.value = String(state.count);

        startBtn.disabled = true;
        downloadLink.classList.add("hidden");
        accountsBox.textContent = "";
        updateCircleProgress(0);
        statusText.textContent = "Hesaplar Kopyalanıyor...";
        subText.textContent = `Kopyalanan: 0 / ${state.count} Hesap`;
        setStep(4);

        try {
          const res = await fetch("/api/clone/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              email: state.email,
              password: state.password,
              count: state.count,
            }),
          });
          const data = await res.json();
          if (!res.ok || !data.job_id) {
            startBtn.disabled = false;
            stepIndicator.textContent = "ERROR";
            showError(data.error || "Failed to start copy job.");
            return;
          }
          state.pollTimer = setInterval(() => pollJob(data.job_id), 1200);
          pollJob(data.job_id);
        } catch (err) {
          startBtn.disabled = false;
          stepIndicator.textContent = "ERROR";
          showError(`Network error: ${err}`);
        }
      });

      async function pollJob(jobId) {
        try {
          const res = await fetch(`/api/clone/status/${jobId}`);
          if (!res.ok) return;
          const job = await res.json();

          const total = job.total || 1;
          const done = job.done || 0;
          const pct = Math.min(100, Math.round((done / total) * 100));
          updateCircleProgress(pct);

          if (Array.isArray(job.accounts) && job.accounts.length > 0) {
            accountsBox.textContent = job.accounts.map((a) => `${a.email}:${a.password}`).join("\n");
          }

          if (job.status === "running") {
            statusText.textContent = "Hesaplar Kopyalanıyor...";
            subText.textContent = `Kopyalanan: ${job.success} / ${total} Hesap`;
          } else if (job.status === "completed") {
            clearInterval(state.pollTimer);
            startBtn.disabled = false;
            stepIndicator.textContent = "DONE";
            updateCircleProgress(100);
            statusText.textContent = "Kopyalama Tamamlandı!";
            subText.textContent = `Başarılı: ${job.success} / ${total} Hesap`;
            if (job.success > 0) {
              downloadLink.href = `/api/clone/download/${jobId}`;
              downloadLink.classList.remove("hidden");
            }
          } else if (job.status === "failed") {
            clearInterval(state.pollTimer);
            startBtn.disabled = false;
            stepIndicator.textContent = "FAILED";
            statusText.textContent = "Kopyalama Başarısız.";
            subText.textContent = "Hata oluştu.";
            showError(job.error || "Bilinmeyen hata.");
          }
        } catch (_) {}
      }

      copyAccountsBtn.addEventListener("click", async () => {
        const text = accountsBox.textContent || "";
        if (!text.trim()) return;
        try {
          await navigator.clipboard.writeText(text);
          copyAccountsBtn.textContent = "Kopyalandı ✔";
          setTimeout(() => { copyAccountsBtn.textContent = "Kopyala"; }, 1400);
        } catch (_) {
          const ta = document.createElement("textarea");
          ta.value = text;
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          document.body.removeChild(ta);
          copyAccountsBtn.textContent = "Kopyalandı ✔";
          setTimeout(() => { copyAccountsBtn.textContent = "Kopyala"; }, 1400);
        }
      });

      resetBtn.addEventListener("click", () => {
        clearInterval(state.pollTimer);
        startBtn.disabled = false;
        passwordInput.value = "";
        countInput.value = "1";
        downloadLink.classList.add("hidden");
        setStep(1);
      });
    })();
  </script>
</body>
</html>
"""

# ═══════════════════════════════════════════════════════════
# FLASK APP & BACKGROUND JOBS
# ═══════════════════════════════════════════════════════════

app = Flask(__name__)
JOBS = {}
JOBS_LOCK = threading.Lock()

def _run_clone_job(job_id, src_email, src_pass, count):
    def update_job(**kwargs):
        with JOBS_LOCK:
            JOBS[job_id].update(kwargs)

    try:
        lg = _clone_client.login(src_email, src_pass)
        if not lg.get("ok"):
            update_job(status="failed", error=f"Login failed: {lg.get('message')}")
            return

        src_uid = lg.get("firebase_uid", "")
        src_token = lg.get("auth", "")
        cars_res = cpm1_fetch_cars_v2(src_token)
        if not cars_res.get("success") or not cars_res.get("cars"):
            update_job(status="failed", error="Could not fetch cars from source account.")
            return

        source_cars = cars_res["cars"]
        accounts = []

        for i in range(count):
            stamp = int(time.time() * 1000)
            rand_part = random.randint(100000, 999999)
            new_email = f"clone{stamp}_{i}_{rand_part}@gmail.com"
            new_password = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(12))
            new_name = f"Clone_{i + 1}_{rand_part}"

            try:
                c_res = _clone_client.create_account(new_email, new_password, new_name)
                if c_res.get("ok"):
                    n_lg = _clone_client.login(new_email, new_password)
                    if n_lg.get("ok"):
                        n_uid = n_lg.get("firebase_uid", "")
                        n_token = n_lg.get("auth", "")
                        cpm_id = cpm1_generate_random_cpm_id()

                        prepared = []
                        for car in source_cars:
                            try:
                                c2 = json.loads(json.dumps(car))
                                if src_uid:
                                    c2 = cpm1_replace_uid_in_value(c2, src_uid, n_uid)
                                prepared.append(cpm1_prepare_car(c2, cpm_id))
                            except Exception:
                                pass

                        for car in prepared:
                            cpm1_save_car_encrypted_v2(n_token, car, n_uid, 1)

                        entries = cpm1_build_car_entries(prepared, cpm_id)
                        cpm1_save_car_status(n_token, n_uid, entries)

                        accounts.append({"email": new_email, "password": new_password})
            except Exception:
                pass

            update_job(done=i + 1, success=len(accounts), accounts=list(accounts))

        update_job(status="completed", done=count, success=len(accounts), accounts=accounts)
    except Exception as e:
        update_job(status="failed", error=str(e))

@app.route("/")
def index():
    return render_template_string(INDEX_HTML)

@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok"}), 200

@app.route("/api/clone/start", methods=["POST"])
def api_clone_start():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""
    try:
        count = int(data.get("count", MIN_CLONE_PER_JOB))
    except Exception:
        return jsonify({"error": "Invalid copy count."}), 400

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400
    if count < MIN_CLONE_PER_JOB or count > MAX_CLONE_PER_JOB:
        return jsonify({"error": f"Count must be between {MIN_CLONE_PER_JOB} and {MAX_CLONE_PER_JOB}."}), 400

    job_id = str(uuid.uuid4())
    with JOBS_LOCK:
        JOBS[job_id] = {
            "status": "running",
            "total": count,
            "done": 0,
            "success": 0,
            "accounts": [],
            "error": None,
            "created_at": int(time.time()),
        }

    threading.Thread(target=_run_clone_job, args=(job_id, email, password, count), daemon=True).start()
    return jsonify({"job_id": job_id})

@app.route("/api/clone/status/<job_id>")
def api_clone_status(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return jsonify({"error": "Job not found."}), 404
        return jsonify(job)

@app.route("/api/clone/download/<job_id>")
def api_clone_download(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return "Job not found.", 404
        lines = [f"{a['email']}:{a['password']}" for a in job.get("accounts", [])]

    content = "\n".join(lines) + ("\n" if lines else "")
    return Response(
        io.BytesIO(content.encode("utf-8")).getvalue(),
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=deep_cpm_clone_{job_id[:8]}.txt"},
    )

if __name__ == "__main__":
    print("=" * 60)
    print(f"  @deep_cpm Account COPY - Flask Panel: http://127.0.0.1:{PORT}")
    print("=" * 60)
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
