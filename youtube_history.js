// Aside 브라우저(YouTube에 로그인된 상태)에서 시청 기록 페이지를 받아, 가장 최근에 본 영상 하나를
// JSON으로 출력한다. mac_control.py가 `aside repl`로 실행한다. YouTube 페이지 구조가 바뀌면 null이 나온다.
const html = await (await fetch("https://www.youtube.com/feed/history")).text();
const match = html.match(/var ytInitialData = (\{.*?\});<\/script>/s);
let last = null;
if (match) {
  const find = (node, key, depth = 0) => {
    if (!node || typeof node !== "object" || depth > 40) return undefined;
    if (key in node) return node[key];
    for (const k of Object.keys(node)) {
      const hit = find(node[k], key, depth + 1);
      if (hit !== undefined) return hit;
    }
  };
  // 문서 순서로 첫 번째 일반 영상(Shorts 제외)이 가장 최근에 본 영상이다.
  (function walk(node, depth) {
    if (last || !node || typeof node !== "object" || depth > 40) return;
    const item = node.lockupViewModel;
    if (item && item.contentType === "LOCKUP_CONTENT_TYPE_VIDEO" && item.contentId) {
      last = {
        id: item.contentId,
        title: find(item.metadata, "title")?.content ?? null,
        channel: (find(item.metadata, "metadataRows") || [])[0]?.metadataParts?.[0]?.text?.content ?? null,
        percent: find(item.contentImage, "thumbnailOverlayProgressBarViewModel")?.startPercent ?? 0,
        length: find(find(item.contentImage, "thumbnailBadgeViewModel") || {}, "text") ?? null,
      };
      return;
    }
    for (const k of Object.keys(node)) walk(node[k], depth + 1);
  })(JSON.parse(match[1]), 0);
}
console.log(JSON.stringify(last));
