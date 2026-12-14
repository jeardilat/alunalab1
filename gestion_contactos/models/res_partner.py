# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class ResPartner(models.Model):
    """Mantiene Contactos limpio agregando únicamente el enlace rápido hacia Gestión Contactos."""
    _inherit = 'res.partner'

    gestion_contacto_ids = fields.One2many(
        comodel_name='gestion.contacto',
        inverse_name='partner_id',
        string='Fichas Operativas',
    )
    gestion_contacto_count = fields.Integer(
        string='Ficha Operativa',
        compute='_compute_gestion_contacto_count',
    )

    @api.depends('gestion_contacto_ids')
    def _compute_gestion_contacto_count(self):
        """Indica si el contacto ya cuenta con una ficha en Gestión Contactos."""
        for rec in self:
            rec.gestion_contacto_count = len(rec.gestion_contacto_ids)

    def action_open_gestion_contacto(self):
        """Abre la ficha operativa existente o prepara una nueva con los datos del contacto."""
        self.ensure_one()
        existing = self.gestion_contacto_ids[:1]
        if existing:
            return {
                'type': 'ir.actions.act_window',
                'name': _('Ficha Operativa'),
                'res_model': 'gestion.contacto',
                'res_id': existing.id,
                'view_mode': 'form',
                'target': 'current',
            }
        return {
            'type': 'ir.actions.act_window',
            'name': _('Nueva Ficha Operativa'),
            'res_model': 'gestion.contacto',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_partner_id': self.id,
                'default_name': self.name,
                'default_vat': self.vat,
                'default_phone': self.phone,
                'default_email': self.email,
                'default_street': self.street,
                'default_city': self.city,
            },
        }
