# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class GestionVencimientosItem(models.Model):
    """Vista SQL base en tiempo real (solo Activos) que alimenta la Dona SVG, el Drawer y el PDF."""
    _name = 'gestion.vencimientos.item'
    _description = 'Detalle de Vencimientos por Documento (Vista SQL)'
    _auto = False
    _rec_name = 'name'
    _order = 'severity_order asc, expiration_date asc, subject_name asc, id asc'

    # Parámetro ajustable: zona horaria usada para cambiar colores automáticamente cada medianoche
    REPORT_TZ = 'America/Bogota'

    ROLE_LABELS = {
        'conductor': 'Conductor',
        'propietario': 'Propietario',
        'propietario_conductor': 'Propietario Conductor',
        'adulto_acompanante': 'Adulto Acompañante',
        'administrativo': 'Administrativo',
    }

    name = fields.Char(string='Referencia', readonly=True)
    scope = fields.Selection(
        selection=[
            ('vehiculo', 'Vehículos'),
            ('contacto', 'Contactos'),
        ],
        string='Módulo',
        readonly=True,
    )
    doc_source = fields.Selection(
        selection=[
            ('documento', 'Documento de Catálogo'),
            ('convenio', 'Convenio Empresarial'),
            ('fuec', 'Extracto FUEC'),
            ('licencia', 'Licencia de Conducción'),
        ],
        string='Origen',
        readonly=True,
    )

    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente Vehicular',
        readonly=True,
    )
    contacto_id = fields.Many2one(
        comodel_name='gestion.contacto',
        string='Contacto Operativo',
        readonly=True,
    )
    veh_doc_type_id = fields.Many2one(
        comodel_name='gestion.vehiculo.doc.tipo',
        string='Tipo Doc. Vehículo',
        readonly=True,
    )
    con_doc_type_id = fields.Many2one(
        comodel_name='gestion.contacto.documento.tipo',
        string='Documento / Curso',
        readonly=True,
    )

    doc_name = fields.Char(string='Documento', readonly=True)
    subject_name = fields.Char(string='Placa / Contacto', readonly=True)
    subject_subtitle = fields.Char(string='Clase / Identificación', readonly=True)
    subject_state = fields.Selection(
        selection=[
            ('activo', 'Activo'),
            ('solicitud', 'Solicitud'),
            ('inactivo', 'Inactivo'),
        ],
        string='Estado Ficha',
        readonly=True,
    )
    role_type = fields.Selection(
        selection=[
            ('conductor', 'Conductor'),
            ('propietario', 'Propietario'),
            ('propietario_conductor', 'Propietario Conductor'),
            ('adulto_acompanante', 'Adulto Acompañante'),
            ('administrativo', 'Administrativo'),
        ],
        string='Rol',
        readonly=True,
    )
    partner_detail = fields.Char(string='Conductor / Placa', readonly=True)

    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        readonly=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor',
        readonly=True,
    )

    expiration_date = fields.Date(string='Fecha Vencimiento', readonly=True)
    days_remaining = fields.Integer(string='Días', readonly=True)
    status_detail = fields.Char(string='Detalle Vigencia', readonly=True)
    severity_order = fields.Integer(string='Prioridad', readonly=True)
    semaphore = fields.Selection(
        selection=[
            ('rojo', 'Vencido / Falta'),
            ('naranja', 'Crítico'),
            ('morado', 'Próximo'),
            ('verde', 'Por Renovar'),
            ('gris', 'Al Día'),
        ],
        string='Semáforo',
        readonly=True,
        group_expand=True,
    )

    @staticmethod
    def _sql_char_expr(model, alias, field_name, fallback="''"):
        """Genera SQL seguro tanto para VARCHAR como para JSONB traducibles en Odoo 19/20."""
        if field_name not in model._fields:
            return f"({fallback})::varchar"
        field = model._fields[field_name]
        if getattr(field, 'translate', False):
            return (
                f"COALESCE({alias}.{field_name}->>'es_CO', "
                f"{alias}.{field_name}->>'es_ES', "
                f"{alias}.{field_name}->>'en_US', {fallback})::varchar"
            )
        return f"COALESCE({alias}.{field_name}::text, {fallback})::varchar"

    def init(self):
        """Crea la Vista SQL base (filtrando solo registros Activos) y limpia vistas dependientes."""
        self.env.cr.execute("DROP VIEW IF EXISTS gestion_vencimientos_card CASCADE")
        self.env.cr.execute(f"DROP VIEW IF EXISTS {self._table} CASCADE")

        Expediente = self.env['gestion.vehiculo']
        VehDoc = self.env['gestion.vehiculo.documento']
        veh_dt_model_name = VehDoc._fields['doc_type_id'].comodel_name
        VehDocType = self.env[veh_dt_model_name]

        Contacto = self.env['gestion.contacto']
        ConDoc = self.env['gestion.contacto.documento']
        ConDocType = self.env['gestion.contacto.documento.tipo']

        veh_dt_name = self._sql_char_expr(VehDocType, 'vdt', 'name', "'Documento'")
        veh_dt_code = self._sql_char_expr(VehDocType, 'vdt', 'code', "''")
        veh_doc_label = f"UPPER(COALESCE(NULLIF(BTRIM({veh_dt_code}), ''), {veh_dt_name}))::varchar"

        con_dt_name = self._sql_char_expr(ConDocType, 'cdt', 'name', "'Documento'")
        con_dt_code = self._sql_char_expr(ConDocType, 'cdt', 'code', "''")
        con_doc_label = f"UPPER(COALESCE(NULLIF(BTRIM({con_dt_code}), ''), {con_dt_name}))::varchar"

        # Filtros obligatorios: SOLO vehículos y contactos en estado Activo
        veh_active_cond = "AND v.active IS TRUE" if 'active' in Expediente._fields else ""
        veh_state_cond = "AND v.state = 'activo'" if 'state' in Expediente._fields else ""
        veh_doc_active_cond = "AND vd.active IS TRUE" if 'active' in VehDoc._fields else ""

        con_active_cond = "AND c.active IS TRUE" if 'active' in Contacto._fields else ""
        con_state_cond = "AND c.state = 'activo'" if 'state' in Contacto._fields else ""
        con_doc_active_cond = "AND cd.active IS TRUE" if 'active' in ConDoc._fields else ""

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

        existing_veh_types = VehDocType.search([])
        norm_veh_types = [
            f"{getattr(dt, 'code', '') or ''} {dt.name or ''}".lower()
            for dt in existing_veh_types
        ]
        has_convenio_type = any('convenio' in n for n in norm_veh_types)
        has_fuec_type = any('fuec' in n for n in norm_veh_types)
        has_lic_type = any('licencia' in n for n in norm_veh_types)

        branches = []

        # 1. Documentos del catálogo de Vehículos Activos
        branches.append(f"""
            SELECT
                (vd.id * 10 + 1)::integer AS id,
                'vehiculo'::varchar AS scope,
                'documento'::varchar AS doc_source,
                v.id::integer AS expediente_id,
                NULL::integer AS contacto_id,
                vd.doc_type_id::integer AS veh_doc_type_id,
                NULL::integer AS con_doc_type_id,
                {veh_doc_label} AS doc_name,
                COALESCE(NULLIF(BTRIM(v.license_plate), ''), 'Vehículo #' || v.id::text)::varchar AS subject_name,
                {vclass_expr} AS subject_subtitle,
                COALESCE(v.state, 'activo')::varchar AS subject_state,
                NULL::varchar AS role_type,
                {driver1_name_expr} AS partner_detail,
                {veh_contrato_expr}::integer AS contrato_id,
                {veh_sup_expr}::integer AS supervisor_id,
                vd.expiration_date::date AS expiration_date
            FROM {VehDoc._table} vd
            JOIN {Expediente._table} v ON v.id = vd.expediente_id
            JOIN {VehDocType._table} vdt ON vdt.id = vd.doc_type_id
            {vclass_join}
            {driver1_join}
            WHERE 1 = 1
              {veh_active_cond}
              {veh_state_cond}
              {veh_doc_active_cond}
        """)

        # 2. Convenio Empresarial (solo vehículos activos con convenio activo)
        if not has_convenio_type and 'has_agreement' in Expediente._fields and 'agreement_end_date' in Expediente._fields:
            branches.append(f"""
                SELECT
                    (v.id * 10 + 2)::integer AS id,
                    'vehiculo'::varchar AS scope,
                    'convenio'::varchar AS doc_source,
                    v.id::integer AS expediente_id,
                    NULL::integer AS contacto_id,
                    NULL::integer AS veh_doc_type_id,
                    NULL::integer AS con_doc_type_id,
                    'CONVENIO'::varchar AS doc_name,
                    COALESCE(NULLIF(BTRIM(v.license_plate), ''), 'Vehículo #' || v.id::text)::varchar AS subject_name,
                    {vclass_expr} AS subject_subtitle,
                    COALESCE(v.state, 'activo')::varchar AS subject_state,
                    NULL::varchar AS role_type,
                    {driver1_name_expr} AS partner_detail,
                    {veh_contrato_expr}::integer AS contrato_id,
                    {veh_sup_expr}::integer AS supervisor_id,
                    v.agreement_end_date::date AS expiration_date
                FROM {Expediente._table} v
                {vclass_join}
                {driver1_join}
                WHERE v.has_agreement IS TRUE
                  {veh_active_cond}
                  {veh_state_cond}
            """)

        # 3. Extracto FUEC más reciente por vehículo activo
        if not has_fuec_type and 'fuec.fuec' in self.env and 'expediente_id' in self.env['fuec.fuec']._fields:
            fuec_table = self.env['fuec.fuec']._table
            branches.append(f"""
                SELECT
                    (v.id * 10 + 3)::integer AS id,
                    'vehiculo'::varchar AS scope,
                    'fuec'::varchar AS doc_source,
                    v.id::integer AS expediente_id,
                    NULL::integer AS contacto_id,
                    NULL::integer AS veh_doc_type_id,
                    NULL::integer AS con_doc_type_id,
                    'FUEC'::varchar AS doc_name,
                    COALESCE(NULLIF(BTRIM(v.license_plate), ''), 'Vehículo #' || v.id::text)::varchar AS subject_name,
                    {vclass_expr} AS subject_subtitle,
                    COALESCE(v.state, 'activo')::varchar AS subject_state,
                    NULL::varchar AS role_type,
                    {driver1_name_expr} AS partner_detail,
                    {veh_contrato_expr}::integer AS contrato_id,
                    {veh_sup_expr}::integer AS supervisor_id,
                    lf.expiration_date::date AS expiration_date
                FROM {Expediente._table} v
                {vclass_join}
                {driver1_join}
                LEFT JOIN (
                    SELECT DISTINCT ON (f.expediente_id)
                           f.expediente_id,
                           f.expiration_date
                    FROM {fuec_table} f
                    WHERE f.state IN ('active', 'expired')
                      AND f.expiration_date IS NOT NULL
                    ORDER BY f.expediente_id,
                             CASE WHEN f.state = 'active' THEN 0 ELSE 1 END,
                             f.expiration_date DESC,
                             f.id DESC
                ) lf ON lf.expediente_id = v.id
                WHERE 1 = 1
                  {veh_active_cond}
                  {veh_state_cond}
            """)

        # 4. Licencia Conductor 1 por vehículo activo
        if not has_lic_type and 'driver_1_id' in Expediente._fields:
            lic_exp_expr = (
                "COALESCE(v.driver_1_license_expiration, d1c.license_expiration_date)::date"
                if 'driver_1_license_expiration' in Expediente._fields
                else "d1c.license_expiration_date::date"
            )
            branches.append(f"""
                SELECT
                    (v.id * 10 + 4)::integer AS id,
                    'vehiculo'::varchar AS scope,
                    'licencia'::varchar AS doc_source,
                    v.id::integer AS expediente_id,
                    NULL::integer AS contacto_id,
                    NULL::integer AS veh_doc_type_id,
                    NULL::integer AS con_doc_type_id,
                    'LICENCIA 1'::varchar AS doc_name,
                    COALESCE(NULLIF(BTRIM(v.license_plate), ''), 'Vehículo #' || v.id::text)::varchar AS subject_name,
                    {vclass_expr} AS subject_subtitle,
                    COALESCE(v.state, 'activo')::varchar AS subject_state,
                    NULL::varchar AS role_type,
                    {driver1_name_expr} AS partner_detail,
                    {veh_contrato_expr}::integer AS contrato_id,
                    {veh_sup_expr}::integer AS supervisor_id,
                    {lic_exp_expr} AS expiration_date
                FROM {Expediente._table} v
                {vclass_join}
                {driver1_join}
                LEFT JOIN (
                    SELECT DISTINCT ON (gc.partner_id)
                           gc.partner_id,
                           gc.license_expiration_date
                    FROM {Contacto._table} gc
                    WHERE gc.partner_id IS NOT NULL
                      AND gc.license_expiration_date IS NOT NULL
                    ORDER BY gc.partner_id, gc.id DESC
                ) d1c ON d1c.partner_id = v.driver_1_id
                WHERE 1 = 1
                  {veh_active_cond}
                  {veh_state_cond}
            """)

        # 5. Documentos, exámenes y cursos de Contactos / Conductores Activos
        branches.append(f"""
            SELECT
                (cd.id * 10 + 5)::integer AS id,
                'contacto'::varchar AS scope,
                CASE
                    WHEN UPPER(BTRIM({con_dt_code})) = 'LIC' THEN 'licencia'::varchar
                    ELSE 'documento'::varchar
                END AS doc_source,
                c.expediente_id::integer AS expediente_id,
                c.id::integer AS contacto_id,
                NULL::integer AS veh_doc_type_id,
                cd.doc_type_id::integer AS con_doc_type_id,
                {con_doc_label} AS doc_name,
                COALESCE(NULLIF(BTRIM(c.name), ''), 'Contacto #' || c.id::text)::varchar AS subject_name,
                COALESCE(NULLIF(BTRIM(c.vat), ''), COALESCE(c.phone, ''))::varchar AS subject_subtitle,
                COALESCE(c.state, 'activo')::varchar AS subject_state,
                c.role_type::varchar AS role_type,
                COALESCE(c.license_plate, '')::varchar AS partner_detail,
                c.vehicle_contrato_id::integer AS contrato_id,
                cv.supervisor_id::integer AS supervisor_id,
                CASE
                    WHEN UPPER(BTRIM({con_dt_code})) = 'LIC'
                    THEN COALESCE(cd.expiration_date, c.license_expiration_date)::date
                    ELSE cd.expiration_date::date
                END AS expiration_date
            FROM {ConDoc._table} cd
            JOIN {Contacto._table} c ON c.id = cd.contacto_id
            JOIN {ConDocType._table} cdt ON cdt.id = cd.doc_type_id
            LEFT JOIN {Expediente._table} cv ON cv.id = c.expediente_id
            WHERE NOT (UPPER(BTRIM({con_dt_code})) = 'LIC' AND c.role_type = 'adulto_acompanante')
              {con_doc_active_cond}
              {con_active_cond}
              {con_state_cond}
        """)

        # 6. Respaldo Licencia de Contacto Activo si solo está en cabecera
        branches.append(f"""
            SELECT
                (c.id * 10 + 6)::integer AS id,
                'contacto'::varchar AS scope,
                'licencia'::varchar AS doc_source,
                c.expediente_id::integer AS expediente_id,
                c.id::integer AS contacto_id,
                NULL::integer AS veh_doc_type_id,
                (
                    SELECT cdt_lic.id
                    FROM {ConDocType._table} cdt_lic
                    WHERE UPPER(BTRIM(COALESCE(cdt_lic.code, ''))) = 'LIC'
                    ORDER BY cdt_lic.id
                    LIMIT 1
                )::integer AS con_doc_type_id,
                'LIC'::varchar AS doc_name,
                COALESCE(NULLIF(BTRIM(c.name), ''), 'Contacto #' || c.id::text)::varchar AS subject_name,
                COALESCE(NULLIF(BTRIM(c.vat), ''), COALESCE(c.phone, ''))::varchar AS subject_subtitle,
                COALESCE(c.state, 'activo')::varchar AS subject_state,
                c.role_type::varchar AS role_type,
                COALESCE(c.license_plate, '')::varchar AS partner_detail,
                c.vehicle_contrato_id::integer AS contrato_id,
                cv.supervisor_id::integer AS supervisor_id,
                c.license_expiration_date::date AS expiration_date
            FROM {Contacto._table} c
            LEFT JOIN {Expediente._table} cv ON cv.id = c.expediente_id
            WHERE c.role_type IN ('conductor', 'propietario_conductor')
              AND c.license_expiration_date IS NOT NULL
              {con_active_cond}
              {con_state_cond}
              AND NOT EXISTS (
                  SELECT 1
                  FROM {ConDoc._table} cd_ex
                  JOIN {ConDocType._table} cdt_ex ON cdt_ex.id = cd_ex.doc_type_id
                  WHERE cd_ex.contacto_id = c.id
                    AND UPPER(BTRIM(COALESCE(cdt_ex.code, ''))) = 'LIC'
                    {con_doc_active_cond.replace('cd.', 'cd_ex.')}
              )
        """)

        union_sql = "\nUNION ALL\n".join(branches)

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
                        (CURRENT_TIMESTAMP AT TIME ZONE '{self.REPORT_TZ}')::date AS today
                ),
                raw_items AS (
                    {union_sql}
                )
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
                FROM raw_items r
                CROSS JOIN cfg
            )
        """
        self.env.cr.execute(query)

    # -------------------------------------------------------------------------
    # SERVICIO LIGERO PARA LA DONA SVG Y EL DRAWER AGRUPADO POR PLACA/CONTACTO
    # -------------------------------------------------------------------------
    @api.model
    def get_panel_donut_data(self, domain=None):
        """Calcula la Dona SVG (con los 5 niveles) y agrupa el Drawer en 1 tarjeta por placa/contacto."""
        base_domain = list(domain or [])
        items = self.search(base_domain, order='severity_order asc, expiration_date asc, subject_name asc, id asc')
        thresholds = self.env['gestion.vencimientos.config'].get_active_thresholds()
        today = fields.Date.context_today(self)

        counts = {'rojo': 0, 'naranja': 0, 'morado': 0, 'verde': 0, 'gris': 0}
        grouped_maps = {k: {} for k in counts}
        cards_by_sem = {k: [] for k in counts}

        for it in items:
            sem = it.semaphore if it.semaphore in counts else 'gris'
            counts[sem] += 1

            is_veh = (it.scope == 'vehiculo')
            res_model = 'gestion.vehiculo' if is_veh else 'gestion.contacto'
            res_id = it.expediente_id.id if is_veh else it.contacto_id.id
            card_key = f'{it.scope}_{res_id}_{sem}'

            card = grouped_maps[sem].get(card_key)
            if not card:
                secondary = (
                    it.partner_detail or 'Sin conductor'
                    if is_veh
                    else (
                        self.ROLE_LABELS.get(it.role_type, it.role_type or '')
                        + (f' · {it.partner_detail}' if it.partner_detail else '')
                    )
                )
                card = {
                    'key': card_key,
                    'scope': it.scope,
                    'scope_label': 'Vehículo' if is_veh else 'Contacto',
                    'subject_name': it.subject_name or '',
                    'subject_subtitle': it.subject_subtitle or '',
                    'contrato': it.contrato_id.name if it.contrato_id else '',
                    'project': it.contrato_id.name if it.contrato_id else '',
                    'supervisor': it.supervisor_id.name if it.supervisor_id else '',
                    'secondary': secondary or '—',
                    'res_model': res_model,
                    'res_id': res_id,
                    'item_ids': [],
                    'docs': [],
                }
                grouped_maps[sem][card_key] = card
                cards_by_sem[sem].append(card)

            card['item_ids'].append(it.id)
            card['docs'].append({
                'id': it.id,
                'doc_name': it.doc_name or '',
                'date_text': it.expiration_date.strftime('%d-%m-%Y') if it.expiration_date else 'Falta',
                'status_detail': it.status_detail or '',
            })

        total = len(items)
        healthy_count = counts['verde'] + counts['gris']
        health_pct = round((healthy_count / total) * 100) if total else 0

        return {
            'today': today.strftime('%d-%m-%Y'),
            'config': thresholds,
            'total': total,
            'health_pct': health_pct,
            'counts': counts,
            'all_item_ids': items.ids,
            'cards_by_semaphore': cards_by_sem,
        }

    # -------------------------------------------------------------------------
    # ACCIONES DE NAVEGACIÓN E IMPRESIÓN PDF EJECUTIVO
    # -------------------------------------------------------------------------
    def action_open_source_record(self):
        """Abre directamente el Expediente Vehicular o la Ficha de Contacto para editar."""
        self.ensure_one()
        if self.scope == 'vehiculo' and self.expediente_id:
            return {
                'type': 'ir.actions.act_window',
                'name': _('Expediente Vehicular'),
                'res_model': 'gestion.vehiculo',
                'res_id': self.expediente_id.id,
                'view_mode': 'form',
                'target': 'current',
            }
        if self.scope == 'contacto' and self.contacto_id:
            return {
                'type': 'ir.actions.act_window',
                'name': _('Contacto Operativo'),
                'res_model': 'gestion.contacto',
                'res_id': self.contacto_id.id,
                'view_mode': 'form',
                'target': 'current',
            }
        return False

    @api.model
    def action_print_executive_pdf(self, item_ids):
        """Dispara el Informe Ejecutivo PDF Vertical para los registros indicados."""
        items = self.browse(item_ids)
        return self.env.ref('gestion_vencimientos.action_report_vencimientos_ejecutivo').report_action(items)


class GestionVencimientosCard(models.Model):
    """Vista SQL agrupada (1 tarjeta por Placa/Contacto en cada columna de alerta, sin Al Día)."""
    _name = 'gestion.vencimientos.card'
    _description = 'Tarjetas Agrupadas de Alertas de Vencimientos (Vista SQL)'
    _auto = False
    _rec_name = 'name'
    _order = 'severity_order asc, nearest_expiration_date asc, subject_name asc, id asc'

    name = fields.Char(string='Referencia', readonly=True)
    scope = fields.Selection(
        selection=[
            ('vehiculo', 'Vehículos'),
            ('contacto', 'Contactos'),
        ],
        string='Módulo',
        readonly=True,
    )
    subject_state = fields.Selection(
        selection=[
            ('activo', 'Activo'),
            ('solicitud', 'Solicitud'),
            ('inactivo', 'Inactivo'),
        ],
        string='Estado Ficha',
        readonly=True,
    )
    source_model = fields.Char(string='Modelo Origen', readonly=True)
    source_res_id = fields.Integer(string='ID Origen', readonly=True)

    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente Vehicular',
        readonly=True,
    )
    contacto_id = fields.Many2one(
        comodel_name='gestion.contacto',
        string='Contacto Operativo',
        readonly=True,
    )

    subject_name = fields.Char(string='Placa / Contacto', readonly=True)
    subject_subtitle = fields.Char(string='Clase / Identificación', readonly=True)
    role_type = fields.Selection(
        selection=[
            ('conductor', 'Conductor'),
            ('propietario', 'Propietario'),
            ('propietario_conductor', 'Propietario Conductor'),
            ('adulto_acompanante', 'Adulto Acompañante'),
            ('administrativo', 'Administrativo'),
        ],
        string='Rol',
        readonly=True,
    )
    partner_detail = fields.Char(string='Conductor / Placa', readonly=True)

    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        readonly=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor',
        readonly=True,
    )

    # Solo los 4 niveles de alerta: Al Día ('gris') queda omitido del tablero Kanban
    semaphore = fields.Selection(
        selection=[
            ('rojo', 'Vencido / Falta'),
            ('naranja', 'Crítico'),
            ('morado', 'Próximo'),
            ('verde', 'Por Renovar'),
        ],
        string='Semáforo',
        readonly=True,
        group_expand=True,
    )
    severity_order = fields.Integer(string='Prioridad', readonly=True)
    doc_count = fields.Integer(string='Cantidad Alertas', readonly=True)
    nearest_expiration_date = fields.Date(string='Próximo Vencimiento', readonly=True)
    doc_name = fields.Char(string='Documentos en Alerta', readonly=True)
    docs_payload = fields.Text(string='Detalle Documentos', readonly=True)

    def init(self):
        """Agrupa en PostgreSQL 1 fila por Placa/Contacto en cada color de alerta (omitiendo Al Día)."""
        self.env.cr.execute(f"DROP VIEW IF EXISTS {self._table} CASCADE")
        query = f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT
                    (
                        COALESCE(
                            CASE WHEN scope = 'vehiculo' THEN expediente_id ELSE contacto_id END,
                            0
                        ) * 100
                        + CASE WHEN scope = 'vehiculo' THEN 10 ELSE 20 END
                        + CASE semaphore
                            WHEN 'rojo' THEN 1
                            WHEN 'naranja' THEN 2
                            WHEN 'morado' THEN 3
                            ELSE 4
                          END
                    )::integer AS id,
                    (MAX(subject_name) || ' (' || COUNT(*)::text || ')')::varchar AS name,
                    scope,
                    'activo'::varchar AS subject_state,
                    (CASE WHEN scope = 'vehiculo' THEN 'gestion.vehiculo' ELSE 'gestion.contacto' END)::varchar AS source_model,
                    (CASE WHEN scope = 'vehiculo' THEN expediente_id ELSE contacto_id END)::integer AS source_res_id,
                    MAX(expediente_id)::integer AS expediente_id,
                    MAX(contacto_id)::integer AS contacto_id,
                    MAX(subject_name)::varchar AS subject_name,
                    MAX(subject_subtitle)::varchar AS subject_subtitle,
                    MAX(role_type)::varchar AS role_type,
                    MAX(partner_detail)::varchar AS partner_detail,
                    MAX(contrato_id)::integer AS contrato_id,
                    MAX(supervisor_id)::integer AS supervisor_id,
                    semaphore,
                    MIN(severity_order)::integer AS severity_order,
                    COUNT(*)::integer AS doc_count,
                    MIN(expiration_date)::date AS nearest_expiration_date,
                    STRING_AGG(
                        doc_name,
                        ', '
                        ORDER BY severity_order ASC, expiration_date ASC NULLS FIRST, doc_name ASC
                    )::varchar AS doc_name,
                    STRING_AGG(
                        COALESCE(doc_name, '') || '||' ||
                        COALESCE(TO_CHAR(expiration_date, 'DD-MM-YYYY'), 'Falta') || '||' ||
                        COALESCE(status_detail, ''),
                        ';;'
                        ORDER BY severity_order ASC, expiration_date ASC NULLS FIRST, doc_name ASC
                    )::text AS docs_payload
                FROM gestion_vencimientos_item
                WHERE semaphore IN ('rojo', 'naranja', 'morado', 'verde')
                  AND (
                      (scope = 'vehiculo' AND expediente_id IS NOT NULL)
                      OR (scope = 'contacto' AND contacto_id IS NOT NULL)
                  )
                GROUP BY
                    scope,
                    CASE WHEN scope = 'vehiculo' THEN expediente_id ELSE contacto_id END,
                    semaphore
            )
        """
        self.env.cr.execute(query)

    def action_open_source_record(self):
        """Abre la ficha real (Vehículo o Contacto) desde la vista Lista u otras acciones."""
        self.ensure_one()
        if self.source_model and self.source_res_id:
            return {
                'type': 'ir.actions.act_window',
                'name': _('Expediente Vehicular') if self.source_model == 'gestion.vehiculo' else _('Contacto Operativo'),
                'res_model': self.source_model,
                'res_id': self.source_res_id,
                'view_mode': 'form',
                'target': 'current',
            }
        return False
