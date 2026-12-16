# -*- coding: utf-8 -*-
from datetime import datetime
from zoneinfo import ZoneInfo

from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

COLOMBIA_TZ = ZoneInfo('America/Bogota')


class GestionContrato(models.Model):
    """Modelo maestro de Contratos Comerciales que centraliza vigencia, recorrido, secuencia FUEC y tarifas."""
    _name = 'gestion.contrato'
    _description = 'Contrato Operativo y Comercial'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'state asc, date_end asc, name asc'

    name = fields.Char(
        string='Nombre / Referencia del Contrato',
        required=True,
        tracking=True,
        help='Nombre operativo del contrato o proyecto contratado.',
    )
    contract_number = fields.Char(
        string='Número de Contrato',
        tracking=True,
        help='Número oficial del contrato para FUEC y facturación (ej. 0011).',
    )
    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Empresa Contratante / Cliente',
        required=True,
        tracking=True,
    )
    partner_vat = fields.Char(
        string='NIT / Cédula Contratante',
        related='partner_id.vat',
        readonly=True,
    )
    partner_phone = fields.Char(
        string='Teléfono Contratante',
        related='partner_id.phone',
        readonly=True,
    )
    partner_email = fields.Char(
        string='Correo Contratante',
        related='partner_id.email',
        readonly=True,
    )

    contract_type_id = fields.Many2one(
        comodel_name='gestion.contrato.tipo',
        string='Tipo de Contrato',
        tracking=True,
    )
    supervisor_id = fields.Many2one(
        comodel_name='res.users',
        string='Supervisor / Responsable',
        default=lambda self: self.env.user,
        tracking=True,
    )
    tag_ids = fields.Many2many(
        comodel_name='gestion.contrato.tag',
        string='Etiquetas',
    )

    # Vigencia y control FUEC
    date_start = fields.Date(
        string='Fecha Inicio Contrato',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    date_end = fields.Date(
        string='Fecha Fin Contrato',
        required=True,
        tracking=True,
        help='Actúa como límite máximo estricto para la vigencia de los FUEC emitidos bajo este contrato.',
    )
    days_to_expire = fields.Integer(
        string='Días Restantes',
        compute='_compute_days_to_expire',
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Borrador'),
            ('activo', 'Activo / Vigente'),
            ('vencido', 'Vencido'),
            ('cerrado', 'Cerrado'),
        ],
        string='Estado',
        default='activo',
        required=True,
        tracking=True,
    )
    origin_destination = fields.Text(
        string='Origen - Recorrido - Destino',
        tracking=True,
        help='Objeto y recorrido autorizado del contrato que se hereda automáticamente en cada FUEC.',
    )
    fuec_last_service_number = fields.Integer(
        string='Último N° Servicio FUEC',
        default=0,
        copy=False,
        tracking=True,
        help='Consecutivo independiente de 4 dígitos por contrato. El próximo FUEC tomará el siguiente número.',
    )

    # Cuadro One2many de ítems y tarifas de facturación
    tarifa_ids = fields.One2many(
        comodel_name='gestion.contrato.tarifa',
        inverse_name='contrato_id',
        string='Ítems y Tarifas de Facturación',
        copy=True,
    )
    tarifa_count = fields.Integer(
        string='Ítems Tarifarios',
        compute='_compute_tarifa_count',
    )

    # Notas y compañía
    billing_notes = fields.Text(string='Condiciones de Facturación y Corte')
    notes = fields.Text(string='Observaciones Generales')
    active = fields.Boolean(string='Archivado', default=True)
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )

    @api.depends('date_end')
    def _compute_days_to_expire(self):
        """Calcula los días restantes hasta la fecha fin del contrato (hora Colombia)."""
        today_col = datetime.now(COLOMBIA_TZ).date()
        for rec in self:
            if rec.date_end:
                rec.days_to_expire = (rec.date_end - today_col).days
            else:
                rec.days_to_expire = 0

    @api.depends('tarifa_ids')
    def _compute_tarifa_count(self):
        for rec in self:
            rec.tarifa_count = len(rec.tarifa_ids)

    @api.constrains('date_start', 'date_end')
    def _check_contract_dates(self):
        """Impide guardar un contrato cuya fecha final sea anterior a la fecha inicial."""
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError(
                    _('La Fecha Fin del Contrato (%s) no puede ser anterior a la Fecha Inicio (%s).') % (
                        rec.date_end, rec.date_start
                    )
                )

    def get_next_fuec_service_number(self):
        """Incrementa el consecutivo del contrato y devuelve el número de servicio formateado a 4 dígitos."""
        self.ensure_one()
        next_num = (self.fuec_last_service_number or 0) + 1
        self.sudo().write({'fuec_last_service_number': next_num})
        return f'{next_num:04d}'

    def action_activate(self):
        for rec in self:
            rec.write({'state': 'activo'})

    def action_close(self):
        for rec in self:
            rec.write({'state': 'cerrado'})

    def action_draft(self):
        for rec in self:
            rec.write({'state': 'draft'})

    @api.model
    def _cron_check_expired_contracts(self):
        """Marca automáticamente como Vencidos los contratos activos cuya Fecha Fin haya pasado."""
        today_col = datetime.now(COLOMBIA_TZ).date()
        expired = self.sudo().search([
            ('state', '=', 'activo'),
            ('date_end', '<', today_col),
        ])
        for rec in expired:
            rec.write({'state': 'vencido'})
            rec.message_post(
                body=Markup(
                    '<p><b>Contrato vencido automáticamente:</b> La fecha fin (<b>%s</b>) ha expirado.</p>'
                ) % escape(rec.date_end.strftime('%d/%m/%Y')),
                subtype_xmlid='mail.mt_note',
            )
