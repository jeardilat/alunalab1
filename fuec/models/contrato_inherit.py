# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class GestionContratoFuec(models.Model):
    """Agrega el conteo y acceso directo a los FUEC emitidos desde la ficha del Contrato."""
    _inherit = 'gestion.contrato'

    fuec_ids = fields.One2many(
        comodel_name='fuec.fuec',
        inverse_name='contrato_id',
        string='FUECs Emitidos',
    )
    fuec_count = fields.Integer(
        string='FUECs',
        compute='_compute_fuec_count',
    )

    @api.depends('fuec_ids')
    def _compute_fuec_count(self):
        for rec in self:
            rec.fuec_count = len(rec.fuec_ids)

    def action_open_fuecs(self):
        """Abre los FUECs emitidos bajo este contrato y precarga el contrato al crear uno nuevo."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('FUEC — %s') % (self.name or ''),
            'res_model': 'fuec.fuec',
            'view_mode': 'list,form',
            'domain': [('contrato_id', '=', self.id)],
            'context': {
                'default_contrato_id': self.id,
                'default_partner_id': self.partner_id.id if self.partner_id else False,
                'default_supervisor_id': self.supervisor_id.id if self.supervisor_id else False,
            },
            'target': 'current',
        }
