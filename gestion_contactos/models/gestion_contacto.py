# -*- coding: utf-8 -*-
from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError


class GestionContacto(models.Model):
    """Ficha operativa centralizada para Conductores, Propietarios y Adultos Acompañantes."""
    _name = 'gestion.contacto'
    _description = 'Gestión de Contacto Operativo'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name asc'

    # Pesos oficiales DIAN (Colombia) para cálculo de Dígito de Verificación (NIT)
    DIAN_WEIGHTS = [3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71]

    # -------------------------------------------------------------------------
    # IDENTIFICACIÓN Y SINCRONIZACIÓN CON CONTACTOS (res.partner)
    # -------------------------------------------------------------------------
    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Contacto Vinculado',
        ondelete='restrict',
        copy=False,
        tracking=True,
        help='Si lo dejas vacío, se creará automáticamente en Contactos al guardar con sus etiquetas.',
    )
    image_1920 = fields.Image(string='Foto', max_width=1920, max_height=1920)
    name = fields.Char(string='Nombre Completo', required=True, tracking=True)
    role_type = fields.Selection(
        selection=[
            ('conductor', 'Conductor'),
            ('propietario', 'Propietario'),
            ('propietario_conductor', 'Propietario Conductor'),
            ('adulto_acompanante', 'Adulto Acompañante'),
            ('administrativo', 'Administrativo'),
        ],
        string='Tipo de Tercero',
        required=True,
        default='conductor',
        tracking=True,
    )
    nit_number = fields.Char(
        string='Número NIT (sin DV)',
        help='Opcional: si escribes el NIT aquí, se calculará el DV y se armará el campo Cédula / NIT.',
    )
    nit_dv = fields.Char(
        string='Dígito de Verificación',
        compute='_compute_nit_dv',
        store=True,
        readonly=True,
    )
    vat = fields.Char(string='Cédula / NIT', tracking=True)
    birth_date = fields.Date(string='Fecha de Nacimiento')
    phone = fields.Char(string='Teléfono / Celular', tracking=True)
    email = fields.Char(string='Correo Electrónico', tracking=True)
    street = fields.Char(string='Dirección')
    city = fields.Char(string='Ciudad')
    category_ids = fields.Many2many(
        comodel_name='res.partner.category',
        string='Etiquetas en Contactos',
        compute='_compute_category_ids',
        inverse='_inverse_category_ids',
        help='Editable en ambos sentidos: sincroniza automáticamente con las etiquetas de Contactos y Tipo de Tercero.',
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(string='Archivado/Activo', default=True)

    # -------------------------------------------------------------------------
    # ESTADO OPERATIVO, VEHÍCULO E HISTORIAL DE PLACAS
    # -------------------------------------------------------------------------
    state = fields.Selection(
        selection=[
            ('activo', 'Activo'),
            ('inactivo', 'Inactivo'),
        ],
        string='Estado Operativo',
        default='activo',
        required=True,
        tracking=True,
    )
    entry_date = fields.Date(string='Fecha de Vinculación', tracking=True)
    reentry_date = fields.Date(string='Fecha de Reingreso / Ingreso', tracking=True)
    exit_reason = fields.Selection(
        selection=[
            ('retiro', 'Retiro'),
            ('cambio_placa', 'Cambio de Placa'),
        ],
        string='Motivo Retiro / Cambio',
        tracking=True,
    )
    exit_date = fields.Date(string='Fecha de Retiro / Cambio de Placa', tracking=True)

    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo Asignado',
        tracking=True,
    )
    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente Vehicular',
        compute='_compute_expediente_id',
        store=True,
        precompute=True,
        readonly=True,
    )
    license_plate = fields.Char(
        string='Placa',
        related='vehicle_id.license_plate',
        store=True,
        readonly=True,
    )
    vehicle_contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato del Vehículo',
        related='expediente_id.contrato_id',
        store=True,
        readonly=True,
    )
    vehicle_state = fields.Selection(
        string='Estado del Vehículo',
        related='expediente_id.state',
        readonly=True,
    )
    vehicle_ids = fields.Many2many(
        comodel_name='fleet.vehicle',
        string='Vehículos Asociados (Propietario)',
    )
    historial_vehiculo_ids = fields.Many2many(
        comodel_name='gestion.vehiculo.conductor.historial',
        string='Historial de Placas',
        compute='_compute_historial_vehiculos',
    )
    historial_vehiculo_count = fields.Integer(
        string='Historial Placas',
        compute='_compute_historial_vehiculos',
    )

    # -------------------------------------------------------------------------
    # DATOS DE LICENCIA DE CONDUCCIÓN (SOLO CONDUCTOR / PROPIETARIO CONDUCTOR)
    # -------------------------------------------------------------------------
    license_number = fields.Char(string='N° Licencia de Conducción', tracking=True)
    license_category = fields.Char(string='Categoría', tracking=True)
    license_issue_date = fields.Date(string='Fecha de Expedición')
    license_expiration_date = fields.Date(string='Fecha de Vencimiento Licencia', tracking=True)
    runt_number = fields.Char(string='Número RUNT')
    license_restrictions = fields.Text(string='Observaciones y Restricciones')

    # -------------------------------------------------------------------------
    # CUADRO DE VIGENCIAS (EXÁMENES MÉDICOS, CURSOS Y CERTIFICADOS) + RESUMEN
    # -------------------------------------------------------------------------
    documento_ids = fields.One2many(
        comodel_name='gestion.contacto.documento',
        inverse_name='contacto_id',
        string='Exámenes, Cursos y Documentos',
    )
    docs_total_count = fields.Integer(
        string='Docs. Aplicables',
        compute='_compute_docs_summary',
        store=True,
    )
    docs_valid_count = fields.Integer(
        string='Vigentes',
        compute='_compute_docs_summary',
        store=True,
    )
    docs_expiring_count = fields.Integer(
        string='Por Vencer',
        compute='_compute_docs_summary',
        store=True,
    )
    docs_expired_count = fields.Integer(
        string='Vencidos',
        compute='_compute_docs_summary',
        store=True,
    )
    nearest_expiration_date = fields.Date(
        string='Próximo Vencimiento',
        compute='_compute_docs_summary',
        store=True,
    )
    nearest_expiration_label = fields.Char(
        string='Documento Próximo a Vencer',
        compute='_compute_docs_summary',
        store=True,
    )
    compliance_state = fields.Selection(
        selection=[
            ('al_dia', 'Al Día'),
            ('por_vencer', 'Por Vencer'),
            ('vencido', 'Con Vencidos'),
            ('sin_documentos', 'Sin Fechas'),
        ],
        string='Estado Documental',
        compute='_compute_docs_summary',
        store=True,
    )

    # -------------------------------------------------------------------------
    # SEGURIDAD SOCIAL Y BENEFICIARIOS
    # -------------------------------------------------------------------------
    ss_company_type = fields.Selection(
        selection=[
            ('propia', 'Empresa Propia'),
            ('afiliadora', 'Empresa Afiliadora'),
        ],
        string='Tipo Empresa SS',
    )
    ss_affiliate_partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Empresa Afiliadora',
    )
    eps = fields.Char(string='EPS')
    arl = fields.Char(string='ARL')
    arl_risk_level = fields.Selection(
        selection=[
            ('1', 'Nivel I'),
            ('2', 'Nivel II'),
            ('3', 'Nivel III'),
            ('4', 'Nivel IV'),
            ('5', 'Nivel V'),
        ],
        string='Nivel de Riesgo ARL',
    )
    pension_fund = fields.Char(string='Fondo de Pensión')
    severance_fund = fields.Char(string='Fondo de Cesantías')
    compensation_fund = fields.Char(string='Caja de Compensación')
    has_beneficiaries = fields.Boolean(string='Aplica Beneficiarios', default=False)
    clearance_status = fields.Selection(
        selection=[
            ('pendiente', 'Pendiente'),
            ('entregado', 'Entregado'),
            ('no_aplica', 'No Aplica'),
        ],
        string='Paz y Salvo',
    )
    clearance_date = fields.Date(string='Fecha Paz y Salvo')
    ss_notes = fields.Text(string='Observaciones Seguridad Social')

    beneficiario_ids = fields.One2many(
        comodel_name='gestion.contacto.beneficiario',
        inverse_name='contacto_id',
        string='Beneficiarios',
    )

    # -------------------------------------------------------------------------
    # OBSERVACIONES
    # -------------------------------------------------------------------------
    notes = fields.Text(string='Observaciones Generales')

    # -------------------------------------------------------------------------
    # MÉTODOS CALCULADOS E INVERSOS
    # -------------------------------------------------------------------------
    @api.depends('nit_number')
    def _compute_nit_dv(self):
        """Calcula el Dígito de Verificación colombiano según los pesos oficiales de la DIAN."""
        for rec in self:
            digits = ''.join(ch for ch in (rec.nit_number or '') if ch.isdigit())
            if not digits:
                rec.nit_dv = False
                continue
            reversed_digits = [int(d) for d in digits[::-1]]
            total = sum(d * w for d, w in zip(reversed_digits, self.DIAN_WEIGHTS))
            remainder = total % 11
            dv = remainder if remainder < 2 else 11 - remainder
            rec.nit_dv = str(dv)

    @api.depends('partner_id', 'partner_id.category_id')
    def _compute_category_ids(self):
        """Lee en tiempo real las etiquetas del contacto vinculado en Contactos (res.partner)."""
        empty_tags = self.env['res.partner.category']
        for rec in self:
            rec.category_ids = rec.partner_id.category_id if rec.partner_id else empty_tags

    def _inverse_category_ids(self):
        """Guarda las etiquetas editadas en res.partner y actualiza Tipo de Tercero si cambió el rol."""
        if self.env.context.get('skip_gestion_contacto_sync'):
            return
        tag_map = self._get_role_tags_map()
        for rec in self:
            if not rec.partner_id:
                continue
            selected_tags = rec.category_ids
            rec.partner_id.with_context(skip_gestion_contacto_sync=True).write({
                'category_id': [Command.set(selected_tags.ids)],
            })
            if not self.env.context.get('skip_role_from_tags'):
                inferred_role = rec._infer_role_from_tags(selected_tags, tag_map)
                if inferred_role and inferred_role != rec.role_type:
                    rec.with_context(skip_gestion_contacto_sync=True).write({
                        'role_type': inferred_role,
                    })

    @api.depends('vehicle_id')
    def _compute_expediente_id(self):
        """Enlaza automáticamente con el Expediente Vehicular en Gestión Vehículos."""
        Expediente = self.env['gestion.vehiculo']
        for rec in self:
            if rec.vehicle_id:
                rec.expediente_id = Expediente.search(
                    [('vehicle_id', '=', rec.vehicle_id.id)],
                    limit=1,
                )
            else:
                rec.expediente_id = False

    @api.depends('partner_id')
    def _compute_historial_vehiculos(self):
        """Consulta en vivo todos los vehículos donde este contacto ha sido Conductor 1, Conductor 2 o Adulto Acompañante."""
        Historial = self.env['gestion.vehiculo.conductor.historial']
        partner_ids = self.mapped('partner_id').ids
        by_partner = {}
        if partner_ids:
            all_lines = Historial.search(
                [('driver_id', 'in', partner_ids)],
                order='date_start desc, id desc',
            )
            for line in all_lines:
                by_partner.setdefault(line.driver_id.id, []).append(line.id)

        for rec in self:
            line_ids = by_partner.get(rec.partner_id.id, []) if rec.partner_id else []
            rec.historial_vehiculo_ids = [Command.set(line_ids)]
            rec.historial_vehiculo_count = len(line_ids)

    @api.depends(
        'documento_ids',
        'documento_ids.active',
        'documento_ids.expiration_date',
        'documento_ids.status',
        'documento_ids.doc_type_id.name',
    )
    def _compute_docs_summary(self):
        """Calcula los KPIs de vigencia, la fecha más próxima a vencer y el semáforo global."""
        for rec in self:
            active_docs = rec.documento_ids.filtered(lambda d: d.active)
            valid = active_docs.filtered(lambda d: d.status == 'vigente')
            expiring = active_docs.filtered(lambda d: d.status == 'por_vencer')
            expired = active_docs.filtered(lambda d: d.status == 'vencido')

            rec.docs_total_count = len(active_docs)
            rec.docs_valid_count = len(valid)
            rec.docs_expiring_count = len(expiring)
            rec.docs_expired_count = len(expired)

            dated_docs = active_docs.filtered(lambda d: d.expiration_date)
            if dated_docs:
                nearest = dated_docs.sorted(key=lambda d: d.expiration_date)[0]
                rec.nearest_expiration_date = nearest.expiration_date
                rec.nearest_expiration_label = nearest.doc_type_id.name
            else:
                rec.nearest_expiration_date = False
                rec.nearest_expiration_label = False

            if expired:
                rec.compliance_state = 'vencido'
            elif expiring:
                rec.compliance_state = 'por_vencer'
            elif valid:
                rec.compliance_state = 'al_dia'
            else:
                rec.compliance_state = 'sin_documentos'

    # -------------------------------------------------------------------------
    # ONCHANGES EN PANTALLA
    # -------------------------------------------------------------------------
    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Autocompleta datos básicos y etiquetas si el usuario vincula un contacto existente."""
        if not self.partner_id:
            return
        self.name = self.partner_id.name
        if self.partner_id.vat:
            self.vat = self.partner_id.vat
        if self.partner_id.phone:
            self.phone = self.partner_id.phone
        if self.partner_id.email:
            self.email = self.partner_id.email
        if self.partner_id.street:
            self.street = self.partner_id.street
        if self.partner_id.city:
            self.city = self.partner_id.city
        if self.partner_id.image_1920 and not self.image_1920:
            self.image_1920 = self.partner_id.image_1920
        if self.partner_id.category_id:
            self.category_ids = self.partner_id.category_id
            inferred = self._infer_role_from_tags(self.partner_id.category_id, self._get_role_tags_map())
            if inferred:
                self.role_type = inferred

    @api.onchange('nit_number')
    def _onchange_nit_number(self):
        """Arma automáticamente el campo Cédula / NIT como NIT-DV al escribir un NIT."""
        digits = ''.join(ch for ch in (self.nit_number or '') if ch.isdigit())
        if digits and self.nit_dv is not False:
            self.vat = f'{digits}-{self.nit_dv}'

    @api.onchange('role_type')
    def _onchange_role_type(self):
        """Actualiza en pantalla las etiquetas de rol (conservando etiquetas extra) y limpia licencia si aplica."""
        if self.role_type == 'adulto_acompanante':
            self.license_number = 'No Aplica'
            self.license_category = False
            self.license_issue_date = False
            self.license_expiration_date = False

        if self.role_type:
            tag_map = self._get_role_tags_map()
            all_managed_tags = self._get_all_managed_tags(tag_map)
            target_tags = self._get_target_tags_for_role(self.role_type, tag_map)
            custom_tags = self.category_ids - all_managed_tags
            self.category_ids = custom_tags | target_tags

    @api.onchange('category_ids')
    def _onchange_category_ids(self):
        """Si el usuario cambia etiquetas de rol en pantalla, actualiza Tipo de Tercero al instante."""
        if not self.category_ids:
            return
        inferred_role = self._infer_role_from_tags(self.category_ids, self._get_role_tags_map())
        if inferred_role and inferred_role != self.role_type:
            self.role_type = inferred_role

    # -------------------------------------------------------------------------
    # VALIDACIONES DE UNICIDAD
    # -------------------------------------------------------------------------
    @api.constrains('partner_id')
    def _check_unique_partner(self):
        """Evita crear dos fichas operativas para el mismo contacto en Contactos."""
        for rec in self:
            if not rec.partner_id:
                continue
            dup = self.with_context(active_test=False).search([
                ('partner_id', '=', rec.partner_id.id),
                ('id', '!=', rec.id),
            ], limit=1)
            if dup:
                raise ValidationError(
                    _('El contacto "%s" ya tiene una Ficha Operativa creada en Gestión Contactos.')
                    % rec.partner_id.display_name
                )

    @api.constrains('vat', 'partner_id')
    def _check_unique_vat(self):
        """Impide duplicar la Cédula / NIT frente a otros contactos existentes."""
        Partner = self.env['res.partner']
        for rec in self:
            vat_clean = (rec.vat or '').strip()
            if not vat_clean:
                continue
            domain = [('vat', '=', vat_clean)]
            if rec.partner_id:
                domain.append(('id', '!=', rec.partner_id.id))
            duplicate_partner = Partner.search(domain, limit=1)
            if duplicate_partner:
                raise ValidationError(
                    _('La Cédula / NIT "%(vat)s" ya existe en Contactos para "%(partner)s". '
                      'Si es la misma persona, selecciónala en el campo "Contacto Vinculado".')
                    % {'vat': vat_clean, 'partner': duplicate_partner.display_name}
                )

    # -------------------------------------------------------------------------
    # GESTIÓN DE ETIQUETAS Y SINCRONIZACIÓN BIDIRECCIONAL CON res.partner
    # -------------------------------------------------------------------------
    def _get_role_tags_map(self):
        """Devuelve un diccionario con las cuatro etiquetas de rol gestionadas por el módulo."""
        Tag = self.env['res.partner.category'].sudo()
        xml_map = {
            'conductor': ('gestion_contactos.partner_tag_conductor', 'Conductor'),
            'propietario': ('gestion_contactos.partner_tag_propietario', 'Propietario'),
            'adulto_acompanante': ('gestion_contactos.partner_tag_adulto_acompanante', 'Adulto Acompañante'),
            'administrativo': ('gestion_contactos.partner_tag_administrativo', 'Administrativo'),
        }
        result = {}
        for key, (xmlid, fallback_name) in xml_map.items():
            tag = self.env.ref(xmlid, raise_if_not_found=False)
            if not tag:
                tag = Tag.search([('name', '=ilike', fallback_name)], limit=1)
            if not tag:
                tag = Tag.create({'name': fallback_name})
            result[key] = tag
        return result

    def _get_all_managed_tags(self, tag_map):
        """Agrupa las cuatro etiquetas de rol en un solo recordset para no tocar etiquetas extra."""
        managed = self.env['res.partner.category']
        for tag in tag_map.values():
            managed |= tag
        return managed

    def _get_target_tags_for_role(self, role_type, tag_map):
        """Determina qué etiquetas de rol corresponden a cada Tipo de Tercero."""
        if role_type == 'conductor':
            return tag_map['conductor']
        if role_type == 'propietario':
            return tag_map['propietario']
        if role_type == 'propietario_conductor':
            return tag_map['propietario'] | tag_map['conductor']
        if role_type == 'adulto_acompanante':
            return tag_map['adulto_acompanante']
        if role_type == 'administrativo':
            return tag_map['administrativo']
        return self.env['res.partner.category']

    def _infer_role_from_tags(self, tags, tag_map):
        """Deduce el Tipo de Tercero a partir de las etiquetas de rol activas."""
        has_conductor = tag_map['conductor'] in tags
        has_propietario = tag_map['propietario'] in tags
        has_acompanante = tag_map['adulto_acompanante'] in tags
        has_admin = tag_map['administrativo'] in tags

        if has_conductor and has_propietario:
            return 'propietario_conductor'
        if has_conductor:
            return 'conductor'
        if has_propietario:
            return 'propietario'
        if has_acompanante:
            return 'adulto_acompanante'
        if has_admin:
            return 'administrativo'
        return False

    def _sync_role_from_partner_tags(self):
        """Actualiza Tipo de Tercero cuando las etiquetas fueron editadas en Contactos (res.partner)."""
        tag_map = self._get_role_tags_map()
        for rec in self:
            if not rec.partner_id:
                continue
            inferred_role = rec._infer_role_from_tags(rec.partner_id.category_id, tag_map)
            if inferred_role and inferred_role != rec.role_type:
                rec.with_context(skip_gestion_contacto_sync=True).write({
                    'role_type': inferred_role,
                })

    def _sync_partner_record(self, sync_tags=True):
        """Sincroniza datos básicos y (cuando corresponde) las etiquetas de rol hacia res.partner."""
        tag_map = self._get_role_tags_map() if sync_tags else {}
        all_managed_tags = self._get_all_managed_tags(tag_map) if sync_tags else self.env['res.partner.category']

        for rec in self:
            if not rec.partner_id:
                continue
            partner_vals = {
                'name': rec.name,
                'vat': rec.vat or False,
                'phone': rec.phone or False,
                'email': rec.email or False,
                'street': rec.street or False,
                'city': rec.city or False,
            }
            if rec.image_1920:
                partner_vals['image_1920'] = rec.image_1920

            if sync_tags:
                target_tags = rec._get_target_tags_for_role(rec.role_type, tag_map)
                tags_to_remove = all_managed_tags - target_tags
                category_commands = [Command.link(t.id) for t in target_tags]
                category_commands += [Command.unlink(t.id) for t in tags_to_remove]
                partner_vals['category_id'] = category_commands

            rec.partner_id.with_context(skip_gestion_contacto_sync=True).write(partner_vals)

    def _sync_license_line(self):
        """Sincroniza los datos de la Licencia en cabecera con su fila LIC del cuadro de vigencias."""
        for rec in self:
            if rec.role_type == 'adulto_acompanante':
                continue
            lic_line = rec.documento_ids.filtered(lambda d: d.doc_type_id.code == 'LIC')[:1]
            if not lic_line:
                continue
            if rec.license_expiration_date or rec.license_issue_date or rec.license_number:
                vals = {}
                if rec.license_issue_date:
                    vals['start_date'] = rec.license_issue_date
                if rec.license_expiration_date:
                    vals['expiration_date'] = rec.license_expiration_date
                if rec.license_number and rec.license_number != 'No Aplica':
                    vals['score'] = rec.license_number
                if vals:
                    lic_line.with_context(skip_license_sync=True).write(vals)

    # -------------------------------------------------------------------------
    # CREATE Y WRITE CON CREACIÓN AUTOMÁTICA EN CONTACTOS
    # -------------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        """Crea el contacto en res.partner si no existe, sincroniza etiquetas y carga documentos iniciales."""
        Partner = self.env['res.partner']
        for vals in vals_list:
            if vals.get('role_type') == 'adulto_acompanante' and not vals.get('license_number'):
                vals['license_number'] = 'No Aplica'

            if not vals.get('partner_id'):
                clean_name = (vals.get('name') or '').strip()
                if clean_name:
                    existing_name = Partner.search([('name', '=ilike', clean_name)], limit=1)
                    if existing_name:
                        raise ValidationError(
                            _('Ya existe un contacto en Contactos llamado "%s". '
                              'Por favor selecciónalo en el campo "Contacto Vinculado" para no duplicarlo.')
                            % existing_name.name
                        )
                partner = Partner.create({
                    'name': clean_name or _('Sin Nombre'),
                    'vat': vals.get('vat') or False,
                    'phone': vals.get('phone') or False,
                    'email': vals.get('email') or False,
                    'street': vals.get('street') or False,
                    'city': vals.get('city') or False,
                    'image_1920': vals.get('image_1920') or False,
                    'is_company': False,
                })
                vals['partner_id'] = partner.id
            elif not vals.get('name'):
                partner = Partner.browse(vals['partner_id'])
                vals['name'] = partner.name

        records = super().create(vals_list)
        records._sync_partner_record(sync_tags=True)

        for rec in records:
            if not rec.documento_ids:
                rec.action_load_default_documents()
            rec._sync_license_line()
        return records

    def write(self, vals):
        """Sincroniza datos básicos, etiquetas bidireccionales, Tipo de Tercero y fecha de licencia."""
        ctx_self = self.with_context(skip_role_from_tags=True) if 'role_type' in vals else self
        res = super(GestionContacto, ctx_self).write(vals)

        sync_fields = {'name', 'role_type', 'vat', 'phone', 'email', 'street', 'city', 'image_1920', 'partner_id'}
        if sync_fields.intersection(vals.keys()) and not self.env.context.get('skip_gestion_contacto_sync'):
            sync_tags = bool({'role_type', 'partner_id'}.intersection(vals.keys()))
            self._sync_partner_record(sync_tags=sync_tags)

        license_fields = {'license_number', 'license_issue_date', 'license_expiration_date', 'role_type'}
        if license_fields.intersection(vals.keys()) and not self.env.context.get('skip_license_sync'):
            self._sync_license_line()
        return res

    # -------------------------------------------------------------------------
    # BOTONES DE ACCIÓN Y CARGA DE PLANTILLAS
    # -------------------------------------------------------------------------
    def action_activate(self):
        """Activa el contacto operativo."""
        self.write({'state': 'activo'})

    def action_deactivate(self):
        """Marca el contacto operativo como Inactivo."""
        self.write({'state': 'inactivo'})

    def action_load_default_documents(self):
        """Agrega al cuadro de vigencias los documentos/cursos del catálogo que aún falten según el perfil."""
        DocType = self.env['gestion.contacto.documento.tipo']
        for rec in self:
            if rec.role_type in ('conductor', 'propietario_conductor'):
                domain = [('applies_conductor', '=', True)]
            elif rec.role_type == 'adulto_acompanante':
                domain = [('applies_acompanante', '=', True)]
            elif rec.role_type == 'propietario':
                domain = [('applies_propietario', '=', True)]
            else:
                domain = [('applies_administrativo', '=', True)]

            types = DocType.search(domain)
            existing_type_ids = set(rec.documento_ids.mapped('doc_type_id').ids)
            commands = [
                Command.create({'doc_type_id': dtype.id})
                for dtype in types
                if dtype.id not in existing_type_ids
            ]
            if commands:
                rec.write({'documento_ids': commands})

    def action_open_partner(self):
        """Abre directamente la ficha limpia del contacto en la app Contactos."""
        self.ensure_one()
        if not self.partner_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Contacto'),
            'res_model': 'res.partner',
            'res_id': self.partner_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_open_expediente(self):
        """Abre directamente el Expediente Vehicular asociado en Gestión Vehículos."""
        self.ensure_one()
        if not self.expediente_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Expediente Vehicular'),
            'res_model': 'gestion.vehiculo',
            'res_id': self.expediente_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_open_historial_vehiculos(self):
        """Abre el historial completo de placas (Conductor 1, Conductor 2 y Adulto Acompañante) de este contacto."""
        self.ensure_one()
        if not self.partner_id:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Historial de Placas — %s') % self.name,
            'res_model': 'gestion.vehiculo.conductor.historial',
            'view_mode': 'list',
            'domain': [('driver_id', '=', self.partner_id.id)],
            'context': {'default_driver_id': self.partner_id.id},
            'target': 'current',
        }


class ResPartnerGestionContactoSync(models.Model):
    """Escucha cambios de etiquetas en Contactos (res.partner) para mantener alineado Tipo de Tercero."""
    _inherit = 'res.partner'

    def write(self, vals):
        res = super().write(vals)
        if 'category_id' in vals and not self.env.context.get('skip_gestion_contacto_sync'):
            contactos = self.env['gestion.contacto'].sudo().with_context(active_test=False).search([
                ('partner_id', 'in', self.ids),
            ])
            if contactos:
                contactos._sync_role_from_partner_tags()
        return res


class GestionContactoDocumento(models.Model):
    """Línea de control de vigencias para exámenes médicos, cursos y certificados."""
    _name = 'gestion.contacto.documento'
    _description = 'Documento / Curso con Vigencia de Contacto'
    _order = 'doc_type_id asc, id asc'

    contacto_id = fields.Many2one(
        comodel_name='gestion.contacto',
        string='Contacto Operativo',
        required=True,
        ondelete='cascade',
    )
    doc_type_id = fields.Many2one(
        comodel_name='gestion.contacto.documento.tipo',
        string='Documento / Curso',
        required=True,
        ondelete='restrict',
    )
    doc_code = fields.Char(
        string='Código',
        related='doc_type_id.code',
        store=True,
        readonly=True,
    )
    start_date = fields.Date(string='Fecha Inicial')
    expiration_date = fields.Date(string='Fecha Final / Vencimiento')
    score = fields.Char(string='Calificación / N° Cert.')
    days_to_expire = fields.Integer(
        string='Días Restantes',
        compute='_compute_status',
        store=True,
    )
    status = fields.Selection(
        selection=[
            ('vigente', 'Vigente'),
            ('por_vencer', 'Por Vencer'),
            ('vencido', 'Vencido'),
            ('sin_fecha', 'Sin Fecha'),
        ],
        string='Estado Vigencia',
        compute='_compute_status',
        store=True,
    )
    attachment = fields.Binary(string='Soporte', attachment=True)
    attachment_filename = fields.Char(string='Nombre Archivo')
    notes = fields.Char(string='Observaciones')
    active = fields.Boolean(string='Activo', default=True)

    @api.depends('start_date', 'expiration_date', 'doc_type_id.alert_days')
    def _compute_status(self):
        """Calcula automáticamente días restantes y estado (Vigente, Por Vencer <= 20 días, Vencido)."""
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.expiration_date:
                rec.days_to_expire = 0
                rec.status = 'sin_fecha'
                continue
            delta = (rec.expiration_date - today).days
            alert_days = rec.doc_type_id.alert_days or 20
            rec.days_to_expire = delta
            if delta < 0:
                rec.status = 'vencido'
            elif delta <= alert_days:
                rec.status = 'por_vencer'
            else:
                rec.status = 'vigente'

    @api.constrains('start_date', 'expiration_date')
    def _check_dates(self):
        """Evita fechas finales anteriores a la fecha inicial en los documentos."""
        for rec in self:
            if rec.start_date and rec.expiration_date and rec.expiration_date < rec.start_date:
                raise ValidationError(
                    _('En "%s", la Fecha Final no puede ser anterior a la Fecha Inicial.')
                    % rec.doc_type_id.name
                )

    @api.model
    def _cron_recompute_status(self):
        """Ejecutado diariamente por ir.cron para actualizar vigencias y resúmenes."""
        docs = self.search([('active', '=', True)])
        docs._compute_status()
        docs.mapped('contacto_id')._compute_docs_summary()


class GestionContactoBeneficiario(models.Model):
    """Beneficiarios del contacto unificados (Padres, Hijos y Pareja en una sola tabla)."""
    _name = 'gestion.contacto.beneficiario'
    _description = 'Beneficiario de Contacto Operativo'
    _order = 'group_type asc, sequence asc, id asc'

    sequence = fields.Integer(string='Orden', default=10)
    contacto_id = fields.Many2one(
        comodel_name='gestion.contacto',
        string='Contacto Operativo',
        required=True,
        ondelete='cascade',
    )
    group_type = fields.Selection(
        selection=[
            ('padres', 'Padres'),
            ('hijos', 'Hijos'),
            ('pareja', 'Pareja / Cónyuge'),
        ],
        string='Grupo Familiar',
        required=True,
        default='hijos',
    )
    name = fields.Char(string='Nombre Completo', required=True)
    identification_number = fields.Char(string='N° Identificación')
    birth_date = fields.Date(string='Fecha de Nacimiento')
    age = fields.Integer(
        string='Edad',
        compute='_compute_age',
        readonly=True,
    )
    relationship = fields.Char(string='Parentesco / Estado Civil')
    required_docs_status = fields.Selection(
        selection=[
            ('pendiente', 'Documentos Pendientes'),
            ('completo', 'Documentos Completos'),
        ],
        string='Soportes',
        default='pendiente',
    )
    notes = fields.Char(string='Observaciones')

    @api.depends('birth_date')
    def _compute_age(self):
        """Calcula en vivo los años cumplidos a la fecha actual a partir de la fecha de nacimiento."""
        today = fields.Date.context_today(self)
        for rec in self:
            if not rec.birth_date:
                rec.age = 0
                continue
            years = today.year - rec.birth_date.year
            has_not_had_birthday = (today.month, today.day) < (rec.birth_date.month, rec.birth_date.day)
            rec.age = max(0, years - int(has_not_had_birthday))

    @api.constrains('birth_date')
    def _check_birth_date(self):
        """Impide registrar una fecha de nacimiento posterior al día de hoy."""
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.birth_date and rec.birth_date > today:
                raise ValidationError(
                    _('La Fecha de Nacimiento del beneficiario "%s" no puede ser posterior a hoy.')
                    % rec.name
                )
