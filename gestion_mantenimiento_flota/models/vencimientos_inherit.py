# -*- coding: utf-8 -*-
import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class GestionVencimientosItemMantenimiento(models.Model):
    """
    Inyecta en tiempo real las Ramas SQL #7 (Preventivo Bimestral) y #8 (Correctivo/Falla en Vía Pendiente)
    dentro de gestion.vencimientos.item y reconstruye gestion.vencimientos.card para que aparezcan
    automáticamente en la Dona SVG OWL 3, Kanban, Drawer y PDF Ejecutivo.
    """
    _inherit = 'gestion.vencimientos.item'

    doc_source = fields.Selection(
        selection_add=[('mantenimiento', 'Mantenimiento Flota (Res. 315/378)')],
    )

    def init(self):
        """Extiende la vista SQL base sin duplicar ni alterar las 6 ramas originales de gestion_vencimientos."""
        super().init()

        Expediente = self.env['gestion.vehiculo']
        Mnt = self.env['gestion.vehiculo.mantenimiento']

        # Verificación defensiva: confirma que la tabla y columnas de mantenimiento ya existan en PostgreSQL
        self.env.cr.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = %s
                  AND column_name = 'next_preventive_date'
            ) AND to_regclass(%s) IS NOT NULL
            """,
            (Expediente._table, f"public.{Mnt._table}"),
        )
        ready = self.env.cr.fetchone()[0]
        if not ready:
            _logger.info("Tabla o columnas de mantenimiento aún no listas; se omite rama SQL temporalmente.")
            return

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

        if 'driver_1_id' in Expediente._fields:
            driver1_join = "LEFT JOIN res_partner d1p ON d1p.id = v.driver_1_id"
            driver1_name_expr = "COALESCE(d1p.name, '')::varchar"
        else:
            driver1_join = ""
            driver1_name_expr = "''::varchar"

        plate_expr = "COALESCE(NULLIF(BTRIM(v.license_plate), ''), 'Vehículo #' || v.id::text)::varchar"

        # Renombra la vista base original y crea encima la vista unificada con las 2 ramas de mantenimiento
        self.env.cr.execute("DROP VIEW IF EXISTS gestion_vencimientos_card CASCADE")
        self.env.cr.execute("DROP VIEW IF EXISTS gestion_vencimientos_item_base CASCADE")
        self.env.cr.execute(f"ALTER VIEW {self._table} RENAME TO gestion_vencimientos_item_base")

        tz = getattr(self, 'REPORT_TZ', 'America/Bogota')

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
                        (NOW() AT TIME ZONE '{tz}')::date AS today_col
                ),
                base_items AS (
                    SELECT
                        id, name, scope, doc_source, expediente_id, contacto_id,
                        veh_doc_type_id, con_doc_type_id, doc_name, subject_name,
                        subject_subtitle, subject_state, role_type, partner_detail,
                        contrato_id, supervisor_id, expiration_date, days_remaining,
                        status_detail, severity_order, semaphore
                    FROM gestion_vencimientos_item_base
                ),
                -- RAMA 7: Mantenimiento Preventivo Bimestral (Art. 3 Res. 315/2013 y Res. 378/2013)
                mnt_preventivo_raw AS (
                    SELECT
                        (v.id * 10 + 7)::integer AS id,
                        ({plate_expr} || ' - MNT BIMESTRAL')::varchar AS name,
                        'vehiculo'::varchar AS scope,
                        'mantenimiento'::varchar AS doc_source,
                        v.id::integer AS expediente_id,
                        NULL::integer AS contacto_id,
                        NULL::integer AS veh_doc_type_id,
                        NULL::integer AS con_doc_type_id,
                        'MNT BIMESTRAL'::varchar AS doc_name,
                        {plate_expr} AS subject_name,
                        {vclass_expr} AS subject_subtitle,
                        COALESCE(v.state, 'activo')::varchar AS subject_state,
                        NULL::varchar AS role_type,
                        {driver1_name_expr} AS partner_detail,
                        {veh_contrato_expr}::integer AS contrato_id,
                        {veh_sup_expr}::integer AS supervisor_id,
                        v.next_preventive_date::date AS expiration_date,
                        CASE
                            WHEN v.next_preventive_date IS NULL THEN NULL::integer
                            ELSE (v.next_preventive_date - cfg.today_col)::integer
                        END AS days_remaining,
                        COALESCE(v.preventive_status, 'sin_registro')::varchar AS mnt_status,
                        cfg.days_orange,
                        cfg.days_purple,
                        cfg.days_green
                    FROM {Expediente._table} v
                    CROSS JOIN cfg
                    {vclass_join}
                    {driver1_join}
                    WHERE 1 = 1
                      {veh_active_cond}
                      {veh_state_cond}
                ),
                mnt_preventivo AS (
                    SELECT
                        id, name, scope, doc_source, expediente_id, contacto_id,
                        veh_doc_type_id, con_doc_type_id, doc_name, subject_name,
                        subject_subtitle, subject_state, role_type, partner_detail,
                        contrato_id, supervisor_id, expiration_date, days_remaining,
                        CASE
                            WHEN expiration_date IS NULL THEN 'Falta Preventivo Bimestral'
                            WHEN days_remaining < 0 THEN 'Vencido hace ' || ABS(days_remaining)::text || ' día(s)'
                            WHEN days_remaining = 0 THEN 'Vence hoy'
                            WHEN mnt_status = 'vencido' THEN 'Tope Km Preventivo Superado'
                            WHEN days_remaining <= days_green THEN 'Vence en ' || days_remaining::text || ' día(s)'
                            WHEN mnt_status = 'por_vencer' THEN 'Próximo por Kilometraje'
                            ELSE 'Al día (' || days_remaining::text || ' días)'
                        END::varchar AS status_detail,
                        CASE
                            WHEN expiration_date IS NULL OR days_remaining <= 0 OR mnt_status = 'vencido' THEN 1
                            WHEN days_remaining <= days_orange OR (mnt_status = 'por_vencer' AND days_remaining > days_green) THEN 2
                            WHEN days_remaining <= days_purple THEN 3
                            WHEN days_remaining <= days_green THEN 4
                            ELSE 5
                        END::integer AS severity_order,
                        CASE
                            WHEN expiration_date IS NULL OR days_remaining <= 0 OR mnt_status = 'vencido' THEN 'rojo'
                            WHEN days_remaining <= days_orange OR (mnt_status = 'por_vencer' AND days_remaining > days_green) THEN 'naranja'
                            WHEN days_remaining <= days_purple THEN 'morado'
                            WHEN days_remaining <= days_green THEN 'verde'
                            ELSE 'gris'
                        END::varchar AS semaphore
                    FROM mnt_preventivo_raw
                ),
                -- RAMA 8: Mantenimiento Correctivo / Falla en Vía sin Aprobar (Arts. 2 y 5 Res. 315/2013)
                mnt_correctivo AS (
                    SELECT
                        (m.id * 10 + 8)::integer AS id,
                        ({plate_expr} || ' - ' || COALESCE(m.name, 'CORRECTIVO'))::varchar AS name,
                        'vehiculo'::varchar AS scope,
                        'mantenimiento'::varchar AS doc_source,
                        v.id::integer AS expediente_id,
                        NULL::integer AS contacto_id,
                        NULL::integer AS veh_doc_type_id,
                        NULL::integer AS con_doc_type_id,
                        (CASE WHEN m.is_roadside_repair IS TRUE THEN 'FALLA EN VÍA' ELSE 'CORRECTIVO' END)::varchar AS doc_name,
                        {plate_expr} AS subject_name,
                        {vclass_expr} AS subject_subtitle,
                        COALESCE(v.state, 'activo')::varchar AS subject_state,
                        NULL::varchar AS role_type,
                        {driver1_name_expr} AS partner_detail,
                        {veh_contrato_expr}::integer AS contrato_id,
                        {veh_sup_expr}::integer AS supervisor_id,
                        m.intervention_date::date AS expiration_date,
                        (m.intervention_date - cfg.today_col)::integer AS days_remaining,
                        ('Bloqueado · ' || COALESCE(m.name, 'Correctivo') || ' sin aprobar')::varchar AS status_detail,
                        1::integer AS severity_order,
                        'rojo'::varchar AS semaphore
                    FROM {Mnt._table} m
                    JOIN {Expediente._table} v ON v.id = m.expediente_id
                    CROSS JOIN cfg
                    {vclass_join}
                    {driver1_join}
                    WHERE m.maintenance_type = 'correctivo'
                      AND m.state IN ('programado', 'en_taller', 'por_aprobar')
                      AND NOT (COALESCE(m.is_roadside_repair, FALSE) IS TRUE AND COALESCE(m.is_puncture_only, FALSE) IS TRUE)
                      {veh_active_cond}
                      {veh_state_cond}
                )
                SELECT * FROM base_items
                UNION ALL
                SELECT * FROM mnt_preventivo
                UNION ALL
                SELECT * FROM mnt_correctivo
            )
        """
        self.env.cr.execute(query)

        # Reconstruye inmediatamente la vista agrupada gestion_vencimientos_card (Kanban y tarjetas)
        if 'gestion.vencimientos.card' in self.env:
            self.env['gestion.vencimientos.card'].init()
