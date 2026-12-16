/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const SEVERITY_RANK = {
    rojo: 1,
    naranja: 2,
    morado: 3,
    verde: 4,
    gris: 5,
    no_aplica: 6,
};

/**
 * Tablero Matriz Completo de Vencimientos (OWL 3).
 * Conserva la experiencia 100% JS y agrega el selector de documentos con casillas
 * sincronizado con los KPIs, Excel (CSV) y PDF horizontal.
 */
export class VencimientosDashboard extends Component {
    static template = "gestion_vencimientos.VencimientosDashboard";
    props = useProps();

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");

        const initialTab = this.props.action?.context?.default_tab || "vehicles";

        this.state = proxy({
            loading: true,
            printingPdf: false,
            dropdownOpen: false,
            activeTab: initialTab,
            onlyActive: true,
            searchQuery: "",
            contratoFilter: "",
            supervisorFilter: "",
            roleFilter: "",
            statusFilter: "all",
            today: "",
            config: { days_orange: 5, days_purple: 15, days_green: 30 },
            vehicles: { columns: [], rows: [], contratos: [], supervisors: [] },
            contacts: { columns: [], rows: [], contratos: [], supervisors: [], roles: [] },
            selectedColsByTab: { vehicles: {}, contacts: {} },
        });

        this._onOutsideClick = (ev) => {
            if (this.state.dropdownOpen && !ev.target.closest(".gv_doc_dropdown_wrap")) {
                this.state.dropdownOpen = false;
            }
        };

        onWillStart(async () => {
            await this.loadData();
        });

        onMounted(() => {
            document.addEventListener("click", this._onOutsideClick);
        });

        onWillUnmount(() => {
            document.removeEventListener("click", this._onOutsideClick);
        });
    }

    _initSelectedCols(tabName, columns) {
        const current = this.state.selectedColsByTab[tabName] || {};
        const nextMap = {};
        for (const col of columns || []) {
            nextMap[col.key] = col.key in current ? current[col.key] : true;
        }
        this.state.selectedColsByTab[tabName] = nextMap;
    }

    async loadData() {
        this.state.loading = true;
        try {
            const result = await this.orm.call(
                "gestion.vencimientos.dashboard",
                "get_dashboard_data",
                [],
                { only_active: this.state.onlyActive }
            );
            this.state.today = result.today || "";
            this.state.config = result.config || { days_orange: 5, days_purple: 15, days_green: 30 };
            this.state.vehicles = result.vehicles || { columns: [], rows: [], contratos: [], supervisors: [] };
            this.state.contacts = result.contacts || { columns: [], rows: [], contratos: [], supervisors: [], roles: [] };
            this._initSelectedCols("vehicles", this.state.vehicles.columns);
            this._initSelectedCols("contacts", this.state.contacts.columns);
        } catch (error) {
            this.notification.add(
                "No se pudo cargar el tablero de vencimientos. Intenta recargar la página.",
                { type: "danger" }
            );
            throw error;
        } finally {
            this.state.loading = false;
        }
    }

    get isVehiclesTab() {
        return this.state.activeTab === "vehicles";
    }

    get currentSection() {
        return this.isVehiclesTab ? this.state.vehicles : this.state.contacts;
    }

    get allCurrentColumns() {
        return this.currentSection.columns || [];
    }

    get currentSelectedMap() {
        return this.state.selectedColsByTab[this.state.activeTab] || {};
    }

    /** Solo las columnas que están marcadas con casilla en el filtro de documentos. */
    get currentColumns() {
        const sel = this.currentSelectedMap;
        return this.allCurrentColumns.filter((col) => sel[col.key] !== false);
    }

    get allDocsSelected() {
        return this.currentColumns.length === this.allCurrentColumns.length;
    }

    get docsButtonLabel() {
        const total = this.allCurrentColumns.length;
        const count = this.currentColumns.length;
        if (count === total) {
            return `Documentos: Todos (${total})`;
        }
        if (count === 0) {
            return "Documentos: Ninguno";
        }
        return `Documentos: ${count} de ${total}`;
    }

    get vehiclesTotalCount() {
        return (this.state.vehicles.rows || []).length;
    }

    get contactsTotalCount() {
        return (this.state.contacts.rows || []).length;
    }

    _evaluateRow(row) {
        const counts = { rojo: 0, naranja: 0, morado: 0, verde: 0, gris: 0 };
        let worstColor = "gris";
        let worstRank = SEVERITY_RANK.gris;

        for (const col of this.currentColumns) {
            const cell = row.cells?.[col.key];
            const color = cell?.color || "no_aplica";
            if (color in counts) {
                counts[color] += 1;
            }
            const rank = SEVERITY_RANK[color] || 6;
            if (color !== "no_aplica" && rank < worstRank) {
                worstRank = rank;
                worstColor = color;
            }
        }
        return { counts, worstColor };
    }

    /** Filas filtradas por búsqueda, proyecto, supervisor y rol (antes del filtro de semáforo). */
    get baseFilteredRows() {
        const rows = this.currentSection.rows || [];
        const query = this._normalize(this.state.searchQuery);
        const proj = this.state.contratoFilter;
        const sup = this.state.supervisorFilter;
        const role = this.state.roleFilter;

        return rows.filter((row) => {
            if (query && !(row.search_blob || "").includes(query)) {
                return false;
            }
            if (proj && row.contrato !== proj) {
                return false;
            }
            if (sup && row.supervisor !== sup) {
                return false;
            }
            if (!this.isVehiclesTab && role && row.role !== role) {
                return false;
            }
            return true;
        });
    }

    /** Contadores KPI calculados dinámicamente sobre los documentos marcados. */
    get kpiSummary() {
        const rows = this.baseFilteredRows;
        let rojo = 0;
        let naranja = 0;
        let morado = 0;
        let verde = 0;
        let alDia = 0;

        for (const row of rows) {
            const { counts, worstColor } = this._evaluateRow(row);
            if (counts.rojo > 0) {
                rojo += 1;
            }
            if (counts.naranja > 0) {
                naranja += 1;
            }
            if (counts.morado > 0) {
                morado += 1;
            }
            if (counts.verde > 0) {
                verde += 1;
            }
            if (worstColor === "gris") {
                alDia += 1;
            }
        }
        return {
            total: rows.length,
            rojo,
            naranja,
            morado,
            verde,
            alDia,
        };
    }

    /** Filas finales mostradas en la matriz aplicando también la tarjeta KPI seleccionada. */
    get visibleRows() {
        const rows = this.baseFilteredRows;
        const sf = this.state.statusFilter;
        if (sf === "all") {
            return rows;
        }
        return rows.filter((row) => {
            const { counts, worstColor } = this._evaluateRow(row);
            if (sf === "al_dia") {
                return worstColor === "gris";
            }
            return (counts[sf] || 0) > 0;
        });
    }

    get hasActiveFilters() {
        return Boolean(
            this.state.searchQuery ||
            this.state.contratoFilter ||
            this.state.supervisorFilter ||
            this.state.roleFilter ||
            this.state.statusFilter !== "all" ||
            !this.allDocsSelected
        );
    }

    _normalize(text) {
        return String(text || "")
            .normalize("NFD")
            .replace(/[\u0300-\u036f]/g, "")
            .trim()
            .toLowerCase();
    }

    setTab(tabName) {
        if (this.state.activeTab === tabName) {
            return;
        }
        this.state.activeTab = tabName;
        this.state.dropdownOpen = false;
        this.state.contratoFilter = "";
        this.state.supervisorFilter = "";
        this.state.roleFilter = "";
        this.state.statusFilter = "all";
    }

    toggleDropdown(ev) {
        ev.stopPropagation();
        this.state.dropdownOpen = !this.state.dropdownOpen;
    }

    toggleAllDocs() {
        const nextVal = !this.allDocsSelected;
        const sel = this.currentSelectedMap;
        for (const col of this.allCurrentColumns) {
            sel[col.key] = nextVal;
        }
    }

    toggleSingleDoc(colKey) {
        const sel = this.currentSelectedMap;
        sel[colKey] = !(sel[colKey] !== false);
    }

    async onToggleOnlyActive() {
        this.state.onlyActive = !this.state.onlyActive;
        await this.loadData();
    }

    onSearchInput(ev) {
        this.state.searchQuery = ev.target.value || "";
    }

    onProjectChange(ev) {
        this.state.contratoFilter = ev.target.value || "";
    }

    onSupervisorChange(ev) {
        this.state.supervisorFilter = ev.target.value || "";
    }

    onRoleChange(ev) {
        this.state.roleFilter = ev.target.value || "";
    }

    onKpiClick(filterKey) {
        this.state.statusFilter = this.state.statusFilter === filterKey ? "all" : filterKey;
    }

    clearFilters() {
        this.state.searchQuery = "";
        this.state.contratoFilter = "";
        this.state.supervisorFilter = "";
        this.state.roleFilter = "";
        this.state.statusFilter = "all";
        const sel = this.currentSelectedMap;
        for (const col of this.allCurrentColumns) {
            sel[col.key] = true;
        }
    }

    getCell(row, colKey) {
        return (
            row.cells?.[colKey] || {
                text: "No Aplica",
                color: "no_aplica",
                tooltip: "No Aplica",
            }
        );
    }

    getBadgeClass(color) {
        const map = {
            rojo: "gv_badge_rojo",
            naranja: "gv_badge_naranja",
            morado: "gv_badge_morado",
            verde: "gv_badge_verde",
            gris: "gv_badge_gris",
            no_aplica: "gv_badge_na",
        };
        return map[color] || "gv_badge_na";
    }

    openRecord(row) {
        if (!row || !row.id || !row.model) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: row.model,
            res_id: row.id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    /** Descarga el PDF horizontal respetando filas visibles y SOLO los documentos marcados. */
    async exportPdf() {
        const selectedCodes = this.currentColumns.map((c) => c.label);
        if (!selectedCodes.length) {
            this.notification.add(
                "Selecciona al menos un documento en la lista para imprimir en PDF.",
                { type: "warning" }
            );
            return;
        }
        if (!this.visibleRows.length) {
            this.notification.add("No hay filas visibles para imprimir en PDF.", { type: "warning" });
            return;
        }
        this.state.printingPdf = true;
        try {
            const reportAction = await this.orm.call(
                "gestion.vencimientos.dashboard",
                "action_print_pdf",
                [],
                {
                    tab: this.state.activeTab,
                    only_active: this.state.onlyActive,
                    search_query: this.state.searchQuery,
                    contrato_filter: this.state.contratoFilter,
                    supervisor_filter: this.state.supervisorFilter,
                    role_filter: this.state.roleFilter,
                    status_filter: this.state.statusFilter,
                    selected_doc_codes: selectedCodes,
                }
            );
            await this.action.doAction(reportAction);
        } catch (error) {
            this.notification.add(
                "No se pudo generar el informe PDF. Revisa los registros del servidor.",
                { type: "danger" }
            );
            throw error;
        } finally {
            this.state.printingPdf = false;
        }
    }

    /** Exporta a Excel (CSV UTF-8 con separador ';') exactamente las filas y columnas visibles. */
    exportCsv() {
        const cols = this.currentColumns;
        const rows = this.visibleRows;
        if (!rows.length) {
            this.notification.add("No hay filas visibles para exportar.", { type: "warning" });
            return;
        }

        const escapeCell = (val) => `"${String(val ?? "").replace(/"/g, '""')}"`;
        const lines = [];

        if (this.isVehiclesTab) {
            const headers = [
                "PLACA",
                "ESTADO",
                "CATEGORIA",
                "CLASE",
                ...cols.map((c) => c.label),
                "PROYECTO",
                "SUPERVISOR",
            ];
            lines.push(headers.map(escapeCell).join(";"));

            for (const r of rows) {
                const line = [
                    r.primary_label,
                    r.state_label,
                    r.category,
                    r.vehicle_class,
                    ...cols.map((c) => this.getCell(r, c.key).text),
                    r.contrato,
                    r.supervisor,
                ];
                lines.push(line.map(escapeCell).join(";"));
            }
        } else {
            const headers = [
                "CONTACTO",
                "ESTADO",
                "IDENTIFICACION",
                "CELULAR",
                "ROL",
                "PLACA",
                "SUPERVISOR",
                "PROYECTO",
                ...cols.map((c) => c.label),
            ];
            lines.push(headers.map(escapeCell).join(";"));

            for (const r of rows) {
                const line = [
                    r.primary_label,
                    r.state_label,
                    r.vat,
                    r.phone,
                    r.role,
                    r.plate,
                    r.supervisor,
                    r.contrato,
                    ...cols.map((c) => this.getCell(r, c.key).text),
                ];
                lines.push(line.map(escapeCell).join(";"));
            }
        }

        const csvContent = "\uFEFF" + lines.join("\r\n");
        const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        const prefix = this.isVehiclesTab ? "vencimientos_vehiculos" : "vencimientos_contactos";
        link.href = url;
        link.download = `${prefix}_${this.state.today || "reporte"}.csv`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(url);

        this.notification.add(
            `Archivo exportado con ${rows.length} registro(s).`,
            { type: "success" }
        );
    }
}

registry.category("actions").add("gestion_vencimientos.dashboard_action", VencimientosDashboard);
