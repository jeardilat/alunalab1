# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Extiende los ajustes de Odoo 19 para gestionar Resolución FUEC, Banner de Logos, Seguridad y Copia al Propietario."""
    _inherit = 'res.config.settings'

    fuec_resolution_number = fields.Char(
        string='Resolución FUEC por defecto',
        config_parameter='fuec.resolution_number',
        help='Código de resolución habilitante que se cargará automáticamente en cada FUEC nuevo.',
    )
    fuec_gov_logos_banner = fields.Image(
        related='company_id.fuec_gov_logos_banner',
        string='Banner Logos Institucionales (Imagen Única)',
        readonly=False,
    )
    fuec_safety_recommendations = fields.Text(
        related='company_id.fuec_safety_recommendations',
        string='Recomendaciones de Seguridad para Ocupantes',
        readonly=False,
    )
    fuec_emergency_lines = fields.Char(
        related='company_id.fuec_emergency_lines',
        string='Líneas de Emergencia y Atención',
        readonly=False,
    )
    fuec_auto_send_owner_copy = fields.Boolean(
        related='company_id.fuec_auto_send_owner_copy',
        string='Enviar Copia Automática al Propietario al Activar',
        readonly=False,
    )
