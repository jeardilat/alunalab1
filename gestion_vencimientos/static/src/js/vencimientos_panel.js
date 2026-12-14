/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, onWillUpdateProps, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";

// Paleta editable de los 5 niveles de la Dona de Semáforo
const SEMAPHORE_META = [
    { key: "rojo", label: "Vencido / Falta", color: "#dc2626", softBg: "#fef2f2" },
    { key: "naranja", label: "Crítico", color: "#ea580c", softBg: "#fff7ed" },
    { key: "morado", label: "Próximo", color: "#7c3aed", softBg: "#f5f3ff" },
    { key: "verde", label: "Por Renovar", color: "#16a34a", softBg: "#f0fdf4" },
    { key: "gris", label: "Al Día", color: "#0284c7", softBg: "#f0f9ff" },
];

/**
 * Traduce el nivel del semáforo de Vencimientos al filtro inicial que recibirá la ficha destino:
 * - rojo -> vencido_falta (filtra Vencidos + Sin Fecha juntos)
 * - naranja / morado / verde -> por_vencer
 * - gris -> vigente
 */
function mapSemaphoreToDocFilter(semaphore) {
    if (semaphore === "rojo") {
        return "vencido_falta";
    }
    if (semaphore === "naranja" || semaphore === "morado" || semaphore === "verde") {
        return "por_vencer";
    }
    if (semaphore === "gris") {
        return "vigente";
    }
    return "all";
}

/**
 * Componente OWL 3 liviano montado sobre la vista Kanban XML nativa:
 * - Sincroniza Vehículos y Contactos directamente con el searchModel de Odoo
 * - Dibuja la Dona de Semáforo en SVG puro (con los 5 niveles, incluido Al Día)
 * - Abre el Drawer lateral con tarjetas compactas (acordeón al tocar X docs)
 */
export class VencimientosDonutPanel extends Component {
    static template = "gestion_vencimientos.VencimientosDonutPanel";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");

        this._lastDomainKey = "";
        this._loadSeq = 0;

        this.state = proxy({
            loading: true,
            printingPdf: false,
            today: "",
            config: { days_orange: 5, days_purple: 15, days_green: 30 },
            total: 0,
            healthPct: 0,
            counts: { rojo: 0, naranja: 0, morado: 0, verde: 0, gris: 0 },
            allItemIds: [],
            cardsBySemaphore: { rojo: [], naranja: [], morado: [], verde: [], gris: [] },
            hoveredKey: null,
            // Estado del Panel Deslizante a la Derecha (Opción A)
            drawerOpen: false,
            drawerKey: null,
            drawerSearch: "",
            expandedDrawerCards: {},
        });

        onWillStart(async () => {
            await this.loadPanelData(this._extractDomain(this.props));
        });

        onWillUpdateProps(async (nextProps) => {
            const nextDomain = this._extractDomain(nextProps);
            const nextKey = JSON.stringify(nextDomain);
            if (nextKey !== this._lastDomainKey) {
                await this.loadPanelData(nextDomain);
            }
        });
    }

    _extractDomain(props) {
        if (Array.isArray(this.env.searchModel?.domain)) {
            return this.env.searchModel.domain;
        }
        if (Array.isArray(props?.list?.domain)) {
            return props.list.domain;
        }
        return [];
    }

    get activeScope() {
        const searchModel = this.env.searchModel;
        if (searchModel) {
            const activeFilters = searchModel.getSearchItems(
                (item) => item.type === "filter" && item.isActive
            );
            const hasVeh = activeFilters.some((f) => f.name === "filter_vehiculos");
            const hasCon = activeFilters.some((f) => f.name === "filter_contactos");
            if (hasVeh && !hasCon) {
                return "vehiculo";
            }
            if (hasCon && !hasVeh) {
                return "contacto";
            }
        }
        const domStr = JSON.stringify(this._extractDomain(this.props));
        if (domStr.includes('"contacto"')) {
            return "contacto";
        }
        if (domStr.includes('"vehiculo"')) {
            return "vehiculo";
        }
        return "";
    }

    async loadPanelData(domain) {
        const safeDomain = Array.isArray(domain) ? domain : [];
        this._lastDomainKey = JSON.stringify(safeDomain);
        const seq = ++this._loadSeq;
        this.state.loading = true;
        try {
            const data = await this.orm.call(
                "gestion.vencimientos.item",
                "get_panel_donut_data",
                [],
                { domain: safeDomain }
            );
            if (seq !== this._loadSeq) {
                return;
            }
            this.state.today = data.today || "";
            this.state.config = data.config || { days_orange: 5, days_purple: 15, days_green: 30 };
            this.state.total = data.total || 0;
            this.state.healthPct = data.health_pct || 0;
            this.state.counts = data.counts || { rojo: 0, naranja: 0, morado: 0, verde: 0, gris: 0 };
            this.state.allItemIds = data.all_item_ids || [];
            this.state.cardsBySemaphore = data.cards_by_semaphore || {
                rojo: [], naranja: [], morado: [], verde: [], gris: [],
            };
        } catch (error) {
            if (seq === this._loadSeq) {
                this.notification.add(
                    "No se pudieron cargar los datos de la dona de vencimientos.",
                    { type: "danger" }
                );
            }
            throw error;
        } finally {
            if (seq === this._loadSeq) {
                this.state.loading = false;
            }
        }
    }

    _getRangeSubtitle(key) {
        const cfg = this.state.config;
        if (key === "rojo") {
            return "≤ 0 d o sin fecha";
        }
        if (key === "naranja") {
            return `1 – ${cfg.days_orange} días`;
        }
        if (key === "morado") {
            return `${cfg.days_orange + 1} – ${cfg.days_purple} días`;
        }
        if (key === "verde") {
            return `${cfg.days_purple + 1} – ${cfg.days_green} días`;
        }
        return `> ${cfg.days_green} días`;
    }

    /** Calcula los segmentos de la Dona SVG (radio = 15.915494 -> circunferencia exacta = 100). */
    get donutSegments() {
        const total = this.state.total || 0;
        let cumulative = 0;

        return SEMAPHORE_META.map((meta) => {
            const count = this.state.counts[meta.key] || 0;
            const pct = total > 0 ? (count / total) * 100 : 0;
            const offset = (100 - cumulative + 25) % 100;
            cumulative += pct;

            return {
                ...meta,
                subtitle: this._getRangeSubtitle(meta.key),
                count,
                pctDisplay: Math.round(pct),
                dashArray: `${pct.toFixed(2)} ${(100 - pct).toFixed(2)}`,
                dashOffset: offset.toFixed(2),
            };
        });
    }

    get activeDrawerMeta() {
        return SEMAPHORE_META.find((m) => m.key === this.state.drawerKey) || SEMAPHORE_META[0];
    }

    get drawerCards() {
        const key = this.state.drawerKey;
        const list = key ? (this.state.cardsBySemaphore[key] || []) : [];
        const q = (this.state.drawerSearch || "").trim().toLowerCase();
        if (!q) {
            return list;
        }
        return list.filter((card) => {
            const docsBlob = (card.docs || []).map((d) => `${d.doc_name} ${d.date_text}`).join(" ");
            const blob = `${card.subject_name} ${card.subject_subtitle} ${card.project} ${card.supervisor} ${card.secondary} ${docsBlob}`.toLowerCase();
            return blob.includes(q);
        });
    }

    async setScopeFilter(targetScope) {
        const searchModel = this.env.searchModel;
        if (!searchModel) {
            return;
        }
        const targetName = targetScope === "contacto" ? "filter_contactos" : "filter_vehiculos";
        const otherName = targetScope === "contacto" ? "filter_vehiculos" : "filter_contactos";

        const allFilters = searchModel.getSearchItems((item) => item.type === "filter");
        const targetItem = allFilters.find((item) => item.name === targetName);
        const otherItem = allFilters.find((item) => item.name === otherName);

        if (otherItem && otherItem.isActive) {
            searchModel.toggleSearchItem(otherItem.id);
        }
        if (targetItem && !targetItem.isActive) {
            searchModel.toggleSearchItem(targetItem.id);
        }

        this.state.drawerOpen = false;

        const nextDomain = this._extractDomain(this.props);
        if (JSON.stringify(nextDomain) !== this._lastDomainKey) {
            await this.loadPanelData(nextDomain);
        }
    }

    onSliceHover(key) {
        this.state.hoveredKey = key;
    }

    openDrawer(semKey) {
        this.state.drawerKey = semKey;
        this.state.drawerSearch = "";
        this.state.expandedDrawerCards = {};
        this.state.drawerOpen = true;
    }

    closeDrawer() {
        this.state.drawerOpen = false;
    }

    onDrawerSearchInput(ev) {
        this.state.drawerSearch = ev.target.value || "";
    }

    isDrawerCardExpanded(cardKey) {
        return Boolean(this.state.expandedDrawerCards[cardKey]);
    }

    toggleDrawerCard(cardKey) {
        this.state.expandedDrawerCards[cardKey] = !this.state.expandedDrawerCards[cardKey];
    }

    /** Abre la ficha real enviando por contexto el filtro automático correspondiente al color. */
    openSourceRecord(card) {
        if (!card?.res_model || !card?.res_id) {
            return;
        }
        const semaphore = this.state.drawerKey || "";
        const initialFilter = mapSemaphoreToDocFilter(semaphore);
        this.closeDrawer();
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: card.res_model,
            res_id: card.res_id,
            views: [[false, "form"]],
            target: "current",
            context: {
                gv_initial_doc_filter: initialFilter,
                gv_initial_semaphore: semaphore,
            },
        });
    }

    async onExportPdf(onlyDrawerItems = false) {
        const ids = onlyDrawerItems
            ? this.drawerCards.flatMap((c) => c.item_ids || [])
            : this.state.allItemIds;

        if (!ids.length) {
            this.notification.add("No hay registros visibles para generar el PDF.", { type: "warning" });
            return;
        }
        this.state.printingPdf = true;
        try {
            const reportAction = await this.orm.call(
                "gestion.vencimientos.item",
                "action_print_executive_pdf",
                [ids]
            );
            await this.action.doAction(reportAction);
        } catch (error) {
            this.notification.add("No se pudo generar el Informe Ejecutivo PDF.", { type: "danger" });
            throw error;
        } finally {
            this.state.printingPdf = false;
        }
    }
}

/** Controlador Kanban: clic en la tarjeta abre la ficha real con su filtro automático en contexto. */
export class VencimientosPanelKanbanController extends KanbanController {
    setup() {
        super.setup();
        this.gvAction = useService("action");
    }

    async openRecord(record) {
        const resModel = record?.data?.source_model;
        const resId = record?.data?.source_res_id;
        const semaphore = record?.data?.semaphore || "";
        if (resModel && resId) {
            await this.gvAction.doAction({
                type: "ir.actions.act_window",
                res_model: resModel,
                res_id: resId,
                views: [[false, "form"]],
                target: "current",
                context: {
                    gv_initial_doc_filter: mapSemaphoreToDocFilter(semaphore),
                    gv_initial_semaphore: semaphore,
                },
            });
            return;
        }
        return super.openRecord(...arguments);
    }
}

/** Extiende KanbanRenderer para interceptar el clic en "X docs" antes de abrir la ficha. */
export class VencimientosPanelKanbanRenderer extends KanbanRenderer {
    static template = "gestion_vencimientos.VencimientosPanelKanbanRenderer";
    static components = {
        ...KanbanRenderer.components,
        VencimientosDonutPanel,
    };

    setup() {
        super.setup();
        this._onToggleDocsCapture = (ev) => {
            const toggleBtn = ev.target?.closest?.(".gv_panel_shell [data-gv-toggle-docs]");
            if (!toggleBtn) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            const cardEl = toggleBtn.closest(".gv_kcard");
            if (cardEl) {
                const isOpen = cardEl.classList.toggle("is_docs_open");
                toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
            }
        };

        onMounted(() => {
            document.addEventListener("click", this._onToggleDocsCapture, true);
        });

        onWillUnmount(() => {
            document.removeEventListener("click", this._onToggleDocsCapture, true);
        });
    }
}

export const vencimientosPanelKanbanView = {
    ...kanbanView,
    Controller: VencimientosPanelKanbanController,
    Renderer: VencimientosPanelKanbanRenderer,
};

registry.category("views").add("vencimientos_panel_kanban", vencimientosPanelKanbanView);
