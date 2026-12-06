// 5.13 : page « Alertes des zones ».
// Charge la météo de chaque zone via l'API existante (cache serveur de
// 20 minutes), 3 zones à la fois au maximum, et remplit les cellules avec
// textContent. Les zones à surveiller sont rendues par le serveur.
import { fetchJson, withZoneId } from "./api.js";
import { badge, DAY_STATE, summarizeAlerts, UNAVAILABLE_TITLE } from "./activite_ui.js";
import { formatDate } from "./format.js";

const MAX_CONCURRENT = 3;

const THREE_DAYS = {
    triggered: { label: "Signalement", css: "is-bad" },
    not_triggered: { label: "Rien à signaler", css: "is-good" },
    uncertain: { label: "Incertain", css: "is-warn" },
    undetermined: { label: "Non déterminé", css: "is-warn" },
};

const DAY_CELLS = ["jour-1", "jour-2", "jour-3"];

const root = document.querySelector("[data-meteo-alertes]");

function cells(zoneId, name) {
    return root.querySelectorAll(`[data-zone-row="${zoneId}"] [data-cell="${name}"]`);
}

function fill(zoneId, name, content) {
    cells(zoneId, name).forEach(cell => {
        cell.replaceChildren();
        if (typeof content === "string") cell.textContent = content;
        else cell.append(content);
    });
}

function alertsState(alerts) {
    if (!alerts || alerts.status === "undetermined") return badge("Non déterminées", "is-warn");
    if (alerts.items?.length) {
        return badge(
            alerts.status === "incomplete" ? "Alerte · données incomplètes" : "Alerte",
            "is-bad",
        );
    }
    return alerts.status === "ok"
        ? badge("Rien à signaler", "is-good")
        : badge("Données incomplètes", "is-warn");
}

function dayResult(day) {
    // Résultat d'une journée : sa date puis son état, chacun sur sa ligne.
    const fragment = document.createDocumentFragment();
    if (!day) {
        fragment.append(badge("Non déterminé", "is-warn"));
        return fragment;
    }
    const state = DAY_STATE[day.state] || DAY_STATE.incertain;
    const date = document.createElement("span");
    date.className = "muted small";
    date.textContent = formatDate(day.date, { short: true });
    fragment.append(date, document.createElement("br"), badge(state.label, state.css));
    return fragment;
}

if (root) {
    const status = root.querySelector("[data-alertes-status]");
    const kpiAlerts = root.querySelector("[data-kpi-alertes]");
    const kpiUnavailable = root.querySelector("[data-kpi-indisponibles]");
    const unavailableBody = root.querySelector("[data-indisponibles]");
    const zoneIds = [...new Set(
        [...root.querySelectorAll("[data-zone-row]")].map(row => row.dataset.zoneRow),
    )];
    const controller = new AbortController();
    let withAlerts = 0;
    let unavailable = 0;
    let done = 0;

    function zoneName(zoneId) {
        return root.querySelector(`[data-zone-row="${zoneId}"] td`)?.textContent.trim() || `Zone ${zoneId}`;
    }

    function updateCounters() {
        if (kpiAlerts) kpiAlerts.textContent = String(withAlerts);
        if (kpiUnavailable) kpiUnavailable.textContent = String(unavailable);
        if (status) {
            status.textContent = done < zoneIds.length
                ? `Prévisions chargées pour ${done} zone(s) sur ${zoneIds.length}…`
                : `Prévisions vérifiées pour ${zoneIds.length} zone(s).`;
        }
    }

    function markUnavailable(zoneId, error) {
        unavailable += 1;
        fill(zoneId, "alertes", UNAVAILABLE_TITLE);
        fill(zoneId, "alertes-etat", badge("Météo indisponible", "is-bad"));
        fill(zoneId, "trois-jours", badge("Non évaluées", "is-bad"));
        DAY_CELLS.forEach(name => fill(zoneId, name, "—"));
        unavailableBody?.querySelector("[data-indisponibles-vide]")?.remove();
        const row = document.createElement("tr");
        const name = document.createElement("td");
        name.textContent = zoneName(zoneId);
        const reason = document.createElement("td");
        reason.textContent = error?.message || "Les données météo sont indisponibles.";
        row.append(name, reason);
        unavailableBody?.append(row);
    }

    async function loadZone(zoneId) {
        try {
            const data = await fetchJson(
                withZoneId(root.dataset.weatherUrlTemplate, zoneId),
                { signal: controller.signal },
            );
            const alerts = data.weather_alerts_72h;
            const forecast = data.forecast_3_days;
            fill(zoneId, "alertes", summarizeAlerts(alerts));
            fill(zoneId, "alertes-etat", alertsState(alerts));
            const state = THREE_DAYS[forecast?.status] || THREE_DAYS.undetermined;
            fill(zoneId, "trois-jours", badge(state.label, state.css));
            DAY_CELLS.forEach((name, index) => fill(zoneId, name, dayResult(forecast?.days?.[index])));
            // Comptée seulement une fois son affichage entièrement terminé :
            // une erreur ci-dessus la classe « Météo indisponible », jamais les deux.
            if (alerts?.items?.length) withAlerts += 1;
        } catch (error) {
            if (error.name === "AbortError") return;
            markUnavailable(zoneId, error);
        } finally {
            done += 1;
            updateCounters();
        }
    }

    async function worker(queue) {
        while (queue.length) {
            await loadZone(queue.shift());
        }
    }

    async function run() {
        if (!zoneIds.length) return;
        const queue = [...zoneIds];
        await Promise.all(
            Array.from({ length: Math.min(MAX_CONCURRENT, queue.length) }, () => worker(queue)),
        );
        if (!unavailable && unavailableBody) {
            const empty = unavailableBody.querySelector("[data-indisponibles-vide] td");
            if (empty) empty.textContent = "Météo disponible pour toutes les zones.";
        }
    }

    window.addEventListener("pagehide", () => controller.abort(), { once: true });
    run();
}
