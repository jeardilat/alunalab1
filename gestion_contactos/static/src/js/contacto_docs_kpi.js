/** @odoo-module **/

import { Component, onMounted, onWillUnmount, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";

// Parámetros ajustables: reintentos mientras Odoo termina de dibujar las filas de documento_ids
const MAX_FILTER_RETRIES = 10;
const FILTER_RETRY_DELAY_MS = 120;

/**
 * Widget OWL 3 para los 4 cuadros contadores de documentos en Gestión Contactos.
 * - Calcula porcentaje de cumplimiento y filtra la tabla de vigencias al hacer clic.
 * - Si la ficha se abre desde Vencimientos, aplica el filtro inicial automáticamente.
 */
export class ContactoDocsKpi extends Component {
    static template = "gestion_contactos.ContactoDocsKpi";
    props = useProps();

    setup() {
        this.state = proxy({ activeFilter: null });
        this.scrollTimer = null;
        this.retryTimer = null;

        onMounted(() => {
            const initialFilter = this._getInitialFilterFromContext();
            if (initialFilter && initialFilter !== "all") {
                this.state.activeFilter = initialFilter;
                this._openDocumentsTabAndFilter(initialFilter, { scrollToTable: true });
            }
        });

        onWillUnmount(() => {
            this._clearTimers();
            this._clearDomFilter();
        });
    }

    /** Lee la pista enviada por gestion_vencimientos dentro del contexto de la acción. */
    _getInitialFilterFromContext() {
        const ctx = {
            ...(this.props.record?.model?.config?.context || {}),
            ...(this.props.record?.context || {}),
        };
        return ctx.gv_initial_doc_filter || null;
    }

    _clearTimers() {
        if (this.scrollTimer) {
            clearTimeout(this.scrollTimer);
            this.scrollTimer = null;
        }
        if (this.retryTimer) {
            clearTimeout(this.retryTimer);
            this.retryTimer = null;
        }
    }

    get data() {
        return this.props.record?.data || {};
    }

    get totalCount() {
        return Number(this.data.docs_total_count || 0);
    }

    get validCount() {
        return Number(this.data.docs_valid_count || 0);
    }

    get expiringCount() {
        return Number(this.data.docs_expiring_count || 0);
    }

    get expiredCount() {
        return Number(this.data.docs_expired_count || 0);
    }

    get compliancePercent() {
        if (!this.totalCount) {
            return 0;
        }
        return Math.round((this.validCount / this.totalCount) * 100);
    }

    get progressBarClass() {
        if (this.expiredCount > 0) {
            return "bg-danger";
        }
        if (this.expiringCount > 0) {
            return "bg-warning";
        }
        return "bg-success";
    }

    get nearestDateFormatted() {
        const val = this.data.nearest_expiration_date;
        if (!val) {
            return "Sin fecha";
        }
        if (typeof val.toFormat === "function") {
            return val.toFormat("dd/MM/yyyy");
        }
        const raw = String(val);
        if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) {
            const [y, m, d] = raw.split("-");
            return `${d}/${m}/${y}`;
        }
        return raw;
    }

    get nearestLabel() {
        return this.data.nearest_expiration_label || "Sin documentos con fecha";
    }

    get activeFilterTitle() {
        const labels = {
            vigente: "Vigentes",
            por_vencer: "Por Vencer",
            vencido: "Vencidos",
            vencido_falta: "Vencidos y Sin Fecha",
            proximo: `Próximo a vencer (${this.nearestLabel})`,
        };
        return labels[this.state.activeFilter] || "";
    }

    /** Normaliza texto (minúsculas y sin tildes) para comparar estados sin fallos. */
    _normalize(text) {
        return String(text || "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .trim()
            .toLowerCase();
    }

    /** Activa o desactiva el filtro visual al hacer clic en cualquiera de las 4 tarjetas. */
    onCardClick(filterKey) {
        if (this.state.activeFilter === filterKey) {
            this.clearFilter();
            return;
        }
        this.state.activeFilter = filterKey;
        this._openDocumentsTabAndFilter(filterKey, { scrollToTable: true });
    }

    /** Restaura todas las filas de la tabla de documentos. */
    clearFilter() {
        this._clearTimers();
        this.state.activeFilter = null;
        this._clearDomFilter();
    }

    _openDocumentsTabAndFilter(filterKey, options = { scrollToTable: true }) {
        const docTab = document.querySelector('.o_form_view a[name="documents_tab"]');
        if (docTab && !docTab.classList.contains("active")) {
            docTab.click();
        }

        this._clearTimers();
        this._applyWhenRowsReady(filterKey, MAX_FILTER_RETRIES, options.scrollToTable);
    }

    /** Espera brevemente hasta que las filas de documento_ids estén visibles en pantalla. */
    _applyWhenRowsReady(filterKey, attemptsLeft, scrollToTable) {
        this.retryTimer = setTimeout(() => {
            if (this.state.activeFilter !== filterKey) {
                return;
            }
            const rows = document.querySelectorAll('.o_form_view [name="documento_ids"] tbody tr.o_data_row');
            if (!rows.length && attemptsLeft > 0) {
                this._applyWhenRowsReady(filterKey, attemptsLeft - 1, scrollToTable);
                return;
            }
            this._applyDomFilter(filterKey);
            if (scrollToTable) {
                const tableBox = document.querySelector('.o_form_view [name="documento_ids"]');
                if (tableBox) {
                    tableBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
                }
            }
        }, FILTER_RETRY_DELAY_MS);
    }

    _applyDomFilter(filterKey) {
        const rows = document.querySelectorAll('.o_form_view [name="documento_ids"] tbody tr.o_data_row');
        const nearestName = this._normalize(this.data.nearest_expiration_label);

        rows.forEach((row) => {
            row.classList.remove("gc_row_hidden", "gc_row_highlight");
            const statusText = this._normalize(row.querySelector('td[name="status"]')?.textContent);
            const docNameText = this._normalize(
                row.querySelector('td[name="doc_type_id"]')?.textContent || row.textContent
            );

            let match = false;
            if (filterKey === "vigente") {
                match = statusText === "vigente";
            } else if (filterKey === "por_vencer") {
                match = statusText.includes("por vencer") || statusText.includes("proximo");
            } else if (filterKey === "vencido") {
                match = statusText === "vencido";
            } else if (filterKey === "vencido_falta") {
                match =
                    statusText === "vencido" ||
                    statusText.includes("vencid") ||
                    statusText.includes("sin fecha") ||
                    statusText.includes("falta") ||
                    statusText === "";
            } else if (filterKey === "proximo") {
                match = Boolean(nearestName) && docNameText.includes(nearestName);
            }

            if (match) {
                row.classList.add("gc_row_highlight");
            } else {
                row.classList.add("gc_row_hidden");
            }
        });
    }

    _clearDomFilter() {
        const rows = document.querySelectorAll('.o_form_view [name="documento_ids"] tbody tr.o_data_row');
        rows.forEach((row) => {
            row.classList.remove("gc_row_hidden", "gc_row_highlight");
        });
    }
}

export const contactoDocsKpi = {
    component: ContactoDocsKpi,
    supportedTypes: ["integer"],
};

registry.category("fields").add("contacto_docs_kpi", contactoDocsKpi);
