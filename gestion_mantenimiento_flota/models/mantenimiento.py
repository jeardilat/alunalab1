# -*- coding: utf-8 -*-
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

COLOMBIA_TZ = ZoneInfo('America/Bogota')

MAINTENANCE_TYPE_SELECTION = [
    ('preventivo', 'Mantenimiento Preventivo (Bimestral)'),
    ('correctivo', 'Mantenimiento Correctivo'),
    ('rtm', 'Revisión Técnico-Mecánica (CDA)'),
]

SYSTEM_CATEGORY_SELECTION = [
    ('frenos', 'Sistema de Frenos'),
    ('direccion', 'Dirección y Alineación'),
    ('suspension', 'Suspensión y Amortiguación'),
    ('motor', 'Motor y Lubricación'),
    ('transmision', 'Transmisión / Caja / Embrague'),
    ('electrico', 'Sistema Eléctrico y Batería'),
    ('llantas', 'Llantas y Rines'),
    ('carroceria', 'Carrocería, Luces y Seguridad'),
    ('emisiones_rtm', 'Inspección RTM y Emisiones (CDA)'),
    ('otro', 'Otro Sistema'),
]

ACTION_TYPE_SELECTION = [
    ('reparacion', 'Reparación'),
    ('sustitucion', 'Sustitución / Cambio de Repuesto'),
    ('calibracion', 'Calibración / Ajuste Técnico'),
    ('cambio_fluidos', 'Cambio de Aceite / Fluidos / Filtros'),
    ('certificacion_rtm', 'Certificación RTM (CDA)'),
    ('solo_revision', 'Solo Revisión / Diagnóstico (No cuenta como Preventivo)'),
]

# Acciones técnicas reales aceptadas por la Res. 378 de 2013 como mantenimiento preventivo
REAL_INTERVENTION_ACTIONS = (
    'reparacion',
    'sustitucion',
    'calibracion',
    'cambio_fluidos',
)


class GestionVehiculoMantenimiento(models.Model):
    """Registro reglamentario de Mantenimiento Preventivo, Correctivo, Falla en Vía y RTM (Res. 315 y 378 de 2013)."""
    _name = 'gestion.vehiculo.mantenimiento'
    _description = 'Orden y Ficha de Mantenimiento Vehicular'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'intervention_date desc, id desc'

    name = fields.Char(
        string='N° Orden / Ficha',
        required=True,
        copy=False,
        default='Nuevo',
        tracking=True,
    )
    expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Vehículo / Placa',
        required=True,
        ondelete='restrict',
        tracking=True,
    )
    vehicle_id = fields.Many2one(
        comodel_name='fleet.vehicle',
        string='Vehículo (Flota)',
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
    owner_partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Propietario del Vehículo',
        compute='_compute_owner_partner',
        store=True,
        readonly=False,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='company_id.currency_id',
        readonly=True,
    )

    maintenance_type = fields.Selection(
        selection=MAINTENANCE_TYPE_SELECTION,
        string='Tipo de Intervención',
        required=True,
        default='preventivo',
        tracking=True,
    )
    contracted_by = fields.Selection(
        selection=[
            ('empresa', 'Contratado Directamente por la Empresa'),
            ('propietario', 'Contratado por el Propietario (Requiere Aprobación Empresa)'),
        ],
        string='Contratación del Servicio',
        required=True,
        default='empresa',
        tracking=True,
    )

    state = fields.Selection(
        selection=[
            ('programado', 'Programado'),
            ('en_taller', 'En Taller / En Ejecución'),
            ('por_aprobar', 'Pendiente Aprobación Empresa'),
            ('aprobado', 'Aprobado y Validado'),
            ('cancelado', 'Cancelado'),
        ],
        string='Estado',
        required=True,
        default='programado',
        tracking=True,
    )

    # Fechas, periodicidad y kilometraje
    intervention_date = fields.Date(
        string='Fecha de Intervención',
        required=True,
        default=lambda self: datetime.now(COLOMBIA_TZ).date(),
        tracking=True,
    )
    interval_months = fields.Integer(
        string='Vigencia Preventiva (Meses)',
        default=lambda self: self.env['gestion.mantenimiento.config'].get_active_config().preventive_interval_months,
        help='Heredado de Configuración (máximo legal: 2 meses).',
    )
    next_due_date = fields.Date(
        string='Próximo Preventivo (Fecha)',
        compute='_compute_next_due_schedule',
        store=True,
        readonly=False,
        tracking=True,
    )
    odometer = fields.Float(
        string='Kilometraje al Ingreso',
        digits=(12, 0),
        default=0.0,
        tracking=True,
    )
    next_due_km = fields.Float(
        string='Próximo Preventivo (Km)',
        compute='_compute_next_due_schedule',
        store=True,
        readonly=False,
        digits=(12, 0),
    )

    # Centro especializado / CDA y responsables técnicos (Art. 3 Res. 315/2013)
    centro_id = fields.Many2one(
        comodel_name='gestion.mantenimiento.centro',
        string='Centro Especializado / CDA',
        tracking=True,
    )
    external_workshop_name = fields.Char(
        string='Taller Externo (Si contrató Propietario)',
        help='Usar solo para correctivos contratados por el propietario fuera del catálogo de convenios.',
    )
    engineer_name = fields.Char(
        string='Ingeniero Mecánico Responsable',
        tracking=True,
        help='Obligatorio en Mantenimiento Preventivo según Art. 3 Res. 315 de 2013.',
    )
    engineer_license = fields.Char(
        string='Matrícula Profesional Ing. Mecánico',
        tracking=True,
    )
    technician_name = fields.Char(
        string='Técnico Mecánico Ejecutor',
        tracking=True,
        help='Obligatorio en Mantenimiento Correctivo según Art. 3 Res. 315 de 2013.',
    )

    # Campos específicos de RTM (Art. 1)
    rtm_certificate_number = fields.Char(string='N° Certificado RTM')
    rtm_result = fields.Selection(
        selection=[
            ('aprobado', 'Aprobada'),
            ('rechazado', 'Rechazada (Requiere Correctivo)'),
        ],
        string='Resultado RTM',
    )
    rtm_next_expiration = fields.Date(string='Nueva Fecha Vencimiento RTM')

    # Reparaciones en la Vía (Art. 5 Res. 315/2013)
    is_roadside_repair = fields.Boolean(
        string='¿Falla / Reparación en Vía Pública? (Art. 5)',
        default=False,
        tracking=True,
        help='Marca esta casilla si el vehículo sufrió una avería en ruta.',
    )
    is_puncture_only = fields.Boolean(
        string='¿Fue Únicamente Pinchazo?',
        default=False,
        tracking=True,
        help='Art. 5 Res. 315/2013: salvo pinchazo, el vehículo intervenido en vía NO puede continuar el servicio y debe asignarse vehículo de reemplazo.',
    )
    roadside_location = fields.Char(string='Lugar / Km de la Falla en Vía')
    replacement_expediente_id = fields.Many2one(
        comodel_name='gestion.vehiculo',
        string='Vehículo de Reemplazo Asignado',
        domain="[('state', '=', 'activo'), ('id', '!=', expediente_id)]",
        tracking=True,
    )

    # Origen desde Preoperacional (si aplica)
    preoperacional_id = fields.Many2one(
        comodel_name='gestion.preoperacional',
        string='Preoperacional Origen',
        readonly=True,
        tracking=True,
    )

    # Detalle de actividades realizadas
    linea_ids = fields.One2many(
        comodel_name='gestion.vehiculo.mantenimiento.linea',
        inverse_name='mantenimiento_id',
        string='Actividades e Intervenciones Realizadas',
    )
    activities_summary = fields.Text(
        string='Resumen de Labores (Ficha PDF)',
        compute='_compute_activities_summary',
    )

    # Transparencia financiera y cargo al propietario (Parágrafo Arts. 1 y 3)
    direct_service_cost = fields.Monetary(
        string='Costo Directo Taller / CDA',
        currency_field='currency_id',
        default=0.0,
        tracking=True,
        help='Valor facturado directamente por el taller o CDA (sin comisiones ni sobreprecios).',
    )
    admin_program_cost = fields.Monetary(
        string='Costo Administrativo Programa Seguridad',
        currency_field='currency_id',
        default=0.0,
        help='Único valor administrativo permitido por el Parágrafo de los Arts. 1 y 3 Res. 315/2013.',
    )
    owner_total_charge = fields.Monetary(
        string='Total con Cargo al Propietario',
        compute='_compute_owner_total_charge',
        store=True,
        currency_field='currency_id',
    )
    owner_charge_state = fields.Selection(
        selection=[
            ('no_aplica', 'Asumido por la Empresa'),
            ('pendiente', 'Pendiente de Notificar al Propietario'),
            ('notificado', 'Notificado al Propietario'),
            ('liquidado', 'Descontado / Liquidado'),
        ],
        string='Estado Cargo Propietario',
        default='pendiente',
        tracking=True,
    )
    invoice_reference = fields.Char(string='N° Factura / Soporte Taller o CDA')
    attachment_ids = fields.Many2many(
        comodel_name='ir.attachment',
        relation='gestion_mantenimiento_attachment_rel',
        column1='mantenimiento_id',
        column2='attachment_id',
        string='Soportes / Facturas / Fotos / Certificado',
    )

    # Aprobación empresarial auditable (Art. 2 y 3)
    approved_by_id = fields.Many2one(
        comodel_name='res.users',
        string='Aprobado por (Empresa)',
        readonly=True,
        tracking=True,
    )
    approved_date = fields.Datetime(
        string='Fecha/Hora Aprobación',
        readonly=True,
        tracking=True,
    )
    approval_notes = fields.Text(string='Observaciones de Validación / Aprobación')
    notes = fields.Text(string='Notas Adicionales')

    @api.depends('expediente_id')
    def _compute_owner_partner(self):
        for rec in self:
            exp = rec.expediente_id
            owner = False
            if exp:
                owner = getattr(exp, 'owner_id', False) or getattr(exp, 'propietario_id', False)
            rec.owner_partner_id = owner.id if owner else False

    @api.depends('maintenance_type', 'intervention_date', 'interval_months', 'odometer', 'company_id')
    def _compute_next_due_schedule(self):
        for rec in self:
            cfg = self.env['gestion.mantenimiento.config'].get_active_config(rec.company_id)
            if rec.maintenance_type == 'preventivo' and rec.intervention_date:
                months = rec.interval_months if (rec.interval_months and 1 <= rec.interval_months <= 2) else cfg.preventive_interval_months
                rec.next_due_date = rec.intervention_date + relativedelta(months=months)
                if cfg.enable_km_control and cfg.preventive_interval_km > 0 and rec.odometer > 0:
                    rec.next_due_km = rec.odometer + cfg.preventive_interval_km
                else:
                    rec.next_due_km = 0.0
            else:
                rec.next_due_date = False
                rec.next_due_km = 0.0

    @api.depends('direct_service_cost', 'admin_program_cost')
    def _compute_owner_total_charge(self):
        for rec in self:
            rec.owner_total_charge = (rec.direct_service_cost or 0.0) + (rec.admin_program_cost or 0.0)

    @api.depends('linea_ids.system_category', 'linea_ids.action_type', 'linea_ids.description', 'linea_ids.parts_used')
    def _compute_activities_summary(self):
        sys_dict = dict(SYSTEM_CATEGORY_SELECTION)
        act_dict = dict(ACTION_TYPE_SELECTION)
        for rec in self:
            lines = []
            for ln in rec.linea_ids:
                sys_lbl = sys_dict.get(ln.system_category, '')
                act_lbl = act_dict.get(ln.action_type, '')
                part_txt = f' [Repuestos: {ln.parts_used}]' if ln.parts_used else ''
                lines.append(f'• {sys_lbl} ({act_lbl}): {ln.description}{part_txt}')
            rec.activities_summary = '\n'.join(lines) if lines else _('Sin actividades registradas')

    @api.onchange('expediente_id')
    def _onchange_expediente_id(self):
        if self.expediente_id and self.expediente_id.vehicle_id and not self.odometer:
            self.odometer = self.expediente_id.vehicle_id.odometer or 0.0

    @api.onchange('centro_id')
    def _onchange_centro_id(self):
        if not self.centro_id:
            return
        c = self.centro_id
        if not self.engineer_name and c.default_engineer_name:
            self.engineer_name = c.default_engineer_name
        if not self.engineer_license and c.default_engineer_license:
            self.engineer_license = c.default_engineer_license
        if not self.technician_name and c.default_technician_name:
            self.technician_name = c.default_technician_name

    @api.onchange('maintenance_type')
    def _onchange_maintenance_type(self):
        if self.maintenance_type in ('preventivo', 'rtm'):
            self.contracted_by = 'empresa'
            self.is_roadside_repair = False
            self.is_puncture_only = False

    @api.constrains('maintenance_type', 'contracted_by', 'interval_months')
    def _check_legal_rules(self):
        for rec in self:
            if rec.maintenance_type in ('preventivo', 'rtm') and rec.contracted_by != 'empresa':
                raise ValidationError(
                    _('Por los Arts. 1 y 2 de la Resolución 315 de 2013, el Mantenimiento Preventivo y la RTM deben ser contratados directamente por la empresa transportadora.')
                )
            if rec.maintenance_type == 'preventivo' and rec.interval_months and (rec.interval_months < 1 or rec.interval_months > 2):
                raise ValidationError(
                    _('La periodicidad del mantenimiento preventivo no puede superar los 2 meses (Resolución 315 de 2013, Art. 3).')
                )

    @api.model_create_multi
    def create(self, vals_list):
        Seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == 'Nuevo':
                vals['name'] = Seq.next_by_code('gestion.vehiculo.mantenimiento') or 'MNT-0001'
            if vals.get('expediente_id') and not vals.get('odometer'):
                exp = self.env['gestion.vehiculo'].sudo().browse(vals['expediente_id'])
                if exp.exists() and exp.vehicle_id:
                    vals['odometer'] = exp.vehicle_id.odometer or 0.0
        records = super().create(vals_list)
        records.mapped('expediente_id')._compute_maintenance_summary()
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ('state', 'maintenance_type', 'intervention_date', 'next_due_date', 'odometer', 'next_due_km', 'is_roadside_repair', 'is_puncture_only', 'expediente_id')):
            self.mapped('expediente_id')._compute_maintenance_summary()
        return res

    def _sync_odometer_to_fleet(self):
        Odometer = self.env['fleet.vehicle.odometer'].sudo()
        for rec in self:
            if rec.vehicle_id and rec.odometer and rec.odometer > (rec.vehicle_id.odometer or 0.0):
                try:
                    with self.env.cr.savepoint():
                        Odometer.create({
                            'vehicle_id': rec.vehicle_id.id,
                            'value': rec.odometer,
                            'date': rec.intervention_date or fields.Date.context_today(self),
                        })
                except Exception:
                    _logger.exception('Error actualizando odómetro desde mantenimiento %s', rec.name)

    def action_start_workshop(self):
        for rec in self:
            rec.write({'state': 'en_taller'})

    def action_submit_for_approval(self):
        for rec in self:
            rec.write({'state': 'por_aprobar'})

    def action_approve(self):
        """Valida estrictamente los requisitos de la Res. 315 y 378 de 2013 antes de aprobar y desbloquear el vehículo."""
        for rec in self:
            cfg = self.env['gestion.mantenimiento.config'].get_active_config(rec.company_id)

            if rec.maintenance_type == 'preventivo':
                if not rec.centro_id or not rec.centro_id.has_direct_contract:
                    raise UserError(
                        _('Art. 3 Res. 315/2013: Debes seleccionar un Centro Especializado con Convenio Directo con la empresa.')
                    )
                if cfg.require_engineer_preventive and (not (rec.engineer_name or '').strip() or not (rec.engineer_license or '').strip()):
                    raise UserError(
                        _('Art. 3 Res. 315/2013: Debes registrar el nombre del Ingeniero Mecánico y su Matrícula Profesional para aprobar un Mantenimiento Preventivo.')
                    )
                if cfg.require_real_intervention_lines:
                    real_lines = rec.linea_ids.filtered(lambda l: l.action_type in REAL_INTERVENTION_ACTIONS)
                    if not real_lines:
                        raise UserError(
                            _('Resolución 378 de 2013: Una simple revisión o inspección NO cuenta como mantenimiento preventivo. '
                              'Debes registrar al menos una actividad real (Reparación, Sustitución, Calibración o Cambio de Fluidos).')
                        )

            elif rec.maintenance_type == 'correctivo':
                if not rec.centro_id and not (rec.external_workshop_name or '').strip():
                    raise UserError(_('Debes indicar el Centro Especializado o el Taller Externo donde se ejecutó el correctivo.'))
                if not (rec.technician_name or '').strip():
                    raise UserError(_('Art. 3 Res. 315/2013: Debes registrar el nombre del Técnico que ejecutó el mantenimiento correctivo.'))
                if not rec.linea_ids:
                    raise UserError(_('Debes detallar al menos una actividad realizada en el mantenimiento correctivo antes de aprobar el despacho.'))
                if rec.is_roadside_repair and not rec.is_puncture_only and not rec.centro_id and not (rec.external_workshop_name or '').strip():
                    raise UserError(_('Art. 5 Res. 315/2013: Un vehículo intervenido en vía (no pinchazo) debe ser validado en centro especializado antes de aprobar.'))

            elif rec.maintenance_type == 'rtm':
                if not rec.centro_id or rec.centro_id.center_type == 'taller':
                    raise UserError(_('Art. 1 Res. 315/2013: Selecciona un Centro de Diagnóstico Automotor (CDA) autorizado.'))
                if rec.rtm_result == 'rechazado':
                    raise UserError(_('Esta RTM figura como Rechazada. Genera el mantenimiento correctivo correspondiente antes de aprobar.'))

            rec.write({
                'state': 'aprobado',
                'approved_by_id': self.env.user.id,
                'approved_date': fields.Datetime.now(),
            })
            rec._sync_odometer_to_fleet()

            if rec.preoperacional_id:
                rec.preoperacional_id.sudo().message_post(
                    body=_('Orden correctiva %s aprobada por %s. Vehículo validado mecánicamente.') % (
                        rec.name, self.env.user.name
                    )
                )

    def action_cancel(self):
        for rec in self:
            rec.write({'state': 'cancelado'})

    def action_reset_draft(self):
        for rec in self:
            rec.write({
                'state': 'programado',
                'approved_by_id': False,
                'approved_date': False,
            })

    def action_print_vehicle_ficha(self):
        """Descarga la Ficha Técnica Reglamentaria PDF acumulada del vehículo (Res. 315 y 378 de 2013)."""
        self.ensure_one()
        return self.env.ref('gestion_mantenimiento_flota.action_report_ficha_mantenimiento_vehiculo').report_action(self.expediente_id)


class GestionVehiculoMantenimientoLinea(models.Model):
    """Detalle técnico de cada intervención, reparación o repuesto instalado en la orden de mantenimiento."""
    _name = 'gestion.vehiculo.mantenimiento.linea'
    _description = 'Detalle de Intervención de Mantenimiento'
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(string='Orden', default=10)
    mantenimiento_id = fields.Many2one(
        comodel_name='gestion.vehiculo.mantenimiento',
        string='Orden de Mantenimiento',
        required=True,
        ondelete='cascade',
    )
    system_category = fields.Selection(
        selection=SYSTEM_CATEGORY_SELECTION,
        string='Sistema / Componente',
        required=True,
        default='frenos',
    )
    action_type = fields.Selection(
        selection=ACTION_TYPE_SELECTION,
        string='Tipo de Labor',
        required=True,
        default='reparacion',
    )
    description = fields.Char(
        string='Detalle de la Actividad Adelantada',
        required=True,
    )
    parts_used = fields.Char(string='Repuestos / Insumos Instalados')
