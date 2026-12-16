# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class GestionVehiculo(models.Model):
    """Extiende el Expediente Vehicular para consultar el historial y conteo de FUEC emitidos."""
    _inherit = 'gestion.vehiculo'

    fuec_ids = fields.One2many(
        comodel_name='fuec.fuec',
        inverse_name='expediente_id',
        string='FUEC Emitidos',
    )
    fuec_count = fields.Integer(
        string='Total FUEC',
        compute='_compute_fuec_count',
    )

    @api.depends('fuec_ids')
    def _compute_fuec_count(self):
        """Cuenta cuántos FUEC se han registrado para este vehículo."""
        for rec in self:
            rec.fuec_count = len(rec.fuec_ids)

    def action_view_fuecs(self):
        """Abre el listado de FUEC de esta placa y precarga vehículo y proyecto al crear uno nuevo."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('FUEC - %s') % (self.license_plate or self.name),
            'res_model': 'fuec.fuec',
            'view_mode': 'list,form',
            'domain': [('expediente_id', '=', self.id)],
            'context': {
                'default_vehicle_id': self.vehicle_id.id,
                'default_contrato_id': self.contrato_id.id if self.contrato_id else False,
            },
            'target': 'current',
        }
