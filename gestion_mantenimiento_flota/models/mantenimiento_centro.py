# -*- coding: utf-8 -*-
from odoo import fields, models


class GestionMantenimientoCentro(models.Model):
    """Catálogo de Centros Especializados de Mantenimiento y CDAs autorizados contratados por la empresa."""
    _name = 'gestion.mantenimiento.centro'
    _description = 'Centro Especializado / CDA Autorizado'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name asc'

    name = fields.Char(string='Nombre del Centro / CDA', required=True, tracking=True)
    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Tercero / Razón Social',
        tracking=True,
    )
    vat = fields.Char(string='NIT / Identificación', related='partner_id.vat', readonly=False)
    phone = fields.Char(string='Teléfono', related='partner_id.phone', readonly=False)
    city = fields.Char(string='Ciudad / Municipio', related='partner_id.city', readonly=False)

    center_type = fields.Selection(
        selection=[
            ('taller', 'Centro Especializado de Mantenimiento'),
            ('cda', 'Centro de Diagnóstico Automotor (CDA - RTM)'),
            ('ambos', 'Taller Especializado y CDA'),
        ],
        string='Tipo de Entidad',
        required=True,
        default='taller',
        tracking=True,
    )
    has_direct_contract = fields.Boolean(
        string='Convenio Directo con la Empresa',
        default=True,
        tracking=True,
        help='Arts. 1 y 3 Res. 315/2013: el preventivo y la RTM deben contratarse de manera directa por la empresa transportadora.',
    )
    contract_number = fields.Char(string='N° Convenio / Contrato Directo', tracking=True)
    contract_expiration = fields.Date(string='Vigencia del Convenio', tracking=True)
    cda_authorization_code = fields.Char(
        string='Código Habilitación CDA (MinTransporte)',
        help='Aplica cuando el centro realiza Revisión Técnico-Mecánica.',
    )

    # Responsable técnico por defecto (autocompleta al crear órdenes)
    default_engineer_name = fields.Char(
        string='Ingeniero Mecánico por Defecto',
        help='Nombre completo del ingeniero mecánico responsable de preventivos en este centro.',
    )
    default_engineer_license = fields.Char(
        string='Matrícula Profesional Ing. Mecánico',
        help='Número de tarjeta o matrícula profesional del ingeniero.',
    )
    default_technician_name = fields.Char(string='Técnico Principal por Defecto')

    notes = fields.Text(string='Observaciones del Convenio')
    active = fields.Boolean(string='Activo', default=True)
