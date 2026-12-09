// Ponte per l'app Segnali Over 0.5 PT: inoltra le richieste ad API-Football
const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Headers': '*',
  'Access-Control-Allow-Methods': 'GET, OPTIONS'
};
export default {
  async fetch(req) {
    if (req.method === 'OPTIONS') return new Response(null, { headers: CORS });
    const u = new URL(req.url);
    const r = await fetch('https://v3.football.api-sports.io' + u.pathname + u.search, {
      headers: { 'x-apisports-key': req.headers.get('x-apisports-key') || '' }
    });
    return new Response(r.body, {
      status: r.status,
      headers: { ...CORS, 'Content-Type': 'application/json' }
    });
  }
};
