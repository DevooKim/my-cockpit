# my-cockpit

휴대폰·태블릿 브라우저에서 컴퓨터와 모니터를 조작하는 개인용 대시보드입니다. 현재는 macOS를 지원합니다. 맥에서 서버를 실행하고, 같은 [Tailscale](https://tailscale.com) 네트워크의 기기에서 접속합니다.

<p align="center">
  <img src="docs/phone-home.png" width="260" alt="제어 탭">
  <img src="docs/phone-displays.png" width="260" alt="디스플레이 탭">
</p>

<p align="center">
  <img src="docs/tablet-home.png" width="800" alt="태블릿 가로 화면">
</p>

화면의 곡·영상·모니터 이름은 예시 데이터입니다.

## 기능

- **Spotify 핸드오프** — 다른 기기에서 듣던 곡을 맥으로 가져오거나, 맥에서 듣던 곡을 휴대폰으로 보냅니다. 재생/정지 상태는 그대로 유지됩니다. 맥의 Spotify가 꺼져 있으면 창을 띄우지 않고 실행합니다.
- **Spotify 조작** — 재생/일시 정지, 이전/다음, 앱 볼륨, 재생 위치 표시.
- **재생 중인 미디어** — 맥에서 재생 중인 앱 목록을 보여 주고, 조작 가능한 앱은 바로 조작합니다.
- **YouTube 이어 보기** — 마지막으로 보던 영상을 보던 위치부터 이 기기나 맥에서 엽니다.
- **Netflix 이어 보기** — 맥의 Aside에서 ‘시청 중인 콘텐츠’ 첫 항목을 읽고 이 기기나 맥의 Safari에서 엽니다. 같은 Netflix 프로필에서 열면 Netflix가 저장한 위치부터 재생합니다.
- YouTube나 Netflix에서 이어 볼 항목을 가져오지 못하면, 대신 각 서비스 홈을 엽니다. 맥에서는 YouTube는 Aside, Netflix는 Safari로 엽니다.
- **사운드·화면** — 시스템 볼륨, 상단 배지로 음소거 켜기/끄기, 화면 켜기/끄기.
- **디스플레이** — 모니터별로 현재 입력 포트를 보여 주고, 포트를 전환하거나 전원을 끕니다.
- **KVM 위치** — USB 키보드·마우스가 맥에 연결되어 있는지로 KVM 스위치가 어느 컴퓨터에 가 있는지 표시합니다.
- **잠금 화면** — 오른쪽 위 버튼으로 잠그고 Face ID·Touch ID·지문(패스키)으로 해제합니다.
- **기기별 설정** — 화면 켜 두기, 전체 화면, 저전력 모드(갱신 주기를 늘리고 화면 효과를 끔).
- **레이아웃** — 휴대폰은 1열, 태블릿은 2열이며 각 열이 따로 스크롤됩니다. 섹션은 접을 수 있고, 상단 배지는 길게 눌러 순서를 바꿉니다.
- **단축어** — 아이폰용 "Spotify to Mac", "YouTube 이어 보기" 단축어를 생성합니다.

## 구조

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
- launchd에 등록하면 로그인할 때 서버가 뜨고 종료되면 다시 실행됩니다.
- 페이지는 화면이 보일 때만 정보를 가져옵니다. 현재 탭에 필요한 정보만 읽습니다.

## 설치

### 필요한 것

- macOS, Python 3, 시스템 Ruby(`/usr/bin/ruby`)
- [Tailscale](https://tailscale.com) — 맥과 조작할 기기가 같은 tailnet에 있어야 하고, HTTPS 인증서 기능이 켜져 있어야 합니다.
- Spotify Premium과 [Spotify 개발자 앱](https://developer.spotify.com/dashboard)의 client id
  - Redirect URI: `http://127.0.0.1:8888/callback`
  - client secret은 쓰지 않습니다 (PKCE).

아래 두 가지는 해당 기능을 쓸 때만 필요합니다.

- [BetterDisplay](https://github.com/waydabber/BetterDisplay) — 디스플레이 탭. 앱이 실행 중이어야 합니다.
- [Aside](https://aside.com) 브라우저의 CLI — YouTube 이어 보기와 탭 조작, Netflix 이어 보기. Netflix는 맥의 Aside에서 로그인하고 사용할 프로필을 선택해야 합니다.

### 설치 명령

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

`~/.config/mac-control/config.json`에 적습니다. 모두 선택 사항입니다.

| 키 | 뜻 |
|---|---|
| `device_name` | Spotify 기기 목록에서 이 맥의 이름. 맥이 여러 대일 때 지정합니다. |
| `phone_name` | "휴대폰으로 보내기"의 대상 기기 이름. 없으면 목록의 휴대폰을 고릅니다. |
| `display_inputs` | 모니터별 입력 포트 이름. 아래 참고. |
| `kvm_devices` | KVM 스위치를 따라다니는 USB 장치 이름들. 아래 참고. |
| `kvm_other_name` | KVM이 맥에 없을 때 보여 줄 이름 (기본 "다른 기기"). |

### 모니터 입력 이름

입력 포트 이름은 MCCS 표준 번호를 따릅니다. 모니터가 다른 번호를 쓰거나 없는 포트를 보고하면 설정에서 고칩니다. 값이 `null`이면 그 포트를 숨기고, 모니터 이름에 `false`를 주면 조작 타일 없이 표시합니다.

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

같은 공유기에 있어도 Tailscale을 거치지 않은 요청은 받지 않습니다. tailnet에 접속한 기기에서는 누구나 맥을 조작할 수 있습니다. 다른 사람과 tailnet을 공유한다면 ACL로 접근할 기기를 제한하세요.

잠금 화면은 해당 기기의 화면만 가립니다. 서버 접근을 막지는 않습니다.

## 제한 사항

- **맥에서 직접 실행해야 합니다.** 볼륨·화면·모니터·USB처럼 맥 자체를 다루기 때문에 Docker 컨테이너 안에서는 대부분 동작하지 않습니다.
- **재생 중인 미디어**는 macOS의 비공개 프레임워크(MediaRemote)로 읽습니다. 시스템 Ruby에서만 접근이 허용되어 `media.rb`를 `/usr/bin/ruby`로 실행하며, macOS가 바뀌면 깨질 수 있습니다.
- **미디어 조작**은 macOS가 "지금 재생 중"으로 잡은 앱 하나에만 전달됩니다. 그 밖에는 Spotify(Web API)와 Aside의 YouTube 탭만 따로 조작할 수 있습니다.
- **모니터**는 맥이 화면 출력을 꺼 둔 동안 상태를 알려 주지 않습니다. 그때는 마지막으로 확인한 포트를 보여 줍니다. 입력 전환 명령을 제대로 처리하지 않는 모니터도 있습니다.
- **휴대폰의 Spotify**가 완전히 꺼져 있으면 원격으로 깨울 수 없습니다. 휴대폰에서 앱을 열어야 넘어갑니다.
- 개인용으로 만들었고 제가 쓰는 환경에서만 확인했습니다.
