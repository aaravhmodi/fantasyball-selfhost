// Runs on a Basketball-Reference season page; returns {player name: {stat: value}}.
() => {
  const table = [...document.querySelectorAll("table")].sort((a, b) => b.rows.length - a.rows.length)[0];
  const out = {};
  for (const row of table.tBodies[0].rows) {
    const name = row.querySelector('[data-stat="name_display"]')?.textContent.trim();
    if (!name || name === "Player" || out[name]) continue; // traded players: the first row is the season total
    out[name] = {};
    for (const c of row.cells) {
      const v = parseFloat(c.textContent);
      if (!isNaN(v)) out[name][c.dataset.stat] = v;
    }
  }
  return out;
}
