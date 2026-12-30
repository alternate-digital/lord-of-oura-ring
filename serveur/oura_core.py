"""oura_core — briques partagées par le portail (oura_web) et le job nightly (derive_night).

Bibliothèque standard uniquement : le portail tourne dans un venv minimal
(fastapi/uvicorn/httpx) et le job nightly avec le python3 du système.

Conventions des données brutes (open_oura, décodées à l'ingestion) :
- `ring_timestamp` (rt) est en DÉCISECONDES depuis le démarrage de l'anneau ;
- les événements agrégés portent l'horodatage de FIN de leur fenêtre :
  `hrv_event` (N bins de 5 min) et `activity_information` (N bins de 1 min)
  couvrent les N×pas qui PRÉCÈDENT rt (vérifié par recoupement avec les
  battements du tag 96 et avec le mouvement du tag 71).
"""
import bisect
import json
import math
import statistics

# ---------------------------------------------------------------- tags (décimal)
T_RING_START = 65
T_TIME_SYNC = 66
T_DEBUG_EVENT = 67
T_STATE = 69
T_TEMP = 70
T_MOTION = 71
T_ACTIVITY = 80
T_WEAR = 83
T_BLE = 91
T_USER_INFO = 92
T_HRV = 93
T_IBI = 96
T_DEBUG_DATA = 97
T_TEMP_PERIOD = 105
T_MOTION_PERIOD = 107
T_FEATURE = 108
T_ACM = 114
T_EHR_TRACE = 115
T_SLEEP_TEMP = 117
T_BEDTIME = 118
T_SELF_TEST = 121
T_GREEN_IBI = 128
T_SCAN_START = 130
T_SCAN_END = 131
T_RTC = 133
T_SPO2_RPI = 139

TAG_NAMES = {65: "ring_start", 66: "time_sync", 67: "debug_event", 69: "state_change",
             70: "temp_event", 71: "motion_event", 80: "activity_information",
             83: "wear_event", 91: "ble_connection", 92: "user_information",
             93: "hrv_event", 96: "ibi_and_amplitude_event", 97: "debug_data",
             105: "temp_period", 107: "motion_period", 108: "feature_session",
             114: "sleep_acm_period", 117: "sleep_temp_event", 118: "bedtime_period",
             121: "self_test_data_event", 128: "green_ibi_quality_event",
             130: "scan_start", 131: "scan_end", 133: "rtc_beacon", 139: "spo2_r_pi_event"}

# Types de bas niveau (diagnostic firmware) masqués par défaut dans le portail.
NOISY_EVENT_NAMES = ("debug_event", "debug_data", "ble_connection", "self_test_data_event",
                     "scan_start", "scan_end", "feature_session", "motion_period")

HRV_BIN_S = 300          # hrv_event : 1 bin = 5 min
MET_BIN_S = 60           # activity_information : 1 bin = 1 min

# Bornes physiologiques : en dehors, la valeur est un artefact et n'est ni
# affichée ni utilisée dans un calcul.
HR_MIN_BPM, HR_MAX_BPM = 30, 200
RMSSD_MIN_MS, RMSSD_MAX_MS = 3, 250
SKIN_TEMP_MIN_C, SKIN_TEMP_MAX_C = 20.0, 40.0
IBI_MIN_MS, IBI_MAX_MS = 400, 1600      # 37–150 bpm pendant le sommeil


def jget(s) -> dict | None:
    """decoded_json \u2192 dict (None si absent, invalide ou pas un objet)."""
    if not s:
        return None
    if isinstance(s, dict):
        return s
    try:
        v = json.loads(s)
    except (TypeError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def rows(con, sql, args=()):
    return con.execute(sql, args).fetchall()


def median(v):
    return statistics.median(v) if v else None


def mean(v):
    return sum(v) / len(v) if v else None


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def lerp_score(x: float, pts) -> float:
    """Interpolation linéaire par morceaux sur [(x, score), …] (x croissants),
    bornée aux extrémités. Sert à tous les contributeurs 0–100."""
    if x <= pts[0][0]:
        return float(pts[0][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return float(pts[-1][1])


def rating(score):
    """Paliers officiels Oura pour les scores et contributeurs."""
    if score is None:
        return None
    if score >= 85:
        return "optimal"
    if score >= 70:
        return "bon"
    if score >= 60:
        return "moyen"
    return "attention"


# ---------------------------------------------------------------- axe horaire

EPOCH_SLACK_DS = 6 * 3600 * 10   # port de open_oura tools/epoch_time.py
DRIFT_TOL_S = 900                # écart hôte BLE ↔ serveur toléré sans correction
FIT_HALF_WINDOW_S = 24 * 3600    # fenêtre de l'ajustement local des ancres
FIT_MIN_ANCHORS = 6
KNOT_STEP_S = 1800


def build_epochs(pairs):
    """Epochs de démarrage : rt croissant, coupure sur recul > 6 h. Chaque epoch
    = [rt_min, rt_max, cap_du_rt_max, cap_min, cap_max]."""
    order = sorted((cu, ds) for ds, cu in pairs if ds is not None and cu is not None)
    epochs = []
    for cu, ds in order:
        if epochs and ds >= epochs[-1][1] - EPOCH_SLACK_DS:
            e = epochs[-1]
            if ds >= e[1]:
                e[1] = ds
                e[2] = cu
            e[0] = min(e[0], ds)
            e[4] = cu
        else:
            epochs.append([ds, ds, cu, cu, cu])
    return epochs


def _wls(xs, ys, ws):
    """Régression linéaire pondérée → (a, b) avec y = a + b·x."""
    sw = sum(ws)
    if sw <= 0:
        return None
    mx = sum(w * x for x, w in zip(xs, ws)) / sw
    my = sum(w * y for y, w in zip(ys, ws)) / sw
    sxx = sum(w * (x - mx) ** 2 for x, w in zip(xs, ws))
    if sxx <= 1e-9:
        return my, 0.0
    b = sum(w * (x - mx) * (y - my) for x, y, w in zip(xs, ys, ws)) / sxx
    return my - b * mx, b


def _robust_local_offset(anchors, k):
    """Décalage (unix − rt/10) estimé au point k (s d'anneau) : régression
    locale tricube, une passe de repondération bicarrée contre les ancres
    aberrantes. Les ancres time_sync sont bruitées (±100–200 s) alors que
    l'horloge de l'anneau est stable (~34 ppm, ~0,12 s/h, mesuré le 05/12/2026
    sur 1 551 ancres) : lisser est légitime."""
    near = sorted(anchors, key=lambda a: abs(a[0] - k))
    sel = [a for a in near if abs(a[0] - k) <= FIT_HALF_WINDOW_S]
    if len(sel) < FIT_MIN_ANCHORS:
        sel = near[:FIT_MIN_ANCHORS]
    if len(sel) == 1:
        return sel[0][1]
    span = max(abs(a[0] - k) for a in sel) * 1.2 + 1.0
    xs = [a[0] - k for a in sel]
    ys = [a[1] for a in sel]
    ws = [(1 - (abs(x) / span) ** 3) ** 3 for x in xs]
    fit = _wls(xs, ys, ws)
    if fit is None:
        return statistics.median(ys)
    a, b = fit
    res = [y - (a + b * x) for x, y in zip(xs, ys)]
    mad = statistics.median(abs(r) for r in res) or 1.0
    rw = [(1 - (r / (6 * mad)) ** 2) ** 2 if abs(r) < 6 * mad else 0.0 for r in res]
    fit2 = _wls(xs, ys, [w * r for w, r in zip(ws, rw)])
    return (fit2 or fit)[0]


class TimeAxis:
    """Mappe un ring_timestamp (ds depuis le démarrage) sur l'heure unix.

    - Par epoch de démarrage : ancres time_sync (tag 66) lissées par régression
      locale robuste → courbe monotone, interpolée entre nœuds de 30 min.
      Avant la première ancre d'un epoch, extrapolation par le premier nœud
      (l'horloge de l'anneau dérive de ~0,12 s/h, ~34 ppm).
    - Epoch sans ancre : ancrage sur l'heure de capture (port epoch_time.py).
    - L'ancre porte l'horloge de l'hôte BLE : si elle s'écarte de plus de
      15 min de l'heure de capture du dernier événement, l'axe est recalé.

    mode ∈ {"sync", "epoch", "capture"} (celui de l'epoch le plus récent).
    """

    def __init__(self, con):
        pairs = rows(con, "SELECT ring_timestamp, captured_unix FROM events")
        self.epochs = build_epochs(pairs)
        anchors = []
        for rt, dj, cap in rows(con, "SELECT ring_timestamp, decoded_json, captured_unix"
                                     " FROM events WHERE tag=? ORDER BY ring_timestamp",
                                (T_TIME_SYNC,)):
            j = jget(dj)
            u = j.get("unix_time") if j else None
            if isinstance(u, (int, float)) and u > 1_500_000_000:
                anchors.append((rt, float(u), cap))
        # modèle par epoch : nœuds (x = rt/10, t) croissants
        per = {}
        for rt, u, cap in anchors:
            i = self._epoch_i(rt, cap)
            if i is not None:
                per.setdefault(i, []).append((rt / 10.0, u - rt / 10.0))
        self.models = [self._fit(e, per[i]) if i in per else None
                       for i, e in enumerate(self.epochs)]
        m = self.models[-1] if self.models else None
        self.mode = "sync" if m else ("epoch" if self.epochs else "capture")
        self.first_anchor_ds = anchors[0][0] if anchors else None
        self.drift_s = 0.0
        last = con.execute("SELECT ring_timestamp, captured_unix FROM events"
                           " ORDER BY id DESC LIMIT 1").fetchone()
        if last and m:
            t = self._raw(last[0], last[1])
            if t is not None and abs(t - last[1]) > DRIFT_TOL_S:
                self.drift_s = t - last[1]

    def _epoch_i(self, rt, cap):
        cands = [i for i, e in enumerate(self.epochs)
                 if e[0] - EPOCH_SLACK_DS <= rt <= e[1] + EPOCH_SLACK_DS]
        if not cands:
            return len(self.epochs) - 1 if self.epochs else None
        if len(cands) == 1 or cap is None:
            return cands[-1]

        def dist(i):
            e = self.epochs[i]
            return 0 if e[3] <= cap <= e[4] else min(abs(cap - e[3]), abs(cap - e[4]))
        return min(cands, key=dist)

    @staticmethod
    def _fit(epoch, anchors):
        x0, x1 = epoch[0] / 10.0, epoch[1] / 10.0
        knots_x = []
        x = x0
        while x < x1:
            knots_x.append(x)
            x += KNOT_STEP_S
        knots_x.append(x1)
        knots_t = [kx + _robust_local_offset(anchors, kx) for kx in knots_x]
        for i in range(1, len(knots_t)):          # monotonie stricte garantie
            if knots_t[i] < knots_t[i - 1]:
                knots_t[i] = knots_t[i - 1]
        return knots_x, knots_t

    def _raw(self, rt, cap=None):
        if rt is None:
            return None
        i = self._epoch_i(rt, cap)
        if i is None:
            return cap
        e, m = self.epochs[i], self.models[i]
        if m is None:
            return e[2] - (e[1] - rt) / 10.0
        kx, kt = m
        x = rt / 10.0
        if x <= kx[0]:
            return kt[0] + (x - kx[0])
        if x >= kx[-1]:
            return kt[-1] + (x - kx[-1])
        i = bisect.bisect_right(kx, x) - 1
        f = (x - kx[i]) / (kx[i + 1] - kx[i])
        return kt[i] + f * (kt[i + 1] - kt[i])

    def __call__(self, rt, cap=None):
        t = self._raw(rt, cap)
        return None if t is None else t - self.drift_s

    def to_ds(self, unix):
        """Inverse approché (epoch le plus récent) : unix → rt."""
        if not self.epochs:
            return None
        e = self.epochs[-1]
        m = self.models[-1]
        if m is None:
            return int(e[1] - (e[2] - unix) * 10)
        kx, kt = m
        u = unix + self.drift_s
        if u <= kt[0]:
            x = kx[0] + (u - kt[0])
        elif u >= kt[-1]:
            x = kx[-1] + (u - kt[-1])
        else:
            i = bisect.bisect_right(kt, u) - 1
            span = kt[i + 1] - kt[i]
            x = kx[i] + ((u - kt[i]) / span if span > 0 else 0) * (kx[i + 1] - kx[i])
        return int(round(x * 10))


# ---------------------------------------------------------------- état de l'anneau

STATE_LABELS = {
    "chg. detected": "sur le chargeur",
    "chg. stopped": "retiré du chargeur",
    "hr enable": "mesure de FC active",
    "motion det": "mouvement détecté",
    "timeout": "au repos",
    "det. timeout": "au repos",
    "fea off": "capteurs en veille",
    "orientation": "changement d'orientation",
    "activity": "activité détectée",
    "HW test start": "auto-test matériel",
    "HW test end": "auto-test matériel terminé",
    "fld tst end": "auto-test terminé",
}


def skin_temp(decoded):
    """temp_event (tag 70) porte 3 capteurs : [0] peau (≈ sleep_temp_event),
    [1] quantifié au degré, [2] ~2 °C plus chaud (interne). Seul [0] est une
    température cutanée ; None hors bornes physiologiques."""
    v = (decoded or {}).get("temps_c") or []
    if not v:
        return None
    t = v[0]
    return t if SKIN_TEMP_MIN_C <= t <= SKIN_TEMP_MAX_C else None


def state_label(tag, state, text):
    text = (text or "").strip()
    if text in STATE_LABELS:
        return STATE_LABELS[text]
    if text.isdigit():
        if tag == T_WEAR and state == 3:
            return "anneau porté (code interne %s)" % text
        return "code interne %s (état %s)" % (text, state)
    return (text or "état %s" % state)


def charging_intervals_ds(con):
    """Périodes sur le chargeur en temps anneau : de « chg. detected » au
    « chg. stopped » suivant (plafond 4 h si l'arrêt manque)."""
    ev = []
    for tag, rt, dj in rows(con, "SELECT tag, ring_timestamp, decoded_json FROM events"
                                 " WHERE tag IN (?,?) ORDER BY ring_timestamp", (T_STATE, T_WEAR)):
        j = jget(dj) or {}
        t = j.get("text")
        if t in ("chg. detected", "chg. stopped"):
            ev.append((rt, t))
    out, start = [], None
    for rt, t in ev:
        if t == "chg. detected":
            if start is None:
                start = rt
        elif start is not None:
            out.append((start, rt))
            start = None
    if start is not None:
        out.append((start, start + 4 * 36000))
    return out


def in_intervals(x, intervals):
    return any(a <= x <= b for a, b in intervals)


# ---------------------------------------------------------------- nuits

def load_nights(con, axis, min_h=3.0, max_h=16.0):
    """Fenêtres de sommeil issues de bedtime_period (analyse embarquée),
    dédupliquées : révisions successives d'une même nuit (chevauchement > 50 %),
    la plus récente l'emporte ; puis coupées au premier lever franc (trim_night)."""
    from datetime import datetime
    raw = []
    for rt, dj in rows(con, "SELECT ring_timestamp, decoded_json FROM events"
                            " WHERE tag=? ORDER BY ring_timestamp", (T_BEDTIME,)):
        j = jget(dj)
        if not j:
            continue
        s, e = j.get("bedtime_start_ds"), j.get("bedtime_end_ds")
        if not s or not e or not (min_h * 36000 <= e - s <= max_h * 36000):
            continue
        su, eu = axis(s), axis(e)
        if su is None or eu is None or eu <= su:
            continue
        raw.append({"start_ds": s, "end_ds": e, "ref_ds": rt,
                    "start_unix": su, "end_unix": eu})
    out = []
    for r in sorted(raw, key=lambda r: r["ref_ds"]):
        for o in out:
            ov = min(r["end_ds"], o["end_ds"]) - max(r["start_ds"], o["start_ds"])
            span = max(r["end_ds"] - r["start_ds"], o["end_ds"] - o["start_ds"])
            if ov > 0 and span > 0 and ov / span > 0.5:
                o.update(r)
                break
        else:
            out.append(dict(r))
    out = [trim_night(con, axis, r) for r in out]
    for r in out:
        r["night"] = datetime.fromtimestamp(r["end_unix"]).strftime("%Y-%m-%d")
    # une nuit par date : la plus longue
    best = {}
    for r in out:
        b = best.get(r["night"])
        if b is None or (r["end_ds"] - r["start_ds"]) > (b["end_ds"] - b["start_ds"]):
            best[r["night"]] = r
    return [best[k] for k in sorted(best)]


# Lever franc dans la fenêtre. L'anneau prolonge parfois sa fenêtre « bedtime »
# par-dessus un lever : le 20/11/2026 (départ matinal), fenêtre 02:25 →
# 09:28 alors que la personne marchait dès 04:47 (73 min sans donnée du mode
# sommeil, 48 min ≥ 1,5 MET, ~3 200 pas, peau à 26 °C) puis restait assise dans
# les transports ; 5 h 44 de « sommeil » pour environ 1 h 30 réelle.
# Lever = au moins 20 min sans donnée du mode sommeil (tags 114 et 96) dont au
# moins 10 min d'activité (≥ 1,5 MET). Sur les 59 nuits précédentes, aucun
# trou ne s'en approche (au plus 6 min actives : passage aux toilettes).
LEVER_GAP_MIN = 20
LEVER_ACTIVE_MIN = 10
# Couverture minimale du mode sommeil pour qu'un segment de la fenêtre soit LA nuit.
NIGHT_MIN_SLEEPMODE_MIN = 45


def sleep_mode_minutes(con, s_ds, e_ds):
    """Minutes de [s_ds, e_ds) (index depuis s_ds) couvertes par une donnée du
    mode sommeil de l'anneau : mouvement (tag 114) ou battements (tag 96)."""
    n = max(0, int((e_ds - s_ds + 599) // 600))
    have = [False] * n
    for (rt,) in con.execute("SELECT ring_timestamp FROM events WHERE tag IN (?, ?)"
                             " AND ring_timestamp>=? AND ring_timestamp<?", (T_ACM, T_IBI, s_ds, e_ds)):
        i = int((rt - s_ds) // 600)
        if 0 <= i < n:
            have[i] = True
    return have


def night_levers(con, axis, s_ds, e_ds, have=None):
    """Levers francs dans [s_ds, e_ds) : [(début_ds, fin_ds)] des trous d'au moins
    LEVER_GAP_MIN minutes sans donnée du mode sommeil, avec au moins
    LEVER_ACTIVE_MIN minutes à ≥ 1,5 MET."""
    have = sleep_mode_minutes(con, s_ds, e_ds) if have is None else have
    out, i, n = [], 0, len(have)
    while i < n:
        if have[i]:
            i += 1
            continue
        j = i
        while j < n and not have[j]:
            j += 1
        a, b = s_ds + i * 600, min(e_ds, s_ds + j * 600)
        if j - i >= LEVER_GAP_MIN:
            t0, t1 = axis(a), axis(b)
            if t0 and t1:
                act = sum(1 for d in activity_minutes(con, axis, t0, t1).values() if d["met"] >= MET_LIGHT)
                if act >= LEVER_ACTIVE_MIN:
                    out.append((a, b))
        i = j
    return out


def trim_night(con, axis, night):
    """Fenêtre de nuit coupée aux levers francs : la nuit est le PREMIER segment
    où le mode sommeil couvre au moins 45 min (un lever avant tout sommeil —
    relevé après une longue insomnie — la fait commencer après lui) ; ce qui
    suit le lever (transports, journée assise…) n'en fait plus partie. La
    fenêtre de l'anneau reste dans raw_start_ds / raw_end_ds."""
    S, E = night["start_ds"], night["end_ds"]
    have = sleep_mode_minutes(con, S, E)
    levers = night_levers(con, axis, S, E, have)
    if not levers:
        return night
    cuts = [S] + [x for lv in levers for x in lv] + [E]
    for a, b in zip(cuts[::2], cuts[1::2]):
        if sum(have[int((a - S) // 600):int((b - S) // 600)]) < NIGHT_MIN_SLEEPMODE_MIN:
            continue
        su, eu = axis(a), axis(b)
        if su is None or eu is None or eu <= su:
            continue
        return {**night, "start_ds": a, "end_ds": b, "start_unix": su, "end_unix": eu,
                "raw_start_ds": S, "raw_end_ds": E, "levers": levers}
    return night


# ---------------------------------------------------------------- séries cardiaques

def hrv_bins(con, s_ds, e_ds):
    """Bins de 5 min calculés par l'anneau (hrv_event) dont le CENTRE tombe
    dans [s_ds, e_ds). Renvoie [(centre_ds, hr_bpm|None, rmssd_ms|None)].
    Les bins 0/0 (pas de mesure) et hors bornes physiologiques → None."""
    out = []
    step = HRV_BIN_S * 10
    for rt, dj in rows(con, "SELECT ring_timestamp, decoded_json FROM events WHERE tag=?"
                            " AND ring_timestamp>=? AND ring_timestamp<? ORDER BY ring_timestamp",
                       (T_HRV, s_ds, e_ds + 12 * step)):
        j = jget(dj) or {}
        hr, rm = j.get("hr_bpm") or [], j.get("rmssd_ms") or []
        n = min(len(hr), len(rm))
        for i in range(n):
            c = rt - (n - i - 0.5) * step
            if not (s_ds <= c < e_ds):
                continue
            h = hr[i] if HR_MIN_BPM <= (hr[i] or 0) <= HR_MAX_BPM else None
            r = rm[i] if RMSSD_MIN_MS <= (rm[i] or 0) <= RMSSD_MAX_MS else None
            out.append((c, h, r))
    out.sort()
    # dédoublonnage (événements rejoués)
    ded = []
    for b in out:
        if ded and abs(b[0] - ded[-1][0]) < step / 2:
            continue
        ded.append(b)
    return ded


def load_beats(con, s_ds, e_ds, regap_ds=50):
    """Battements (tag 96, IBI + amplitude) sur [s_ds, e_ds) : liste de
    (t_ds, ibi_ms), t = instant du battement qui clôt l'intervalle.

    Les paquets de 6 IBI sont contigus (Σ IBI ≈ écart moyen entre paquets)
    mais horodatés à des instants arrondis (écarts alternés 4,5 / 6,8 s) : le
    temps est reconstruit par somme cumulée des IBI, et réancré sur rt
    seulement quand l'écart dépasse 5 s (trou réel dans le flux)."""
    beats = []
    t = None
    for rt, dj in rows(con, "SELECT ring_timestamp, decoded_json FROM events WHERE tag=?"
                            " AND ring_timestamp>=? AND ring_timestamp<? ORDER BY ring_timestamp",
                       (T_IBI, s_ds, e_ds)):
        j = jget(dj) or {}
        ib = [x for x in (j.get("ibi_ms") or []) if x]
        if not ib:
            continue
        span = sum(ib) / 100.0      # ms → ds
        if t is None or abs((t + span) - rt) > regap_ds:
            t = rt - span
        for x in ib:
            t += x / 100.0
            beats.append((t, x))
    return beats


def clean_beats(beats, max_rel_jump=0.2):
    """Filtre d'artefacts : bornes physiologiques + écart relatif au battement
    accepté précédent ≤ 20 % (règle classique de correction d'IBI)."""
    out = []
    for t, x in beats:
        if not IBI_MIN_MS <= x <= IBI_MAX_MS:
            continue
        if out and abs(x - out[-1][1]) > max_rel_jump * out[-1][1] and t - out[-1][0] < 50:
            continue
        out.append((t, x))
    return out


def rmssd(ibis):
    if len(ibis) < 3:
        return None
    d = [(b - a) ** 2 for a, b in zip(ibis, ibis[1:])]
    return math.sqrt(sum(d) / len(d))


def _welch_peak(ts, xs, fs=2.0, seg_s=120, f_lo=0.15, f_hi=0.5):
    """Fréquence du pic spectral (Hz) d'une série irrégulière (t en s) :
    rééchantillonnage linéaire à fs, segments de seg_s à 50 %, fenêtre de Hann,
    DFT restreinte à la bande [f_lo, f_hi]. Renvoie (f_pic, netteté)."""
    if len(ts) < 10 or ts[-1] - ts[0] < seg_s:
        return None, 0.0
    n = int((ts[-1] - ts[0]) * fs)
    grid = [ts[0] + i / fs for i in range(n)]
    ys, j = [], 0
    for g in grid:
        while j + 1 < len(ts) and ts[j + 1] < g:
            j += 1
        if j + 1 >= len(ts):
            ys.append(xs[-1])
            continue
        t0, t1 = ts[j], ts[j + 1]
        f = (g - t0) / (t1 - t0) if t1 > t0 else 0.0
        ys.append(xs[j] + f * (xs[j + 1] - xs[j]))
    L = int(seg_s * fs)
    freqs = []
    k = 1
    while k / (L / fs) <= f_hi:
        f = k / (L / fs)
        if f >= f_lo:
            freqs.append((k, f))
        k += 1
    hann = [0.5 - 0.5 * math.cos(2 * math.pi * i / (L - 1)) for i in range(L)]
    tables = [([math.cos(2 * math.pi * k * i / L) for i in range(L)],
               [math.sin(2 * math.pi * k * i / L) for i in range(L)]) for k, _ in freqs]
    power = [0.0] * len(freqs)
    segs = 0
    for s0 in range(0, len(ys) - L + 1, L // 2):
        seg = ys[s0:s0 + L]
        m = sum(seg) / L
        seg = [(v - m) * w for v, w in zip(seg, hann)]
        for fi, (cs, sn) in enumerate(tables):
            re = sum(v * c for v, c in zip(seg, cs))
            im = sum(v * s for v, s in zip(seg, sn))
            power[fi] += re * re + im * im
        segs += 1
    if not segs or not freqs:
        return None, 0.0
    i = max(range(len(power)), key=lambda q: power[q])
    tot = sum(power) or 1.0
    f = freqs[i][1]
    # interpolation gaussienne du pic (parabole sur le log de la puissance) : sans
    # elle, la fréquence est quantifiée au pas spectral 1/seg_s (0,5 cycle/min pour
    # 120 s), plus grossier que la variation d'une nuit à l'autre (σ ≈ 0,4 /min)
    if 0 < i < len(power) - 1 and min(power[i - 1], power[i], power[i + 1]) > 0:
        a, b, c = (math.log(power[j]) for j in (i - 1, i, i + 1))
        den = a - 2 * b + c
        if den < 0:
            f += 0.5 * (a - c) / den * (freqs[i][1] - freqs[i - 1][1])
    return f, power[i] / tot


def resp_rate_windows(clean, s_ds, e_ds, win_s=300, min_cover=0.8):
    """Fréquence respiratoire (cycles/min) par fenêtres de 5 min, à partir de
    l'arythmie sinusale respiratoire (méthode décrite par Oura : la FC monte à
    l'inspiration, baisse à l'expiration). Fenêtres rejetées si couverture en
    battements propres < 80 % ou pic spectral peu net. EXPÉRIMENTAL : non
    validé contre une référence sur cet anneau."""
    out = []
    ts_all = [t for t, _ in clean]
    step = win_s * 10
    a = s_ds
    while a + step <= e_ds:
        i0 = bisect.bisect_left(ts_all, a)
        i1 = bisect.bisect_left(ts_all, a + step)
        seg = clean[i0:i1]
        cover = sum(x for _, x in seg) / 1000.0 / win_s
        if len(seg) >= 60 and cover >= min_cover:
            f, sharp = _welch_peak([t / 10.0 for t, _ in seg], [float(x) for _, x in seg])
            if f and sharp >= 0.12:
                out.append((a + step / 2, f * 60.0))
        a += step
    return out


# ---------------------------------------------------------------- activité

# Pas estimés depuis le MET minute (bug du 08.12 : l'en-tête « state » d'activity_information
# n'est pas un compteur de pas — il suit l'intensité de l'événement, et la somme sur des
# événements courts et fréquents gonflait la journée). Calibration : export Oura, 190 jours,
# pas du jour d'Oura contre minutes par bande de MET (moindres carrés sans constante) :
# erreur relative médiane 15 %. Une bague au doigt ne distingue pas la marche d'autres
# gestes (ménage, gym) : c'est une ESTIMATION, affichée comme telle.
STEPS_MET_LIGHT = 2.0
STEPS_MET_BRISK = 4.0
STEPS_PER_MIN_LIGHT = 35.0
STEPS_PER_MIN_BRISK = 72.0


def steps_per_minute(met):
    """Pas estimés pour une minute au MET donné (0 au repos)."""
    if met is None or met < STEPS_MET_LIGHT:
        return 0.0
    return STEPS_PER_MIN_BRISK if met >= STEPS_MET_BRISK else STEPS_PER_MIN_LIGHT


def activity_minutes(con, axis, t0, t1):
    """Bins d'une minute d'activity_information (tag 80) entre t0 et t1 (unix),
    alignés sur la FIN de l'événement : {minute_unix: {"met": float, "steps": float}}.

    Pas : steps_per_minute(MET) — voir la calibration ci-dessus. Si deux bins tombent
    dans la même minute (événements consécutifs qui se chevauchent de moins d'1 min),
    la minute garde le MET du dernier bin et n'est comptée qu'une fois."""
    out = {}
    s_ds = axis.to_ds(t0 - 3600)
    e_ds = axis.to_ds(t1 + 3600)
    for rt, cap, dj in rows(con, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                                 " WHERE tag=? AND decoded_json IS NOT NULL AND ring_timestamp>=?"
                                 " AND ring_timestamp<? ORDER BY ring_timestamp",
                            (T_ACTIVITY, s_ds or 0, e_ds or 1 << 62)):
        j = jget(dj) or {}
        met = j.get("met") or []
        n = len(met)
        end = axis(rt, cap)
        if end is None or not n:
            continue
        for i, v in enumerate(met):
            t = end - (n - i) * MET_BIN_S
            if t0 <= t < t1 and v is not None:
                out[int(t // 60) * 60] = {"met": float(v), "steps": steps_per_minute(float(v))}
    return out


WALK_RUN_MIN = 2   # серия ходьбы: ≥ 2 соседние минуты с шагами (дизайн шагов 08.12)
WALK_LONG_MIN = 5  # серия короче — движение по дому, не прогулка
HOUSE_STEPS_PER_MIN = 12.0  # дома: телефон 70 шагов за 6 «минут ходьбы» кольца (09.12)


def walk_kinds(steps):
    """{minute_unix: шаги} → {minute_unix: "walk" | "house" | None}: серия ≥ WALK_LONG_MIN
    соседних минут с шагами > 0 — прогулка, WALK_RUN_MIN…WALK_LONG_MIN−1 — по дому,
    одиночная минута или 0 — None. Минута без ключа или с 0 разрывает серию."""
    out = {m: None for m in steps}
    run = []
    for m in sorted(steps) + [None]:
        if m is not None and steps[m] > 0 and (not run or run[-1] + 60 == m):
            run.append(m)
            continue
        kind = "walk" if len(run) >= WALK_LONG_MIN else "house" if len(run) >= WALK_RUN_MIN else None
        for x in run:
            out[x] = kind
        run = [m] if m is not None and steps[m] > 0 else []
    return out


def walking_only(steps):
    """Шаги по сериям walk_kinds: прогулка — как есть, по дому — HOUSE_STEPS_PER_MIN,
    одиночный всплеск MET (чаще руки: готовка, жесты) — 0."""
    kinds = walk_kinds(steps)
    return {m: float(steps[m]) if kinds[m] == "walk"
            else HOUSE_STEPS_PER_MIN if kinds[m] == "house" else 0.0 for m in steps}


PHONE_STEPS_MIN = 20   # интервал телефона короче — шум шагомера, остаётся оценка кольца


def merge_phone_steps(grid, phone, min_steps=PHONE_STEPS_MIN):
    """Шаги шагомера телефона [(start_unix, end_unix, steps)] заменяют оценку кольца
    в минутах интервала. В сетку идёт доля шагов по числу минут интервала внутри неё;
    внутри — пропорционально steps_raw кольца, если оно всё 0 — поровну.
    Возвращает сумму шагов, попавших в сетку."""
    total = 0.0
    for start, end, steps in phone:
        if steps < min_steps or end <= start:
            continue
        mins = list(range(int(start // 60) * 60, int(end), 60))
        inside = [m for m in mins if m in grid]
        if not inside:
            continue
        part = steps * len(inside) / len(mins)
        raw = sum(grid[m].get("steps_raw") or 0 for m in inside)
        for m in inside:
            w = (grid[m].get("steps_raw") or 0) / raw if raw > 0 else 1 / len(inside)
            grid[m]["steps"] = part * w
            grid[m]["phone"] = True
        total += part
    return total


# Автокалибровка шагов кольца по телефону (дизайн 2026-12-08-oura-steps-autocalib)
CALIB_PHONE_MIN = 300          # интервал телефона короче — не пара
CALIB_RING_MIN = 100           # оценка кольца в тех же минутах меньше — не пара
CALIB_RATIO = (0.5, 3.0)       # телефон/кольцо вне диапазона — выброс
CALIB_MAX_S = 12 * 3600        # интервал длиннее — телефон долго не открывали
CALIB_SUM_MIN = 1000           # Σ телефона за окно меньше — k = 1
CALIB_K = (0.7, 2.5)           # верх 2,5: под исправленный телефон кольцо ≈ ×1,9
CALIB_DAYS = 7
PHONE_K_RANGE = (0.8, 1.5)     # множитель телефона по эталонной прогулке (ru.steps_calib)


def calib_pairs(grid, phone):
    """Пары калибровки дня: (Σ шагов телефона, Σ оценки кольца g["steps"]) по годным
    интервалам. Вызывать до merge_phone_steps. В пару идёт доля интервала внутри сетки
    (как в merge_phone_steps); пороги — к этой доле."""
    ph_sum = ring_sum = 0.0
    for start, end, steps in phone:
        if end <= start or end - start > CALIB_MAX_S:
            continue
        mins = list(range(int(start // 60) * 60, int(end), 60))
        inside = [m for m in mins if m in grid]
        if not inside:
            continue
        part = steps * len(inside) / len(mins)
        ring = sum(grid[m].get("steps") or 0 for m in inside)
        if part < CALIB_PHONE_MIN or ring < CALIB_RING_MIN:
            continue
        if not CALIB_RATIO[0] <= part / ring <= CALIB_RATIO[1]:
            continue
        ph_sum += part
        ring_sum += ring
    return ph_sum, ring_sum


def steps_k(phone_sum, ring_sum):
    """Множитель кольца: Σ телефон / Σ кольцо, зажатый в CALIB_K; мало данных — 1."""
    if phone_sum < CALIB_SUM_MIN or ring_sum <= 0:
        return 1.0
    return min(CALIB_K[1], max(CALIB_K[0], phone_sum / ring_sum))


def apply_steps_k(grid, k):
    """Оценка кольца × k в минутах прогулки (g["walk"]), где шаги не от телефона;
    k выучен на прогулках, к движению по дому не относится."""
    for g in grid.values():
        if not g.get("phone") and g.get("walk"):
            g["steps"] = (g.get("steps") or 0) * k


def phone_in(phone, start, end):
    """Шаги телефона в [start, end]; интервал через границу — по доле секунд перекрытия."""
    total = 0.0
    for s, e, steps in phone:
        if e <= s:
            continue
        cut = min(e, end) - max(s, start)
        if cut > 0:
            total += steps * cut / (e - s)
    return total


def phone_k_from_walk(phone, start, end, ref_steps):
    """Эталон (карты) / телефон за ту же прогулку; None — телефона < CALIB_PHONE_MIN
    или множитель вне PHONE_K_RANGE."""
    ph = phone_in(phone, start, end)
    if ph < CALIB_PHONE_MIN:
        return None
    k = ref_steps / ph
    return k if PHONE_K_RANGE[0] <= k <= PHONE_K_RANGE[1] else None


STRIDE_K = 0.415               # длина шага ≈ 0,415 роста (ходьба)


def steps_from_distance(meters, height_cm):
    """Эталонные шаги прогулки по пройденным метрам и росту."""
    return round(meters / (STRIDE_K * height_cm / 100))


def scale_phone(phone, k):
    """Интервалы телефона с шагами × k; k = 1 — как есть."""
    if k == 1.0:
        return list(phone)
    return [(s, e, steps * k) for s, e, steps in phone]


def ring_k_label(k):
    """« (ring ×1.6)» / « (кольцо ×1,6)» или "", если k нет или округлённое до 0,1 равно 1,0."""
    if k is None or round(k, 1) == 1.0:
        return ""
    from ru.i18n import decimal, t
    return t("ev.ring_k", k=decimal(round(k, 1)))


def met_minutes(con, axis, t0, t1):
    """Bins MET d'une minute entre t0 et t1 (unix), alignés sur la fin de
    l'événement : {minute_unix: met}."""
    return {t: d["met"] for t, d in activity_minutes(con, axis, t0, t1).items()}


def bmr_kcal(age, height_cm, weight_kg, sex):
    """Métabolisme de base (Mifflin-St Jeor, 1990), kcal par jour ; None si le
    profil est incomplet. Sexe non précisé : moyenne des deux constantes."""
    if not (age and height_cm and weight_kg):
        return None
    base = 10 * float(weight_kg) + 6.25 * float(height_cm) - 5 * float(age)
    return base + {"male": 5.0, "female": -161.0}.get(sex, -78.0)


def day_hr_minutes(con, axis, t0, t1, min_beats=5):
    """FC de jour : mesures de l'anneau à la LED verte (tag 128, suspendues
    pendant le sommeil). Médiane par minute des FC de bonne qualité (l'anneau ne
    renseigne hr_bpm que pour les battements de qualité 1), si la minute en
    compte au moins min_beats : {minute_unix: bpm}. Les minutes sans LED verte
    sont complétées par la FC d'effort (ehr_hr_minutes, EXERCISE_HR)."""
    s_ds, e_ds = axis.to_ds(t0 - 600), axis.to_ds(t1 + 600)
    acc = {}
    for rt, cap, dj in rows(con, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                                 " WHERE tag=? AND ring_timestamp>=? AND ring_timestamp<?",
                            (T_GREEN_IBI, s_ds or 0, e_ds or 1 << 62)):
        t = axis(rt, cap)
        if t is None or not t0 <= t < t1:
            continue
        hrs = [b for b in ((jget(dj) or {}).get("hr_bpm") or []) if HR_MIN_BPM <= b <= HR_MAX_BPM]
        if hrs:
            acc.setdefault(int(t // 60) * 60, []).extend(hrs)
    out = {m: statistics.median(v) for m, v in acc.items() if len(v) >= min_beats}
    for m, v in ehr_hr_minutes(con, axis, t0, t1).items():
        out.setdefault(m, v)
    return dict(sorted(out.items()))


def decode_ehr_trace(body):
    """ehr_trace_event (tag 0x73, EXERCISE_HR) : compteur, type de trace (0 ACM =
    spectre du mouvement, 1 PPG), puis triplets (freq1, freq2, pov×10) triés par
    pov décroissant. Format déduit par open_oura (Ring 5), non validé sur Ring 4."""
    if not body or len(body) < 5 or (len(body) - 2) % 3:
        return None
    peaks = [tuple(body[i:i + 3]) for i in range(2, len(body), 3)]
    return {"counter": body[0], "trace": {0: "acm", 1: "ppg"}.get(body[1], "unknown"),
            "peaks": peaks}


EHR_CADENCE_BPM = 5      # pic PPG à ±5 du pic de mouvement → cadence, pas le pouls
EHR_MIN_PER_MIN = 2      # estimations par minute (une toutes les 12 s)


def ehr_hr_minutes(con, axis, t0, t1):
    """FC pendant l'effort : pour chaque trace PPG, le plus fort pic qui ne tombe
    pas sur la cadence (pic principal de la trace ACM précédente, ≤ 12 s avant) ;
    médiane par minute si ≥ EHR_MIN_PER_MIN estimations : {minute_unix: bpm}."""
    s_ds, e_ds = axis.to_ds(t0 - 600), axis.to_ds(t1 + 600)
    acc, cadence = {}, None
    for rt, cap, body in rows(con, "SELECT ring_timestamp, captured_unix, body FROM events"
                                   " WHERE tag=? AND ring_timestamp>=? AND ring_timestamp<?"
                                   " ORDER BY ring_timestamp",
                              (T_EHR_TRACE, s_ds or 0, e_ds or 1 << 62)):
        tr = decode_ehr_trace(bytes(body or b""))
        if not tr:
            continue
        if tr["trace"] == "acm":
            cadence = (rt, (tr["peaks"][0][0] + tr["peaks"][0][1]) / 2)
            continue
        if tr["trace"] != "ppg":
            continue
        cad = cadence[1] if cadence and 0 <= rt - cadence[0] <= 120 else None
        bpm = next((f for f in ((a + b) / 2 for a, b, _ in tr["peaks"])
                    if cad is None or abs(f - cad) > EHR_CADENCE_BPM), None)
        t = axis(rt, cap)
        if bpm is None or t is None or not t0 <= t < t1 or not HR_MIN_BPM <= bpm <= HR_MAX_BPM:
            continue
        acc.setdefault(int(t // 60) * 60, []).append(bpm)
    return {m: statistics.median(v) for m, v in sorted(acc.items()) if len(v) >= EHR_MIN_PER_MIN}


def rest_periods(con, axis, nights, max_h=3.0):
    """Périodes de repos détectées par l'anneau hors des nuits : bedtime_period
    de moins de 3 h, révisions dédoublonnées (même début à 2 min près → la plus
    récente), périodes chevauchant une nuit retirées (ce sont des révisions
    précoces de la nuit). → [{"start_ds", "end_ds", "start_unix", "end_unix"}]."""
    ded = {}
    for rt, dj in rows(con, "SELECT ring_timestamp, decoded_json FROM events"
                            " WHERE tag=? ORDER BY ring_timestamp", (T_BEDTIME,)):
        j = jget(dj) or {}
        s, e = j.get("bedtime_start_ds"), j.get("bedtime_end_ds")
        if not (s and e and 0 < e - s < max_h * 36000):
            continue
        k = next((k for k in ded if abs(k - s) <= 1200), s)
        if k not in ded or rt >= ded[k][2]:
            ded[k] = (s, e, rt)
    out = []
    for s, e, _ in sorted(ded.values()):
        if any(s < n["end_ds"] and e > n["start_ds"] for n in nights):
            continue
        su, eu = axis(s), axis(e)
        if su and eu and eu > su:
            out.append({"start_ds": s, "end_ds": e, "start_unix": su, "end_unix": eu})
    return out


# ---------------------------------------------------------------- journée d'activité

# Journée d'activité de 04:00 à 03:59 (Oura : « activity period is from 4 AM to
# 3:59 AM ») : une soirée tardive reste sur la bonne journée.
ACT_DAY_START_H = 4
# Classes d'intensité (aide Oura actuelle, « How Oura Measures Steps & Activity ») :
# repos < 1,05 MET (allongé, immobile : ni actif ni sédentaire), sédentaire
# 1,05–1,5, léger 1,5–3, modéré 3–6, intense ≥ 6 ; calories actives ≥ 1,5 MET.
MET_REST, MET_LIGHT, MET_MODERATE, MET_VIGOROUS = 1.05, 1.5, 3.0, 6.0


def activity_day_bounds(day):
    """'AAAA-MM-JJ' → (unix 04:00 du jour, unix 04:00 du lendemain), heure locale."""
    from datetime import datetime, timedelta
    d = datetime.strptime(day, "%Y-%m-%d")
    return ((d + timedelta(hours=ACT_DAY_START_H)).timestamp(),
            (d + timedelta(days=1, hours=ACT_DAY_START_H)).timestamp())


def activity_day(unix):
    """Journée d'activité contenant l'instant unix (avant 04:00 → la veille)."""
    from datetime import datetime, timedelta
    return (datetime.fromtimestamp(unix) - timedelta(hours=ACT_DAY_START_H)).strftime("%Y-%m-%d")


def wear_removals(con, axis):
    """Retraits signalés par l'anneau : wear_event (tag 83) état 1 → événement
    83 suivant (état 3 « porté » ou 8 « charge ») ; [(t0, t1)] unix."""
    ev = [(axis(rt, cap), (jget(dj) or {}).get("state"))
          for rt, cap, dj in rows(con, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                                       " WHERE tag=? ORDER BY ring_timestamp", (T_WEAR,))]
    ev = [(t, st) for t, st in ev if t is not None]
    return [(a, b) for (a, s), (b, _) in zip(ev, ev[1:]) if s == 1 and b > a]


def skin_hot_minutes(con, axis, t0, t1, charging_ds=()):
    """Minutes où la peau dépasse 30 °C à ±5 min (capteur cutané, hors charge)."""
    s_ds, e_ds = axis.to_ds(t0 - 600), axis.to_ds(t1 + 600)
    hot = set()
    for rt, cap, dj in rows(con, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                                 " WHERE tag=? AND ring_timestamp>=? AND ring_timestamp<?",
                            (T_TEMP, s_ds or 0, e_ds or 1 << 62)):
        if in_intervals(rt, charging_ds):
            continue
        v = skin_temp(jget(dj))
        if v is not None and v > 30.0:
            t = axis(rt, cap)
            if t is not None:
                m = int(t // 60)
                hot.update(k * 60 for k in range(m - 5, m + 6))
    return hot


def motion_minutes(con, axis, t0, t1):
    """Secondes en mouvement par minute (motion_event, tag 71) : {minute: s}."""
    s_ds, e_ds = axis.to_ds(t0 - 600), axis.to_ds(t1 + 600)
    out = {}
    for rt, cap, dj in rows(con, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                                 " WHERE tag=? AND ring_timestamp>=? AND ring_timestamp<?",
                            (T_MOTION, s_ds or 0, e_ds or 1 << 62)):
        t = axis(rt, cap)
        if t is not None and t0 <= t < t1:
            m = int(t // 60) * 60
            out[m] = out.get(m, 0) + ((jget(dj) or {}).get("motion_seconds") or 0)
    return out


def _within(m, windows):
    return any(a <= m < b for a, b in windows)


def activity_grid(con, axis, t0, t1, nights=(), rests=(), charges=(), removals=(), charging_ds=()):
    """Grille minute par minute de [t0, t1) : {minute: {"state", "met", "steps"}}.

    États, par priorité : « charge », « retiré » (wear_event), « lit » (fenêtre
    de nuit), « repos » (repos de jour détecté par l'anneau), « non porté »,
    « éveil ». Une minute hors de ces fenêtres est portée si la peau dépasse
    30 °C à ±5 min, OU si l'anneau mesure un mouvement (tag 71), OU une
    intensité ≥ 1,5 MET : la seule règle de température classait « non porté »
    des minutes actives aux doigts froids (171 min sur la période auditée).
    met / steps : bins d'activity_information (None si la minute n'en a pas)."""
    def clip(ws):
        return [(a, b) for a, b in ws if a is not None and b is not None and b > t0 and a < t1]
    nights, rests, charges, removals = clip(nights), clip(rests), clip(charges), clip(removals)
    am = activity_minutes(con, axis, t0, t1)
    hot = skin_hot_minutes(con, axis, t0, t1, charging_ds)
    mov = motion_minutes(con, axis, t0, t1)
    grid = {}
    m = int(t0 // 60) * 60
    while m < t1:
        a = am.get(m)
        met = a["met"] if a else None
        if _within(m, charges):
            st = "charge"
        elif _within(m, removals):
            st = "retiré"
        elif _within(m, nights):
            st = "lit"
        elif _within(m, rests):
            st = "repos"
        elif m in hot or mov.get(m, 0) > 0 or (met is not None and met >= MET_LIGHT):
            st = "éveil"
        else:
            st = "non porté"
        raw = a["steps"] if a else 0.0
        grid[m] = {"state": st, "met": met, "steps": raw, "steps_raw": raw, "motion": mov.get(m, 0)}
        m += 60
    raw = {k: g["steps_raw"] for k, g in grid.items()}
    walk, kinds = walking_only(raw), walk_kinds(raw)
    for k, g in grid.items():
        g["steps"] = walk[k]
        g["walk"] = kinds[k] == "walk"
    return grid


def grid_runs(grid, states):
    """Intervalles contigus [(début, fin)] des minutes dans `states`."""
    out = []
    for m in sorted(grid):
        if grid[m]["state"] in states:
            if out and out[-1][1] == m:
                out[-1][1] = m + 60
            else:
                out.append([m, m + 60])
    return [tuple(x) for x in out]


# ---------------------------------------------------------------- batterie

def battery_points(con, axis, since_unix=None):
    """Historique du niveau de batterie : [(t, pct, mv | None)] trié.
    Sources : debug_data « battery_level_changed » (0x24 : % et mV) et traces
    firmware « batt: N » (debug_event, plus denses, % seulement)."""
    pts = []
    s_ds = (axis.to_ds(since_unix - 3600) or 0) if since_unix is not None else 0
    for rt, cap, dj in rows(con, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                                 " WHERE tag=? AND ring_timestamp>=? AND decoded_json LIKE '%battery_level_changed%'",
                            (T_DEBUG_DATA, s_ds)):
        j = jget(dj) or {}
        t, p = axis(rt, cap), j.get("battery_pct")
        if t is not None and isinstance(p, (int, float)) and 0 <= p <= 100:
            pts.append((t, int(p), j.get("voltage_mv")))
    for rt, cap, dj in rows(con, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                                 " WHERE tag=? AND ring_timestamp>=? AND decoded_json LIKE '%batt:%'",
                            (T_DEBUG_EVENT, s_ds)):
        a = (jget(dj) or {}).get("ascii") or ""
        try:
            p = int(a.split("batt:")[1].split()[0])
        except (IndexError, ValueError):
            continue
        t = axis(rt, cap)
        if t is not None and 0 <= p <= 100:
            pts.append((t, p, None))
    pts.sort(key=lambda x: x[0])
    if since_unix is not None:
        pts = [x for x in pts if x[0] >= since_unix]
    return pts


def discharge_rate(points, charges, min_span_s=6 * 3600):
    """Pente de décharge (%/h, positive) par régression linéaire sur chaque
    segment entre deux charges (30 min après la fin de charge, le temps que la
    mesure se stabilise). → (pente du segment en cours ou None, pente typique
    = moyenne des segments pondérée par leur durée, ou None)."""
    if not points:
        return None, None
    edges = [points[0][0]] + [x for c in charges for x in c] + [points[-1][0] + 1]
    rates = []
    for a, b in zip(edges[0::2], edges[1::2]):
        seg = [(t, p) for t, p, _ in points if a + 1800 <= t <= b]
        if len(seg) < 5 or seg[-1][0] - seg[0][0] < min_span_s:
            rates.append(None)
            continue
        n = len(seg)
        mt = sum(t for t, _ in seg) / n
        mp = sum(p for _, p in seg) / n
        den = sum((t - mt) ** 2 for t, _ in seg)
        slope = sum((t - mt) * (p - mp) for t, p in seg) / den if den else 0.0
        rates.append((-slope * 3600, seg[-1][0] - seg[0][0]))
    ok = [r for r in rates if r and r[0] > 0]
    typical = sum(r * w for r, w in ok) / sum(w for _, w in ok) if ok else None
    current = rates[-1][0] if rates and rates[-1] and rates[-1][0] > 0 else None
    return current, typical
