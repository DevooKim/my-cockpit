# my-mac-control

책상 위의 맥을 휴대폰과 태블릿에서 조작하는 개인용 대시보드입니다.

맥에서 작은 서버 하나를 띄우면, 같은 [Tailscale](https://tailscale.com) 네트워크에 있는 기기의 브라우저가 리모컨이 됩니다. 듣던 음악을 맥으로 넘기고, 볼륨을 조절하고, 모니터 입력을 다른 컴퓨터로 돌리고, 화면을 끕니다. 로그인도 앱 설치도 없이 주소 하나로 열리고, 홈 화면에 추가하면 앱처럼 씁니다.

<p align="center">
  <img src="docs/phone-home.png" width="260" alt="제어 탭">
  <img src="docs/phone-displays.png" width="260" alt="디스플레이 탭">
  <img src="docs/phone-settings.png" width="260" alt="설정 탭">
</p>

<p align="center">
  <img src="docs/tablet-home.png" width="800" alt="태블릿 가로 화면">
</p>

화면의 곡·영상·모니터 이름은 예시 데이터입니다.

## 왜 만들었나

아이폰에서 듣던 Spotify를 맥 스피커로 넘기려면 Spotify 앱을 열고 기기 목록을 찾아 들어가야 했습니다. 단축어 한 번으로 끝내고 싶어서 시작했고, 그 뒤로 "책상에 앉기 전에, 또는 일어난 뒤에 맥에 하고 싶은 일"이 하나씩 붙었습니다.

## 할 수 있는 일

### 음악과 영상

- **Spotify 핸드오프** — 다른 기기에서 듣던 곡을 맥으로 가져오거나, 맥에서 듣던 곡을 휴대폰으로 보냅니다. 재생 중이면 재생 중인 채로, 멈춰 있으면 멈춘 채로 넘어갑니다. 맥의 Spotify가 꺼져 있으면 창을 띄우지 않고 조용히 켭니다.
- **Spotify 조작** — 재생/일시 정지, 이전/다음, 앱 볼륨, 재생 위치.
- **재생 중인 미디어** — 맥에서 소리를 내고 있는 앱을 모두 보여 주고, 조작할 수 있는 것은 그 자리에서 조작합니다.
- **YouTube 이어 보기** — 어느 기기에서 봤든 마지막으로 보던 영상을, 보던 위치부터 이 기기나 맥에서 엽니다.

### 맥과 책상

- **사운드와 화면** — 시스템 볼륨, 음소거, 화면 켜기/끄기.
- **디스플레이** — 모니터마다 지금 연결된 입력 포트를 보여 주고, 포트를 전환하거나 전원을 끕니다. 모니터 한 대를 여러 컴퓨터가 나눠 쓸 때 본체 버튼을 누르지 않아도 됩니다.
- **KVM 위치** — USB 키보드·마우스가 맥에 보이는지로, KVM 스위치가 지금 어느 컴퓨터에 가 있는지 알려 줍니다.

### 대시보드 자체

- **어디서나 맞는 화면** — 휴대폰은 한 단, 태블릿은 좌우 두 단이 따로 스크롤됩니다.
- **잠금 화면** — 오른쪽 위 버튼으로 잠그고 Face ID·Touch ID·지문(패스키)으로 풉니다. 벽이나 책상에 세워 둔 태블릿용입니다.
- **켜 두기 좋게** — 화면 켜 두기, 전체 화면, 저전력 모드(드물게 갱신하고 화면 효과를 끔)를 기기마다 따로 고릅니다.
- **내 손에 맞게** — 섹션을 접고, 상단 배지를 길게 눌러 순서를 바꿉니다.
- **단축어** — 아이폰용 "Spotify to Mac", "YouTube 이어 보기" 단축어를 만들어 줍니다.

## 어떻게 동작하나

```
휴대폰·태블릿 브라우저 ──(Tailscale, HTTPS)──▶ mac_control.py (맥, 포트 8765)
                                                 ├─ Spotify Web API      핸드오프·재생 조작
                                                 ├─ media.rb             재생 중인 앱 조회 (MediaRemote)
                                                 ├─ osascript·pmset      볼륨·화면
                                                 ├─ BetterDisplay        모니터 입력·전원 (DDC/CI)
                                                 ├─ hidutil              KVM 위치
                                                 └─ Aside                YouTube 시청 기록
```

- 서버는 Python 표준 라이브러리만 쓰는 파일 하나(`mac_control.py`)이고, 화면은 빌드 과정 없는 HTML 파일 하나(`web/index.html`)입니다.
- HTTPS 인증서는 Tailscale이 발급한 것을 씁니다.
- launchd에 등록되어 로그인하면 뜨고, 죽으면 다시 살아납니다.
- 페이지는 보고 있는 탭의 정보만, 화면이 보이는 동안에만 가져옵니다.

## 시작하기

### 필요한 것

- macOS, Python 3, 시스템 Ruby(`/usr/bin/ruby`)
- [Tailscale](https://tailscale.com) — 맥과 조작할 기기가 같은 tailnet에 있어야 하고, HTTPS 인증서 기능이 켜져 있어야 합니다.
- Spotify Premium과 [Spotify 개발자 앱](https://developer.spotify.com/dashboard)의 client id
  - Redirect URI: `http://127.0.0.1:8888/callback`
  - client secret은 쓰지 않습니다 (PKCE).

있으면 쓰는 것 (없으면 해당 기능만 빠집니다):

- [BetterDisplay](https://github.com/waydabber/BetterDisplay) — 디스플레이 탭. 앱이 실행 중이어야 합니다.
- [Aside](https://aside.com) 브라우저의 CLI — YouTube 이어 보기와 YouTube 탭 조작.

### 설치

```sh
./mac_control.py setup <client_id>   # client id 저장 + Spotify 로그인
./mac_control.py install             # 로그인 시 자동 실행되도록 launchd 등록
./build_shortcut.py                  # 아이폰용 단축어를 dist/ 에 생성
```

대시보드는 `https://<맥의 tailnet 이름>:8765/` 에서 열립니다. tailnet ACL에서 이 포트를 허용해야 합니다.

- **아이폰·아이패드**: Safari에서 열고 공유 → "홈 화면에 추가".
- **안드로이드**: Chrome에서 열고 메뉴 → "앱 설치".

그 밖의 명령:

```sh
./mac_control.py transfer    # 지금 바로 이 맥으로 재생 전환
./mac_control.py serve       # 서버를 직접 실행
./mac_control.py uninstall   # launchd 등록 해제
```

설정과 토큰은 `~/.config/mac-control/` 에, 로그는 `~/Library/Logs/mac-control.log` 에 저장됩니다.

## 설정

`~/.config/mac-control/config.json` 에 적습니다. 모두 선택 사항입니다.

| 키 | 뜻 |
|---|---|
| `device_name` | Spotify 기기 목록에서 이 맥의 이름. 맥이 여러 대일 때 지정합니다. |
| `phone_name` | "휴대폰으로 보내기"의 대상 기기 이름. 없으면 목록의 휴대폰을 고릅니다. |
| `display_inputs` | 모니터별 입력 포트 이름. 아래 참고. |
| `kvm_devices` | KVM 스위치를 따라다니는 USB 장치 이름들. 아래 참고. |
| `kvm_other_name` | KVM이 맥에 없을 때 보여 줄 이름 (기본 "다른 기기"). |

### 모니터 입력 이름

입력 포트 이름은 표준 번호표(MCCS)를 따릅니다. 모니터가 번호를 다르게 쓰거나 실제로 없는 포트를 알려 오면 고칩니다. 값이 `null`이면 그 포트를 숨기고, 모니터 이름에 `false`를 주면 조작 타일 없이 표시합니다.

```json
{ "display_inputs": { "모니터 이름": { "16": "USB-C", "1": null }, "다른 모니터": false } }
```

### KVM 스위치

기본은 USB 키보드·마우스가 하나라도 보이면 "맥"으로 봅니다. 맥에 늘 꽂혀 있는 키보드가 따로 있으면 스위치를 따라다니는 장치만 적습니다.

```json
{ "kvm_devices": ["키보드 이름"], "kvm_other_name": "윈도우" }
```

## 접근 제어

로그인이나 토큰이 없습니다. 대신 서버가 다음 요청만 받습니다.

- 보낸 쪽 IP가 이 맥 자신이거나 Tailscale 주소(`100.64.0.0/10`)일 것
- `Host` 헤더가 이 맥의 tailnet 이름·주소일 것 (DNS 리바인딩 방지)
- `Origin` 헤더가 있으면 `Host`와 같을 것 (다른 사이트가 보낸 요청 방지)

같은 공유기에 있어도 Tailscale을 거치지 않은 요청은 받지 않습니다. 반대로 tailnet에 들어와 있는 기기는 누구나 조작할 수 있으니, 다른 사람과 공유하는 tailnet에서는 ACL로 접근할 기기를 좁혀 두세요.

잠금 화면은 그 기기의 화면을 가리는 용도이고, 접근 제어를 대신하지 않습니다.

## 한계

- **맥에서 직접 실행해야 합니다.** 볼륨·화면·모니터·USB처럼 맥 자체를 다루기 때문에 Docker 컨테이너 안에서는 대부분 동작하지 않습니다.
- **재생 중인 미디어**는 macOS의 비공개 프레임워크(MediaRemote)로 읽습니다. 시스템 Ruby에서만 접근이 허용되어 `media.rb`를 `/usr/bin/ruby`로 실행하며, macOS가 바뀌면 깨질 수 있습니다.
- **미디어 조작**은 macOS가 "지금 재생 중"으로 잡은 앱 하나에만 전달됩니다. 그 밖에는 Spotify(Web API)와 Aside의 YouTube 탭만 따로 조작할 수 있습니다.
- **모니터**는 맥이 화면 출력을 꺼 둔 동안 상태를 알려 주지 않습니다. 그때는 마지막으로 확인한 포트를 보여 줍니다. 입력 전환 명령을 제대로 처리하지 않는 모니터도 있습니다.
- **휴대폰의 Spotify**가 완전히 꺼져 있으면 원격으로 깨울 수 없습니다. 휴대폰에서 앱을 열어야 넘어갑니다.
- 개인용으로 만든 것이라 제 환경 밖에서는 검증하지 않았습니다.
