const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const script = fs.readFileSync(path.join(__dirname, '../netflix_continue.js'), 'utf8');
const run = new (Object.getPrototypeOf(async function () {}).constructor)('fetch', 'console', script);

async function extract(html) {
  let output;
  await run(async () => ({ ok: true, text: async () => html }), { log: text => { output = JSON.parse(text); } });
  return output;
}

function home(data) {
  const literal = JSON.stringify({ data }).replace(/\\/g, '\\\\').replace(/'/g, "\\'");
  return `<script>netflix.reactContext.models.graphql = JSON.parse('${literal}');</script>`;
}

const edge = name => ({ node: { __ref: name } });
const row = (...names) => ({ __typename: 'PinotCarouselSection', entities: { edges: names.map(edge) } });
const item = (name, title) => ({
  __typename: 'PinotContinueWatchingEntityTreatment', unifiedEntity: { __ref: name }, displayString: title,
});

test('opens the saved episode, not the series or a recommendation', async () => {
  const title = `오늘 본 "Show's" \\ 제목`;
  const html = home({
    recommendation: { __typename: 'PinotStandardBoxshotEntityTreatment' },
    row: row('recommendation', 'continue'),
    continue: item('show', title),
    show: { __typename: 'Show', videoId: 123, currentEpisode: { __ref: 'episode' } },
    episode: { videoId: 456 },
  });
  assert.deepEqual(await extract(html), { id: '456', title });
});

test('skips a series without a saved episode and uses the next movie', async () => {
  const html = home({
    row: row('seriesItem', 'movieItem'),
    seriesItem: item('series', 'Series'),
    series: { __typename: 'Show', videoId: 123 },
    movieItem: item('movie', 'Movie'),
    movie: { __typename: 'Movie', videoId: 789 },
  });
  assert.deepEqual(await extract(html), { id: '789', title: 'Movie' });
});

test('does not return a title on the profile picker or without continue watching items', async () => {
  assert.equal(await extract('<h1>Select profile</h1>'), null);
  assert.equal(await extract(home({ row: row('other'), other: { __typename: 'Movie', videoId: 789 } })), null);
});
