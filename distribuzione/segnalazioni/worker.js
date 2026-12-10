// Servizio che riceve le segnalazioni dall'app SentiaVMS e le salva in un repository GitHub PRIVATO:
// il file con i dati per l'analisi come segnalazioni/<codice>.zip, la descrizione come issue con un collegamento.
// Il codice di accesso a GitHub sta solo qui (segreto GITHUB_TOKEN), mai nell'app.
// Variabili: REPO ("proprietario/nome", privato), GITHUB_API (solo per le prove), LIMITE (rate limit, facoltativo).

const MAX_FILE = 6 * 1024 * 1024;       // byte del file, gia' decodificato
const MAX_CORPO = 60000;
const MAX_TITOLO = 120;

function risposta(stato, dati) {
  return new Response(JSON.stringify(dati), { status: stato, headers: { "content-type": "application/json" } });
}

async function github(env, metodo, percorso, corpo) {
  const base = env.GITHUB_API || "https://api.github.com";
  const r = await fetch(base + percorso, {
    method: metodo,
    headers: {
      "authorization": "Bearer " + env.GITHUB_TOKEN,
      "accept": "application/vnd.github+json",
      "user-agent": "sentiavms-segnalazioni",
      "content-type": "application/json",
    },
    body: JSON.stringify(corpo),
  });
  if (!r.ok) throw new Error("github " + r.status);
  return r.json();
}

export default {
  async fetch(req, env) {
    if (req.method !== "POST" || new URL(req.url).pathname !== "/segnalazione") return risposta(404, { ok: false });
    if (env.LIMITE) {
      const ip = req.headers.get("cf-connecting-ip") || "?";
      const { success } = await env.LIMITE.limit({ key: ip });
      if (!success) return risposta(429, { ok: false, errore: "troppe" });
    }
    if (Number(req.headers.get("content-length") || 0) > MAX_FILE * 1.5) return risposta(413, { ok: false, errore: "grande" });
    let d;
    try { d = await req.json(); } catch { return risposta(400, { ok: false, errore: "formato" }); }
    const titolo = typeof d.titolo === "string" ? d.titolo.trim().slice(0, MAX_TITOLO) : "";
    const corpo = typeof d.corpo === "string" ? d.corpo.slice(0, MAX_CORPO) : "";
    const file = typeof d.file === "string" ? d.file : "";
    if (!titolo || !corpo || !/^[A-Za-z0-9+/=]*$/.test(file) || file.length * 0.75 > MAX_FILE) {
      return risposta(400, { ok: false, errore: "formato" });
    }
    const ora = new Date().toISOString().replace(/[-:]/g, "").slice(0, 15);
    const codice = ora + "-" + crypto.randomUUID().slice(0, 8);
    try {
      let link = "";
      if (file) {
        const f = await github(env, "PUT", `/repos/${env.REPO}/contents/segnalazioni/${codice}.zip`,
                               { message: "Segnalazione " + codice, content: file });
        link = f.content && f.content.html_url ? f.content.html_url : "";
      }
      const testo = corpo + "\n\n---\nCodice: `" + codice + "`" + (link ? "\nDati per l'analisi: " + link : "\nSenza dati per l'analisi.");
      const issue = await github(env, "POST", `/repos/${env.REPO}/issues`, { title: titolo, body: testo, labels: ["segnalazione"] });
      return risposta(200, { ok: true, codice, numero: issue.number });
    } catch (e) {
      return risposta(502, { ok: false, errore: "salvataggio" });     // mai dettagli: niente codici nelle risposte
    }
  },
};
