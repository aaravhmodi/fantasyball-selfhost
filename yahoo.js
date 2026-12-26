// Runs inside a signed-in Yahoo page. Read-only: every request is a GET of a normal league page.
async ({ league_id, team_id, season, known }) => {
  const base = `/nba/${league_id}`;
  const get = async (path) => {
    await new Promise((r) => setTimeout(r, 1000)); // Yahoo refuses everything for a while if asked too fast
    const res = await fetch(path);
    if (!res.ok) throw new Error(`Yahoo returned ${res.status} for ${path}`);
    return new DOMParser().parseFromString(await res.text(), "text/html");
  };
  const text = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");
  const num = (s) => {
    const v = parseFloat(String(s).replace(/,/g, ""));
    return isNaN(v) ? null : v;
  };
  const players = {};

  // status T = rostered, A = available
  const grab = async (key, window, status, maxPages) => {
    for (let page = 0; page < maxPages; page++) {
      const doc = await get(
        `${base}/players?status=${status}&pos=P&cut_type=9&stat1=${window}&myteam=0&sort=AR&sdir=1&count=${page * 25}`
      );
      const table = [...doc.querySelectorAll("table")].find((t) => t.querySelector("a.name"));
      if (!table) return;
      const heads = [...table.rows[1].cells].map((c) => c.textContent.replace(/[\s*]+/g, ""));
      const rows = [...table.rows].slice(2).filter((r) => r.querySelector("a.name"));
      for (const row of rows) {
        const cell = (h) => (heads.includes(h) ? text(row.cells[heads.indexOf(h)]) : "");
        const link = row.querySelector("a.name");
        const id = link.pathname.split("/").pop();
        const p = (players[id] = players[id] || { id, name: text(link) });
        const who = row.cells[heads.indexOf("Players")];
        const m = text(who).match(/([A-Z]{2,3}) - ((?:PG|SG|SF|PF|C)(?:,(?:PG|SG|SF|PF|C))*)/);
        p.nba = m ? m[1] : "";
        p.pos = m ? m[2] : "";
        p.status =
          [...who.querySelectorAll("span,abbr")].map(text).find((s) => /^(O|Q|GTD|INJ|NA|D|OUT|SUSP|DTD|P)$/.test(s)) || "";
        const owner = row.cells[heads.indexOf("RosterStatus")];
        const ownerLink = owner.querySelector(`a[href*="${base}/"]`);
        p.owner_id = ownerLink ? +ownerLink.pathname.split("/")[3] : null;
        p.owner = text(owner);
        p.preseason = num(cell("Pre-Season"));
        const [fgm, fga] = cell("FGM/A").split("/").map(num);
        const [ftm, fta] = cell("FTM/A").split("/").map(num);
        p[key] = {
          gp: num(cell("GP")), fgm, fga, ftm, fta, tpm: num(cell("3PTM")), pts: num(cell("PTS")),
          reb: num(cell("REB")), ast: num(cell("AST")), st: num(cell("ST")), blk: num(cell("BLK")), to: num(cell("TO")),
        };
      }
      if (rows.length < 25) return;
    }
  };
  const windows = { year: `S_AS_${season}`, last30: "S_AL30", proj: "S_PSR", last_year: `S_AS_${season - 1}` };
  for (const [key, window] of Object.entries(windows)) {
    await grab(key, window, "T", 12);
    await grab(key, window, "A", 5);
  }

  // The draft, finished weeks and old moves never change, so anything in `known` is not asked for again.
  const draft = { ...known.draft };
  const draftTables = Object.keys(draft).length ? [] : (await get(`${base}/draftresults?drafttab=team`)).querySelectorAll("table");
  for (const table of draftTables)
    for (const row of [...table.rows].slice(1)) {
      const m = text(row).match(/\((\d+)\)\s*(.+?) \(/);
      if (m) draft[m[2]] = { team: text(table.rows[0]), pick: +m[1] };
    }

  // Every add, drop and trade, newest first. A trade is one entry per side: who received which players.
  const moveKey = (m) => [m.type, m.team, m.when, ...m.players.map((p) => p.id).sort()].join();
  const seen = new Set((known.moves || []).map(moveKey));
  let moves = [], allMoves = !!known.all_moves;
  for (let page = 0; page < 60; page++) {
    const before = moves.length;
    const doc = await get(`${base}/transactions?transactionsfilter=all&count=${page * 25}`);
    const rows = [...doc.querySelectorAll("table tr")].filter((r) => r.querySelector('a[href*="/nba/players/"]'));
    for (const row of rows) {
      const team = [...row.querySelectorAll("a")].map((a) => a.getAttribute("href") || "").map((x) => x.match(new RegExp(`${base}/(\\d+)$`))).find(Boolean);
      const when = text(row.querySelector(".F-timestamp"));
      const links = [...row.querySelectorAll('a[href*="/nba/players/"]')].filter((a) => text(a) && !a.classList.contains("playernote"));
      const who = (a) => ({ id: a.getAttribute("href").match(/players\/(\d+)/)[1], name: text(a) });
      if (!team || /Vetoed/.test(text(row))) continue;
      if (/Traded to/.test(text(row))) moves.push({ type: "trade", team: +team[1], when, players: links.map(who) });
      else
        for (const a of links)
          moves.push({ type: /^To /.test(text(a.parentElement.querySelector("h6"))) ? "drop" : "add", team: +team[1], when, players: [who(a)] });
    }
    if (!rows.length) allMoves = true;
    const fresh = moves.slice(before).filter((m) => !seen.has(moveKey(m)));
    const overlap = fresh.length < moves.length - before;
    moves = moves.slice(0, before).concat(fresh);
    if (!rows.length || (overlap && known.all_moves)) break;
  }
  moves = moves.concat(known.moves || []);

  const body = text((await get(`${base}/${team_id}`)).body);
  // Final category totals of every finished week: {week: {team id: {opp, score, cats}}}
  const teams = [...new Set(Object.values(players).map((p) => p.owner_id).filter(Boolean))];
  const weeks = { ...known.weeks };
  const current = +(body.match(/Week (\d+) vs/) || [0, 0])[1];
  for (let week = 1; week < current; week++) {
    if (weeks[week]) continue;
    const found = {};
    for (const t of teams) {
      if (found[t]) continue;
      const doc = await get(`${base}/matchup?week=${week}&mid1=${t}`);
      const table = [...doc.querySelectorAll("table")].find((x) => /FG%/.test(x.textContent) && x.rows.length === 3);
      if (!table) break;
      const sides = [...table.rows].slice(1).map((r) => {
        const c = [...r.cells].map(text);
        return { id: +r.querySelector("a").getAttribute("href").split("/").pop(), score: num(c[12]), cats: [2, 4, 5, 6, 7, 8, 9, 10, 11].map((i) => num(c[i])), fga: num(c[1].split("/")[1]) };
      });
      sides.forEach((s, i) => (found[s.id] = { opp: sides[1 - i].id, score: s.score, cats: s.cats, fga: s.fga }));
    }
    if (Object.keys(found).length === teams.length) weeks[week] = found;
  }

  const record = body.match(/(\d+-\d+-\d+?)\s*(\d{1,2}(?:st|nd|rd|th)) Place/);
  const status = [/You have used \d+ of your \d+ player adds[^.]*/, /You have used \d+ of \d+ IL[^.]*/, /Waiver Priority: \w+/, /You have proposed a trade to .+?(?= View Proposed)/]
    .map((re) => (body.match(re) || [""])[0])
    .filter(Boolean);

  // Latest news note per player: each fantasy team's notes page, then free agents. Missing news is not an error.
  const news = {};
  const pages = teams.map((t) => [`${base}/${t}/playernotes?notetab=MY`, 3]).concat([[`${base}/${team_id}/playernotes?notetab=FA`, 3]]);
  for (const [path, maxPages] of pages)
    for (let page = 0; page < maxPages; page++) {
      const doc = await get(`${path}&pos=ALL&count=${page * 9}`).catch(() => null);
      const items = doc ? [...doc.querySelectorAll("#yspmaincontent li")].filter((li) => li.querySelector("a.name")) : [];
      for (const li of items) {
        const id = li.querySelector("a.name").dataset.ysPlayerid;
        const [head, main] = li.children[0].querySelector("div").children;
        const advice = text(main).split(/Advice\s*:/)[1] || "";
        if (!news[id])
          news[id] = { headline: text(head), advice: advice.split(/Rotowire\.com|Rotoworld/)[0].trim().slice(0, 500), when: text(main.querySelector(".F-timestamp")) };
      }
      if (items.length < 9) break;
    }
  return { players: Object.values(players), draft, moves, all_moves: allMoves, weeks, status, record: record ? record.slice(1) : null, news };
}
