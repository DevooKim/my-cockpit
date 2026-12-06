#!/usr/bin/env python3
"""아이폰 등 tailnet의 다른 기기에서 이 맥을 조작한다: Spotify 핸드오프, 미디어, 볼륨, 화면.

사용법:
  mac_control.py setup <client_id>   client id 저장 + Spotify 로그인
  mac_control.py auth                Spotify 로그인만 다시
  mac_control.py transfer            지금 바로 이 맥으로 재생 전환
  mac_control.py serve               대시보드와 제어 API 서버 실행
  mac_control.py install             로그인 시 자동 실행되도록 launchd 등록
  mac_control.py uninstall           launchd 등록 해제
"""

import base64
import ctypes
import hashlib
import ipaddress
import json
import os
import plistlib
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "mac-control"
CONFIG_FILE = CONFIG_DIR / "config.json"
TOKEN_FILE = CONFIG_DIR / "tokens.json"

REDIRECT_URI = "http://127.0.0.1:8888/callback"
SCOPES = "user-read-playback-state user-modify-playback-state"
ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"

LABEL = "local.mac-control"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG = Path.home() / "Library" / "Logs" / "mac-control.log"

DEFAULT_PORT = 8765
TAILNET = ipaddress.ip_network("100.64.0.0/10")

_token_lock = threading.Lock()
_access = {"token": None, "expires": 0.0}


class HandoffError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code  # 페이지가 구분해서 처리해야 하는 오류에만 붙인다


# ---------- 설정 / 토큰 저장 ----------

def _read(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def _write(path, data):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def load_config():
    cfg = _read(CONFIG_FILE)
    if not cfg.get("client_id"):
        raise HandoffError("client_id가 없습니다. `mac_control.py setup <client_id>`를 먼저 실행하세요.")
    return cfg


# ---------- Spotify 인증 (Authorization Code + PKCE) ----------

def _post_token(params):
    req = urllib.request.Request(
        f"{ACCOUNTS}/api/token",
        data=urllib.parse.urlencode(params).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            return json.load(res)
    except urllib.error.HTTPError as e:
        raise HandoffError(f"토큰 요청 실패 ({e.code}): {e.read().decode(errors='replace')}")


def auth():
    cfg = load_config()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path != "/callback":
                self.send_error(404)
                return
            q = urllib.parse.parse_qs(url.query)
            if q.get("state", [""])[0] != state:
                result["error"] = "state 불일치"
            elif "error" in q:
                result["error"] = q["error"][0]
            else:
                result["code"] = q.get("code", [""])[0]
            body = "로그인 완료. 이 창은 닫아도 됩니다." if "code" in result else f"실패: {result.get('error')}"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 8888), Callback)
    url = f"{ACCOUNTS}/authorize?" + urllib.parse.urlencode({
        "client_id": cfg["client_id"],
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "state": state,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
    })
    print("브라우저에서 Spotify 권한을 허용하세요. 창이 안 열리면 아래 주소를 직접 여세요:\n" + url)
    webbrowser.open(url)

    server.timeout = 1
    deadline = time.time() + 300
    while not result and time.time() < deadline:
        server.handle_request()
    server.server_close()

    if "code" not in result:
        raise HandoffError(f"로그인 실패: {result.get('error', '시간 초과')}")

    tok = _post_token({
        "grant_type": "authorization_code",
        "code": result["code"],
        "redirect_uri": REDIRECT_URI,
        "client_id": cfg["client_id"],
        "code_verifier": verifier,
    })
    _write(TOKEN_FILE, {"refresh_token": tok["refresh_token"]})
    print("로그인 완료.")


def access_token():
    with _token_lock:
        if _access["token"] and time.time() < _access["expires"] - 60:
            return _access["token"]
        cfg = load_config()
        refresh = _read(TOKEN_FILE).get("refresh_token")
        if not refresh:
            raise HandoffError("Spotify 로그인이 필요합니다. `mac_control.py auth`를 실행하세요.")
        tok = _post_token({
            "grant_type": "refresh_token",
            "refresh_token": refresh,
            "client_id": cfg["client_id"],
        })
        # PKCE는 refresh token이 갱신될 수 있으므로 새 값이 오면 저장한다.
        if tok.get("refresh_token") and tok["refresh_token"] != refresh:
            _write(TOKEN_FILE, {"refresh_token": tok["refresh_token"]})
        _access["token"] = tok["access_token"]
        _access["expires"] = time.time() + tok.get("expires_in", 3600)
        return _access["token"]


# ---------- Spotify Web API ----------

def api(method, path, body=None):
    """(status, json 또는 None)을 돌려준다."""
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {access_token()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as res:
            raw = res.read()
            status = res.status
    except urllib.error.HTTPError as e:
        raw = e.read()
        status = e.code
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def _api_error(status, data, what):
    reason = ""
    if isinstance(data, dict):
        err = data.get("error")
        reason = err.get("message", "") if isinstance(err, dict) else str(err or "")
    if status == 403 and "premium" in reason.lower():
        return HandoffError("Spotify Premium 계정이 필요합니다.")
    return HandoffError(f"{what} 실패 ({status}) {reason}".strip())


def find_this_mac(cfg, wait=20):
    wanted = cfg.get("device_name") or subprocess.run(
        ["scutil", "--get", "ComputerName"], capture_output=True, text=True
    ).stdout.strip()
    deadline = time.time() + wait
    seen = []
    while True:
        status, data = api("GET", "/me/player/devices")
        if status != 200:
            raise _api_error(status, data, "기기 목록 조회")
        devices = data.get("devices", [])
        seen = [d["name"] for d in devices]
        for d in devices:
            if d["name"] == wanted and not d.get("is_restricted"):
                return d
        computers = [d for d in devices if d["type"] == "Computer" and not d.get("is_restricted")]
        if not cfg.get("device_name") and len(computers) == 1:
            return computers[0]
        if time.time() >= deadline:
            raise HandoffError(f"맥의 Spotify를 찾지 못했습니다. 찾는 이름: {wanted!r}, 보이는 기기: {seen}")
        time.sleep(1)


def open_spotify_quietly():
    """맥의 Spotify가 꺼져 있을 때만 켠다. 창을 앞으로 내지 않고(-g) 숨긴 채로(-j) 연다.

    이미 켜져 있는 Spotify에 open을 보내면 -g를 줘도 창이 앞으로 나오므로, 그때는 건드리지 않는다.
    """
    if subprocess.run(["pgrep", "-x", "Spotify"], capture_output=True).returncode != 0:
        subprocess.run(["open", "-g", "-j", "-a", "Spotify"], check=False)


def was_playing():
    """기기를 옮기기 전의 재생 상태. 옮긴 뒤에도 그대로 유지하는 데 쓴다."""
    status, data = api("GET", "/me/player")
    return bool(status == 200 and data and data.get("is_playing"))


def transfer():
    """다른 기기의 재생을 이 맥으로 가져온다. 재생 중이면 재생, 멈춰 있으면 멈춘 채로 옮긴다."""
    cfg = load_config()
    open_spotify_quietly()
    device = find_this_mac(cfg)

    playing = was_playing()
    status, data = api("PUT", "/me/player", {"device_ids": [device["id"]], "play": playing})
    if status == 404:
        # 어느 기기에도 재생 세션이 없다. 옮길 것이 없으므로 맥의 Spotify만 켜 둔다.
        return "재생 중인 항목이 없습니다. 맥의 Spotify를 열어 두었습니다."
    if status not in (200, 202, 204):
        raise _api_error(status, data, "재생 전환")

    time.sleep(1.5)
    status, data = api("GET", "/me/player")
    item = (data or {}).get("item") if status == 200 else None
    suffix = "" if playing else " (일시 정지)"
    if item:
        artists = ", ".join(a["name"] for a in item.get("artists", []))
        return (f"{item['name']} — {artists}" if artists else item["name"]) + suffix
    return f"{device['name']}(으)로 전환했습니다.{suffix}"


def play():
    """재생. 재생 세션이 없으면 이 맥의 Spotify에서 마지막 곡을 이어서 튼다."""
    status, data = api("PUT", "/me/player/play")
    if status == 404:
        open_spotify_quietly()
        device = find_this_mac(load_config())
        status, data = api("PUT", "/me/player/play?device_id=" + urllib.parse.quote(device["id"]))
    if status not in (200, 202, 204):
        raise _api_error(status, data, "재생")


# ---------- 맥 / Spotify 제어 (대시보드용) ----------

NO_DEVICE = "재생 중인 기기가 없습니다. 핸드오프를 먼저 눌러 주세요."


def _osascript(script):
    res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10)
    if res.returncode != 0:
        raise HandoffError(res.stderr.strip() or "osascript 실패")
    return res.stdout.strip()


def system_state():
    # 예: "output volume:30, input volume:100, alert volume:51, output muted:false"
    parts = dict(p.strip().split(":", 1) for p in _osascript("get volume settings").split(","))
    volume = parts.get("output volume", "")
    return {
        # 볼륨 조절이 안 되는 출력 장치(HDMI 등)에서는 숫자가 아니라 missing value가 온다.
        "volume": int(volume) if volume.isdigit() else None,
        "muted": parts.get("output muted") == "true",
        "display_on": display_on(),
    }


_core_graphics = None


def display_on():
    """주 디스플레이가 켜져 있는지. 알 수 없으면 None."""
    global _core_graphics
    try:
        if _core_graphics is None:
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            cg.CGMainDisplayID.restype = ctypes.c_uint32
            cg.CGDisplayIsAsleep.argtypes = [ctypes.c_uint32]
            cg.CGDisplayIsAsleep.restype = ctypes.c_int
            _core_graphics = cg
        return not _core_graphics.CGDisplayIsAsleep(_core_graphics.CGMainDisplayID())
    except OSError:
        return None


def _percent(body):
    value = body.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
        raise HandoffError("value는 0~100 사이 숫자여야 합니다.")
    return int(round(value))


def set_system_volume(body):
    _osascript(f"set volume output volume {_percent(body)}")


def set_system_mute(body):
    _osascript("set volume with output muted" if body.get("muted") else "set volume without output muted")


def spotify_state():
    status, data = api("GET", "/me/player")
    if status == 204 or (status == 200 and not data):
        return {"active": False}
    if status != 200:
        raise _api_error(status, data, "재생 상태 조회")
    item = data.get("item") or {}
    images = (item.get("album") or {}).get("images") or []
    device = data.get("device") or {}
    return {
        "active": True,
        "playing": bool(data.get("is_playing")),
        "title": item.get("name"),
        "artist": ", ".join(a["name"] for a in item.get("artists", [])),
        "art": images[min(1, len(images) - 1)]["url"] if images else None,
        "device": device.get("name"),
        "on_mac": device.get("type") == "Computer",
        "volume": device.get("volume_percent"),
        # 재생 위치와 곡 길이(초)
        "progress": (data.get("progress_ms") or 0) / 1000,
        "duration": (item.get("duration_ms") or 0) / 1000,
    }


def _spotify_command(method, path, what):
    status, data = api(method, path)
    if status == 404:
        raise HandoffError(NO_DEVICE)
    if status not in (200, 202, 204):
        raise _api_error(status, data, what)


MEDIA_RB = Path(__file__).resolve().parent / "media.rb"
MEDIA_COMMANDS = {"toggle": 2, "next": 4, "previous": 5}
BUNDLE_ID = re.compile(r"[\w.-]+")


def _media(*args):
    """media.rb로 맥의 재생 앱들을 조회·조작한다. 시스템 Ruby여야 macOS가 접근을 허용한다."""
    try:
        res = subprocess.run(["/usr/bin/ruby", str(MEDIA_RB), *args], capture_output=True, text=True, timeout=8)
    except subprocess.TimeoutExpired:
        raise HandoffError("미디어 조회 응답 없음")
    if res.returncode != 0:
        raise HandoffError(f"미디어 {args[0]} 실패: {(res.stderr.strip().splitlines() or [''])[0]}")
    try:
        return json.loads(res.stdout)
    except ValueError:
        raise HandoffError("미디어 조회 결과를 읽지 못했습니다.")


def media_state():
    """맥에서 미디어를 재생하고 있는 앱 전부(Spotify, 브라우저 영상 등). 실패하면 빈 목록."""
    try:
        items = _media("list")
    except HandoffError:
        return []
    for item in items:
        # 그림이 바뀔 때만 페이지가 다시 받아 가도록 항목이 바뀌면 달라지는 값을 주소에 넣는다.
        key = hashlib.md5(f"{item.get('title')}|{item.get('artist')}".encode()).hexdigest()[:12]
        has_art = item.pop("art", False)
        item["art"] = f"/api/media/art?b={urllib.parse.quote(item['bundle'])}&k={key}" if has_art else None
    return [item for item in items if item.get("title")]


def media_art(bundle):
    if not BUNDLE_ID.fullmatch(bundle or ""):
        return None
    art = _media("art", bundle)
    return base64.b64decode(art["data"]) if art else None


SPOTIFY_BUNDLE = "com.spotify.client"


# ---------- YouTube 이어 보기 ----------
# 어느 기기에서든 마지막으로 보던 YouTube 영상을 이어 본다. '마지막 영상'은 YouTube 계정의 시청 기록에서
# 가져오므로 아이폰 앱에서 본 것도 잡힌다. 기록과 맥 쪽 탭은 Aside CLI로 읽어서 Aside 브라우저가 필요하다.

ASIDE_BUNDLE = "at.studio.AsideBrowser"
ASIDE_PATHS = (str(Path.home() / ".local/bin/aside"), "/opt/homebrew/bin/aside", "/usr/local/bin/aside")
YOUTUBE_ID = re.compile(r"[\w-]{6,20}")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
_youtube_ids = {}  # 영상 제목 -> (영상 ID 또는 None, 조회한 시각)


def _aside(code):
    """Aside 브라우저 안에서 자바스크립트를 실행하고, console.log로 찍은 JSON을 돌려준다."""
    exe = shutil.which("aside") or next((p for p in ASIDE_PATHS if os.path.exists(p)), None)
    if not exe:
        raise HandoffError("aside 명령을 찾지 못했습니다.")
    try:
        res = subprocess.run([exe, "repl", "--json", code], capture_output=True, text=True, timeout=20)
        run = json.loads(res.stdout)["run"]
        if run.get("error"):
            raise HandoffError(f"Aside 실행 오류: {run['error']}")
        lines = "".join(c.get("text", "") for c in run["content"]).strip().splitlines()
        return json.loads(lines[-1])
    except (subprocess.TimeoutExpired, ValueError, KeyError, IndexError):
        raise HandoffError("Aside 브라우저에서 응답을 받지 못했습니다.")


def _youtube_id_from_url(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or (parts.hostname or "") not in YOUTUBE_HOSTS:
        return None
    if parts.hostname == "youtu.be":
        candidate = parts.path.strip("/").split("/")[0]
    elif parts.path == "/watch":
        candidate = urllib.parse.parse_qs(parts.query).get("v", [""])[0]
    else:  # /shorts/ID, /live/ID, /embed/ID
        segments = parts.path.strip("/").split("/")
        candidate = segments[1] if len(segments) == 2 and segments[0] in ("shorts", "live", "embed") else ""
    return candidate if YOUTUBE_ID.fullmatch(candidate) else None


def youtube_id_for(title):
    """재생 중인 영상 제목으로 Aside 탭을 찾아 영상 ID를 알아낸다. 제목이 바뀔 때만 브라우저에 묻는다."""
    cached = _youtube_ids.get(title)
    if cached and (cached[0] or time.time() - cached[1] < 60):
        return cached[0]
    found = None
    try:
        tabs = _aside(
            "const t = await listBrowserTabs();"
            "console.log(JSON.stringify(t.map(x => ({ title: x.title, url: x.url }))))"
        )
        # 탭 제목은 연속된 공백이 하나로 줄어 있으므로 공백을 맞춰서 비교한다.
        wanted = " ".join(title.split())
        for tab in tabs:
            if wanted in " ".join((tab.get("title") or "").split()):
                found = _youtube_id_from_url(tab.get("url") or "")
                if found:
                    break
    except HandoffError:
        pass
    if len(_youtube_ids) > 50:
        _youtube_ids.clear()
    _youtube_ids[title] = (found, time.time())
    return found


def youtube_pause(body):
    """아이폰으로 넘긴 뒤 맥 브라우저의 그 영상을 멈춘다."""
    video = body.get("id")
    if not isinstance(video, str) or not YOUTUBE_ID.fullmatch(video):
        raise HandoffError("잘못된 영상 ID입니다.")
    _aside(
        f'const tabs = (await listBrowserTabs()).filter(t => t.url.includes("v={video}"));'
        "for (const t of tabs) { await attachBrowserTab(t.targetId);"
        ' await page.evaluate(() => { const v = document.querySelector("video"); if (v) v.pause(); }); }'
        "console.log(JSON.stringify(tabs.length))"
    )


def youtube_command(video, name):
    """Aside 브라우저의 YouTube 탭을 직접 조작한다. macOS의 재생 대상이 어느 앱이든 통한다."""
    _aside(
        f'const tabs = (await listBrowserTabs()).filter(t => t.url.includes("v={video}"));'
        f'const command = "{name}"; const pages = []; let playing = null;'
        "for (const t of tabs) { await attachBrowserTab(t.targetId); pages.push(page);"
        ' if (await page.evaluate(() => { const v = document.querySelector("video"); return !!v && !v.paused; }))'
        " playing = playing || page; }"
        "const target = playing || pages[0];"
        'if (command === "toggle") {'
        '  if (playing) { for (const p of pages) await p.evaluate(() => document.querySelector("video")?.pause()); }'
        '  else if (target) await target.evaluate(() => document.querySelector("video")?.play());'
        '} else if (target) await target.evaluate(next => {'
        # 다음: 플레이어의 다음 버튼. 이전: 재생목록이면 이전 영상, 아니면 처음부터 다시.
        '  const button = document.querySelector(next ? ".ytp-next-button" : ".ytp-prev-button");'
        "  if (button && button.offsetParent) button.click();"
        '  else if (!next) { const v = document.querySelector("video"); if (v) v.currentTime = 0; }'
        '}, command === "next");'
        "console.log(JSON.stringify(tabs.length))"
    )


YOUTUBE_HISTORY_JS = Path(__file__).resolve().parent / "youtube_history.js"
_youtube_last = {"value": None, "at": 0.0}


def _clock_seconds(text):
    """'21:13'이나 '1:02:03' 같은 길이 표기를 초로 바꾼다."""
    try:
        seconds = 0
        for part in text.split(":"):
            seconds = seconds * 60 + int(part)
        return seconds
    except (AttributeError, ValueError):
        return 0


def youtube_last(fresh=False):
    """마지막으로 보던 YouTube 영상. 맥에서 지금 재생 중이면 그 영상과 정확한 위치, 아니면 시청 기록의 최신 항목."""
    for item in media_state():
        if item["bundle"] == ASIDE_BUNDLE and item.get("playing"):
            video = youtube_id_for(item["title"])
            if video:
                return {
                    "id": video, "title": item["title"], "channel": item.get("artist"),
                    "t": int(item.get("elapsed") or 0), "where": "맥에서 재생 중",
                }
    if not fresh and time.time() - _youtube_last["at"] < 20:
        return _youtube_last["value"]
    last = _aside(YOUTUBE_HISTORY_JS.read_text())
    if last and YOUTUBE_ID.fullmatch(last.get("id") or ""):
        length = _clock_seconds(last.get("length"))
        percent = last.get("percent") or 0
        last = {
            "id": last["id"], "title": last.get("title"), "channel": last.get("channel"),
            # 기록에는 진행률(1% 단위)만 있어서 위치는 근삿값이다. 거의 다 본 영상은 처음부터 튼다.
            "t": int(length * percent / 100) if percent < 95 else 0,
            "where": f"{percent}% 시청" + (f" · {last['length']}" if last.get("length") else ""),
        }
    else:
        last = None
    _youtube_last.update(value=last, at=time.time())
    return last


def youtube_continue_url(body, client_ip):
    """단축어용: 마지막으로 보던 영상을 '단축어를 실행한 기기'에서 이어 볼 주소를 돌려준다.

    맥이면 브라우저용 주소, 아이폰이면 YouTube 앱을 여는 주소다. 아이폰으로 넘길 때는 맥의 영상을 멈춘다.
    """
    last = youtube_last(fresh=True)
    if not last:
        raise HandoffError("마지막으로 본 영상을 찾지 못했습니다.")
    # 단축어가 기기 종류를 알려 준다. 못 받으면 요청이 이 맥에서 왔는지로 판단한다.
    device = body.get("device")
    if isinstance(device, str) and device.strip():
        on_mac = "mac" in device.lower()
    else:
        ip = ipaddress.ip_address(client_ip)
        on_mac = ip.is_loopback or str(ip) in tailscale_self()[1]
    query = f"v={last['id']}" + (f"&t={last['t']}s" if last.get("t") else "")
    if on_mac:
        return "https://www.youtube.com/watch?" + query
    try:
        youtube_pause({"id": last["id"]})
    except HandoffError:
        pass  # 맥 영상을 못 멈춰도 아이폰에서 여는 것은 진행한다
    return "youtube://www.youtube.com/watch?" + query


def youtube_continue_on_mac(body):
    """마지막으로 보던 영상을 맥에서 이어 본다. 이미 열려 있는 탭이 있으면 그 탭을 재생한다."""
    video, start = body.get("id"), body.get("t")
    if not isinstance(video, str) or not YOUTUBE_ID.fullmatch(video):
        raise HandoffError("잘못된 영상 ID입니다.")
    start = int(start) if isinstance(start, (int, float)) and not isinstance(start, bool) and start > 0 else 0
    tabs = _aside(
        f'const tabs = (await listBrowserTabs()).filter(t => t.url.includes("v={video}"));'
        "if (tabs.length) { await attachBrowserTab(tabs[0].targetId);"
        ' await page.evaluate(start => { const v = document.querySelector("video"); if (!v) return;'
        "   if (start && Math.abs(v.currentTime - start) > 15) v.currentTime = start; v.play(); }, "
        f"{start}); }}"
        "console.log(JSON.stringify(tabs.length))"
    )
    if not tabs:
        subprocess.run(["open", f"https://www.youtube.com/watch?v={video}" + (f"&t={start}s" if start else "")], check=False)
    _youtube_last["at"] = 0.0


# ---------- Netflix 이어 보기 ----------

NETFLIX_CONTINUE_JS = Path(__file__).resolve().parent / "netflix_continue.js"
NETFLIX_ID = re.compile(r"[1-9][0-9]{0,15}")
_netflix_last = {"value": None, "at": 0.0}
_netflix_lock = threading.Lock()


def netflix_last():
    with _netflix_lock:
        if _netflix_last["at"] and time.monotonic() - _netflix_last["at"] < 45:
            return _netflix_last["value"]
        last = _aside(NETFLIX_CONTINUE_JS.read_text())
        if last is not None:
            if (not isinstance(last, dict) or not isinstance(last.get("id"), str)
                    or not NETFLIX_ID.fullmatch(last["id"]) or not isinstance(last.get("title"), str)):
                raise HandoffError("Netflix 이어 보기 정보를 읽지 못했습니다.")
            last = {"id": last["id"], "title": last["title"]}
        _netflix_last.update(value=last, at=time.monotonic())
        return last


def _open_in_browser(bundle, url):
    res = subprocess.run(["open", "-b", bundle, url], capture_output=True, timeout=8)
    if res.returncode != 0:
        raise HandoffError("맥의 브라우저에서 페이지를 열지 못했습니다.")


def netflix_continue_on_mac(body):
    video = body.get("id")
    if not isinstance(video, str) or not NETFLIX_ID.fullmatch(video):
        raise HandoffError("잘못된 Netflix 영상 ID입니다.")
    _open_in_browser("com.apple.Safari", f"https://www.netflix.com/watch/{video}")


def media_command(body):
    """재생 앱 하나에 재생·일시 정지/다음/이전 명령을 보낸다.

    macOS는 명령을 '지금 재생 중'으로 잡은 앱 하나에만 전달한다. 다른 앱을 겨냥해 보내도 그 앱이
    반응해 버리므로, 대상이 그 앱일 때만 보낸다. Spotify는 예외로, 맥이 재생 기기면 Spotify API로 조작한다.
    """
    bundle, name = body.get("bundle"), body.get("command")
    if not isinstance(bundle, str) or not BUNDLE_ID.fullmatch(bundle) or name not in MEDIA_COMMANDS:
        raise HandoffError("잘못된 미디어 명령입니다.")
    items = _media("list")
    if bundle == ASIDE_BUNDLE:
        # Aside의 YouTube 영상은 브라우저를 직접 조작한다.
        title = next((item.get("title") for item in items if item["bundle"] == bundle), None)
        video = youtube_id_for(title) if title else None
        if video:
            youtube_command(video, name)
            return
    if any(item["bundle"] == bundle and item.get("active") for item in items):
        _media("send", bundle, str(MEDIA_COMMANDS[name]))
        return
    if bundle == SPOTIFY_BUNDLE:
        spotify = spotify_state()
        if spotify.get("active") and spotify.get("on_mac"):
            if name == "toggle":
                _spotify_command("PUT", "/me/player/pause", "일시 정지") if spotify["playing"] else play()
            else:
                _spotify_command("POST", f"/me/player/{name}", "곡 넘기기")
            return
    raise HandoffError("지금은 이 앱을 조작할 수 없습니다. macOS가 다른 앱을 재생 대상으로 잡고 있습니다.")


# ---------- KVM 스위치 ----------
# KVM 스위치가 이 맥 쪽에 있으면 키보드·마우스가 USB 장치로 보이고, 다른 기기 쪽으로 넘기면 사라진다.
# 그 유무로 스위치가 어디에 가 있는지 짐작한다.

def kvm_state():
    """KVM 스위치가 이 맥에 연결돼 있는지. 판단할 수 없으면 here가 None이다.

    기본은 USB 키보드·마우스가 하나라도 보이면 '이 맥'으로 본다. 맥에 늘 꽂혀 있는 키보드가 따로 있으면
    설정 파일의 kvm_devices에 스위치를 따라다니는 장치 이름을 적는다: {"kvm_devices": ["키보드 이름"]}
    다른 기기의 이름은 kvm_other_name으로 정한다 (기본 "다른 기기").
    """
    cfg = _read(CONFIG_FILE)
    other = cfg.get("kvm_other_name") or "다른 기기"
    try:
        out = subprocess.run(["hidutil", "list"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {"here": None, "other": other, "devices": []}
    inputs, everything = set(), set()
    for line in out.partition("Devices:")[2].splitlines()[1:]:
        parts = line.split(None, 8)
        if len(parts) < 9 or parts[6] != "USB":
            continue
        product = parts[8].rsplit(None, 2)[0].strip()
        everything.add(product)
        if parts[3] == "1" and parts[4] in ("2", "6"):   # 일반 데스크톱 장치의 마우스(2)·키보드(6)
            inputs.add(product)
    wanted = cfg.get("kvm_devices")
    found = sorted(everything & set(wanted)) if wanted else sorted(inputs)
    return {"here": bool(found), "other": other, "devices": found}


def full_state():
    state = {"system": system_state(), "media": media_state(), "version": web_version(), "kvm": kvm_state()}
    try:
        state["spotify"] = spotify_state()
    except HandoffError as e:
        state["spotify"] = {"active": False, "error": str(e)}
    spotify_on_mac = bool(state["spotify"].get("active") and state["spotify"].get("on_mac"))
    for item in state["media"]:
        # 페이지는 이 값으로 카드의 조작 버튼을 켜고 끈다. media_command와 같은 기준이다.
        item["controllable"] = bool(item.get("active")) or (item["bundle"] == SPOTIFY_BUNDLE and spotify_on_mac)
        # Aside에서 보는 YouTube 영상이면, 아이폰 앱에서 이어 볼 수 있게 영상 ID와 위치를 붙인다.
        video = youtube_id_for(item["title"]) if item["bundle"] == ASIDE_BUNDLE else None
        if video:
            item["youtube"] = {"id": video, "t": int(item.get("elapsed") or 0)}
            # 브라우저를 직접 조작하므로 재생 대상이 아니어도 재생·일시 정지/이전/다음이 모두 된다.
            item["controllable"] = True
            item["commands"] = sorted(MEDIA_COMMANDS.values())
    return state


# ---------- 디스플레이 (모니터 입력 포트·전원) ----------
# 모니터와는 DDC/CI로 이야기한다. Apple silicon에서 DDC를 직접 다루는 대신, 실행 중인
# BetterDisplay 앱의 명령줄 인터페이스에 맡긴다.

BETTERDISPLAY = "/Applications/BetterDisplay.app/Contents/MacOS/BetterDisplay"
VCP_POWER = "0xD6"          # 1 켜짐, 4 대기, 5 꺼짐
POWER_ON, POWER_OFF = 1, 5
# 입력 포트 번호(VCP 0x60)의 표준 이름. 모니터마다 다르게 쓰는 번호는 설정 파일의
# display_inputs로 고친다: {"모니터 이름": {"16": "USB-C", "1": null}}  (null이면 숨김)
# 모니터 이름에 false를 주면 그 모니터는 조작할 수 없는 것으로 표시한다.
INPUT_NAMES = {
    0x01: "VGA 1", 0x02: "VGA 2", 0x03: "DVI 1", 0x04: "DVI 2",
    0x0F: "DisplayPort 1", 0x10: "DisplayPort 2", 0x11: "HDMI 1", 0x12: "HDMI 2", 0x13: "HDMI 3",
}
# 화면이 꺼져 있으면 모니터가 아무것도 알려 주지 않는다. 그때 보여 줄 수 있게, 읽힌 값을 파일에도 남긴다.
DISPLAY_MEMORY = CONFIG_DIR / "displays.json"
_last_input = {}            # 모니터 UUID → 마지막으로 읽힌 입력 번호
_display_inputs = {}        # 모니터 UUID → 지원한다고 알려 온 입력 번호들 (느린 조회라 한 번만 한다)
_display_memory_loaded = False


def _load_display_memory():
    global _display_memory_loaded
    if _display_memory_loaded:
        return
    _display_memory_loaded = True
    try:
        saved = json.loads(DISPLAY_MEMORY.read_text())
        _last_input.update({k: int(v) for k, v in saved.get("last_input", {}).items()})
        _display_inputs.update({k: [int(v) for v in values] for k, values in saved.get("inputs", {}).items()})
    except (OSError, ValueError, AttributeError, TypeError):
        pass


def _remember_input(uuid, value):
    if _last_input.get(uuid) != value:
        _last_input[uuid] = value
        _save_display_memory()


def _save_display_memory():
    try:
        DISPLAY_MEMORY.write_text(json.dumps({"last_input": _last_input, "inputs": _display_inputs}))
    except OSError:
        pass


def _betterdisplay(*args):
    """BetterDisplay 명령을 실행해 출력을 돌려준다. 실패하면 None."""
    if not os.path.exists(BETTERDISPLAY):
        raise HandoffError("디스플레이 조작에는 BetterDisplay 앱이 필요합니다.")
    try:
        res = subprocess.run([BETTERDISPLAY, *args], capture_output=True, text=True, timeout=8)
    except subprocess.TimeoutExpired:
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def _ddc_get(uuid, vcp):
    out = _betterdisplay("get", f"-UUID={uuid}", "-ddc", f"-vcp={vcp}")
    return int(out) if out and out.isdigit() else None


def _supported_inputs(uuid):
    if uuid not in _display_inputs:
        caps = _betterdisplay("get", f"-UUID={uuid}", "-ddcCapabilitiesString") or ""
        found = re.search(r"\b60\(([0-9A-Fa-f ]+)\)", caps)
        if not found:
            return []       # 못 읽었으면 기억하지 않고 다음에 다시 물어본다
        _display_inputs[uuid] = sorted({int(v, 16) for v in found.group(1).split()})
        _save_display_memory()
    return _display_inputs[uuid]


def _describe_display(info, overrides):
    uuid, name = info["UUID"], info.get("name") or "디스플레이"
    if overrides.get(name) is False:
        # 명령을 받는 척만 하고 실제로는 반응하지 않는 모니터. 설정에서 false로 적어 두면 조작 타일을 내지 않는다.
        return {"id": uuid, "name": name, "main": _betterdisplay("get", f"-UUID={uuid}", "-main") == "on",
                "ddc": False, "unsupported": True, "input": None, "stale": False, "inputs": [], "power": None}
    names = dict(INPUT_NAMES)
    for value, label in (overrides.get(name) or {}).items():
        names[int(value)] = label
    current = _ddc_get(uuid, "inputSelect")
    power = _ddc_get(uuid, VCP_POWER)
    # 화면이 꺼져 있으면 모니터가 대답하지 않을 수 있다. 그때는 마지막으로 읽힌 포트를 보여 준다.
    stale = current is None and uuid in _last_input
    if stale:
        current = _last_input[uuid]
    elif current is not None:
        _remember_input(uuid, current)
    values = [v for v in _supported_inputs(uuid) if names.get(v)]
    if current is not None and current not in values:
        values.append(current)
    return {
        "id": uuid,
        "name": name,
        "main": _betterdisplay("get", f"-UUID={uuid}", "-main") == "on",
        "ddc": current is not None or bool(values),
        "input": current,
        "stale": stale,
        "inputs": [{"value": v, "name": names.get(v) or f"입력 {v}", "current": v == current} for v in values],
        "power": None if power is None else power == POWER_ON,
    }


def displays_state():
    raw = _betterdisplay("get", "-identifiers")
    if raw is None:
        raise HandoffError("BetterDisplay가 응답하지 않습니다. 맥에서 앱이 실행 중인지 확인하세요.")
    found = [d for d in json.loads(f"[{raw}]") if d.get("deviceType") == "Display" and d.get("UUID")]
    overrides = load_config().get("display_inputs") or {}
    _load_display_memory()
    results = [None] * len(found)

    def work(i):
        results[i] = _describe_display(found[i], overrides)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(len(found))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # 메인 모니터를 맨 위에, 나머지는 이름순으로.
    return {
        "displays": sorted((r for r in results if r), key=lambda d: (not d["main"], d["name"])),
        "screen_on": display_on(),   # 맥이 화면을 꺼 둔 동안에는 모니터가 응답하지 않는다
    }


def _display_id(body):
    uuid = str(body.get("id") or "")
    if not re.fullmatch(r"[0-9A-Fa-f-]{36}", uuid):
        raise HandoffError("디스플레이를 지정하지 않았습니다.")
    return uuid


def display_set_input(body):
    uuid = _display_id(body)
    try:
        value = int(body.get("input"))
    except (TypeError, ValueError):
        raise HandoffError("입력 포트를 지정하지 않았습니다.")
    _load_display_memory()
    if value not in _supported_inputs(uuid):
        raise HandoffError("이 모니터가 지원하지 않는 입력입니다.")
    if _betterdisplay("set", f"-UUID={uuid}", "-ddc", "-vcp=inputSelect", f"-value={value}") is None:
        raise HandoffError("입력을 전환하지 못했습니다.")
    _remember_input(uuid, value)   # 화면이 꺼져 있어 다시 읽지 못해도 바꾼 포트가 표시되게 한다


def display_set_power(body):
    uuid = _display_id(body)
    value = POWER_ON if body.get("on") else POWER_OFF
    if _betterdisplay("set", f"-UUID={uuid}", "-ddc", f"-vcp={VCP_POWER}", f"-value={value}") is None:
        raise HandoffError("모니터 전원을 바꾸지 못했습니다.")


ACTIONS = {
    "/api/displays/input": display_set_input,
    "/api/displays/power": display_set_power,
    "/api/system/volume": set_system_volume,
    "/api/system/mute": set_system_mute,
    "/api/display/sleep": lambda body: subprocess.run(["pmset", "displaysleepnow"], check=False),
    # 사용자 활동을 알리면 꺼진 화면이 켜진다.
    "/api/display/wake": lambda body: subprocess.run(["caffeinate", "-u", "-t", "2"], check=False),
    "/api/spotify/play": lambda body: play(),
    "/api/spotify/pause": lambda body: _spotify_command("PUT", "/me/player/pause", "일시 정지"),
    "/api/spotify/next": lambda body: _spotify_command("POST", "/me/player/next", "다음 곡"),
    "/api/spotify/previous": lambda body: _spotify_command("POST", "/me/player/previous", "이전 곡"),
    "/api/media/command": media_command,
    "/api/youtube/pause": youtube_pause,
    "/api/youtube/continue-on-mac": youtube_continue_on_mac,
    "/api/youtube/open-on-mac": lambda body: _open_in_browser(ASIDE_BUNDLE, "https://www.youtube.com/"),
    "/api/netflix/continue-on-mac": netflix_continue_on_mac,
    "/api/netflix/open-on-mac": lambda body: _open_in_browser("com.apple.Safari", "https://www.netflix.com/"),
    "/api/spotify/to-phone": lambda body: transfer_to_phone(wait=25 if body.get("wait") else 0),
    "/api/spotify/volume": lambda body: _spotify_command(
        "PUT", f"/me/player/volume?volume_percent={_percent(body)}", "Spotify 볼륨"),
}


def transfer_to_phone(wait=0):
    """맥에서 듣던 재생을 휴대폰의 Spotify로 넘긴다.

    휴대폰의 Spotify는 백그라운드에 오래 있으면 기기 목록에서 사라진다. wait(초)를 주면
    앱이 열려 목록에 다시 나타날 때까지 기다렸다가 넘긴다.
    """
    cfg = load_config()
    wanted = cfg.get("phone_name")
    deadline = time.time() + wait
    while True:
        status, data = api("GET", "/me/player/devices")
        if status != 200:
            raise _api_error(status, data, "기기 목록 조회")
        phones = [
            d for d in data.get("devices", [])
            if not d.get("is_restricted") and (d["name"] == wanted if wanted else d["type"] == "Smartphone")
        ]
        if phones:
            break
        if time.time() >= deadline:
            raise HandoffError("아이폰의 Spotify가 보이지 않습니다.", code="phone_missing")
        time.sleep(1)
    status, data = api("PUT", "/me/player", {"device_ids": [phones[0]["id"]], "play": was_playing()})
    if status not in (200, 202, 204):
        raise _api_error(status, data, "재생 전환")


# ---------- Tailscale / TLS ----------

TLS_DIR = CONFIG_DIR / "tls"
TAILSCALE_PATHS = (
    "/opt/homebrew/bin/tailscale",
    "/usr/local/bin/tailscale",
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
)


def _tailscale(*args):
    exe = shutil.which("tailscale") or next((p for p in TAILSCALE_PATHS if os.path.exists(p)), None)
    if not exe:
        raise HandoffError("tailscale 명령을 찾지 못했습니다.")
    res = subprocess.run([exe, *args], capture_output=True, text=True, timeout=90)
    if res.returncode != 0:
        raise HandoffError(f"tailscale {args[0]} 실패: {res.stderr.strip()}")
    return res.stdout


def tailscale_self():
    """(이 맥의 tailnet DNS 이름, 이 맥을 가리키는 호스트 이름·IP 집합)"""
    me = json.loads(_tailscale("status", "--json"))["Self"]
    dns = me["DNSName"].rstrip(".")
    return dns, {dns, dns.split(".")[0], *me.get("TailscaleIPs", [])}


def load_certificate(ctx, dns):
    """Tailscale이 발급하는 인증서를 받아 온다. 만료가 가까우면 tailscale이 새로 발급한다."""
    TLS_DIR.mkdir(parents=True, exist_ok=True)
    TLS_DIR.chmod(0o700)
    cert, key = TLS_DIR / "cert.pem", TLS_DIR / "key.pem"
    _tailscale("cert", "--cert-file", str(cert), "--key-file", str(key), dns)
    ctx.load_cert_chain(cert, key)


# ---------- HTTP 서버 ----------

WEB = Path(__file__).resolve().parent / "web"
VERSION_MARK = b"__WEB_VERSION__"


def web_version():
    """대시보드 페이지의 판 번호. 열려 있는 페이지가 이 값이 바뀐 걸 보고 새로고침을 권한다."""
    return hashlib.sha1((WEB / "index.html").read_bytes()).hexdigest()[:10]

STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}


class Server(ThreadingHTTPServer):
    """같은 포트에서 HTTP와 HTTPS를 모두 받는다. 첫 바이트가 TLS 핸드셰이크면 TLS로 감싼다."""

    daemon_threads = True
    tls = None

    def finish_request(self, request, client_address):
        request.settimeout(30)
        try:
            first = request.recv(1, socket.MSG_PEEK)
            if not first:
                return
            if first == b"\x16":
                if not self.tls:
                    return
                request = self.tls.wrap_socket(request, server_side=True)
        except OSError:  # ssl.SSLError와 타임아웃도 OSError다
            return
        try:
            super().finish_request(request, client_address)
        finally:
            if isinstance(request, ssl.SSLSocket):
                request.close()

    def handle_error(self, request, client_address):
        pass  # 끊긴 연결마다 스택 트레이스를 남기지 않는다


def serve():
    cfg = load_config()
    port = cfg.get("port", DEFAULT_PORT)
    dns, names = tailscale_self()
    allowed_hosts = names | {"127.0.0.1", "localhost"}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30

        def _reply(self, code, body=b"", ctype="text/plain; charset=utf-8", cache="no-store"):
            if not isinstance(body, (bytes, str)):
                body, ctype = json.dumps(body, ensure_ascii=False), "application/json; charset=utf-8"
            if isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self):
            """토큰 없이 쓰는 대신, 이 맥의 tailnet 기기에서 이 맥 주소로 직접 온 요청만 받는다."""
            ip = ipaddress.ip_address(self.client_address[0])
            host = self.headers.get("Host", "")
            hostname = host.rsplit(":", 1)[0].strip("[]") if host.count(":") != 0 else host
            origin = self.headers.get("Origin")
            ok = (
                (ip.is_loopback or ip in TAILNET)
                # 다른 이름으로 이 서버를 가리키게 하는 DNS 리바인딩을 막는다.
                and hostname in allowed_hosts
                # 다른 웹사이트가 브라우저를 시켜 보낸 요청(CSRF)을 막는다.
                and (origin is None or urllib.parse.urlsplit(origin).netloc == host)
            )
            if not ok:
                self._reply(403, "forbidden")
            return ok

        def _run(self, fn, as_json=True):
            try:
                self._reply(200, fn())
            except HandoffError as e:
                self._reply(502, {"error": str(e), "code": e.code} if as_json else f"실패: {e}")
            except Exception as e:  # 서버는 계속 살아 있어야 한다
                self._reply(500, {"error": str(e)} if as_json else f"오류: {e}")

        def do_GET(self):
            if not self._allowed():
                return
            path = self.path.split("?", 1)[0]
            if path in STATIC:
                name, ctype = STATIC[path]
                body = (WEB / name).read_bytes()
                if name == "index.html":
                    body = body.replace(VERSION_MARK, web_version().encode())
                self._reply(200, body, ctype)
            elif path == "/api/state":
                self._run(full_state)
            elif path == "/api/displays":
                self._run(displays_state)
            elif path == "/api/youtube/last":
                self._run(lambda: {"last": youtube_last(fresh="fresh" in self.path.partition("?")[2])})
            elif path == "/api/netflix/last":
                self._run(lambda: {"last": netflix_last()})
            elif path == "/api/media/art":
                query = urllib.parse.parse_qs(self.path.partition("?")[2])
                try:
                    art = media_art(query.get("b", [""])[0])
                except HandoffError:
                    art = None
                # 주소에 그림의 지문(k)이 들어 있어 그림이 바뀌면 주소도 바뀐다. 그래서 기기가 오래 보관해도 된다.
                if art:
                    self._reply(200, art, "image/jpeg", cache="private, max-age=604800, immutable")
                else:
                    self._reply(404, "not found")
            elif path == "/log":
                self._reply(204)  # 페이지가 보낸 오류 보고. 요청 줄이 그대로 로그에 남는다.
            else:
                self._reply(404, "not found")

        def do_POST(self):
            if not self._allowed():
                return
            try:
                raw = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 4096))
                body = json.loads(raw) if raw else {}
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                self._reply(400, {"error": "잘못된 요청 본문"})
                return
            if self.path == "/handoff":
                self._run(transfer, as_json=False)  # 단축어 알림에 그대로 쓰이는 텍스트 응답
                return
            if self.path == "/youtube/continue":
                # 단축어가 그대로 여는 주소를 텍스트로 돌려준다.
                self._run(lambda: youtube_continue_url(body, self.client_address[0]), as_json=False)
                return
            action = ACTIONS.get(self.path)
            if not action:
                self._reply(404, "not found")
                return

            def run():
                action(body)
                return {"ok": True, "system": system_state()}

            self._run(run)

        def log_message(self, fmt, *args):
            sys.stderr.write(f"{time.strftime('%F %T')} {self.client_address[0]} {fmt % args}\n")

    server = Server(("0.0.0.0", port), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)

    def refresh_certificate():
        while True:
            try:
                load_certificate(ctx, dns)
                server.tls = ctx
            except Exception as e:
                print(f"{time.strftime('%F %T')} 인증서 갱신 실패 (HTTP만 사용): {e}", file=sys.stderr, flush=True)
            time.sleep(12 * 3600)

    threading.Thread(target=refresh_certificate, daemon=True).start()
    print(f"listening on :{port} (https://{dns}:{port}/)", flush=True)
    server.serve_forever()


# ---------- 설치 ----------

def setup(client_id):
    cfg = _read(CONFIG_FILE)
    cfg["client_id"] = client_id
    cfg.setdefault("port", DEFAULT_PORT)
    _write(CONFIG_FILE, cfg)
    auth()


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def install():
    load_config()
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with open(PLIST, "wb") as f:
        plistlib.dump({
            "Label": LABEL,
            "ProgramArguments": [sys.executable, str(Path(__file__).resolve()), "serve"],
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": str(LOG),
            "StandardErrorPath": str(LOG),
        }, f)
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{LABEL}")
    res = _launchctl("bootstrap", domain, str(PLIST))
    if res.returncode != 0:
        raise HandoffError(f"launchd 등록 실패: {res.stderr.strip()}")
    print(f"등록 완료: {PLIST}\n로그: {LOG}")


def uninstall():
    _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
    PLIST.unlink(missing_ok=True)
    print("등록 해제 완료.")


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else ""
    try:
        if cmd == "setup" and len(args) == 2:
            setup(args[1])
        elif cmd == "auth":
            auth()
        elif cmd == "transfer":
            print(transfer())
        elif cmd == "serve":
            serve()
        elif cmd == "install":
            install()
        elif cmd == "uninstall":
            uninstall()
        else:
            print(__doc__.strip())
            return 2
    except HandoffError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
