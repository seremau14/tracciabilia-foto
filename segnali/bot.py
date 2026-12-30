"""Bot Telegram: segnali live Over 0.5 primo tempo (API-Football)."""
import csv, datetime, json, os, time, urllib.request, urllib.parse, urllib.error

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

STORICO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "storico.csv")
CAMPI = ["id", "data", "ora", "partita", "lega", "minuto", "pressione", "quota", "esito"]

def ora_it():
    # ora italiana (UTC+1, UTC+2 in estate)
    utc = datetime.datetime.now(datetime.timezone.utc)
    anno = utc.year
    inizio = max(datetime.datetime(anno, 3, d, 1, tzinfo=datetime.timezone.utc) for d in range(25, 32) if datetime.date(anno, 3, d).weekday() == 6)
    fine = max(datetime.datetime(anno, 10, d, 1, tzinfo=datetime.timezone.utc) for d in range(25, 32) if datetime.date(anno, 10, d).weekday() == 6)
    return utc + datetime.timedelta(hours=2 if inizio <= utc < fine else 1)

def carica():
    if not os.path.exists(STORICO): return []
    with open(STORICO, newline="", encoding="utf-8") as f: return list(csv.DictReader(f))

def salva(righe):
    with open(STORICO, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPI); w.writeheader(); w.writerows(righe)

def aggiorna_esito(fid, esito):
    righe = carica()
    for r in righe:
        if r["id"] == str(fid) and r["esito"] == "in corso": r["esito"] = esito
    salva(righe)

def blocco(righe, titolo):
    v = sum(r["esito"] == "vinto" for r in righe); p = sum(r["esito"] == "perso" for r in righe)
    if v + p == 0: return f"<b>{titolo}</b>: nessun segnale concluso"
    utile = 0.0; con_quota = 0
    for r in righe:
        if r["esito"] not in ("vinto", "perso"): continue
        try: q = float(r["quota"])
        except ValueError: continue
        con_quota += 1; utile += (q - 1) if r["esito"] == "vinto" else -1
    t = f"<b>{titolo}</b>: ✅ {v} · ❌ {p} · {round(v / (v + p) * 100)}%"
    if con_quota: t += f" · utile {utile:+.2f} € ({con_quota} con quota, 1 € a segnale)"
    return t

def report():
    righe = carica()
    oggi = ora_it().date()
    sett = [r for r in righe if (oggi - datetime.date.fromisoformat(r["data"])).days < 7]
    mese = [r for r in righe if r["data"][:7] == oggi.isoformat()[:7]]
    di_oggi = [r for r in righe if r["data"] == oggi.isoformat()]
    righe_oggi = "\n".join(f"{'✅' if r['esito']=='vinto' else '❌' if r['esito']=='perso' else '⏳'} {r['partita']} ({r['minuto']}', q. {r['quota'] or 'n.d.'})" for r in di_oggi)
    tg("📊 <b>REPORT SEGNALI OVER 0.5 PT</b>\n\n" + "\n".join([blocco(di_oggi, "Oggi"), blocco(sett, "Ultimi 7 giorni"), blocco(mese, "Questo mese"), blocco(righe, "Totale")])
       + (f"\n\n<b>Segnali di oggi</b>\n{righe_oggi}" if righe_oggi else ""))

def main():
    inviati, attesa = set(), {}
    fine = time.time() + DURATA * 60
    if not TOKEN.strip(): print("ERRORE: manca il secret TG_TOKEN"); raise SystemExit(1)
    if not CHAT.strip(): print("ERRORE: manca il secret TG_CHAT"); raise SystemExit(1)
    try:
        me = json.load(urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN.strip()}/getMe", timeout=20))
        print(f"BOT TELEGRAM: @{me['result']['username']}  ->  https://t.me/{me['result']['username']}", flush=True)
    except Exception as e:
        print("Nome bot non leggibile:", e, flush=True)
    if not KEY.strip():
        print("ERRORE: manca il secret API_KEY")
        tg("🔴 Scanner Over 0.5 PT fermo: manca la chiave API-Football.\n"
           "Su GitHub vai in Settings → Secrets and variables → Actions e crea il secret <b>API_KEY</b> con la tua chiave.")
        raise SystemExit(1)
    tg(f"🟢 Scanner Over 0.5 PT avviato per {DURATA} minuti (soglia {THR:g}, quota min {MIN_ODD:g}).", obbligatorio=True)
    print("Messaggio di avvio inviato su Telegram.", flush=True)
    while time.time() < fine:
        if rimaste is not None and rimaste <= RISERVA:
            tg("⚠️ Richieste API-Football quasi finite per oggi: scanner fermato."); chiudi(attesa); return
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
                tg(f"✅ <b>VINTO</b> · {info}"); aggiorna_esito(fid, "vinto"); del attesa[fid]
            elif st in ("HT", "2H"):
                tg(f"❌ <b>Perso</b> (0-0 al 45') · {info}"); aggiorna_esito(fid, "perso"); del attesa[fid]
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
            adesso = ora_it()
            salva(carica() + [dict(id=fid, data=adesso.date().isoformat(), ora=adesso.strftime("%H:%M"), partita=f"{casa} - {ospiti}",
                                   lega=lega, minuto=minuto, pressione=idx, quota=q if q else "", esito="in corso")])
        print(time.strftime("%H:%M"), f"live {len(live)}, candidate {len(cand)}, richieste rimaste {rimaste}")
        time.sleep(OGNI)
    chiudi(attesa)

def chiudi(attesa):
    # segnali ancora aperti: ultimo controllo sull'esito
    if attesa and (rimaste is None or rimaste > 1):
        try:
            for f in api("fixtures?ids=" + "-".join(str(i) for i in list(attesa)[:20])):
                fid = f["fixture"]["id"]; gol_pt = (f.get("score") or {}).get("halftime") or {}
                tot = (gol_pt.get("home") or 0) + (gol_pt.get("away") or 0)
                if gol_pt.get("home") is not None:
                    aggiorna_esito(fid, "vinto" if tot > 0 else "perso")
                    tg(("✅ <b>VINTO</b> · " if tot > 0 else "❌ <b>Perso</b> (0-0 al 45') · ") + attesa.pop(fid))
        except Exception as e: print("Errore verifica esiti:", e)
    report()
    tg("🔴 Scanner Over 0.5 PT terminato.")

if __name__ == "__main__":
    if (os.getenv("SOLO_REPORT") or "").lower() in ("si", "sì", "true", "1"): report()
    else: main()
