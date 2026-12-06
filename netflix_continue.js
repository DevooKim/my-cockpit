// Aside의 로그인 상태로 홈을 읽되, 브라우저 탭은 열지 않는다.
const response = await fetch("https://www.netflix.com/browse");
if (!response.ok) throw new Error(`Netflix 홈 응답: ${response.status}`);
const html = await response.text();
// shortcut: Netflix 홈의 내부 데이터 형식이 바뀌면 이어 보기 추출기를 갱신한다.
const literal = html.match(/netflix\.reactContext\.models\.graphql\s*=\s*JSON\.parse\('((?:\\[\s\S]|[^'\\])*)'\)/)?.[1];
let last = null;
if (literal) {
  // 홈에 담긴 JS 문자열을 실행하지 않고 JSON으로만 읽는다.
  const quoted = literal.replace(/\\(?:x[\da-f]{2}|[\s\S])|"/gi, token =>
    token === '"' ? '\\"' : token === "\\'" ? "'" : token.startsWith("\\x") ? "\\u00" + token.slice(2) : token);
  const { data } = JSON.parse(JSON.parse('"' + quoted + '"'));
  const rows = Object.values(data ?? {}).filter(item => item?.__typename === "PinotCarouselSection");
  for (const row of rows) {
    for (const { node } of row.entities?.edges ?? []) {
      const item = data[node?.__ref];
      if (item?.__typename !== "PinotContinueWatchingEntityTreatment") continue;
      const video = data[item.unifiedEntity?.__ref];
      // 시리즈 ID가 아니라 Netflix가 이어 보라고 지정한 회차의 ID를 연다.
      const playback = video?.__typename === "Show" ? data[video.currentEpisode?.__ref] : video;
      if (Number.isSafeInteger(playback?.videoId) && playback.videoId > 0 && item.displayString) {
        last = { id: String(playback.videoId), title: item.displayString };
        break;
      }
    }
    if (last) break;
  }
}
console.log(JSON.stringify(last));
