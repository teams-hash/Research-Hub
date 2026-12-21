// Capture a creator's public grid in a LOGGED-OUT browser tab. One snippet, two tabs:
//   https://www.instagram.com/<username>/reels/  -> Reels with VIEW counts (the only logged-out view source)
//   https://www.instagram.com/<username>/        -> every post with its FORMAT (reel / carousel / static),
//                                                   pinned flag and date (from the image alt text)
// Both tabs also return profile stats (followers, following, posts) and the bio.
//
// Playwright MCP: browser_evaluate { function: <this file's text>, filename: "grid_<username>.json" }
//   (use "profile_<username>.json" for the main tab)
// Built-in browser (javascript_tool): await (<this file's text>)()
//   then save the returned JSON unchanged.
//
// logged_out: false means the browser is signed in to Instagram. That is only allowed in the
// plugin's own "instagram-signed-in" browser when the person chose "With my account"; anywhere else,
// discard the result and switch to the isolated logged-out Playwright browser.
// Signed in, the grid keeps loading, so the snippet scrolls further (slowly) to collect more Reels.
async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const reelsTab = /\/reels\/?$/.test(location.pathname);
  const seen = new Map();
  const grab = () => {
    for (const a of document.querySelectorAll('a[href*="/reel/"], a[href*="/p/"]')) {
      const m = a.getAttribute('href').match(/\/(reel|p)\/([A-Za-z0-9_-]+)/);
      if (!m || seen.has(m[2])) continue;
      const labels = [...a.querySelectorAll('svg[aria-label]')].map(s => s.getAttribute('aria-label'));
      const alt = (a.querySelector('img') || {}).alt || '';
      const nums = (a.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
      const date = alt.match(/ on ([A-Z][a-z]+ \d{1,2}, \d{4})/);
      const format = m[1] === 'reel' || labels.some(l => /clip|reel/i.test(l)) || /^Video by/.test(alt) ? 'reel'
        : labels.some(l => /carousel/i.test(l)) ? 'carousel' : 'static';
      seen.set(m[2], {
        shortcode: m[2],
        format,
        views: reelsTab ? (nums[0] || null) : null,
        pinned: labels.some(l => /pin/i.test(l)),
        date_from_alt: date ? date[1] : null,
        alt: alt.slice(0, 240),
      });
    }
  };
  const signedIn = !document.querySelector('a[href*="/accounts/login"], a[href*="/accounts/emailsignup"]');
  const rounds = signedIn ? 12 : 4;
  let still = 0;
  for (let i = 0; i < rounds && still < 2; i++) {
    const before = seen.size;
    grab();
    still = seen.size === before && i > 0 ? still + 1 : 0;
    window.scrollBy(0, 1400);
    await sleep(signedIn ? 2500 + Math.random() * 1500 : 1800);
  }
  grab();
  const meta = document.querySelector('meta[property="og:description"]') || document.querySelector('meta[name="description"]');
  const header = document.querySelector('header');
  return {
    username: location.pathname.split('/').filter(Boolean)[0],
    url: location.href,
    tab: reelsTab ? 'reels' : 'posts',
    logged_out: !!document.querySelector('a[href*="/accounts/login"], a[href*="/accounts/emailsignup"]'),
    profile_meta: meta ? meta.content : null,
    bio: header ? header.innerText.slice(0, 1500) : null,
    captured_at: new Date().toISOString(),
    items: [...seen.values()],
  };
}
