import { useEffect, useState } from "preact/hooks";
import { api, forgetAll, session, type DeviceSession } from "../api";
import { Icon } from "../ui";
import { shareInvite } from "./Friends";
import { setThemePref, themePref, type ThemePref } from "../theme";

const THEMES: [ThemePref, string][] = [["auto", "Automatico"], ["light", "Chiaro"], ["dark", "Scuro"]];

const isStandalone = () =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as unknown as { standalone?: boolean }).standalone === true;
const isIOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent);
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const pad = "=".repeat((4 - (base64url.length % 4)) % 4);
  const raw = atob((base64url + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

/** User agent in breve: «Safari su iPhone». */
export function shortAgent(ua: string | null): string {
  if (!ua) return "Dispositivo sconosciuto";
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? "Android"
    : /Windows/.test(ua) ? "Windows" : /Mac OS X|Macintosh/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "";
  const br = /Edg\//.test(ua) ? "Edge" : /Firefox|FxiOS/.test(ua) ? "Firefox" : /Chrome|CriOS/.test(ua) ? "Chrome"
    : /Safari/.test(ua) ? "Safari" : "Browser";
  return os ? `${br} su ${os}` : br;
}

/** Impostazioni: notifiche push dell'app e uscita. */
export function SettingsSheet({ onClose }: { onClose: () => void }) {
  const [state, setState] = useState<"checking" | "off" | "on" | "unsupported" | "needs-home" | "denied">("checking");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [nameMsg, setNameMsg] = useState<string | null>(null);
  const [theme, setTheme] = useState<ThemePref>(themePref());
  const chooseTheme = (t: ThemePref) => { setThemePref(t); setTheme(t); };
  useEffect(() => { api.me().then((m) => setName(m.name)).catch(() => {}); }, []);
  const saveName = async () => {
    try { setNameMsg(`Ora ti chiami ${(await api.rename(name.trim())).name}.`); } catch (e) { setNameMsg((e as Error).message); }
  };
  const invite = async () => {
    try { setNameMsg(await shareInvite()); } catch (e) { setNameMsg((e as Error).message); }
  };

  const check = async () => {
    if (isIOS() && !isStandalone()) return setState("needs-home");
    if (!pushSupported()) return setState("unsupported");
    if (Notification.permission === "denied") return setState("denied");
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (!sub) return setState("off");
    const s = await api.pushStatus(sub.endpoint).catch(() => null);
    setState(s?.this_device ? "on" : "off");
  };
  useEffect(() => { check(); }, []);

  const enable = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const perm = await Notification.requestPermission();  // deve partire dal tocco dell'utente
      if (perm !== "granted") {
        setState(perm === "denied" ? "denied" : "off");
        return;
      }
      const reg = await navigator.serviceWorker.ready;
      const { public_key } = await api.pushKey();
      const sub = (await reg.pushManager.getSubscription())
        ?? await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(public_key) });
      await api.pushSubscribe(sub.toJSON());
      setState("on");
      setMsg("Notifiche attive su questo telefono.");
    } catch (e) {
      setMsg(`Non sono riuscito ad attivarle: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const disable = async () => {
    setBusy(true);
    try {
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      if (sub) {
        await api.pushUnsubscribe(sub.endpoint);
        await sub.unsubscribe();
      }
      setState("off");
      setMsg("Notifiche disattivate su questo telefono.");
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const { sent } = await api.pushTest();
      setMsg(sent > 1
        ? `Inviata ai tuoi ${sent} dispositivi: dovrebbe arrivare tra qualche secondo.`
        : "Inviata: dovrebbe arrivare tra qualche secondo. Se non arriva, controlla le notifiche di PokeVault nelle impostazioni del telefono.");
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const [devices, setDevices] = useState<DeviceSession[] | null>(null);
  const [devMsg, setDevMsg] = useState<string | null>(null);
  const [confirmOthers, setConfirmOthers] = useState(false);
  const loadDevices = () => api.sessions().then((r) => setDevices(r.sessions)).catch(() => setDevices([]));
  useEffect(() => { loadDevices(); }, []);
  const closeDevice = async (id: number) => {
    try { await api.closeSession(id); setDevMsg("Dispositivo scollegato."); } catch (e) { setDevMsg((e as Error).message); }
    loadDevices();
  };
  const logoutOthers = async () => {
    setConfirmOthers(false);
    try {
      const { closed } = await api.logoutOthers();
      setDevMsg(closed === 1 ? "Scollegato 1 altro dispositivo." : `Scollegati ${closed} altri dispositivi.`);
    } catch (e) { setDevMsg((e as Error).message); }
    loadDevices();
  };

  const logout = async () => {
    await api.logout().catch(() => {});
    forgetAll();
    session.known = false;
    location.reload();
  };

  return (
    <div class="modal" onClick={onClose}>
      <div class="modal-card" onClick={(e) => e.stopPropagation()}>
        <h2>Impostazioni</h2>

        <h3>Aspetto</h3>
        <div class="segmented flush" role="radiogroup" aria-label="Tema">
          {THEMES.map(([id, label]) => (
            <button role="radio" aria-checked={theme === id} class={theme === id ? "on" : ""} onClick={() => chooseTheme(id)}>{label}</button>
          ))}
        </div>
        <p class="muted small">Automatico segue il tema chiaro o scuro del telefono.</p>

        <h3><Icon name="bell" size={18} /> Notifiche</h3>
        <p class="muted small">Gli avvisi arrivano solo come notifica dell'app: prezzi cambiati delle carte che segui, carte
          della lista desideri sotto il tuo prezzo e proposte di scambio. Attivale su ogni telefono su cui vuoi riceverli.</p>
        {state === "checking" && <p class="muted">Controllo…</p>}
        {state === "needs-home" && (
          <p class="info-box"><Icon name="info" size={18} /><span>Su iPhone le notifiche funzionano solo dall'app sulla
            schermata Home: in Safari tocca <b>Condividi → Aggiungi alla schermata Home</b>, apri PokeVault dall'icona e torna qui.</span></p>
        )}
        {state === "unsupported" && <p class="muted">Questo browser non supporta le notifiche push.</p>}
        {state === "denied" && (
          <p class="info-box"><Icon name="info" size={18} /><span>Le notifiche sono bloccate: riattivale da
            <b> Impostazioni → Notifiche → PokeVault</b> sull'iPhone, poi torna qui.</span></p>
        )}
        {state === "off" && <button class="btn primary" onClick={enable} disabled={busy}>Attiva notifiche</button>}
        {state === "on" && (
          <>
            <div class="row gap">
              <span class="pill gold"><Icon name="check" size="1em" /> Attive su questo telefono</span>
              <button class="mini danger" onClick={disable} disabled={busy}>Disattiva</button>
            </div>
            <button class="btn ghost" onClick={test} disabled={busy}><Icon name="bell" size={18} /> Invia notifica di prova</button>
          </>
        )}
        {msg && <p class="small">{msg}</p>}

        <h3>Il tuo nome</h3>
        <p class="muted small">È il nome che vedono i tuoi amici.</p>
        <div class="row gap">
          <input class="input" value={name} maxLength={30} onInput={(e) => setName((e.target as HTMLInputElement).value)} />
          <button class="btn ghost" onClick={saveName} disabled={name.trim().length < 2}>Salva</button>
        </div>
        <button class="btn ghost" onClick={invite}><Icon name="users" size={18} /> Invita un amico</button>
        {nameMsg && <p class="small">{nameMsg}</p>}

        <h3>Dispositivi</h3>
        <p class="muted small">I dispositivi su cui hai effettuato l'accesso.</p>
        {devices?.map((d) => (
          <div class="row gap" key={d.id}>
            <span class="small">
              <b>{shortAgent(d.user_agent)}</b>{d.current && <> · <span class="pill gold">Questo dispositivo</span></>}
              <br /><span class="muted">Ultimo accesso: {new Date(d.last_seen_at).toLocaleDateString("it-IT")}</span>
            </span>
            {!d.current && <button class="mini danger" onClick={() => closeDevice(d.id)}>Chiudi</button>}
          </div>
        ))}
        {devices && devices.some((d) => !d.current) && (confirmOthers ? (
          <div class="row gap">
            <span class="small">Scollegare tutti gli altri dispositivi?</span>
            <button class="mini danger" onClick={logoutOthers}>Sì, esci</button>
            <button class="mini" onClick={() => setConfirmOthers(false)}>Annulla</button>
          </div>
        ) : (
          <button class="btn ghost" onClick={() => setConfirmOthers(true)}>Esci da tutti gli altri dispositivi</button>
        ))}
        {devMsg && <p class="small">{devMsg}</p>}

        <h3>Account</h3>
        <button class="btn ghost" onClick={logout}><Icon name="logout" size={18} /> Esci da PokeVault</button>
        <button class="btn primary" onClick={onClose}>Chiudi</button>
      </div>
    </div>
  );
}
