// Runs inside a signed-in Yahoo page, like yahoo.js. One GET: the current matchup's dates and running totals.
async ({ league_id, team_id }) => {
  const res = await fetch(`/nba/${league_id}/matchup?date=totals&mid1=${team_id}`);
  if (!res.ok) throw new Error(`Yahoo returned ${res.status} for the matchup page`);
  const doc = new DOMParser().parseFromString(await res.text(), "text/html");
  const table = [...doc.querySelectorAll("table")].find((t) => /FGM\/A/.test(t.textContent) && t.rows.length === 3);
  const links = [...doc.querySelectorAll('a[href*="/matchup?"]')].map((a) => new URLSearchParams(a.getAttribute("href").split("?")[1]));
  const dates = links.map((q) => q.get("date")).filter((d) => /^\d{4}-/.test(d || "")).sort();
  if (!table || !dates.length) return null; // between seasons, or the page changed
  const num = (s) => parseFloat(s.replace(/,/g, "")) || 0; // "-" before the first game
  const sides = {};
  for (const row of [...table.rows].slice(1)) {
    const c = [...row.cells].map((x) => x.textContent.trim());
    const pair = (s) => [num(s.split("/")[0]), num(s.split("/")[1] || "")];
    sides[row.querySelector("a").getAttribute("href").split("/").pop()] = { score: num(c[12]), totals: [...pair(c[1]), ...pair(c[3]), ...c.slice(5, 12).map(num)] };
  }
  return { week: +links.find((q) => q.get("date") === dates[0]).get("week"), start: dates[0], end: dates.at(-1), sides };
}
