# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class GestionContactoDocumentoTipo(models.Model):
    """Catálogo editable de exámenes médicos, cursos y certificados para el personal."""
    _name = 'gestion.contacto.documento.tipo'
    _description = 'Tipo de Documento / Curso del Personal'
    _order = 'sequence asc, name asc'

    sequence = fields.Integer(string='Orden', default=10)
    code = fields.Char(string='Código', required=True)
    name = fields.Char(string='Nombre del Documento / Curso', required=True)
    alert_days = fields.Integer(
        string='Días de Alerta',
        default=20,
        help='Días antes del vencimiento en los que el documento cambia a estado Por Vencer.',
    )
    has_score = fields.Boolean(
        string='Registra Calificación',
        default=False,
    )
    applies_conductor = fields.Boolean(string='Aplica Conductor', default=True)
    applies_acompanante = fields.Boolean(string='Aplica Adulto Acompañante', default=True)
    applies_propietario = fields.Boolean(string='Aplica Propietario', default=False)
    applies_administrativo = fields.Boolean(string='Aplica Administrativo', default=False)
    active = fields.Boolean(string='Activo', default=True)

    @api.constrains('code')
    def _check_unique_code(self):
        """Evita códigos duplicados en el catálogo."""
        for rec in self:
            dup = self.search([('code', '=', rec.code), ('id', '!=', rec.id)], limit=1)
            if dup:
                raise ValidationError(_('Ya existe un tipo de documento con el código "%s".') % rec.code)
