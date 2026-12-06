#!/usr/bin/env python3
"""아이폰용 단축어 파일을 만든다.

  Spotify to Mac      재생을 맥으로 핸드오프한 뒤 대시보드를 연다.
  YouTube 이어 보기   마지막으로 보던 YouTube 영상을 실행한 기기(아이폰·맥)에서 이어 본다.

사용법: build_shortcut.py [호스트]     (기본: 이 맥의 Tailscale 이름)
결과:   dist/<이름>.shortcut  (본인 Apple 계정 기기에서만 열리도록 서명)
"""

import json
import plistlib
import subprocess
import sys
import uuid
from pathlib import Path

CONFIG = Path.home() / ".config" / "spotify-handoff" / "config.json"
DIST = Path(__file__).resolve().parent / "dist"


def text(s):
    return {"Value": {"string": s}, "WFSerializationType": "WFTextTokenString"}


def variable(attachment):
    """다른 동작의 결과나 단축어 입력을 가리키는 값."""
    return {
        "Value": {"string": "￼", "attachmentsByRange": {"{0, 1}": attachment}},
        "WFSerializationType": "WFTextTokenString",
    }


def post(url, request_id, json_body=None):
    params = {"UUID": request_id, "WFURL": url, "WFHTTPMethod": "POST"}
    if json_body:
        params["WFHTTPBodyType"] = "JSON"
        params["WFJSONValues"] = {
            "Value": {"WFDictionaryFieldValueItems": [
                {"WFItemType": 0, "WFKey": text(key), "WFValue": value} for key, value in json_body.items()
            ]},
            "WFSerializationType": "WFDictionaryFieldValue",
        }
    return {"WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl", "WFWorkflowActionParameters": params}


def notify(title, request_id):
    """서버가 돌려준 문장을 알림으로 띄운다."""
    return {
        "WFWorkflowActionIdentifier": "is.workflow.actions.notification",
        "WFWorkflowActionParameters": {
            "WFNotificationActionTitle": title,
            "WFNotificationActionBody": variable(
                {"Type": "ActionOutput", "OutputName": "Contents of URL", "OutputUUID": request_id}
            ),
        },
    }


def tailscale_host():
    out = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True).stdout
    return json.loads(out)["Self"]["DNSName"].rstrip(".")


def build(name, actions, **extra):
    workflow = {
        "WFWorkflowClientVersion": "2607.0.2",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4292093695, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowImportQuestions": [],
        "WFWorkflowTypes": [],
        "WFWorkflowInputContentItemClasses": [],
        "WFWorkflowHasShortcutInputVariables": False,
        "WFWorkflowActions": actions,
        **extra,
    }
    DIST.mkdir(exist_ok=True)
    unsigned = DIST / "unsigned.shortcut"
    signed = DIST / f"{name}.shortcut"
    with open(unsigned, "wb") as f:
        plistlib.dump(workflow, f, fmt=plistlib.FMT_BINARY)
    # people-who-know-me: 이 맥에서 로컬 서명한다.
    res = subprocess.run(
        ["shortcuts", "sign", "--mode", "people-who-know-me", "--input", str(unsigned), "--output", str(signed)],
        capture_output=True, text=True,
    )
    unsigned.unlink()
    if res.returncode != 0 or not signed.exists():
        print(f"{name} 서명 실패: {res.stderr.strip()}", file=sys.stderr)
        return False
    signed.chmod(0o600)
    print(signed)
    return True


def main():
    cfg = json.loads(CONFIG.read_text())
    host = sys.argv[1] if len(sys.argv) > 1 else tailscale_host()
    base = f"https://{host}:{cfg.get('port', 8765)}"

    handoff_id = str(uuid.uuid4()).upper()
    spotify = build("Spotify to Mac", [
        post(f"{base}/handoff", handoff_id),
        notify("Spotify → Mac", handoff_id),
        {"WFWorkflowActionIdentifier": "is.workflow.actions.openurl",
         "WFWorkflowActionParameters": {"WFInput": text(f"{base}/")}},
    ])

    device_id, continue_id = str(uuid.uuid4()).upper(), str(uuid.uuid4()).upper()
    youtube = build("YouTube 이어 보기", [
        # 실행한 기기가 맥인지 아이폰인지 서버에 알려 주면, 서버가 그 기기에 맞는 주소를 돌려준다.
        {"WFWorkflowActionIdentifier": "is.workflow.actions.getdevicedetails",
         "WFWorkflowActionParameters": {"UUID": device_id, "WFDeviceDetail": "Device Model"}},
        post(f"{base}/youtube/continue", continue_id, {
            "device": variable({"Type": "ActionOutput", "OutputName": "Device Model", "OutputUUID": device_id}),
        }),
        {"WFWorkflowActionIdentifier": "is.workflow.actions.openurl",
         "WFWorkflowActionParameters": {"WFInput": variable(
             {"Type": "ActionOutput", "OutputName": "Contents of URL", "OutputUUID": continue_id})}},
    ])

    print(f"서버: {base}/")
    return 0 if spotify and youtube else 1


if __name__ == "__main__":
    sys.exit(main())
