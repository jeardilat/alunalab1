# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class GestionContratoVehiculos(models.Model):
    """Agrega el conteo y acceso directo a los Vehículos asignados desde la ficha del Contrato."""
    _inherit = 'gestion.contrato'

    vehiculo_ids = fields.One2many(
        comodel_name='gestion.vehiculo',
        inverse_name='contrato_id',
        string='Vehículos Asignados',
    )
    vehiculo_count = fields.Integer(
        string='Vehículos',
        compute='_compute_vehiculo_count',
    )

    @api.depends('vehiculo_ids')
    def _compute_vehiculo_count(self):
        for rec in self:
            rec.vehiculo_count = len(rec.vehiculo_ids)

    def action_open_vehiculos(self):
        """Abre los Expedientes Vehiculares asignados a este contrato."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Vehículos — %s') % (self.name or ''),
            'res_model': 'gestion.vehiculo',
            'view_mode': 'list,form',
            'domain': [('contrato_id', '=', self.id)],
            'context': {'default_contrato_id': self.id},
            'target': 'current',
        }
