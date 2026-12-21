// Capture the caption and the comment sample a LOGGED-OUT visitor sees on a post or Reel page
// (https://www.instagram.com/p/<code>/ or /reel/<code>/). Logged-out pages show only the first
// ~10-15 comments, so this is a SAMPLE, never "all comments".
//
// Privacy: commenter usernames are NOT returned. Each comment keeps its text, likes, time and
// whether the creator wrote it (creator replies matter for engagement analysis; who else commented does not).
//
// Playwright MCP: browser_evaluate { function: <this file's text>, filename: "comments_<code>.json" }
// Built-in browser (javascript_tool): await (<this file's text>)()
async () => {
  await new Promise(r => setTimeout(r, 1500));
  const ogUrl = (document.querySelector('meta[property="og:url"]') || {}).content || location.href;
  const m = ogUrl.match(/instagram\.com\/(?:([^/]+)\/)?(?:p|reel)\/([A-Za-z0-9_-]+)/);
  const author = m && m[1] ? m[1] : null;
  const rows = [];
  for (const t of document.querySelectorAll('time[datetime]')) {
    // Largest ancestor that still holds only this one timestamp = the whole comment block
    // (username, age, text, like count, Reply), without merging into neighbouring comments.
    let el = t;
    while (el.parentElement && el.parentElement.querySelectorAll('time').length === 1) el = el.parentElement;
    const lines = (el.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
    const user = lines[0];
    // Comment blocks start with a link to the commenter's profile; the post-date block does not.
    if (!user || !/^[A-Za-z0-9._]{1,30}$/.test(user) || !el.querySelector(`a[href="/${user}/"]`)) continue;
    let likes = 0;
    const body = [];
    for (const l of lines.slice(2)) {
      if (/^(Like|Reply|See translation|Verified)$/i.test(l)) continue;
      const lm = l.match(/^([\d,.]+[KM]?) likes?$/i);
      if (lm) { likes = lm[1]; continue; }
      if (/^View (all )?\d* ?repl(y|ies)/i.test(l)) continue;
      body.push(l);
    }
    rows.push({ at: t.getAttribute('datetime'), is_creator: !!author && user === author, text: body.join('\n'), likes });
  }
  const capIdx = rows.findIndex(r => r.is_creator);
  const caption = capIdx >= 0 ? rows.splice(capIdx, 1)[0] : null;
  return {
    url: location.href.split('?')[0],
    shortcode: m ? m[2] : null,
    author,
    logged_out: !!document.querySelector('a[href*="/accounts/login"]'),
    captured_at: new Date().toISOString(),
    caption: caption ? caption.text : null,
    posted_at: caption ? caption.at : null,
    comments_visible: rows.length,
    note: 'Logged-out comment sample (first comments Instagram shows), not the full thread. Usernames omitted.',
    comments: rows,
  };
}
