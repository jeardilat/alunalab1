# -*- coding: utf-8 -*-
from odoo import api, models

# Constantes ajustables para la rama SQL y columna del Segundo Conductor (LICENCIA 2)
# IMPORTANTE: Los dígitos 1..6 pertenecen a gestion_vencimientos y 7..8 a gestion_mantenimiento_flota.
# El desplazamiento +9 garantiza IDs únicos en PostgreSQL sin colisionar con ninguna otra rama.
DRIVER2_SQL_ID_OFFSET = 9
DRIVER2_DOC_LABEL = 'LICENCIA 2'
DRIVER2_COLUMN_KEY = 'special_lic2'
DRIVER2_COLUMN_FULL_NAME = 'Licencia Conductor 2'


class GestionVencimientosItemDriver2(models.Model):
    """
    Extiende la Vista SQL gestion.vencimientos.item para incluir la Licencia del Segundo Conductor
    (LICENCIA 2) exclusivamente en los vehículos activos que tienen driver_2_id asignado,
    aplicando exactamente las mismas reglas de alertas y semáforo que LICENCIA 1.
    """
    _inherit = 'gestion.vencimientos.item'

    def init(self):
        # Limpia vistas previas en cascada antes de reconstruir la vista base y las capas heredadas
        self.env.cr.execute("DROP VIEW IF EXISTS gestion_vencimientos_card CASCADE")
        self.env.cr.execute("DROP VIEW IF EXISTS gestion_vencimientos_item_base CASCADE")
        self.env.cr.execute("DROP VIEW IF EXISTS gestion_vencimientos_item_core CASCADE")

        # Crea la vista base original (ramas 1..6)
        super().init()

        Expediente = self.env['gestion.vehiculo']
        if 'driver_2_id' not in Expediente._fields:
            return

        Contacto = self.env['gestion.contacto']

        # Filtros obligatorios: SOLO vehículos activos que tengan Segundo Conductor asignado
        veh_active_cond = "AND v.active IS TRUE" if 'active' in Expediente._fields else ""
        veh_state_cond = "AND v.state = 'activo'" if 'state' in Expediente._fields else ""

        if 'vehicle_class_id' in Expediente._fields:
            vclass_model = self.env[Expediente._fields['vehicle_class_id'].comodel_name]
            vclass_join = f"LEFT JOIN {vclass_model._table} vc ON vc.id = v.vehicle_class_id"
            vclass_expr = self._sql_char_expr(vclass_model, 'vc', 'name', "''")
        else:
            vclass_join = ""
            vclass_expr = "''::varchar"

        veh_contrato_expr = "v.contrato_id" if 'contrato_id' in Expediente._fields else "NULL::integer"
        veh_sup_expr = "v.supervisor_id" if 'supervisor_id' in Expediente._fields else "NULL::integer"
        plate_expr = "COALESCE(NULLIF(BTRIM(v.license_plate), ''), 'Vehículo #' || v.id::text)::varchar"

        lic2_exp_expr = (
            "COALESCE(v.driver_2_license_expiration, d2c.license_expiration_date)::date"
            if 'driver_2_license_expiration' in Expediente._fields
            else "d2c.license_expiration_date::date"
        )
        tz = getattr(self, 'REPORT_TZ', 'America/Bogota')

        # Renombra la vista base (ramas 1..6) a un nombre propio que no choca con gestion_mantenimiento_flota
        self.env.cr.execute(f"ALTER VIEW {self._table} RENAME TO gestion_vencimientos_item_core")

        query = f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                WITH cfg AS (
                    SELECT
                        COALESCE((
                            SELECT days_orange FROM gestion_vencimientos_config
                            WHERE active IS TRUE ORDER BY id LIMIT 1
                        ), 5) AS days_orange,
                        COALESCE((
                            SELECT days_purple FROM gestion_vencimientos_config
                            WHERE active IS TRUE ORDER BY id LIMIT 1
                        ), 15) AS days_purple,
                        COALESCE((
                            SELECT days_green FROM gestion_vencimientos_config
                            WHERE active IS TRUE ORDER BY id LIMIT 1
                        ), 30) AS days_green,
                        (CURRENT_TIMESTAMP AT TIME ZONE '{tz}')::date AS today
                ),
                core_items AS (
                    SELECT
                        id,
                        name,
                        scope,
                        doc_source,
                        expediente_id,
                        contacto_id,
                        veh_doc_type_id,
                        con_doc_type_id,
                        doc_name,
                        subject_name,
                        subject_subtitle,
                        subject_state,
                        role_type,
                        partner_detail,
                        contrato_id,
                        supervisor_id,
                        expiration_date,
                        days_remaining,
                        semaphore,
                        severity_order,
                        status_detail
                    FROM gestion_vencimientos_item_core
                ),
                -- RAMA 9: Licencia Conductor 2 (solo vehículos activos con driver_2_id asignado)
                driver2_raw AS (
                    SELECT
                        (v.id * 10 + {DRIVER2_SQL_ID_OFFSET})::integer AS id,
                        'vehiculo'::varchar AS scope,
                        'licencia'::varchar AS doc_source,
                        v.id::integer AS expediente_id,
                        NULL::integer AS contacto_id,
                        NULL::integer AS veh_doc_type_id,
                        NULL::integer AS con_doc_type_id,
                        '{DRIVER2_DOC_LABEL}'::varchar AS doc_name,
                        {plate_expr} AS subject_name,
                        {vclass_expr} AS subject_subtitle,
                        COALESCE(v.state, 'activo')::varchar AS subject_state,
                        NULL::varchar AS role_type,
                        COALESCE(d2p.name, '')::varchar AS partner_detail,
                        {veh_contrato_expr}::integer AS contrato_id,
                        {veh_sup_expr}::integer AS supervisor_id,
                        {lic2_exp_expr} AS expiration_date
                    FROM {Expediente._table} v
                    {vclass_join}
                    LEFT JOIN res_partner d2p ON d2p.id = v.driver_2_id
                    LEFT JOIN (
                        SELECT DISTINCT ON (gc.partner_id)
                               gc.partner_id,
                               gc.license_expiration_date
                        FROM {Contacto._table} gc
                        WHERE gc.partner_id IS NOT NULL
                          AND gc.license_expiration_date IS NOT NULL
                        ORDER BY gc.partner_id, gc.id DESC
                    ) d2c ON d2c.partner_id = v.driver_2_id
                    WHERE v.driver_2_id IS NOT NULL
                      {veh_active_cond}
                      {veh_state_cond}
                ),
                driver2_items AS (
                    SELECT
                        r.id,
                        (r.subject_name || ' · ' || r.doc_name)::varchar AS name,
                        r.scope,
                        r.doc_source,
                        r.expediente_id,
                        r.contacto_id,
                        r.veh_doc_type_id,
                        r.con_doc_type_id,
                        r.doc_name,
                        r.subject_name,
                        r.subject_subtitle,
                        r.subject_state,
                        r.role_type,
                        r.partner_detail,
                        r.contrato_id,
                        r.supervisor_id,
                        r.expiration_date,
                        CASE
                            WHEN r.expiration_date IS NULL THEN NULL::integer
                            ELSE (r.expiration_date - cfg.today)::integer
                        END AS days_remaining,
                        CASE
                            WHEN r.expiration_date IS NULL THEN 'rojo'::varchar
                            WHEN (r.expiration_date - cfg.today) <= 0 THEN 'rojo'::varchar
                            WHEN (r.expiration_date - cfg.today) <= cfg.days_orange THEN 'naranja'::varchar
                            WHEN (r.expiration_date - cfg.today) <= cfg.days_purple THEN 'morado'::varchar
                            WHEN (r.expiration_date - cfg.today) <= cfg.days_green THEN 'verde'::varchar
                            ELSE 'gris'::varchar
                        END AS semaphore,
                        CASE
                            WHEN r.expiration_date IS NULL THEN 2
                            WHEN (r.expiration_date - cfg.today) <= 0 THEN 1
                            WHEN (r.expiration_date - cfg.today) <= cfg.days_orange THEN 3
                            WHEN (r.expiration_date - cfg.today) <= cfg.days_purple THEN 4
                            WHEN (r.expiration_date - cfg.today) <= cfg.days_green THEN 5
                            ELSE 6
                        END AS severity_order,
                        CASE
                            WHEN r.expiration_date IS NULL THEN 'Falta fecha'::varchar
                            WHEN (r.expiration_date - cfg.today) < 0 THEN ('Vencido hace ' || ABS(r.expiration_date - cfg.today)::text || ' d')::varchar
                            WHEN (r.expiration_date - cfg.today) = 0 THEN 'Vence hoy'::varchar
                            ELSE ('En ' || (r.expiration_date - cfg.today)::text || ' d')::varchar
                        END AS status_detail
                    FROM driver2_raw r
                    CROSS JOIN cfg
                )
                SELECT * FROM core_items
                UNION ALL
                SELECT * FROM driver2_items
            )
        """
        self.env.cr.execute(query)


class GestionVencimientosDashboardDriver2(models.AbstractModel):
    """
    Extiende el modelo abstracto gestion.vencimientos.dashboard para incluir la columna
    LICENCIA 2 justo al lado de LICENCIA 1 en el Dashboard y Reporte PDF:
    - Si el vehículo tiene Conductor 2: evalúa vencimiento / falta de fecha igual que Conductor 1.
    - Si el vehículo NO tiene Conductor 2: muestra 'No Aplica' sin generar alertas falsas.
    """
    _inherit = 'gestion.vencimientos.dashboard'

    @api.model
    def _get_vehicles_matrix(self, today, thresholds, only_active=True):
        res = super()._get_vehicles_matrix(today, thresholds, only_active=only_active)
        Expediente = self.env['gestion.vehiculo']
        if 'driver_2_id' not in Expediente._fields:
            return res

        columns = list(res.get('columns') or [])
        rows = res.get('rows') or []

        if any(col.get('key') == DRIVER2_COLUMN_KEY for col in columns):
            return res

        lic2_col = {
            'key': DRIVER2_COLUMN_KEY,
            'label': DRIVER2_DOC_LABEL,
            'full_name': DRIVER2_COLUMN_FULL_NAME,
        }
        lic1_idx = next((idx for idx, col in enumerate(columns) if col.get('key') == 'special_lic1'), None)
        if lic1_idx is not None:
            columns.insert(lic1_idx + 1, lic2_col)
        else:
            columns.append(lic2_col)

        exp_ids = [row['id'] for row in rows if row.get('id')]
        expedientes = Expediente.browse(exp_ids)
        exp_by_id = {exp.id: exp for exp in expedientes}

        # Respaldo de fecha de licencia en gestion.contacto para los Conductores 2
        driver2_partner_ids = expedientes.mapped('driver_2_id').ids
        contact_lic2_by_partner = {}
        if driver2_partner_ids and 'gestion.contacto' in self.env:
            contacts = self.env['gestion.contacto'].search([
                ('partner_id', 'in', driver2_partner_ids),
                ('license_expiration_date', '!=', False),
            ], order='id asc')
            for contact in contacts:
                contact_lic2_by_partner[contact.partner_id.id] = contact.license_expiration_date

        for row in rows:
            exp = exp_by_id.get(row.get('id'))
            cells = dict(row.get('cells') or {})
            driver2 = exp.driver_2_id if exp else False

            if driver2:
                lic2_date = getattr(exp, 'driver_2_license_expiration', False)
                if not lic2_date:
                    lic2_date = contact_lic2_by_partner.get(driver2.id, False)
                cells[DRIVER2_COLUMN_KEY] = self._build_cell(
                    lic2_date,
                    today,
                    thresholds,
                    applies=True,
                    extra_label=f'{DRIVER2_DOC_LABEL} ({driver2.name})',
                )
            else:
                cells[DRIVER2_COLUMN_KEY] = self._build_cell(
                    False,
                    today,
                    thresholds,
                    applies=False,
                    extra_label=DRIVER2_COLUMN_FULL_NAME,
                )

            worst_color, alert_counts = self._summarize_row_alerts(cells)
            row['cells'] = cells
            row['worst_color'] = worst_color
            row['alert_counts'] = alert_counts
            row['driver_2_name'] = driver2.name if driver2 else ''

            if driver2 and driver2.name:
                extra_search = self._normalize_text(driver2.name)
                if extra_search and extra_search not in (row.get('search_blob') or ''):
                    row['search_blob'] = f"{row.get('search_blob', '')} {extra_search}".strip()

        res['columns'] = columns
        res['rows'] = rows
        return res
