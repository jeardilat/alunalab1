# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class GestionVehiculo(models.Model):
    """Expediente central del vehículo: datos operativos, técnicos y control documental."""
    _name = 'gestion.vehiculo'
    _description = 'Expediente Vehicular'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'license_plate asc, id desc'

    # -------------------------------------------------------------------------
    # IDENTIFICACIÓN Y ENLACE CON FLOTA (1 A 1)
    # -------------------------------------------------------------------------
    name = fields.Char(
        string='Expediente',
        compute='_compute_name',
        store=True,
    )
    active = fields.Boolean(string='Activo', default=True)
    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo (Flota)',
        required=True,
        ondelete='cascade',
        tracking=True,
    )
    license_plate = fields.Char(
        string='Placa',
        related='vehicle_id.license_plate',
        store=True,
        readonly=True,
    )
    model_id = fields.Many2one(
        comodel_name='fleet.vehicle.model',
        string='Marca / Modelo',
        related='vehicle_id.model_id',
        store=True,
        readonly=True,
    )
    image_1920 = fields.Binary(
        string='Foto',
        related='vehicle_id.image_1920',
        readonly=False,
    )
    is_active_vehicle = fields.Boolean(
        string='Estado Vehículo (Operativo)',
        default=True,
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('solicitud', 'Nueva Solicitud'),
            ('activo', 'Activo'),
            ('inactivo', 'Inactivo'),
        ],
        string='Estado',
        compute='_compute_state',
        store=True,
        readonly=True,
        tracking=True,
    )

    # -------------------------------------------------------------------------
    # OPERACIÓN, CONDUCTORES Y LICENCIAS DE CONDUCCIÓN
    # -------------------------------------------------------------------------
    contrato_id = fields.Many2one(
        comodel_name='gestion.contrato',
        string='Contrato',
        tracking=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor',
        related='contrato_id.supervisor_id',
        store=True,
        readonly=True,
        tracking=True,
    )
    driver_1_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor 1 (Flota)',
        related='vehicle_id.driver_id',
        store=True,
        readonly=True,
    )
    driver_1_license_number = fields.Char(
        string='N° Licencia Conductor 1',
        tracking=True,
    )
    driver_1_license_category = fields.Char(
        string='Categoría Licencia C1',
        help='Ejemplo: C1, C2, C3',
    )
    driver_1_license_expiration = fields.Date(
        string='Vigencia Licencia Conductor 1',
        tracking=True,
    )
    driver_2_id = fields.Many2one(
        comodel_name='res.partner',
        string='Conductor 2 (Flota)',
        related='vehicle_id.future_driver_id',
        store=True,
        readonly=True,
    )
    driver_2_license_number = fields.Char(
        string='N° Licencia Conductor 2',
        tracking=True,
    )
    driver_2_license_category = fields.Char(
        string='Categoría Licencia C2',
        help='Ejemplo: C1, C2, C3',
    )
    driver_2_license_expiration = fields.Date(
        string='Vigencia Licencia Conductor 2',
        tracking=True,
    )

    # -------------------------------------------------------------------------
    # PROPIETARIO (SINCRONIZADO EN DOBLE VÍA CON FLOTA) Y DATOS BANCARIOS
    # -------------------------------------------------------------------------
    owner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Nombre Propietario',
        related='vehicle_id.owner_id',
        store=True,
        readonly=False,
        tracking=True,
    )
    owner_vat = fields.Char(
        string='Número Identificación',
        related='owner_id.vat',
        readonly=True,
    )
    owner_phone = fields.Char(
        string='Teléfono / Celular',
        related='owner_id.phone',
        readonly=True,
    )
    owner_email = fields.Char(
        string='Correo Electrónico',
        related='owner_id.email',
        readonly=True,
    )

    bank_id = fields.Many2one(
        comodel_name='gestion.vehiculo.banco',
        string='Banco',
        tracking=True,
    )
    bank_account_type = fields.Selection(
        selection=[
            ('ahorros', 'Ahorros'),
            ('corriente', 'Corriente'),
        ],
        string='Tipo de Cuenta',
        tracking=True,
    )
    bank_account_number = fields.Char(string='Número de Cuenta', tracking=True)
    bank_account_holder = fields.Char(string='Titular de la Cuenta', tracking=True)
    bank_account_holder_id = fields.Char(string='CC / NIT Titular', tracking=True)

    # -------------------------------------------------------------------------
    # FICHA TÉCNICA (CATÁLOGOS MANY2ONE Y SINCRONIZACIÓN BIDIRECCIONAL CON FLOTA)
    # -------------------------------------------------------------------------
    body_type_id = fields.Many2one(
        comodel_name='gestion.vehiculo.carroceria',
        string='Carrocería',
        tracking=True,
    )
    vehicle_class_id = fields.Many2one(
        comodel_name='gestion.vehiculo.clase',
        string='Clase de Vehículo',
        tracking=True,
    )
    cabin_type_id = fields.Many2one(
        comodel_name='gestion.vehiculo.cabina',
        string='Tipo de Cabina',
        tracking=True,
    )
    cover_type_id = fields.Many2one(
        comodel_name='gestion.vehiculo.carpa',
        string='Tipo de Carpa',
        tracking=True,
    )
    traction_type_id = fields.Many2one(
        comodel_name='gestion.vehiculo.traccion',
        string='Tracción del Vehículo',
        tracking=True,
    )
    has_ladder_rack = fields.Boolean(string='Porta Escalera / Parrilla')
    passenger_capacity = fields.Integer(string='Capacidad Pasajeros')
    load_capacity = fields.Char(string='Capacidad Carga')

    # Campos sincronizados en doble vía con fleet.vehicle
    fuel_type = fields.Selection(
        string='Tipo Combustible',
        related='vehicle_id.fuel_type',
        store=True,
        readonly=False,
        tracking=True,
    )
    engine_displacement = fields.Char(
        string='Cilindraje',
        related='vehicle_id.engine_displacement',
        store=True,
        readonly=False,
        tracking=True,
    )
    engine_number = fields.Char(
        string='Número Motor',
        related='vehicle_id.engine_number',
        store=True,
        readonly=False,
        tracking=True,
    )
    chassis_number = fields.Char(
        string='Número Chasis',
        related='vehicle_id.vin_sn',
        store=True,
        readonly=False,
        tracking=True,
    )

    # -------------------------------------------------------------------------
    # TRÁNSITO, AFILIACIÓN Y CONVENIO
    # -------------------------------------------------------------------------
    transit_license = fields.Char(string='Licencia de Tránsito No.', tracking=True)
    transit_office = fields.Char(string='Secretaría de Tránsito')
    registration_date = fields.Date(string='Fecha Matrícula')
    affiliate_internal_number = fields.Char(string='Número Interno Afiliado', tracking=True)
    affiliate_status = fields.Selection(
        selection=[
            ('propio', 'Propio'),
            ('afiliado', 'Afiliado'),
            ('tercero', 'Tercero'),
            ('alquiler', 'Alquiler'),
        ],
        string='Estatus de Afiliado',
        tracking=True,
    )

    has_agreement = fields.Boolean(string='Aplica Convenio', default=False, tracking=True)
    agreement_partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Empresa Convenio',
        tracking=True,
    )
    agreement_start_date = fields.Date(string='Fecha Inicio Convenio')
    agreement_end_date = fields.Date(string='Fecha Vencimiento Convenio')
    agreement_notes = fields.Text(string='Observaciones Convenio')

    notes = fields.Text(string='Observaciones Generales')

    # -------------------------------------------------------------------------
    # TABLA HIJA DE DOCUMENTOS Y VENCIMIENTOS (ONE2MANY)
    # -------------------------------------------------------------------------
    documento_ids = fields.One2many(
        comodel_name='gestion.vehiculo.documento',
        inverse_name='expediente_id',
        string='Documentos y Vencimientos',
    )

    # -------------------------------------------------------------------------
    # INDICADORES VISUALES (KPI) Y RESUMEN PARA FUEC
    # -------------------------------------------------------------------------
    doc_total_count = fields.Integer(
        string='Total Documentos',
        compute='_compute_doc_kpis',
        store=True,
    )
    doc_valid_count = fields.Integer(
        string='Vigentes',
        compute='_compute_doc_kpis',
        store=True,
    )
    doc_warning_count = fields.Integer(
        string='Por Vencer',
        compute='_compute_doc_kpis',
        store=True,
    )
    doc_expired_count = fields.Integer(
        string='Vencidos',
        compute='_compute_doc_kpis',
        store=True,
    )
    nearest_expiration_date = fields.Date(
        string='Próximo Vencimiento',
        compute='_compute_doc_kpis',
        store=True,
    )
    nearest_expiration_label = fields.Char(
        string='Documento Próximo a Vencer',
        compute='_compute_doc_kpis',
        store=True,
    )

    # -------------------------------------------------------------------------
    # RESTRICCIONES Y CÁLCULOS
    # -------------------------------------------------------------------------
    @api.depends('is_active_vehicle')
    def _compute_state(self):
        """Calcula el estado automáticamente: Nueva Solicitud antes de guardar, y Activo/Inactivo al crear o cambiar el interruptor."""
        for rec in self:
            if not rec._origin.id and not isinstance(rec.id, int):
                rec.state = 'solicitud'
            elif rec.is_active_vehicle:
                rec.state = 'activo'
            else:
                rec.state = 'inactivo'

    @api.constrains('vehicle_id')
    def _check_unique_vehicle(self):
        """Garantiza una relación estricta 1 a 1 con cada vehículo de Flota."""
        for rec in self:
            if not rec.vehicle_id:
                continue
            duplicate = self.search([
                ('vehicle_id', '=', rec.vehicle_id.id),
                ('id', '!=', rec.id),
            ], limit=1)
            if duplicate:
                raise ValidationError(
                    _('Ya existe un Expediente Vehicular para %s.') % rec.vehicle_id.display_name
                )

    @api.depends('vehicle_id', 'vehicle_id.license_plate', 'vehicle_id.name')
    def _compute_name(self):
        for rec in self:
            if rec.vehicle_id:
                rec.name = rec.vehicle_id.license_plate or rec.vehicle_id.name
            else:
                rec.name = _('Nuevo Expediente')

    @api.depends(
        'documento_ids',
        'documento_ids.status',
        'documento_ids.expiration_date',
        'documento_ids.doc_type_id',
        'documento_ids.active',
    )
    def _compute_doc_kpis(self):
        """Calcula los contadores de tarjetas KPI y el documento más próximo a vencer."""
        for rec in self:
            docs = rec.documento_ids.filtered(lambda d: d.active)
            rec.doc_total_count = len(docs)
            rec.doc_valid_count = len(docs.filtered(lambda d: d.status == 'vigente'))
            rec.doc_warning_count = len(docs.filtered(lambda d: d.status == 'por_vencer'))
            rec.doc_expired_count = len(docs.filtered(lambda d: d.status == 'vencido'))

            dated_docs = docs.filtered(lambda d: d.expiration_date).sorted(
                key=lambda d: d.expiration_date
            )
            if dated_docs:
                rec.nearest_expiration_date = dated_docs[0].expiration_date
                rec.nearest_expiration_label = dated_docs[0].doc_type_id.name
            else:
                rec.nearest_expiration_date = False
                rec.nearest_expiration_label = False

    # -------------------------------------------------------------------------
    # ACCIONES Y BOTONES
    # -------------------------------------------------------------------------
    def action_load_default_documents(self):
        """Carga automáticamente las filas de los documentos estándar que aún no existen."""
        default_types = self.env['gestion.vehiculo.doc.tipo'].search([('is_default', '=', True)])
        DocModel = self.env['gestion.vehiculo.documento']
        for rec in self:
            existing_type_ids = set(rec.documento_ids.mapped('doc_type_id').ids)
            to_create = []
            for doc_type in default_types:
                if doc_type.id not in existing_type_ids:
                    to_create.append({
                        'expediente_id': rec.id,
                        'doc_type_id': doc_type.id,
                    })
            if to_create:
                DocModel.create(to_create)

    def action_recompute_expirations(self):
        """Fuerza el recálculo de vigencias contra la fecha de hoy y persiste cambios."""
        today = fields.Date.context_today(self)
        for rec in self:
            for doc in rec.documento_ids:
                days_remaining, new_status = doc._evaluate_expiration(today=today)
                if doc.days_remaining != days_remaining or doc.status != new_status:
                    doc.write({
                        'days_remaining': days_remaining,
                        'status': new_status,
                    })

    def action_open_fleet_vehicle(self):
        """Abre la ficha original del vehículo en el módulo estándar de Flota."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Vehículo en Flota'),
            'res_model': 'fleet.vehicle',
            'res_id': self.vehicle_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    # -------------------------------------------------------------------------
    # MÉTODO PUENTE LISTO PARA INTEGRAR CON EL MÓDULO FUEC
    # -------------------------------------------------------------------------
    def get_expiration_alerts(self, only_fuec_required=True):
        """Retorna una lista de alertas de documentos vencidos o próximos a vencer."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        alerts = []
        docs = self.documento_ids.filtered(lambda d: d.active)
        if only_fuec_required:
            docs = docs.filtered(lambda d: d.doc_type_id.required_for_fuec)

        for doc in docs:
            days_remaining, status = doc._evaluate_expiration(today=today)
            if status == 'vencido':
                alerts.append(
                    _('VENCIDO: %(doc)s venció el %(date)s.',
                      doc=doc.doc_type_id.name,
                      date=doc.expiration_date.strftime('%d/%m/%Y'))
                )
            elif status == 'por_vencer':
                alerts.append(
                    _('PRÓXIMO A VENCER: %(doc)s vence en %(days)s días (%(date)s).',
                      doc=doc.doc_type_id.name,
                      days=days_remaining,
                      date=doc.expiration_date.strftime('%d/%m/%Y'))
                )
        return alerts


class GestionVehiculoDocumento(models.Model):
    """Línea individual de documento o póliza con fechas, semáforo automático y soporte PDF."""
    _name = 'gestion.vehiculo.documento'
    _description = 'Documento y Vencimiento de Vehículo'
    _order = 'expiration_date asc, id desc'

    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Expediente',
        required=True,
        ondelete='cascade',
    )
    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo',
        related='expediente_id.vehicle_id',
        store=True,
        readonly=True,
    )
    license_plate = fields.Char(
        string='Placa',
        related='expediente_id.license_plate',
        store=True,
        readonly=True,
    )
    active = fields.Boolean(string='Activo', default=True)
    doc_type_id = fields.Many2one(
        comodel_name='gestion.vehiculo.doc.tipo',
        string='Documento',
        required=True,
    )
    document_number = fields.Char(string='N° Póliza / Certificado')
    entity_id = fields.Many2one(
        comodel_name='gestion.vehiculo.entidad',
        string='Aseguradora / CDA',
    )
    start_date = fields.Date(string='Fecha Inicial')
    expiration_date = fields.Date(string='Fecha Vencimiento')
    days_remaining = fields.Integer(
        string='Días Restantes',
        compute='_compute_expiration_status',
        store=True,
    )
    status = fields.Selection(
        selection=[
            ('sin_fecha', 'Sin Fecha'),
            ('pendiente', 'Por Iniciar'),
            ('vigente', 'Vigente'),
            ('por_vencer', 'Por Vencer'),
            ('vencido', 'Vencido'),
        ],
        string='Vigencia',
        compute='_compute_expiration_status',
        store=True,
    )
    attachment_file = fields.Binary(string='Soporte (PDF/Img)', attachment=True)
    attachment_name = fields.Char(string='Nombre Archivo')
    notes = fields.Char(string='Observaciones')

    @api.constrains('start_date', 'expiration_date')
    def _check_date_order(self):
        """Impide guardar una fecha de vencimiento anterior a la fecha inicial."""
        for rec in self:
            if rec.start_date and rec.expiration_date and rec.expiration_date < rec.start_date:
                raise ValidationError(
                    _('En "%s", la Fecha de Vencimiento no puede ser anterior a la Fecha Inicial.')
                    % (rec.doc_type_id.name or _('Documento'))
                )

    def _evaluate_expiration(self, today=None):
        """Calcula (dias_restantes, estado) siguiendo las reglas de vigencia de 20 días."""
        self.ensure_one()
        today = today or fields.Date.context_today(self)
        if not self.expiration_date:
            return 0, 'sin_fecha'

        delta_days = (self.expiration_date - today).days
        alert_days = self.doc_type_id.alert_days if self.doc_type_id and self.doc_type_id.alert_days else 20

        if delta_days < 0:
            return delta_days, 'vencido'
        if 0 <= delta_days <= alert_days:
            return delta_days, 'por_vencer'
        if self.start_date and self.start_date > today:
            return delta_days, 'pendiente'
        return delta_days, 'vigente'

    @api.depends('start_date', 'expiration_date', 'doc_type_id.alert_days')
    def _compute_expiration_status(self):
        """Recalcula automáticamente días restantes y estado al guardar o modificar fechas."""
        today = fields.Date.context_today(self)
        for rec in self:
            days_remaining, status = rec._evaluate_expiration(today=today)
            rec.days_remaining = days_remaining
            rec.status = status

    @api.model
    def _cron_update_expiration_status(self):
        """Acción planificada diaria: actualiza días restantes, vigencias y KPIs de toda la flota."""
        today = fields.Date.context_today(self)
        docs = self.search([
            ('active', '=', True),
            ('expiration_date', '!=', False),
        ])
        for doc in docs:
            days_remaining, new_status = doc._evaluate_expiration(today=today)
            if doc.days_remaining != days_remaining or doc.status != new_status:
                doc.write({
                    'days_remaining': days_remaining,
                    'status': new_status,
                })
