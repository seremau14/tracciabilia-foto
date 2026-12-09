"""Bot Telegram: segnali live Over 0.5 primo tempo (API-Football)."""
import json, os, time, urllib.request, urllib.parse, urllib.error

KEY = os.getenv("API_KEY", ""); TOKEN = os.getenv("TG_TOKEN", ""); CHAT = os.getenv("TG_CHAT", "")
THR = float(os.getenv("SOGLIA") or 60)        # soglia indice di pressione 0-100
MIN_ODD = float(os.getenv("QUOTA_MIN") or 1.6)  # quota minima Over 0.5 PT
DA, A = int(os.getenv("DAL_MINUTO") or 15), int(os.getenv("AL_MINUTO") or 38)
OGNI = int(os.getenv("OGNI_SECONDI") or 180)  # pausa tra un giro e l'altro
DURATA = int(os.getenv("DURATA_MINUTI") or 90)
MAX = int(os.getenv("MAX_PARTITE") or 5)      # partite analizzate per giro
RISERVA = int(os.getenv("RICHIESTE_RISERVA") or 3)
SOLO_CON_QUOTA = (os.getenv("SOLO_CON_QUOTA") or "no").lower() in ("si", "sì", "true", "1")

rimaste = None

def api(path):
    global rimaste
    req = urllib.request.Request("https://v3.football.api-sports.io/" + path, headers={"x-apisports-key": KEY})
    with urllib.request.urlopen(req, timeout=30) as r:
        h = r.headers.get("x-ratelimit-requests-remaining")
        if h and h.isdigit(): rimaste = int(h)
        j = json.load(r)
    err = j.get("errors")
    if err and (len(err) if isinstance(err, (list, dict)) else True):
        raise RuntimeError(str(err))
    return j.get("response") or []

def tg(testo, obbligatorio=False):
    data = urllib.parse.urlencode({"chat_id": CHAT.strip(), "text": testo, "parse_mode": "HTML", "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN.strip()}/sendMessage", data, timeout=20)
        return True
    except urllib.error.HTTPError as e:
        motivo = e.read().decode(errors="ignore")
    except Exception as e:
        motivo = str(e)
    print("ERRORE TELEGRAM:", motivo, flush=True)
    if obbligatorio:
        if "Unauthorized" in motivo or "Not Found" in motivo: print(">> Il secret TG_TOKEN e' sbagliato.")
        elif "chat not found" in motivo: print(">> Il secret TG_CHAT e' sbagliato, oppure non hai premuto Avvia nella chat del bot.")
        raise SystemExit(1)
    return False

def n(v):
    try: return float(str(v or 0).replace("%", ""))
    except ValueError: return 0.0

def statistiche(fid):
    t = dict(tiri=0, porta=0, area=0, corner=0, xg=0.0)
    mappa = {"Total Shots": "tiri", "Shots on Goal": "porta", "Shots insidebox": "area", "Corner Kicks": "corner", "expected_goals": "xg"}
    for sq in api(f"fixtures/statistics?fixture={fid}"):
        for s in sq.get("statistics") or []:
            if s.get("type") in mappa: t[mappa[s["type"]]] += n(s.get("value"))
    return t

def pressione(t, minuto):
    raw = 3 * t["porta"] + 1.5 * t["area"] + t["tiri"] + t["corner"] + 8 * t["xg"]
    return min(100, round(raw / max(minuto, 1) * 50))

def quota(fid):
    r = api(f"odds/live?fixture={fid}")
    if not r: return None
    for b in r[0].get("odds") or []:
        nome = (b.get("name") or "").lower()
        if ("1st half" in nome or "first half" in nome) and ("over" in nome or "goals" in nome):
            for v in b.get("values") or []:
                if "over" in str(v.get("value")).lower() and (str(v.get("handicap")) == "0.5" or "0.5" in str(v.get("value"))) and not v.get("suspended"):
                    return n(v.get("odd"))
    return None

def main():
    inviati, attesa = set(), {}
    fine = time.time() + DURATA * 60
    if not KEY.strip(): print("ERRORE: manca il secret API_KEY"); raise SystemExit(1)
    if not TOKEN.strip(): print("ERRORE: manca il secret TG_TOKEN"); raise SystemExit(1)
    if not CHAT.strip(): print("ERRORE: manca il secret TG_CHAT"); raise SystemExit(1)
    tg(f"🟢 Scanner Over 0.5 PT avviato per {DURATA} minuti (soglia {THR:g}, quota min {MIN_ODD:g}).", obbligatorio=True)
    print("Messaggio di avvio inviato su Telegram.", flush=True)
    while time.time() < fine:
        if rimaste is not None and rimaste <= RISERVA:
            tg("⚠️ Richieste API-Football quasi finite per oggi: scanner fermato."); return
        try:
            live = api("fixtures?live=all")
        except Exception as e:
            print("Errore elenco live:", e); time.sleep(OGNI); continue
        partite = {f["fixture"]["id"]: f for f in live}
        # esiti dei segnali già inviati
        for fid, info in list(attesa.items()):
            f = partite.get(fid)
            if not f: continue
            st, gol = f["fixture"]["status"]["short"], (f["goals"]["home"] or 0) + (f["goals"]["away"] or 0)
            if gol > 0 and st in ("1H", "HT"):
                tg(f"✅ <b>VINTO</b> · {info}"); del attesa[fid]
            elif st in ("HT", "2H"):
                tg(f"❌ <b>Perso</b> (0-0 al 45') · {info}"); del attesa[fid]
        cand = [f for f in live if f["fixture"]["status"]["short"] == "1H"
                and (f["goals"]["home"] or 0) + (f["goals"]["away"] or 0) == 0
                and DA <= (f["fixture"]["status"]["elapsed"] or 0) <= A
                and f["fixture"]["id"] not in inviati]
        cand.sort(key=lambda f: -(f["fixture"]["status"]["elapsed"] or 0))
        for f in cand[:MAX]:
            if rimaste is not None and rimaste <= RISERVA: break
            fid, minuto = f["fixture"]["id"], f["fixture"]["status"]["elapsed"]
            try:
                t = statistiche(fid); idx = pressione(t, minuto)
                if idx < THR: continue
                q = quota(fid)
            except Exception as e:
                print("Errore partita", fid, e); continue
            if (q is None and SOLO_CON_QUOTA) or (q is not None and q < MIN_ODD): continue
            casa, ospiti = f["teams"]["home"]["name"], f["teams"]["away"]["name"]
            lega = f"{f['league']['name']} ({f['league']['country']})"
            tg(f"🔔 <b>SEGNALE OVER 0.5 PT</b>\n\n⚽ <b>{casa} - {ospiti}</b>\n🏆 {lega}\n⏱ {minuto}' · 0-0\n"
               f"🔥 Pressione <b>{idx}/100</b>\n💰 Quota: <b>{q if q else 'n.d.'}</b>\n\n"
               f"Tiri {t['tiri']:.0f} · In porta {t['porta']:.0f} · In area {t['area']:.0f} · Corner {t['corner']:.0f} · xG {t['xg']:.2f}")
            inviati.add(fid); attesa[fid] = f"{casa} - {ospiti}"
        print(time.strftime("%H:%M"), f"live {len(live)}, candidate {len(cand)}, richieste rimaste {rimaste}")
        time.sleep(OGNI)
    tg("🔴 Scanner Over 0.5 PT terminato.")

if __name__ == "__main__":
    main()
