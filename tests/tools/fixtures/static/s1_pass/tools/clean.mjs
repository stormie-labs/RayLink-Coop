const re = /2026-11-18\/\//g; // the pattern is data
const s = `TZ ${re} // R32`;
const t = 'b62'.replace(/"R32"/, '"x"'); /* a quote inside a pattern */
