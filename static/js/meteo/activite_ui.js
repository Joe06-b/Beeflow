// 5.12 / 5.13 : affichage des blocs métier calculés côté serveur
// (flight_conditions, weather_alerts_72h, forecast_3_days).
// Aucun calcul métier ici : seulement de la mise en forme (textContent).
import { formatDate, formatHour, formatValue } from "./format.js";

export const STATE_CLASS = {
    favorable: "is-good",
    limite: "is-warn",
    defavorable: "is-bad",
    indetermine: "is-neutral",
};

export const DAY_STATE = {
    avec_favorable: { label: "Au moins un créneau favorable", css: "is-good" },
    sans_favorable: { label: "Aucun créneau favorable", css: "is-bad" },
    incertain: { label: "Données incomplètes", css: "is-neutral" },
};

const UNAVAILABLE_TITLE = "Météo indisponible : alertes et prévisions non évaluées";

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
}

export function badge(text, css) {
    return element("span", `badge ${css}`, text);
}

export function notice(css, title, text) {
    const box = element("div", `notice ${css}`);
    const body = element("div");
    body.append(element("strong", "", title));
    if (text) body.append(document.createTextNode(text));
    box.append(body);
    return box;
}

function hourRange(start, end) {
    return `${formatHour(start)}–${formatHour(end)}`;
}

// --------------------------------------------------------------------------
// 5.12 Conditions météo favorables au vol
// --------------------------------------------------------------------------

function criterionValue(criterion) {
    if (criterion.key === "daylight") {
        return criterion.value === "jour" ? "Jour" : criterion.value === "nuit" ? "Nuit" : "—";
    }
    return formatValue(criterion.value, criterion.unit ? ` ${criterion.unit}` : "");
}

function renderSlotDetail(container, slot, states) {
    container.replaceChildren();
    if (!slot) return;
    const title = element("p", "", "");
    title.append(
        element("strong", "", `Créneau ${hourRange(slot.start, slot.end)} · `),
        badge(slot.label, STATE_CLASS[slot.state] || "is-neutral"),
    );
    const wrap = element("div", "table-scroll");
    const table = element("table", "table");
    const head = element("thead");
    const headRow = element("tr");
    ["Critère", "Valeur", "Seuil appliqué", "État", "Statut", "Source"].forEach(label => {
        headRow.append(element("th", "", label));
    });
    head.append(headRow);
    const body = element("tbody");
    slot.criteria.forEach(criterion => {
        const row = element("tr");
        const stateCell = element("td");
        stateCell.append(badge(
            states?.[criterion.state] || criterion.state,
            STATE_CLASS[criterion.state] || "is-neutral",
        ));
        row.append(
            element("td", "", criterion.label),
            element("td", "", criterionValue(criterion)),
            element("td", "", criterion.threshold),
            stateCell,
            element("td", "muted small", criterion.status),
            element("td", "muted small", criterion.source),
        );
        body.append(row);
    });
    table.append(head, body);
    wrap.append(table);
    container.append(title, wrap);
}

export function renderFlightConditions(root, data, activeDay, activeHour) {
    const panel = root.querySelector("[data-flight-panel]");
    if (!panel) return;
    const flight = data?.flight_conditions;
    const summary = panel.querySelector("[data-flight-summary]");
    const slotsBox = panel.querySelector("[data-flight-slots]");
    const detail = panel.querySelector("[data-flight-detail]");
    const dayLabel = panel.querySelector("[data-flight-day]");
    if (!flight || !summary || !slotsBox || !detail) return;

    if (dayLabel) dayLabel.textContent = formatDate(activeDay);
    const slots = (flight.slots || []).filter(slot => slot.date === activeDay);
    const day = (flight.days || []).find(item => item.date === activeDay);
    summary.replaceChildren();
    slotsBox.replaceChildren();
    detail.replaceChildren();

    if (!slots.length || !day) {
        summary.append(notice(
            "is-warn",
            "Données insuffisantes",
            "Aucun créneau horaire n'est disponible pour cette journée.",
        ));
        return;
    }

    const counts = element("p", "");
    ["favorable", "limite", "defavorable", "indetermine"].forEach(state => {
        counts.append(badge(
            `${flight.states?.[state] || state} : ${day.counts?.[state] ?? 0} h`,
            STATE_CLASS[state],
        ), document.createTextNode(" "));
    });
    const best = element("p", "");
    best.append(element("strong", "", "Plus longue plage favorable : "));
    best.append(document.createTextNode(
        day.best_window
            ? `${hourRange(day.best_window.start, day.best_window.end)} (${day.best_window.hours} h consécutive${day.best_window.hours > 1 ? "s" : ""})`
            : "aucune",
    ));
    summary.append(counts, best);

    let selected = slots.find(slot => slot.start.slice(0, 13) === (activeHour || "").slice(0, 13))
        || slots[0];

    slots.forEach(slot => {
        const button = element("button", `meteo-activity-slot ${STATE_CLASS[slot.state] || "is-neutral"}`);
        button.type = "button";
        button.textContent = formatHour(slot.start);
        button.title = `${hourRange(slot.start, slot.end)} : ${slot.label}`;
        button.setAttribute("aria-label", button.title);
        button.setAttribute("aria-pressed", String(slot === selected));
        button.addEventListener("click", () => {
            selected = slot;
            slotsBox.querySelectorAll("button").forEach(other => {
                other.setAttribute("aria-pressed", String(other === button));
            });
            renderSlotDetail(detail, slot, flight.states);
        });
        slotsBox.append(button);
    });
    renderSlotDetail(detail, selected, flight.states);
}

// --------------------------------------------------------------------------
// 5.13 A Alertes météo des 72 prochaines heures
// --------------------------------------------------------------------------

function alertText(item) {
    const value = item.type === "storm"
        ? `code ${item.value}`
        : formatValue(item.value, item.unit ? ` ${item.unit}` : "");
    return `${item.label} · ${formatDate(item.date, { short: true })} · ${value}`;
}

function missingText(alerts) {
    return (alerts.missing || []).map(entry => (
        entry.dates
            ? `${entry.label} : ${entry.dates.map(day => formatDate(day, { short: true })).join(", ")}`
            : `${entry.label} : ${entry.hours} h manquante(s)`
    )).join(" ; ");
}

export function buildAlertsContent(alerts) {
    const fragment = document.createDocumentFragment();
    if (!alerts || alerts.status === "undetermined") {
        fragment.append(notice(
            "is-warn",
            "Alertes non déterminées",
            " L'heure de référence de la zone ou les prévisions horaires sont indisponibles.",
        ));
        return fragment;
    }
    if (alerts.items?.length) {
        const list = element("div", "table-scroll");
        const table = element("table", "table");
        const head = element("thead");
        const headRow = element("tr");
        ["Alerte", "Jour", "Heure", "Valeur", "Seuil", "Statut", "Période couverte"].forEach(label => {
            headRow.append(element("th", "", label));
        });
        head.append(headRow);
        const body = element("tbody");
        alerts.items.forEach(item => {
            const row = element("tr");
            const label = element("td");
            label.append(badge(item.label, item.type === "heat" ? "is-warn" : "is-bad"));
            row.append(
                label,
                element("td", "", formatDate(item.date, { short: true })),
                element("td", "", formatHour(item.time)),
                element("td", "", item.type === "storm"
                    ? `Code ${item.value}`
                    : formatValue(item.value, item.unit ? ` ${item.unit}` : "")),
                element("td", "muted small", item.threshold),
                element("td", "muted small", item.status),
                element("td", "muted small", item.period),
            );
            body.append(row);
        });
        table.append(head, body);
        list.append(table);
        fragment.append(list);
    } else if (alerts.status === "ok") {
        fragment.append(notice(
            "is-good",
            "Rien à signaler",
            " Aucun seuil d'alerte n'est atteint sur les 72 prochaines heures (données complètes).",
        ));
    }
    if (alerts.status === "incomplete") {
        fragment.append(notice(
            "is-warn",
            "Données incomplètes",
            ` Certaines valeurs manquent : ${missingText(alerts)}.`,
        ));
    }
    return fragment;
}

export function summarizeAlerts(alerts) {
    if (!alerts || alerts.status === "undetermined") return "Non déterminées";
    if (alerts.items?.length) return alerts.items.map(alertText).join(" ; ");
    return alerts.status === "ok" ? "Rien à signaler" : "Données incomplètes";
}

// --------------------------------------------------------------------------
// 5.13 B Prévisions sur les trois prochains jours complets
// --------------------------------------------------------------------------

export function buildThreeDaysContent(forecast) {
    const fragment = document.createDocumentFragment();
    if (!forecast || forecast.status === "undetermined") {
        fragment.append(notice(
            "is-warn",
            "Prévisions non déterminées",
            " L'heure de référence de la zone est indisponible.",
        ));
        return fragment;
    }
    // Chaque journée est évaluée séparément ; une seule journée sans créneau
    // favorable suffit au signalement.
    if (forecast.status === "triggered") {
        const reported = (forecast.reported_days || [])
            .map(day => formatDate(day))
            .join(", ");
        fragment.append(notice(
            "is-bad",
            "Signalement",
            ` Aucun créneau favorable prévu : ${reported}.`,
        ));
    } else if (forecast.status === "uncertain") {
        fragment.append(notice(
            "is-warn",
            "Incertain",
            " Aucune journée n'est signalée, mais les données d'au moins une journée sont insuffisantes pour conclure.",
        ));
    } else {
        fragment.append(notice(
            "is-good",
            "Rien à signaler",
            " Chacune des trois prochaines journées complètes comporte au moins un créneau favorable.",
        ));
    }
    const list = element("ul", "env-rules");
    (forecast.days || []).forEach(day => {
        const item = element("li");
        const state = DAY_STATE[day.state] || DAY_STATE.incertain;
        item.append(
            element("strong", "", `${formatDate(day.date)} : `),
            badge(state.label, state.css),
            document.createTextNode(` (${day.counts?.favorable ?? 0} h favorable(s), ${day.counts?.limite ?? 0} h limite(s), ${day.slots} créneau(x) sur 24)`),
        );
        list.append(item);
    });
    fragment.append(list);
    return fragment;
}

export function renderAlertBlocks(root, data) {
    const alertsBody = root.querySelector("[data-alerts-body]");
    const alertsWindow = root.querySelector("[data-alerts-window]");
    const threeDaysBody = root.querySelector("[data-three-days-body]");
    const alerts = data?.weather_alerts_72h;
    if (alertsWindow) {
        alertsWindow.textContent = alerts?.reference_time
            ? `Du ${formatDate(alerts.reference_time.slice(0, 10), { short: true })} ${formatHour(alerts.reference_time)} au ${formatDate(alerts.window_end.slice(0, 10), { short: true })} ${formatHour(alerts.window_end)} (heure locale de la zone)`
            : "Fenêtre indisponible";
    }
    if (alertsBody) alertsBody.replaceChildren(buildAlertsContent(alerts));
    if (threeDaysBody) threeDaysBody.replaceChildren(buildThreeDaysContent(data?.forecast_3_days));
}

export function renderBusinessUnavailable(root) {
    root.querySelectorAll("[data-alerts-body], [data-three-days-body]").forEach(container => {
        container.replaceChildren(notice("is-bad", UNAVAILABLE_TITLE));
    });
    const alertsWindow = root.querySelector("[data-alerts-window]");
    if (alertsWindow) alertsWindow.textContent = "Fenêtre indisponible";
    const panel = root.querySelector("[data-flight-panel]");
    if (panel) {
        panel.querySelector("[data-flight-slots]")?.replaceChildren();
        panel.querySelector("[data-flight-detail]")?.replaceChildren();
        panel.querySelector("[data-flight-summary]")?.replaceChildren(
            notice("is-bad", "Météo indisponible : conditions de vol non évaluées"),
        );
    }
}

export { UNAVAILABLE_TITLE };
