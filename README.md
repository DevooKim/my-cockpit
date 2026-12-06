# my-mac-control

아이폰에서 맥을 조작하는 개인용 대시보드입니다. 맥에서 작은 서버를 띄우고, 같은 Tailscale 네트워크의 기기에서 웹 페이지(PWA)나 단축어로 씁니다.

- **Spotify 핸드오프**: 아이폰에서 듣던 곡을 맥으로, 맥에서 듣던 곡을 아이폰으로 넘깁니다. 재생·일시 정지 상태는 그대로 유지합니다.
- **Spotify 조작**: 재생/일시 정지, 이전/다음, 앱 볼륨, 재생 위치 표시.
- **맥 조작**: 시스템 볼륨, 음소거, 화면 켜기/끄기.
- **재생 중인 미디어**: 맥에서 소리를 내고 있는 앱을 모두 보여 주고 조작합니다.
- **디스플레이**: 모니터마다 지금 연결된 입력 포트를 보여 주고, 포트를 전환하거나 전원을 끕니다 (별도 탭).
- **KVM 위치**: USB 키보드·마우스가 이 맥에 보이는지로 KVM 스위치가 어느 기기에 가 있는지 보여 줍니다.
- **YouTube 이어 보기**: 마지막으로 보던 영상을 아이폰이나 맥에서 보던 위치부터 엽니다.

## 필요한 것

- macOS, Python 3 (표준 라이브러리만 사용), 시스템 Ruby(`/usr/bin/ruby`)
- [Tailscale](https://tailscale.com) — 맥과 휴대폰이 같은 tailnet에 있어야 하고, HTTPS 인증서를 켜 두어야 합니다.
- Spotify Premium과 [Spotify 개발자 앱](https://developer.spotify.com/dashboard)의 client id
  - Redirect URI: `http://127.0.0.1:8888/callback`
  - client secret은 쓰지 않습니다 (PKCE).
- 디스플레이 탭은 실행 중인 [BetterDisplay](https://github.com/waydabber/BetterDisplay) 앱을 통해 모니터와 DDC/CI로 통신합니다. 없으면 이 탭만 동작하지 않습니다.
- YouTube 기능은 [Aside](https://aside.com) 브라우저의 CLI(`aside`)로 로그인된 YouTube 시청 기록을 읽습니다. 없으면 이 기능만 빠집니다.

## 설치

```sh
./mac_control.py setup <client_id>   # client id 저장 + Spotify 로그인
./mac_control.py install             # 로그인 시 자동 실행되도록 launchd 등록
./build_shortcut.py              # 아이폰용 단축어를 dist/ 에 생성
```

서버는 `https://<맥의 tailnet 이름>:8765/` 에서 열립니다. tailnet ACL에서 이 포트를 허용해야 합니다. 아이폰 Safari에서 열어 "홈 화면에 추가"하면 앱처럼 쓸 수 있습니다.

그 밖의 명령:

```sh
./mac_control.py transfer    # 지금 바로 이 맥으로 재생 전환
./mac_control.py serve       # 서버를 직접 실행
./mac_control.py uninstall   # launchd 등록 해제
```

설정과 토큰은 `~/.config/mac-control/` 에, 로그는 `~/Library/Logs/mac-control.log` 에 저장됩니다.

### 모니터 입력 이름 고치기

입력 포트 이름은 표준 번호표를 따릅니다. 모니터가 번호를 다르게 쓰거나 실제로 없는 포트를 알려 오면 `~/.config/mac-control/config.json`의 `display_inputs`로 고칩니다. 값이 `null`이면 그 포트를 숨깁니다. 명령에 반응하지 않는 모니터는 이름에 `false`를 주면 조작 타일 없이 표시합니다.

```json
{ "display_inputs": { "모니터 이름": { "16": "USB-C", "1": null } } }
```

### KVM 스위치 설정

기본은 USB 키보드·마우스가 하나라도 보이면 "맥"으로 봅니다. 맥에 늘 꽂혀 있는 키보드가 따로 있으면 스위치를 따라다니는 장치 이름을 `kvm_devices`에 적습니다. 다른 기기의 이름은 `kvm_other_name`으로 정합니다.

```json
{ "kvm_devices": ["키보드 이름"], "kvm_other_name": "윈도우" }
```

## 접근 제어

로그인이나 토큰이 없습니다. 대신 서버가 다음 요청만 받습니다.

- 보낸 쪽 IP가 이 맥 자신이거나 Tailscale 주소(`100.64.0.0/10`)일 것
- `Host` 헤더가 이 맥의 tailnet 이름·주소일 것 (DNS 리바인딩 방지)
- `Origin` 헤더가 있으면 `Host`와 같을 것 (다른 사이트에서 보낸 요청 방지)

즉 tailnet에 들어와 있는 기기는 누구나 조작할 수 있습니다. 다른 사람과 공유하는 tailnet에서는 ACL로 접근할 기기를 좁혀 두세요.

## 알아 둘 점

- 재생 중인 미디어 조회는 macOS의 비공개 프레임워크(MediaRemote)를 씁니다. 시스템 Ruby에서만 접근이 허용되어 `media.rb`를 `/usr/bin/ruby`로 실행하며, macOS가 바뀌면 깨질 수 있습니다.
- macOS는 재생 명령을 "지금 재생 중"으로 잡힌 앱 하나에만 전달합니다. 그 밖의 앱은 Spotify(Web API)와 Aside의 YouTube 탭만 따로 조작할 수 있습니다.
- 개인용으로 만든 것이라 다른 환경에서는 검증하지 않았습니다.
