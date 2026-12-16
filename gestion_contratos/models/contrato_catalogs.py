# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class GestionContratoTipo(models.Model):
    """Catálogo configurable de Tipos de Contrato (Empresarial, Escolar, Turismo, Salud, etc.)."""
    _name = 'gestion.contrato.tipo'
    _description = 'Tipo de Contrato'
    _order = 'name asc'

    name = fields.Char(string='Nombre del Tipo de Contrato', required=True)
    code = fields.Char(string='Código')
    active = fields.Boolean(string='Activo', default=True)

    @api.constrains('name')
    def _check_unique_name(self):
        """Evita crear dos tipos de contrato con el mismo nombre."""
        for rec in self:
            duplicate = self.search([
                ('name', '=ilike', (rec.name or '').strip()),
                ('id', '!=', rec.id),
            ], limit=1)
            if duplicate:
                raise ValidationError(
                    _('Ya existe un Tipo de Contrato llamado "%s".') % rec.name
                )


class GestionContratoTag(models.Model):
    """Etiquetas de clasificación para Contratos y FUEC."""
    _name = 'gestion.contrato.tag'
    _description = 'Etiqueta de Contrato'
    _order = 'name asc'

    name = fields.Char(string='Nombre de Etiqueta', required=True)
    color = fields.Integer(string='Índice de Color', default=1)
    active = fields.Boolean(string='Activo', default=True)

    @api.constrains('name')
    def _check_unique_name(self):
        """Evita etiquetas duplicadas."""
        for rec in self:
            duplicate = self.search([
                ('name', '=ilike', (rec.name or '').strip()),
                ('id', '!=', rec.id),
            ], limit=1)
            if duplicate:
                raise ValidationError(
                    _('Ya existe una etiqueta llamada "%s".') % rec.name
                )
