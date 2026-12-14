# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class FuecContractType(models.Model):
    """Catálogo configurable de Tipos de Contrato para Proyectos y FUEC."""
    _name = 'fuec.contract.type'
    _description = 'Tipo de Contrato FUEC'
    _order = 'name asc'

    name = fields.Char(string='Nombre del Tipo de Contrato', required=True)
    code = fields.Char(string='Código')
    active = fields.Boolean(string='Activo', default=True)

    @api.constrains('name')
    def _check_unique_name(self):
        """Evita crear dos tipos de contrato con el mismo nombre."""
        for rec in self:
            duplicate = self.search([
                ('name', '=', rec.name),
                ('id', '!=', rec.id),
            ], limit=1)
            if duplicate:
                raise ValidationError(
                    _('Ya existe un Tipo de Contrato llamado "%s".') % rec.name
                )


class ProjectProject(models.Model):
    """Extiende Proyectos con los datos contractuales y el consecutivo de servicio FUEC."""
    _inherit = 'project.project'

    contract_number = fields.Char(
        string='Número de Contrato',
        tracking=True,
    )
    contract_type_id = fields.Many2one(
        comodel_name='fuec.contract.type',
        string='Tipo de Contrato',
        tracking=True,
    )
    origin_destination = fields.Text(
        string='Origen - Recorrido - Destino',
        tracking=True,
    )
    fuec_last_service_number = fields.Integer(
        string='Último N° Servicio FUEC',
        default=0,
        copy=False,
        tracking=True,
        help='Último consecutivo de servicio FUEC emitido para este proyecto. El próximo FUEC continuará desde el siguiente número.',
    )
