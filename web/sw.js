// 일부 안드로이드 브라우저는 서비스 워커가 있어야 "앱 설치"를 내준다. 그 조건만 채우는 빈 워커다.
// 아무것도 보관하지 않고 요청을 가로채지도 않으므로, 대시보드는 항상 서버의 최신 페이지를 받는다.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
